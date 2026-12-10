import asyncio

import crawler
from crawler import discover_links, page_text
from safety import FetchResult

HTML = """
<html><head><title>Acme — Home</title><script>var x=1</script></head>
<body>
  <a href="/privacy-policy">Privacy</a>
  <a href="/terms">Terms of Service</a>
  <a href="https://acme.com/about-us">About us</a>
  <a href="mailto:hi@acme.com">Mail</a>
  <a href="https://other.com/privacy">Partner privacy</a>
  <a href="/whitepaper.pdf">Download</a>
</body></html>
"""


def test_discover_links_maps_kinds_and_stays_on_site() -> None:
    found = discover_links("https://acme.com/", HTML, "acme.com")
    assert found["privacy"] == "https://acme.com/privacy-policy"
    assert found["terms"] == "https://acme.com/terms"
    assert found["about"] == "https://acme.com/about-us"
    assert "contact" not in found
    assert all("other.com" not in url for url in found.values())


def test_page_text_strips_markup() -> None:
    title, text = page_text("<html><title>T</title><style>.x{}</style><body><p>Hello there</p></body></html>")
    assert title == "T"
    assert "Hello there" in text
    assert ".x" not in text


# ---- crawl_site -------------------------------------------------------------

PRIVACY_TEXT = "Privacy policy. " + "We collect personal data and explain your privacy rights here. " * 5
FILLER = "Welcome to Acme, makers of fine anvils and other products for discerning coyotes. " * 4


def _html(title: str, body: str) -> str:
    return f"<html><head><title>{title}</title></head><body><p>{body}</p></body></html>"


def _crawl(monkeypatch, routes: dict[str, str | tuple[str, str]], home_html: str) -> tuple[list, list[str]]:
    """routes maps URL -> html, or URL -> (final_url, html) for a redirect. Anything else is a 404."""
    requested: list[str] = []

    async def fake_fetch(url: str, **kwargs) -> FetchResult:
        requested.append(url)
        if url not in routes:
            return FetchResult(url=url, final_url=url, status=404, content_type="text/html", body=_html("Not found", "x"))
        route = routes[url]
        final, body = route if isinstance(route, tuple) else (url, route)
        return FetchResult(url=url, final_url=final, status=200, content_type="text/html", body=body)

    monkeypatch.setattr(crawler, "safe_fetch", fake_fetch)
    home = FetchResult(url="https://acme.com", final_url="https://acme.com/", status=200,
                       content_type="text/html", body=home_html)
    return asyncio.run(crawler.crawl_site("https://acme.com", home, home_html)), requested


def _relevant(pages: list, kind: str) -> list:
    return [p for p in pages if p.kind == kind and p.relevant]


def test_later_guess_paths_are_tried_when_the_first_fails(monkeypatch) -> None:
    home = _html("Acme", FILLER)
    pages, requested = _crawl(monkeypatch, {"https://acme.com/legal/privacy": _html("Privacy", PRIVACY_TEXT)}, home)
    assert [p.url for p in _relevant(pages, "privacy")] == ["https://acme.com/legal/privacy"]
    assert len(requested) <= crawler.MAX_REQUESTS
    assert len(requested) == len(set(requested))


def test_crawl_stays_bounded_when_nothing_exists(monkeypatch) -> None:
    pages, requested = _crawl(monkeypatch, {}, _html("Acme", FILLER))
    assert len(requested) <= crawler.MAX_REQUESTS
    assert not any(p.relevant for p in pages)


def test_soft_404_shell_does_not_count_as_a_policy(monkeypatch) -> None:
    home = _html("Acme", FILLER)
    shell = _html("Acme", "Loading the Acme application. " * 10)
    routes = {f"https://acme.com{path}": shell for paths in crawler.GUESS_PATHS.values() for path in paths}
    pages, _ = _crawl(monkeypatch, routes, home)
    assert not any(p.relevant for p in pages)


def test_guess_redirecting_to_homepage_does_not_count(monkeypatch) -> None:
    home = _html("Acme privacy first", PRIVACY_TEXT)
    routes = {f"https://acme.com{path}": ("https://acme.com/", home) for path in crawler.GUESS_PATHS["privacy"]}
    pages, _ = _crawl(monkeypatch, routes, home)
    assert _relevant(pages, "privacy") == []


def test_guess_serving_the_homepage_body_does_not_count(monkeypatch) -> None:
    home = _html("Acme privacy first", PRIVACY_TEXT)
    pages, _ = _crawl(monkeypatch, {"https://acme.com/privacy": home}, home)
    assert _relevant(pages, "privacy") == []


def test_linked_page_must_be_about_its_kind_else_guesses_are_tried(monkeypatch) -> None:
    home = _html("Acme", FILLER + '<a href="/photos">Photos</a><a href="/legal-stuff">Privacy</a>')
    routes = {
        "https://acme.com/legal-stuff": _html("Acme", FILLER),
        "https://acme.com/privacy-policy": _html("Privacy policy", PRIVACY_TEXT),
    }
    pages, _ = _crawl(monkeypatch, routes, home)
    assert [p.url for p in _relevant(pages, "privacy")] == ["https://acme.com/privacy-policy"]
    assert [p.discovered_via for p in pages if p.url == "https://acme.com/legal-stuff"] == ["link"]


def test_discover_links_reads_footer_link_text() -> None:
    html = """
      <a href="/gp/help/display.html?nodeId=1">Conditions of Use</a>
      <a href="/gp/help/display.html?nodeId=2">Privacy Notice</a>
      <a href="/photos">Photos</a>
      <a href="/corp/imprint">Imprint</a>
      <a href="/policies">Legal</a>
    """
    found = discover_links("https://acme.com/", html, "acme.com")
    assert found["terms"].endswith("nodeId=1")
    assert found["privacy"].endswith("nodeId=2")
    assert found["about"] == "https://acme.com/corp/imprint"
    assert "photos" not in " ".join(found.values())


# ---- review regressions -----------------------------------------------------

FOOTER = ("Privacy Policy. Privacy settings. Your privacy choices. Terms of Service. Terms and Conditions. "
          "Terms of sale. About. Company. Team. Contact. Support. Contact sales.")
ALL_GUESSES = [f"https://acme.com{path}" for paths in crawler.GUESS_PATHS.values() for path in paths]


def test_soft_404_inside_site_chrome_does_not_count(monkeypatch) -> None:
    not_found = _html("Page not found | Acme", "404 - Page not found. " + FILLER + FOOTER)
    pages, _ = _crawl(monkeypatch, dict.fromkeys(ALL_GUESSES, not_found), _html("Acme", FILLER))
    assert not any(p.relevant for p in pages)


def test_soft_404_named_only_in_its_heading_does_not_count(monkeypatch) -> None:
    not_found = f"<html><head><title>Acme</title></head><body><h1>Page not found</h1><p>{FILLER + FOOTER}</p></body></html>"
    pages, _ = _crawl(monkeypatch, dict.fromkeys(ALL_GUESSES, not_found), _html("Acme", FILLER))
    assert not any(p.relevant for p in pages)


def test_guessed_page_gets_no_credit_for_keywords_in_shared_chrome(monkeypatch) -> None:
    home = _html("Acme", FILLER + FOOTER)
    shell = _html("Acme", "Nothing to see at this address. " * 5 + FOOTER)
    routes = dict.fromkeys(ALL_GUESSES, shell) | {"https://acme.com/legal/privacy": _html("Acme", PRIVACY_TEXT + FOOTER)}
    pages, _ = _crawl(monkeypatch, routes, home)
    assert [p.url for p in pages if p.relevant] == ["https://acme.com/legal/privacy"]


def test_linked_not_found_page_does_not_count(monkeypatch) -> None:
    home = _html("Acme", FILLER + '<a href="/privacy-notice">Privacy</a>')
    routes = {"https://acme.com/privacy-notice": _html("404 Not Found", "This privacy page is gone. " * 6 + FOOTER)}
    pages, _ = _crawl(monkeypatch, routes, home)
    assert _relevant(pages, "privacy") == []


def test_discover_links_ignores_teaser_sentences_and_keeps_the_best_match() -> None:
    html = """
      <a href="/success-stories/building-a-cli/">Thanks to the flexibility of Python and the powerful
         ecosystem, the team got all the help and support it needed</a>
      <a href="/help">Help</a>
      <a href="/about/help/">Help &amp; General Contact</a>
      <a href="/legal">Legal</a>
      <a href="/terms-and-conditions">Terms</a>
    """
    found = discover_links("https://acme.com/", html, "acme.com")
    assert found["contact"] == "https://acme.com/about/help/"
    assert found["terms"] == "https://acme.com/terms-and-conditions"


def test_public_page_record_bounds_title_evidence_without_changing_relevance_input():
    from crawler import PageRecord

    original = "Policy " * 200
    page = PageRecord(url="https://example.com/privacy", kind="privacy", status=200, title=original)
    assert page.title == original
    assert page.as_dict()["title"] == original[:240] + "…"
