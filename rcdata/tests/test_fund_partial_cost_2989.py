"""#2989: a cost of revenue that is one part of the cost of sales gives no gross margin. The figures are the filers' own,
in millions of USD (SEC facts read 26 Dec 2026). Every test holds a case that must stay beside the one that goes: alone,
such a case passes on the merge-base too."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

M = 1_000_000
REVENUE, COST = "RevenueFromContractWithCustomerExcludingAssessedTax", "CostOfGoodsAndServicesSold"
EX_DA = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"
ALL, EBIT, SGA, GA = "CostsAndExpenses", "OperatingIncomeLoss", "SellingGeneralAndAdministrativeExpense", "GeneralAndAdministrativeExpense"
DA, RND = "DepreciationDepletionAndAmortization", "ResearchAndDevelopmentExpense"
FIELDS = ("gross_profit", "cost_of_revenue", "cost_of_revenue_ex_da")

# (2024, 2025) of each line.
UNH = {REVENUE: (400_278, 447_567), COST: (46_694, 50_655), ALL: (367_991, 428_603), EBIT: (32_287, 18_964),
       SGA: (53_013, 59_592), DA: (4_099, 4_361)}
CNP = {REVENUE: (8_643, 9_357), COST: (3, 4), ALL: (6_653, 7_247), EBIT: (1_990, 2_110), DA: (1_439, 1_530)}
ACEL = {REVENUE: (1_231, 1_331), EX_DA: (7.1, 5.6), ALL: (1_140.1, 1_223.1), EBIT: (90.9, 107.9), GA: (194.7, 219.3),
        DA: (44, 52.7)}
ARCO = {REVENUE: (4_470.2, 4_678.3), COST: (83.7, 89.5), ALL: (4_145.6, 4_313.9), EBIT: (324.5, 364.4),
        GA: (279.9, 312.8), DA: (177.4, 197.3)}
FICO = {REVENUE: (1_990.9, 2_534.9), COST: (353.7, 351.5), ALL: (1_066, 1_269.2), EBIT: (924.9, 1_265.7),
        SGA: (513, 681.1), RND: (188.3, 209.3), DA: (15, 16.7)}
MSCI = {REVENUE: (2_856.1, 3_134.5), EX_DA: (514.4, 550.4), ALL: (1_327.6, 1_420.9), EBIT: (1_528.5, 1_713.6),
        GA: (182.3, 180.2), "SellingAndMarketingExpense": (291.2, 319.8), RND: (158.7, 177.6), DA: (17, 23.4)}


def _year(val, year):
    return fx._fact(val * M, f"{year}-12-31", f"K{year}", f"{year + 1}-02-20", "10-K", "FY", year, f"{year}-01-01")


def _quarter(val, year):
    return fx._fact(val * M, f"{year}-03-31", f"Q{year}", f"{year}-05-01", "10-Q", "Q1", year, f"{year}-01-01")


def _served(lines: dict[str, tuple], first_year: int = 2024, quarters: dict[str, dict[int, float]] | None = None,
            taxonomy: str = "us-gaap", more: dict[str, list[dict]] | None = None) -> dict:
    """``{(field, period type, end): value in millions}`` of the cost and gross profit rows; None in a line: not tagged."""
    tags = {t: [_year(v, first_year + i) for i, v in enumerate(vals) if v is not None] for t, vals in lines.items()}
    for t, vals in (quarters or {}).items():
        tags.setdefault(t, []).extend(_quarter(v, y) for y, v in vals.items())
    for t, found in (more or {}).items():
        tags.setdefault(t, []).extend(found)
    body = {"cik": 5, "entityName": "X", "facts": {taxonomy: {t: {"units": {"USD": f}} for t, f in tags.items()}}}
    rows = facts.fact_rows(body, "5")[0]
    assert {r["period_end"] for r in rows if r["field"] == "revenue"} >= {date(first_year, 12, 31)}
    return {(r["field"], r["period_type"], str(r["period_end"])): r["value"] / M for r in rows if r["field"] in FIELDS}


@pytest.mark.parametrize("lines", [UNH, CNP, ACEL, ARCO], ids=["UNH", "CNP", "ACEL", "ARCO"])
def test_a_cost_line_beside_large_unnamed_costs_gives_no_margin(lines):
    assert _served(lines) == {}


def test_a_cost_line_that_is_the_whole_cost_of_sales_keeps_its_margin():
    fico, unh = _served(FICO), _served(UNH)
    assert fico[("gross_profit", "annual", "2025-12-31")] == pytest.approx(2_183.4) and len(fico) == 4
    assert set(_served(MSCI)) == {("cost_of_revenue_ex_da", "annual", f"{y}-12-31") for y in (2024, 2025)}
    assert unh == {}


def test_a_gross_profit_the_filer_reports_itself_always_stays():
    reported = _served({**UNH, "GrossProfit": (90_000, 95_000)})
    assert reported[("gross_profit", "annual", "2025-12-31")] == 95_000
    assert reported[("cost_of_revenue", "annual", "2025-12-31")] == 50_655
    assert _served(UNH) == {}


def test_one_year_with_a_large_charge_is_no_partial_cost():
    # 2025 holds a charge of 900 under a tag of the filer's own; every other year adds up. Two such years do not pass.
    charge = {REVENUE: (1_000, 1_000, 1_000), COST: (300, 300, 300), SGA: (400, 400, 400), EBIT: (300, 300, -600)}
    assert _served(charge, 2023)[("gross_profit", "annual", "2025-12-31")] == 700
    twice = _served({**charge, EBIT: (300, -100, -600)}, 2023)
    assert set(twice) == {(f, "annual", "2023-12-31") for f in ("gross_profit", "cost_of_revenue")}
    # A charge the filer does name is no unnamed cost, however often it comes.
    named = {**charge, EBIT: (300, -100, -600), "GoodwillImpairmentLoss": (None, 400, 900)}
    assert _served(named, 2023)[("gross_profit", "annual", "2025-12-31")] == 700


def test_a_quarter_follows_the_year_it_lies_in_and_else_the_year_before():
    quarters = {REVENUE: {2024: 100, 2025: 110, 2026: 115}, COST: {2024: 12, 2025: 13, 2026: 13}}
    assert _served(UNH, quarters=quarters) == {}
    kept = _served(FICO, quarters=quarters)
    assert [kept[("gross_profit", "quarterly", f"{y}-03-31")] for y in (2024, 2025, 2026)] == [88, 97, 102]
    # The first year adds up and the next two do not: only the quarters from the second year on go.
    turned = {REVENUE: (1_000, 1_000, 1_000), COST: (600, 100, 100), SGA: (200, 200, 200), EBIT: (200, 200, 200)}
    got = _served(turned, 2023, {REVENUE: {2023: 100, 2024: 110, 2026: 115}, COST: {2023: 60, 2024: 13, 2026: 13}})
    assert {k[1:] for k in got} == {("annual", "2023-12-31"), ("quarterly", "2023-03-31")}


def test_a_year_with_no_total_to_check_follows_its_neighbour_and_a_filer_without_any_stays():
    no_total = {t: v for t, v in UNH.items() if t in (REVENUE, COST)}
    assert _served(no_total)[("gross_profit", "annual", "2025-12-31")] == 396_912
    unh = {t: (*v, None) for t, v in UNH.items()} | {REVENUE: (*UNH[REVENUE], 460_000), COST: (*UNH[COST], 52_000)}
    assert _served(unh) == {}


def test_one_charge_under_two_names_counts_once():
    # Six Flags: 1,518 of impairments hold the 1,343 of goodwill. Taken off twice, 2025 looked like a whole cost line.
    lines = {REVENUE: (2_709, 3_100), COST: (222, 270), ALL: (2_400, 4_475), EBIT: (309, -1_375), SGA: (400, 420),
             DA: (318, 490), "GoodwillImpairmentLoss": (None, 1_343), "GoodwillAndIntangibleAssetImpairment": (None, 1_518)}
    assert _served(lines) == {}
    whole = _served({**lines, COST: (1_600, 1_900)})
    assert whole[("gross_profit", "annual", "2025-12-31")] == 1_200


def test_an_ifrs_filer_whose_other_costs_the_build_does_not_read_keeps_its_margin():
    # Ferrari 2021: research 768 and overhead 348 are on its income statement, and in no concept the build maps.
    ferrari = {"Revenue": (3_460, 4_271), "CostOfSales": (1_686, 2_081), "ProfitLossFromOperatingActivities": (716, 1_075),
               "ProfitLoss": (609, 833)}
    assert _served(ferrari, 2020, taxonomy="ifrs-full")[("gross_profit", "annual", "2021-12-31")] == 2_190
    same = {REVENUE: ferrari["Revenue"], COST: ferrari["CostOfSales"], EBIT: ferrari["ProfitLossFromOperatingActivities"]}
    assert _served(same, 2020) == {}


def test_a_reported_gross_profit_stays_in_a_quarter_taken_from_two_year_to_date_figures():
    def to_date(val, end, accn, fp):
        return fx._fact(val * M, end, accn, f"{end[:4]}-{int(end[5:7]) + 1:02d}-10", "10-Q", fp, 2025, "2025-01-01")

    def halves(q1, half):
        return [to_date(q1, "2025-03-31", "Q1", "Q1"), to_date(half, "2025-06-30", "Q2", "Q2")]
    more = {REVENUE: halves(100, 220), COST: halves(12, 25)}
    assert _served(UNH, more=more) == {}
    kept = _served(UNH, more={**more, "GrossProfit": halves(40, 90)})
    assert kept[("gross_profit", "quarterly", "2025-06-30")] == 50
    assert {k[1:] for k in kept} == {("quarterly", "2025-03-31"), ("quarterly", "2025-06-30")}


def test_a_cost_without_a_filing_leaves_the_year_unasked():
    # The cost row is not served for want of a filing; the gross profit stands on the revenue's. Not judged, it stays.
    year = {t: v for t, v in UNH.items() if t != COST}
    unfiled = [{k: v for k, v in _year(c, y).items() if k != "accn"} for y, c in zip((2024, 2025), UNH[COST])]
    assert _served(year, more={COST: unfiled}) == {("gross_profit", "annual", f"{y}-12-31"): v
                                                   for y, v in ((2024, 353_584), (2025, 396_912))}
    assert _served(UNH) == {}


@pytest.mark.parametrize("lines", [
    # SM Energy: 38 % of revenue is depletion, under the tag of the oil and gas note. Wingstop: 38 % is advertising.
    {REVENUE: (2_690, 3_154), EX_DA: (637, 885), ALL: (1_615, 2_154), EBIT: (1_076, 1_000), GA: (138, 161),
     "ResultsOfOperationsDepreciationDepletionAmortizationAndAccretion": (809, 1_207)},
    {REVENUE: (625.8, 696.9), EX_DA: (91.6, 96.1), EBIT: (165.6, 179.3), SGA: (116.8, 128.4), DA: (19.5, 25.1),
     "AdvertisingExpense": (233.3, 261.5)}], ids=["SM", "WING"])
def test_depletion_and_advertising_under_their_other_tags_are_named_costs(lines):
    assert len(_served(lines)) == 2
    assert _served({t: v for t, v in lines.items() if t not in list(lines)[-1:]}) == {}


# ── #3186 ─────────────────────────────────────────────────────────────────────────────────────────────────────
ALLIANCE = {REVENUE: (1_100.5, 1_063.5), "CostOfRevenue": (1.0, 0.0), EX_DA: (971.6, 930.6), EBIT: (14.1, 30.1),
            SGA: (57.7, 56.0), "DepreciationAndAmortization": (5.9, 5.3)}
SAFEHOLD = {REVENUE: (365.7, 385.6), COST: (4.2, 4.8), ALL: (278.6, 284.7), GA: (54.9, 54.3),
            "InterestExpenseOperating": (198.0, 206.7)}
CAR_MART = {REVENUE: (1_393.9, 1_390.9), COST: (758.5, 726.1), ALL: (1_434.0, 1_368.1), SGA: (179.4, 188.9),
            DA: (6.9, 7.6), "ProvisionForLoanLossesExpensed": (423.4, 374.6)}
WILLDAN = {REVENUE: (108.1, 135.1), COST: (63.8, 82.1), EBIT: (8.3, 7.5), "OperatingExpenses": (36.0, 45.5)}


def test_each_cost_line_is_judged_by_itself():
    assert set(_served(ALLIANCE)) == {("cost_of_revenue_ex_da", "annual", f"{y}-12-31") for y in (2024, 2025)}
    # A line the filer changed the name of is still judged by the other name where a year lacks it.
    renamed = {**UNH, COST: (UNH[COST][0], None), EX_DA: (None, UNH[COST][1])}
    assert _served(renamed) == {}


def test_a_landlords_interest_is_a_named_cost_and_a_brokers_is_not():
    assert _served(SAFEHOLD)[("gross_profit", "annual", "2025-12-31")] == pytest.approx(380.8)
    assert _served({**SAFEHOLD, "RevenuesNetOfInterestExpense": (167.7, 178.9)}) == {}
    # With no total but the pretax profit, the interest is taken off once: 280 of 1,000 stay unnamed.
    pretax = {REVENUE: (1_000, 1_000), COST: (100, 100), SGA: (400, 400), "InterestExpense": (120, 120),
              "InterestExpenseOperating": (120, 120),
              "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": (100, 100)}
    assert _served(pretax) == {}


def test_a_large_credit_loss_is_a_named_cost_and_a_small_one_is_not():
    assert _served(CAR_MART)[("gross_profit", "annual", "2025-12-31")] == pytest.approx(664.8)
    # 28 % of revenue is unnamed; a credit loss of 5 % would only tip a line that is one tenth of revenue.
    utility = {REVENUE: (1_000, 1_000), COST: (100, 100), ALL: (800, 800), SGA: (300, 300), DA: (120, 120),
               "ProvisionForDoubtfulAccounts": (50, 50)}
    assert _served(utility) == {}


def test_overhead_in_one_line_that_closes_on_the_total_is_named():
    assert _served(WILLDAN)[("gross_profit", "annual", "2025-12-31")] == pytest.approx(53.0)
    assert _served({**WILLDAN, "OperatingExpenses": (30.0, 40.0)}) == {}, "the two are not the total"
    assert _served({**WILLDAN, GA: (5.0, 6.0)}) == {}, "the filer names its overhead"
    whole = {REVENUE: (1_000, 1_000), COST: (0.5, 0.5), ALL: (800, 800), "OperatingExpenses": (800, 800)}
    assert _served(whole) == {}, "that line is the total itself, and any small cost beside it would close"


def test_a_quarter_keeps_its_cost_beside_its_own_gross_profit_and_loses_a_derived_one():
    def flow(val, start, end, accn, fp):
        return fx._fact(val * M, end, accn, f"{end[:4]}-{int(end[5:7]) + 1:02d}-10", "10-Q", fp, 2025, start)
    second = ("2025-04-01", "2025-06-30", "Q2", "Q2")
    more = {REVENUE: [flow(120, *second)], COST: [flow(13, *second)]}
    # The gross profit's quarter starts a day later than the cost's: still the same quarter.
    own = _served(UNH, more={**more, "GrossProfit": [flow(50, "2025-04-02", *second[1:])]})
    assert own == {("gross_profit", "quarterly", "2025-06-30"): 50, ("cost_of_revenue", "quarterly", "2025-06-30"): 13}
    # A gross profit of the half year alone gives none for the second quarter: revenue less the cost is not reported.
    half = [flow(95, "2025-01-01", "2025-06-30", "Q2", "Q2")]
    assert _served(UNH, more={**more, "GrossProfit": half}) == {}


# ── Two points of the outside read of 2 January 2027 ─────────────────────────────────────────────────────────
DOLPHIN = {REVENUE: (51.685, 56.699), COST: (3.266, 2.270), "GrossProfit": (3.0, 3.0), EBIT: (-10.485, -0.039),
           SGA: (7.796, 7.813), "SellingExpense": (7.290, 7.371), DA: (2.382, 2.355)}
# The years 2018 and 2019. The depreciation is inside the other lines.
CLEARPOINT = {REVENUE: (7.353, 11.217), COST: (2.433, 3.942), EBIT: (-5.248, -4.594), SGA: (4.326, 4.303),
              "SellingAndMarketingExpense": (3.532, 4.756), RND: (2.310, 2.810), DA: (0.109, 0.144)}


def test_a_reported_gross_profit_that_is_not_what_the_line_leaves_clears_no_other_period():
    # Revenue less the line is 48.4 and the reported gross profit 3.0. Both of the year stay, and its quarters lose the line.
    quarters = {REVENUE: {2025: 12.170, 2026: 13.000}, COST: {2025: 0.500, 2026: 0.600}}
    of_the_years = {(f, "annual", f"{y}-12-31") for f in ("gross_profit", "cost_of_revenue") for y in (2024, 2025)}
    assert set(_served(DOLPHIN, quarters=quarters)) == of_the_years
    # One that is what the line leaves clears it, also where the year's other costs are not all named.
    leaves = {**DOLPHIN, "GrossProfit": (48.4, 54.4)}
    assert _served(leaves, quarters=quarters)[("gross_profit", "quarterly", "2026-03-31")] == pytest.approx(12.4)


def test_a_reported_gross_profit_without_a_cost_line_clears_no_other_year():
    # It stood between the two years of the part, so that neither had a neighbour.
    lines = {t: (v[0], v[1], v[1]) for t, v in UNH.items()} | {COST: (UNH[COST][0], None, UNH[COST][1]),
                                                               "GrossProfit": (None, 90_000, None)}
    assert _served(lines) == {("gross_profit", "annual", "2025-12-31"): 90_000}


@pytest.mark.parametrize("depreciation", ["inside", "beside"])
def test_overhead_and_selling_that_only_together_make_up_the_total_are_two_costs(depreciation):
    lines = CLEARPOINT
    if depreciation == "beside":                    # as Trump Media lists it
        lines = {**lines, EBIT: tuple(e - d for e, d in zip(lines[EBIT], lines[DA]))}
    assert _served(lines)[("gross_profit", "annual", "2025-12-31")] == pytest.approx(7.275)
    # A cost under no name beside them: the selling line may be inside the overhead.
    assert _served({**lines, EBIT: (-5.6, -5.0)}) == {}
