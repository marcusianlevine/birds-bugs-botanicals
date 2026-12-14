"""Tests for vision-written, vision-checked alt text."""

import content_generator as cg
import pytest
from research import Photo, ResearchResult

R = ResearchResult(category="bird", common_name="Northern Cardinal")
PHOTO = Photo(url="http://x/a.jpg", thumb_url="", attribution="", source="Wikipedia")
FALLBACK = "Photo of a Northern Cardinal"
FAIL = "VERDICT: FAIL\nISSUES:\n- no snow\nREVISED:\nA red bird on a branch."


@pytest.fixture
def model(monkeypatch):
    """Script the vision replies; records each request."""
    calls, replies = [], []

    def fake(client, *, models, messages, **kwargs):
        calls.append({"models": models, "content": messages[0]["content"]})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(cg, "chat_with_fallback", fake)
    monkeypatch.setattr(cg, "_download_data_url", lambda url: "data:image/jpeg;base64,AA")
    return calls, replies


def test_checker_sees_the_photo_and_uses_another_model(model):
    calls, replies = model
    replies += ["A red bird.", "VERDICT: PASS"]
    assert cg.write_alt_text(R, PHOTO) == "A red bird."
    assert all(c["content"][1]["type"] == "image_url" for c in calls)
    assert calls[0]["models"][0] != calls[1]["models"][0]


def test_flagged_draft_is_rewritten(model):
    model[1].extend(["A red bird in snow.", FAIL, "VERDICT: PASS"])
    assert cg.write_alt_text(R, PHOTO) == "A red bird on a branch."


@pytest.mark.parametrize("replies", [
    [RuntimeError("vision outage")],
    ["A red bird.", RuntimeError("vision outage")],
    ["A red bird in snow.", FAIL, FAIL, FAIL],
])
def test_unverified_alt_text_falls_back(model, replies):
    model[1].extend(replies)
    assert cg.write_alt_text(R, PHOTO) == FALLBACK


def test_no_photo_or_failed_download_skips_the_model(model, monkeypatch):
    calls, _ = model
    assert cg.write_alt_text(R, None) == FALLBACK
    monkeypatch.setattr(cg, "_download_data_url", lambda url: None)
    assert cg.write_alt_text(R, PHOTO) == FALLBACK
    assert calls == []
