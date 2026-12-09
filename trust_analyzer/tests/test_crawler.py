from trust_analyzer.crawler import discover_links, page_text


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
