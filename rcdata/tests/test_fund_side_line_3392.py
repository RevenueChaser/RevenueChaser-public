"""#3392: ``Revenues`` that are only a side line of the filer give way to the revenue its report has under another tag.
#3248: a report whose table of quarters stands under the wrong year.

The figures are the filers' own (SEC companyfacts, read on 31 Dec 2026), in millions. No network.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.build.fundamentals.facts import WITH_TAX

from .test_fund_turned_lines_3354 import OWN, _served

SALES, GOODS = "SalesRevenueNet", "SalesRevenueGoodsNet"
COST, GROSS, COSTS, EBIT = "CostOfGoodsAndServicesSold", "GrossProfit", "CostsAndExpenses", "OperatingIncomeLoss"


@pytest.mark.parametrize("year, filed, lines, right", [
    # Hasbro 2015: one segment's sales; the operating income and all costs prove the other tag.
    (("2014-12-29", "2015-12-27"), "2016-02-24",
     {"Revenues": 1971.875, SALES: 4447.509, EBIT: 691.933, COSTS: 3755.576}, 4447.509),
    # Westlake 2012: the sales between its segments, below its gross profit. Its cost has a tag of its own.
    (("2012-01-01", "2012-12-31"), "2014-02-21", {"Revenues": 319.925, SALES: 3571.041, GROSS: 736.96}, 3571.041),
    # Cooper-Standard 2023, under the tag with the tax inside.
    (("2023-01-01", "2023-12-31"), "2024-02-16",
     {"Revenues": 0.0, WITH_TAX: 2815.879, GROSS: 290.776, COST: 2525.103}, 2815.879),
    # Caleres 2013: a shop's goods.
    (("2013-02-03", "2014-02-01"), "2016-03-29", {"Revenues": 132.596, GOODS: 2513.113, GROSS: 1014.288}, 2513.113),
])
def test_a_side_line_gives_way_to_the_revenue_of_the_same_report(year, filed, lines, right):
    assert _served("revenue", (*year, filed, lines)) == {year[1]: (right, False)}


def test_revenues_stay_where_the_other_tag_is_smaller_or_nothing_proves_it():
    quarter = "2025-08-03", "2025-11-01"
    # Cato's revenue is its sales and its other income; the costs and the operating loss come near the sales.
    cato = {"Revenues": 155.402, WITH_TAX: 153.739, EBIT: -8.159, COSTS: 161.754}
    assert _served("revenue", (*quarter, "2025-11-25", cato)) == {"2025-11-01": (155.402, False)}
    # Invented: a larger figure alone.
    year = "2015-01-01", "2015-12-31"
    assert _served("revenue", (*year, "2016-02-20", {"Revenues": 90.0, SALES: 100.0, GROSS: 40.0})) == {
        "2015-12-31": (90.0, False)}


def test_the_line_the_statement_proves_wins_where_two_could_be_the_revenue():
    contract, year = "RevenueFromContractWithCustomerExcludingAssessedTax", ("2023-01-01", "2023-12-31", "2024-02-20")
    # Invented: the gross profit and the cost add up to the figure without the tax, not to the one with it.
    three = {"Revenues": 100.0, contract: 900.0, WITH_TAX: 1000.0, GROSS: 150.0, COST: 750.0}
    assert _served("revenue", (*year, three)) == {"2023-12-31": (900.0, False)}
    # Invented: all costs prove the smaller one, whatever stands under the gross profit's tag.
    costs = {"Revenues": 400.0, contract: 1000.0, GROSS: 500.0, EBIT: -100.0, COSTS: 500.0}
    assert _served("revenue", (*year, costs)) == {"2023-12-31": (400.0, False)}


def test_a_table_of_quarters_a_year_off_leaves_the_quarters_alone_3248():
    """Chesapeake Utilities' 10-K for 2021 gives 2020 the quarters of 2019, and 2021 those of 2020.
    Invented: the gross profit, three times the net income, stands in these tables alone, as Jazz's of 2010. So does
    the revenue, ten times it, in the wrong table under a tag of its own, as AeroVironment's of 2017 does."""
    quarters = {2019: (28.664, 8.304, 5.621, 22.564), 2020: (28.93, 10.956, 9.261, 22.352),
                2021: (34.466, 13.813, 12.475, 22.712)}
    years = {2019: 65.153, 2020: 71.498, 2021: 83.466}
    ends = ("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30"), ("10-01", "12-31")
    filed = "05-06", "08-05", "11-05"
    reports = []
    for year, (first, second, third, _) in quarters.items():
        for (start, end), day, value in zip(ends, filed, (first, second, third)):
            reports.append((f"{year}-{start}", f"{year}-{end}", f"{year}-{day}", {OWN: value}))
        reports.append((f"{year}-01-01", f"{year}-06-30", f"{year}-08-05", {OWN: first + second}))
        reports.append((f"{year}-01-01", f"{year}-09-30", f"{year}-11-05", {OWN: first + second + third}))
        reports.append((f"{year}-01-01", f"{year}-12-31", f"{year + 1}-02-23", {OWN: years[year]}))
    table = {year: [(f"{year}-{start}", f"{year}-{end}") for start, end in ends] for year in quarters}
    for year in (2019, 2020):
        reports += [(*span, f"{year + 1}-02-23", {OWN: v, GROSS: 3 * v, "Revenues": 10 * v})
                    for span, v in zip(table[year], quarters[year])]
    for year in (2020, 2021):       # the 10-K for 2021
        reports += [(*span, "2022-02-23", {OWN: v, GROSS: 3 * v, WITH_TAX: 10 * v})
                    for span, v in zip(table[year], quarters[year - 1])]
    served = _served("net_income", *reports)
    assert [served[end][0] for year in (2020, 2021) for _, end in table[year]] == [*quarters[2020], *quarters[2021]]
    for field, times in (("gross_profit", 3), ("revenue", 10)):
        served = _served(field, *reports)
        assert [served[end][0] for _, end in table[2020]] == pytest.approx([times * v for v in quarters[2020]])
