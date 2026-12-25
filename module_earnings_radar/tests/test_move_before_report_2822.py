"""The expected move of a report that is out comes from the last option evening before it (#2822; avo, 25 Dec 2026).

On 24 Dec 2026 the newest evening's options ended the same day, the call plus put was near zero, and five companies whose
reports had just come out left the page at the 1.5 % gate. All rows here are made up."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import stored_inputs
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.module_earnings_radar.tests.test_liquidity_gate_alpaca import _row
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.tests import screener_fixture

NEWEST = date(2026, 12, 24)
WEEK, NEXT = date(2026, 12, 24), date(2026, 12, 31)


def _pair(ticker, session, expiry, call, put):
    return [{"session_date": session, "ticker": ticker, "option_symbol": f"{ticker}{expiry}{side}", "expiry": expiry,
             "strike": 100.0, "option_type": side, "bid": mid, "ask": mid, "spot": 100.0, "source": "thetadata",
             "source_as_of": session, "fetched_at": 1.0, "run_id": "r", "observed": True}
            for side, mid in (("call", call), ("put", put))]


def _newest(*tickers):
    """The newest evening: the week's options end that day and are worth next to nothing."""
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [
        _row(t, NEWEST, e, atm_call_mid=0.1 * n, atm_put_mid=0.1 * n)
        for t in tickers for n, e in enumerate((WEEK, NEXT), start=1)])


def _ask(cal):
    return stored_inputs.liquidity_rows(list(cal), cal, today=NEWEST)


def test_a_report_that_is_out_keeps_the_move_of_the_evening_before_it():
    _newest("OUT", "NEW")
    screener_fixture._write(tables.OPTION_QUOTE, [
        *_pair("OUT", date(2026, 12, 16), WEEK, 9.0, 9.0), *_pair("OUT", date(2026, 12, 17), WEEK, 4.0, 2.0),
        *_pair("OUT", date(2026, 12, 18), WEEK, 1.0, 1.0), *_pair("NEW", date(2026, 12, 23), NEXT, 9.0, 9.0)])
    got = _ask({"OUT": {"earnings_date": "2026-12-18", "report_time": "afterhours"},
                "NEW": {"earnings_date": "2026-12-28", "report_time": "afterhours"}})
    assert got["OUT"]["expected_move_perc"] == pytest.approx(0.85 * 0.06) and got["OUT"]["report_out"] is True
    assert got["OUT"]["call_volume"] == 800, "the volume is still the newest evening's"
    assert got["NEW"]["expected_move_perc"] == pytest.approx(0.85 * 0.004) and "report_out" not in got["NEW"]


def test_the_expiry_of_a_morning_reports_own_day_holds_its_move():
    _newest("OUT")
    screener_fixture._write(tables.OPTION_QUOTE, [*_pair("OUT", date(2026, 12, 17), date(2026, 12, 18), 3.0, 1.0),
                                                  *_pair("OUT", date(2026, 12, 17), WEEK, 4.0, 2.0)])
    got = {when: _ask({"OUT": {"earnings_date": "2026-12-18", "report_time": when}})["OUT"]["expected_move_perc"]
           for when in ("premarket", "afterhours")}
    assert got == {"premarket": pytest.approx(0.85 * 0.04), "afterhours": pytest.approx(0.85 * 0.06)}


@pytest.mark.parametrize("cal, filed", [
    ({"earnings_date": "2026-12-21"}, {"OUT": ["2026-12-18"]}),               # the calendar's day was a guess
    ({"earnings_date": "2026-12-23", "results_date": "2026-12-18"}, {}),      # the 10-Q's day; the results came earlier
])
def test_the_evening_is_before_the_day_the_results_were_filed(monkeypatch, cal, filed):
    monkeypatch.setattr(stored_inputs, "confirmed_reports", lambda days: filed)
    _newest("OUT")
    screener_fixture._write(tables.OPTION_QUOTE, [*_pair("OUT", date(2026, 12, 17), WEEK, 4.0, 2.0),
                                                  *_pair("OUT", date(2026, 12, 18), WEEK, 1.0, 1.0),
                                                  *_pair("OUT", date(2026, 12, 22), WEEK, 1.0, 1.0)])
    assert _ask({"OUT": cal})["OUT"]["expected_move_perc"] == pytest.approx(0.85 * 0.06)


def test_after_a_preliminary_result_the_expiry_still_holds_the_report(monkeypatch):
    """Only the preliminary 8-K of the 14th is stored yet: its evening, and not the expiry that ended before the report."""
    monkeypatch.setattr(stored_inputs, "confirmed_reports", lambda days: {"OUT": ["2026-12-14"]})
    _newest("OUT")
    screener_fixture._write(tables.OPTION_QUOTE, [*_pair("OUT", date(2026, 12, 11), date(2026, 12, 18), 1.0, 1.0),
                                                  *_pair("OUT", date(2026, 12, 11), WEEK, 4.0, 2.0)])
    got = _ask({"OUT": {"earnings_date": "2026-12-22", "report_time": "afterhours"}})
    assert got["OUT"]["expected_move_perc"] == pytest.approx(0.85 * 0.06)


def test_no_evening_before_the_report_leaves_the_move_out_and_a_broken_read_too(monkeypatch):
    _newest("OUT")
    cal = {"OUT": {"earnings_date": "2026-12-18", "report_time": "afterhours"}}
    assert _ask(cal)["OUT"]["report_out"] is True and "expected_move_perc" not in _ask(cal)["OUT"]

    def broken(*a, **k):
        raise RuntimeError("no store")
    monkeypatch.setattr(stored_inputs.market_read, "straddles_before", broken)
    assert "expected_move_perc" not in _ask(cal)["OUT"]


def test_the_gate_judges_the_evening_before_and_never_an_unknown_move_of_a_report_that_is_out():
    today = calendar.today_ny()
    newest = calendar.previous_trading_day(today - timedelta(days=1))
    report = calendar.previous_trading_day(newest - timedelta(days=1))
    before = calendar.previous_trading_day(report - timedelta(days=1))
    expiry = calendar.next_trading_day(today)
    coming = calendar.next_trading_day(expiry)
    ts = [f"T{i:02d}" for i in range(22)]
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [
        _row(t, newest, e, atm_call_mid=0.1, atm_put_mid=0.1) for t in ts for e in (expiry, calendar.next_trading_day(coming))])
    screener_fixture._write(tables.OPTION_QUOTE, [*_pair("T00", before, expiry, 4.0, 2.0), *_pair("T01", before, expiry, 0.5, 0.5)])
    cal = {t: {"earnings_date": (coming if t == "T03" else report).isoformat(), "report_time": "afterhours", "full_name": t}
           for t in ts}
    p = EarningsPipeline(ts, cal_meta=cal)
    p._dgs10_cache = {}
    p.preselect(set())
    assert p._filter_outcome["T00"] == ("passed", [])
    assert p._filter_outcome["T01"] == ("excluded", ["EM<1.5%"]), "small before the report too"
    assert p._filter_outcome["T02"] == ("passed", []), "no evening before it: unknown, not small"
    assert p._filter_outcome["T03"] == ("excluded", ["EM<1.5%"]), "a coming report is judged as before"
