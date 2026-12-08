"""The Earnings Radar liquidity gate without UW (UW off since 7 Dec 2026).

A calendar name UW has no screener row for takes the nightly Alpaca chain's sums (``option_expiry_liquidity``,
``stored_inputs.liquidity_rows``): its volume, open interest and premium feed the gates, and the at-the-money
straddle of the first expiry that holds the report is its expected move. Before this every such name was excluded
as "no screener row" (8 Dec 2026: 47 calendar names, 2 cards, both watch-list names)."""
from __future__ import annotations

from datetime import date

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import stored_inputs
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.module_earnings_radar.tests.test_screener_gap_e2 import _ScreenerUW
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
    assert a["expected_move_perc"] == (3.0 + 2.0) / 100.0
    pre = stored_inputs.liquidity_rows(["AAA"], {"AAA": {"earnings_date": "2026-12-10", "report_time": "premarket"}},
                                       today=d)
    assert pre["AAA"]["expected_move_perc"] == 0.18, "before the open the report day's own expiry holds the move"
    assert "expected_move_perc" not in stored_inputs.liquidity_rows(["AAA"], {}, today=d)["AAA"]


def test_a_session_older_than_the_calendar_lag_answers_nothing():
    old = date(2026, 12, 1)
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [_row("AAA", old, date(2026, 12, 11))])
    assert stored_inputs.liquidity_rows(["AAA"], {}, today=date(2026, 12, 8)) == {}


def test_a_name_uw_has_no_row_for_passes_the_gates_on_the_stored_chain():
    today = calendar.today_ny()
    ts = [f"T{i:02d}" for i in range(22)]
    report = calendar.next_trading_day(calendar.next_trading_day(today))
    expiry = calendar.next_trading_day(report)
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [_row(t, today, expiry) for t in ts[:20]])
    cal = {t: {"earnings_date": report.isoformat(), "report_time": "afterhours", "full_name": t} for t in ts}
    p = EarningsPipeline(ts, uw=_ScreenerUW({}, status="failed", error={"status": 401}), cal_meta=cal)
    p._dgs10_cache = {}
    scoring = p.preselect(set())
    assert set(scoring) == set(ts[:20])
    assert all(p._filter_outcome[t] == ("passed", []) for t in ts[:20])
    assert p._filter_outcome["T21"] == ("excluded", ["no screener row"])
    assert p.input_sources["screener"] == {"uw": 0, "alpaca": 20, "none": 2}
