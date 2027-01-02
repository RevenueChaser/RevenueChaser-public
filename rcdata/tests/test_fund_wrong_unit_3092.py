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


def _told(filer: dict, true: dict[int, float], shares: float = 10e6) -> dict:
    """``filer`` with the shares on each report's cover and the earnings per share of its ``true`` yearly profits."""
    profits = filer["facts"]["us-gaap"][PROFIT]["units"]["USD"]
    eps = [{**f, "val": round(true[int(f["end"][:4])] / shares, 2)} for f in profits]
    cover = [{**f, "val": shares} for f in {f["accn"]: f for f in profits}.values()]
    return {**filer, "facts": {"us-gaap": {**filer["facts"]["us-gaap"], "EarningsPerShareBasic": {"units": {"USD/shares": eps}}},
                               "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": cover}}}}}


def _allakos(**tags) -> dict:
    """With its earnings per share, which the 10-K/A does not repeat."""
    filer = _told(_filer(NetIncomeLoss=ALLAKOS[:5], **tags), {2020: -153e6, 2021: -270e6, 2022: -320e6, 2023: -186e6, 2024: -116e6})
    filer["facts"]["us-gaap"][PROFIT]["units"]["USD"] = ALLAKOS
    return filer


def test_a_pay_table_in_thousands_does_not_replace_the_profits():
    rows, _company, _n = facts.fact_rows(_allakos(), "1")
    served = {r["period_end"].year: (r["value"], r["derived"]) for r in rows
              if r["field"] == "net_income" and r["period_type"] == "annual"}
    assert [served[n] for n in (2022, 2023, 2024)] == [(-319_952_000, False), (-185_701_000, False), (-115_818_000, False)]


def test_a_filer_with_no_two_units_is_left_alone():
    """Allakos without its 10-K/A; and two figures that are not one number in two units."""
    filer = _filer(NetIncomeLoss=[f for f in ALLAKOS if f["form"] == "10-K"] + [_year(2023, -190_000, "2026-03-12")])
    assert wrong_unit.right_units(filer) is filer


RIGHT = [_year(2022, 20_100_000, "2023-03-01"), _year(2023, 21_200_000, "2024-03-01"), _year(2024, 23_300_000, "2025-03-01")]
TRUE = {2020: 11e6, 2021: 12e6, 2022: 20.1e6, 2023: 21.2e6, 2024: 23.3e6, 2025: 24.4e6}


def test_a_whole_report_in_the_wrong_unit_is_put_right_with_its_new_year():
    """No other report repeats the newest year; its size alone would not tell (a company that grew)."""
    wrong = [_year(2023, 21_200_000_000, "2026-03-01"), _year(2024, 23_300_000_000, "2026-03-01"),
             _year(2025, 24_400_000_000, "2026-03-01")]
    filer = _told(_filer(NetIncomeLoss=RIGHT + wrong), TRUE)
    assert _left(filer, PROFIT) == [("2023-03-01", 20_100_000), ("2024-03-01", 21_200_000), ("2025-03-01", 23_300_000),
                                    ("2026-03-01", 24_400_000)]
    assert {c[-1] for c in wrong_unit.right_units(filer)["computed_quarters"]} == {24_400_000}


def test_the_whole_profit_under_the_minoritys_tag_is_no_minority_part():
    # U.S. Premium Beef's 10-K for 2013 tags the profit it gives in thousands as the minority's part too.
    wrong = [_year(2023, 21_200, "2026-03-01"), _year(2024, 23_300, "2026-03-01"), _year(2025, 24_400, "2026-03-01")]
    part = "NetIncomeLossAttributableToNoncontrollingInterest"
    filer = _told(_filer(NetIncomeLoss=RIGHT + wrong, ProfitLoss=RIGHT + wrong, **{part: wrong}), TRUE)
    assert _left(filer, "ProfitLoss")[-1] == ("2026-03-01", 24_400_000)
    assert _left(filer, part) == []
    smaller = [{**f, "val": f["val"] - 1_100} for f in wrong]
    filer = _told(_filer(NetIncomeLoss=RIGHT + wrong, ProfitLoss=RIGHT + wrong, **{part: smaller}), TRUE)
    assert _left(filer, part)[0] == ("2026-03-01", 20_100_000)


WRONG_FOR_YEARS = [_year(2020, 11_000, "2021-03-01"), _year(2021, 12_000, "2022-03-01"), _year(2022, 20_100, "2023-03-01"),
                   _year(2021, 12_000, "2023-03-01"), _year(2021, 12_000_000, "2024-03-01"), _year(2022, 20_100_000, "2024-03-01"),
                   _year(2023, 21_200_000, "2024-03-01")]


def test_the_first_right_report_of_a_filer_wrong_for_years_stays():
    """The old years outnumber it. Nothing tells which are wrong, so every figure stays as filed, also where two of the
    old reports agree on another line."""
    agreed = [_day(f"{n}-12-31", 1_000 * n + 7, filed, "10-K") for n in range(2010, 2013) for filed in ("2022-03-01", "2023-03-01")]
    for more in ({}, {"Goodwill": agreed}):
        filer = _filer(NetIncomeLoss=WRONG_FOR_YEARS, **more)
        assert wrong_unit.right_units(filer) is filer


def test_its_profit_per_share_tells_which_reports_of_such_a_filer_are_wrong():
    assert _left(_told(_filer(NetIncomeLoss=WRONG_FOR_YEARS), TRUE), PROFIT) == [
        ("2021-03-01", 11_000),      # no later report repeats that year: it stays as filed
        ("2024-03-01", 12_000_000), ("2024-03-01", 20_100_000), ("2024-03-01", 21_200_000)]


def test_a_right_figure_beside_the_wrong_ones_of_a_10k_a_stays():
    """The pay table is in thousands, the share-based pay is not, and one other year does not tell its usual size."""
    pay = [_year(2023, 1_800_000, "2024-03-14"), _year(2024, 2_000_000, "2025-04-17", "10-K/A")]
    filer = _allakos(ShareBasedCompensation=pay)
    assert ("2025-04-17", -115_818) not in _left(filer, PROFIT)
    assert ("2025-04-17", 2_000_000) in _left(filer, "ShareBasedCompensation")


def test_a_report_with_one_wrong_figure_keeps_its_new_ones():
    """The year 2025 of that report is right: a lower one, not one in thousands."""
    rows = [_year(2022, 20_100_000, "2023-03-01"), _year(2023, 21_200_000, "2024-03-01"), _year(2024, 23_300_000, "2025-03-01"),
            _year(2023, 21_200, "2026-03-01"), _year(2024, 23_300_000, "2026-03-01"), _year(2025, 24_400, "2026-03-01")]
    assert ("2026-03-01", 24_400) in _left(_filer(NetIncomeLoss=rows), PROFIT)


def test_a_profit_that_fits_no_scale_takes_no_vote_from_a_report_3362():
    """The report of 2026 repeats 2022 and 2023 in thousands and 20 balances as the report before it has them: it is right
    but for a table, and its new cash of 24,400 dollars stays. Its cover has 30 times the shares its EPS stands on."""
    profits = [_year(2020, 11_000_000, "2021-03-01"), _year(2021, 12_000_000, "2022-03-01"), *RIGHT,
               _year(2022, 20_100, "2026-03-01"), _year(2023, 21_200, "2026-03-01"), _year(2025, 24_400_000, "2026-03-01")]
    same = [_day(f"{n}-12-31", 1_000 * n + 7, filed, "10-K") for n in range(2005, 2025) for filed in ("2025-03-01", "2026-03-01")]
    cash = [*(_day(f"{n}-12-31", 1_000_000 * n, f"{n + 1}-03-01", "10-K") for n in (2022, 2023)),
            _day("2025-12-31", 24_400, "2026-03-01", "10-K")]
    for cover in (10e6, 3e8):
        filer = _told(_filer(NetIncomeLoss=profits, Goodwill=same, Cash=cash), TRUE)
        for f in filer["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"]:
            f["val"] = cover if f["filed"] > "2025" else f["val"]
        eps = filer["facts"]["us-gaap"]["EarningsPerShareBasic"]["units"]
        eps["USD/shares"] = [f for f in eps["USD/shares"] if f["filed"] < "2026" or f["end"] > "2025"]
        assert ("2026-03-01", 24_400) in _left(filer, "Cash"), cover
        assert not {20_100, 21_200} & {val for _, val in _left(filer, PROFIT)}, cover


def test_one_reports_own_two_values_prove_nothing_about_it_3362():
    """Its statement has the profits in dollars, its pay table the same in thousands: its revenue is no thousandfold."""
    table = [_year(2023, 21_200, "2025-03-01"), _year(2024, 23_300, "2025-03-01")]
    filer = _told(_filer(NetIncomeLoss=table + [{**f, "val": f["val"] * 1_000} for f in table], ProfitLoss=table,
                         Revenues=[_year(2024, 90_000_000, "2025-03-01")]), TRUE)
    assert _left(filer, "Revenues") == [("2025-03-01", 90_000_000)]
    assert wrong_unit.right_units(filer) is filer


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
              ("2020-12-31", 145_000_000, "2021-10-27"), ("2020-12-31", 145_000_000, "2021-07-27"),
              ("2021-09-30", 9_000_000, "2021-10-27"))]
    assert ("2021-10-27", 126_492) not in _left(_filer(StockholdersEquity=equity, Assets=others[:3], Cash=others[3:]), EQUITY)
    assert ("2021-10-27", 126_492) in _left(_filer(StockholdersEquity=equity), EQUITY)      # nothing tells: both stay


@pytest.mark.parametrize("unit, filed", [("USD/shares", 680_000), ("USD/shares", 680)])
def test_an_eps_in_millions_or_thousands_gives_way(unit, filed):
    """Halliburton's 10-Qs of 2024 give the first quarter's 0.68 as 680,000."""
    def quarter(n, val, day):
        return fx._fact(val, f"{n}-03-31", day, day, "10-Q", "Q1", n, f"{n}-01-01")

    rows = [quarter(2022, 0.29, "2022-04-22"), quarter(2023, 0.72, "2023-04-26"), quarter(2024, filed, "2024-04-24"),
            quarter(2024, 0.68, "2025-04-25")]
    assert _left(_filer(unit, EarningsPerShareBasic=rows), "EarningsPerShareBasic", unit) == [
        ("2022-04-22", 0.29), ("2023-04-26", 0.72), ("2025-04-25", 0.68)]


def _eps(filer_rows: list[tuple[int, float, str]], shares: dict[str, float]) -> dict:
    rows = [_year(n, val, filed) for n, val, filed in filer_rows]
    filer = _filer("USD/shares", EarningsPerShareBasic=rows)
    cover = [{**f, "val": shares[f["filed"]]} for f in rows]
    filer["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": cover}}}
    return filer


SPLIT = [(2021, -0.05, "2022-03-01"), (2022, -0.04, "2023-03-01"), (2023, -0.03, "2024-03-01"),
         (2022, -40.0, "2025-03-01"), (2023, -30.0, "2025-03-01"), (2024, -25.0, "2025-03-01")]


def test_a_reverse_split_of_1_for_1000_is_no_wrong_unit():
    shares = {"2022-03-01": 2e9, "2023-03-01": 2.1e9, "2024-03-01": 2.2e9, "2025-03-01": 2.5e6, "2026-03-01": 2.6e6}
    # A second report after the split agrees with the first one: without the shares both would be judged by their size.
    again = [(2023, -30.0, "2026-03-01"), (2024, -25.0, "2026-03-01"), (2025, -20.0, "2026-03-01")]
    for rows in (SPLIT, SPLIT + again):
        after = _eps(rows, shares)
        assert wrong_unit.right_units(after) is after


def test_a_whole_report_with_its_eps_in_the_wrong_unit_is_put_right_where_the_shares_show_no_split():
    """Taboola's 10-Q of September 2026 has 20 and 70 for 0.02 and 0.07, and no earlier report agrees with it."""
    rows = [(2021, 0.05, "2022-03-01"), (2022, 0.04, "2023-03-01"), (2023, 0.03, "2024-03-01"), (2022, 40.0, "2025-03-01"),
            (2023, 30.0, "2025-03-01"), (2024, 25.0, "2025-03-01")]
    filer = _eps(rows, dict.fromkeys(("2022-03-01", "2023-03-01", "2024-03-01", "2025-03-01"), 3e8))
    assert _left(filer, "EarningsPerShareBasic", "USD/shares") == [
        ("2022-03-01", 0.05), ("2023-03-01", 0.04), ("2024-03-01", 0.03), ("2025-03-01", 0.025)]


def test_an_eps_put_right_is_marked_derived():
    rows = [(n, val, "2025-03-01") for n, val in ((2022, 40.0), (2023, 30.0), (2024, 25.0))]
    rows += [(2021, 0.05, "2022-03-01"), (2022, 0.04, "2023-03-01"), (2023, 0.03, "2024-03-01")]
    filer = _eps(rows, dict.fromkeys(("2022-03-01", "2023-03-01", "2024-03-01", "2025-03-01"), 3e8))
    served = {r["period_end"].year: (r["value"], bool(r["derived"])) for r in facts.fact_rows(filer, "1")[0]
              if r["field"] == "eps_basic" and r["period_type"] == "annual"}
    assert served == {2021: (0.05, False), 2022: (0.04, False), 2023: (0.03, False), 2024: (0.025, True)}


def test_a_share_count_below_zero_on_a_cover_is_no_count():
    filer = _told(_filer(NetIncomeLoss=RIGHT), TRUE, shares=-10e6)
    assert wrong_unit.right_units(filer) is filer


def test_average_shares_in_thousands_are_no_split():
    """BioCryst's 10-Qs of 2021 give last year's -0.24 as -240 and its 161.6 m shares as 161,569; the cover is right."""
    rows = [(2021, 0.05, "2022-03-01"), (2022, 0.04, "2023-03-01"), (2023, 0.03, "2024-03-01"), (2023, 30.0, "2025-03-01")]
    filer = _eps(rows, dict.fromkeys(("2022-03-01", "2023-03-01", "2024-03-01", "2025-03-01"), 1.6e8))
    filer["facts"]["us-gaap"]["WeightedAverageNumberOfSharesOutstandingBasic"] = {"units": {"shares": [
        _year(2023, 1.5e8, "2024-03-01"), _year(2023, 1.5e5, "2025-03-01")]}}
    assert ("2025-03-01", 30.0) not in _left(filer, "EarningsPerShareBasic", "USD/shares")


def test_the_small_start_of_a_fund_is_right():
    """A J.P. Morgan trust began with 200,000, one 10-Q says 200 m; a Grayscale trust had 100,000 before its first sale."""
    start = [_day("2021-12-31", val, filed) for val, filed in ((200_000, "2023-03-29"), (200_000_000, "2023-05-12"),
                                                               (200_000, "2023-08-11"))]
    later = [_day(f"{n}-12-31", n % 2020 * 1e8, f"{n + 1}-03-18", "10-K") for n in (2023, 2024, 2025)]
    rest = [_day(f"{n}-12-31", 1_000 * n, filed) for n in range(2010, 2021) for filed in ("2023-03-29", "2023-08-11")]
    filer = _filer(StockholdersEquity=start + later, Goodwill=rest)
    assert wrong_unit.right_units(filer) is filer
    first = [_day("2024-06-30", 100_000, "2024-08-30")]
    clash = [_day("2024-06-30", val, filed) for val, filed in ((1_000, "2024-08-30"), (1_000_000, "2024-11-01"))]
    filer = _filer(Assets=first + later[1:], Liabilities=clash + later[1:], Cash=clash + later[1:])
    assert _left(filer, ASSETS)[0] == ("2024-08-30", 100_000)


def test_reports_wholly_in_thousands_around_a_right_one_are_put_right():
    """Kaanapali Land's 10-Q of August 2011 and 10-K of March 2012, with a right 10-Q between them."""
    said = {"Assets": 144_697, "StockholdersEquity": 102_113, "Liabilities": 42_584}
    tags = {tag: [*(_day("2010-12-31", val * by, filed) for by, filed in (
        (1, "2011-08-12"), (1_000, "2011-11-14"), (1, "2012-03-29"))),
        *(_day(f"{n}-12-31", val * 1_000 + n, f"{n + 1}-12-29") for n in range(2014, 2018))] for tag, val in said.items()}
    assert [f for f in _left(_filer(**tags), ASSETS) if f[0] < "2013"] == [("2011-11-14", 144_697_000)]


def test_a_report_with_some_right_tables_still_loses_to_one_with_a_right_profit():
    """Its cash of 16,086 is in thousands as its profit is, though it repeats many figures as other reports have them."""
    profits = [_year(2022, 12_000_000, "2023-03-01"), _year(2023, 13_000, "2024-03-01"), _year(2022, 12_000, "2024-03-01"),
               _year(2023, 13_000_000, "2025-03-01")]
    cash = [_day("2023-12-31", 16_086, "2024-03-01", "10-K"), _day("2023-12-31", 16_086_000, "2025-03-01", "10-K")]
    same = [_day(f"{n}-12-31", 1_000 * n, filed, "10-K") for n in range(2010, 2023) for filed in ("2023-03-01", "2024-03-01")]
    filer = _told(_filer(NetIncomeLoss=profits, Cash=cash, Goodwill=same), {2022: 12e6, 2023: 13e6})
    assert _left(filer, "Cash") == [("2025-03-01", 16_086_000)]


def test_a_proxys_pay_table_proves_nothing():
    rows = [f for f in ALLAKOS if f["form"] == "10-K"] + [_year(2024, -115_818, "2025-04-28", "DEF 14A")]
    filer = _filer(NetIncomeLoss=rows)
    assert wrong_unit.right_units(filer) is filer
