"""NorthStar N3 (#1834): the one uniform scan line, read from the stored funnel only.

Data day, shown of stored, and the names left out for a data gap (a ``drop`` that is not ``by_design``).
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import funnel

S = funnel.step


def _steps():
    return [S("universe", "Universe", 2113, "start"),
            S("low_price", "Price floor", 1500, "drop", by_design=True),
            S("no_bars", "No bars", 2, "drop", by_design=False),
            S("stale_bars", "Stale", 1, "drop", by_design=False),
            S("passed_no_screen", "None", 570, "drop", by_design=True),
            S("candidates", "Candidates", 40, "result")]


def test_the_line_carries_day_shown_scanned_and_data_gaps():
    # The funnel's first step is every stored name, not the names scanned (#3077).
    line = funnel.scan_line(_steps(), "2026-12-04", today=date(2026, 12, 6))
    assert line == "Data: close of 4 Dec · 40 shown of 2,113 stored · 3 left out for a data gap"


def test_a_day_of_another_year_names_the_year_and_no_day_says_so():
    assert funnel.scan_line(_steps(), "2025-12-31", today=date(2026, 1, 2)).startswith("Data: close of 31 Dec 2025 ·")
    assert funnel.scan_line(_steps(), None).startswith("Data: day unknown ·")
    assert funnel.scan_line(_steps(), "not a day").startswith("Data: day unknown ·")


def test_a_by_design_drop_is_never_counted_as_left_out():
    steps = [S("universe", "U", 10, "start"), S("low_price", "P", 4, "drop", by_design=True),
             S("candidates", "C", 6, "result")]
    assert funnel.scan_line(steps, "2026-12-04", today=date(2026, 12, 6)).endswith("0 left out for a data gap")


def test_an_empty_or_invalid_funnel_has_no_line():
    assert funnel.scan_line([], "2026-12-04") == ""
    bad = _steps()
    bad[-1]["count"] = 41
    assert funnel.scan_line(bad, "2026-12-04") == ""
