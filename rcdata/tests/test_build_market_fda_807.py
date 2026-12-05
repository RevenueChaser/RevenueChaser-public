"""Market 5 (#807): ``fda_event`` through the builder, an hourly table of the ``market`` kind kept the way the
economic calendar is: a snapshot day is that day's newest fetch.

Since 5 Dec 2026 the keyless ``public/fda_calendar`` builds it (the SEC's 8-Ks and the Federal Register); UW's
``uw/fda_calendar`` and its code are gone, and its frozen Parquet folder is still read
(``test_build_market_v3``). The sources are mocked at the HTTP boundary with ``test_market6_public_calendars``'
answers of 23 Nov 2026.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import DATASETS, base, due, fda_calendar_sources as fda
from revenuechaser.rcdata.tests.test_market6_public_calendars import EFTS, EXHIBIT, FEDREG

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


def _run(name: str = fda.NAME) -> dict:
    return base.run_request({"dataset": name, "params": {}})


def _routes(http_mock):
    http_mock.add("/LATEST/search-index", EFTS)
    http_mock.add("/Archives/edgar/data/1689548/000168954826000086/praxisq32026pr.htm", EXHIBIT)
    http_mock.add("/api/v1/documents.json", FEDREG)


def test_the_keyless_run_builds_the_table_and_its_check_counts_it(http_mock):
    """The keyless dataset's check is the table's own now: it compares the build with the live file (rows added and
    removed), where the staging-only check before 5 Dec counted its own sources and reported nothing added."""
    _routes(http_mock)
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 3, row
    assert (row["added"], row["removed"]) == (3, 0), row
    assert {r["source"] for r in read.fda_calendar()} == {"sec", "federalregister"}


def test_a_second_run_of_the_same_day_is_unchanged(http_mock):
    _routes(http_mock)
    _run()
    row = _run()
    assert row["result"] == "unchanged", row


def test_a_later_fetch_that_dropped_a_catalyst_is_served_and_not_refused_by_the_shrink_guard(http_mock):
    """The answer is the calendar as it stands, so a catalyst a source drops leaves the day it was fetched on: the
    day's newest fetch can hold fewer rows than its first one. ``fda_event`` is in ``serving.SHRINKS_BY_CHOICE``."""
    _routes(http_mock)
    _run()
    http_mock.routes.clear()
    http_mock.add("/LATEST/search-index", EFTS)
    http_mock.add("/Archives/edgar/data/1689548/000168954826000086/praxisq32026pr.htm", EXHIBIT)
    http_mock.add("/api/v1/documents.json", {"count": 0, "results": []})     # the meeting notice is gone
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 2, row
    assert {r["source"] for r in read.fda_calendar()} == {"sec"}, "the swap did not go through"
    assert fda.TABLE in serving.SHRINKS_BY_CHOICE


def test_no_market_file_reads_as_no_rows():
    assert read.fda_calendar() == [] and read.fda_events() == []


def test_the_dataset_is_an_hourly_market_source_and_the_kind_is_market_5():
    from revenuechaser.rcdata import scaffold
    assert serving.SERVING_SCHEMA_VERSION["market"] >= 5      # 6 since #1433: ``source`` joined the key
    assert DATASETS[fda.NAME].cadence == "hourly" and DATASETS[fda.NAME].kind == "market"
    assert scaffold.SCHEMA_OF_KIND["market"][fda.TABLE] == list(fda.SCHEMA)
    assert read.DATASET_OF_TABLE[fda.TABLE] == fda.NAME and read.KIND_OF_TABLE[fda.TABLE] == "market"


def test_an_hourly_dataset_is_due_again_an_hour_after_its_run(http_mock, monkeypatch):
    _routes(http_mock)
    _run()
    # The fixture's ``_now`` is a fixed day, the run's own start is the wall clock, so both ends of the hour are
    # read from the run that just happened.
    started = ops.run_started_at(ops.latest_check(fda.NAME)["run_id"])
    monkeypatch.setattr(calendar, "_now", lambda: datetime.fromtimestamp(started + 60, timezone.utc))
    assert due.is_due(DATASETS[fda.NAME])[0] is False
    monkeypatch.setattr(calendar, "_now", lambda: datetime.fromtimestamp(started + 3600, timezone.utc))
    assert due.is_due(DATASETS[fda.NAME])[0] is True


def test_the_need_catalog_knows_the_table_and_asks_no_names():
    from revenuechaser.rcdata.needs import catalog, screen
    need = catalog.NEEDS["market.fda_calendar"]
    assert (need.table, need.day_column, need.max_lag_unit) == (fda.TABLE, "snapshot_date", catalog.DAYS)
    assert need.reader is read.fda_calendar and need.ask_param is None
    assert "uw" not in need.providers, "UW's FDA calendar is gone (5 Dec 2026)"
    assert fda.NAME in screen.DATASETS and fda.NAME in screen.NO_TIER_DATASET_WORDS
