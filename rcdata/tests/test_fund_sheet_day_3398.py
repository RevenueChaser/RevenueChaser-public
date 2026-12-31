"""#3398: a balance of a day after an annual report's year is not a year's, and a 10-Q has no year.

The figures and days are the filers' own (SEC companyfacts, read on 31 Dec 2026), in USD. No network.
"""
from __future__ import annotations

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

SALES, ASSETS, CASH = "Revenues", "Assets", "CashAndCashEquivalentsAtCarryingValue"


def _served(*filed: tuple) -> dict[tuple, float]:
    """``{(field, period type, period end): value}`` of ``(form, fp, filed, [(tag, start, end, value)])``."""
    body: dict = {}
    for n, (form, fp, day, lines) in enumerate(filed):
        for tag, start, end, value in lines:
            body.setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(
                fx._fact(value, end, f"0000000001-26-{n:06d}", day, form, fp, int(day[:4]), start))
    rows, _company, _counts = facts.fact_rows({"cik": 1, "entityName": "X", "facts": {"us-gaap": body}}, "1")
    return {(r["field"], r["period_type"], str(r["period_end"])): r["value"] for r in rows}


def test_a_quarterly_report_marked_as_a_year_gives_a_quarter():
    """BXP: its 10-Q for June 2026 is stamped ``FY``, so June was a year's end and the quarter had no balance."""
    year = "10-K", "FY", "2026-02-27", [(SALES, "2025-01-01", "2025-12-31", 3482279000.0),
                                        (ASSETS, None, "2025-12-31", 26166164000.0)]
    june = "10-Q", "FY", "2026-08-06", [(SALES, "2026-04-01", "2026-06-30", 895699000.0),
                                        (SALES, "2026-01-01", "2026-06-30", 1767847000.0),
                                        (ASSETS, None, "2026-06-30", 25173869000.0),
                                        (ASSETS, None, "2025-12-31", 26166164000.0)]
    served = _served(year, june)
    assert ("total_assets", "annual", "2026-06-30") not in served
    assert served["total_assets", "quarterly", "2026-06-30"] == 25173869000.0
    assert served["total_assets", "annual", "2025-12-31"] == 26166164000.0


def test_a_balance_of_a_day_after_the_reports_year_is_no_year():
    """Arrive AI: its 10-K for 2025 also tells the cash of 10 April 2026, 8.2 m written as 8.2 bn."""
    served = _served(("10-K", "FY", "2026-04-15", [
        (SALES, "2025-01-01", "2025-12-31", 113250.0), (ASSETS, None, "2025-12-31", 10931065.0),
        (CASH, None, "2025-12-31", 2104004.0), (CASH, None, "2026-04-10", 8200000000.0)]))
    assert ("cash", "annual", "2026-04-10") not in served
    assert served["cash", "annual", "2025-12-31"] == 2104004.0


def test_a_whole_balance_sheet_dated_after_the_year_is_the_years():
    """HeartSciences: the year ended on 30 April 2026 and both columns of the balance sheet have another day. The text
    gives the cash of the right day once more, in round millions."""
    served = _served(
        ("10-K", "FY", "2025-07-24", [(SALES, "2024-05-01", "2025-04-30", 3800.0),      # the 3,800 is invented
                                      (ASSETS, None, "2025-04-30", 4222909.0), (CASH, None, "2025-04-30", 1098098.0)]),
        ("10-K", "FY", "2026-07-23", [
            (SALES, "2024-05-01", "2025-04-30", 3800.0), (SALES, "2025-05-01", "2026-04-30", 4319.0),
            (ASSETS, None, "2025-12-31", 4222909.0), (ASSETS, None, "2026-06-30", 5262673.0),
            (CASH, None, "2025-04-30", 1100000.0), (CASH, None, "2025-12-31", 1098098.0),
            (CASH, None, "2026-04-30", 1700000.0), (CASH, None, "2026-06-30", 1656814.0)]))
    assert {day for _f, _t, day in served} == {"2025-04-30", "2026-04-30"}
    assert served["total_assets", "annual", "2026-04-30"] == 5262673.0
    assert served["cash", "annual", "2026-04-30"] == 1656814.0
    assert served["cash", "annual", "2025-04-30"] == 1098098.0


def test_a_years_end_only_such_a_report_gives_stays_and_a_quarters_end_does_not():
    """Disney: the debt with leases of 2 October 2021 stands only in the 10-Q of the quarter after, stamped ``FY``. The
    end of a quarter in such a report (BXP's of March 2026) is no year. The other figures are invented."""
    served = _served(
        ("10-K", "FY", "2021-11-24", [(SALES, "2020-10-04", "2021-10-02", 67418000000.0)]),
        ("10-Q", "FY", "2022-05-11", [(SALES, "2021-10-03", "2022-04-02", 41068000000.0),
                                      (ASSETS, None, "2021-10-02", 203609000000.0),
                                      (ASSETS, None, "2022-01-01", 203311000000.0),
                                      (ASSETS, None, "2022-04-02", 204074000000.0)]))
    assert [day for f, kind, day in served if (f, kind) == ("total_assets", "annual")] == ["2021-10-02"]
    assert served["total_assets", "quarterly", "2022-04-02"] == 204074000000.0


def test_the_quarters_of_such_a_report_do_not_choose_the_tag():
    """Interactive Brokers: the shareholders' equity, with more quarters once those of a stamped 10-Q count, must not
    take the place of the group's. The figures are invented."""
    own, group = "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
    served = _served(
        ("10-Q", "Q3", "2024-11-08", [(SALES, "2024-01-01", "2024-09-30", 300.0), (group, None, "2024-09-30", 80.0)]),
        ("10-Q", "Q1", "2025-05-08", [(SALES, "2025-01-01", "2025-03-31", 100.0), (group, None, "2025-03-31", 90.0),
                                      (own, None, "2025-03-31", 30.0)]),
        ("10-Q", "FY", "2025-08-08", [(SALES, "2025-01-01", "2025-06-30", 200.0), (own, None, "2025-06-30", 31.0)]))
    assert served["total_equity", "quarterly", "2024-09-30"] == 80.0
    assert served["total_equity", "quarterly", "2025-03-31"] == 90.0


def test_a_figure_that_another_annual_report_has_for_the_day_stays():
    """HeartSciences again: the year of 2025 has its own report, whose figure a moved column does not replace. A sheet a
    few days after the last flow is no wrong day (a 52-week year). The figures are invented."""
    served = _served(
        ("10-K", "FY", "2025-07-24", [(SALES, "2024-05-01", "2025-04-30", 3800.0), (ASSETS, None, "2025-04-30", 42.0)]),
        ("10-K", "FY", "2026-07-23", [
            (SALES, "2024-05-01", "2025-04-30", 3800.0), (SALES, "2025-05-01", "2026-04-30", 4319.0),
            (ASSETS, None, "2025-12-31", 43.0), (ASSETS, None, "2026-06-30", 52.0)]))
    assert served["total_assets", "annual", "2025-04-30"] == 42.0
    assert served["total_assets", "annual", "2026-04-30"] == 52.0
    near = _served(("10-K", "FY", "2026-02-20", [(SALES, "2025-01-01", "2025-12-28", 5.0),
                                                 (ASSETS, None, "2025-12-31", 9.0)]))
    assert near["total_assets", "annual", "2025-12-31"] == 9.0


def test_a_company_without_figures_gives_no_rows():
    assert facts.fact_rows({"cik": 1}, "1")[0] == []


def test_the_balance_sheet_of_a_short_year_stays():
    """AnaptysBio moved its year end: the 10-KT has the six months to 30 June 2026 and the balance sheet of that day."""
    served = _served(
        ("10-K", "FY", "2026-03-02", [(SALES, "2025-01-01", "2025-12-31", 234603000.0),
                                      (ASSETS, None, "2025-12-31", 364395000.0)]),
        ("10-KT", "FY", "2026-09-21", [(SALES, "2026-01-01", "2026-06-30", 53044000.0),
                                       (ASSETS, None, "2026-06-30", 316984000.0)]))
    assert served["total_assets", "annual", "2026-06-30"] == 316984000.0
