"""``thetadata/option_chain`` (plan v3.2 step 2, #2015; avo's "B", 10 Dec 2026). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
import csv
import io
import sys
from datetime import date, datetime

import duckdb
import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import alpaca_chain, names, tables
from revenuechaser.rcdata.build.options import thetadata_far_contracts as far
from revenuechaser.rcdata.build.options import thetadata_option_chain as oc
from revenuechaser.rcdata.build.ownership import common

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


STOCK = "created,last_trade,open,high,low,close,volume\n"
STOCK_CLOSE = {"BBB": "99.5"}

EOD = ("symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,"
       "bid_condition,ask_size,ask_exchange,ask,ask_condition\n")


def _far(session: date = D, done: bool = True) -> None:
    """far_contracts' whole-market answers of ``session``: BBB (not served) and AAA (served, so not read from here)."""
    s = session.isoformat()
    eod = EOD + "".join(f'"{r}","{EXP}",100.000,"CALL",{s}T17:20:00.375,{s}T00:00:00.000,2,3,2,2.5,15,4,3,22,{b},50,'
                        f'4,22,{a},50\n' for r, b, a in (("AAA", "9.90", "9.95"), ("BBB", "2.40", "2.60")))
    oi = OI + "".join(f'"{r}","{EXP}",100.000,"CALL",{s}T06:30:01.000,77\n' for r in ("AAA", "BBB"))
    base.write_raw(far.answer_path(session, "eod"), eod.encode())
    base.write_raw(far.answer_path(session, "oi"), oi.encode())
    if done:
        base.write_raw_json(far.done_path(session), {"session_date": s, "roots": 2})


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
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"AAA", "EEE"})
    monkeypatch.setattr(names, "list_names", lambda: ["SPX", "AAA", "EEE"])
    monkeypatch.setattr(names, "coming_reports", lambda session: {})
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 9, 18, 0, tzinfo=calendar.NY))
    _far()


def _handler(broken: str | None = None, no_quote: str | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        if path.endswith("stock/history/eod"):            # a root not served: its spot (kept apart from ``asked``)
            handler.stock.append(sym)
            if sym in STOCK_CLOSE:
                return httpx.Response(200, text=STOCK + f'2026-12-09T17:15:05.000,x,1,1,1,{STOCK_CLOSE[sym]},9\n')
            return httpx.Response(472, text="")
        asked.append((path, sym, request.url.params.get("time_of_day")))
        if path.endswith("list/contracts/quote"):
            return httpx.Response(200, text=_list())
        if sym == broken:
            return httpx.Response(500, text="")
        if sym == no_quote and path.endswith("at_time/quote"):
            return httpx.Response(472, text="")
        for key, body in ANSWERS.get(sym, {}).items():
            if path.endswith(key):
                return httpx.Response(200, text=body)
        return httpx.Response(472, text="")

    handler.stock = []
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


def test_the_whole_evening_types_every_root_and_serves_only_the_watch_earnings_names():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        assert oc.done_path(D).exists() and raws == [oc.done_path(D)]
        oc.DATASET.to_parquet_all(ctx, raws)
    assert {s for _, s, _ in asked if s} == {"AAA", "EEE"}, "only the served roots are asked (avo's B)"
    assert {p.split("/v3/")[-1] for p, s, _ in asked if s} == {
        "option/at_time/quote", "option/history/open_interest", "option/history/greeks/eod"}
    cut = {s: t for p, s, t in asked if p.endswith("at_time/quote")}
    assert cut == {"AAA": "16:00:00.000", "EEE": "16:15:00.000"}, "the cutoff quote only for watch + earnings names (avo's A)"
    assert not oc.parquet_path(D, "CCC").exists(), "not served and not in far_contracts' answers: no row"
    assert oc.parquet_path(D, "BBB").exists(), "a root not served is still in the chain"
    bbb = duckdb.connect().execute(f"SELECT quote_kind, bid, ask, quote_stale, open_interest, day_volume FROM read_parquet("
                                   f"{base.sql_path(oc.parquet_path(D, 'BBB'))}) WHERE \"right\" = 'C'").fetchone()
    assert bbb == ("close", 2.4, 2.6, False, 77, 15), "a root not served reads far_contracts' eod and open interest"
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
    handler, _ = _handler(broken="EEE")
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
    assert {s for _, s, _ in asked if s} == {"EEE"}, "the next pass asks only what is missing"


def test_a_pass_over_its_budget_stops_and_keeps_what_it_has(monkeypatch):
    monkeypatch.setattr(oc, "RUN_BUDGET_S", 0)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert "answers left" in ctx.pending[oc.NAME]["stopped"]
    assert [p for p, s, _ in asked if s] == [] and oc.plan_path(D).exists() and not oc.done_path(D).exists()


def test_a_served_name_with_no_quote_yet_keeps_the_session_open():
    handler, _ = _handler(no_quote="AAA")
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert "served answers with no data yet" in ctx.pending[oc.NAME]["stopped"]
    assert not oc.done_path(D).exists() and not oc.answer_path(D, "quote", "AAA").exists(), "asked again next pass"


def test_the_session_waits_for_far_contracts_and_closes_after_the_evening(monkeypatch):
    far.done_path(D).unlink()
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert "waits for thetadata/far_contracts" in ctx.pending[oc.NAME]["stopped"]
    assert not oc.done_path(D).exists() and oc.answer_path(D, "greeks", "AAA").exists()
    _far()
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 3, 0, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        assert oc.DATASET.fetch(ctx, D) == [oc.done_path(D)]
    assert asked == [], "past the evening nothing is asked; the held answers close the session"


def test_a_greeks_answer_still_missing_after_the_evening_is_kept_as_no_data(monkeypatch):
    """16 Dec 2026: BFLR's greeks/eod answered 472 all evening, its quote and oi came; the session never closed."""
    def no_greeks(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("symbol") == "AAA" and request.url.path.endswith("greeks/eod"):
            return httpx.Response(472, text="")
        return handler(request)
    handler, _ = _handler()
    with _ctx(no_greeks) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert "1 answers left" in ctx.pending[oc.NAME]["stopped"], ctx.pending[oc.NAME]["stopped"]
    assert not oc.done_path(D).exists() and not oc.answer_path(D, "greeks", "AAA").exists(), "still asked tonight"
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 3, 0, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        assert raws == [oc.done_path(D)] and any("kept as no data" in n and "AAA" in n for n in ctx.notes), ctx.notes
        oc.DATASET.to_parquet_all(ctx, raws)
    assert asked == [] and base.read_raw(oc.answer_path(D, "greeks", "AAA")) == b""
    assert oc.typed_path(D).exists() and oc.parquet_path(D, "AAA").exists() and oc.parquet_path(D, "EEE").exists()
    assert {r["ticker"] for r in _quotes(D)} == {"AAA", "EEE"}, "the no-data root keeps its quote rows"


def test_more_greeks_472s_than_the_cap_keep_the_session_open_after_the_evening(monkeypatch):
    monkeypatch.setattr(oc, "GREEKS_NO_DATA_MAX", 0)
    def no_greeks(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("symbol") == "AAA" and request.url.path.endswith("greeks/eod"):
            return httpx.Response(472, text="")
        return handler(request)
    handler, _ = _handler()
    with _ctx(no_greeks) as ctx:
        oc.DATASET.fetch(ctx, D)
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 3, 0, tzinfo=calendar.NY))
    with _ctx(handler) as ctx:
        assert oc.DATASET.fetch(ctx, D) == [] and any("stays open" in n for n in ctx.notes), ctx.notes
    assert not oc.done_path(D).exists()


def _next_day(monkeypatch) -> None:
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 3, 0, tzinfo=calendar.NY))


@pytest.mark.parametrize("path, stem, sym", [("greeks/eod", "greeks", "AAA"), ("at_time/quote", "quote", "AAA"),
                                             ("stock/history/eod", "stock", "BBB")])
def test_after_the_evening_a_root_that_failed_is_named_and_the_session_ends(monkeypatch, path, stem, sym):
    """#3161: one root with an error on every pass kept the whole session out of the store."""
    handler, _ = _handler()

    def failing(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("symbol") == sym and request.url.path.endswith(path):
            return httpx.Response(500, text="")
        return handler(request)
    with _ctx(failing) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert not oc.done_path(D).exists() and not oc.answer_path(D, stem, sym).exists(), "asked again all evening"
    _next_day(monkeypatch)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        assert raws == [oc.done_path(D)] and any(f"{sym} {stem}" in n for n in ctx.notes), ctx.notes
        oc.DATASET.to_parquet_all(ctx, raws)
    assert asked == [] and oc.parquet_path(D, "EEE").exists() and oc.parquet_path(D, sym).exists()
    assert {r["ticker"] for r in _quotes(D)} == ({"EEE"} if stem == "quote" else {"AAA", "EEE"})
    ((kind, key, detail),) = oc.unanswered()
    assert (kind, key) == ("root_unanswered", f"2026-12-09 {sym} {stem}") and "HTTP 500" in detail


def test_a_name_whose_quote_never_came_leaves_the_session_to_alpaca(monkeypatch):
    """Its rows without a quote time counted as delivered, and Alpaca's good quotes for it were hidden."""
    tables.upsert(tables.ALPACA_CHAIN_SOURCE, tables.OPTION_QUOTE, [_quote_row(D, "AAA1", "alpaca")])
    with _ctx(_handler(no_quote="AAA")[0]) as ctx:
        oc.DATASET.fetch(ctx, D)
    _next_day(monkeypatch)
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
        assert any("left to Alpaca" in n and "AAA" in n for n in ctx.notes), ctx.notes
    assert _quotes(D) == [] and base.read_raw_json(oc.typed_path(D))["lacking"] == ["AAA"]


@pytest.mark.parametrize("cap, ends", [(1, False), (2, True)])
def test_no_data_greeks_and_failed_roots_count_against_one_cap(monkeypatch, cap, ends):
    monkeypatch.setattr(oc, "GREEKS_NO_DATA_MAX", cap)
    handler, _ = _handler()

    def lossy(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        if sym == "AAA" and path.endswith("greeks/eod"):
            return httpx.Response(472, text="")
        return httpx.Response(500, text="") if sym == "BBB" and path.endswith("stock/history/eod") else handler(request)
    with _ctx(lossy) as ctx:
        oc.DATASET.fetch(ctx, D)
    _next_day(monkeypatch)
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert oc.done_path(D).exists() is ends
    assert {key for _, key, _ in oc.unanswered()} == ({"2026-12-09 AAA greeks", "2026-12-09 BBB stock"} if ends else set())


def test_an_answer_that_fails_once_is_asked_again_in_the_same_pass():
    handler, _ = _handler()
    seen = set()

    def flaky(request: httpx.Request) -> httpx.Response:
        job = (request.url.path, request.url.params.get("symbol"))
        if job[1] == "AAA" and job not in seen:
            seen.add(job)
            return httpx.Response(500 if job[0].endswith("greeks/eod") else 472, text="")
        return handler(request)
    with _ctx(flaky) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert oc.done_path(D).exists() and oc.unanswered() == []


def test_answers_the_budget_left_unasked_keep_the_session_open_after_the_evening(monkeypatch):
    """PR 2413 review: a budget stop is not an answer that never came."""
    monkeypatch.setattr(oc, "RUN_BUDGET_S", 0)
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.fetch(ctx, D)
    _next_day(monkeypatch)
    with _ctx(_handler()[0]) as ctx:
        assert oc.DATASET.fetch(ctx, D) == []
        assert "answers left" in ctx.pending[oc.NAME]["stopped"]
    assert not oc.done_path(D).exists() and oc.unanswered() == []


def test_a_volatility_the_provider_could_not_solve_is_not_stored():
    """#2993: ThetaData sends 214748.365 and 21474.84 for a contract without a solution; IV30 took them."""
    row = {"symbol": "AAA", "expiration": EXP, "right": "CALL", "delta": "0.4", "gamma": "0.02", "bid": "0", "ask": "0"}
    ivs = {100.0: "214748.365", 105.0: "21474.84", 110.0: "4.9"}
    answers = {"greeks": [{**row, "strike": f"{k}", "implied_vol": iv} for k, iv in ivs.items()]}
    rows = oc.root_rows(D, "AAA", answers, datetime(2026, 12, 9, 16, 0, tzinfo=calendar.NY), {}, close=100.0)
    assert {r["strike"]: (r["iv"], r["gamma"], r["td_iv"], r["greek_source"]) for r in rows} == {
        100.0: (None, None, None, None), 105.0: (None, None, None, None), 110.0: (4.9, 0.02, 4.9, "thetadata")}
    assert oc.atm_iv(rows) == 4.9


def test_an_earlier_day_quote_has_no_quote_at():
    prov = {"source": "thetadata", "source_as_of": D, "fetched_at": 1.0, "run_id": "r", "observed": True}
    old = {k: v.replace(f"{D.isoformat()}T15:59:58", "2026-12-08T15:59:58") for k, v in ANSWERS["AAA"].items()}
    answers = {stem: list(csv.DictReader(io.StringIO(old[key])))
               for stem, key in (("quote", "at_time/quote"), ("oi", "open_interest"), ("greeks", "greeks/eod"))}
    cut = datetime(2026, 12, 9, 16, 0, tzinfo=calendar.NY)
    rows = oc.root_rows(D, "AAA", answers, cut, prov, close=100.0)
    call = next(r for r in oc.quote_rows(rows) if r["option_type"] == "call")
    assert call["quote_at"] is None and call["spot"] == 100.0, "the board drops it; the Alpaca close is the spot"


def test_a_served_name_alpaca_holds_and_thetadata_lacks_leaves_the_session_to_alpaca(monkeypatch):
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"AAA", "EEE", "ZZZ"})
    tables.upsert(tables.ALPACA_CHAIN_SOURCE, tables.OPTION_QUOTE, [{**_quote_row(D, "ZZZ1", "alpaca"),
                                                                    "ticker": "ZZZ"}])
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
        assert any("ThetaData lacks 1 watch + earnings names (ZZZ)" in n for n in ctx.notes)
    assert not tables.partition_path(oc.SOURCE, "option_quote", D).exists()
    assert oc.parquet_path(D, "AAA").exists(), "the chain itself is still typed"


def test_nothing_asked_before_the_1720_evening(monkeypatch):
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 9, 16, 30, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
        assert ctx.next_check_due == D.isoformat(), "a pass before the evening must not close the day"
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


def test_a_by_hand_backfill_asks_a_past_session_and_the_daily_pass_resumes_it(monkeypatch):
    """avo 12 Dec 2026 "Evet": a Fetch with a date range asks the session its evening missed, now."""
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 12, 14, 0, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.fetch(ctx, D)
    assert asked == [] and not oc.done_path(D).exists(), "the ordinary pass still asks nothing past the evening"
    handler, asked = _handler(broken="EEE")
    with _ctx(handler) as ctx:
        oc.DATASET.backfill(ctx, D, D)
    assert {s for _, s, _ in asked if s} == {"AAA", "EEE"} and oc.by_hand(D)
    assert not oc.done_path(D).exists() and _quotes(D) == [], "a failed root leaves the session open, nothing typed"
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)
        oc.DATASET.to_parquet_all(ctx, raws)
    assert {s for _, s, _ in asked if s} == {"EEE"}, "the daily pass asks only what the by-hand session misses"
    assert oc.done_path(D).exists() and {r["ticker"] for r in _quotes(D)} == {"AAA", "EEE"}


def test_a_backfill_also_fills_far_contracts_so_the_session_closes_in_one_command(monkeypatch):
    """#2573 (measured 20 Dec 2026, #2550): sessions held every answer but stayed open, waiting for far_contracts."""
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 12, 14, 0, tzinfo=calendar.NY))
    for p in (far.done_path(D), far.answer_path(D, "eod"), far.answer_path(D, "oi")):
        p.unlink()
    chain, asked = _handler()
    s = D.isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        # far_contracts' end-of-day answer: an evening with no row anywhere stays open (#2273 item 25)
        if request.url.path.endswith("option/history/eod"):
            sym = request.url.params.get("symbol")
            return httpx.Response(200, text=EOD + f'"{sym}","{EXP}",100.000,"CALL",{s}T17:20:00.375,'
                                                  f'{s}T00:00:00.000,2,3,2,2.5,15,4,3,22,2.40,50,4,22,2.60,50\n')
        return chain(request)

    with _ctx(handler) as ctx:
        oc.DATASET.backfill(ctx, D, D)
    assert far.done_path(D).exists(), "the backfill asked far_contracts of the session"
    assert oc.done_path(D).exists(), "and the session closed in the same command"


def test_a_backfill_leaves_an_evening_not_over_to_its_evening():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.backfill(ctx, D, D)
        assert any("not over" in n for n in ctx.notes)
    assert asked == [] and not oc.by_hand(D)


def _liquidity(session: date) -> dict[str, list[dict]]:
    part = tables.partition_path(oc.SOURCE, "option_expiry_liquidity", session)
    if not part.exists():
        return {}
    cur = duckdb.connect().execute(f"SELECT * FROM read_parquet({base.sql_path(part)}) ORDER BY ticker, expiry")
    cols = [c[0] for c in cur.description]
    out: dict[str, list[dict]] = {}
    for r in cur.fetchall():
        row = dict(zip(cols, r))
        out.setdefault(row["ticker"], []).append(row)
    return out


def test_every_typed_root_writes_its_liquidity_and_a_root_not_served_takes_the_stock_close():
    """avo 12 Dec 2026 22:47 "evet": the Earnings Radar gate from ThetaData's chain."""
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert sorted(handler.stock) == ["BBB", "CCC"], "only the roots not served ask their stock close"
    liq = _liquidity(D)
    assert set(liq) == {"AAA", "BBB", "EEE"}, "CCC has no contract in the answers: no row"
    (bbb,) = liq["BBB"]
    assert bbb["spot"] == 99.5 and bbb["source"] == "thetadata", "BBB's spot is its stock close"
    assert (bbb["call_volume"], bbb["call_open_interest"]) == (15, 77)
    (aaa,) = liq["AAA"]
    assert aaa["spot"] == 101.0 and aaa["atm_strike"] is None, "AAA: the greeks' underlying; no put mid, no pair"
    assert base.read_raw_json(oc.typed_path(D))["liquidity"] == 3


def test_a_session_typed_before_the_liquidity_rows_is_typed_again_once_its_stock_closes_are_held():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    typed = base.read_raw_json(oc.typed_path(D))
    typed.pop("liquidity")
    base.write_raw_json(oc.typed_path(D), typed)
    assert oc.needs_typing(D)
    oc.answer_path(D, "stock", "CCC").unlink()
    assert not oc.needs_typing(D), "a stock close still missing: not typed again yet"
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = oc.DATASET.fetch(ctx, D)            # the evening is open: it asks CCC's close again
    assert handler.stock == ["CCC"] and asked == [] and raws == [oc.done_path(D)]


def _iv_rows(expiry: date, strike_ivs: dict[float, tuple], spot: float = 100.0) -> list[dict]:
    """Contract rows of one expiry: ``{strike: (call IV, put IV)}``, None for a side without one."""
    return [{"expiry": expiry, "strike": k, "right": right, "iv": iv, "spot": spot}
            for k, pair in strike_ivs.items() for right, iv in zip("CP", pair)]


def test_iv30_interpolates_the_at_the_money_iv_in_total_variance():
    s = date(2026, 12, 11)
    near = _iv_rows(date(2026, 12, 31), {95.0: (0.9, 0.9), 100.0: (0.20, 0.30), 105.0: (0.5, None)})   # 20 days
    far = _iv_rows(date(2027, 1, 20), {100.0: (0.40, 0.40), 110.0: (0.1, 0.1)})                       # 40 days
    zero = _iv_rows(date(2026, 12, 12), {100.0: (2.0, 2.0)})                                          # 1 day: left out
    assert oc.atm_iv(near) == pytest.approx(0.25), "the strike nearest the spot with both sides"
    want = ((0.5 * 0.25 ** 2 * 20 + 0.5 * 0.40 ** 2 * 40) / 30) ** 0.5
    assert oc.iv30(s, near + far + zero) == pytest.approx(want)


def test_iv30_takes_one_side_only_within_reach_and_is_none_without_an_iv():
    s = date(2026, 12, 11)
    assert oc.iv30(s, _iv_rows(date(2027, 1, 15), {100.0: (0.3, 0.3)})) == 0.3, "35 days: within reach"
    assert oc.iv30(s, _iv_rows(date(2027, 3, 19), {100.0: (0.3, 0.3)})) is None, "98 days: too far"
    assert oc.iv30(s, _iv_rows(date(2027, 1, 15), {100.0: (None, None)})) is None


def test_the_typed_session_writes_iv_daily_rows_of_source_thetadata():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    part = tables.partition_path(oc.SOURCE, "iv_daily", D)
    rows = duckdb.connect().execute(f"SELECT ticker, days, source, volatility FROM read_parquet({base.sql_path(part)}) "
                                    "ORDER BY ticker").fetchall()
    assert rows and {r[1] for r in rows} == {30} and {r[2] for r in rows} == {"thetadata"}
    assert all(r[3] > 0 for r in rows) and base.read_raw_json(oc.typed_path(D))["iv"] == len(rows)


def _table_rows(table: str, session: date = D) -> list[dict]:
    part = tables.partition_path(oc.SOURCE, table, session)
    if not part.exists():
        return []
    cur = duckdb.connect().execute(f"SELECT * FROM read_parquet({base.sql_path(part)})")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def test_the_typed_session_writes_the_derived_frozen_tables_and_records_the_count(monkeypatch):
    monkeypatch.setattr(names, "coming_reports", lambda session: {"EEE": (date(2026, 12, 11), "post-market")})
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))

    strike = _table_rows("option_strike")
    assert {(r["ticker"], r["set_name"]) for r in strike} == {
        ("AAA", "list"), ("EEE", "list"), ("EEE", "earnings")}
    assert {r["source"] for r in strike} == {"thetadata"}
    assert {r["run_id"] for r in strike} == {"run-1"} and {r["observed"] for r in strike} == {True}
    assert all(r["call_gamma_oi"] > 0 and r["put_gamma_oi"] < 0 for r in strike)
    assert {(r["ticker"], r["set_name"]) for r in _table_rows("option_expiry")} == {
        ("AAA", "list"), ("EEE", "list"), ("EEE", "earnings")}
    assert {r["ticker"] for r in _table_rows("option_daily")} == {"AAA", "EEE"}
    assert len(_table_rows("option_eod")) == 4
    (er,) = _table_rows("er_options")
    assert (er["ticker"], er["report_date"], er["report_session"]) == ("EEE", date(2026, 12, 11), "post-market")
    assert er["prints"] is None and er["source"] == "thetadata"
    typed = base.read_raw_json(oc.typed_path(D))
    assert typed["derived"] == 3 + 3 + 2 + 4 + 1 == 13


def test_a_session_typed_before_the_derived_rows_backfills_only_the_derived_tables(monkeypatch):
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    typed = base.read_raw_json(oc.typed_path(D))
    quote_bytes = tables.partition_path(oc.SOURCE, "option_quote", D).read_bytes()
    for name in ("option_strike", "option_expiry", "option_daily", "option_eod", "er_options"):
        p = tables.partition_path(oc.SOURCE, name, D)
        if p.exists():
            p.unlink()
    liquidity = tables.partition_path(oc.SOURCE, "option_expiry_liquidity", D)
    iv = tables.partition_path(oc.SOURCE, "iv_daily", D)
    liquidity.unlink()
    iv.unlink()
    typed.pop("derived")
    base.write_raw_json(oc.typed_path(D), typed)
    assert oc.needs_typing(D), "a session holding liquidity and iv but no derived rows is typed again"

    handler, asked = _handler()
    with _ctx(handler) as ctx:
        paths = oc.DATASET.to_parquet_all(ctx, [oc.done_path(D)])
    assert asked == [] and paths, "no network answer is asked or re-typed"
    assert not liquidity.exists() and not iv.exists(), "liquidity and iv rows are not retyped"
    assert tables.partition_path(oc.SOURCE, "option_quote", D).read_bytes() == quote_bytes
    assert not oc.needs_typing(D)
    rewritten = base.read_raw_json(oc.typed_path(D))
    assert all(rewritten[k] == v for k, v in typed.items()), "the old typed file keeps its content"
    assert rewritten["derived"] == 2 + 2 + 2 + 4 == 10
    assert {r["ticker"] for r in _table_rows("option_daily")} == {"AAA", "EEE"}
    assert not tables.partition_path(oc.SOURCE, "er_options", D).exists()


def test_a_derive_only_backfill_without_an_option_quote_partition_uses_the_served_names(monkeypatch):
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    tables.partition_path(oc.SOURCE, "option_quote", D).unlink()
    for name in ("option_strike", "option_expiry", "option_daily", "option_eod", "er_options"):
        p = tables.partition_path(oc.SOURCE, name, D)
        if p.exists():
            p.unlink()
    typed = base.read_raw_json(oc.typed_path(D))
    typed.pop("derived")
    base.write_raw_json(oc.typed_path(D), typed)
    assert oc.needs_typing(D)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, [oc.done_path(D)])
    assert asked == [] and {r["ticker"] for r in _table_rows("option_daily")} == {"AAA", "EEE"}
    assert base.read_raw_json(oc.typed_path(D))["derived"] == 10


def test_the_derived_rows_reach_the_options_file_and_read_names_their_source():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    with serving.build("options") as b:
        b.swap(tables.build_tables(b.con, list(tables.TABLES)))
    rows = read.option_daily("AAA")
    assert [(r["session_date"], r["source"]) for r in rows] == [(D, "thetadata")]
    assert rows[0]["status"] == read.dataset_status(oc.NAME)
    chain = read.option_chain("AAA", D)
    assert chain and {r["source"] for r in chain} == {"thetadata"}


def test_a_session_uw_holds_is_not_derived_so_its_uw_rows_stay_served():
    uw = tables.partition_path(tables.LIST_SOURCE, "option_eod", D)
    uw.parent.mkdir(parents=True)
    uw.touch()
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert base.read_raw_json(oc.typed_path(D))["derived"] == 0
    assert _table_rows("option_daily") == [] and _table_rows("option_eod") == []


def test_an_unreadable_job_list_leaves_the_session_to_derive_next_pass(monkeypatch):
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    typed = base.read_raw_json(oc.typed_path(D))
    typed.pop("derived")
    base.write_raw_json(oc.typed_path(D), typed)

    def unreadable():
        raise read.JobListUnreadable("locked")

    monkeypatch.setattr(names, "list_names", unreadable)
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, [oc.done_path(D)])
    assert "derived" not in base.read_raw_json(oc.typed_path(D)) and oc.needs_typing(D)


def test_a_class_share_is_asked_and_typed_under_the_spines_ticker(monkeypatch):
    """ThetaData writes ``ZQBB`` for the spine's ``ZQB-B``; it was never served, and its sums had a ticker no board asks (#2824)."""
    monkeypatch.setattr(common, "spine_tickers", lambda: {"AAA", "BBB", "EEE", "ZQB-B"})
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"AAA", "EEE", "ZQB-B"})
    monkeypatch.setitem(ANSWERS, "ZQBB", _root("ZQBB", "101.0", "15:59:58.000"))
    listed = _list() + f'"ZQBB","{EXP}",100.000,"CALL"\n'
    monkeypatch.setattr(sys.modules[__name__], "_list", lambda: listed)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert "ZQBB" in {s for _, s, _ in asked}, "asked under ThetaData's own symbol"
    rows = [r for r in _quotes(D) if r["option_symbol"].startswith("ZQBB")]
    assert len(rows) == 2 and {r["ticker"] for r in rows} == {"ZQB-B"}
    for table in ("option_expiry_liquidity", "iv_daily"):
        tickers = {r["ticker"] for r in _table_rows(table)}
        assert "ZQB-B" in tickers and "ZQBB" not in tickers, table


def test_a_class_shares_spot_is_the_close_the_alpaca_chain_read(monkeypatch):
    """Alpaca's plan holds the name with a dot (``ZQB.B``)."""
    monkeypatch.setattr(common, "spine_tickers", lambda: {"AAA", "EEE", "ZQB-B"})
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"AAA", "EEE", "ZQB-B"})
    monkeypatch.setattr(alpaca_chain, "read_plan", lambda session: {"etfs": []})
    monkeypatch.setattr(alpaca_chain, "spot_closes", lambda session, plan: {"ZQB.B": 100.25})
    monkeypatch.setitem(ANSWERS, "ZQBB", _root("ZQBB", "101.0", "15:59:58.000"))
    listed = _list() + f'"ZQBB","{EXP}",100.000,"CALL"\n'
    monkeypatch.setattr(sys.modules[__name__], "_list", lambda: listed)
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert {r["spot"] for r in _quotes(D) if r["ticker"] == "ZQB-B"} == {100.25}


def test_a_class_share_that_is_not_served_takes_its_spot_from_the_dotted_stock_symbol(monkeypatch):
    """The stock side knows ``ZQB.B``, not the option root ``ZQBB``: asked by the root there was no spot, no IV (#2824)."""
    monkeypatch.setattr(common, "spine_tickers", lambda: {"AAA", "CCC", "EEE", "ZQB-B"})
    monkeypatch.setitem(STOCK_CLOSE, "ZQB.B", "99.5")
    for stem in ("eod", "oi"):
        path = far.answer_path(D, stem)
        base.write_raw(path, base.read_raw(path).replace(b'"BBB"', b'"ZQBB"'))
    listed = _list().replace('"BBB"', '"ZQBB"')
    monkeypatch.setattr(sys.modules[__name__], "_list", lambda: listed)
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert sorted(handler.stock) == ["CCC", "ZQB.B"]
    assert oc.answer_path(D, "stock", "ZQBB").exists(), "the raw file keeps ThetaData's option root"
    (row,) = _liquidity(D)["ZQB-B"]
    assert row["spot"] == 99.5
    assert "ZQB-B" in {r["ticker"] for r in _table_rows("iv_daily")}


def _late(root: str, stems=("eod", "oi")) -> None:
    """``root``'s answers fetched by hand after the evening (``far.late_files``), its call's volume 15 and OI 77."""
    folder = base.raw_root() / "thetadata" / "far_contracts_missing" / D.isoformat()
    for stem in stems:
        text = base.read_raw(far.answer_path(D, stem)).decode()
        header, *rows = text.splitlines()
        row = next(r for r in rows if r.startswith('"BBB"')).replace('"BBB"', f'"{root}"')
        base.write_raw(folder / stem / f"{root}.csv.gz", f"{header}\n{row}\n".encode())


def test_late_answers_of_a_typed_session_type_those_roots_alone(monkeypatch):
    """#3161: about 1,600 roots were not asked from 17 Dec on; their answers came by hand and the stored rows stay."""
    monkeypatch.setitem(STOCK_CLOSE, "CCC", "99.5")
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert not oc.parquet_path(D, "CCC").exists() and not oc.needs_typing(D)
    kept = [oc.parquet_path(D, r) for r in ("AAA", "BBB", "EEE")] + [
        tables.partition_path(oc.SOURCE, name, D) for name in ("option_quote", "option_strike", "option_eod")]
    old = {p: p.read_bytes() for p in kept}
    before = {t: _table_rows(t) for t in ("option_expiry_liquidity", "iv_daily")}
    _late("CCC")
    assert oc.needs_typing(D)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        ctx.run_id = "run-2"
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert asked == [] and not oc.needs_typing(D)
    assert {p: p.read_bytes() for p in kept} == old
    for table, rows in before.items():
        now = _table_rows(table)
        assert [r for r in now if r["ticker"] != "CCC"] == rows, table
        assert {r["ticker"] for r in now} - {r["ticker"] for r in rows} == {"CCC"}, table
    typed = base.read_raw_json(oc.typed_path(D))
    assert typed["late"] == 2 and typed["iv"] == len(before["iv_daily"]) + 1


def _strikes(*strikes: float) -> set[tuple]:
    return {(EXP, k, right) for k in strikes for right in "CP"}


GRID = [k + 0.83 for k in range(20, 32)]


def test_open_interest_on_the_strikes_before_a_payout_moves_to_the_sessions_own():
    """#3211: the evening before a payout of 0.17 the strikes were 0.17 higher, and D's open interest still has them."""
    ours = _strikes(*GRID)
    ois = {(e, round(k + 0.17, 3), r): (k, r) for e, k, r in ours}
    assert oc.on_own_strikes(ours, ois) == {(e, k, r): (k, r) for e, k, r in ours}


def test_a_round_payout_gives_no_contract_its_neighbours_open_interest():
    ours = _strikes(5, 10, 20, 25, 40, 45, 60, 65, 80, 85)               # half of them find a wrong row as it is
    ois = {(e, k + 5.0, r): (k, r) for e, k, r in ours}
    assert oc.on_own_strikes(ours, ois) == {(e, k, r): (k, r) for e, k, r in ours}


def test_one_contract_that_does_not_fit_gets_none_and_the_others_their_own():
    """#3526: a strike first listed on the payout day left the whole root empty, 25 times in 18 sessions."""
    ours, new = _strikes(*GRID), (EXP, 40.0, "C")
    ois = {(e, round(k + 0.17, 3), r): (k, r) for e, k, r in ours}
    assert oc.on_own_strikes(ours | {new}, ois) == {(e, k, r): (k, r) for e, k, r in ours}      # 24 of 25: 0.96
    for right in "CP":
        ois.pop((EXP, 24.0, right))
    assert oc.on_own_strikes(ours, ois) == {}                            # 22 of 24: 0.92 is too few
    even = _strikes(*(k - 0.17 for k in range(21, 46)))
    ois = {(e, round(k + 0.17, 3), r): (k, r) for e, k, r in even}
    assert oc.on_own_strikes(even | _strikes(45.83), ois) == {(e, k, r): (k, r) for e, k, r in even}, "first listed on top"
    assert oc.on_own_strikes(even | _strikes(19.83), ois) == {}, "first listed below: 0.17 and 1.17 fit alike, so none is taken"
    ois |= dict.fromkeys(_strikes(46.0), 1)      # and the highest one, 45.83, gone: 1.17, the wrong amount, fits them all
    assert oc.on_own_strikes(even | _strikes(19.83), ois) == {}, "the smaller amount fits 25 of 26"


def test_new_contracts_on_a_round_payout_day_leave_the_root_empty_not_with_a_neighbours_value():
    ours = _strikes(10, 10.5, 11, 11.5, 12, *range(13, 21), 22, 24, 26, 28, 30, 35, 40)
    ois = {(e, k + 0.5, r): 1 for e, k, r in ours}
    new = {("2027-02-19", k, r) for k in (10.0, 15.0, 20.0) for r in "CP"}         # first listed on the payout day
    assert oc.on_own_strikes(ours | new, ois) == {}


def test_a_payout_as_large_as_the_strike_step_or_larger_is_seen_by_one_to_one_pairs_in_every_expiry():
    for by in (1.0, 1.17, 2.35):
        one = _strikes(*range(20, 60))
        assert oc.on_own_strikes(one, {(e, round(k + by, 3), r): 1 for e, k, r in one}) == {}, \
            "one expiry that gains its lowest strike and loses its highest shows the same two lists"
        ours = one | {("2027-02-19", k, r) for _, k, r in one}
        ois = {(e, round(k + by, 3), r): (e, k, r) for e, k, r in ours}
        assert oc.on_own_strikes(ours, ois) == {key: key for key in ours}, by
        new = {("2027-03-19", 20.0, right) for right in "CP"}
        assert oc.on_own_strikes(ours | new, ois) == {}, "a contract listed that day: no longer one to one, so empty"
    few = _strikes(*range(5, 14))
    assert oc.on_own_strikes(few, {(e, k + 1.0, r): 1 for e, k, r in few}) == {}, "too few to prove it"


def test_expiries_whose_lowest_strike_moved_up_do_not_hide_the_payouts_amount():
    """#3403: three other amounts at or below 0, each more frequent, left the payout's own one out of the three tried."""
    low = {"2027-02-19": 0.0, "2027-03-19": 0.0, "2027-04-16": -1.0, "2027-05-21": -1.0, "2027-06-18": -2.0, "2027-07-16": -2.0}
    ours = _strikes(*GRID) | {(e, k, r) for e in low for k in GRID for r in "CP"}
    ois = {(e, round(k + 0.17, 3), r): (e, k, r) for e, k, r in ours}
    for e, by in low.items():                     # a strike the session no longer lists, below the others
        ois |= {(e, round(GRID[0] + by, 3), r): None for r in "CP"}
    moved = oc.on_own_strikes(ours, ois)
    assert all(moved[key] == key for key in ours)


def test_an_ordinary_day_keeps_its_rows():
    ois = dict.fromkeys(_strikes(*GRID), 1)
    assert oc.on_own_strikes(_strikes(*GRID), ois) is ois
    assert oc.on_own_strikes(_strikes(*GRID, 40.83, 41.83), ois) is ois, "new strikes above"
    both = {**ois, **dict.fromkeys(_strikes(*(round(k + 0.17, 3) for k in GRID)), 1)}
    assert oc.on_own_strikes(_strikes(*GRID, 50), both) is both, "the day after a payout the file has both strikes"
    assert oc.on_own_strikes(_strikes(*(k + 50 for k in GRID)), ois) is ois, "a payout moves strikes down only"


def test_a_market_root_types_the_open_interest_of_the_strikes_before_its_payout():
    s = D.isoformat()
    line = '"{}","{}",{:.3f},"{}",{}\n'
    both = [(k, right) for k in GRID for right in ("CALL", "PUT")]
    rest = f"{s}T17:20:00.375,{s}T00:00:00.000,2,3,2,2.5,15,4,3,22,2.40,50,4,22,2.60,50"
    base.write_raw(far.answer_path(D, "eod"), (EOD + "".join(
        line.format(root, EXP, k, right, rest) for root in ("BBB", "CCC") for k, right in both)).encode())
    base.write_raw(far.answer_path(D, "oi"), (OI + "".join(   # AAA has no end-of-day row, CCC no open interest
        line.format(root, EXP, k + 0.17, right, f"{s}T06:30:01.000,{k:.0f}")
        for root in ("AAA", "BBB") for k, right in both)).encode())
    cut = datetime(2026, 12, 9, 16, 0, tzinfo=calendar.NY)
    rows = {root: oc.root_rows(D, root, answers, cut, {}, close=25.0) for root, answers in oc.far_answers(D)}
    assert set(rows) == {"BBB", "CCC"}
    assert {(r["strike"], r["open_interest"]) for r in rows["BBB"]} == {(k, int(f"{k:.0f}")) for k in GRID}
    assert len(rows["BBB"]) == 24 and all(r["open_interest"] is None for r in rows["CCC"])


def _oi_file(rows: dict[str, dict[float, int]]) -> None:
    s = D.isoformat()
    base.write_raw(far.answer_path(D, "oi"), (OI + "".join(
        f'"{root}","{EXP}",{k:.3f},"CALL",{s}T06:30:01.000,{n}\n' for root, by in rows.items() for k, n in by.items())).encode())


def test_a_root_that_carries_its_renamed_contracts_open_interest_is_found():
    old = {85.0: 9, 90.0: 500, 95.0: 40, 100.0: 77, 105.0: 12, 110.0: 0}
    _oi_file({"BBB": old, "BBB1": {**old, 105.0: 13},                    # a day's trades in one contract of the renamed root
              "CCC": {**old, 85.0: 1, 90.0: 2}, "CCC1": old,                 # two of five differ: its own
              "GGG": old, "GGG1": {85.0: 3}, "GGG2": old,                    # its second split
              "EEE": old, "FFF": {100.0: 1, 105.0: 0}, "FFF1": {100.0: 1, 105.0: 0}})        # one equal row is chance
    assert oc.renamed_roots(D) == {"BBB", "GGG"}
    small = {85.0 + 5 * i: 1 for i in range(5)}              # #3403: a thin root of its own beside an older, larger one
    _oi_file({"BBB": small, "BBB1": {**small, **{200.0 + i: 500 for i in range(40)}}})
    assert oc.renamed_roots(D) == set()
    base.write_raw(far.answer_path(D, "oi"), b"")
    assert oc.renamed_roots(D) == set()


def test_the_typed_session_leaves_a_renamed_roots_open_interest_empty():
    old = dict.fromkeys((90.0, 95.0, 100.0, 105.0, 110.0), 77)
    _oi_file({"AAA": old, "BBB": old, "BBB1": old})
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert _liquidity(D)["BBB"][0]["call_open_interest"] is None and _liquidity(D)["BBB"][0]["call_volume"] == 15


def test_the_nights_report_counts_the_roots_that_traded_without_open_interest():
    """#3211: 109 roots that trade never get an open interest from ThetaData, and nothing said so."""
    old = dict.fromkeys((90.0, 95.0, 100.0, 105.0, 110.0), 77)
    _oi_file({"AAA": old, "BBB": old, "BBB1": old})                      # BBB: not surely its own, so left empty
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    with duckdb.connect() as con:
        bare = con.execute(f"SELECT root FROM read_parquet('{oc.parquet_path(D, 'x').parent}/*.parquet', union_by_name = true) "
                           "GROUP BY root HAVING sum(day_volume) > 0 AND count(open_interest) = 0").fetchall()
    assert ("BBB",) in bare and f", traded roots without open interest {len(bare)}" in oc.evening_report(D)



def test_an_open_interest_row_that_stands_twice_counts_once():
    """#3403: four of ten equal rows, each twice in the file, read as eight."""
    own = {85.0 + 5 * i: 10 + i for i in range(10)}
    other = {k: n if i < 4 else n + 50 for i, (k, n) in enumerate(own.items())}
    _oi_file({"BBB": own, "BBB1": other})
    path = far.answer_path(D, "oi")
    header, *rows = base.read_raw(path).decode().splitlines(keepends=True)
    base.write_raw(path, "".join([header, *rows, *(r for r in rows if r.startswith('"BBB1"'))]).encode())
    assert oc.renamed_roots(D) == set()


def test_a_row_without_a_symbol_is_left_out_of_a_served_roots_answer():
    with _ctx(_handler()[0]) as ctx:
        folder = oc.DATASET.fetch(ctx, D)
        path = oc.answer_path(D, "oi", "AAA")
        text = base.read_raw(path).decode()
        first = text.splitlines()[1]
        base.write_raw(path, (text + first.replace('"AAA"', "", 1).rsplit(",", 1)[0] + ",9999\n").encode())
        oc.DATASET.to_parquet_all(ctx, folder)
    assert {r["open_interest"] for r in _quotes(D) if r["ticker"] == "AAA"} == {120, 80}


def test_a_late_open_interest_that_comes_after_its_end_of_day_answer_is_typed(monkeypatch):
    monkeypatch.setitem(STOCK_CLOSE, "CCC", "99.5")
    _late("CCC", ("eod",))
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert _liquidity(D)["CCC"][0]["call_open_interest"] in (None, 0) and not oc.needs_typing(D)
    _late("CCC", ("oi",))
    assert oc.needs_typing(D)
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert _liquidity(D)["CCC"][0]["call_open_interest"] == 77 and not oc.needs_typing(D)


def test_a_root_whose_open_interest_comes_late_leaves_the_nights_count(monkeypatch):
    monkeypatch.setitem(STOCK_CLOSE, "CCC", "99.5")
    for stem, counted in (("eod", True), ("oi", False)):
        _late("CCC", (stem,))
        with _ctx(_handler()[0]) as ctx:
            oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
        assert ("CCC" in base.read_raw_json(oc.typed_path(D))["no_oi"]) is counted, stem


def test_late_answers_held_before_the_first_typing_are_typed_with_the_session():
    _late("CCC")
    with _ctx(_handler()[0]) as ctx:
        oc.DATASET.to_parquet_all(ctx, oc.DATASET.fetch(ctx, D))
    assert oc.parquet_path(D, "CCC").exists() and oc.parquet_path(D, "BBB").exists() and not oc.needs_typing(D)


def test_a_session_that_lost_many_names_is_named(monkeypatch):
    for day, n in (("2026-12-15", 4783), ("2026-12-16", 4765), ("2026-12-17", 4230), ("2026-12-18", 4212)):
        base.write_raw_json(oc.typed_path(date.fromisoformat(day)), {"iv": n})
    (found,) = oc.names_dropped()
    assert found[:2] == ("names_dropped", "2026-12-17") and "4,230" in found[2] and "4,765" in found[2]


# ── half days (#2867) ──

HALF = date(2026, 12, 24)


def test_a_half_days_evening_is_asked_at_its_own_close(monkeypatch):
    """The full day stands in the same test: alone it passes without the fix (``scripts/red_on_base.py``)."""
    _far(HALF)
    for day, want in ((D, {"AAA": "16:00:00.000", "EEE": "16:15:00.000"}),
                      (HALF, {"AAA": "13:00:00.000", "EEE": "13:15:00.000"})):
        monkeypatch.setattr(calendar, "now_ny", lambda day=day: datetime(day.year, day.month, day.day, 18, 0,
                                                                         tzinfo=calendar.NY))
        handler, asked = _handler()
        with _ctx(handler) as ctx:
            oc.DATASET.fetch(ctx, day)
        assert {s: t for p, s, t in asked if p.endswith("at_time/quote")} == want, day


def _half_day_raw() -> None:
    """The stored evening of 24 Dec 2026 as it was asked, at 16:00 and 16:15: the last quotes are of the 13:00 close."""
    for root in ("AAA", "EEE"):
        for stem, key in (("quote", "at_time/quote"), ("oi", "open_interest"), ("greeks", "greeks/eod")):
            text = (ANSWERS[root][key].replace(D.isoformat(), HALF.isoformat())
                    .replace("T15:59:58", "T12:59:58").replace("T16:14:59", "T13:14:59"))
            base.write_raw(oc.answer_path(HALF, stem, root), text.encode())
    base.write_raw(oc.answer_path(HALF, "stock", "BBB"), b"")
    _far(HALF)
    base.write_raw_json(oc.plan_path(HALF), {"session_date": HALF.isoformat(), "roots": ["AAA", "BBB", "EEE"],
                                             "etfs": ["EEE"], "quote_roots": ["AAA", "EEE"]})
    base.write_raw_json(oc.done_path(HALF), {"session_date": HALF.isoformat()})


def _type(session: date, run_id: str = "run-1") -> list[dict]:
    with _ctx(_handler()[0]) as ctx:
        ctx.run_id = run_id
        oc.DATASET.to_parquet_all(ctx, [oc.done_path(session)])
    return _quotes(session)


def test_a_half_days_quotes_are_asked_at_its_close_and_count():
    assert f"{oc.cutoff_of(HALF, 'AAA', {'EEE'}):%H:%M}" == "13:00"
    assert f"{oc.cutoff_of(HALF, 'EEE', {'EEE'}):%H:%M}" == "13:15"
    assert f"{oc.cutoff_of(D, 'AAA', {'EEE'}):%H:%M} {oc.cutoff_of(D, 'EEE', {'EEE'}):%H:%M}" == "16:00 16:15"
    _half_day_raw()
    calls = {r["ticker"]: r for r in _type(HALF) if r["bid"]}
    assert {t: r["quote_stale"] for t, r in calls.items()} == {"AAA": False, "EEE": False}
    assert {t: r["quote_cutoff"][11:16] for t, r in calls.items()} == {"AAA": "13:00", "EEE": "13:15"}
    assert all(r["iv"] for r in calls.values())
    raw = oc.answer_path(HALF, "quote", "AAA")                # more than the allowed age before 13:00: stale
    base.write_raw(raw, base.read_raw(raw).replace(b"T12:59:58", b"T12:29:58"))
    oc.typed_path(HALF).unlink()
    assert {r["ticker"]: r["quote_stale"] for r in _type(HALF) if r["bid"]} == {"AAA": True, "EEE": False}


def test_a_session_typed_again_keeps_the_names_it_had(monkeypatch):
    """The 24 December step types the session again days later: the watch list and the reports may have moved on by
    then, and a name left out of any table would keep its old rows there."""
    monkeypatch.setattr(names, "coming_reports", lambda session: {"EEE": (date(2026, 12, 28), "premarket")})
    _half_day_raw()
    first = _type(HALF)
    derived = ("option_strike", "option_expiry", "option_daily", "option_eod", "er_options")
    count = {t: len(_table_rows(t, HALF)) for t in derived}
    assert all(count.values()), count
    oc.typed_path(HALF).rename(oc.typed_path(HALF).with_name("typed_before.json.gz"))
    assert oc.needs_typing(HALF)
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"EEE"})
    monkeypatch.setattr(names, "list_names", lambda: ["SPX"])
    monkeypatch.setattr(names, "coming_reports", lambda session: {})
    again = _type(HALF, "run-2")
    assert {r["option_symbol"] for r in again} == {r["option_symbol"] for r in first}
    assert {r["run_id"] for r in again} == {"run-2"}, "no name keeps its old rows"
    for table in derived:
        rows = _table_rows(table, HALF)
        assert len(rows) == count[table] and {r["run_id"] for r in rows} == {"run-2"}, table
    (er,) = _table_rows("er_options", HALF)
    assert er["report_date"] == date(2026, 12, 28)


def test_a_session_typed_again_takes_in_no_new_name(monkeypatch):
    """BBB joined the watch list after the session: its root was never asked for the cutoff quote, and the row it
    would get from the end of the day carries no quote time. On a first typing it is served as before."""
    monkeypatch.setattr(names, "list_names", lambda: ["SPX", "AAA", "BBB", "EEE"])
    _half_day_raw()
    first = {r["ticker"] for r in _type(HALF)}
    oc.typed_path(HALF).unlink()
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"AAA", "BBB", "EEE"})
    assert {r["ticker"] for r in _type(HALF, "run-2")} == first == {"AAA", "EEE"}
    assert {r["ticker"] for r in _table_rows("option_eod", HALF)} == {"AAA", "EEE"}
    tables.partition_path(oc.SOURCE, "option_quote", HALF).unlink()
    oc.typed_path(HALF).unlink()
    assert "BBB" in {r["ticker"] for r in _type(HALF, "run-3")}


def test_a_name_with_derived_rows_and_no_quote_is_derived_again(monkeypatch):
    """AAA's cutoff quote never came, so it stands in the derived tables only; then it left the watch list."""
    _half_day_raw()
    base.write_raw(oc.answer_path(HALF, "quote", "AAA"), b"")
    assert {r["ticker"] for r in _type(HALF)} == {"EEE"}
    assert {r["ticker"] for r in _table_rows("option_daily", HALF)} == {"AAA", "EEE"}
    oc.typed_path(HALF).unlink()
    monkeypatch.setattr(alpaca_chain, "watch_earnings_served", lambda session: {"EEE"})
    _type(HALF, "run-2")
    for table in ("option_strike", "option_expiry", "option_daily", "option_eod"):
        assert {(r["ticker"], r["run_id"]) for r in _table_rows(table, HALF)} == {("AAA", "run-2"), ("EEE", "run-2")}, table
