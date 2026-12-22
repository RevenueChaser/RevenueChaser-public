"""#2063 T13: cash from the two tags some filers use instead of the mapped ones.

Synthetic companyfacts in the shapes read at the SEC on 22 Dec 2026 (CRNC, DSP). Balances are instants, so a fact
carries no ``start``. The two tags only add: a period a mapped tag reports keeps its value.
"""
from __future__ import annotations

from revenuechaser.core.providers import sec_edgar as se

CARRYING = "CashAndCashEquivalentsAtCarryingValue"
RESTRICTED = "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"
GROUP = "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations"
CASH = "Cash"

FY = ("2023-12-31", "2024-12-31")
Q = ("2025-03-31", "2025-06-30", "2025-09-30")


def _facts(annual: dict | None = None, quarterly: dict | None = None) -> dict:
    """Balance-sheet facts, with total assets on ``FY`` and ``Q``, the periods the filer reports."""
    gaap: dict = {}
    held = {"Assets": dict.fromkeys(FY, 500.0)}, {"Assets": dict.fromkeys(Q, 500.0)}
    for series, form, fp in (({**(annual or {}), **(held[0] if annual else {})}, "10-K", "FY"),
                             ({**(quarterly or {}), **(held[1] if quarterly else {})}, "10-Q", "Q2")):
        for tag, values in series.items():
            gaap.setdefault(tag, {"units": {"USD": []}})["units"]["USD"] += [
                {"end": end, "val": val, "form": form, "fp": fp, "filed": f"{int(end[:4]) + 1}-02-01"}
                for end, val in values.items()]
    return {"entityName": "Synthetic Co", "facts": {"us-gaap": gaap}}


def _annual(facts: dict) -> dict:
    return {r["fiscal_year"]: r["cash"] for r in se.extract_annual(facts)}


def _quarterly(facts: dict) -> dict:
    return {r["period"]: r["cash"] for r in se.extract_quarterly(facts)}


def test_a_filer_with_only_one_of_the_two_tags_has_cash():
    for tag in (GROUP, CASH):
        facts = _facts({tag: dict(zip(FY, (90.0, 100.0)))}, {tag: dict(zip(Q, (80.0, 85.0, 95.0)))})
        assert _annual(facts) == {"2023": 90.0, "2024": 100.0}, tag
        assert _quarterly(facts) == dict(zip(Q, (80.0, 85.0, 95.0))), tag


def test_the_mapped_tag_on_10qs_only_leaves_the_year_to_the_other_tags():
    """DSP: carrying value on every 10-Q, only the two tags on its 10-Ks."""
    facts = _facts({GROUP: {FY[1]: 100.0}, CASH: {FY[1]: 98.0}}, {CARRYING: dict(zip(Q, (80.0, 85.0, 95.0)))})
    assert _annual(facts) == {"2023": None, "2024": 100.0}
    assert _quarterly(facts) == dict(zip(Q, (80.0, 85.0, 95.0)))


def test_a_mapped_series_that_ended_keeps_its_quarters_and_the_newer_ones_are_added():
    """International Stem Cell Corporation: the mapped tag ends a quarter before the filer does."""
    facts = _facts(quarterly={CARRYING: {Q[0]: 50.0, Q[1]: 55.0}, CASH: {Q[1]: 54.0, Q[2]: 65.0}})
    assert _quarterly(facts) == dict(zip(Q, (50.0, 55.0, 65.0)))


def test_a_cash_fact_on_a_day_the_filer_has_no_statement_opens_no_period():
    """Indonesia Energy: its 20-F tags ``Cash`` on 27 Apr 2026, the day of an offering. No fiscal year 2026 exists.
    A loan tagged that day makes no statement either.
    """
    facts = _facts({CASH: {FY[1]: 100.0, "2025-04-27": 40.0}, "LineOfCredit": {"2025-04-27": 10.0}},
                   {CASH: {Q[2]: 95.0, "2025-10-20": 30.0}, "LineOfCredit": {"2025-10-20": 10.0}})
    assert _annual(facts) == {"2023": None, "2024": 100.0}
    assert _quarterly(facts) == {Q[0]: None, Q[1]: None, Q[2]: 95.0}


def test_a_period_the_mapped_tag_reports_keeps_its_value():
    facts = _facts({CARRYING: {FY[1]: 70.0}, GROUP: dict(zip(FY, (90.0, 100.0)))},
                   {CARRYING: dict(zip(Q, (50.0, 55.0, 65.0))), GROUP: dict(zip(Q, (80.0, 85.0, 95.0)))})
    assert _annual(facts) == {"2023": 90.0, "2024": 70.0}
    assert _quarterly(facts) == dict(zip(Q, (50.0, 55.0, 65.0)))


def test_the_restricted_cash_total_comes_before_plain_cash():
    """``Cash`` leaves out cash equivalents, so it is read only when nothing else reports the period."""
    facts = _facts({CASH: dict(zip(FY, (40.0, 45.0))), GROUP: {FY[1]: 100.0}},
                   {CASH: dict(zip(Q, (30.0, 35.0, 38.0))), GROUP: dict(zip(Q, (80.0, 85.0, 95.0)))})
    assert _annual(facts) == {"2023": 40.0, "2024": 100.0}
    assert _quarterly(facts) == dict(zip(Q, (80.0, 85.0, 95.0)))
