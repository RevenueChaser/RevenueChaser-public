"""#3151: a much later 10-Q that puts another quarter's figure under an old quarter's dates does not replace the old one.

Synthetic companyfacts payloads, no network. Gilead's figures are its net income of 2011, in millions; the others are
made up.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.tests.test_sec_edgar_corrected_quarters_3140 import ENDS, YEAR, _f, _served, _ten_k, _ten_qs

NINE_MONTHS = ("2025-01-01", "2025-09-30")
Q1_26, Q3_26, Q1_27 = ("2026-01-01", "2026-03-31"), ("2026-07-01", "2026-09-30"), ("2027-01-01", "2027-03-31")
THIRD = 2      # the place of the quarter to September 2025 in what is served


def _later(*said, filed="2027-05-08"):
    """The 10-Q of March 2027: its own quarter and what else it tags."""
    return [_f(span, value, filed) for span, value in ((Q1_27, 722.2), *said)]


def test_the_figure_of_another_quarter_of_that_report_is_not_the_old_quarters():
    rows = _ten_qs((651.1, 746.2, 741.1)) + _ten_k((None,) * 4, 2803.6) + [_f(Q1_26, 442.0, "2026-05-04")]
    assert _served(Revenues=rows + _later((Q1_26, 442.0), (ENDS[2], 442.0)))[THIRD] == 741.1


def test_a_longer_span_says_which_figure_is_the_quarters():
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(NINE_MONTHS, 330.0, "2025-11-05", fp="Q3")]
    assert _served(Revenues=rows + _later((ENDS[2], 95.0)))[THIRD] == 120.0


def test_a_figure_of_a_quarter_after_that_report_proves_nothing():
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(("2028-01-01", "2028-03-31"), 95.0, "2028-05-08")]
    assert _served(Revenues=rows + _later((ENDS[2], 95.0)))[THIRD] == 95.0


def test_the_figure_of_another_quarter_as_a_note_rounds_it_is_not_the_old_quarters():
    """Commercial Metals' 10-Q of November 2024 has the 8,059,000 of the year before as 8.1 m, dated 2022."""
    rows = _ten_qs((15.0, 16.9, 16.675)) + [_f(Q1_26, 8.059, "2026-05-04")]
    assert _served(Revenues=rows + _later((ENDS[2], 8.1)))[THIRD] == 16.675


@pytest.mark.parametrize(("later", "told"), [
    (1.23456, 1.234563),      # 1,234,560 is no round amount
    (2.0, 2.4)])              # round, but the old figure is nearer
def test_a_figure_that_is_only_near_another_quarters_is_no_proof(later, told):
    rows = _ten_qs((6.3, 8.4, 2.1)) + [_f(Q1_26, told, "2026-05-04")]
    assert _served(Revenues=rows + _later((ENDS[2], later)))[THIRD] == later


def test_half_of_a_round_figure_is_no_rounding_3362():
    """2.4 m is no rounded 2.0 m, though the old 2.6 m is further from it. 2.05 m is."""
    for told, served in ((2.4, 2.0), (2.05, 2.6)):
        rows = _ten_qs((6.3, 8.4, 2.6)) + [_f(Q1_26, told, "2026-05-04")]
        assert _served(Revenues=rows + _later((ENDS[2], 2.0)))[THIRD] == served, told


def test_what_two_cumulative_figures_leave_for_that_reports_quarter_is_not_the_old_quarters():
    """Forestar's 10-Q of March 2026 dates its own 1.9 m to December: 5.0 m for the half year less the 3.1 m of before."""
    rows = _ten_qs((3.1,)) + [_f(("2025-01-01", "2025-06-30"), 5.0, "2025-08-05", fp="Q2"), _f(ENDS[0], 1.9, "2025-08-05", fp="Q2")]
    assert _served(Revenues=rows)[:2] == [3.1, 1.9]


def test_without_a_proof_the_newest_figure_stays():
    rows = _ten_qs((100.0, 110.0, 120.0))
    assert _served(Revenues=rows + _later((ENDS[2], 95.0)))[THIRD] == 95.0


def test_a_later_figure_with_which_a_longer_span_adds_up_stays():
    """A bank's table of five quarters: the report is not of that quarter, and its figure is right."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(NINE_MONTHS, 305.0, "2026-11-05", fp="Q3")]
    assert _served(Revenues=rows + _later((ENDS[2], 95.0)))[THIRD] == 95.0


def test_the_quarter_a_year_before_is_restated_as_the_report_says():
    """The nine months still hold the figure as it was: the 10-Q of September 2026 has not restated them."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(NINE_MONTHS, 330.0, "2025-11-05", fp="Q3")]
    restated = [_f(Q3_26, 130.0, "2026-11-05", fp="Q3"), _f(ENDS[2], 95.0, "2026-11-05", fp="Q3")]
    assert _served(Revenues=rows + restated)[THIRD] == 95.0


def test_a_report_that_misdates_its_own_quarter_still_restates_the_year_before():
    """Aimco's 10-Q of March 2026 dates its own quarter to January."""
    rows = _ten_qs((52.0, 53.0, 35.0)) + [_f(NINE_MONTHS, 140.0, "2025-11-05", fp="Q3"), _f(YEAR, 175.0, "2026-03-02", "10-K")]
    report = [_f(("2025-11-01", "2026-01-31"), 6.0, "2026-05-11"), _f(ENDS[0], 23.0, "2026-05-11")]
    assert _served(Revenues=rows + report)[0] == 23.0


def test_four_quarters_one_filing_states_are_not_mixed_with_a_later_ones_3248():
    """Chesapeake Utilities 2020: the 10-K for 2021 states three quarters otherwise, and only the first and the last of
    its four come near the year beside the old ones."""
    own = (28.93, 10.956, 9.261)
    rows = _ten_qs(own) + _ten_k((*own, 22.352), 71.498) + _ten_k((28.663, 8.304, 5.621, 22.564), 71.498, "2027-02-23")
    assert _served(Revenues=rows) == [*own, 22.352]
