"""Find the websites a pasted message points at, so each can be scanned."""
from __future__ import annotations

from urllib.parse import urlsplit

from narrator import find_urls

MAX_LINKS = 5
LOW_GRADES = {"D", "E", "F"}


def _site(url: str) -> str:
    host = urlsplit(url if "//" in url else f"//{url}").hostname or url
    return host.lower().removeprefix("www.")


def extract_links(text: str, limit: int = MAX_LINKS) -> list[str]:
    """Distinct sites in the order they appear (the first link wins for each), at most ``limit``."""
    seen: dict[str, str] = {}
    for url in find_urls(text):
        seen.setdefault(_site(url), url)
    return list(seen.values())[:limit]


def links_reply(results: list[dict], skipped: int) -> str:
    """Chat summary of a message check, one line per link."""
    lines = []
    for item in results:
        if item["ok"]:
            report = item["report"]
            lines.append(f"- `{report['domain']}`: {report['score']}/100 (grade {report['grade']})")
        else:
            lines.append(f"- `{item['url']}`: could not be scanned ({item['error']})")
    more = f" {skipped} more link{'s were' if skipped != 1 else ' was'} not checked." if skipped else ""
    worst = min((r["report"] for r in results if r["ok"]), key=lambda r: r["score"], default=None)
    advice = (f"\nTreat `{worst['domain']}` with the most caution." if worst and worst["grade"] in LOW_GRADES else
              "\nA scan cannot prove a message is genuine: do not enter passwords or payment details from a link you did not expect.")
    return f"I checked {len(results)} link{'s' if len(results) != 1 else ''}:\n" + "\n".join(lines) + more + advice
