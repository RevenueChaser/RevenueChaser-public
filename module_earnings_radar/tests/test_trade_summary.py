"""Tests for Phase 1B trade summary helpers (edge, liquidity, trade read, attention)."""
from datetime import date

import pytest

from revenuechaser.module_earnings_radar.pipeline import (
    _attention_score, _compute_edge, _liquidity_label, _straddle_payoff_median, _trade_read,
)


class TestLiquidityLabel:
    def test_excellent(self):
        assert _liquidity_label(20000, 20000) == "Excellent"

    def test_tradeable(self):
        assert _liquidity_label(1000, 500) == "Tradeable"

    def test_thin(self):
        assert _liquidity_label(100, 100) == "Thin"

    def test_an_unknown_open_interest_is_not_thin(self):
        assert _liquidity_label(20000, None) == _liquidity_label(500, None) == "N/A"
        assert _liquidity_label(499, None) == "Thin", "the volume alone is thin"
        assert _liquidity_label(20000, 0) == "Thin", "a stored 0 is a 0"


class TestComputeEdge:
    def test_edge_ratio(self):
        hist = [
            {"report_date": "2026-05-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.05},
            {"report_date": "2026-02-01", "actual_eps": 0.1, "post_earnings_move_1d": -0.03},
            {"report_date": "2025-11-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.04},
        ]
        median, ratio = _compute_edge(hist, 10.0)
        assert median == 4.0
        assert abs(ratio - 0.4) < 1e-9

    def test_insufficient_actuals(self):
        hist = [{"report_date": "2026-05-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.05}]
        median, ratio = _compute_edge(hist, 10.0)
        assert median is None and ratio is None

    def test_no_implied(self):
        hist = [
            {"report_date": "2026-05-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.05},
            {"report_date": "2026-02-01", "actual_eps": 0.1, "post_earnings_move_1d": -0.03},
            {"report_date": "2025-11-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.04},
        ]
        median, ratio = _compute_edge(hist, 0)
        assert median is None and ratio is None

    def test_median_absolute_not_signed(self):
        hist = [
            {"report_date": "2026-05-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.12},
            {"report_date": "2026-02-01", "actual_eps": 0.1, "post_earnings_move_1d": -0.12},
            {"report_date": "2025-11-01", "actual_eps": 0.1, "post_earnings_move_1d": 0.01},
        ]
        median, _ = _compute_edge(hist, 10.0)
        assert median == 12.0


def _prints(field, values):
    """Four completed prints, newest first, carrying ``field`` (a decimal fraction, as the tape stores it)."""
    days = ["2026-05-01", "2026-02-01", "2025-11-01", "2025-08-01"]
    return [{"report_date": d, "actual_eps": 0.1, field: v} for d, v in zip(days, values)]


def test_edge_median_of_four_prints_is_the_mean_of_the_two_middle_moves():
    """#2128: with 4 prints the median is (2 + 10) / 2, not the upper middle value 10."""
    median, ratio = _compute_edge(_prints("post_earnings_move_1d", [0.01, -0.11, 0.02, 0.10]), 10.0)
    assert median == pytest.approx(6.0)
    assert ratio == pytest.approx(0.6)


def test_straddle_payoff_median_of_four_prints_is_the_mean_of_the_two_middle_payoffs():
    """#2128: payoffs -4, 1, 3, 20 % have the median 2.0, not the upper middle value 3.0."""
    assert _straddle_payoff_median(_prints("long_straddle_1d", [0.20, -0.04, 0.03, 0.01])) == pytest.approx(2.0)


class TestTradeRead:
    def test_avoid_binary(self):
        assert _trade_read(20, 60, True, "Excellent") == "AVOID"

    def test_avoid_thin(self):
        assert _trade_read(20, 60, False, "Thin") == "AVOID"

    def test_bullish(self):
        assert _trade_read(20, 60, False, "Excellent") == "BULLISH"

    def test_bearish(self):
        assert _trade_read(-20, 60, False, "Tradeable") == "BEARISH"

    def test_neutral(self):
        assert _trade_read(5, 60, False, "Excellent") == "NEUTRAL"

    def test_watch_low_confidence(self):
        assert _trade_read(20, 30, False, "Excellent") == "WATCH"


class TestAttentionScore:
    def test_today_leading_excellent(self):
        today = date.today()
        # 0.35*100 + 0.25*100 + 0.20*100 + 0.10*50 (rotation neutral, D1) + 0.10*100 = 95
        assert _attention_score(100, 100, "Excellent", "LEADING", today) == 95.0

    def test_low_everything(self):
        today = date.today()
        # 0.35*0 + 0.25*0 + 0.20*20 + 0.10*50 + 0.10*100 = 4 + 5 + 10 = 19
        assert _attention_score(0, 0, "Thin", "LAGGING", today) == 19.0

    def test_far_future_proximity_zero(self):
        future = date.today().replace(year=date.today().year + 1)
        # 0.35*100 + 0.25*0 + 0.20*100 + 0.10*50 + 0.10*0 = 35 + 20 + 5 = 60
        assert _attention_score(100, 0, "Excellent", "LEADING", future) == 60.0

    def test_rotation_quadrant_is_neutral_d1(self):
        today = date.today()
        assert _attention_score(50, 50, "Tradeable", "LEADING", today) == \
            _attention_score(50, 50, "Tradeable", "LAGGING", today)
