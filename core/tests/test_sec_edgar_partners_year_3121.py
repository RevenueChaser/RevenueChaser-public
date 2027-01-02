"""#3121: the year of a merger partner, filed in an 8-K, gives no fourth quarter.

Synthetic companyfacts payloads, no network. The first test has Essential Utilities' net income of 2025, in millions;
the others are made up.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.tests.test_sec_edgar_corrected_quarters_3140 import YEAR, _f, _served, _ten_qs

NINE_MONTHS = ("2025-01-01", "2025-09-30")
QUARTERS = _ten_qs((283.789, 107.827, 92.077))
NINE = _f(NINE_MONTHS, 483.693, "2025-11-05", fp="Q3")
YEAR_10K = _f(YEAR, 616.369, "2026-02-26", "10-K", "FY")
YEAR_8K = _f(YEAR, 1111.0, "2026-03-25", "8-K", "FY")


def test_the_partners_year_in_an_8k_gives_no_fourth_quarter():
    again = _f(NINE_MONTHS, 483.693, "2026-11-04", fp="Q3")      # the next year's 10-Q repeats the nine months
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, YEAR_8K, again])[3] == 132.676


def test_a_year_that_an_8k_recasts_with_its_nine_months_stays():
    recast = _f(NINE_MONTHS, 800.0, "2026-03-25", "8-K", "FY")
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, YEAR_8K, recast])[3] == 311.0


def test_a_year_whose_nine_months_a_later_10q_recasts_stays():
    recast = _f(NINE_MONTHS, 800.0, "2026-11-04", fp="Q3")
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, YEAR_8K, recast])[3] == 311.0


@pytest.mark.parametrize("filed", ["2026-03-01", "2026-03-25"])
def test_a_year_recast_after_its_nine_months_stays(filed):
    """Host Hotels' 8-K of December 2010 follows its 10-Q; a correction can come before the 8-K or on its day."""
    recast = _f(NINE_MONTHS, 800.0, filed, "10-Q/A", "Q3")
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, YEAR_8K, recast])[3] == 311.0


def test_an_8ks_year_stands_where_no_annual_report_has_one():
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_8K])[3] == 627.307


def test_the_partners_year_does_not_stand_beside_a_small_correction_of_the_nine_months():
    corrected = _f(NINE_MONTHS, 470.0, "2026-11-04", fp="Q3")
    for partner in (_f(YEAR, 24.0, "2026-03-25", "8-K", "FY"), YEAR_8K):
        assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, partner, corrected])[3] == 132.676


@pytest.mark.parametrize("again", [[], ["2017-03-10"]])
def test_no_gross_profit_from_a_recast_revenue_and_the_cost_of_before(again):
    """Freeport-McMoRan's 2014, in millions: its 8-K of November 2016 leaves a sold business out of each quarter's
    revenue and out of the year's cost, and gives no quarter's cost. The year's cost gives way to the 10-K's, so the
    last quarter's stands on the old basis (19,504 less 12,203): beside a revenue of 4,869 that is no gross profit.
    A second 8-K that repeats the year's cost (made up) does not move the day of the recast."""
    spans = [("2014-01-01", "2014-03-31"), ("2014-04-01", "2014-06-30"), ("2014-07-01", "2014-09-30"),
             ("2014-10-01", "2014-12-31")]
    year, nine = ("2014-01-01", "2014-12-31"), ("2014-01-01", "2014-09-30")
    filed = ("2014-05-09", "2014-08-11", "2014-11-07")
    recast = ("2016-11-09", "8-K", "FY")
    revenue = [*(_f(s, v, day) for s, v, day in zip(spans, (4985.0, 5522.0, 5696.0), filed)),
               _f(spans[3], 5235.0, "2015-02-27", "10-K", "FY"), _f(year, 21438.0, "2015-02-27", "10-K", "FY"),
               *(_f(s, v, *recast) for s, v in zip(spans, (4679.0, 5136.0, 5317.0, 4869.0))),
               _f(year, 20001.0, *recast)]
    cost = [*(_f(s, v, day) for s, v, day in zip(spans, (3703.0, 4095.0, 4405.0), filed)),
            _f(nine, 12203.0, "2014-11-07", fp="Q3"), _f(year, 19504.0, "2015-02-27", "10-K", "FY"),
            _f(year, 18494.0, *recast), *(_f(year, 18494.0, day, "8-K", "FY") for day in again)]
    tags = {"SalesRevenueNet": revenue, "CostOfGoodsSold": cost}
    assert _served(**tags) == [4679.0, 5136.0, 5317.0, 4869.0]
    assert _served("cost_of_revenue", **tags) == [3703.0, 4095.0, 4405.0, 7301.0]
    assert _served("gross_profit", **tags) == [None] * 4
