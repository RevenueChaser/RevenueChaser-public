"""The two freshness labels the data audit of 21 Nov 2026 found wrong (#1338, report sections 10 and 12).

A card's freshness is the dataset's, so it has to name the dataset that actually writes the served rows, and it
has to be counted in the unit the source publishes in. Both were off: the two tables derived from the daily bars
named Alpaca, the tester that is compared and never served, and FINRA's short interest and the SEC's
fails-to-deliver were counted in sessions although each publishes twice a month, so a run that correctly found
nothing new read ``stale``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.module_settings import newdata
from revenuechaser.rcdata import read
from revenuechaser.rcdata.needs import catalog, screen

# 23:00 New York on Wednesday 28 Oct 2026: the latest complete session is that day.
NOW = datetime(2026, 10, 29, 3, 0, tzinfo=timezone.utc)


def _status(dataset: str, as_of: str, result: str = "unchanged") -> tuple[str, str]:
    check = {"result": result, "source_as_of": as_of, "checked_on": "2026-10-28", "coverage": 1.0}
    status, reason, _ = newdata.status_of(dataset, check, check, "daily", NOW)
    return status, reason


def test_the_two_tables_derived_from_the_bars_name_the_source_that_serves_them():
    """``security_symbol`` and ``market_cap_daily`` are built from ``price_bar_daily``, so they follow its source."""
    served = read.DATASET_OF_TABLE["price_bar_daily"]
    assert served == "wrds/prices"
    assert read.DATASET_OF_TABLE["security_symbol"] == served
    assert read.DATASET_OF_TABLE["market_cap_daily"] == served


def test_only_the_named_datasets_are_judged_by_a_publication_window():
    assert screen.lag_needs() == {"finra/short_interest": "ownership.short_interest", "sec/ftd": "ownership.ftd",
                                  "yfinance/estimates": "fundamentals.estimates",
                                  "thetadata/option_trades": "options.flow"}
    for dataset, need in screen.lag_needs().items():
        assert need in catalog.NEEDS, f"{dataset}: {need} is not a need"
        assert newdata.LAG_NEED[dataset] == need, "the screen owns the map; newdata reads it"


def test_a_twice_monthly_source_that_has_not_published_is_within_its_cycle():
    """27 calendar days for FINRA (max_lag 35) and 26 for the SEC's file (max_lag 40 days since #2334 NC2-D6, the
    newest settlement before a release is routinely 30 to 33 days old): neither is late."""
    assert catalog.NEEDS["ownership.short_interest"].max_lag == 35
    assert catalog.NEEDS["ownership.ftd"].max_lag == 40
    assert catalog.NEEDS["ownership.ftd"].max_lag_unit == catalog.DAYS
    assert _status("finra/short_interest", "2026-10-01")[0] == "unchanged"
    assert _status("sec/ftd", "2026-10-20")[0] == "unchanged"
    assert _status("sec/ftd", "2026-10-02")[0] == "unchanged"     # 18 sessions, 26 days: within the release cycle
    assert _status("finra/short_interest", "2026-10-01", result="changed")[0] == "fresh"


def test_the_estimates_quiet_days_between_two_weekly_rounds_are_not_late():
    """#2636: the dataset is checked daily but a company is asked weekly, so most days ask nothing."""
    assert _status("yfinance/estimates", "2026-10-21", result="changed")[0] == "fresh"    # 7 days
    assert _status("yfinance/estimates", "2026-10-14")[0] == "unchanged"                  # 14 days, still inside
    assert _status("yfinance/estimates", "2026-10-13")[0] == "late"                       # 15 days, over the 14
    assert _status("yfinance/estimates", "2026-09-29")[0] == "stale"                      # 29 days, over twice


def test_a_window_that_passes_is_late_and_twice_the_window_is_stale():
    """The alarm stays: a job that stops fetching still goes late and then stale, in the need's own unit."""
    status, reason = _status("finra/short_interest", "2026-09-15")      # 43 days, over the 35 the need allows
    assert status == "late" and "publication window" in reason
    assert _status("finra/short_interest", "2026-08-01")[0] == "stale"  # 88 days, over twice the window
    assert _status("sec/ftd", "2026-09-15")[0] == "late"                # 43 days, over the 40 the need allows
    assert _status("sec/ftd", "2026-08-01")[0] == "stale"               # 88 days, over twice the window


@pytest.mark.parametrize("dataset", ["house/ptr", "senate/ptr", "tickerinside/ownership"])
def test_a_quiet_source_is_judged_by_the_day_it_was_last_checked(dataset):
    """#3152: these three read ``stale`` most evenings, one session after a run that had found no newer filing."""
    def status(as_of: str, checked: str) -> str:
        check = {"result": "unchanged", "source_as_of": as_of, "checked_on": checked, "coverage": None}
        return newdata.status_of(dataset, check, check, "daily", NOW)[0]
    assert status("2026-10-23", "2026-10-28") == "unchanged"      # the newest filing is three sessions old
    assert status("2026-10-23", "2026-10-27") == "late"
    assert status("2026-10-23", "2026-10-26") == "stale"          # not checked for two sessions
    quiet = screen.DATASETS[dataset].quiet_days                    # checked every day, but the source stopped answering
    today = date(2026, 10, 28)                                    # NOW in New York
    assert status((today - timedelta(days=quiet)).isoformat(), "2026-10-28") == "unchanged"
    assert status((today - timedelta(days=quiet + 1)).isoformat(), "2026-10-28") == "late"
    assert status((today - timedelta(days=2 * quiet + 1)).isoformat(), "2026-10-28") == "stale"
    assert _status("uw/spot_expiry_strike", "2026-10-23")[0] == "stale"      # elsewhere an old source day is missing data
