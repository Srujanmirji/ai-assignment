import pytest

from links import MAX_LINKS, extract_links


def test_pulls_distinct_sites_from_a_message_in_order():
    text = "Your parcel is held. Pay at https://post-fee.example.com/pay?id=7 or visit royalmail-track.co.uk today. " \
           "Details: https://post-fee.example.com/other"
    assert extract_links(text) == ["https://post-fee.example.com/pay?id=7", "royalmail-track.co.uk"]


def test_ignores_email_addresses_and_trailing_punctuation():
    assert extract_links("Mail help@example.com or see example.org/faq.") == ["example.org/faq"]


def test_caps_how_many_sites_are_scanned():
    text = " ".join(f"https://site{i}.example.net/" for i in range(MAX_LINKS + 4))
    assert len(extract_links(text)) == MAX_LINKS


@pytest.mark.parametrize("text", ["", "no links here at all", "version 3.2 released"])
def test_text_without_links_gives_nothing(text):
    assert extract_links(text) == []


def test_www_and_bare_host_count_as_one_site():
    assert extract_links("https://www.example.net/a then example.net/b") == ["https://www.example.net/a"]


def test_hosts_are_matched_case_insensitively():
    assert len(extract_links("Example.NET/a and example.net/b")) == 1


def test_reply_says_how_many_links_were_left_out():
    from links import links_reply
    results = [{"url": "a", "ok": False, "error": "blocked"}]
    assert "3 more links were not checked" in links_reply(results, 3)


def test_reply_uses_singular_wording_for_one_skipped_link():
    from links import links_reply
    results = [{"url": "a", "ok": False, "error": "blocked"}]
    assert "1 more link was not checked" in links_reply(results, 1)


def test_reply_explains_a_link_that_could_not_be_scanned():
    from links import links_reply
    reply = links_reply([{"url": "http://bad.example", "ok": False, "error": "refused"}], 0)
    assert "`http://bad.example`: could not be scanned (refused)" in reply


def test_reply_singles_out_the_lowest_scoring_risky_site():
    from links import links_reply
    def result(domain, score, grade):
        return {"url": domain, "ok": True, "report": {"domain": domain, "score": score, "grade": grade}}
    reply = links_reply([result("fine.example", 90, "A"), result("shady.example", 20, "F")], 0)
    assert "Treat `shady.example` with the most caution" in reply
