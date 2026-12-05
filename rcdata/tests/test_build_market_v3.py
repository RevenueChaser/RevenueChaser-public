"""Market 3 (#643): ``economic_event`` through the builder, an hourly table of the ``market`` kind. Market 4 dropped
the IBKR headlines (``ibkr/news``, ``news_headline``) for ``boards/news.duckdb``.

Since 5 Dec 2026 the keyless ``public/economic_calendar`` builds the table (avo 09:28 Amsterdam, "UW kodu sonrasinda
silinsin"): ``uw/economic_calendar`` and ``uw/fda_calendar`` are gone with their code, and UW's frozen Parquet
folders are still read so the days UW served stay in the table as they were. The sources are mocked at the HTTP
boundary with the answers ``test_market6_public_calendars`` cuts from 23 Nov 2026.
"""
from __future__ import annotations

import importlib.util
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_economic, serve_fda
from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import DATASETS, base, due, econ_calendar_sources as econ
from revenuechaser.rcdata.build import fda_calendar_sources as fda
from revenuechaser.rcdata.tests.test_market6_public_calendars import EFTS, EXHIBIT, FED, FEDREG, TV

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc)
UW_CPI = {"event": "CPI", "type": "report", "time": "2026-11-12T13:30:00Z", "forecast": "0.3%", "prev": "0.4%",
          "reported_period": "October"}
UW_PDUFA = {"ticker": "IOVA", "drug": "Lifileucel", "status": "NDA", "catalyst": "PDUFA Date",
            "start_date": "2026-12-04", "end_date": "2026-12-04", "indication": "Advanced Melanoma"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


def _run(name: str = econ.NAME) -> dict:
    return base.run_request({"dataset": name, "params": {}})


def _econ_routes(http_mock):
    http_mock.add("/events", TV)
    http_mock.add("/json/calendar.json", FED)


def _fda_routes(http_mock):
    http_mock.add("/LATEST/search-index", EFTS)
    http_mock.add("/Archives/edgar/data/1689548/000168954826000086/praxisq32026pr.htm", EXHIBIT)
    http_mock.add("/api/v1/documents.json", FEDREG)


# ── UW's calendars are gone, their stored days stay (5 Dec 2026) ────────────────────────────────────────────────

def test_uws_two_calendar_datasets_and_their_code_are_gone():
    for name in ("uw/economic_calendar", "uw/fda_calendar"):
        assert name not in DATASETS, f"{name} is still registered"
    for module in ("uw_economic_calendar", "uw_fda_calendar"):
        assert importlib.util.find_spec(f"revenuechaser.rcdata.build.{module}") is None, f"{module}.py is still there"


@pytest.mark.parametrize("ds, table", [(econ.DATASET, econ.TABLE), (fda.DATASET, fda.TABLE)])
def test_each_keyless_calendar_builds_its_own_table_and_reads_uws_frozen_folder(ds, table):
    assert ds.tables == (table,) and not base.feeds(ds), "the keyless dataset is the table's builder now"
    assert [n for n, d in DATASETS.items() if table in d.tables] == [ds.name]
    assert ds.parquet_reads == (f"uw/{ds.name.split('/', 1)[1]}",), "UW's stored days must stay readable"


def test_uws_stored_economic_days_stay_served_after_a_keyless_build(http_mock):
    serve_economic({date(2026, 11, 12): [UW_CPI]})
    with serving.open_read("market") as con:
        before = con.execute("SELECT source, count(*) FROM economic_event GROUP BY 1 ORDER BY 1").fetchall()
    assert before == [("uw", 1)]
    _econ_routes(http_mock)
    row = _run()
    assert row["result"] == "changed", row
    with serving.open_read("market") as con:
        total = con.execute("SELECT count(*) FROM economic_event").fetchone()[0]
    assert row["rows"] == total, "the keyless check counts the whole table, UW's stored day included"
    with serving.open_read("market") as con:
        after = dict(con.execute("SELECT source, count(*) FROM economic_event GROUP BY 1").fetchall())
        uw = con.execute("SELECT snapshot_date, event, forecast FROM economic_event WHERE source = 'uw'").fetchall()
    assert after["uw"] == 1 and uw == [(date(2026, 11, 12), "CPI", "0.3%")], "UW's frozen day is kept as it was"
    assert after["tradingview"] > 0 and after["fed"] > 0


def test_uws_stored_fda_days_stay_served_after_a_keyless_build(http_mock):
    serve_fda({date(2026, 11, 20): [UW_PDUFA]})
    _fda_routes(http_mock)
    row = _run(fda.NAME)
    assert row["result"] == "changed", row
    with serving.open_read("market") as con:
        uw = con.execute("SELECT snapshot_date, ticker, target_date, target_precision FROM fda_event "
                         "WHERE source = 'uw'").fetchall()
        total = con.execute("SELECT count(*) FROM fda_event").fetchone()[0]
    assert uw == [(date(2026, 11, 20), "IOVA", date(2026, 12, 4), fda.DAY)], "UW's frozen day is kept as it was"
    assert row["rows"] == total == 4, "the keyless check counts the whole table, UW's stored day included"


def test_a_keyless_build_on_the_live_copy_reloads_only_its_own_folder(http_mock):
    """A dirty key names its folder, so a TradingView day never deletes UW's row of the same day."""
    serve_economic({date(2026, 11, 23): [{**UW_CPI, "time": "2026-11-25T13:30:00Z"}]})
    _econ_routes(http_mock)
    assert _run()["result"] == "changed"
    assert econ._where("uw/2026-11-23") == "source IN ('uw') AND snapshot_date = DATE '2026-11-23'"
    with serving.open_read("market") as con:
        n = con.execute("SELECT count(*) FROM economic_event WHERE source = 'uw'").fetchone()[0]
    assert n == 1


def test_no_market_file_reads_as_no_rows():
    assert read.economic_calendar() == []


# ── market 4: the headlines left for the News board's own file ───────────────────────────────────────────────

def test_market_4_builds_no_headlines_and_retires_the_live_table():
    """avo's option A (10 Nov 2026): ``boards/news.duckdb`` is the only home of the headlines, so the builder's
    ``ibkr/news`` is gone and a live market 3 file's ``news_headline`` may leave the build."""
    from revenuechaser.rcdata import scaffold
    assert serving.SERVING_SCHEMA_VERSION["market"] >= 4      # 5 since #807; the rule below holds at every one
    assert "ibkr/news" not in DATASETS and not hasattr(read, "news_headlines")
    assert "news_headline" in serving.RETIRED_TABLES["market"]
    assert "news_headline" not in scaffold.SCHEMA_OF_KIND["market"], "a retired table is still built"
    assert econ.TABLE != "economic_calendar", "the old raw table's name, retired by needs/screen.py"
    assert scaffold.SCHEMA_OF_KIND["market"][econ.TABLE] == list(econ.SCHEMA)
    assert scaffold.SCHEMA_OF_KIND["market"][fda.TABLE] == list(fda.SCHEMA)
    assert DATASETS[econ.NAME].cadence == "hourly" and DATASETS[econ.NAME].kind == "market"


def test_a_live_market_3_file_with_headlines_swaps_to_a_build_without_them(http_mock, monkeypatch):
    with monkeypatch.context() as m:                # the live file is the deployed market 3 one
        m.setitem(serving.SERVING_SCHEMA_VERSION, "market", 3)
        with serving.build("market") as b:
            b.con.execute("CREATE TABLE news_headline AS SELECT range AS i FROM range(5)")
            b.swap({"news_headline": 5})
    assert serving.live_version("market") == 3
    _econ_routes(http_mock)
    assert _run()["result"] == "changed"
    with serving.open_read("market") as con:
        names = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
    assert "news_headline" not in names and econ.TABLE in names


def test_an_hourly_dataset_is_due_again_an_hour_after_its_run(http_mock, monkeypatch):
    _econ_routes(http_mock)
    _run()
    started = ops.run_started_at(ops.latest_check(econ.NAME)["run_id"])
    monkeypatch.setattr(calendar, "_now", lambda: datetime.fromtimestamp(started + 60, timezone.utc))
    assert due.is_due(DATASETS[econ.NAME])[0] is False
    monkeypatch.setattr(calendar, "_now", lambda: datetime.fromtimestamp(started + 3600, timezone.utc))
    assert due.is_due(DATASETS[econ.NAME])[0] is True


def test_settings_reads_the_hourly_cadence_and_counts_it_like_a_daily_one():
    from revenuechaser.module_settings import newdata
    assert newdata._cadence(econ.NAME, None) == "hourly"
    check = {"result": "changed", "source_as_of": "2026-11-23", "checked_on": "2026-11-23", "coverage": None}
    assert newdata.status_of(econ.NAME, check, check, "hourly", NOW)[0] == "fresh"
