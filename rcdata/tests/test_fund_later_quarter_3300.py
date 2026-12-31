"""#3300: a quarter that a later report gives anew, and that alone makes the four quarters the year.

The figures are the filers' own (SEC companyfacts, read on 31 Dec 2026), in millions. No network.
"""
from __future__ import annotations

from .test_fund_turned_lines_3354 import GROUP, OWN, _served

SHAREHOLDERS = "NetIncomeLossAvailableToCommonStockholdersBasic"
Q1, Q2, Q3, Q4 = (("2024-01-01", "2024-03-31"), ("2024-04-01", "2024-06-30"), ("2024-07-01", "2024-09-30"),
                  ("2024-10-01", "2024-12-31"))
YEAR = "2024-01-01", "2024-12-31"


def _company(tag: str, first: float, again: tuple, others: tuple, year: float) -> list[tuple]:
    """The first quarter as filed, the other three, the year, and the first quarter ``again``: (filed, tag, value)."""
    filed, later_tag, value = again
    return [(*Q1, "2024-05-09", {tag: first}), *((*q, day, {tag: v}) for q, day, v in zip(
        (Q2, Q3, Q4), ("2024-08-08", "2024-11-07", "2025-02-27"), others)),
        (*YEAR, "2025-02-27", {tag: year}), (*Q1, filed, {later_tag: value})]


def test_the_later_figure_that_makes_the_year_is_served():
    """Kinetik, March 2024: its 10-Q has 233.559 m under the profit, the next year's 11.55 m under the EPS line."""
    kinetik = _company(OWN, 233.559, ("2025-05-08", SHAREHOLDERS, 11.55), (37.192, 25.763, 5.509), 80.014)
    assert _served("net_income", *kinetik)["2024-03-31"] == (11.55, False)


def test_what_proves_nothing_changes_nothing():
    # Invented: a restated quarter whose year still stands as first filed.
    restated = _company(OWN, 30.0, ("2025-05-08", SHAREHOLDERS, 11.55), (20.0, 20.0, 20.0), 85.0)
    assert _served("net_income", *restated)["2024-03-31"] == (30.0, False)
    # Invented: a business sold after the year. The newest report has the smaller group, and only the old one the year.
    sold = _company("Revenues", 90.0, ("2025-05-08", "Revenues", 60.0), (90.0, 90.0, 90.0), 360.0)
    assert _served("revenue", *sold)["2024-03-31"] == (60.0, False)
    # Invented after Riley and Tengasco: the merged company's year, to September, holds the other one's last quarter.
    merged = [(*q, day, {OWN: v}) for q, day, v in zip(
        (Q1, Q2, Q3, Q4), ("2024-05-09", "2024-08-08", "2024-11-07", "2025-02-27"), (20.0, 20.0, 20.0, 30.0))]
    merged += [(*YEAR, "2025-02-27", {OWN: 71.55}), (*Q4, "2026-02-26", {SHAREHOLDERS: 11.55})]
    assert _served("net_income", *merged)[Q4[1]] == (11.55, False)
    merged.append(("2024-10-01", "2025-09-30", "2025-11-20", {OWN: 100.0}))
    assert _served("net_income", *merged)[Q4[1]] == (30.0, False)
    # Invented after Verizon, March 2015: the next year's report splits the cost, and the goods are half of it.
    split = _company("CostOfGoodsAndServicesSold", 12.0, ("2025-05-08", "CostOfGoodsSold", 5.0), (5.0, 5.0, 5.0), 20.0)
    split += _company("Revenues", 40.0, ("2025-05-08", "Revenues", 40.0), (40.0, 40.0, 40.0), 160.0)
    assert _served("cost_of_revenue", *split)["2024-03-31"] == (12.0, False)


def test_a_later_figure_that_moves_another_one_is_not_taken():
    """Invented around Kinetik's figures, as the outside read of 31 December 2026 found them."""
    again = "2025-05-08", SHAREHOLDERS, 11.55
    # June is six months less March, and the next year's report repeats the six months.
    first, _, *rest = _company(OWN, 233.559, again, (0.0, 25.763, 5.509), 80.014)
    six = [("2024-01-01", "2024-06-30", day, {OWN: 270.751}) for day in ("2024-08-08", "2025-08-08")]
    served = _served("net_income", first, *six, *rest)
    assert (served["2024-03-31"], served["2024-06-30"]) == ((233.559, False), (37.192, True))
    # The profit of the whole group is not the shareholders'.
    group = _company(GROUP, 233.559, again, (37.192, 25.763, 5.509), 80.014)
    assert _served("net_income_incl_minority", *group)["2024-03-31"] == (233.559, False)
    # The older tag's years stand on the one quarter both tags give.
    def quarters(tag: str, *years: int) -> list[tuple]:
        return [(q[0].replace("2024", str(y)), q[1].replace("2024", str(y)), f"{y + (q is Q4)}-{day}", {tag: 100.0})
                for y in years for q, day in zip((Q1, Q2, Q3, Q4), ("05-20", "08-20", "11-20", "02-20"))]

    old = quarters("SalesRevenueNet", 2015, 2016) + quarters("SalesRevenueNet", 2017)[:1]
    new = quarters("Revenues", 2017, 2018)
    new += [("2017-01-01", "2017-12-31", "2018-02-20", {"Revenues": 380.0}),
            ("2017-01-01", "2017-03-31", "2018-05-10", {"RevenueFromContractWithCustomerExcludingAssessedTax": 80.0})]
    served = _served("revenue", *old, *new)
    assert (served["2016-03-31"], served["2017-03-31"]) == ((100.0, False), (100.0, False))


def test_a_later_figure_has_to_close_the_gap():
    near_zero = _company(OWN, 500.0, ("2025-05-08", SHAREHOLDERS, 499.6), (-500.0, 500.0, -499.05), 1.0)     # invented
    assert _served("net_income", *near_zero)["2024-03-31"] == (500.0, False)


def test_a_later_figure_that_is_another_thing_is_not_taken():
    # After Permian Resources, June 2019: 19.002 m is the group's profit, 1.125 m of it the minority owners'.
    first, *rest = _company(OWN, 17.877, ("2025-05-08", GROUP, 19.002), (-8.112, -3.585, 8.474), 15.779)
    first[3].update({GROUP: 19.002, "NetIncomeLossAttributableToNoncontrollingInterest": 1.125})
    assert _served("net_income", first, *rest)["2024-03-31"] == (17.877, False)
    # After American Realty, March 2012: the next year's report has the loss without its thousands.
    unit_lost = _company(OWN, -7.477, ("2025-05-08", SHAREHOLDERS, -0.007477), (5.729, 0.638, -13.0), -6.640477)
    assert _served("net_income", *unit_lost)["2024-03-31"] == (-7.477, False)
