"""The RS rating and the direction rule are described as what they are (Swing review findings 5 and 6, PR 6).

5: the RS rating is a percentile, among the names this scan scored, of the 12-month return against SPY, and since
#65 it ranks (a quality point) without deciding Minervini; Settings called it a "floor" and config "percentile vs
SPY". 6: for a Minervini pass the direction rule's "50-day MA at or above the 200-day MA" is already implied (50 >
150 > 200), so only its 3-month return half adds anything there; the board now says so.
"""
from __future__ import annotations

from revenuechaser.core import board_settings as bs
from revenuechaser.module_settings import boards
from revenuechaser.module_swing_potential import pipeline, report

B = "module_swing_potential"

#: One name that passes every rule, so the page draws its groups.
ROW = {"ticker": "AAA", "name": "Alpha", "market_cap": 1e9, "sector": "Technology",
       "industry": "Software - Application", "themes": ["Software"], "earnings_date": 1790000000.0,
       "ind": {"price": 100.0, "sma50": 95.0, "sma150": 90.0, "sma200": 80.0,
               "sma200_prev_1m": 78.0, "sma150_prev_1m": 88.0,
               "above_52w_low_pct": 1.5, "within_52w_high_pct": 0.99,
               "vol_ratio": 2.0, "rs_vs_spy_3m": 0.05, "rs_vs_spy_12m": 0.10,
               "ema10": 96.0, "ema20": 92.0, "ema10_prev": 90.0, "ema20_prev": 88.0,
               "move_max_1_3m": 0.35, "adr_pct": 0.04, "atr14": 2.0, "range_recent": 0.02, "range_before": 0.03,
               "change_pct": 0.01, "ret_3m": 0.10, "mom_12_1": 0.30, "consistency_6m": 0.8}}


def test_settings_call_rs_a_ranking_percentile_not_a_floor(rawstore_tmp_db):
    label = next(r["label"] for r in bs.describe(B) if r["key"] == "RS_MIN")
    assert "floor" not in label and "among the scanned names" in label and "ranks only" in label
    line = next(p for p in boards._swing_params() if p.startswith("Relative strength"))
    assert "ranks only" in line


def test_the_settings_line_names_the_volume_window(rawstore_tmp_db):
    assert any("on one of the last 5 sessions" in p for p in boards._swing_params())


def test_the_board_says_what_the_rs_rating_is_and_where_direction_adds_something(rawstore_tmp_db):
    page = report.render_swing_dashboard(pipeline.build_payload([ROW], top_n=10))
    assert "percentile, among the names scanned, of the 12-month return vs SPY" in page
    assert "for a Minervini pass the first half is already implied" in page
