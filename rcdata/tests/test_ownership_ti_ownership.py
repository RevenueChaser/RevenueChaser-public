"""``tickerinside/ownership`` (#1678): TickerInside's ETF ownership ledger, one file a day, served as
``etf_passive_ownership`` (the newest day, US tickers only). Offline: the file is a fixture in the live shape of
4 Dec 2026."""
from __future__ import annotations

import json

import duckdb
import pytest

from revenuechaser.core.providers import tickerinside as ti
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import ti_ownership as tio


def _file(as_of="2026-12-04", stocks=None) -> bytes:
    return json.dumps({
        "as_of": as_of, "method": "ti-ownership/1", "count": 4,
        "stocks": stocks if stocks is not None else [
            ["MU", 10.92, 599, "company"], ["BRK.B", 5.07, 330, "company"], ["GOOG", 3.1, 200, "class"],
            ["7203.JP", 1.0, 3, "company"], ["BAD", "x", 1, "company"], ["ODD", 2.0, 4, "other"]],
        "refused": {"no_fund_counted": 671, "count_mismatch": 35},
        "license": "CC BY 4.0"}).encode()


@pytest.fixture
def ledger(http_mock, monkeypatch):
    monkeypatch.setattr(ti, "BASE", "https://ti.test/api/v1")
    http_mock.add("/ownership.json", _file())
    return http_mock


def _run():
    ctx = base.RunContext(run_id="t1", dataset=tio.NAME, sleep=lambda s: None)
    return ctx, tio.DATASET.to_parquet_all(ctx, tio.DATASET.fetch(ctx, tio.DATASET.default_as_of()))


def test_the_file_is_parsed_by_its_row_shape_and_a_bad_row_is_counted_not_kept():
    doc = ti.parse_ownership(_file())
    assert doc["as_of"] == "2026-12-04" and doc["skipped"] == 2
    assert [(s["ticker_raw"], s["ticker"], s["pct"], s["funds"], s["basis"]) for s in doc["stocks"]] == [
        ("MU", "MU", 10.92, 599, "company"), ("BRK.B", "BRK-B", 5.07, 330, "company"),
        ("GOOG", "GOOG", 3.1, 200, "class"), ("7203.JP", None, 1.0, 3, "company")]
    assert doc["refused"] == {"no_fund_counted": 671, "count_mismatch": 35}
    with pytest.raises(ValueError):
        ti.parse_ownership(b'{"stocks": []}')


def test_a_day_is_kept_once_and_served_with_us_tickers_only(ledger):
    ctx, out = _run()
    assert len(out) == 1 and out[0].parent.name == "date=2026-12-04"
    assert any("refused: count_mismatch 35, no_fund_counted 671" in n for n in ctx.notes)
    ctx2, again = _run()
    assert again == [] and any("2026-12-04 held" in n for n in ctx2.notes)
    con = duckdb.connect()
    counts = tio.DATASET.build(base.RunContext(run_id="b1", dataset=tio.NAME), con)
    assert counts == {tio.TABLE: 3}
    assert con.execute(f"SELECT ticker, pct_etf, funds, basis, CAST(as_of AS TEXT) FROM {tio.TABLE}").fetchall() == [
        ("BRK-B", 5.07, 330, "company", "2026-12-04"), ("GOOG", 3.1, 200, "class", "2026-12-04"),
        ("MU", 10.92, 599, "company", "2026-12-04")]


def test_the_newest_day_is_served(ledger):
    _run()
    ledger.routes.insert(0, ("/ownership.json", _file("2026-12-05", [["MU", 11.0, 600, "company"]]), 200, {}))
    _run()
    con = duckdb.connect()
    tio.DATASET.build(base.RunContext(run_id="b2", dataset=tio.NAME), con)
    assert con.execute(f"SELECT ticker, pct_etf, CAST(as_of AS TEXT) FROM {tio.TABLE}").fetchall() == [
        ("MU", 11.0, "2026-12-05")]


def test_an_answer_that_is_not_the_ledger_is_refused_and_not_kept(http_mock, monkeypatch):
    monkeypatch.setattr(ti, "BASE", "https://ti.test/api/v1")
    http_mock.add("/ownership.json", b"<html>maintenance</html>")
    with pytest.raises(base.SourceError):
        _run()
    assert not tio.raw_dir().exists() or not any(tio.raw_dir().iterdir())


def test_no_typed_day_serves_an_empty_table():
    con = duckdb.connect()
    assert tio.DATASET.build(base.RunContext(run_id="b3", dataset=tio.NAME), con) == {tio.TABLE: 0}


def test_the_ledger_url_and_the_dataset_shape():
    assert ti.ownership_url().endswith("/ownership.json")
    assert tio.TABLE in tio.DATASET.tables and tio.DATASET.starts_by_hand
