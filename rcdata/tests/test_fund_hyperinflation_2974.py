"""#2974: a report under hyperinflation accounting goes to USD at the rate of its own last day, its restated years do
not. The company is invented: its prices double in 2022 and rise to three times in 2023, and the peso falls.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.build.fundamentals import facts, fx_rates

from . import fund_fixture as fx

SHEET = {"Assets": 5_000, "Liabilities": 3_000, "Equity": 2_000, "CurrentAssets": 1_000, "Inventories": 400,
         "CashAndCashEquivalents": 200}
PROFIT = "ProfitLossAttributableToOwnersOfParent"
RATES = {2021: (0.012, 0.010), 2022: (0.010, 0.008), 2023: (0.008, 0.007)}      # USD per peso, 1 Jan and 31 Dec


def _report(year: int, years: dict[int, dict], filed: str | None = None, accn: str | None = None) -> list[tuple]:
    """``(tag, fact)`` of the report of ``year``: ``years`` is ``{year: {tag: value}}``."""
    out = []
    for y, values in years.items():
        for tag, value in values.items():
            start = None if tag in SHEET else f"{y}-01-01"
            out.append((tag, fx._fact(value, f"{y}-12-31", accn or f"K{year}", filed or f"{year + 1}-04-20", "20-F", "FY",
                                      year, start)))
    return out


def _times(k: float, values: dict) -> dict:
    return {tag: value * k for tag, value in values.items()}


Y21, Y22, Y23 = ({**SHEET, "Revenue": revenue, PROFIT: profit}
                 for revenue, profit in ((1_000, 100), (3_000, 300), (10_000, 1_000)))
R21, R22 = _report(2021, {2021: Y21}), _report(2022, {2021: _times(2, Y21), 2022: Y22})
R23 = _report(2023, {2022: _times(3, Y22), 2023: Y23})


def _usd(*reports: list[tuple], shift: int = 0) -> dict[tuple, float]:
    """``{(field, year): USD}`` of the yearly rows; ``shift`` moves the rates by whole years."""
    tags: dict[str, list] = {}
    for tag, fact in (pair for report in reports for pair in report):
        tags.setdefault(tag, []).append(fact)
    body = {"cik": 2, "entityName": "Peso SA", "facts": {"ifrs-full": {t: {"units": {"ARS": f}} for t, f in tags.items()}}}
    rates = fx_rates.index_rates([("ARS", f"{y + shift}-{day}", rate) for y, pair in RATES.items()
                                  for day, rate in zip(("01-01", "12-31"), pair)])
    return {(r["field"], r["period_end"].year): r["value"] for r in facts.fact_rows(body, "2", rates)[0]
            if r["period_type"] == "annual"}


def test_each_year_comes_from_its_own_report_at_the_rate_of_its_last_day():
    # One balance of a day after the year's end (a dividend declared) does not make that day the report's own.
    after = [("Equity", fx._fact(5, "2023-01-15", "K2022", "2023-04-20", "20-F", "FY", 2022))]
    got = _usd(R21, R22 + after, R23)
    assert [got["revenue", y] for y in (2021, 2022, 2023)] == pytest.approx([10, 24, 70])
    assert [got["total_assets", y] for y in (2021, 2022, 2023)] == pytest.approx([50, 40, 35])


def test_a_company_that_does_not_restate_keeps_the_rates_of_the_year():
    # YPF: pesos, but no restated year. Two corrected lines of the sheet are no price step.
    fixed = {**Y21, "Inventories": 800, "CurrentAssets": 2_000}
    got = _usd(R21, _report(2022, {2021: fixed, 2022: Y22}))
    assert [got["revenue", y] for y in (2021, 2022)] == pytest.approx([11, 27])


def test_a_year_before_the_rule_began_keeps_its_own_rates():
    # Argentina: from July 2018. The report of 2017 is in the money of 2017; the next one's 2017 is not read.
    old, new = _report(2017, {2017: Y21}), _report(2018, {2017: _times(2, Y21), 2018: Y22})
    got = _usd(old, new, shift=-4)
    assert [got["revenue", y] for y in (2017, 2018)] == pytest.approx([11, 24])


def test_a_figure_only_a_later_report_gives_is_taken_in_the_money_of_its_year():
    # Cresud tagged the owners' profit of 2022 in its report of 2024 only.
    own = _report(2022, {2021: _times(2, Y21), 2022: {t: v for t, v in Y22.items() if t != PROFIT}})
    assert _usd(R21, own, R23)["net_income", 2022] == pytest.approx(300 * 0.008)


def test_a_figure_a_later_report_gives_a_thousandfold_is_the_later_ones():
    # Transportadora de Gas del Sur typed its profit of 2019 in thousands.
    own = _report(2022, {2021: _times(2, Y21), 2022: {**Y22, PROFIT: 0.3}})
    assert _usd(R21, own, R23)["net_income", 2022] == pytest.approx(300 * 0.008)


def test_a_report_that_gives_its_own_year_again_in_later_money_changes_nothing():
    # Telecom Argentina's 6-K of February 2026: the year 2024 in the money of September 2025.
    again = _report(2022, {2021: _times(2.4, Y21), 2022: _times(1.2, Y22)}, filed="2023-11-20", accn="A6K")
    got = _usd(R21, R22, again)
    assert got["revenue", 2022] == pytest.approx(24) and got["total_assets", 2022] == pytest.approx(40)


def test_an_amendment_of_a_few_lines_does_not_replace_the_years_own_figure():
    # Nothing in it tells the money it is in; its year before is restated.
    lines = _report(2022, {2021: {"Revenue": 2_000}, 2022: {"Revenue": 3_000}}, filed="2023-06-01", accn="A2022")
    got = _usd(R21, R22, lines)
    assert [got["revenue", y] for y in (2021, 2022)] == pytest.approx([10, 24])


def test_an_amendment_of_a_few_lines_gives_no_year_before_its_own():
    # The report of 2022 is missing, and the 20-F/A of 2023 has 2022's revenue in the money of 2023.
    lines = _report(2023, {2022: {"Revenue": 9_000}, 2023: {"Revenue": 10_000}}, filed="2024-06-01", accn="A2023")
    again = _report(2023, {2022: _times(3.6, Y22), 2023: _times(1.2, Y23)}, filed="2024-11-20", accn="A6K")
    got = _usd(R21, R23, again, lines)
    assert ("revenue", 2022) not in got and got["revenue", 2023] == pytest.approx(70)


def test_a_whole_amendment_in_the_money_of_its_year_corrects_it():
    amended = _report(2022, {2021: _times(2, Y21), 2022: {**Y22, "Revenue": 3_100}}, filed="2023-06-01", accn="A2022")
    assert _usd(R21, R22, amended)["revenue", 2022] == pytest.approx(24.8)


def test_after_a_missing_report_the_money_is_told_from_the_next_one_on():
    # No report of 2022: that of 2023 shares no day with the one of 2021, and the next gives 2023 again in later money.
    again = _report(2023, {2022: _times(3.6, Y22), 2023: _times(1.2, Y23)}, filed="2024-11-20", accn="A6K")
    got = _usd(R21, R23, again)
    assert [got["revenue", y] for y in (2021, 2023)] == pytest.approx([10, 70])
    # The same for a year the report of 2021 left out: the two price levels do not compare.
    own = _report(2021, {2021: {t: v for t, v in Y21.items() if t != PROFIT}})
    late = [(PROFIT, fx._fact(600, "2021-12-31", "K2023", "2024-04-20", "20-F", "FY", 2023, "2021-01-01"))]
    assert ("net_income", 2021) not in _usd(own, R23 + late, again)
    assert ("revenue", 2022) not in got         # only in the money of 2023, and nothing says how far that is from 2022's
