"""``thetadata/vix_chain`` (avo 18 Dec 2026, "B"). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
from datetime import date, datetime

import duckdb
import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.build.options import thetadata_vix_chain as vc

D = date(2026, 12, 9)          # a Wednesday; the session before is 8 Dec
PAST = date(2026, 12, 8)
NEXT, FAR = "2026-12-16", "2027-01-20"
EVENING = datetime(2026, 12, 9, 17, 30, tzinfo=calendar.NY)

OI = "symbol,expiration,strike,right,timestamp,open_interest\n"
EOD = ("symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,"
       "bid_condition,ask_size,ask_exchange,ask,ask_condition\n")
QUOTE = ("symbol,expiration,strike,right,timestamp,bid_size,bid_exchange,bid,bid_condition,"
         "ask_size,ask_exchange,ask,ask_condition\n")
GREEKS = "symbol,expiration,strike,right,timestamp,delta,gamma,implied_vol,underlying_price\n"


def _contracts(cls: str, day: str) -> dict[str, str]:
    """A call and a put at 20 on the next expiry, and a call on the session's own expiry."""
    rows = ((NEXT, "20.000", "CALL", 100, 5, "0.5,0.1,0.9"), (NEXT, "20.000", "PUT", 200, 6, "-0.5,0.1,0.9"),
            (day, "18.000", "CALL", 50, 3, "1,0,0"))
    return {"open_interest": OI + "".join(f'"{cls}","{x}",{k},"{r}",{day}T06:30:01.000,{o}\n' for x, k, r, o, _, _ in rows),
            "history/eod": EOD + "".join(f'"{cls}","{x}",{k},"{r}",{day}T17:17:00.000,{day}T00:00:00.000,0,0,0,1,{v},1,'
                                         f'1,5,1,50,1,5,2,50\n' for x, k, r, _, v, _ in rows),
            "at_time/quote": QUOTE + "".join(f'"{cls}","{x}",{k},"{r}",{day}T16:14:00.000,1,5,1.4,50,1,5,1.6,50\n'
                                             for x, k, r, _, _, _ in rows),
            "greeks/eod": GREEKS + "".join(f'"{cls}","{x}",{k},"{r}",{day}T17:15:00.000,{g},23.25\n'
                                           for x, k, r, _, _, g in rows)}


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    monkeypatch.setattr(calendar, "now_ny", lambda: EVENING)
    monkeypatch.setattr(calendar, "latest_complete_session", lambda *a, **k: D)
    monkeypatch.setattr(vc, "vix_closes", lambda start: {})


def _handler(missing: str | None = None):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, sym = request.url.path, request.url.params.get("symbol")
        day = request.url.params.get("date") or request.url.params.get("start_date")
        asked.append((path, sym))
        if missing and sym == missing:
            return httpx.Response(472, text="")
        if path.endswith("at_time/quote") and request.url.params.get("time_of_day") != "16:14:00.000":
            return httpx.Response(404, text="")
        for key, body in _contracts(sym, f"{day[:4]}-{day[4:6]}-{day[6:]}").items():
            if path.endswith(key):
                return httpx.Response(200, text=body)
        return httpx.Response(404, text="")

    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=vc.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def _strike_row(day: date, expiry: str) -> dict:
    part = tables.partition_path(vc.SOURCE, vc.STRIKE_TABLE, day)
    got = duckdb.sql(f"SELECT * FROM read_parquet('{part}') WHERE expiry = DATE '{expiry}'").fetchall()
    return dict(zip(vc.VIX_CHAIN_EXPIRY_STRIKE.columns, got[0]))


def test_the_evening_asks_the_quote_before_the_close_and_types_thetadatas_greeks_on_the_underlying():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = vc.DATASET.fetch(ctx, D)
        vc.DATASET.to_parquet_all(ctx, raws)
    assert len(asked) == 8 and not any("index" in p for p, _ in asked)
    assert [s for p, s in asked if p.endswith("at_time/quote")] == ["VIX", "VIXW"]
    assert vc.spx._csv(vc.spot_path(D))[0]["from"] == "thetadata underlying_price"
    row = _strike_row(D, NEXT)
    assert row["spot"] == 23.25 and row["call_oi"] == 200 and row["put_oi"] == 400, "VIX and VIXW summed"
    assert row["call_gex"] > 0 > row["put_gex"] and row["oi_date"] == PAST
    part = tables.partition_path(vc.SOURCE, vc.CHAIN_TABLE, D)
    src = duckdb.sql(f"SELECT DISTINCT greek_source FROM read_parquet('{part}') WHERE expiry > DATE '{D}'").fetchall()
    assert src == [("thetadata",)], "no greeks of ours: Black-76 on the index level is wrong for VIX"
    assert _strike_row(D, D.isoformat())["with_greeks"] == 0, "the session's own expiry has no greeks"
    quotes = [q for q in vc.closing_quotes(D) if q["expiry"] == date.fromisoformat(NEXT)]
    assert [(q["strike"], q["right"], q["bid"], q["ask"]) for q in quotes] == [
        (20.0, "C", 1.4, 1.6)] * 2 + [(20.0, "P", 1.4, 1.6)] * 2, "both classes, with the 16:14 quote"
    assert vc.closing_quotes(PAST) == []


def test_the_quote_is_asked_a_minute_before_the_options_close():
    params = dict((stem, p) for stem, _, p in vc.ENDPOINTS)["quote"]
    assert vc._params("quote", params, "VIX", D)["time_of_day"] == "16:14:00.000"
    assert vc._params("quote", params, "VIX", date(2026, 12, 24))["time_of_day"] == "13:14:00.000", "a half day"
    assert vc._params("quote", params, "VIX", date(2024, 12, 18))["time_of_day"] == "16:14:00.000", "before the table"


def test_a_quote_from_another_day_is_not_taken():
    for cls, day in (("VIX", PAST), ("VIXW", D)):
        base.write_raw(vc.answer_path(D, cls, "quote"), _contracts(cls, day.isoformat())["at_time/quote"].encode())
    rows = [{"trading_class": cls, "expiry": date.fromisoformat(NEXT), "strike": 20.0, "right": "C"} for cls in vc.CLASSES]
    vc._add_quotes(D, rows)
    assert "bid" not in rows[0] and (rows[1]["bid"], rows[1]["ask"]) == (1.4, 1.6)


def test_the_evening_leaves_a_472_open_and_asks_nothing_before_1720(monkeypatch):
    handler, _ = _handler(missing="VIXW")
    with _ctx(handler) as ctx:
        assert vc.DATASET.fetch(ctx, D) == [] and not vc.done_path(D).exists()
        assert ctx.next_check_due == D.isoformat() and "VIXW" in ctx.pending[vc.NAME]["stopped"]
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 10, 16, 30, tzinfo=calendar.NY))
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        assert vc.DATASET.fetch(ctx, date(2026, 12, 10)) == [] and asked == []


def test_history_uses_the_stores_close_keeps_a_472_as_no_data_and_stops_before_the_evenings_session(monkeypatch):
    monkeypatch.setattr(vc, "vix_closes", lambda start: {PAST.isoformat(): 21.5})
    handler, asked = _handler(missing="VIXW")
    with _ctx(handler) as ctx:
        vc.DATASET.backfill(ctx, PAST, D)
    assert not vc.done_path(D).exists(), "the latest complete session is the evening's"
    done = base.read_raw_json(vc.done_path(PAST))
    assert done["history"] and done["no_data"] == ["VIXW_oi", "VIXW_eod", "VIXW_greeks"]
    assert len(asked) == 6 and _strike_row(PAST, NEXT)["spot"] == 21.5
    assert {(q["bid"], q["ask"]) for q in vc.closing_quotes(PAST)} == {(1.0, 2.0)}, "no 16:14 quote: the day's last"


def test_history_asks_nothing_for_a_seeded_session_and_types_a_done_one_again():
    keys = {"oi": "open_interest", "eod": "history/eod", "greeks": "greeks/eod"}
    for cls in vc.CLASSES:
        for stem, key in keys.items():
            base.write_raw(vc.answer_path(PAST, cls, stem), _contracts(cls, PAST.isoformat())[key].encode())
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        vc.DATASET.backfill(ctx, PAST, PAST)
        assert asked == [] and tables.partition_path(vc.SOURCE, vc.STRIKE_TABLE, PAST).exists()
        tables.partition_path(vc.SOURCE, vc.STRIKE_TABLE, PAST).unlink()
        vc.DATASET.backfill(ctx, PAST, PAST)
    assert asked == [] and tables.partition_path(vc.SOURCE, vc.STRIKE_TABLE, PAST).exists()


def test_the_dataset_serves_its_strike_table_at_options_8():
    from revenuechaser.rcdata.build import DATASETS
    assert DATASETS[vc.NAME].tables == ("vix_chain_expiry_strike",)
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        vc.DATASET.to_parquet_all(ctx, vc.DATASET.fetch(ctx, D))
        con = duckdb.connect()
        assert vc.DATASET.build(ctx, con) == {"vix_chain_expiry_strike": 2}, "VIX and VIXW summed per strike"
    assert con.execute("SELECT count(DISTINCT expiry) FROM vix_chain_expiry_strike").fetchone()[0] == 2
