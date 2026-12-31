"""#3443: a sum over several years, since the company or its buyback program began, is not served as the year."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx


def _f(val, start, end="2025-12-31", filed="2026-02-20", accn="0000000003-26-000001"):
    return fx._fact(val, end, accn, filed, "10-K", "FY", int(end[:4]), start)


def _years(tag: str, found: list[dict], field: str) -> dict:
    # a buyback is served only beside the lines that make a year, so the company has its net income too
    tags = {"NetIncomeLoss": [_f(9_000, "2024-01-01", "2024-12-31"), _f(9_500, "2025-01-01")], tag: found}
    body = {"cik": 3, "entityName": "One Year Co",
            "facts": {"us-gaap": {t: {"units": {"USD": f}} for t, f in tags.items()}}}
    return {r["period_end"]: r["value"] for r in facts.fact_rows(body, "3")[0]
            if r["field"] == field and r["period_type"] == facts.ANNUAL}


DAY = date(2025, 12, 31)
YEAR = _f(45_000, "2025-01-01")


@pytest.mark.parametrize("found", [
    [_f(1_444_200, "2006-03-09"), YEAR],                                             # Vail's 10-K gives both
    [YEAR, _f(1_444_200, "2006-03-09", filed="2027-02-20", accn="0000000003-27-000001")],    # the sum came later
], ids=["one report", "a later report"])
def test_the_year_is_served_and_not_the_sum_since_the_program_began(found):
    assert _years("PaymentsForRepurchaseOfCommonStock", found, "share_repurchases") == {DAY: 45_000}


def test_a_line_filed_only_as_a_sum_of_years_has_no_year():
    # Alpha Metallurgical tags its buybacks only since March 2022. The year before stays.
    found = [_f(20_000, "2024-01-01", "2024-12-31"), _f(1_138_916, "2022-03-04")]
    assert _years("PaymentsForRepurchaseOfCommonStock", found, "share_repurchases") == {date(2024, 12, 31): 20_000}


def test_a_changed_fiscal_year_of_fifteen_months_stays():
    # Highlander Silver moved its year end from September to December: October 2024 to December 2025 is one report's year.
    found = [_f(-3_085, "2023-10-01", "2024-09-30"), _f(-16_972, "2024-10-01")]
    assert _years("NetIncomeLoss", found, "net_income") == {date(2024, 9, 30): -3_085, DAY: -16_972}


def test_the_year_outranks_fifteen_months_that_end_the_same_day():
    # A young company's second report gives the sum since it was founded beside the year.
    found = [_f(-900, "2025-01-01"), _f(-1_000, "2024-10-01", filed="2027-02-20", accn="0000000003-27-000001")]
    assert _years("NetIncomeLoss", found, "net_income") == {DAY: -900}
