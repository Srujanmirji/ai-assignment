"""Bounded same-site crawler for policy, about and contact pages."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from safety import FetchResult, registrable_domain, safe_fetch

KINDS = ("privacy", "terms", "about", "contact")

PATTERNS: dict[str, tuple[str, ...]] = {
    "privacy": ("privacy", "datenschutz", "confidentialite", "privacidad", "gizlilik",
                "data-protection", "data protection"),
    "terms": ("terms", "tos", "conditions", "eula", "agb", "nutzungsbedingungen", "legal",
              "user-agreement", "user agreement"),
    "about": ("about", "company", "who-we-are", "who_we_are", "who we are", "over-ons", "uber-uns",
              "imprint", "impressum", "our-story", "our story"),
    "contact": ("contact", "kontakt", "support", "help", "reach-us", "get-in-touch"),
}

GUESS_PATHS: dict[str, tuple[str, ...]] = {
    "privacy": ("/privacy", "/privacy-policy", "/legal/privacy"),
    "terms": ("/terms", "/terms-of-service", "/legal/terms"),
    "about": ("/about", "/about-us", "/company"),
    "contact": ("/contact", "/contact-us", "/support"),
}

# Words a fetched page must use before it counts as a page of its kind. A 200
# with unrelated text (soft 404, SPA shell, the homepage again) earns nothing.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "privacy": ("privacy", "personal data", "personal information", "data protection", "datenschutz",
                "confidentialit", "privacidad"),
    "terms": ("terms", "conditions", "agreement", "nutzungsbedingungen", "agb"),
    "about": ("about", "our story", "our mission", "who we are", "company", "founded", "team",
              "imprint", "impressum"),
    "contact": ("contact", "get in touch", "reach us", "email us", "call us", "kontakt", "support"),
}

MAX_REQUESTS = 12  # whole crawl: one request per kind first, then the leftover guesses
MIN_TEXT_CHARS = 120
MIN_KEYWORD_HITS = 3
SHORT_NEEDLE = 3  # needles this short ("tos", "agb") must be a whole word, or "photos" is a terms page
MAX_LINK_TEXT = 40  # longer anchor text is a teaser sentence, not the name of the page it links to
NOT_FOUND_RE = re.compile(
    r"\b404\b|not found|(?:doesn['’]t|does not|no longer) exists?|can(?:['’]t|not) be found", re.IGNORECASE
)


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
    relevant: bool = False  # loaded, and the text is actually about ``kind``

    def as_dict(self) -> dict:
        return {
            "url": self.url,
            "kind": self.kind,
            "status": self.status,
            "title": self.title[:240] + ("…" if len(self.title) > 240 else ""),
            "chars": len(self.text),
            "error": self.error,
            "discovered_via": self.discovered_via,
            "relevant": self.relevant,
        }


def _classify(fragment: str) -> tuple[int, str] | None:
    """Best (matched needle length, kind) for a link, or None."""
    fragment = fragment.lower()
    if fragment.endswith((".pdf", ".jpg", ".png", ".zip", ".svg", ".webp")):
        return None
    words = set(re.split(r"[^a-z0-9]+", fragment))
    best: tuple[int, str] | None = None
    for kind, needles in PATTERNS.items():
        for needle in needles:
            if needle in words if len(needle) <= SHORT_NEEDLE else needle in fragment:
                score = len(needle)
                if best is None or score > best[0]:
                    best = (score, kind)
    return best


def discover_links(base_url: str, html: str, base_domain: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, tuple[int, str]] = {}  # kind -> (score, url), best score wins, first on a tie
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(base_url, anchor["href"].strip())
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        if registrable_domain(parsed.hostname or "") != base_domain:
            continue
        label = anchor.get_text(" ", strip=True)
        match = _classify(f"{parsed.path} {label}" if len(label) <= MAX_LINK_TEXT else parsed.path)
        if match and parsed.path not in {"", "/"} and match[0] > found.get(match[1], (0, ""))[0]:
            found[match[1]] = (match[0], absolute.split("#")[0])
    return {kind: url for kind, (_, url) in found.items()}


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


def is_about_kind(kind: str, title: str, text: str, chrome: str = "") -> bool:
    """True when the page names its subject in the title or keeps coming back to it.

    ``chrome`` is the text of another page of the site: keyword hits the two share
    (navigation, footer links) say nothing about this page and are not counted.
    """
    if len(text) < MIN_TEXT_CHARS:
        return False
    title, text, chrome = title.lower(), text.lower(), chrome.lower()
    keywords = KEYWORDS[kind]
    hits = sum(max(text.count(k) - chrome.count(k), 0) for k in keywords)
    return any(k in title for k in keywords) or hits >= MIN_KEYWORD_HITS


def _says_not_found(page: PageRecord) -> bool:
    """A 200 whose title or main heading is an error message (soft 404)."""
    headings = BeautifulSoup(page.html, "html.parser").find_all("h1")
    return any(NOT_FOUND_RE.search(t) for t in (page.title, *(h.get_text(" ", strip=True) for h in headings)))


def _is_relevant(page: PageRecord, home_url: str, home_text: str) -> bool:
    if page.error or page.status >= 400 or _says_not_found(page):
        return False
    if page.discovered_via == "guess":
        # A guessed path that lands back on the homepage (redirect or SPA shell) found nothing.
        landed = urlparse(page.url)
        if landed.path in {"", "/"} or page.url == home_url or page.text == home_text:
            return False
        # Nothing on the site vouches for a guessed URL, so the homepage's own chrome earns it nothing.
        return is_about_kind(page.kind, page.title, page.text, chrome=home_text)
    return is_about_kind(page.kind, page.title, page.text)


async def crawl_site(home_url: str, home: FetchResult, home_html: str) -> list[PageRecord]:
    """Fetch policy/about/contact pages, preferring in-page discovery over guesses.

    Two concurrent rounds, at most MAX_REQUESTS fetches: first the linked page
    (or the first guess) for each kind, then the remaining guess paths for the
    kinds whose first candidate was missing or not about that kind.
    """
    parsed_home = urlparse(home.final_url)
    domain = registrable_domain(parsed_home.hostname or "")
    base = f"{parsed_home.scheme}://{parsed_home.netloc}"
    home_text = page_text(home_html)[1][:200_000]
    discovered = discover_links(home.final_url, home_html, domain)

    async def load_all(jobs: list[tuple[str, str, str]]) -> list[PageRecord]:
        loaded = await asyncio.gather(*(_load(kind, url, via) for kind, url, via in jobs))
        for page in loaded:
            page.relevant = _is_relevant(page, home.final_url, home_text)
        return list(loaded)

    guesses = {kind: [base + path for path in GUESS_PATHS[kind]] for kind in KINDS}
    first = [(kind, discovered[kind], "link") if kind in discovered else (kind, guesses[kind].pop(0), "guess")
             for kind in KINDS]
    pages = await load_all(first)

    found = {p.kind for p in pages if p.relevant}
    tried = {url for _, url, _ in first}
    # Interleave kinds so the request budget is shared rather than spent on the first kind.
    rest = [(kind, guesses[kind][i], "guess")
            for i in range(max(map(len, guesses.values())))
            for kind in KINDS
            if kind not in found and i < len(guesses[kind]) and guesses[kind][i] not in tried]
    pages += await load_all(rest[: MAX_REQUESTS - len(first)])
    # Linked pages first, then guesses, so callers that take the first relevant page prefer links.
    return sorted(pages, key=lambda p: p.discovered_via != "link")
