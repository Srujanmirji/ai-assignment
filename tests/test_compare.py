import copy

from compare import compare_reports


def variant(report, score, grade, **status_by_id):
    other = copy.deepcopy(report)
    other.domain, other.score, other.grade = "other.example", score, grade
    for finding in other.findings:
        if finding.id in status_by_id:
            finding.status, finding.points = status_by_id[finding.id]
    return other


def test_the_higher_score_wins_and_the_summary_says_by_how_much(report):
    other = variant(report, report.score - 12, "C")
    result = compare_reports(report, other)
    assert result["winner"] == "a"
    assert "12 points" in result["summary"] and "example.com" in result["summary"]


def test_equal_scores_are_a_tie(report):
    result = compare_reports(report, variant(report, report.score, report.grade))
    assert result["winner"] == "tie"
    assert "same score" in result["summary"]


def test_lists_only_checks_that_differ_biggest_gap_first(report):
    other = variant(report, 60, "C", tls=("fail", 0), **{"header-hsts": ("fail", 0)})
    ids = [row["id"] for row in compare_reports(report, other)["differences"]]
    assert ids[:2] == ["tls", "header-hsts"]
    assert "https" not in ids  # identical in both reports


def test_category_rows_show_each_side_and_who_is_ahead(report):
    other = variant(report, 60, "C", tls=("fail", 0))
    transport = next(c for c in compare_reports(report, other)["categories"] if c["id"] == "transport")
    assert transport["edge"] == "a" and transport["a"]["earned"] > transport["b"]["earned"]


def test_identical_reports_have_no_differences(report):
    assert compare_reports(report, copy.deepcopy(report))["differences"] == []


def test_the_second_site_can_win(report):
    assert compare_reports(report, variant(report, report.score + 1, "A"))["winner"] == "b"


def test_a_one_point_gap_is_singular(report):
    summary = compare_reports(report, variant(report, report.score - 1, report.grade))["summary"]
    assert "1 point ahead" in summary


def test_chat_reply_quotes_only_the_biggest_differences(report):
    from compare import compare_reply
    other = variant(report, 40, "F", tls=("fail", 0), https=("fail", 0), **{"header-hsts": ("fail", 0)})
    reply = compare_reply(compare_reports(report, other), report, other, limit=2)
    assert len(reply.splitlines()) == 3


def test_checks_missing_from_one_report_are_not_listed(report):
    other = copy.deepcopy(report)
    other.findings = [f for f in other.findings if f.id != "tls"]
    assert "tls" not in [row["id"] for row in compare_reports(report, other)["differences"]]
