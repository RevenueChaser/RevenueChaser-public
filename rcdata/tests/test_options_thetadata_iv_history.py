"""``thetadata/iv_history`` (#2019; avo 13 Dec 2026 "Direk thetadata yi cek"). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
import csv
import io
from datetime import date, timedelta

import duckdb
import httpx
import pytest

from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.build.options import thetadata_iv_history as ih
from revenuechaser.rcdata.build.options import thetadata_option_chain as oc
from revenuechaser.rcdata.build.ownership import common

D = date(2026, 11, 2)                                   # a Monday
EOD = ("symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,bid_size,bid_exchange,bid,"
       "bid_condition,ask_size,ask_exchange,ask,ask_condition\n")
STOCK = "created,last_trade,open,high,low,close,volume\n"


def _eod() -> str:
    s = D.isoformat()
    lines = []
    for exp, call, put in (("2026-11-27", ("2.90", "3.10"), ("2.90", "3.10")),      # 25 days
                           ("2026-12-04", ("3.40", "3.60"), ("3.40", "3.60")),      # 32 days
                           ("2026-11-03", ("0.90", "1.10"), ("0.90", "1.10"))):     # 1 day: left out
        for k in ("95.000", "100.000", "105.000"):
            for right, (b, a) in (("CALL", call), ("PUT", put)):
                lines.append(f'"AAA","{exp}",{k},"{right}",{s}T17:15:00.000,{s}T15:59:00.000,1,1,1,1,5,1,'
                             f"1,1,{b},0,1,1,{a},0")
    return EOD + "\n".join(lines) + "\n"


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    monkeypatch.setattr(ih, "FIRST", D)
    monkeypatch.setattr(ih, "LAST", date(2026, 11, 3))
    base.write_raw_json(oc.plan_path(date(2026, 12, 11)), {"quote_roots": ["AAA"], "roots": ["AAA"], "etfs": []})


def _handler():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        asked.append((path.split("/v3/")[-1], request.url.params.get("symbol"), request.url.params.get("start_date")))
        if path.endswith("option/history/eod"):
            return httpx.Response(200, text=_eod())
        if path.endswith("stock/history/eod"):
            return httpx.Response(200, text=STOCK + f"{D}T17:15:00.000,x,1,1,1,100.0,9\n")
        return httpx.Response(472, text="")

    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=ih.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def test_a_served_root_gets_its_month_and_a_30_day_iv_row_of_source_thetadata():
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = ih.DATASET.fetch(ctx, date(2026, 12, 11))
        ih.DATASET.to_parquet_all(ctx, raws)
    assert sorted(asked) == [("option/history/eod", "AAA", "20261101"), ("stock/history/eod", "AAA", "20261101")]
    part = tables.partition_path(ih.SOURCE, "iv_daily", D)
    rows = duckdb.connect().execute(f"SELECT ticker, days, source, volatility, fetched_at FROM read_parquet("
                                    f"{base.sql_path(part)})").fetchall()
    assert len(rows) == 1 and rows[0][:3] == ("AAA", 30, "thetadata")
    assert 0 < rows[0][3] < 2 and rows[0][4] == 0.0, "the evening chain's rows of a day win (newest fetched_at)"
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        assert ih.DATASET.fetch(ctx, date(2026, 12, 11)) == [] and asked == [], "held and typed: nothing again"


def test_the_day_iv_lies_between_the_two_expiries_around_30_days():
    contracts = list(csv.DictReader(io.StringIO(_eod())))
    v = ih.day_ivs(D, 100.0, contracts)
    only = {e: ih.day_ivs(D, 100.0, [c for c in contracts if c["expiration"] == e]) for e in ("2026-11-27", "2026-12-04")}
    assert min(only.values()) <= v <= max(only.values()), (v, only)
    assert ih.day_ivs(D, 100.0, [c for c in contracts if c["expiration"] == "2026-11-03"]) is None, "1 day: left out"


def test_a_month_before_the_plans_stock_history_asks_only_the_options_and_takes_the_stores_close(monkeypatch):
    """Measured 17 Dec 2026: ``stock/history/eod`` answers 403 before 2023-06-01 on our plan."""
    import pandas as pd
    from revenuechaser.rcdata import read
    monkeypatch.setattr(ih, "STOCK_FROM", date(2026, 12, 1))
    asked_store = []

    def bars(tickers, start=None, end=None, basis="split"):
        asked_store.append((list(tickers), start, end, basis))
        return pd.DataFrame({"session_date": [pd.Timestamp(D)], "close": [100.0]})
    monkeypatch.setattr(read, "ticker_bars", bars)
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        raws = ih.DATASET.fetch(ctx, date(2026, 12, 11))
        ih.DATASET.to_parquet_all(ctx, raws)
    assert asked == [("option/history/eod", "AAA", "20261101")], asked
    assert asked_store == [(["AAA"], D, date(2026, 11, 3), "nominal")], asked_store       # FIRST to LAST, once
    part = tables.partition_path(ih.SOURCE, "iv_daily", D)
    assert duckdb.connect().execute(f"SELECT count(*) FROM read_parquet({base.sql_path(part)})").fetchone()[0] == 1


def test_a_root_typed_before_first_moved_back_is_typed_again_once_its_months_are_held():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    base.write_raw_json(ih.typed_path("AAA"), {"typed_at": 1.0, "run_id": "old"})        # an older run's marker
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        assert ih.DATASET.fetch(ctx, date(2026, 12, 11)) == [ih.answer_path("AAA", D.replace(day=1), "eod")]
    assert asked == [], "held months are not asked again"


OI = "symbol,expiration,strike,right,timestamp,open_interest\n"


def _daily(day: date) -> dict:
    part = tables.partition_path(ih.SOURCE, "option_daily", day)
    cols = [c for c, _ in tables.OPTION_DAILY.schema]
    got = duckdb.sql(f"SELECT * FROM read_parquet('{part}')").fetchall()
    assert len(got) == 1
    return dict(zip(cols, got[0]))


def test_typing_a_root_writes_its_option_daily_row_with_volume_and_the_held_open_interest():
    base.write_raw(ih.answer_path("AAA", D.replace(day=1), "oi"),
                   (OI + f'"AAA","2026-11-27",100.000,"CALL",{D}T06:30:00.000,70\n'
                         f'"AAA","2026-11-27",100.000,"PUT",{D}T06:30:00.000,30\n'
                         f'"AAA","2026-12-04",95.000,"PUT",{D}T06:30:00.000,5\n').encode())
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    row = _daily(D)
    assert (row["ticker"], row["contracts"], row["expiries"]) == ("AAA", 18, 3)
    assert (row["call_volume"], row["put_volume"]) == (45, 45)
    assert (row["call_open_interest"], row["put_open_interest"]) == (70, 35)
    assert row["close"] == 100.0 and row["source"] == "thetadata" and row["call_wall"] is None


def test_without_an_oi_file_the_row_keeps_volume_and_no_open_interest():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    row = _daily(D)
    assert row["call_volume"] == 45 and row["call_open_interest"] is None and row["put_open_interest"] is None


def test_no_option_daily_row_after_daily_to_and_a_root_typed_without_them_is_typed_again(monkeypatch):
    monkeypatch.setattr(ih, "DAILY_TO", D - timedelta(days=1))
    base.write_raw_json(ih.typed_path("AAA"), {"first": ih.FIRST.isoformat()})
    assert not ih.typed("AAA"), "a root typed before option_daily is typed again"
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    assert not tables.partition_path(ih.SOURCE, "option_daily", D).exists()
    assert ih.typed("AAA")


def test_option_daily_reads_the_iv_history_folder():
    assert ih.SOURCE in tables.OPTION_DAILY.sources


def test_an_oi_file_copied_in_after_typing_types_the_root_again_and_its_open_interest_wins():
    handler, _ = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
        assert ih.typed("AAA") and _daily(D)["call_open_interest"] is None
        base.write_raw(ih.answer_path("AAA", D.replace(day=1), "oi"),
                       (OI + f'"AAA","2026-11-27",100.000,"CALL",{D}T06:30:00.000,70\n').encode())
        assert not ih.typed("AAA"), "a new oi file types the root again"
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    row = _daily(D)
    assert ih.typed("AAA") and row["call_open_interest"] == 70 and row["fetched_at"] > 0, "the re-type's row wins"


def test_a_class_shares_history_has_the_spines_ticker(monkeypatch):
    monkeypatch.setattr(common, "spine_tickers", lambda: {"AAA", "ZQB-B"})
    base.write_raw_json(oc.plan_path(date(2026, 12, 11)), {"quote_roots": ["ZQBB"], "roots": ["ZQBB"], "etfs": []})
    handler, asked = _handler()
    with _ctx(handler) as ctx:
        ih.DATASET.to_parquet_all(ctx, ih.DATASET.fetch(ctx, date(2026, 12, 11)))
    assert {(p, s) for p, s, _ in asked} == {("option/history/eod", "ZQBB"), ("stock/history/eod", "ZQB.B")}
    for table in ("iv_daily", "option_daily"):
        part = tables.partition_path(ih.SOURCE, table, D)
        assert duckdb.connect().execute(f"SELECT DISTINCT ticker FROM read_parquet({base.sql_path(part)})").fetchall() == [("ZQB-B",)]
