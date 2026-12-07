"""NorthStar N3 (#1834): the Swing board shows the uniform scan line above its funnel, and its empty state says the
thresholds were not met rather than that nothing happened."""
from __future__ import annotations

from revenuechaser.core import funnel
from revenuechaser.module_swing_potential.pipeline import build_payload
from revenuechaser.module_swing_potential.report import render_swing_dashboard

S = funnel.step


def _payload():
    p = build_payload([], run_stats={})
    p["is_fixture"] = False
    p["data_as_of"] = "2025-12-04"
    p["funnel_steps"] = [S("universe", "Universe", 12, "start"),
                         S("no_bars", "No bars", 3, "drop", by_design=False),
                         S("passed_no_screen", "None", 9, "drop", by_design=True),
                         S("candidates", "Candidates", 0, "result")]
    return p


def test_the_scan_line_is_on_the_board():
    html = render_swing_dashboard(_payload())
    assert 'id="swing-scan-line"' in html
    assert "Data: close of 4 Dec 2025 · 0 shown of 12 scanned · 3 left out for a data gap" in html


def test_the_empty_state_says_threshold_not_met():
    html = render_swing_dashboard(_payload())
    assert "not that the market had no activity" in html
    assert "Scan a broader universe" not in html


def test_no_funnel_means_no_line():
    p = _payload()
    p["funnel_steps"] = None
    html = render_swing_dashboard(p)
    assert 'id="swing-scan-line"' not in html
    assert "not that the market had no activity" in html     # the empty state stands without the line
