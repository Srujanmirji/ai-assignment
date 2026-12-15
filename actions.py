"""Chat messages that ask the assistant to do something, not just answer.

Detection is rule-based on purpose: an action spends scans or writes a share link, so it must
never depend on a model's guess. Anything not recognised here falls through to the normal chat.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from links import MAX_LINKS, _site, extract_links

_SHARE = re.compile(r"\b(?:share|shareable|permalink)\b|\blink (?:to|for) (?:this|the|it|my)\b")
_RESCAN = re.compile(
    r"(?:please )?(?:can you |could you )?(?:re-?scan|scan again|check again|run (?:it|this|the scan) again|refresh)"
    r"(?: (?:it|this|the site|the scan|this site|the website))?(?: for me| please)?"
)
_COMPARE = re.compile(r"\b(?:compare|comparison|versus|vs|against|better|safer|more trustworthy|which)\b")
_PUNCT = re.compile(r"[?!.,]+")


@dataclass(frozen=True)
class Action:
    kind: str  # share | rescan | compare | links
    urls: list[str] = field(default_factory=list)


def detect_action(message: str, current_site: str | None) -> Action | None:
    """``current_site`` is the domain of the scan the conversation is about, or None."""
    text = " ".join(_PUNCT.sub(" ", (message or "").lower()).split())
    urls = extract_links(message or "", limit=50)
    if not urls:
        if current_site and _RESCAN.fullmatch(text):
            return Action("rescan")
        if current_site and len(text.split()) <= 8 and _SHARE.search(text):
            return Action("share")
        return None
    comparing = _COMPARE.search(text) is not None
    if len(urls) >= 2:
        if comparing and len(urls) == 2:
            return Action("compare", urls)
        return Action("links", urls[:MAX_LINKS])
    if comparing and current_site and _site(urls[0]) != _site(current_site):
        return Action("compare", [current_site, urls[0]])
    return None
