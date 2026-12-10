"""``thetadata/option_chain`` (plan v3.2 step 2, #2015; avo's "B", 10 Dec 2026). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
from datetime import date, datetime

import duckdb
import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import alpaca_chain, tables
from revenuechaser.rcdata.build.options import thetadata_option_chain as oc

D = date(2026, 12, 9)                                 # a Wednesday
EXP = "2027-01-15"
LIST = "symbol,expiration,strike,right\n"
QUOTE = "symbol,expiration,strike,right,timestamp,bid_size,bid,ask_size,ask\n"
OI = "symbol,expiration,strike,right,timestamp,open_interest\n"
GREEKS = ("symbol,expiration,strike,right,timestamp,open,high,low,close,volume,count,bid,ask,delta,gamma,implied_vol,"
          "underlying_timestamp,underlying_price\n")


def _root(root: str, spot: str, at: str) -> dict[str, str]:
    """One call and one put at strike 100 of ``root``; the call quoted at ``at``, the put with no bid."""
    s = D.isoformat()
    return {"at_time/quote": QUOTE + f'"{root}","{EXP}",100.000,"CALL",{s}T{at},3,2.40,4,2.60\n'
                                     f'"{root}","{EXP}",100.000,"PUT",{s}T{at},0,0.00,2,1.10\n',
            "open_interest": OI + f'"{root}","{EXP}",100.000,"CALL",{s}T06:30:01.000,120\n'
                                  f'"{root}","{EXP}",100.000,"PUT",{s}T06:30:01.000,80\n',
            "greeks/eod": GREEKS + f'"{root}","{EXP}",100.000,"CALL",{s}T00:00:00.000,2,3,2,2.5,15,4,2.4,2.6,'
                                   f"0.55,0.04,0.31,{s}T16:04:30.000,{spot}\n"
                                   f'"{root}","{EXP}",100.000,"PUT",{s}T00:00:00.000,1,1,1,1.0,0,0,0.9,1.1,'
                                   f"-0.45,0.04,0.33,{s}T16:04:30.000,{spot}\n"}


ANSWERS = {"AAA": _root("AAA", "101.0", "15:59:58.000"), "BBB": _root("BBB", "99.0", "15:59:58.000"),
           "EEE": _root("EEE", "100.5", "16:14:59.000")}


def _list() -> str:
    return LIST + "".join(f'"{r}","{EXP}",100.000,"CALL"\n' for r in ("AAA", "BBB", "CCC", "EEE"))


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    monkeypatch.setattr(read, "my_universe", lambda *a, **k: [{"ticker": "AAA", "kind": "stock"},
                                                              {"ticker": "EEE", "kind": "etf"}])
    monkeypatch.setattr(alpaca_chain, "served_names", lambda session: {"AAA", "EEE"})
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 9, 18, 0, tzinfo=calendar.NY))


def _handler(broken: str | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        asked.append((path, sym, request.url.params.get("time_of_day")))
        if path.endswith("list/contracts/quote"):
            return httpx.Response(200, text=_list())
        if sym == broken:
            return httpx.Response(500, text="")
        for key, body in ANSWERS.get(sym, {}).items():
            if path.endswith(key):
                return httpx.Response(200, text=body)
        return httpx.Response(472, text="")

    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=oc.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def _quotes(session: date) -> list[dict]:
    part = tables.partition_path(oc.SOURCE, "option_quote", session)
    if not part.exists():
        return []
    con = duckdb.connect()
    cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(part)}) ORDER BY option_symbol")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def test_the_whole_evening_types_every_root_and_serves_only_the_served_names():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        assert oc.done_path(D).exists() and raws == [oc.done_path(D)]
        oc.DATASET.to_parquet_all(ctx, raws)
    assert {s for _, s, _ in asked if s} == {"AAA", "BBB", "CCC", "EEE"}, "every listed root, no universe filter"
    assert {p.split("/v3/")[-1] for p, s, _ in asked if s} == {
        "option/at_time/quote", "option/history/open_interest", "option/history/greeks/eod"}
    cut = {s: t for p, s, t in asked if p.endswith("at_time/quote")}
    assert cut["AAA"] == "16:00:00.000" and cut["EEE"] == "16:15:00.000", "an ETF's options trade to 16:15"
    assert oc.answer_path(D, "quote", "CCC").exists() and base.read_raw(oc.answer_path(D, "quote", "CCC")) == b""
    assert oc.parquet_path(D, "BBB").exists(), "a root not served is still in the chain"
    q = _quotes(D)
    assert {r["ticker"] for r in q} == {"AAA", "EEE"}, "BBB is not a served name"
    call = next(r for r in q if r["option_symbol"] == "AAA270115C00100000")
    assert call["quote_at"] == call["quote_cutoff"] == "2026-12-09T16:00:00-05:00"
    assert call["bid"] == 2.40 and call["ask"] == 2.60 and not call["quote_stale"]
    assert call["open_interest"] == 120 and call["oi_date"] == date(2026, 12, 8)
    assert call["spot"] == 101.0 and call["volume"] == 15 and call["last_price"] == 2.5
    assert call["iv"] is not None and call["source"] == "thetadata", "our IV on the cutoff mid"
    put = next(r for r in q if r["option_symbol"] == "AAA270115P00100000")
    assert put["quote_stale"] and put["bid"] is None, "no bid: no mid, a stale quote"


def test_a_failed_root_leaves_the_session_open_and_types_nothing():
    handler, _ = _handler(broken="BBB")
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        assert raws == [] and not oc.done_path(D).exists()
        assert "answers left" in ctx.pending[oc.NAME]["stopped"] and ctx.next_check_due == D.isoformat()
        oc.DATASET.to_parquet_all(ctx, [oc.done_path(D)])
    assert not tables.partition_path(oc.SOURCE, "option_quote", D).exists(), "the completeness gate"
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert oc.done_path(D).exists()
    assert {s for _, s, _ in asked if s} == {"BBB"}, "the next pass asks only what is missing"


def test_a_pass_over_its_budget_stops_and_keeps_what_it_has(monkeypatch):
    monkeypatch.setattr(oc, "RUN_BUDGET_S", 0)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert "answers left" in ctx.pending[oc.NAME]["stopped"]
    assert [p for p, s, _ in asked if s] == [] and oc.plan_path(D).exists() and not oc.done_path(D).exists()


def test_nothing_asked_before_the_1720_evening(monkeypatch):
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 9, 16, 30, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert asked == [] and not oc.done_path(D).exists()


def _quote_row(session: date, sym: str, source: str) -> dict:
    row = {c: None for c in tables.OPTION_QUOTE.columns}
    row.update(session_date=session, ticker="AAA", option_symbol=sym, source=source, source_as_of=session,
               fetched_at=1.0, run_id="r", observed=True)
    return row


def test_a_session_thetadata_holds_is_served_from_it_alone():
    t = tables.OPTION_QUOTE
    d1, d2 = date(2026, 12, 8), date(2026, 12, 9)
    tables.upsert(tables.ALPACA_CHAIN_SOURCE, t, [_quote_row(d, "AL1", "alpaca") for d in (d1, d2)])
    tables.upsert(tables.THETADATA_OPTION_CHAIN_SOURCE, t, [_quote_row(d2, "TD1", "thetadata")])
    con = duckdb.connect()
    tables.build_tables(con, ["option_quote"])
    got = {(d.isoformat(), s) for d, s in con.execute("SELECT session_date, source FROM option_quote").fetchall()}
    assert got == {("2026-12-08", "alpaca"), ("2026-12-09", "thetadata")}
