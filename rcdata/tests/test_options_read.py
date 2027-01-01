"""The options read API (``rcdata.read``): what a board gets from ``options.duckdb``, with provenance and status, built
from the UW mock at the HTTP boundary and the fake IBKR gateway."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import ibkr_tws, unusual_whales
from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import ibkr_iv, uw_list, uw_screener

from .ibkr_fixture import FakeGateway
from .options_fixture import SESSION, UWOptions

AFTER_CLOSE = datetime(2026, 10, 26, 21, 0, tzinfo=timezone.utc)
NEXT = calendar.next_trading_day(SESSION)
LIQUID = {"call_volume": 400, "put_volume": 200, "total_open_interest": 5000, "call_premium": 80_000,
          "put_premium": 40_000}


@pytest.fixture(autouse=True)
def uw_env(monkeypatch):
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "test-key")
    monkeypatch.setattr(unusual_whales, "BASE", "https://uw.test/api")
    monkeypatch.setattr(unusual_whales, "_sleep", lambda s: None)
    monkeypatch.setattr(calendar, "_now", lambda: AFTER_CLOSE)


@pytest.fixture
def built(http_mock, monkeypatch):
    """SPX on the list; GOOD reports the next session and passes the gates; the IBKR year of SPX."""
    mock = UWOptions()
    mock.calendar[(NEXT, "premarket")] = ["GOOD"]
    mock.screener["GOOD"] = dict(LIQUID)
    http_mock.add("uw.test/api", mock)
    gw = FakeGateway(last_bar=SESSION)
    monkeypatch.setattr(ibkr_tws, "CONNECT", gw.connect)
    for name in (uw_list.NAME, uw_screener.NAME, ibkr_iv.NAME):
        assert base.run_request({"dataset": name, "params": {}}, sleep=lambda s: None)["result"] != "failed"
    return mock


def test_every_options_table_has_a_dataset_and_the_options_kind():
    from revenuechaser.rcdata.build.options import tables
    for name in tables.TABLES:
        assert read.KIND_OF_TABLE[name] == "options"
        assert read.DATASET_OF_TABLE[name] in (uw_list.NAME, uw_screener.NAME, "ibkr/far_contracts",
                                               "alpaca/option_chain", "ibkr/spx_chain", "thetadata/spx_chain",
                                               "thetadata/vix_chain", "thetadata/option_trades",
                                               "thetadata/report_option_days")


def test_no_options_file_yet_reads_as_no_rows():
    assert read.option_chain("SPX") == [] and read.option_screener(SESSION) == []


def test_the_chain_of_the_newest_session_comes_with_provenance_and_status(built):
    rows = read.option_chain("spx")
    assert rows and {r["session_date"] for r in rows} == {SESSION} and {r["ticker"] for r in rows} == {"SPX"}
    first = rows[0]
    for col in ("source", "source_as_of", "fetched_at", "run_id", "observed", "status"):
        assert col in first
    assert first["status"] == "changed" and first["observed"] is True
    assert [(r["expiry"], r["strike"], r["option_type"]) for r in rows] == sorted(
        (r["expiry"], r["strike"], r["option_type"]) for r in rows)
    assert read.option_chain("SPX", SESSION) == rows


def test_the_earnings_set_rows_carry_the_screener_dataset_s_status(built):
    ops.record_check(uw_screener.NAME, "failed", note="test")
    strikes = read.option_strikes("GOOD", SESSION, set_name="earnings")
    assert strikes and {r["status"] for r in strikes} == {"failed"}
    assert {r["status"] for r in read.option_strikes("SPX", SESSION)} == {"changed"}
    er = read.earnings_options(tickers=["good"])
    assert [(r["ticker"], r["report_date"], r["status"]) for r in er] == [("GOOD", NEXT, "failed")]


def test_iv_history_tells_the_observed_day_from_the_backfilled_year(built):
    rows = read.iv_history(["SPX"], days=30)
    by_source = {}
    for r in rows:
        by_source.setdefault(r["source"], []).append(r)
    assert {r["observed"] for r in by_source["uw"]} == {True} and len(by_source["uw"]) == 1
    assert {r["observed"] for r in by_source["ibkr"]} == {False} and len(by_source["ibkr"]) == 252
    assert {r["status"] for r in by_source["ibkr"]} == {"changed"}
    only = read.iv_history(["SPX"], start=SESSION, end=SESSION, days=30, source="ibkr")
    assert [(r["session_date"], r["source"]) for r in only] == [(SESSION, "ibkr")]


def test_prints_daily_expiries_and_the_screener(built):
    prints = read.option_prints("SPX", SESSION)
    assert len(prints) == 50 and prints[0]["executed_at"] > prints[-1]["executed_at"]
    assert {p["side"] for p in prints} == {"ask"}
    assert read.option_expiries("SPX", SESSION) and read.option_daily(["SPX"])[0]["ticker"] == "SPX"
    screener = read.option_screener(SESSION)
    assert [(r["ticker"], r["passes_gates"]) for r in screener] == [("GOOD", True)]
    assert read.option_screener(SESSION, passing_only=True) == screener


def test_each_read_is_counted_in_the_read_log(built):
    ops.read_log.flush()
    read.option_chain("SPX")
    read.iv_history(["SPX"])
    read.iv_history(["SPX"])
    ops.read_log.flush()
    reads = {r["table_name"]: r["reads"] for r in ops.rows("read_log") if r["process"] == "test"}
    assert reads["option_eod"] == 1 and reads["iv_daily"] == 2






def test_the_earnings_board_reads_r4_s_inputs_from_the_evening_set(built):
    """O1 = A (avo, 10 Nov 2026): the Earnings board reads the GEX levels, the strikes and the term structure of the
    evening's earnings set from this file, in the shapes its R4 code reads from UW; a list name has no such row."""
    from revenuechaser.module_earnings_radar import store_reads
    rows, note = store_reads.earnings_options(["good", "SPX"], latest=SESSION)
    assert set(rows) == {"GOOD"} and note["stored"] is True and note["source_as_of"] == SESSION.isoformat()
    good = rows["GOOD"]
    assert good["session_date"] == SESSION and good["report_date"] == NEXT
    assert good["gex_levels"] == {"call_wall": 110.0, "gamma_flip": 102.5, "gamma_magnet": 105.0, "put_wall": 95.0}
    assert good["strikes"] and all(r["call_gamma_oi"] == 1000.5 for r in good["strikes"])
    assert good["term"] and all(r["volatility"] == 0.3 and r["dte"] > 0 and r["date"] == SESSION.isoformat()
                                 and r["expiry"] for r in good["term"])


def test_an_evening_older_than_the_need_allows_is_not_read(built):
    from revenuechaser.module_earnings_radar import store_reads
    later = calendar.next_trading_day(calendar.next_trading_day(SESSION))
    rows, note = store_reads.earnings_options(["GOOD"], latest=later)
    assert rows == {} and note["stored"] is False


# ── the VIX chain (options 8) ────────────────────────────────────────────────────────────────────────────────────

VIX_SESSION = date(2026, 12, 18)
VIX_PRIOR = date(2026, 12, 17)


def _vix_row(session, expiry, strike, *, call_oi=0, put_oi=0, spot=18.5, dte_days=None):
    from revenuechaser.rcdata.build.options import tables
    return {
        "session_date": session, "expiry": expiry, "strike": float(strike), "dte": (expiry - session).days,
        "dte_days": (expiry - session).days if dte_days is None else dte_days, "spot": spot,
        "call_oi": call_oi, "put_oi": put_oi,
        "source": tables.THETADATA_VIX_CHAIN_SOURCE, "source_as_of": session, "fetched_at": 1.0,
        "run_id": "r1", "observed": True,
    }


def _write_vix(rows):
    from revenuechaser.rcdata.build.options import tables
    by_day = {}
    for row in rows:
        by_day.setdefault(row["session_date"], []).append(row)
    for day, day_rows in by_day.items():
        base.upsert_partition(day_rows, tables.VIX_CHAIN_EXPIRY_STRIKE.schema,
                              list(tables.VIX_CHAIN_EXPIRY_STRIKE.key),
                              tables.partition_path(tables.THETADATA_VIX_CHAIN_SOURCE,
                                                    "vix_chain_expiry_strike", day))


def _build_vix():
    from revenuechaser.rcdata.build.options import tables
    with serving.build("options") as b:
        counts = tables.build_tables(b.con, ["vix_chain_expiry_strike"])
        b.swap(counts)
    return counts


def test_no_vix_table_yet_reads_as_no_rows():
    assert read.vix_chain_expiry_strike(VIX_SESSION) == []
    assert read.vix_sessions() == [] and read.vix_sessions(2) == []
    assert read.vix_front_history(VIX_PRIOR) == []


def test_vix_chain_filters_by_calendar_dte_and_orders_by_expiry_and_strike():
    first = date(2027, 1, 20)
    later = date(2027, 1, 25)
    _write_vix([
        _vix_row(VIX_SESSION, later, 25.0),
        _vix_row(VIX_SESSION, first, 20.0),
        _vix_row(VIX_SESSION, first, 15.0),
        _vix_row(VIX_SESSION, VIX_SESSION, 18.0, dte_days=0),
    ])
    _build_vix()
    rows = read.vix_chain_expiry_strike(VIX_SESSION, min_dte_days=1, max_dte_days=40)
    assert [(r["expiry"], r["strike"]) for r in rows] == [(first, 15.0), (first, 20.0), (later, 25.0)]
    assert "status" in rows[0]
    narrower = read.vix_chain_expiry_strike(VIX_SESSION, min_dte_days=1, max_dte_days=35)
    assert [(r["expiry"], r["strike"]) for r in narrower] == [(first, 15.0), (first, 20.0)]
    only_zero = read.vix_chain_expiry_strike(VIX_SESSION, min_dte_days=0, max_dte_days=5)
    assert [(r["expiry"], r["strike"]) for r in only_zero] == [(VIX_SESSION, 18.0)]
    assert read.vix_chain_expiry_strike(VIX_PRIOR) == []


def test_vix_sessions_lists_newest_first_and_honours_the_limit():
    older = date(2026, 12, 16)
    expiry = date(2027, 1, 20)
    _write_vix([_vix_row(older, expiry, 15.0), _vix_row(VIX_PRIOR, expiry, 15.0),
                _vix_row(VIX_SESSION, expiry, 15.0)])
    _build_vix()
    assert read.vix_sessions() == [VIX_SESSION, VIX_PRIOR, older]
    assert read.vix_sessions(2) == [VIX_SESSION, VIX_PRIOR]
    assert read.vix_sessions(0) == []


def test_vix_front_history_takes_the_front_monthly_expiry_sums_and_session_spot():
    start = date(2026, 12, 14)
    weekly = date(2026, 12, 23)             # a Wednesday, but Jan 22 is not a third Friday: a weekly
    monthly = date(2027, 1, 20)             # 30 days before Fri 19 Feb 2027, the third Friday: the front monthly
    next_monthly = date(2027, 2, 17)        # 30 days before Fri 19 Mar 2027: a later monthly, not summed
    _write_vix([
        # The weekly is nearer and larger; the front monthly is still the one read.
        _vix_row(VIX_PRIOR, weekly, 15.0, call_oi=900, put_oi=900, spot=17.0),
        _vix_row(VIX_PRIOR, monthly, 15.0, call_oi=10, put_oi=2, spot=17.0),
        _vix_row(VIX_PRIOR, monthly, 20.0, call_oi=5, put_oi=3, spot=17.0),
        _vix_row(VIX_PRIOR, next_monthly, 15.0, call_oi=99, put_oi=99, spot=17.0),
        _vix_row(VIX_SESSION, weekly, 15.0, call_oi=800, put_oi=800, spot=18.5),
        _vix_row(VIX_SESSION, monthly, 15.0, call_oi=11, put_oi=4, spot=18.5),
        _vix_row(VIX_SESSION, monthly, 20.0, call_oi=7, put_oi=6, spot=18.5),
        _vix_row(VIX_SESSION, VIX_SESSION, 15.0, call_oi=1000, put_oi=1000, spot=18.5),
    ])
    _build_vix()
    rows = read.vix_front_history(start)
    assert [r["session_date"] for r in rows] == [VIX_PRIOR, VIX_SESSION]
    assert (rows[0]["expiry"], rows[0]["call_oi"], rows[0]["put_oi"], rows[0]["spot"]) == (monthly, 15, 5, 17.0)
    assert (rows[1]["expiry"], rows[1]["call_oi"], rows[1]["put_oi"], rows[1]["spot"]) == (monthly, 18, 10, 18.5)
    assert [r["session_date"] for r in read.vix_front_history(VIX_SESSION)] == [VIX_SESSION]


def test_vix_front_history_takes_a_holiday_moved_tuesday_monthly_and_skips_weekly_only_sessions():
    tuesday = date(2027, 2, 16)             # +31 days is Fri 19 Mar 2027, the third Friday: a moved monthly
    weekly_only = date(2026, 12, 16)
    _write_vix([
        _vix_row(VIX_SESSION, tuesday, 15.0, call_oi=3, put_oi=1, spot=18.5),
        _vix_row(weekly_only, date(2026, 12, 23), 15.0, call_oi=50, put_oi=50, spot=16.0),
    ])
    _build_vix()
    rows = read.vix_front_history(date(2026, 12, 1))
    assert [(r["session_date"], r["expiry"], r["call_oi"]) for r in rows] == [(VIX_SESSION, tuesday, 3)]
