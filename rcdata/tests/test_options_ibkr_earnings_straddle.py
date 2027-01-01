"""``ibkr/earnings_straddle`` (#1640 part 2): the at-the-money straddle of the names reporting in the next two
sessions, read from IBKR before the close, and its expected move. The gateway is the fake socket of ``ibkr_fixture``;
no real socket is opened, and the reporters come from a patched ``read.earnings_events``."""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import ibkr_tws as ibkr
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.options import ibkr_earnings_straddle as er
from revenuechaser.rcdata.build.options import ibkr_far_contracts as far
from revenuechaser.rcdata.build.options import tables

from .ibkr_fixture import FakeGateway
from .options_fixture import SESSION

# SESSION is Monday 26 Oct 2026; New York is UTC-4 until 1 Nov 2026. Its next two sessions are Tue 27 and Wed 28.
IN_WINDOW = datetime(2026, 10, 26, 19, 30, tzinfo=timezone.utc)      # 15:30 New York
AFTER_CLOSE = datetime(2026, 10, 26, 21, 0, tzinfo=timezone.utc)     # 17:00 New York
TUE, WED, THU = date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29)


def at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(calendar, "_now", lambda: when)


@pytest.fixture(autouse=True)
def window(monkeypatch):
    at(monkeypatch, IN_WINDOW)


@pytest.fixture
def gateway(monkeypatch):
    gw = FakeGateway(last_bar=SESSION)
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    return gw


@pytest.fixture
def events(monkeypatch):
    """Sets the coming reports ``read.earnings_events`` answers."""
    rows: list[dict] = []
    monkeypatch.setattr(read, "earnings_events", lambda cik=None, start=None, end=None: [
        r for r in rows if (start is None or r["report_date"] >= start) and (end is None or r["report_date"] <= end)])

    def put(*items):
        rows[:] = [dict(cik="1", ticker=t, report_date=d, report_time=w, confirmed=c) for t, d, w, c in items]
    return put


@pytest.fixture
def contracts(tmp_path, monkeypatch):
    path = tmp_path / "contracts_all.csv"
    monkeypatch.setenv(far.CONTRACTS_ENV, str(path))

    def write(rows):
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["conId", "symbol", "expiry", "right", "strike", "tradingClass", "multiplier", "added"])
            for con_id, sym, exp, right, k in rows:
                w.writerow([con_id, sym, exp, right, k, sym, "100", "2026-12-03"])
    return write


def run():
    return base.run_request({"dataset": er.NAME, "params": {}}, sleep=lambda s: None)


def parquet_rows(session: date) -> dict[str, dict]:
    part = tables.partition_path(er.SOURCE, er.ER_STRADDLE.name, session)
    con = duckdb.connect()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet('{part}')")
        cols = [d[0] for d in cur.description]
        return {r["ticker"]: r for r in (dict(zip(cols, row)) for row in cur.fetchall())}
    finally:
        con.close()


# A chain of AAA: the report-day expiry (Tue 27) and the Friday after (30 Oct), strikes 95/100/105; 110 only a call.
AAA = [(100 + i, "AAA", exp, right, k) for i, (exp, right, k) in enumerate(
    (e, r, k) for e in ("20261027", "20261030") for k in (95, 100, 105) for r in "CP")] + [(199, "AAA", "20261030", "C", 110)]


# ── pure rules ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_expiry_holds_the_move_after_the_report():
    exps = ["20261027", "20261030", "20261106"]
    assert er.first_expiry(TUE, "amc", exps) == "20261030", "an after-close report: the report day's expiry is gone"
    assert er.first_expiry(TUE, "bmo", exps) == "20261027", "before the open: the report day's own expiry holds it"
    assert er.first_expiry(TUE, None, exps) == "20261030", "an unknown time is taken as after the close"
    assert er.first_expiry(date(2026, 11, 7), "amc", exps) is None


def test_the_strike_is_the_one_nearest_the_spot_with_both_sides():
    listed = [ibkr.OptionContract(c, s, e, float(k), r, s) for c, s, e, r, k in AAA]
    call, put = er.straddle_contracts(listed, TUE, "amc", 103.0)
    assert (call.expiry, call.strike, call.right, put.right) == ("20261030", 105.0, "C", "P")
    call, _ = er.straddle_contracts(listed, TUE, "amc", 112.0)
    assert call.strike == 105.0, "110 has no put, so it is not a straddle strike"
    assert er.mid(1.0, 1.2) == pytest.approx(1.1) and er.mid(0, 1.2) is None and er.mid(1.3, 1.2) is None


def test_the_reporters_are_the_next_two_sessions_coming_reports(events):
    events(("AAA", TUE, "amc", False), ("BBB", WED, "bmo", False), ("CCC", THU, "amc", False),
           ("DDD", TUE, "amc", True))
    assert [r["ticker"] for r in er.reporters(SESSION)] == ["AAA", "BBB"], "Thursday is too far; DDD has reported"


# ── the read ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_straddle_is_read_before_the_close_and_its_expected_move_kept(gateway, events, contracts):
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    gateway.stock_ticks = {"AAA": {"bid": 100.9, "ask": 101.1, "last": 101.0}}
    call_id = next(c for c, _, e, r, k in AAA if (e, r, k) == ("20261030", "C", 100))
    put_id = next(c for c, _, e, r, k in AAA if (e, r, k) == ("20261030", "P", 100))
    gateway.option_ticks = {call_id: {"bid": 3.0, "ask": 3.2, "volume": 10}, put_id: {"bid": 2.8, "ask": 3.0}}
    row = run()
    assert row["result"] != "failed", row["note"]
    assert er.done_path(SESSION).exists()
    got = parquet_rows(SESSION)["AAA"]
    assert (got["spot"], got["spot_from"], got["strike"], got["expiry"]) == (pytest.approx(101.0), "mid", 100.0,
                                                                             date(2026, 10, 30))
    assert got["straddle"] == pytest.approx(3.1 + 2.9)
    assert got["expected_move"] == pytest.approx(6.0 / 101.0), "a ratio, like UW's expected_move_perc"
    assert got["source"] == "ibkr" and got["report_date"] == TUE and got["reason"] is None
    start = next(f for f in gateway.sent if f[0] == "71")
    assert start[2] == str(er.CLIENT_ID)
    assert sorted(f[2] for f in gateway.sent if f[0] == "2") == sorted(f[2] for f in gateway.sent if f[0] == "1"), \
        "every subscription is cancelled"
    assert set(gateway.message_ids()) <= {"71", "1", "2"}, "market data only: no account, position or order message"


def test_a_leg_without_a_quote_gives_no_move_and_says_why(gateway, events, contracts):
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    gateway.stock_ticks = {"AAA": {"last": 100.0}}
    gateway.option_ticks = {c: {"bid": 1.0} for c, *_ in AAA}
    run()
    got = parquet_rows(SESSION)["AAA"]
    assert got["spot_from"] == "last" and got["expected_move"] is None and got["reason"] == "no bid and ask on a leg"


def test_no_read_outside_the_window(gateway, events, contracts, monkeypatch):
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    at(monkeypatch, AFTER_CLOSE)
    run()
    assert gateway.connects == 0 and not er.records_path(SESSION).exists(), "quotes are live only before the close"


def test_a_gateway_down_is_a_skip_that_stays_due(gateway, events, contracts):
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    gateway.down = True
    row = run()
    assert row["result"] == "skipped" and "IBKR gateway" in row["note"]


def test_a_refused_stock_quote_keeps_the_name_due(gateway, events, contracts, monkeypatch):
    """A 10197 (the live user logged in) is the gateway's refusal, not the name's: nothing written, read next run."""
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    real = ibkr.TWSClient.stock_quote
    monkeypatch.setattr(ibkr.TWSClient, "stock_quote", lambda self, *a, **k: {
        "bid": None, "ask": None, "last": None, "close": None, "error": 10197})
    run()
    assert er.read_records(SESSION) == {} and not er.done_path(SESSION).exists()
    monkeypatch.setattr(ibkr.TWSClient, "stock_quote", real)
    gateway.stock_ticks = {"AAA": {"last": 100.0}}
    run()
    assert set(er.read_records(SESSION)) == {"AAA"} and er.done_path(SESSION).exists()


def test_a_name_without_contracts_in_the_list_is_kept_with_its_reason(gateway, events, contracts):
    events(("ZZZ", TUE, "amc", False))
    contracts(AAA)
    gateway.stock_ticks = {"ZZZ": {"last": 50.0}}
    run()
    got = parquet_rows(SESSION)["ZZZ"]
    assert got["expected_move"] is None and "contract list" in got["reason"]


# ── the wiring ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_dataset_is_registered_starts_by_hand_and_serves_nothing_yet():
    ds = DATASETS[er.NAME]
    assert ds.starts_by_hand is True and ds.kind == "options" and ds.providers == ("ibkr",)
    assert ds.tables == (), "Parquet only until #1640 part 3b serves it"
    assert er.CLIENT_ID not in (ibkr.CLIENT_ID, far.CLIENT_ID, 92)


def test_the_option_quotes_are_booked_once_by_the_run(gateway, events, contracts, monkeypatch):
    """#2422: ``ctx.count('ibkr', calls=2)`` books the two option requests; the client's own per-contract count must
    not add two more, so the client runs inside ``spend.owned_by_caller`` as ibkr_spx_chain's does."""
    from revenuechaser.core.providers import spend
    events(("AAA", TUE, "amc", False))
    contracts(AAA)
    gateway.stock_ticks = {"AAA": {"bid": 100.9, "ask": 101.1, "last": 101.0}}
    owned = []
    real = ibkr.TWSClient.option_quotes

    def spy(self, *a, **k):
        owned.append(spend.owned())
        return real(self, *a, **k)
    monkeypatch.setattr(ibkr.TWSClient, "option_quotes", spy)
    row = run()
    assert row["result"] != "failed", row["note"]
    assert owned == [True]


def test_the_window_stands_before_the_days_real_close(monkeypatch):
    """#2867: on a half day the 15:00 read asked two hours after the close."""
    for session, want in ((date(2026, 12, 24), "12:00-12:50"), (SESSION, "15:00-15:50")):
        start, end = er.window(session)
        assert f"{start:%H:%M}-{end:%H:%M}" == want and start.date() == session
        at(monkeypatch, start.astimezone(timezone.utc))
        assert er.window_open(session)
        at(monkeypatch, end.astimezone(timezone.utc))
        assert not er.window_open(session)
        ctx = base.RunContext(run_id="run-1", dataset=er.NAME)
        er.DATASET.fetch(ctx, session)
        assert want in ctx.pending[er.NAME]["stopped"]
