"""``ibkr/iv_history``: the IBKR year of 30-day IV per list name, through the minimal TWS client, against a fake
gateway (``ibkr_fixture``). Market data only: the client never asks for an account, a position or an order."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import unusual_whales
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import ibkr_iv, uw_list
from revenuechaser.core.providers import ibkr_tws as ibkr
from revenuechaser.module_watchlists import store as wl_store

from .ibkr_fixture import ACCOUNT_PLACEHOLDER, FakeGateway
from .options_fixture import SESSION, UWOptions

AFTER_CLOSE = datetime(2026, 10, 26, 21, 0, tzinfo=timezone.utc)
# Messages a market-data client may send: startApi and reqHistoricalData. Never reqPositions (61), reqAccountUpdates
# (6), reqAccountSummary (62), reqManagedAccts (17 outgoing), placeOrder (3), reqOpenOrders (5), reqExecutions (7).
ALLOWED = {"71", "20"}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: AFTER_CLOSE)


@pytest.fixture
def gateway(monkeypatch):
    gw = FakeGateway(last_bar=SESSION)
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    return gw


def _run(**kw):
    return base.run_request({"dataset": ibkr_iv.NAME, "params": {}}, sleep=lambda s: None, **kw)


def _query(sql: str, params=()):
    with serving.open_read("options") as con:
        return con.execute(sql, list(params)).fetchall()


# ── the client ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_client_sends_the_handshake_startapi_and_the_history_request_only(gateway, caplog):
    caplog.set_level(logging.DEBUG)
    with ibkr.TWSClient("127.0.0.1", 4001) as client:
        bars = client.history(1, ibkr.contract_for("AAPL"))
        assert ACCOUNT_PLACEHOLDER not in repr(vars(client)), "the account list is dropped unread"
    assert gateway.handshake.startswith(b"API\0") and b"v157..178" in gateway.handshake
    assert set(gateway.message_ids()) <= ALLOWED
    assert gateway.sent[0] == ["71", "2", str(ibkr.CLIENT_ID), ""]
    assert len(bars) == 252 and bars[-1]["date"] == SESSION and bars[-1]["close"] == pytest.approx(0.2251)
    assert ACCOUNT_PLACEHOLDER not in caplog.text


def test_the_history_request_asks_one_year_of_daily_option_implied_volatility(gateway):
    with ibkr.TWSClient("127.0.0.1", 4001) as client:
        client.history(7, ibkr.contract_for("SPX"))
        client.history(8, ibkr.contract_for("BRK.B"))
    spx, brk = gateway.history_requests()
    assert spx == ["20", "7", "0", "SPX", "IND", "", "0.0", "", "", "CBOE", "", "USD", "", "", "0", "", "1 day",
                   "1 Y", "1", "OPTION_IMPLIED_VOLATILITY", "1", "0", ""]
    assert brk[3:5] == ["BRK B", "STK"] and brk[9] == "SMART"


def test_an_error_for_the_request_is_raised_and_info_messages_are_skipped(gateway):
    gateway.errors["ZZZZ"] = (200, "No security definition has been found for the request")
    with ibkr.TWSClient("127.0.0.1", 4001) as client:
        with pytest.raises(ibkr.HistoryError) as e:
            client.history(3, ibkr.contract_for("ZZZZ"))
    assert e.value.code == 200


def test_a_gateway_that_is_not_listening_is_a_tws_error(gateway):
    gateway.down = True
    with pytest.raises(ibkr.TWSError):
        ibkr.TWSClient("127.0.0.1", 4001).open()


# ── the dataset ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_name_added_to_the_list_gets_its_year_once(gateway):
    wl_store.job_set("option", "AAPL", True, by="test")
    row = _run()
    assert [r[3] for r in gateway.history_requests()] == ["SPX", "AAPL"] and row["calls"] == 2
    assert row["coverage"] == 1.0
    wl_store.job_set("option", "MSFT", True, by="test")
    gateway.sent.clear()
    row = _run()
    assert [r[3] for r in gateway.history_requests()] == ["MSFT"] and row["calls"] == 1
    connects = gateway.connects
    row = _run()
    assert gateway.connects == connects and row["calls"] == 0, "nothing missing: no connection at all"
    assert dict(_query("SELECT ticker, count(*) FROM iv_daily WHERE source = 'ibkr' GROUP BY ALL")) == {
        "AAPL": 252, "MSFT": 252, "SPX": 252}


def test_iv_daily_flags_the_ibkr_year_backfilled_and_uw_s_daily_observed(gateway, http_mock, monkeypatch):
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "test-key")
    monkeypatch.setattr(unusual_whales, "BASE", "https://uw.test/api")
    http_mock.add("uw.test/api", UWOptions())
    base.run_request({"dataset": uw_list.NAME, "params": {}})
    _run()
    got = dict(_query("SELECT source || ':' || observed, count(*) FROM iv_daily WHERE ticker = 'SPX' GROUP BY ALL"))
    assert got == {"uw:true": 5, "ibkr:false": 252}
    assert _query("SELECT days FROM iv_daily WHERE source = 'ibkr' GROUP BY ALL") == [(30,)]


def test_a_bar_of_a_session_not_complete_yet_is_left_out(gateway):
    gateway.extra_bars["SPX"] = [(calendar.next_trading_day(SESSION), 0.9)]
    _run()
    assert _query("SELECT max(session_date) FROM iv_daily WHERE source = 'ibkr'") == [(SESSION,)]


def test_the_gateway_down_while_names_are_missing_is_a_skip_that_stays_due(gateway):
    gateway.down = True
    row = _run()
    assert row["result"] == "skipped" and "IBKR gateway" in row["note"], "a down gateway must not fail the hourly pass"
    gateway.down = False
    row = _run()
    assert row["result"] != "skipped" and row["calls"] >= 1, "the next run asks again"


def test_requests_are_paced_at_six_a_minute(gateway):
    for i in range(7):
        wl_store.job_set("option", f"N{i}", True, by="test")
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s
    row = base.run_request({"dataset": ibkr_iv.NAME, "params": {}}, sleep=sleep, clock=lambda: now[0])
    assert row["calls"] == 8 and ibkr_iv.PER_MINUTE == 6
    assert sum(slept) >= 60.0, "the seventh request waits for the first one's minute to pass"


def test_a_60_name_list_gets_every_iv_year_in_one_run(gateway):
    """IBKR publishes no day quota (master plan Order 5, rule 3), so ``ibkr`` has no day cap and 60 names are 61 calls."""
    from revenuechaser.rcdata import caps
    for i in range(60):
        wl_store.job_set("option", f"N{i}", True, by="test")
    now = [0.0]

    def sleep(s):
        now[0] += s
    row = base.run_request({"dataset": ibkr_iv.NAME, "params": {}}, sleep=sleep, clock=lambda: now[0])
    assert row["calls"] == 61 and row["coverage"] == 1.0
    assert caps.cap_for("ibkr") is None


def test_no_data_for_a_name_is_kept_once_with_an_issue(gateway):
    wl_store.job_set("option", "NODATA", True, by="test")
    gateway.errors["NODATA"] = (162, "Historical Market Data Service error message:HMDS query returned no data")
    row = _run()
    assert row["coverage"] == 1.0 and ibkr_iv.raw_path("NODATA").exists()
    _, issues = ops.open_issues(ibkr_iv.NAME)
    assert any(i["kind"] == "no_history" and i["key"] == "NODATA" for i in issues)
    gateway.sent.clear()
    _run()
    assert gateway.history_requests() == []


def test_the_dataset_starts_by_hand_and_needs_no_first_day():
    from revenuechaser.rcdata.build import DATASETS, due
    assert DATASETS[ibkr_iv.NAME] is ibkr_iv.DATASET and ibkr_iv.DATASET.providers == ("ibkr",)
    assert due.is_due(ibkr_iv.DATASET) == (False, due.BY_HAND_WHY)
    assert ibkr_iv.DATASET.backfill_needs_from is False


# ── #1640 / #1415 G-3: the Option watch + earnings list grows every session ─────────────────────────────────────────────────────────

def test_a_known_name_behind_the_latest_session_gets_a_one_month_catch_up(gateway, monkeypatch):
    _run()
    assert base.read_raw_json(ibkr_iv.raw_path("SPX"))["request"]["duration"] == "1 Y"
    gateway.sent.clear()
    _run()
    assert gateway.history_requests() == [], "current: nothing asked again the same session"
    nxt = calendar.next_trading_day(SESSION)
    monkeypatch.setattr(calendar, "_now", lambda: AFTER_CLOSE + timedelta(days=(nxt - SESSION).days))
    gateway.extra_bars["SPX"] = [(nxt, 0.9)]
    row = _run()
    assert [r[3] for r in gateway.history_requests()] == ["SPX"] and row["calls"] == 1
    assert base.read_raw_json(ibkr_iv.raw_path("SPX"))["request"]["duration"] == ibkr_iv.CATCH_UP
    assert _query("SELECT max(session_date), count(*) FROM iv_daily WHERE source = 'ibkr' AND ticker = 'SPX'")[0] == (
        nxt, 253), "the new day is added and the year before it is kept"


def test_a_run_stopped_by_its_budget_with_names_left_stays_due_the_same_session(gateway, monkeypatch):
    # #2033: a name behind the session still has its partition, and the hourly pass (--no-duckdb) runs no check()
    assert str(_run()["next_check_due"])[:10] > SESSION.isoformat(), "a finished run waits for the next session"
    nxt = calendar.next_trading_day(SESSION)
    monkeypatch.setattr(calendar, "_now", lambda: AFTER_CLOSE + timedelta(days=(nxt - SESSION).days))
    monkeypatch.setattr(ibkr_iv.uw, "RUN_BUDGET_S", 0)
    row = base.run_request({"dataset": ibkr_iv.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert str(row["next_check_due"])[:10] == nxt.isoformat(), "the next pass goes on where this one stopped"
    assert str(_run()["next_check_due"])[:10] == nxt.isoformat(), "the check says so too: SPX is not read for nxt"
    monkeypatch.setattr(ibkr_iv.uw, "RUN_BUDGET_S", 3600)
    row = _run()
    assert row["calls"] == 1 and str(row["next_check_due"])[:10] > nxt.isoformat(), "every name read: not due again"
    # #2039 review: a stopped run that read nothing but refusals (10197, a competing live session) waits for the
    # next session, or it would spend the whole budget again every hour
    monkeypatch.setattr(ibkr_iv.names, "watch_earnings_names", lambda *a, **k: ["BAD", "BAD2"])
    gateway.errors["BAD"] = gateway.errors["BAD2"] = (10197, "No market data during competing live session")
    asked, real = [], ibkr.TWSClient.history
    monkeypatch.setattr(ibkr.TWSClient, "history", lambda self, *a, **k: (asked.append(1), real(self, *a, **k))[1])
    row = _run(clock=lambda: 10.0 ** 6 if asked else 0.0)   # the budget runs out right after the refusal
    assert len(asked) == 1 and str(row["next_check_due"])[:10] > nxt.isoformat(), "only refusals: not due again"


def test_names_reporting_in_the_next_28_days_join_the_iv_set(gateway, monkeypatch):
    from revenuechaser.rcdata import read
    from revenuechaser.rcdata.build.options import names
    seen = {}

    def events(cik=None, start=None, end=None):
        seen["window"] = (start, end)
        return [{"ticker": "orcl", "confirmed": False}, {"ticker": "SPX", "confirmed": False},
                {"ticker": "ADBE", "confirmed": True}, {"ticker": None, "confirmed": False}]
    monkeypatch.setattr(read, "earnings_events", events)
    # avo's A1 (18 Dec 2026): the IV pulls keep the set without the 30 days after a report
    assert names.watch_earnings_names(SESSION, after_days=0) == ["SPX", "ORCL"], \
        "a reported (confirmed) row and a row without a ticker are not"
    assert seen["window"] == (SESSION, SESSION + timedelta(days=names.IV_REPORT_WINDOW))
    _run()
    assert [r[3] for r in gateway.history_requests()] == ["SPX", "ORCL"]
    assert names.watch_earnings_names(SESSION) == ["SPX", "ADBE", "ORCL"], "the chain's set keeps ADBE 30 days"


def test_a_reporter_stays_in_the_set_for_30_days_after_its_report_and_says_so(monkeypatch):
    """avo 18 Dec 2026 ("A"): "Bilanço açıklandıktan sonra da listede kalsın", 30 days."""
    from revenuechaser.rcdata import read
    from revenuechaser.rcdata.build.options import names
    day = SESSION - timedelta(days=10)
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [
        {"ticker": "PAST", "confirmed": True, "report_date": day},
        {"ticker": "CAL", "confirmed": False, "report_date": day},              # a calendar row never confirmed
        {"ticker": "BOTH", "confirmed": True, "report_date": day},
        {"ticker": "BOTH", "confirmed": False, "report_date": SESSION + timedelta(days=5)}])
    why = {r["ticker"]: r["reasons"] for r in names.watch_earnings_rows(SESSION)}
    assert why["PAST"] == why["CAL"] == [f"reported {day}"]
    assert why["BOTH"] == [f"reports {SESSION + timedelta(days=5)}", f"reported {day}"]
