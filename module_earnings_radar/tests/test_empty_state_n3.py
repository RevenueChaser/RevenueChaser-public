"""NorthStar N3 (#1834): a Fetch with no card says the gates were not met, not that no company reports."""
from revenuechaser.module_earnings_radar.report import export_html


def test_no_card_says_the_thresholds_were_not_met(tmp_path):
    stats = {"total": 30, "passed": 0, "bypassed": 0, "filtered": 30, "by_reason": {"OI": 30}, "excluded": []}
    html = export_html([], [], {}, filename=str(tmp_path / "e.html"), filter_stats=stats).read_text(encoding="utf-8")
    assert 'id="er-empty"' in html
    assert "none of the 30 calendar names passed the filter gates" in html
    assert "does not mean no company reports" in html


def test_no_stats_still_gets_the_line_without_a_count(tmp_path):
    html = export_html([], [], {}, filename=str(tmp_path / "e.html")).read_text(encoding="utf-8")
    assert 'id="er-empty"' in html and "calendar names" not in html
