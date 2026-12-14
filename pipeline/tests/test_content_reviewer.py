"""Tests for content_reviewer."""

import pytest
from content_reviewer import ContentReviewError, parse_review, review_text
from research import ResearchResult

R = ResearchResult(category="bird", common_name="Northern Cardinal")
FAIL = "VERDICT: FAIL\nISSUES:\n- invented\nREVISED:\nfixed\n\n#bird"


def _ask(*replies):
    it = iter(replies)
    return lambda prompt: next(it)


def test_pass_keeps_draft():
    assert review_text(_ask("VERDICT: PASS"), R, "caption", "draft") == "draft"


def test_revision_is_rechecked_then_returned():
    assert review_text(_ask(FAIL, "VERDICT: PASS"), R, "caption", "draft") == "fixed\n\n#bird"


def test_persistent_failure_raises():
    with pytest.raises(ContentReviewError):
        review_text(_ask(FAIL, FAIL, FAIL), R, "caption", "draft")


def test_unreadable_reply_is_not_a_pass():
    assert parse_review("Looks good to me!")[0] is False
    with pytest.raises(ContentReviewError):
        review_text(_ask("?", "?", "?"), R, "caption", "draft")
