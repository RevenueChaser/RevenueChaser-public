"""#3300: a quarter that a later report gives anew, and that alone makes the four quarters the year.

The figures are the filers' own (SEC companyfacts, read on 31 Dec 2026), in millions. No network.
"""
from __future__ import annotations

from .test_fund_turned_lines_3354 import OWN, _served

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
    # Invented: the year of the company that merged in ends in June and holds the same quarter.
    merged = _company(OWN, 30.0, ("2025-05-08", SHAREHOLDERS, 11.55), (20.0, 20.0, 20.0), 71.55)
    merged.append(("2023-07-01", "2024-06-30", "2024-08-20", {OWN: 100.0}))
    assert _served("net_income", *merged)["2024-03-31"] == (30.0, False)
    # Invented after Verizon, March 2015: the next year's report splits the cost, and the goods are half of it.
    split = _company("CostOfGoodsAndServicesSold", 12.0, ("2025-05-08", "CostOfGoodsSold", 5.0), (5.0, 5.0, 5.0), 20.0)
    assert _served("cost_of_revenue", *split)["2024-03-31"] == (12.0, False)
