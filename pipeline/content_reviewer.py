"""
content_reviewer.py - second LLM pass that fact-checks generated copy against
the research it was written from (alt text: against the photo itself).

Posting is unattended, so this fails closed: a draft with unsupported claims is
rewritten and re-checked, and if it still doesn't pass, ContentReviewError stops
the run before anything is published.
"""

import logging
import re
from collections.abc import Callable

from research import ResearchResult

log = logging.getLogger(__name__)

MAX_REVISIONS = 2


class ContentReviewError(RuntimeError):
    """A draft could not be verified against the research."""


def _source_material(r: ResearchResult) -> str:
    fields = {
        "Common name": r.common_name,
        "Scientific name": r.scientific_name,
        "Category": r.category,
        "Wikipedia summary": r.wikipedia_summary,
        "Fun facts": "\n".join(f"- {f}" for f in r.fun_facts),
        "Uses / medicinal": r.uses_section,
        "Status / ecological impact": r.impact_section,
        "Conservation status": r.conservation_status,
        "Range": r.range_description,
    }
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v)


def build_review_prompt(r: ResearchResult, kind: str, draft: str) -> str:
    return f"""You are the fact-checker for a nature account. Check the draft {kind} below
against the SOURCE MATERIAL, which is the only evidence you may use. Your own
knowledge does not count, even when you are sure a claim is true.

Fail the draft if it:
- states anything about the organism (behaviour, appearance, range, status, uses,
  numbers, comparisons such as "rare" or "one of the few") that the source does not support
- contradicts or exaggerates the source
- names a region, authority or threat the source does not support
- includes material that is off-topic for this organism, or leftover instructions or preamble

Do NOT fail it for tone, enthusiasm, questions to the reader, invitations to share
sightings, general encouragement to go outside or respect wildlife, or hashtags.

SOURCE MATERIAL:
{_source_material(r)}

DRAFT {kind.upper()}:
<draft>
{draft}
</draft>

If the draft passes, reply with exactly:
VERDICT: PASS

Otherwise reply in this format, where REVISED is the whole draft with only the
problems removed or corrected, keeping its voice, length limits and hashtags:
VERDICT: FAIL
ISSUES:
- <each problem>
REVISED:
<corrected {kind}>"""


def build_alt_text_review_prompt(r: ResearchResult, draft: str) -> str:
    """For a vision model: the attached photo is the evidence, not the research."""
    return f"""Check the draft alt text below against the attached photograph. The organism
has already been identified as a {r.common_name}; accept that identification.

Fail the draft if it:
- mentions any colour, pose, setting, lighting, object or behaviour not visible in the photo
- states facts that cannot be seen (range, song, habits, conservation status)
- is longer than 125 characters, or contains preamble, quotes or instructions

DRAFT ALT TEXT:
<draft>
{draft}
</draft>

If the draft passes, reply with exactly:
VERDICT: PASS

Otherwise reply in this format, where REVISED is a corrected alt text:
VERDICT: FAIL
ISSUES:
- <each problem>
REVISED:
<corrected alt text>"""


def parse_review(reply: str) -> tuple[bool, str, str]:
    """Return (passed, issues, revised). An unreadable reply is not a pass."""
    if re.match(r"\W*VERDICT:\W*PASS\b", reply.strip(), re.IGNORECASE):
        return True, "", ""
    match = re.search(r"^\W*REVISED:\**[ \t]*", reply, re.IGNORECASE | re.MULTILINE)
    if not match:
        return False, reply.strip(), ""
    issues = reply[: match.start()].strip()
    revised = reply[match.end():].strip()
    revised = re.sub(r"^<draft>\s*|\s*</draft>$", "", revised)
    return False, issues, revised


def review_text(
    ask: Callable[[str], str],
    r: ResearchResult,
    kind: str,
    draft: str,
    build_prompt: Callable[[ResearchResult, str], str] | None = None,
) -> str:
    """Return `draft`, or a corrected version of it, once the reviewer passes it."""
    if not draft.strip():
        return draft
    issues = ""
    for attempt in range(MAX_REVISIONS + 1):
        prompt = (
            build_prompt(r, draft) if build_prompt
            else build_review_prompt(r, kind, draft)
        )
        passed, issues, revised = parse_review(ask(prompt))
        if passed:
            log.info("Review passed: %s", kind)
            return draft
        log.warning("Review flagged %s (check %d):\n%s", kind, attempt + 1, issues)
        draft = revised or draft
    raise ContentReviewError(f"{kind} for {r.common_name} failed fact review: {issues}")
