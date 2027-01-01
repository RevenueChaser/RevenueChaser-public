"""Fable review N1 (Earnings Radar, R6): the yield beta's 60-session window kept the last print's reaction day, and
one +/-20% gap moves an OLS slope a lot. docs/module_earnings_radar/redesign.md R6: "Earnings-gap days are dropped from beta". The
return that ends on a completed print's reaction session (core/reaction_anchor) now leaves both the beta and its
t-stat. Offline."""
from datetime import date, datetime, timedelta

import pytest

from revenuechaser.module_earnings_radar.pipeline import _gap_sessions, r6_beta, yield_beta_tstat
from revenuechaser.module_earnings_radar.rules.rule6_macro import yield_beta

GAP_DAY = "2026-01-20"   # day 15 of the series


def _series(n, duration):
    """n dated (stock, yield-percent) points whose OLS beta is exactly -duration (test_rule6_macro's shape)."""
    stock, yld, price, y = {}, {}, 100.0, 4.0
    for i in range(n):
        d = (date(2026, 1, 5) + timedelta(days=i)).isoformat()
        stock[d], yld[d] = price, y
        step = 0.10 * (0.5 + (i % 3) * 0.5)
        price *= 1.0 - duration * step / 100.0
        y += step
    return stock, yld


def _gapped():
    stock, yld = _series(n=40, duration=10.0)
    return {d: (p * 1.2 if d >= GAP_DAY else p) for d, p in stock.items()}, yld


def test_a_gap_day_bends_the_beta_until_it_is_left_out():
    stock, yld = _gapped()
    assert abs(yield_beta(stock, yld) + 10.0) > 1.0, "the +20% gap moves the slope"
    assert yield_beta(stock, yld, exclude={GAP_DAY}) == pytest.approx(-10.0, abs=0.05)


def test_a_gap_on_a_day_without_a_yield_is_left_out_too():
    """On a bond holiday (Veterans Day, Columbus Day) shares trade and the 10-year yield has no value: the return over that day
    holds the jump."""
    stock, yld = _gapped()
    del yld[GAP_DAY]
    assert abs(yield_beta(stock, yld) + 10.0) > 1.0
    assert yield_beta(stock, yld, exclude={GAP_DAY}) == pytest.approx(-10.0, abs=0.05)


def test_the_t_stat_reads_the_same_pairs():
    stock, yld = _gapped()
    beta = yield_beta(stock, yld, exclude={GAP_DAY})
    t_out = yield_beta_tstat(stock, yld, beta, exclude={GAP_DAY})
    t_in = yield_beta_tstat(stock, yld, beta)
    assert t_out is None or abs(t_out) > 1e6, "a (near) exact fit once the gap is out"
    assert t_in is not None and abs(t_in) < 1e3, "the gap's residual is in the error"


def test_r6_beta_drops_the_reaction_sessions_it_is_given():
    stock, yld = _gapped()
    bars = [{"date": d, "close": c} for d, c in stock.items()]
    beta, _ = r6_beta(bars, yld, {GAP_DAY})
    assert beta == pytest.approx(-10.0, abs=0.05)


BARS = [{"date": d, "close": 100.0} for d in ("2026-01-15", "2026-01-16", "2026-01-20", "2026-01-21")]
AFTER_CLOSE = datetime(2026, 1, 16, 21, 5)       # UTC, as EDGAR's times are stored: 16:05 in New York
BEFORE_OPEN = datetime(2026, 1, 16, 12, 0)       # 07:00


@pytest.mark.parametrize("days, accepted, dropped", [
    (["2026-01-16"], [AFTER_CLOSE], {"2026-01-20"}),                      # Friday evening: Tuesday, over the holiday
    ([date(2026, 1, 16)], [BEFORE_OPEN], {"2026-01-16"}),
    (["2026-01-16", "", None], [BEFORE_OPEN], {"2026-01-16"}),            # a card whose own report is still ahead
    (["2026-01-16"], [datetime(2026, 1, 16, 17, 0)], set()),              # 12:00: nothing says when the release came out
    (["2026-01-16"], [], set()),                                          # a foreign company files no 8-K
    (["2026-01-16"], None, set()),                                        # the times could not be read
    (["2025-10-16"], [datetime(2025, 10, 16, 21, 5)], set()),             # older than the window
])
def test_the_reaction_session_of_each_report_that_its_8k_settles(days, accepted, dropped):
    assert _gap_sessions(days, BARS, accepted) == dropped


def test_no_bars_drop_nothing():
    assert _gap_sessions(["2026-01-16"], [], [AFTER_CLOSE]) == set()
