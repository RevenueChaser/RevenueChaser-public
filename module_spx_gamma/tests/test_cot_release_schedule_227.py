"""#227: a COT report counts as released on CFTC's own release day, read from the stored schedule; a report the
schedule does not cover keeps the Tuesday + ``RELEASE_DAYS`` estimate (the week's Friday) and the board says it is one.

November 2026: Veterans Day moves the 10 Nov report to Monday 16 Nov, and Thanksgiving the 24 Nov one to Monday
30 Nov (CFTC's page, fetched 1 Nov 2026). The old rule showed each of them on the Friday before.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.module_spx_gamma import store_reads
from revenuechaser.rcdata import needs

from . import rcdata_fixture as fx

REPORTS = (date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 17), date(2026, 11, 24))
RELEASES = (date(2026, 11, 6), date(2026, 11, 16), date(2026, 11, 20), date(2026, 11, 30))


@pytest.fixture
def november(rcdata_market):
    fx.serve(cot_reports=REPORTS, releases=RELEASES, series_end=date(2026, 11, 30))


@pytest.mark.parametrize("day, report, released", [
    (date(2026, 11, 13), "2026-11-03", "2026-11-06"),     # the 10 Nov report is out on Mon 16 Nov, not Fri 13
    (date(2026, 11, 16), "2026-11-10", "2026-11-16"),
    (date(2026, 11, 27), "2026-11-17", "2026-11-20"),     # the issue's example: 24 Nov is out on Mon 30 Nov
    (date(2026, 11, 30), "2026-11-24", "2026-11-30"),
])
def test_a_report_counts_from_cftcs_release_day(november, day, report, released):
    out = store_reads.cot_tff(day)
    cot = out["payload"]
    assert (cot["report_date"], cot["release_date"], cot["release_estimated"]) == (report, released, False)
    assert f"released {released} (CFTC schedule)" in out["label"]


def test_a_report_the_schedule_does_not_cover_keeps_the_estimate_and_says_so(rcdata_market):
    out = store_reads.cot_tff(fx.LAST)
    assert out["payload"]["release_estimated"] is True
    assert "released ~2026-10-23 (Tuesday + 3 days; holiday weeks can differ)" in out["label"]


def test_the_schedule_is_read_through_its_own_need(rcdata_market):
    need = needs.NEEDS["market.cot_release"]
    assert need.table == "market_series" and need.filter_values == ("CFTC_COT_RELEASE_LAG",)
    assert need.providers == ("cftc",)
    from revenuechaser.module_spx_gamma import READS
    assert "market.cot_release" in READS


@pytest.mark.parametrize("releases, day, shown, released, estimated", [
    # A Monday-dated report (Tuesday a holiday) maps to its week's Tuesday row: 9 Nov + Tue 10 Nov's 6 days.
    (RELEASES, date(2026, 11, 13), "2026-11-02", "2026-11-06", False),
    (RELEASES, date(2026, 11, 16), "2026-11-09", "2026-11-16", False),
    # Review N1: without a schedule the estimate is the week's Friday (Tuesday + 3), not the Monday + 3.
    ((), date(2026, 11, 12), "2026-11-02", "~2026-11-06", True),
    ((), date(2026, 11, 13), "2026-11-09", "~2026-11-13", True),
])
def test_a_monday_dated_report_is_released_with_its_week(rcdata_market, releases, day, shown, released, estimated):
    """Review S2: the Monday branch of ``_release_of``."""
    mondays = tuple(r - timedelta(days=1) for r in REPORTS)
    fx.serve(cot_reports=mondays, releases=releases, series_end=date(2026, 11, 30))
    out = store_reads.cot_tff(day)
    assert (out["payload"]["report_date"], out["payload"]["release_estimated"]) == (shown, estimated)
    assert f"released {released}" in out["label"]


# ── two reports a week since 14 Dec 2026 (#3020): Monday's is out on Wednesday, Wednesday's on Friday ──

TWICE = (date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 21))


@pytest.mark.parametrize("day, report, released, change", [
    (date(2026, 12, 15), "2026-12-08", "2026-12-11", 10_000.0),
    (date(2026, 12, 16), "2026-12-14", "2026-12-16", 10_000.0),     # against 8 Dec, across the move
    (date(2026, 12, 17), "2026-12-14", "2026-12-16", 10_000.0),     # Wednesday's report is not out yet
    (date(2026, 12, 18), "2026-12-16", "2026-12-18", 20_000.0),     # against 8 Dec, not against Monday
    (date(2026, 12, 22), "2026-12-16", "2026-12-18", 20_000.0),
    (date(2026, 12, 23), "2026-12-21", "2026-12-23", 20_000.0),     # against 14 Dec, not against 16 Dec
])
def test_with_two_reports_a_week_each_has_its_release_day_and_a_weekly_change(rcdata_market, day, report, released,
                                                                              change):
    """The fixture's asset managers add 10,000 longs a report, so the change says which report it was counted from."""
    fx.serve(cot_reports=TWICE, series_end=date(2026, 12, 24),
             releases=tuple(date(2026, 12, d) for d in (4, 11, 16, 18, 23, 30)))
    cot = store_reads.cot_tff(day)["payload"]
    assert (cot["report_date"], cot["release_date"], cot["release_estimated"]) == (report, released, False)
    assert cot["change_gap"] is False and cot["asset_manager"]["change"] == change


def test_without_a_schedule_a_report_of_the_two_a_week_counts_two_days_later(rcdata_market):
    fx.serve(cot_reports=TWICE, series_end=date(2026, 12, 24))
    out = store_reads.cot_tff(date(2026, 12, 18))
    assert out["payload"]["report_date"] == "2026-12-16"
    assert "released ~2026-12-18 (report + 2 days; holiday weeks can differ)" in out["label"]


@pytest.mark.parametrize("report, lags, released", [
    # CFTC lists no release between 23 and 30 Dec, so Wednesday 23 Dec's report is out with Monday 28 Dec's.
    (date(2026, 12, 23), {date(2026, 12, 21): 2.0, date(2026, 12, 28): 2.0}, date(2026, 12, 30)),
    # The Tuesday key an earlier build left in the store (28 Dec, from CFTC's page before the move) is not read.
    (date(2026, 12, 23), {date(2026, 12, 22): 6.0, date(2026, 12, 28): 2.0}, date(2026, 12, 30)),
    # A holiday Monday: a report dated the Friday before is still the Wednesday release.
    (date(2027, 1, 15), {date(2027, 1, 13): 2.0, date(2027, 1, 18): 2.0}, date(2027, 1, 20)),
])
def test_a_report_of_the_two_a_week_is_out_at_the_first_release_two_days_later(report, lags, released):
    assert store_reads._release_of(report, lags) == (released, False)


def test_a_report_whose_release_is_keyed_after_the_day_shown_is_not_out_yet(rcdata_market):
    """On Saturday 26 Dec the report of Wednesday 23 Dec waits for 30 Dec, a release keyed on Monday 28 Dec."""
    fx.serve(cot_reports=TWICE + (date(2026, 12, 23),), series_end=date(2026, 12, 24),
             releases=tuple(date(2026, 12, d) for d in (4, 11, 16, 18, 23, 30)))
    assert store_reads.cot_tff(date(2026, 12, 26))["payload"]["report_date"] == "2026-12-21"
