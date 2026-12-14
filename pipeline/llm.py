"""
llm.py - shared NVIDIA build API client + retrying chat call.

NVIDIA's free endpoint returns transient 503/502/504/429 responses during
capacity blips that routinely outlast the OpenAI SDK's built-in retries
(2 attempts, ~0.5-1s apart). `make_client()` disables the SDK's retries and
`chat_with_retry()` does its own with a much longer exponential backoff
(~5s, 10s, 20s, 40s, 60s with jitter => about 2 minutes of patience) so one
blip doesn't kill the daily run.

`chat_with_fallback()` moves on to the next model when one can't serve the
request at all (DEGRADED 400, EOL 404/410, overloaded queue, empty reply).
Individual free-tier models break far more often than the whole endpoint.
"""

import logging
import random
import time

import config
import openai
from openai import OpenAI

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# Reasoning models otherwise spend the whole max_tokens budget thinking and
# return an empty reply. None of our prompts need the reasoning.
NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False, "thinking": False}}


def make_client() -> OpenAI:
    # max_retries=0: chat_with_retry owns retrying, so attempts don't multiply.
    return OpenAI(
        api_key=config.NVIDIA_API_KEY,
        base_url=config.NVIDIA_BASE_URL,
        max_retries=0,
        timeout=120,
    )


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code in RETRYABLE_STATUS
    return False


def chat_with_retry(
    client: OpenAI,
    *,
    max_attempts: int = 6,
    backoff_base: float = 5.0,
    backoff_cap: float = 60.0,
    **kwargs,
):
    """client.chat.completions.create(**kwargs), retrying transient failures."""
    for attempt in range(1, max_attempts + 1):
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as e:
            if not _is_transient(e) or attempt == max_attempts:
                raise
            delay = min(backoff_base * (2 ** (attempt - 1)), backoff_cap)
            delay += random.uniform(0, backoff_base / 2)
            log.warning(
                "NVIDIA call to %s attempt %d/%d failed (%s). Retrying in %.1fs…",
                kwargs.get("model"), attempt, max_attempts, e, delay,
            )
            time.sleep(delay)


def chat_with_fallback(client: OpenAI, *, models: list[str], **kwargs) -> str:
    """
    Return the reply text from the first model in `models` that produces one.

    Every model but the last gets fewer retries, since there is somewhere else
    to go. Bad or unauthorised API keys raise immediately; otherwise the last
    model's error is raised if none succeed.
    """
    models = list(dict.fromkeys(m.strip() for m in models if m.strip()))
    for i, model in enumerate(models, start=1):
        is_last = i == len(models)
        try:
            response = chat_with_retry(
                client,
                model=model,
                max_attempts=6 if is_last else 3,
                extra_body=NO_THINKING,
                **kwargs,
            )
            text = (response.choices[0].message.content or "").strip()
            if not text:
                raise RuntimeError(f"{model} returned an empty reply")
            log.info(
                "Model %s answered%s.", model,
                f" (fallback {i - 1} of {len(models) - 1})" if i > 1 else "",
            )
            return text
        except (openai.AuthenticationError, openai.PermissionDeniedError):
            raise
        except Exception as e:
            if is_last:
                raise
            log.warning("Model %s failed (%s). Falling back to %s.", model, e, models[i])
    raise ValueError("No models configured")
