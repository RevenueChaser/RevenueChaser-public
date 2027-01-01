"""``thetadata/spx_chain`` (ThetaData plan v3.2 step 1). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
from datetime import date, datetime

import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.build.options import thetadata_spx_chain as sc

D = date(2026, 12, 9)          # a Wednesday; the session before is 8 Dec
NEXT = "2026-12-10"
FAR = "2027-01-15"
EVENING = datetime(2026, 12, 9, 17, 30, tzinfo=calendar.NY)

QUOTE = ("symbol,expiration,strike,right,timestamp,bid_size,bid_exchange,bid,bid_condition,ask_size,ask_exchange,ask,"
         "ask_condition\n")
OI = "symbol,expiration,strike,right,timestamp,open_interest\n"
EOD = ("symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,"
       "bid_condition,ask_size,ask_exchange,ask,ask_condition\n")
GREEKS = "symbol,expiration,strike,right,timestamp,delta,gamma,implied_vol,underlying_price\n"
INDEX = ("created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,bid_condition,ask_size,"
         "ask_exchange,ask,ask_condition\n2026-12-09T17:15:15.000,2026-12-09T16:04:30.000,1,1,1,1000.00,0,0,0,0,0,0,0,"
         "0,0,0\n")


def _contracts(cls: str) -> dict[str, str]:
    """A call and a put at 1000 on the next day's expiry, a call on the session's own expiry, and a far put with no
    quote (ThetaData's greeks are its fallback)."""
    q = (f'"{cls}","{NEXT}",1000.000,"CALL",2026-12-09T16:14:59.000,1,5,10.00,50,1,5,11.00,50\n'
         f'"{cls}","{NEXT}",1000.000,"PUT",2026-12-09T16:14:59.000,1,5,9.00,50,1,5,10.00,50\n'
         f'"{cls}","2026-12-09",990.000,"CALL",2026-12-09T16:14:59.000,1,5,9.00,50,1,5,11.00,50\n'
         f'"{cls}","{FAR}",900.000,"PUT",2026-12-09T16:14:59.000,0,0,0.00,0,0,0,0.00,0\n')
    o = (f'"{cls}","{NEXT}",1000.000,"CALL",2026-12-09T06:30:01.000,100\n'
         f'"{cls}","{NEXT}",1000.000,"PUT",2026-12-09T06:30:01.000,200\n'
         f'"{cls}","2026-12-09",990.000,"CALL",2026-12-09T06:30:01.000,50\n'
         f'"{cls}","{FAR}",900.000,"PUT",2026-12-09T06:30:01.000,7\n')
    e = "".join(f'"{cls}","{x}",{k},"{r}",2026-12-09T17:17:00.000,2026-12-09T00:00:00.000,0,0,0,0,{v},1,1,5,1,50,1,5,2,50\n'
                for x, k, r, v in ((NEXT, "1000.000", "CALL", 5), (NEXT, "1000.000", "PUT", 6),
                                   ("2026-12-09", "990.000", "CALL", 3), (FAR, "900.000", "PUT", 0)))
    g = (f'"{cls}","{NEXT}",1000.000,"CALL",2026-12-09T17:15:00.000,0.5,0.01,0.2,1000\n'
         f'"{cls}","{NEXT}",1000.000,"PUT",2026-12-09T17:15:00.000,-0.5,0.01,0.2,1000\n'
         f'"{cls}","2026-12-09",990.000,"CALL",2026-12-09T17:15:00.000,1,0,0,1000\n'
         f'"{cls}","{FAR}",900.000,"PUT",2026-12-09T17:15:00.000,-0.2,0.002,0.25,1000\n')
    return {"at_time/quote": QUOTE + q, "open_interest": OI + o, "history/eod": EOD + e, "greeks/eod": GREEKS + g}


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    monkeypatch.setattr(calendar, "now_ny", lambda: EVENING)


def _handler(missing: str | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        asked.append((path, sym))
        if path.endswith("index/history/eod"):
            return httpx.Response(200, text=INDEX)
        if missing and sym == missing:
            return httpx.Response(472, text="")
        for key, body in _contracts(sym).items():
            if path.endswith(key):
                return httpx.Response(200, text=body)
        return httpx.Response(404, text="")

    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=sc.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def test_a_472_on_one_class_leaves_the_session_open():
    handler, _ = _handler(missing="SPXW")
    with _ctx(handler) as ctx:
        assert sc.DATASET.fetch(ctx, D) == []
        assert not sc.done_path(D).exists()
        assert ctx.next_check_due == D.isoformat()
        assert "SPXW" in ctx.pending[sc.NAME]["stopped"]


def test_nothing_asked_before_the_1715_report(monkeypatch):
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 9, 16, 30, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        assert sc.DATASET.fetch(ctx, D) == []
        assert ctx.next_check_due == D.isoformat(), "a pass before the evening must not close the day"
    assert asked == []


def test_a_done_session_types_rows_with_oi_date_and_our_greeks():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = sc.DATASET.fetch(ctx, D)
        assert sc.done_path(D).exists() and len(asked) == 9
        answers = {cls: {stem: sc._csv(sc.answer_path(D, cls, stem)) for stem, _, _ in sc.ENDPOINTS}
                   for cls in sc.CLASSES}
        prov = {"source": "thetadata", "source_as_of": D, "fetched_at": 0.0, "run_id": "r", "observed": True}
        rows = sc.contract_rows(D, 1000.0, answers, prov)
        sc.DATASET.to_parquet_all(ctx, raws)
    by = {(r["trading_class"], r["expiry"].isoformat(), r["right"], r["strike"]): r for r in rows}
    call, put = by[("SPXW", NEXT, "C", 1000.0)], by[("SPXW", NEXT, "P", 1000.0)]
    assert call["greek_source"] == put["greek_source"] == "ours"
    assert call["gamma"] > 0 and put["gamma"] > 0, "gamma unsigned: strike_rows signs puts"
    assert call["delta"] > 0 > put["delta"]
    assert all(r["oi_date"] == date(2026, 12, 8) for r in rows)
    same_day = by[("SPXW", "2026-12-09", "C", 990.0)]
    assert same_day["gamma"] is None and same_day["open_interest"] == 50 and same_day["volume"] == 3
    far = by[("SPXW", FAR, "P", 900.0)]
    assert far["greek_source"] == "thetadata" and far["gamma"] == 0.002
    part = tables.partition_path(sc.SOURCE, sc.STRIKE_TABLE, D)
    import duckdb
    got = duckdb.sql(f"SELECT * FROM read_parquet('{part}') WHERE expiry = DATE '{NEXT}'").fetchall()
    cols = [c for c, _ in tables.SPX_CHAIN_EXPIRY_STRIKE.schema]
    row = dict(zip(cols, got[0]))
    assert row["call_oi"] == 200 and row["put_oi"] == 400, "SPX and SPXW summed, calls on the call side"
    assert row["call_gex"] > 0 > row["put_gex"]
    assert row["oi_date"] == date(2026, 12, 8) and row["source"] == "thetadata"


def test_the_table_is_owned_by_thetadata():
    t = tables.SPX_CHAIN_EXPIRY_STRIKE
    assert t.owner == "thetadata" and sc.SOURCE in t.sources and "ibkr/spx_chain" in t.sources


PAST = date(2026, 12, 8)        # the last session before LIVE_FROM (9 Dec): history


def _seed(session: date, stems=("oi", "eod", "greeks")):
    keys = {"oi": "open_interest", "eod": "history/eod", "greeks": "greeks/eod"}
    for cls in sc.CLASSES:
        for stem in stems:
            base.write_raw(sc.answer_path(session, cls, stem), _contracts(cls)[keys[stem]].encode())


def test_history_types_a_seeded_past_session_with_the_stores_spot_and_asks_nothing(monkeypatch):
    _seed(PAST)
    monkeypatch.setattr(sc, "spx_closes", lambda start: {PAST.isoformat(): 1001.0})
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        sc.DATASET.backfill(ctx, PAST, D)
    assert asked == [], "every answer was held; a past session has no quote to ask"
    done = base.read_raw_json(sc.done_path(PAST))
    assert done["history"] and done["quote"] is False and done["no_data"] == []
    assert sc.LIVE_FROM == D and not sc.done_path(D).exists(), "a live session is the evening's, not history's"
    assert sc._csv(sc.spot_path(PAST))[0]["close"] == "1001.0"
    import duckdb
    part = tables.partition_path(sc.SOURCE, sc.STRIKE_TABLE, PAST)
    got = duckdb.sql(f"SELECT call_gex, put_gex FROM read_parquet('{part}') WHERE expiry = DATE '{NEXT}'").fetchall()
    assert got and got[0][0] > 0 > got[0][1], "ThetaData's greeks stand in for the missing 16:15 mid"


def test_history_asks_a_missing_answer_keeps_a_472_as_no_data_and_falls_back_to_the_underlying(monkeypatch):
    _seed(PAST, stems=("oi", "eod", "greeks"))
    for cls in sc.CLASSES:
        sc.answer_path(PAST, cls, "oi").unlink()
    monkeypatch.setattr(sc, "spx_closes", lambda start: {})
    handler, asked = _handler(missing="SPXW")
    with _ctx(handler) as ctx:
        sc.DATASET.backfill(ctx, PAST, PAST)
    assert sorted(sym for path, sym in asked) == ["SPX", "SPXW"] and all("open_interest" in p for p, _ in asked)
    assert base.read_raw_json(sc.done_path(PAST))["no_data"] == ["SPXW_oi"]
    assert sc._csv(sc.spot_path(PAST))[0]["from"] == "thetadata underlying_price"


def test_history_without_any_spot_leaves_the_session_open(monkeypatch):
    _seed(PAST, stems=("oi", "eod"))
    monkeypatch.setattr(sc, "spx_closes", lambda start: {})
    with _ctx(lambda r: httpx.Response(472, text="")) as ctx:
        sc.DATASET.backfill(ctx, PAST, PAST)
        assert "no SPX close stored and no underlying_price" in "; ".join(ctx.notes)
    assert not sc.done_path(PAST).exists()


def test_history_types_again_a_done_session_a_stopped_run_left_without_its_partition(monkeypatch):
    _seed(PAST)
    monkeypatch.setattr(sc, "spx_closes", lambda start: {PAST.isoformat(): 1001.0})
    base.write_raw(sc.spot_path(PAST), b"close,from\n1001.0,store index:SPX\n")
    base.write_raw_json(sc.done_path(PAST), {"session_date": PAST.isoformat(), "history": True})
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        sc.DATASET.backfill(ctx, PAST, PAST)
    assert asked == [] and tables.partition_path(sc.SOURCE, sc.STRIKE_TABLE, PAST).exists()


# ── half days (#2867) ──

HALF, FULL = date(2026, 12, 24), date(2026, 12, 23)


def test_a_half_days_quote_is_asked_and_priced_at_1315():
    """The full day before it is in the same test: alone it passes without the fix (``scripts/red_on_base.py``)."""
    ask = {stem: params for stem, _, params in sc.ENDPOINTS}["quote"]
    prov = {"source": "thetadata", "source_as_of": HALF, "fetched_at": 0.0, "run_id": "r", "observed": True}
    for session, at in ((HALF, "13:15"), (FULL, "16:15")):
        assert sc._params(ask, "SPX", session)["time_of_day"] == f"{at}:00.000"
        rows = sc.contract_rows(session, 1000.0, {"SPX": {"quote": [
            {"expiration": FAR, "strike": "1000.000", "right": "CALL", "bid": "10.00", "ask": "11.00"}]}}, prov, ("SPX",))
        when = datetime.fromisoformat(f"{session}T{at}:00-05:00")
        want, _ = sc.alpaca_chain.ours(1000.0, 1000.0, date.fromisoformat(FAR), "C", 10.5, when)
        assert rows[0]["iv"] == pytest.approx(want["iv"], rel=1e-12), session


def test_charm_and_vanna_count_from_close_to_close():
    hours = {(FULL, HALF): 21, (HALF, date(2026, 12, 28)): 99, (FULL, date(2026, 12, 28)): 120}
    assert {k: round(sc.ibkr_spx_chain.years_to(*k) * 365 * 24, 6) for k in hours} == hours
