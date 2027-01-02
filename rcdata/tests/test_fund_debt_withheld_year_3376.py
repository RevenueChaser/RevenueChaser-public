"""#3376: a yearly total debt above all the filer owes judges no quarter. In thousands. No network."""
from __future__ import annotations

from .fund_fixture import thousands as _at, total_debt as _debt

YEAR, JUNE = ("2025-12-31", "K25", "2026-02-28", "10-K", "FY"), ("2026-06-30", "Q26", "2026-08-09", "10-Q", "Q2")


def test_a_quarter_is_held_against_last_years_quarterly_sheet_where_the_year_is_too_large():
    # CISO, June 2022: 5.6 m. Its 10-K gave 14.6 m for 2021, above all it owed, and a later 10-Q's sheet of that day 6.3 m.
    later = "2025-12-31", "Q1", "2026-05-10", "10-Q", "Q1"
    tags = {"Assets": [_at(30_000, *YEAR), _at(30_000, *later), _at(40_000, *JUNE)],
            "Liabilities": [_at(12_000, *YEAR), _at(12_000, *later), _at(20_000, *JUNE)],
            "LongTermDebt": [_at(14_600, *YEAR)], "LongTermDebtNoncurrent": [_at(6_300, *later)], "NotesPayable": [_at(5_600, *JUNE)]}
    assert _debt(tags, "quarterly", "2026-06-30") == 5_600
