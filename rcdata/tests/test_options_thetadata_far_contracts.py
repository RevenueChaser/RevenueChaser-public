"""``thetadata/far_contracts`` (avo 10 Dec 2026). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
import os
from datetime import date, datetime

import duckdb
import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.build.options import thetadata_far_contracts as fc
from revenuechaser.rcdata.build.ownership import common

D, NXT = date(2026, 12, 9), date(2026, 12, 10)     # a Wednesday and the Thursday after it
FAR, NEAR = "2027-12-17", "2027-01-15"
LIST = "symbol,expiration,strike,right\n"
OI = "symbol,expiration,strike,right,timestamp,open_interest\n"
EOD = ("symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,"
       "bid_condition,ask_size,ask_exchange,ask,ask_condition\n")


def _eod(root: str, exp: str, k: str, right: str, close: str, vol: int, day: str) -> str:
    return (f'"{root}","{exp}",{k},"{right}",{day}T17:16:00.000,{day}T00:00:00.000,0,0,0,{close},{vol},'
            "1,1,5,1,50,1,5,2,50\n")


def _answers(day: date) -> dict[str, dict[str, str]]:
    """AAA: a far call that traded, a far put that did not, a near call that traded. BBB: near only. CCC: no data."""
    s = day.isoformat()
    oi_call = 100 if day == D else 130
    return {"AAA": {"open_interest": OI + f'"AAA","{FAR}",50.000,"CALL",{s}T06:30:01.000,{oi_call}\n'
                                          f'"AAA","{FAR}",50.000,"PUT",{s}T06:30:01.000,40\n'
                                          f'"AAA","{NEAR}",50.000,"CALL",{s}T06:30:01.000,9\n',
                    "history/eod": EOD + _eod("AAA", FAR, "50.000", "CALL", "4.10", 5, s)
                                   + _eod("AAA", FAR, "50.000", "PUT", "3.00", 0, s)
                                   + _eod("AAA", NEAR, "50.000", "CALL", "1.00", 7, s)}}


def _list() -> str:
    return LIST + (f'"AAA","{FAR}",50.000,"CALL"\n"AAA","{NEAR}",50.000,"CALL"\n"BBB","{NEAR}",10.000,"PUT"\n'
                   f'"CCC","{FAR}",20.000,"CALL"\n')


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")


def _evening(monkeypatch, day: date, hour: int = 18) -> None:
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(day.year, day.month, day.day, hour, 0,
                                                             tzinfo=calendar.NY))


def _handler(day: date, broken: str | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        asked.append((path, sym))
        if path.endswith("list/contracts/quote"):
            return httpx.Response(200, text=_list())
        if sym == broken:
            return httpx.Response(500, text="")
        for key, body in _answers(day).get(sym, {}).items():
            if path.endswith(key):
                return httpx.Response(200, text=body)
        return httpx.Response(472, text="")

    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=fc.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def test_every_listed_root_is_asked_and_a_root_with_no_data_still_ends_done(monkeypatch):
    _evening(monkeypatch, D)
    handler, asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.fetch(ctx, D)
    assert fc.done_path(D).exists()
    assert {s for p, s in asked if s} == {"AAA", "BBB", "CCC"}, "BBB too: its last expiry is nearer than 183 days (#3161)"
    with _ctx(handler) as ctx:
        rows = fc.DATASET.session_rows(ctx, D)
    assert {r["expiry"].isoformat() for r in rows} == {FAR}, "the rows keep the 183 days"


def test_nothing_asked_before_the_1715_report(monkeypatch):
    _evening(monkeypatch, D, hour=16)
    handler, asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.fetch(ctx, D)
        assert ctx.next_check_due == D.isoformat(), "a pass before the evening must not close the day"
    assert asked == [] and not fc.done_path(D).exists()


def test_a_root_that_fails_leaves_the_session_open(monkeypatch):
    _evening(monkeypatch, D)
    handler, _ = _handler(D, broken="AAA")
    with _ctx(handler) as ctx:
        fc.DATASET.fetch(ctx, D)
        assert ctx.next_check_due == D.isoformat()
        assert "did not answer" in ctx.pending[fc.NAME]["stopped"]
    assert not fc.done_path(D).exists() and not fc.answer_path(D, "oi").exists()


def _after(monkeypatch) -> None:
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 0, 30, tzinfo=calendar.NY))


def test_after_the_evening_a_root_that_never_answers_is_named_and_the_session_ends(monkeypatch):
    """#3161: one root with an error on every pass kept about 6,400 roots out of the store for good."""
    _after(monkeypatch)
    with _ctx(_handler(D, broken="BBB")[0]) as ctx:
        assert fc.done_path(D) in fc.DATASET.fetch(ctx, D)
        assert any("BBB" in n for n in ctx.notes), ctx.notes
        assert [r["ticker"] for r in fc.DATASET.session_rows(ctx, D)] == ["AAA"], "the others keep their rows"
    ((kind, key, detail),) = fc.unanswered()
    assert (kind, key) == ("root_unanswered", "2026-12-09 BBB") and "HTTP 500" in detail
    folder = base.raw_root() / "thetadata" / "far_contracts_missing" / D.isoformat()
    base.write_raw(folder / "eod" / "BBB.csv.gz", EOD.encode())
    assert fc.unanswered(), "one of its two answers is not enough"
    base.write_raw(folder / "oi" / "BBB.csv.gz", OI.encode())
    assert fc.unanswered() == []


def test_a_root_that_fails_once_is_asked_again_in_the_same_pass(monkeypatch):
    """A date-range fetch of an old session is past its evening at once: one failure must not cost the root."""
    _evening(monkeypatch, date(2026, 12, 12), hour=14)
    handler, asked = _handler(D)

    def flaky(request: httpx.Request) -> httpx.Response:
        got, job = handler(request), (request.url.path, request.url.params.get("symbol"))
        return httpx.Response(500, text="") if job[1] == "AAA" and asked.count(job) == 1 else got
    with _ctx(flaky) as ctx:
        fc.DATASET.backfill(ctx, D, D)
        assert [r["ticker"] for r in fc.DATASET.session_rows(ctx, D)] == ["AAA"]
    assert base.read_raw_json(fc.done_path(D))["unanswered"] == {} and fc.unanswered() == []


def test_after_the_evening_more_failed_roots_than_the_cap_keep_the_session_open(monkeypatch):
    monkeypatch.setattr(fc, "UNANSWERED_MAX", 0)
    _after(monkeypatch)
    with _ctx(_handler(D, broken="BBB")[0]) as ctx:
        fc.DATASET.fetch(ctx, D)
        assert "did not answer" in ctx.pending[fc.NAME]["stopped"]
    assert not fc.done_path(D).exists() and fc.unanswered() == []


def test_an_evening_where_every_root_answered_no_data_stays_open(monkeypatch):
    """#2273 item 25: the list names far roots, so a whole-market endpoint with no row is an evening ThetaData has
    not written yet; marking it done would lose the session for good."""
    _evening(monkeypatch, D)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("list/contracts/quote"):
            return httpx.Response(200, text=_list())
        if request.url.path.endswith("open_interest") and request.url.params.get("symbol") == "AAA":
            return httpx.Response(200, text=OI)           # a header and no row is no data too
        return httpx.Response(472, text="")

    with _ctx(handler) as ctx:
        fc.DATASET.fetch(ctx, D)
        assert ctx.next_check_due == D.isoformat()
        assert "no oi row" in ctx.pending[fc.NAME]["stopped"]
    assert not fc.done_path(D).exists() and not fc.answer_path(D, "oi").exists()


def test_the_next_evening_matches_the_open_interest(monkeypatch):
    for day in (D, NXT):
        _evening(monkeypatch, day)
        handler, _ = _handler(day)
        with _ctx(handler) as ctx:
            fc.DATASET.fetch(ctx, day)
    with _ctx(_handler(NXT)[0]) as ctx:
        rows = fc.DATASET.session_rows(ctx, D)
    assert len(rows) == 1, "the far call with volume only: no row without volume, none under 183 days"
    r = rows[0]
    assert r["source"] == "thetadata" and r["ticker"] == "AAA" and r["option_type"] == "call"
    assert r["volume"] == 5 and r["open_interest"] == 100 and r["oi_next"] == 130
    assert r["oi_status"] == "matched" and r["oi_change"] == 30 and r["opened_share"] == 6.0 and r["out_of_range"]


def test_a_late_answer_fills_the_session_befores_next_open_interest(monkeypatch):
    """#3161: 17 June 2027 is 183 days after 16 Dec 2026 and 182 after the 17th, so the 17th's evening lacked the open
    interest the 16th's rows wait for."""
    for day in (D, NXT):
        _evening(monkeypatch, day)
        with _ctx(_handler(day)[0]) as ctx:
            fc.DATASET.fetch(ctx, day)
    base.write_raw(fc.answer_path(NXT, "oi"), OI.encode())        # AAA was not asked that evening
    with _ctx(_handler(NXT)[0]) as ctx:
        fc.DATASET.to_parquet_all(ctx, [fc.done_path(D)])
        assert fc.DATASET.session_rows(ctx, D)[0]["oi_next"] is None
        assert not fc._late_since_typed(D)
        late = base.raw_root() / "thetadata" / "far_contracts_missing" / NXT.isoformat() / "oi" / "AAA.csv.gz"
        base.write_raw(late, _answers(NXT)["AAA"]["open_interest"].encode())
        part = tables.partition_path(fc.SOURCE, "option_far_contract", D)
        os.utime(late, (part.stat().st_mtime + 5,) * 2)
        assert fc._late_since_typed(D), "typed again on the next pass"
        assert fc.DATASET.session_rows(ctx, D)[0]["oi_next"] == 130


def _far_row(session: date, sym: str, source: str) -> dict:
    row = {c: None for c in tables.OPTION_FAR_CONTRACT.columns}
    row.update(session_date=session, option_symbol=sym, ticker="AAA", volume=1, source=source, source_as_of=session,
               fetched_at=1.0, run_id="r", observed=True)
    return row


def test_a_session_is_served_from_thetadata_then_ibkr_then_uw():
    t = tables.OPTION_FAR_CONTRACT
    d1, d2, d3 = date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)
    tables.upsert(tables.FAR_CONTRACT_SOURCE, t, [_far_row(d, "UW1", "uw") for d in (d1, d2, d3)])
    tables.upsert(tables.IBKR_FAR_CONTRACT_SOURCE, t, [_far_row(d, "IB1", "ibkr") for d in (d2, d3)])
    tables.upsert(tables.THETADATA_FAR_CONTRACT_SOURCE, t, [_far_row(d3, "TD1", "thetadata")])
    con = duckdb.connect()
    tables.build_tables(con, ["option_far_contract"])
    got = {(d.isoformat(), s)
           for d, s in con.execute("SELECT session_date, source FROM option_far_contract").fetchall()}
    assert got == {("2026-12-08", "uw"), ("2026-12-09", "ibkr"), ("2026-12-10", "thetadata")}


def test_a_backfill_asks_each_past_session_not_done_and_types_it(monkeypatch):
    """#2573: a Fetch with a date range fills the past sessions (an option_chain backfill waits for them)."""
    _evening(monkeypatch, date(2026, 12, 12), hour=14)
    handler, asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.backfill(ctx, D, D)
    assert fc.done_path(D).exists() and {s for p, s in asked if s} == {"AAA", "BBB", "CCC"}
    assert tables.partition_path(fc.SOURCE, "option_far_contract", D).exists(), "the filled session is typed"
    handler, asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.backfill(ctx, D, D)
    assert asked == [], "a done session is not asked again"


def test_a_backfill_leaves_an_evening_not_over_to_its_evening(monkeypatch):
    _evening(monkeypatch, D)
    handler, asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.backfill(ctx, D, D)
        assert any("not over" in n for n in ctx.notes)
    assert asked == [] and not fc.done_path(D).exists()


SPINE = {"AAA", "ZQB-B", "ZQH-A", "ZQHA", "ZQM-A", "ZQ-MA"}


def test_a_root_is_named_as_the_spine_writes_it(monkeypatch):
    """ThetaData writes a share class without its dash (#2824)."""
    monkeypatch.setattr(common, "spine_tickers", lambda: SPINE)
    assert fc.spine_names(["AAA", "ZQBB", "ZQX.B"]) == {"AAA": "AAA", "ZQBB": "ZQB-B", "ZQX.B": "ZQX-B"}
    assert fc.spine_names(["ZQHA", "ZQMA", "ZZZ"]) == {r: r for r in ("ZQHA", "ZQMA", "ZZZ")}, \
        "a ticker of its own, two that would fit, none"
    monkeypatch.setattr(common, "spine_tickers", lambda: None)
    assert fc.spine_names(["ZQBB"]) == {"ZQBB": "ZQBB"}, "no spine: as the source writes it"


def test_a_class_shares_far_contract_has_the_spines_ticker_and_keeps_its_own_symbol(monkeypatch):
    monkeypatch.setattr(common, "spine_tickers", lambda: SPINE)
    _evening(monkeypatch, D)
    base.write_raw(fc.answer_path(D, "eod"), (EOD + _eod("ZQBB", FAR, "50.000", "CALL", "4.10", 5, D.isoformat())).encode())
    with _ctx(_handler(D)[0]) as ctx:
        rows = fc.DATASET.session_rows(ctx, D)
    assert [(r["ticker"], r["option_symbol"]) for r in rows] == [("ZQB-B", "ZQBB271217C00050000")]


def test_a_sessions_answers_are_on_the_disk_before_they_get_their_names(monkeypatch, renamed):
    _evening(monkeypatch, D)
    handler, _asked = _handler(D)
    with _ctx(handler) as ctx:
        fc.DATASET.fetch(ctx, D)
    assert [renamed.get(fc.answer_path(D, stem).name) for stem in fc.STEMS] == [True] * len(fc.STEMS)
