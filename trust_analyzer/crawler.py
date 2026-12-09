"""Bounded same-site crawler for policy, about and contact pages."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .safety import FetchResult, registrable_domain, safe_fetch

KINDS = ("privacy", "terms", "about", "contact")

PATTERNS: dict[str, tuple[str, ...]] = {
    "privacy": ("privacy", "datenschutz", "confidentialite", "privacidad", "gizlilik"),
    "terms": ("terms", "tos", "conditions", "eula", "agb", "nutzungsbedingungen"),
    "about": ("about", "company", "who-we-are", "who_we_are", "over-ons", "uber-uns", "imprint", "impressum"),
    "contact": ("contact", "kontakt", "support", "help", "reach-us", "get-in-touch"),
}

GUESS_PATHS: dict[str, tuple[str, ...]] = {
    "privacy": ("/privacy", "/privacy-policy", "/legal/privacy"),
    "terms": ("/terms", "/terms-of-service", "/legal/terms"),
    "about": ("/about", "/about-us", "/company"),
    "contact": ("/contact", "/contact-us", "/support"),
}

MAX_PAGES = 6
MAX_GUESSES = 4


@dataclass
class PageRecord:
    url: str
    kind: str
    status: int
    title: str = ""
    text: str = ""
    html: str = ""
    headers: dict = field(default_factory=dict)
    error: str | None = None
    discovered_via: str = ""

    def as_dict(self) -> dict:
        return {
            "url": self.url,
            "kind": self.kind,
            "status": self.status,
            "title": self.title,
            "chars": len(self.text),
            "error": self.error,
            "discovered_via": self.discovered_via,
        }


def _classify(fragment: str) -> str | None:
    fragment = fragment.lower()
    if fragment.endswith((".pdf", ".jpg", ".png", ".zip", ".svg", ".webp")):
        return None
    best: tuple[int, str] | None = None
    for kind, needles in PATTERNS.items():
        for needle in needles:
            if needle in fragment:
                score = len(needle)
                if best is None or score > best[0]:
                    best = (score, kind)
    return best[1] if best else None


def discover_links(base_url: str, html: str, base_domain: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(base_url, anchor["href"].strip())
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        if registrable_domain(parsed.hostname or "") != base_domain:
            continue
        haystack = f"{parsed.path} {anchor.get_text(' ', strip=True)}"
        kind = _classify(haystack)
        if kind and kind not in found and parsed.path not in {"", "/"}:
            found[kind] = absolute.split("#")[0]
    return found


def page_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    return title, re.sub(r"\s+", " ", soup.get_text(" ", strip=True))


async def _load(kind: str, url: str, via: str) -> PageRecord:
    result: FetchResult = await safe_fetch(url, max_bytes=900_000)
    if result.error:
        return PageRecord(url=url, kind=kind, status=0, error=result.error, discovered_via=via)
    title, text = page_text(result.body) if "html" in result.content_type else ("", "")
    return PageRecord(
        url=result.final_url,
        kind=kind,
        status=result.status,
        title=title,
        text=text[:200_000],
        html=result.body,
        headers=result.headers,
        discovered_via=via,
    )


async def crawl_site(home_url: str, home: FetchResult, home_html: str) -> list[PageRecord]:
    """Fetch policy/about/contact pages, preferring in-page discovery over guesses."""
    domain = registrable_domain(urlparse(home.final_url).hostname or "")
    discovered = discover_links(home.final_url, home_html, domain)

    jobs: list[tuple[str, str, str]] = [(kind, url, "link") for kind, url in discovered.items()]
    if len(jobs) < MAX_PAGES:
        guessed = 0
        for kind in KINDS:
            if kind in discovered or guessed >= MAX_GUESSES:
                continue
            base = f"{urlparse(home.final_url).scheme}://{urlparse(home.final_url).netloc}"
            for path in GUESS_PATHS[kind]:
                jobs.append((kind, base + path, "guess"))
                guessed += 1
                break

    jobs = jobs[:MAX_PAGES]
    pages = await asyncio.gather(*(_load(kind, url, via) for kind, url, via in jobs))
    return [p for p in pages]
