"""#3222: a bank's revenue is its net interest income plus its noninterest income. The figures are the banks' own, in
millions of USD (SEC facts read 28 Dec 2026)."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import as_known
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, companyfacts, facts, filings

from . import fund_fixture as fx

M = 1_000_000
NET, OTHER = "InterestIncomeExpenseNet", "NoninterestIncome"
EARNED, PAID = "InterestAndDividendIncomeOperating", "InterestExpense"
TOTAL, NET_TOTAL = "Revenues", "RevenuesNetOfInterestExpense"
CONTRACT = "RevenueFromContractWithCustomerExcludingAssessedTax"
DEPOSITS = {"Assets": 1_000, "Deposits": 700}
HBAN = {2024: {NET: 5_345, OTHER: 2_040, EARNED: 9_921, CONTRACT: 1_468},
        2025: {NET: 5_991, OTHER: 2_175, EARNED: 10_310, CONTRACT: 1_562}}


def _bank(years: dict[int, dict], quarters: dict[int, dict] | None = None, sheet: dict | None = None) -> dict:
    """The facts of a company with one 10-K a year and, for ``quarters``, a 10-Q to 31 March."""
    tags: dict[str, list[dict]] = {}

    def file(lines, year, end, form, fp, accn, filed):
        for tag, val in {"NetIncomeLoss": 10, **(DEPOSITS if sheet is None else sheet), **lines}.items():
            start = None if tag in ("Assets", "Deposits") else f"{year}-01-01"
            tags.setdefault(tag, []).append(fx._fact(val * M, end, accn, filed, form, fp, year, start))
    for y, lines in years.items():
        file(lines, y, f"{y}-12-31", "10-K", "FY", f"K{y}", f"{y + 1}-02-20")
    for y, lines in (quarters or {}).items():
        file(lines, y, f"{y}-03-31", "10-Q", "Q1", f"Q{y}", f"{y}-05-01")
    return {"cik": 5, "entityName": "Bank", "facts": {"us-gaap": {t: {"units": {"USD": f}} for t, f in tags.items()}}}


def _rows(body: dict, sic: str | None = None, field: str = "revenue") -> dict:
    # Without a code the call is the old one, so that a test is red on the merge-base for its figures.
    rows = facts.fact_rows(body, "5", None, sic)[0] if sic else facts.fact_rows(body, "5")[0]
    return {(r["period_type"], str(r["period_end"])): r for r in rows if r["field"] == field}


def _years(body: dict, sic: str | None = None, field: str = "revenue") -> dict:
    return {int(end[:4]): round(r["value"] / M, 3) for (kind, end), r in _rows(body, sic, field).items()
            if kind == "annual"}


def test_the_two_lines_of_a_report_are_added_and_the_fees_alone_are_no_revenue():
    rows = _rows(_bank(HBAN, {2026: {NET: 1_891, OTHER: 682, EARNED: 3_086, CONTRACT: 472}}))
    assert rows["annual", "2025-12-31"]["value"] == 8_166 * M and rows["annual", "2024-12-31"]["value"] == 7_385 * M
    assert rows["quarterly", "2026-03-31"]["value"] == 2_573 * M
    # No report gives the sum, so it is derived and has no first-reported value.
    assert all(r["derived"] is True and r.get("first_value") is None for r in rows.values())


@pytest.mark.parametrize("sic, sheet, bank", [
    ("6021", {}, True), ("6111", {}, True),                       # Freddie Mac takes no deposits
    ("6211", {"Assets": 1_809_320, "Deposits": 501_422}, True),   # Goldman Sachs
    (None, {"Assets": 1_809_320, "Deposits": 501_422}, True),
    ("6798", {}, False),                                          # Arbor Realty, which files both lines too
    (None, {"Assets": 1_000, "Deposits": 28}, False)], ids=["bank", "credit", "broker", "no code", "REIT", "a deposit"])
def test_only_a_bank_gets_the_sum(sic, sheet, bank):
    body = _bank({2024: {NET: 300, OTHER: 200, TOTAL: 900}, 2025: {NET: 238, OTHER: 272, TOTAL: 950}}, sheet=sheet)
    assert _years(body, sic) == ({2024: 500, 2025: 510} if bank else {2024: 900, 2025: 950})


def test_a_total_of_its_own_stays_as_filed_where_it_says_the_same():
    # U.S. Bancorp counts its tax-free interest as if it were taxed.
    usb = _rows(_bank({2024: {NET: 16_289, OTHER: 11_046, EARNED: 31_666, TOTAL: 27_455},
                       2025: {NET: 16_649, OTHER: 11_891, EARNED: 30_970, TOTAL: 28_656}}))
    assert usb["annual", "2025-12-31"]["value"] == 28_656 * M and usb["annual", "2025-12-31"]["derived"] is False
    # First BanCorp's ``Revenues`` holds the interest it pays; the net total is under the contract tag.
    fbp = {NET: 868.94, OTHER: 131.878, EARNED: 1_123.156, TOTAL: 1_255.034, CONTRACT: 1_000.818}
    assert _years(_bank({2024: fbp, 2025: fbp})) == {2024: 1_000.818, 2025: 1_000.818}


def test_interest_earned_less_interest_paid_is_the_net_line_where_that_is_missing_or_has_the_wrong_sign():
    acnb = {EARNED: 163.212, PAID: 40.122, OTHER: 28.609, TOTAL: 191.821}
    pnc = {EARNED: 19_890, "InterestExpenseOperating": 9_914, OTHER: 6_012}
    peoples = {NET: -129.612, EARNED: 151.264, PAID: 21.652, OTHER: 2.655}
    assert _years(_bank({2023: pnc, 2024: peoples, 2025: acnb})) == {2023: 15_988, 2024: 132.267, 2025: 151.699}


def test_a_total_that_is_the_sum_in_the_other_reports_wins_over_a_line_that_is_only_a_part():
    # State Street's 10-Q of 2020 tags minus 1 m as the noninterest income of the first quarter of 2019.
    years = {y: {NET: 2_671, OTHER: 9_454, TOTAL: 12_131} for y in (2016, 2017, 2018)}
    rows = _rows(_bank(years, {2019: {NET: 673, OTHER: -1, TOTAL: 2_932}}))
    assert rows["quarterly", "2019-03-31"]["value"] == 2_932 * M
    assert _years(_bank(HBAN)) == {2024: 7_385, 2025: 8_166}


def test_a_year_without_the_two_lines_takes_the_total_net_of_interest_if_that_is_the_sum_elsewhere():
    both = {NET: 4_000, OTHER: -174, NET_TOTAL: 3_826}
    assert _years(_bank({2022: both, 2025: {NET: 4_058, NET_TOTAL: 3_845}})) == {2022: 3_826, 2025: 3_845}
    assert _years(_bank({2022: {**both, NET_TOTAL: 3_000}, 2025: {NET: 4_058, NET_TOTAL: 3_845}})) == {2022: 3_826}


def test_what_is_proven_a_part_or_gross_is_left_out_and_an_older_total_stays():
    body = _bank({2012: {TOTAL: 50}, 2020: {EARNED: 70, NET: 57, TOTAL: 99},
                  2022: {NET: 65.244, OTHER: 2.834, CONTRACT: 1.432},
                  2024: {NET: 60, TOTAL: 1.5}, 2025: {NET: 63.769, EARNED: 118.397, CONTRACT: 1.781}})
    assert _years(body) == {2012: 50, 2022: 68.078}


def test_the_quarters_of_a_net_year_are_not_the_gross_ones():
    # Bread's 10-Qs of 2019 tag only a gross total; a later 10-K gives the year's two lines.
    body = _bank({2018: {TOTAL: 5_700}, 2019: {NET: 4_100, OTHER: -50}, 2020: {NET: 3_400, OTHER: -102}},
                 {2018: {TOTAL: 1_400}, 2019: {TOTAL: 1_334}})
    assert set(_rows(body)) == {("annual", f"{y}-12-31") for y in (2018, 2019, 2020)} | {("quarterly", "2018-03-31")}
    assert _years(body) == {2018: 5_700, 2019: 4_050, 2020: 3_298}


def test_a_later_report_that_restates_the_lines_restates_the_revenue():
    body = _bank({2024: {NET: 44, OTHER: 22}, 2025: {NET: 45, OTHER: 7}})
    for tag, val in ((NET, 42), (OTHER, 4)):
        body["facts"]["us-gaap"][tag]["units"]["USD"].append(
            fx._fact(val * M, "2024-12-31", "K2025", "2026-02-20", "10-K", "FY", 2025, "2024-01-01"))
    assert _years(body) == {2024: 46, 2025: 52}


def test_a_year_under_the_standard_a_bank_left_gets_the_sum_too():
    body = _bank({2014: {NET: 300, OTHER: 200}}, sheet={})        # known as a bank by its code alone
    body["facts"]["ifrs-full"] = {"ProfitLoss": {"units": {"USD": [
        fx._fact(20 * M, "2025-12-31", "F2025", "2026-03-20", "20-F", "FY", 2025, "2025-01-01")]}}}
    assert _rows(body, "6021")["annual_old_standard", "2014-12-31"]["value"] == 500 * M


def test_a_bank_has_no_gross_profit():
    sofi = {2023: {TOTAL: 100, "CostOfRevenue": 40},
            2024: {NET: 1_716, OTHER: 958, CONTRACT: 500, "CostOfRevenue": 480},
            2025: {NET: 2_218.956, OTHER: 1_394.398, CONTRACT: 619.353, "CostOfRevenue": 608.998}}
    assert _years(_bank(sofi)) == {2023: 100, 2024: 2_674, 2025: 3_613.354}
    # The year before the first such revenue keeps its own.
    assert _years(_bank(sofi), field="gross_profit") == {2023: 60}
    assert _years(_bank(sofi), field="cost_of_revenue") == {2023: 40}


@pytest.fixture()
def lender():
    """A lender without deposits, known as one only by the SIC code in the filing list's header."""
    raw = companyfacts.cik_dir("5") / "2026-10-28.json.gz"
    base.write_raw_json(common.meta_path(raw), {"cik": "5", "as_of": "2026-10-28", "fetched_at": 1.0, "run_id": "r",
                                                "accessions": []})
    base.write_raw_json(raw, _bank(HBAN, sheet={}))
    header = common.parquet_dir(filings.NAME) / "cik=5" / "header.parquet"
    header.parent.mkdir(parents=True)
    duckdb.connect().execute(f"COPY (SELECT '5' AS cik, '6141' AS sic) TO '{header}' (FORMAT parquet)")
    return raw


def test_the_sic_code_comes_from_the_filing_list(lender):
    written: list = []
    companyfacts.CompanyFacts._type_company("5", lender, written)
    served = duckdb.connect().execute(f"SELECT value FROM read_parquet('{written[0]}') WHERE field = 'revenue' "
                                      "AND period_type = 'annual' ORDER BY period_end").fetchall()
    assert served == [(7_385 * M,), (8_166 * M,)]
    assert companyfacts.sic("6") is None
    known = as_known.facts(["5"], date(2026, 11, 1))["5"]
    assert {r["value"] for r in known if r["field"] == "revenue"} >= {8_166 * M}
