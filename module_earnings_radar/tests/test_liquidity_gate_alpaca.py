"""The Earnings Radar liquidity gate without UW (UW off since 7 Dec 2026).

Every calendar name takes the nightly Alpaca chain's sums (no UW screener since #1860) (``option_expiry_liquidity``,
``stored_inputs.liquidity_rows``): its volume, open interest and premium feed the gates, and the at-the-money
straddle of the first expiry that holds the report, times 0.85 as UW does, is its expected move. Before this
every such name was excluded as "no screener row" (8 Dec 2026: 47 calendar names, 2 cards, both watch-list names)."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import stored_inputs
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.tests import screener_fixture

PROV = {"source": "alpaca", "fetched_at": 1.0, "run_id": "r", "observed": True}


def _row(ticker, session, expiry, **over):
    out = {"session_date": session, "ticker": ticker, "expiry": expiry, "contracts": 10, "call_volume": 400,
           "put_volume": 300, "call_open_interest": 2000, "put_open_interest": 1000, "call_premium": 60_000.0,
           "put_premium": 40_000.0, "spot": 100.0, "atm_strike": 100.0, "atm_call_mid": 3.0, "atm_put_mid": 2.0,
           "source_as_of": session, **PROV}
    out.update(over)
    return out


def test_the_sums_cover_every_expiry_and_the_move_is_the_straddle_of_the_first_expiry_after_the_report():
    d = date(2026, 12, 8)
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [
        _row("AAA", d, date(2026, 12, 10), atm_call_mid=9.0, atm_put_mid=9.0),   # the report day: after close, no
        _row("AAA", d, date(2026, 12, 11)),
        _row("AAA", d, date(2027, 1, 15), atm_call_mid=20.0)])
    cal = {"AAA": {"earnings_date": "2026-12-10", "report_time": "afterhours"}}
    ans = stored_inputs.liquidity_rows(["AAA", "BBB"], cal, today=d)
    assert set(ans) == {"AAA"}
    a = ans["AAA"]
    assert (a["call_volume"], a["put_volume"], a["total_open_interest"]) == (1200, 900, 9000)
    assert (a["call_premium"], a["put_premium"]) == (180_000.0, 120_000.0)
    assert a["expected_move_perc"] == pytest.approx(0.0425), "0.85 x (3 + 2) / 100, the scale of UW's own number"
    pre = stored_inputs.liquidity_rows(["AAA"], {"AAA": {"earnings_date": "2026-12-10", "report_time": "premarket"}},
                                       today=d)
    assert pre["AAA"]["expected_move_perc"] == pytest.approx(0.153), "before the open the report day's own expiry holds the move"
    assert "expected_move_perc" not in stored_inputs.liquidity_rows(["AAA"], {}, today=d)["AAA"]


def test_a_session_older_than_the_calendar_lag_answers_nothing():
    old = date(2026, 12, 1)
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [_row("AAA", old, date(2026, 12, 11))])
    assert stored_inputs.liquidity_rows(["AAA"], {}, today=date(2026, 12, 8)) == {}


def test_a_calendar_name_passes_the_gates_on_the_stored_chain():
    today = calendar.today_ny()
    ts = [f"T{i:02d}" for i in range(22)]
    report = calendar.next_trading_day(calendar.next_trading_day(today))
    expiry = calendar.next_trading_day(report)
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [_row(t, today, expiry) for t in ts[:20]])
    cal = {t: {"earnings_date": report.isoformat(), "report_time": "afterhours", "full_name": t} for t in ts}
    p = EarningsPipeline(ts, cal_meta=cal)
    p._dgs10_cache = {}
    scoring = p.preselect(set())
    assert set(scoring[:20]) == set(ts[:20]) and set(scoring[20:]) == set(ts[20:])
    assert all(p._filter_outcome[t] == ("passed", []) for t in ts[:20])
    assert p._filter_outcome["T21"] == ("passed", ["no screener row"])
    assert p.input_sources["screener"] == {"alpaca": 20, "none": 2}


def test_a_chain_without_open_interest_is_unknown_not_thin():
    """#3211: the provider sent no open interest for a whole name; a stored 0, or a part of it, is still judged."""
    today = calendar.today_ny()
    report = calendar.next_trading_day(calendar.next_trading_day(today))
    expiry = calendar.next_trading_day(report)
    sides = {"NONE": (None, None), "ZERO": (0, 0), "PART": (150, None)}
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [
        _row(t, today, expiry, call_open_interest=c, put_open_interest=p) for t, (c, p) in sides.items()])
    ans = stored_inputs.liquidity_rows(sides, {}, today=today)
    assert {t: a["total_open_interest"] for t, a in ans.items()} == {"NONE": None, "ZERO": 0, "PART": 150}
    p = EarningsPipeline(list(sides), cal_meta={
        t: {"earnings_date": report.isoformat(), "report_time": "afterhours", "full_name": t} for t in sides})
    p._dgs10_cache = {}
    assert p.preselect(set()) == ["NONE"]
    assert p._filter_outcome["NONE"] == ("passed", [])
    assert p._filter_outcome["ZERO"] == p._filter_outcome["PART"] == ("excluded", ["OI"])


def test_the_expected_move_filter_reads_uws_scale():
    """A call plus put of 28 % of the spot is UW's 23.8 %: inside the 25 % limit. 30 % is 25.5 %: outside."""
    today = calendar.today_ny()
    ts = [f"T{i:02d}" for i in range(22)]
    report = calendar.next_trading_day(calendar.next_trading_day(today))
    expiry = calendar.next_trading_day(report)
    mids = {"T00": (14.0, 14.0), "T01": (15.0, 15.0), "T02": (0.85, 0.85)}      # the last is 1.7 %, UW's 1.445 %
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [
        _row(t, today, expiry, atm_call_mid=mids.get(t, (3.0, 2.0))[0], atm_put_mid=mids.get(t, (3.0, 2.0))[1])
        for t in ts])
    cal = {t: {"earnings_date": report.isoformat(), "report_time": "afterhours", "full_name": t} for t in ts}
    p = EarningsPipeline(ts, cal_meta=cal)
    p._dgs10_cache = {}
    p.preselect(set())
    assert p._filter_outcome["T00"] == ("passed", [])
    assert "EM>25%" in p._filter_outcome["T01"][1] and "EM<1.5%" in p._filter_outcome["T02"][1]
