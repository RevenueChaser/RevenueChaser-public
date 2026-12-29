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
    assert _served(Revenues=[*QUARTERS, NINE, YEAR_10K, _f(YEAR, 24.0, "2026-03-25", "8-K", "FY"), corrected])[3] > 100
