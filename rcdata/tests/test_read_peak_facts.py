"""``read.peak_facts``: a name's close against its own stored history, for the Lifecycle board (#65)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import read

from . import prices_store


def _sessions(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if calendar.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = _sessions(date(2025, 9, 2), 260)


def _put(ticker, closes, *, days=DAYS, **extra):
    prices_store.put_bars([{"ticker": ticker, "session_date": d, "close": float(c), "volume": 10.0, **extra}
                           for d, c in zip(days, closes)], replace=False)


def _one(ticker, session, **kw):
    return read.peak_facts([ticker], session, **kw)[ticker.upper()]


def test_nothing_stored_or_asked_is_no_rows():
    assert read.peak_facts(["AAA"], DAYS[0]) == {}
    assert read.peak_facts([], DAYS[0]) == {} and read.peak_facts(["AAA"], None) == {}


def test_peak_trough_and_the_latest_of_equal_days():
    _put("AAA", [50, 100, 100, 60, 20, 20, 30])
    f = _one("aaa", DAYS[6])
    assert (f["peak"], f["peak_session"]) == (100, DAYS[2])
    assert (f["trough"], f["trough_session"]) == (20, DAYS[5])
    assert (f["close"], f["session_date"], f["bars"], f["first_session"]) == (30, DAYS[6], 7, DAYS[0])
    assert (f["close_1d"], f["close_1w"], f["dollar_volume"]) == (20, 100, pytest.approx(10 * 380 / 7))
    assert f["sma150"] is None and f["sma200"] is None and f["high252"] is None


def test_no_bar_after_the_session_is_read():
    """The answer for a past session stays what that day gave: a later peak, low or bar changes nothing."""
    _put("AAA", [100, 60, 20, 30])
    before = _one("AAA", DAYS[3])
    _put("AAA", [500, 490, 1], days=DAYS[4:7])
    assert _one("AAA", DAYS[3]) == before
    assert _one("AAA", DAYS[6])["peak"] == 500


def test_a_peak_on_the_newest_bar_has_no_trough():
    _put("AAA", [10, 20, 30])
    f = _one("AAA", DAYS[2])
    assert f["peak_session"] == DAYS[2] and f["trough"] is None and f["trough_session"] is None


def test_a_split_moves_neither_the_peak_nor_the_fall():
    _put("AAA", [100, 90, 10, 9])
    prices_store.put_action("AAA", DAYS[2], "split", 4.0)
    f = _one("AAA", DAYS[3])
    assert f["peak"] == 25 and f["close"] == 9 and f["tr_ratio"] == pytest.approx(9 / 25)


def test_dividends_are_counted_in_the_total_return_ratio_only():
    _put("AAA", [100, 100, 40, 40])
    prices_store.put_action("AAA", DAYS[2], "dividend", 50.0)
    f = _one("AAA", DAYS[3])
    assert f["close"] / f["peak"] == pytest.approx(0.4)
    assert f["tr_ratio"] == pytest.approx(0.8)          # half of the price was paid out


@pytest.mark.parametrize("closes, peak, trough, odd", [
    ([50, 51, 900, 50, 20, 30], 51, 20, 1),             # a bad print is no peak
    ([50, 51, 52, 1, 30, 32], 52, 30, 1),               # nor a trough
    ([50, 80, 78, 20, 30, 32], 80, 20, 0),              # a real top and a real low stand
    ([50, 51, 900, 890, 20, 30], 900, 20, 0),           # two days in a row are a price
])
def test_a_one_day_print_is_neither_peak_nor_trough(closes, peak, trough, odd):
    _put("AAA", closes)
    f = _one("AAA", DAYS[5])
    assert (f["peak"], f["trough"], f["spikes"]) == (peak, trough, odd)


def test_shares_listed_again_after_a_long_hole_start_a_new_history():
    late = _sessions(DAYS[2] + timedelta(days=120), 3)
    _put("AAA", [500, 400, 5])
    _put("AAA", [30, 19, 25], days=late)       # 30 is far over both 5 and 19, but 5 is another share
    f = _one("AAA", late[2])
    assert (f["peak"], f["trough"], f["bars"], f["relisted"]) == (30, 19, 3, late[0])
    assert _one("AAA", late[2], relisted_days=400)["peak"] == 500


def test_a_carried_forward_row_is_no_bar():
    _put("AAA", [100, 40, 50])
    _put("AAA", [1], days=DAYS[3:4], open=None, volume=None)
    f = _one("AAA", DAYS[3])
    assert f["session_date"] == DAYS[2] and f["trough"] == 40


def test_averages_and_the_year_high_end_on_the_session():
    closes = [300 - k for k in range(260)]
    _put("AAA", closes)
    f = _one("AAA", DAYS[259])
    assert f["sma150"] == pytest.approx(sum(closes[-150:]) / 150)
    assert f["sma200"] == pytest.approx(sum(closes[-200:]) / 200)
    assert f["sma200_before"] == pytest.approx(sum(closes[-221:-21]) / 200)
    assert f["high252"] == closes[-252]


@pytest.mark.parametrize("odd", [1200, 1])
@pytest.mark.parametrize("at", [250, 200])          # in the last 21 days, or in all three averages
def test_the_averages_and_the_year_high_pass_over_a_bad_print_too(odd, at):
    closes = [100] * 5 + [10] * 5 + [12] * 250
    closes[at] = odd
    _put("AAA", closes)
    f = _one("AAA", DAYS[259])
    assert (f["sma150"], f["sma200"], f["sma200_before"], f["high252"]) == (12, 12, 12, 12)
    assert (f["peak"], f["trough"], f["spikes"]) == (100, 10, 1)


def test_a_spin_off_after_the_peak_is_named():
    _put("AAA", [50, 100, 40, 45])
    prices_store.put_action("AAA", DAYS[2], "split", 1.0, applied=False)
    con = prices_store._connect()
    try:
        con.execute("UPDATE corporate_action SET action = 'spin_off', action_type = 'spin_off', ratio = NULL")
    finally:
        con.close()
    assert _one("AAA", DAYS[3])["spin_off"] == DAYS[2]
    assert _one("AAA", DAYS[1])["spin_off"] is None


def test_the_spike_factor_must_be_above_one():
    with pytest.raises(ValueError):
        read.peak_facts(["AAA"], DAYS[0], spike=1.0)
