"""
llm.py - shared NVIDIA build API client + retrying chat call.

NVIDIA's free endpoint returns transient 503/502/504/429 responses during
capacity blips that routinely outlast the OpenAI SDK's built-in retries
(2 attempts, ~0.5-1s apart). `make_client()` disables the SDK's retries and
`chat_with_retry()` does its own with a much longer exponential backoff
(~5s, 10s, 20s, 40s, 60s with jitter => about 2 minutes of patience) so one
blip doesn't kill the daily run.

Non-transient errors (400, 401, 404 EOL'd model, ...) raise immediately.
"""

import logging
import random
import time

import config
import openai
from openai import OpenAI

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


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
                "NVIDIA call attempt %d/%d failed (%s). Retrying in %.1fs…",
                attempt, max_attempts, e, delay,
            )
            time.sleep(delay)
