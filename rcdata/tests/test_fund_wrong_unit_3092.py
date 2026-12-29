"""#3092: a figure that one report gives in the wrong unit gives way to the right one.

The figures of Allakos, Westwood and Halliburton are the filers' own (SEC companyfacts, read on 29 Dec 2026), the others
are made up. No network.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.build.fundamentals import facts, wrong_unit

from . import fund_fixture as fx

PROFIT, ASSETS, EQUITY = "NetIncomeLoss", "Assets", "StockholdersEquity"


def _year(n: int, val: float, filed: str, form: str = "10-K") -> dict:
    return fx._fact(val, f"{n}-12-31", f"{filed}-{form}", filed, form, "FY", n, f"{n}-01-01")


def _day(end: str, val: float, filed: str, form: str = "10-Q") -> dict:
    return fx._fact(val, end, f"{filed}-{form}", filed, form, "Q1", int(end[:4]))


def _filer(unit: str = "USD", **tags) -> dict:
    return {"cik": 1, "entityName": "X", "facts": {"us-gaap": {tag: {"units": {unit: rows}} for tag, rows in tags.items()}}}


def _left(filer: dict, tag: str, unit: str = "USD") -> list[tuple[str, float]]:
    """``(filed, value)`` of what is left of ``tag``."""
    body = wrong_unit.right_units(filer)["facts"]["us-gaap"][tag]
    return sorted((f["filed"], f["val"]) for f in body["units"][unit])


ALLAKOS = [_year(2020, -153_480_000, "2021-03-01"), _year(2021, -269_860_000, "2022-03-01"),
           _year(2022, -319_952_000, "2024-03-14"), _year(2023, -185_701_000, "2025-03-12"),
           _year(2024, -115_818_000, "2025-03-12"),
           *(_year(n, val, "2025-04-17", "10-K/A") for n, val in ((2022, -319_952), (2023, -185_701), (2024, -115_818)))]


def test_a_pay_table_in_thousands_does_not_replace_the_profits():
    rows, _company, _n = facts.fact_rows(_filer(NetIncomeLoss=ALLAKOS), "1")
    served = {r["period_end"].year: (r["value"], r["derived"]) for r in rows
              if r["field"] == "net_income" and r["period_type"] == "annual"}
    assert [served[n] for n in (2022, 2023, 2024)] == [(-319_952_000, False), (-185_701_000, False), (-115_818_000, False)]


def test_a_filer_with_no_two_units_is_left_alone():
    """Allakos without its 10-K/A; and two figures that are not one number in two units."""
    filer = _filer(NetIncomeLoss=[f for f in ALLAKOS if f["form"] == "10-K"] + [_year(2023, -190_000, "2026-03-12")])
    assert wrong_unit.right_units(filer) is filer


def test_a_whole_report_in_the_wrong_unit_is_put_right_with_its_new_year():
    """No other report repeats the newest year; its size alone would not tell (a company that grew)."""
    right = [_year(2022, 20_100_000, "2023-03-01"), _year(2023, 21_200_000, "2024-03-01"), _year(2024, 23_300_000, "2025-03-01")]
    wrong = [_year(2023, 21_200_000_000, "2026-03-01"), _year(2024, 23_300_000_000, "2026-03-01"),
             _year(2025, 24_400_000_000, "2026-03-01")]
    filer = _filer(NetIncomeLoss=right + wrong)
    assert _left(filer, PROFIT) == [("2023-03-01", 20_100_000), ("2024-03-01", 21_200_000), ("2025-03-01", 23_300_000),
                                    ("2026-03-01", 24_400_000)]
    assert {c[-1] for c in wrong_unit.right_units(filer)["computed_quarters"]} == {24_400_000}


def test_a_report_with_one_wrong_figure_keeps_its_new_ones():
    """The year 2025 of that report is right: a lower one, not one in thousands."""
    rows = [_year(2022, 20_100_000, "2023-03-01"), _year(2023, 21_200_000, "2024-03-01"), _year(2024, 23_300_000, "2025-03-01"),
            _year(2023, 21_200, "2026-03-01"), _year(2024, 23_300_000, "2026-03-01"), _year(2025, 24_400, "2026-03-01")]
    assert ("2026-03-01", 24_400) in _left(_filer(NetIncomeLoss=rows), PROFIT)


def test_a_figure_that_only_another_form_has_right_is_put_right():
    """The 10-K is left without its balance else, and the year-end sheet with it."""
    rows = [_day("2023-12-31", 50_000_000, "2024-03-01", "10-K"), _day("2024-03-31", 51_000_000, "2024-05-01"),
            _day("2024-06-30", 52_000_000, "2024-08-01"), _day("2024-12-31", 53_000, "2025-03-01", "10-K"),
            _day("2024-12-31", 53_000_000, "2025-05-01")]
    filer = _filer(Assets=rows)
    assert ("2025-03-01", 53_000_000) in _left(filer, ASSETS)
    served = next(r for r in facts.fact_rows(filer, "1")[0] if r["field"] == "total_assets"
                  and r["period_type"] == "annual" and r["period_end"].year == 2024)
    assert (served["value"], served["derived"]) == (53_000_000, True)


def test_an_unrounded_figure_among_round_thousands_is_the_wrong_one():
    """Westwood's 10-Qs give last year's equity in thousands, all else in dollars. The size of its other periods does not
    tell: as many are wrong as right."""
    equity = [_day("2020-09-30", 126_492_000, "2020-10-28"), _day("2020-09-30", 126_492, "2021-10-27"),
              _day("2021-06-30", 134_676_000, "2021-07-27"), _day("2020-06-30", 131_429, "2021-07-27")]
    others = [_day(end, val, filed) for end, val, filed in (("2021-09-30", 146_000_000, "2021-10-27"),
              ("2020-12-31", 145_000_000, "2021-10-27"), ("2021-09-30", 9_000_000, "2021-10-27"))]
    assert ("2021-10-27", 126_492) not in _left(_filer(StockholdersEquity=equity, Assets=others[:2], Cash=others[2:]), EQUITY)
    assert ("2021-10-27", 126_492) in _left(_filer(StockholdersEquity=equity), EQUITY)      # nothing tells: both stay


def test_a_filer_wrong_for_years_stays_as_filed():
    rows = [_year(2020, 11_000, "2021-03-01"), _year(2021, 12_000, "2022-03-01"), _year(2022, 13_000, "2023-03-01"),
            _year(2022, 13_000_000, "2024-03-01"), _year(2023, 14_000_000, "2024-03-01"), _year(2024, 15_000_000, "2025-03-01"),
            _year(2025, 16_000_000, "2026-03-01")]
    filer = _filer(NetIncomeLoss=rows)
    assert wrong_unit.right_units(filer) is filer


@pytest.mark.parametrize("unit, filed", [("USD/shares", 680_000), ("USD/shares", 680)])
def test_an_eps_in_millions_or_thousands_gives_way(unit, filed):
    """Halliburton's 10-Qs of 2024 give the first quarter's 0.68 as 680,000."""
    def quarter(n, val, day):
        return fx._fact(val, f"{n}-03-31", day, day, "10-Q", "Q1", n, f"{n}-01-01")

    rows = [quarter(2022, 0.29, "2022-04-22"), quarter(2023, 0.72, "2023-04-26"), quarter(2024, filed, "2024-04-24"),
            quarter(2024, 0.68, "2025-04-25")]
    assert _left(_filer(unit, EarningsPerShareBasic=rows), "EarningsPerShareBasic", unit) == [
        ("2022-04-22", 0.29), ("2023-04-26", 0.72), ("2025-04-25", 0.68)]


def test_a_proxys_pay_table_proves_nothing():
    rows = [f for f in ALLAKOS if f["form"] == "10-K"] + [_year(2024, -115_818, "2025-04-28", "DEF 14A")]
    filer = _filer(NetIncomeLoss=rows)
    assert wrong_unit.right_units(filer) is filer
