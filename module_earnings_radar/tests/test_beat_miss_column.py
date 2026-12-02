"""The Beat/miss 8Q column (avo, 2 Dec 2026, the mock): the last eight quarters' EPS surprise from
``earnings_reported``, oldest left, the newest run, and the non-GAAP label."""
from __future__ import annotations

from types import SimpleNamespace

from revenuechaser.module_earnings_radar import report


def _q(period, surprise, source="uw/earnings"):
    return {"period_end": period, "eps_reported": 0.4, "eps_estimate": 0.35, "surprise_pct": surprise,
            "source": source}


def test_the_strip_is_oldest_left_and_the_run_counts_the_newest_same_tone():
    card = SimpleNamespace(beat_history=[_q("2026-07-31", 2.8), _q("2026-04-30", 14.3), _q("2026-01-31", 6.3),
                                         _q("2025-10-31", -14.6), _q("2025-07-31", 0.0)])
    html = report._beat_miss_cell(card)
    assert html.index(">+0<") < html.index(">-15<") < html.index(">+3<")      # oldest first, newest last
    assert "3 beat" in html and "non-GAAP" in html and "uw/earnings" in html


def test_no_history_is_a_dash_not_a_zero():
    assert "No reported-EPS history" in report._beat_miss_cell(SimpleNamespace(beat_history=[]))


def test_the_column_is_registered_with_its_cell():
    assert any(col[0] == "beatMiss" for col in report._COLUMNS)
