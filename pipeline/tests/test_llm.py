"""Tests for llm.chat_with_fallback."""

from types import SimpleNamespace

import httpx
import llm
import openai
import pytest


def _error(cls, status):
    request = httpx.Request("POST", "http://test")
    return cls(str(status), response=httpx.Response(status, request=request), body=None)


def _client(outcomes):
    """Fake client; `outcomes` maps model -> reply text or exception."""
    calls = []

    def create(model, **kwargs):
        calls.append(model)
        outcome = outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        message = SimpleNamespace(content=outcome)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    completions = SimpleNamespace(create=create)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), calls


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


def test_degraded_model_falls_back_without_retrying():
    client, calls = _client({"a": _error(openai.BadRequestError, 400), "b": " hi "})
    assert llm.chat_with_fallback(client, models=["a", "b"]) == "hi"
    assert calls == ["a", "b"]


def test_overloaded_model_is_retried_then_skipped():
    client, calls = _client({"a": _error(openai.InternalServerError, 503), "b": "hi"})
    assert llm.chat_with_fallback(client, models=["a", "b"]) == "hi"
    assert calls == ["a", "a", "a", "b"]


def test_logs_which_model_answered(caplog):
    client, _ = _client({"a": _error(openai.BadRequestError, 400), "b": "hi"})
    with caplog.at_level("INFO", logger="llm"):
        llm.chat_with_fallback(client, models=["a", "b"])
    assert "Model b answered (fallback 1 of 1)." in caplog.messages


def test_empty_reply_falls_back():
    client, calls = _client({"a": None, "b": "hi"})
    assert llm.chat_with_fallback(client, models=["a", "b"]) == "hi"


def test_bad_key_raises_immediately():
    client, calls = _client({"a": _error(openai.AuthenticationError, 401), "b": "hi"})
    with pytest.raises(openai.AuthenticationError):
        llm.chat_with_fallback(client, models=["a", "b"])
    assert calls == ["a"]


def test_last_error_raises_when_all_fail():
    bad = _error(openai.BadRequestError, 400)
    client, calls = _client({"a": bad, "b": bad})
    with pytest.raises(openai.BadRequestError):
        llm.chat_with_fallback(client, models=["a", "b"])
