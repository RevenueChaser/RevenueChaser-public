"""#3141: a year's record holds the balances of the day the year ended, not those of another day of the same calendar
year that a later report gives. The company is invented; its year ends on 31 May until it moves to 31 December.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

MAY, DECEMBER = "2025-05-31", "2025-12-31"


def _balances(end: str, accn: str, filed: str, form: str = "10-K", **values: float) -> list[tuple]:
    fp = "Q1" if form == "10-Q" else "FY"
    return [(tag, fx._fact(v, end, accn, filed, form, fp, 2025)) for tag, v in values.items()]


def _year(*more: list[tuple]) -> dict[tuple, float]:
    """``{(field, period type, period end): value}`` of a company with the year to May 2025 and ``more``."""
    tags: dict[str, list] = {"Revenues": [fx._fact(1_000, MAY, "K25", "2025-07-30", "10-K", "FY", 2025, "2024-06-01")],
                             "NetIncomeLoss": [fx._fact(90, MAY, "K25", "2025-07-30", "10-K", "FY", 2025, "2024-06-01")]}
    for tag, fact in (pair for part in more for pair in part):
        tags.setdefault(tag, []).append(fact)
    body = {"cik": 2, "entityName": "Mover Inc", "facts": {"us-gaap": {
        t: {"units": {"USD": f}} for t, f in tags.items()}}}
    return {(r["field"], r["period_type"], r["period_end"]): r["value"] for r in facts.fact_rows(body, "2")[0]}


OWN = _balances(MAY, "K25", "2025-07-30", Assets=500, AssetsCurrent=200, StockholdersEquity=300, LongTermDebtNoncurrent=80)
MOVED = _balances(DECEMBER, "KT25", "2026-03-01", "10-KT", Assets=700, AssetsCurrent=260, StockholdersEquity=350,
                  LongTermDebtNoncurrent=95)
FIELDS = ("total_assets", "current_assets", "total_equity", "lt_debt", "total_debt")


def test_the_balance_sheet_of_a_moved_year_end_does_not_replace_the_years_own():
    got, may, december = _year(OWN, MOVED), date(2025, 5, 31), date(2025, 12, 31)
    assert [got.get((f, "annual", may)) for f in FIELDS] == [500, 200, 300, 80, 80]
    assert not [k for k in got if k[1:] == ("annual", december)]
    # The newer sheet is not lost: it stands under its own day.
    assert [got.get((f, "quarterly", december)) for f in FIELDS] == [700, 260, 350, 95, 95]


def test_one_line_of_another_day_does_not_stand_in_the_year():
    # INTERCURE's lease of 31 August; a loan of the day it was signed, which the year's own sheet does not have.
    note = _balances("2025-08-31", "K26", "2026-07-30", StockholdersEquity=30, LineOfCredit=40)
    got = _year(OWN, note)
    assert got["total_equity", "annual", date(2025, 5, 31)] == 300
    assert not [k for k in got if k[2] == date(2025, 8, 31)]


def test_a_year_whose_own_sheet_nobody_filed_keeps_the_one_it_has():
    # ServiceNow went public after it had moved its year end: its year to June 2011 has the sheet of December only.
    got = _year(MOVED)
    assert got["total_assets", "annual", date(2025, 12, 31)] == 700


def test_a_few_days_beside_the_year_end_are_the_same_sheet():
    got = _year(_balances("2025-06-03", "K25", "2025-07-30", Assets=500, StockholdersEquity=300))
    assert got["total_assets", "annual", date(2025, 6, 3)] == 500


def test_revenue_says_when_the_year_ended_not_the_number_of_lines():
    # Smithfield 2013: the cash flow lines of the old April year outnumbered the revenue and profit of the new one.
    old = [(t, fx._fact(5, "2025-02-28", "K25", "2025-07-30", "10-K", "FY", 2025, "2024-03-01")) for t in (
        "NetCashProvidedByUsedInOperatingActivities", "PaymentsToAcquirePropertyPlantAndEquipment", "IncomeTaxExpenseBenefit")]
    got = _year(OWN, old, _balances("2025-02-28", "K25", "2025-07-30", Assets=420, StockholdersEquity=250))
    assert got["total_assets", "annual", date(2025, 5, 31)] == 500


def _loss_to_december(value: float, start: str = "2025-01-01") -> list[tuple]:
    return [("NetIncomeLoss", fx._fact(value, DECEMBER, "KT25", "2026-03-01", "10-K", "FY", 2025, start))]


@pytest.mark.parametrize("loss, more, end", [
    # Relmada 2013: revenue of the shell's year to August, a larger loss of the company's own calendar year.
    (-7_000, [], DECEMBER),
    # Skillsoft 2020: the calendar year is the shell's, the revenue the company's own.
    (-70, [], MAY),
    # A report after the loss gives the revenue again: the company still stands by that year.
    (-7_000, [("Revenues", fx._fact(1_000, MAY, "K26", "2026-07-30", "10-K", "FY", 2026, "2024-06-01"))], MAY),
    # Autolus 2017: the later report names the year's own day too, so it is one company; its loss is dated wrong.
    (-7_000, _balances(MAY, "KT25", "2026-03-01", StockholdersEquity=300), MAY)])
def test_after_a_merger_into_a_shell_the_companys_own_year_has_the_sheet(loss, more, end):
    got = _year(OWN, MOVED, _loss_to_december(loss), more)
    assert {k[2].isoformat(): v for k, v in got.items() if k[:2] == ("total_assets", "annual")} == {
        end: 700 if end == DECEMBER else 500}


def test_the_moved_sheets_debt_is_not_the_smaller_total_of_a_later_report():
    # KalVista, 31 December 2025: 172 m on its own sheet, 139 m where the next 10-Q names one line of it.
    part = _balances(DECEMBER, "Q26", "2026-05-05", "10-Q", Assets=700, SeniorNotes=60)
    assert _year(OWN, part)["total_debt", "quarterly", date(2025, 12, 31)] == 60
    assert _year(OWN, MOVED, part)["total_debt", "quarterly", date(2025, 12, 31)] == 95


@pytest.mark.parametrize("form", ["10-Q", "10-K"])
def test_a_balance_of_an_impossible_day_is_no_error_and_no_figure(form):
    impossible = _balances("2025-02-30", "X25", "2026-04-05", form, Assets=1, StockholdersEquity=2)
    assert _year(OWN, impossible) == _year(OWN) and _year(OWN, MOVED, impossible) == _year(OWN, MOVED)
