"""#3324: a total debt of 0 of a filer under Chapter 11 is unknown. In thousands. No network."""
from __future__ import annotations

from .fund_fixture import thousands as _at, total_debt as _debt

JUNE = "2026-06-30", "Q26", "2026-08-09", "10-Q", "Q2"


def test_a_debt_of_0_beside_liabilities_subject_to_compromise_is_unknown():
    # Wolfspeed, 28 September 2025: the long-term debt is 0 because 7.3 bn stand with the court.
    def debt(now, court):
        return _debt({"Assets": [_at(6_642_000, *JUNE)], "Liabilities": [_at(7_990_000, *JUNE)], "LongTermDebt": [_at(now, *JUNE)],
                      "LiabilitiesSubjectToCompromise": [_at(court, *JUNE)]}, "quarterly", "2026-06-30")
    assert debt(0, 7_315_300) is None
    assert debt(0, 0) == 0                  # after the plan
    assert debt(300_000, 7_315_300) == 300_000
