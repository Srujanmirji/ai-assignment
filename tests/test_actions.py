import pytest

from actions import Action, detect_action


@pytest.mark.parametrize("message", [
    "share this", "Can you share this report?", "give me a link to this scan", "make it shareable please",
])
def test_share_requests(message):
    assert detect_action(message, "example.com") == Action("share")


@pytest.mark.parametrize("message", [
    "rescan", "scan again", "Please check again.", "run it again", "refresh the scan",
])
def test_rescan_requests(message):
    assert detect_action(message, "example.com") == Action("rescan")


def test_share_and_rescan_need_a_scan_to_act_on():
    assert detect_action("share this", None) is None
    assert detect_action("rescan", None) is None


@pytest.mark.parametrize("message, urls", [
    ("compare a.example.com and b.example.org", ["a.example.com", "b.example.org"]),
    ("is a.example.com or b.example.org safer?", ["a.example.com", "b.example.org"]),
    ("a.example.com vs b.example.org", ["a.example.com", "b.example.org"]),
])
def test_two_sites_with_comparing_words_are_compared(message, urls):
    assert detect_action(message, None) == Action("compare", urls)


def test_compare_with_one_site_uses_the_current_scan_as_the_other():
    assert detect_action("compare it with other.example.org", "example.com") == Action("compare", ["example.com", "other.example.org"])
    assert detect_action("how does other.example.org compare?", "example.com") == Action("compare", ["example.com", "other.example.org"])


def test_comparing_a_site_with_itself_is_not_a_comparison():
    assert detect_action("compare example.com", "example.com") is None


def test_several_links_without_comparing_words_are_all_checked():
    message = "Got this text: pay at https://pay.example.net/x or call back via https://help.example.org/"
    assert detect_action(message, None) == Action("links", ["https://pay.example.net/x", "https://help.example.org/"])


@pytest.mark.parametrize("message", ["why the score", "is example.org safe?", "hello", "scan example.org"])
def test_everything_else_is_left_to_the_normal_chat(message):
    assert detect_action(message, "example.com") is None


def test_a_long_question_that_mentions_sharing_is_not_an_action():
    assert detect_action("does this website share my personal data with advertisers or anyone else", "example.com") is None


def test_three_links_are_checked_even_if_the_message_says_which():
    action = detect_action("which is real: a.example.com b.example.org c.example.net", None)
    assert action is not None and action.kind == "links" and len(action.urls) == 3


@pytest.mark.parametrize("message", ["", "   ", "?!"])
def test_empty_messages_trigger_nothing(message):
    assert detect_action(message, "example.com") is None
