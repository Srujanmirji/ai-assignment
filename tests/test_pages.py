import re

import pytest
from fastapi.testclient import TestClient

import app as app_module
from crawler import is_about_kind

client = TestClient(app_module.app)
KINDS = ("privacy", "terms", "about", "contact")


def visible_text(html: str) -> tuple[str, str]:
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return title.lower(), re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).lower()


@pytest.mark.parametrize("kind", KINDS)
def test_each_policy_page_is_served_as_html_and_recognised_by_our_own_scanner(kind: str) -> None:
    response = client.get(f"/{kind}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    title, text = visible_text(response.text)
    assert is_about_kind(kind, title, text), f"/{kind} would not count as a {kind} page"


def test_pages_link_to_each_other_and_say_how_to_get_in_touch() -> None:
    contact = client.get("/contact").text
    assert "github.com/Srujanmirji/ai-assignment/issues" in contact
    for kind in KINDS:
        assert f'href="/{kind}"' in client.get("/about").text


def test_privacy_policy_discloses_the_third_parties_the_app_really_uses() -> None:
    text = client.get("/privacy").text.lower()
    for processor in ("groq", "vercel", "upstash"):
        assert processor in text
    assert "cookie" in text


def test_unknown_page_is_still_a_404() -> None:
    assert client.get("/privacy-policy-of-someone-else").status_code == 404


@pytest.mark.parametrize("kind", ["privacy", "terms"])
def test_legal_pages_show_their_update_date(kind: str) -> None:
    assert "Last updated" in client.get(f"/{kind}").text


def test_privacy_policy_explains_shared_reports() -> None:
    text = client.get("/privacy").text
    assert "Shared reports" in text and "30 days" in text


def test_policy_pages_are_not_part_of_the_api_schema() -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert not {f"/{kind}" for kind in KINDS} & set(paths)
