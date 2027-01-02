"""#3354: a line of the statement with the wrong sign is served with the one its report's other lines prove.

The figures are the filers' own (SEC companyfacts, read on 30 Dec 2026), in millions. No network.
"""
from __future__ import annotations

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

BEFORE_TAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
TAX, OWN, GROUP, EBIT = "IncomeTaxExpenseBenefit", "NetIncomeLoss", "ProfitLoss", "OperatingIncomeLoss"
PER_SHARE = "EarningsPerShareBasic"
CASH, INVESTING, FINANCING = (
    f"NetCashProvidedByUsedIn{kind}Activities" for kind in ("Operating", "Investing", "Financing"))
CHANGE, RATE = (f"{before}CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents{after}" for before, after in (
    ("", "PeriodIncreaseDecreaseIncludingExchangeRateEffect"), ("EffectOfExchangeRateOn", "")))


def _served(field: str, *reports: tuple[str, str, str, dict]) -> dict[str, tuple]:
    """``{period end: (field in millions, derived)}`` of ``(start, end, filed, {tag: value})``, one filing a day."""
    body: dict = {}
    for start, end, filed, lines in reports:
        months = round((fx.date.fromisoformat(end) - fx.date.fromisoformat(start)).days / 30.4)
        form, fp = ("10-K", "FY") if months == 12 else ("10-Q", f"Q{months // 3}")
        for tag, value in lines.items():
            unit, times = ("USD/shares", 1) if tag == PER_SHARE else ("USD", 1e6)
            body.setdefault(tag, {"units": {unit: []}})["units"][unit].append(fx._fact(
                value * times, end, "0000000001-26-" + filed[2:].replace("-", ""), filed, form, fp, int(end[:4]),
                start))
    rows, _company, _counts = facts.fact_rows({"cik": 1, "entityName": "X", "facts": {"us-gaap": body}}, "1")
    return {str(r["period_end"]): (round(r["value"] / 1e6, 3), r["derived"]) for r in rows
            if r["field"] == field and r["period_type"] != "ytd"}


def test_the_report_whose_other_lines_agree_is_served():
    # GoodRx's 10-K for 2021 has the loss as a profit under one tag, its next one does not.
    year = "2021-01-01", "2021-12-31"
    nine = ("2021-01-01", "2021-09-30", "2021-11-12", {GROUP: 14.66, OWN: 14.66})
    first = (*year, "2022-03-01", {GROUP: 25.254, OWN: -25.254})
    next_one = (*year, "2023-03-01", {GROUP: -25.254, OWN: -25.254})
    assert _served("net_income_incl_minority", nine, first, next_one) == {"2021-12-31": (-39.914, True)}
    # The other way round, Imunon's 2024: the later report lost the minus of the loss before tax.
    year = "2024-01-01", "2024-12-31"
    late = _served("pretax_income", (*year, "2025-02-27", {BEFORE_TAX: -18.62, OWN: -18.62}),
                   (*year, "2026-03-31", {BEFORE_TAX: 18.6, OWN: -18.62}))
    assert late == {"2024-12-31": (-18.62, False)}


def test_a_line_that_every_report_gives_with_the_wrong_sign_is_turned_and_derived():
    # Crown Castle, March 2020: a tax of 5 paid, filed as one it got back.
    crown = ("2020-01-01", "2020-03-31", "2020-05-01", {BEFORE_TAX: 190.0, TAX: -5.0, OWN: 185.0})
    assert _served("income_tax_expense", crown) == {"2020-03-31": (5.0, True)}
    got_back = ("2020-01-01", "2020-03-31", "2020-05-01", {BEFORE_TAX: 190.0, TAX: -5.0, OWN: 195.0})
    assert _served("income_tax_expense", got_back) == {"2020-03-31": (-5.0, False)}


def test_the_operating_cash_flow_is_what_the_change_in_cash_leaves():
    # Reinsurance Group of America, 2023. Without the exchange rates the half year is 1.5 % off and proven by nothing.
    march = ("2023-01-01", "2023-03-31", "2023-05-05",
             {CASH: -1574.0, INVESTING: -1705.0, FINANCING: 497.0, CHANGE: 367.0, RATE: 1.0})
    june = ("2023-01-01", "2023-06-30", "2023-08-04",
            {CASH: -1818.0, INVESTING: -2488.0, FINANCING: 368.0, CHANGE: -329.0, RATE: -27.0})
    assert _served("operating_cash_flow", march, june) == {"2023-03-31": (1574.0, True), "2023-06-30": (244.0, True)}


def test_the_companys_own_profit_is_never_turned_by_the_lines_beside_it():
    # Quantum Computing, 2025: the loss before tax is the turned line, not the net loss.
    year = "2025-01-01", "2025-12-31", "2026-03-01"
    assert _served("net_income", (*year, {BEFORE_TAX: 45.933, OWN: -45.933})) == {"2025-12-31": (-45.933, False)}
    # Newegg, 2020: its own profit lost the sign, the group's agrees with the operating income.
    newegg = "2020-01-01", "2020-12-31", "2022-04-28"
    assert _served("net_income_incl_minority", (*newegg, {OWN: -30.426, GROUP: 30.426, EBIT: 23.39})) == {
        "2020-12-31": (30.426, False)}
    # BriaCell, 2025: the minority owners' part makes 1 % of difference, the loss before tax is the turned one.
    assert _served("net_income_incl_minority", (*year, {OWN: -26.312, GROUP: -26.556, BEFORE_TAX: 26.556})) == {
        "2025-12-31": (-26.556, False)}


def test_a_statement_with_negative_expenses_proves_nothing():
    # Tenax, March 2020: the whole first statement is turned; the later reports have the loss right.
    quarter = "2020-01-01", "2020-03-31"
    turned = (*quarter, "2020-05-15", {OWN: 2.655, GROUP: 2.655, EBIT: 2.665, "OperatingExpenses": -2.665,
                                       PER_SHARE: -0.38})
    assert _served("net_income", turned, (*quarter, "2021-05-17", {OWN: -2.655})) == {"2020-03-31": (-2.655, False)}


def test_expenses_without_a_revenue_are_the_operating_loss_only_to_the_dollar():
    year = "2012-01-01", "2012-12-31", "2013-02-26"
    # Alexander's tags no revenue here, and its expenses are nearly as large as its operating income.
    assert _served("ebit", (*year, {EBIT: 95.58, "OperatingExpenses": 95.732})) == {"2012-12-31": (95.58, False)}
    assert _served("ebit", (*year, {EBIT: 16.056, "OperatingExpenses": 16.056})) == {"2012-12-31": (-16.056, True)}


def test_a_funds_signs_and_a_profit_as_large_as_the_expenses_are_left_alone():
    # BlackRock Private Credit Fund, 2024: its expenses also stand under the tag of the operating income.
    year = "2024-01-01", "2024-12-31", "2026-03-02"
    fund = {EBIT: 30.884, "OperatingExpenses": 30.884, OWN: 45.354,
            "InvestmentCompanyInvestmentIncomeLossPerShare": 1e-6}
    assert _served("ebit", (*year, fund)) == {"2024-12-31": (30.884, False)}
    # Fidus, September 2024: a profit of 16.477 beside expenses of 16.467, by chance.
    assert _served("net_income_incl_minority", (*year, {GROUP: 16.477, "OperatingExpenses": 16.467})) == {
        "2024-12-31": (16.477, False)}


def test_income_of_associates_and_sold_businesses_defends_a_sign_and_turns_none():
    associates, sold = "IncomeLossFromEquityMethodInvestments", "IncomeLossFromDiscontinuedOperationsNetOfTax"
    quarter = "2025-07-01", "2025-09-30", "2025-11-05"
    # Green Plains, September 2025: 11.043 before tax and associates, 0.814 of associates, a tax of 0.883.
    before = BEFORE_TAX.replace("ExtraordinaryItemsNoncontrollingInterest",
                                "MinorityInterestAndIncomeLossFromEquityMethodInvestments")
    plains = {before: 11.043, associates: 0.814, TAX: 0.883, GROUP: 10.974, OWN: 11.926}
    assert _served("income_tax_expense", (*quarter, plains)) == {"2025-09-30": (0.883, False)}
    # Invented: with the associates' loss the tax would be -5, but nothing says that it is not in the profit before tax.
    other = {BEFORE_TAX: 190.0, associates: -7.0, TAX: 5.0, OWN: 188.0}
    assert _served("income_tax_expense", (*quarter, other)) == {"2025-09-30": (5.0, False)}
    # Invented: a profit before tax, and a net loss from the business sold, under two tags.
    seller = {EBIT: 150.0, BEFORE_TAX: 100.0, TAX: 20.0, sold: -200.0, OWN: -120.0, GROUP: -120.0}
    assert _served("pretax_income", (*quarter, seller)) == {"2025-09-30": (100.0, False)}


def test_income_of_associates_decides_between_two_reports():
    # IMAX's September quarter of 2016: the next year's 10-Q gives the tax of 2.551 as one it got back.
    lines = {BEFORE_TAX: 7.625, "IncomeLossFromEquityMethodInvestments": -0.69, OWN: 2.525, GROUP: 4.384}
    quarter = "2016-07-01", "2016-09-30"
    assert _served("income_tax_expense", (*quarter, "2016-10-20", {**lines, TAX: 2.551}),
                   (*quarter, "2017-10-26", {**lines, TAX: -2.551})) == {"2016-09-30": (2.551, False)}
    # Kimco's tax of 2016 as one it paid: its gains on sales are a line of their own, and the rest comes near by chance.
    kimco = {BEFORE_TAX: 37.026, "IncomeLossFromEquityMethodInvestments": 190.155, OWN: 300.577, GROUP: 305.452}
    assert _served("income_tax_expense", (*quarter, "2016-10-28", {**kimco, TAX: -73.292}),
                   (*quarter, "2017-10-27", {**kimco, TAX: 73.292})) == {"2016-09-30": (73.292, False)}


def test_a_small_difference_of_large_figures_proves_no_sign():
    # APi Group, March 2023: the exchange rates stand under a third tag. Pfizer, June 2023: 4 is left of 24,403.
    rate = RATE + "IncludingDisposalGroupAndDiscontinuedOperations"
    api = ("2023-01-01", "2023-03-31", "2023-05-04",
           {CASH: -1.0, INVESTING: -27.0, FINANCING: -216.0, CHANGE: -242.0, rate: 2.0})
    assert _served("operating_cash_flow", api) == {"2023-03-31": (-1.0, False)}
    larger = (*api[:3], {CASH: -10.0, INVESTING: -27.0, FINANCING: -216.0, CHANGE: -231.0, rate: 2.0})
    assert _served("operating_cash_flow", larger) == {"2023-03-31": (10.0, True)}
    pfizer = ("2023-01-01", "2023-03-31", "2023-05-09",
              {CASH: 4.0, INVESTING: -22170.0, FINANCING: 24403.0, CHANGE: 2229.0, RATE: -7.0})
    assert _served("operating_cash_flow", pfizer) == {"2023-03-31": (4.0, False)}
    # Transocean, March 2024: a loss on disposals stands between the costs and the operating loss.
    transocean = ("2024-01-01", "2024-03-31", "2024-04-30",
                  {"RevenueFromContractWithCustomerExcludingAssessedTax": 763.0, "CostsAndExpenses": 760.0, EBIT: -3.0})
    assert _served("ebit", transocean) == {"2024-03-31": (-3.0, False)}


def test_two_reports_are_not_decided_by_chance():
    """Invented, as the outside read of 31 December 2026 found them: the later report is the right one."""
    associates, sold = "IncomeLossFromEquityMethodInvestments", "IncomeLossFromDiscontinuedOperationsNetOfTax"
    year = "2023-01-01", "2023-12-31"

    def later(field: str, tag: str, value: float, lines: dict) -> tuple:
        return _served(field, (*year, "2024-02-20", {**lines, tag: -value}),
                       (*year, "2025-02-20", {**lines, tag: value}))["2023-12-31"]

    # Round millions: a small sum hits by itself.
    assert later("income_tax_expense", TAX, 2.0, {BEFORE_TAX: 10.0, associates: -5.0, OWN: 7.0}) == (2.0, False)
    # The profit of what goes on holds nothing of the business sold.
    parts = {BEFORE_TAX: 100.1, associates: 5.0, sold: -45.045, OWN: 30.03,
             "IncomeLossFromContinuingOperations": 75.075}
    assert later("income_tax_expense", TAX, 20.02, parts) == (20.02, False)
    # One profit line, with and without the associates, does not outvote the operating income.
    parts = {EBIT: 150.0, OWN: -99.8, TAX: 0.1, associates: 0.4}
    assert later("pretax_income", BEFORE_TAX, 100.1, parts) == (100.1, False)


def test_the_goods_alone_are_the_revenue_only_where_nothing_larger_is():
    year = "2015-01-01", "2015-12-31", "2016-02-20"
    # Invented: services stand beside the goods, a restructuring outside the costs.
    lines = {"Revenues": 1000.0, "SalesRevenueGoodsNet": 700.0, "CostsAndExpenses": 800.0, EBIT: 100.0}
    assert _served("ebit", (*year, lines)) == {"2015-12-31": (100.0, False)}
    lines = {"Revenues": 90.0, "SalesRevenueGoodsNet": 1000.0, "CostsAndExpenses": 950.0, EBIT: -50.0}
    assert _served("ebit", (*year, lines)) == {"2015-12-31": (50.0, True)}


def test_the_exchange_rate_with_sold_businesses_counts_only_alone():
    rate = RATE + "IncludingDisposalGroupAndDiscontinuedOperations"
    lines = {CASH: 20.0, INVESTING: -100.0, FINANCING: 50.0, CHANGE: -65.0, RATE: -5.0, rate: 5.0}      # invented
    assert _served("operating_cash_flow", ("2023-01-01", "2023-03-31", "2023-05-04", lines)) == {
        "2023-03-31": (20.0, False)}


def test_a_loss_per_share_says_which_of_the_two_profits_lost_its_minus():
    # Seabridge Gold's 40-F for 2024 (in CAD): the owners' loss is filed as a profit, the group's is right.
    year = ("2024-01-01", "2024-12-31", "2025-03-28", {OWN: 31.2, GROUP: -31.247, PER_SHARE: -0.35})
    assert _served("net_income_incl_minority", year) == {"2024-12-31": (-31.247, False)}
    assert _served("net_income", year) == {"2024-12-31": (-31.2, True)}
    # Without a figure per share nothing says which one is wrong, and both are left as filed.
    bare = (*year[:3], {OWN: 31.2, GROUP: -31.247})
    assert _served("net_income", bare) == {"2024-12-31": (31.2, False)}
    assert _served("net_income_incl_minority", bare) == {"2024-12-31": (-31.247, False)}


def test_a_profit_per_share_turns_the_groups_loss_beside_the_owners_profit():
    # Advanced Oxygen Technologies, the year to June 2022: the group's profit is filed as a loss.
    year = ("2021-07-01", "2022-06-30", "2022-09-28", {OWN: 0.056992, GROUP: -0.056992, PER_SHARE: 0.02})
    assert _served("net_income_incl_minority", year) == {"2022-06-30": (0.057, True)}


def test_a_profit_filed_with_both_signs_has_the_sign_of_the_figure_per_share():
    # Frontier Nuclear, the year to June 2024 (in CAD): the next report puts the group's loss right, not the owners'.
    year = "2023-07-01", "2024-06-30"
    reports = ((*year, "2024-10-30", {OWN: 6.851, GROUP: 6.851, PER_SHARE: -0.34}),
               (*year, "2025-10-31", {GROUP: -6.851}))
    assert _served("net_income_incl_minority", *reports) == {"2024-06-30": (-6.851, False)}
    assert _served("net_income", *reports) == {"2024-06-30": (-6.851, True)}


def test_a_profit_per_share_turns_no_loss():
    # Oramed, November 2015: the loss before tax and the one per share lost their minus, the net loss did not.
    quarter = ("2015-09-01", "2015-11-30", "2016-01-13", {OWN: -2.39, BEFORE_TAX: 2.39, PER_SHARE: 0.2})
    assert _served("net_income", quarter) == {"2015-11-30": (-2.39, False)}


def test_the_profit_before_tax_decides_the_groups_profit_whatever_the_figure_per_share_says():
    # Meridian, the year to October 2022: 0.463 before tax less 0.419 of tax is a profit, the owners have a loss.
    year = "2021-11-01", "2022-10-31"
    lines = {BEFORE_TAX: 0.463077, TAX: 0.419049, PER_SHARE: -0.01}
    assert _served("net_income_incl_minority", (*year, "2023-01-30", {**lines, GROUP: 0.044028, OWN: -0.250038}),
                   (*year, "2024-01-17", {**lines, GROUP: -0.044028, OWN: 0.044028})) == {"2022-10-31": (0.044, False)}


def test_a_gain_among_the_costs_does_not_silence_a_report_with_a_profit_per_share():
    # Riot, March 2024: the next year's report gives the group's profit as a loss, below costs of -124.6 m.
    quarter = "2024-01-01", "2024-03-31"
    lines = {"CostsAndExpenses": -124.646, OWN: 211.777, PER_SHARE: 0.82}
    assert _served("net_income_incl_minority", (*quarter, "2024-05-01", {**lines, GROUP: 211.777}),
                   (*quarter, "2025-05-01", {**lines, GROUP: -211.755})) == {"2024-03-31": (211.777, False)}


def test_a_profit_beside_the_same_loss_goes_where_the_figure_per_share_is_a_loss():
    # Fury Gold, 2022 (in CAD): the newest report has the group's, the owners' and the before-tax loss as profits.
    year = "2022-01-01", "2022-12-31"
    reports = ((*year, "2024-05-07", {BEFORE_TAX: -24.721, TAX: 0.187, GROUP: -24.908, PER_SHARE: -0.18}),
               (*year, "2025-04-01", {BEFORE_TAX: 24.721, TAX: -0.187, GROUP: 24.908, OWN: 24.908, PER_SHARE: -0.18}))
    assert _served("net_income_incl_minority", *reports) == {"2022-12-31": (-24.908, False)}
    assert _served("net_income", *reports) == {"2022-12-31": (-24.908, True)}


def test_the_spans_of_a_year_are_turned_together():
    # Tenax, 2017: the first half has both signs, the nine months only the wrong one; each quarter is a difference.
    start, costs = "2017-01-01", "OperatingExpenses"
    assert _served("net_income_incl_minority",
                   (start, "2017-03-31", "2018-05-15", {GROUP: 3.276, OWN: -3.276, PER_SHARE: -2.33}),
                   (start, "2017-06-30", "2017-08-09", {GROUP: -6.262, costs: -6.513, PER_SHARE: -0.22}),
                   (start, "2017-06-30", "2018-08-14", {GROUP: 6.262, costs: -6.513, PER_SHARE: -4.44}),
                   (start, "2017-09-30", "2018-11-14", {GROUP: 7.496, costs: -7.824, PER_SHARE: -5.32})) == {
        "2017-03-31": (-3.276, True), "2017-06-30": (-2.986, True), "2017-09-30": (-1.234, True)}


def test_a_small_tax_gets_its_sign_from_its_own_lines_or_from_the_spans_that_make_it_up():
    # #3400. IMAX, March 2017: -0.518 less 0.114, less 0.255 of its associates, is -0.887.
    quarter, lines = ("2017-01-01", "2017-03-31"), {BEFORE_TAX: -0.518, "IncomeLossFromEquityMethodInvestments": -0.255, GROUP: -0.887}
    imax = [(*quarter, filed, {**lines, TAX: tax}) for filed, tax in (("2017-04-20", 0.114), ("2018-05-01", -0.114))]
    assert _served("income_tax_expense", *imax) == {"2017-03-31": (0.114, False)}

    # Hexcel, 2021: two digits prove nothing by a sum of other lines, and the newest report has -1.6 for the nine months. The
    # half year and the third quarter say 1.6, so the fourth quarter (read after the year of the same day) is 4.3, not 7.5.
    def hexcel(third):
        spans = (("2021-01-01", "2021-03-31", "2021-04-19", -7.5, -14.0), ("2021-01-01", "2021-06-30", "2021-07-26", -3.5, -11.8),
                 ("2021-07-01", "2021-09-30", "2021-10-18", third, 9.0), ("2021-01-01", "2021-09-30", "2021-10-18", 1.6, -2.8),
                 ("2021-01-01", "2021-09-30", "2022-10-24", -1.6, -2.8), ("2021-01-01", "2021-12-31", "2022-02-09", 5.9, 16.1),
                 ("2021-01-01", "2021-12-31", "2023-02-08", 5.9, 16.1))
        return _served("income_tax_expense", *((start, end, filed, {TAX: tax, OWN: profit})
                                               for start, end, filed, tax, profit in spans))["2021-12-31"]
    assert hexcel(5.1) == (4.3, True)
    assert hexcel(4.0) == (7.5, True)       # the spans prove neither sign
