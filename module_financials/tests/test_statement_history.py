"""The stored statements as charts (#3543): what ``statement_history`` cuts from the fundamentals layer's records."""
from __future__ import annotations

import pytest

from revenuechaser.core import fundamentals_layer
from revenuechaser.module_financials import statement_history
from revenuechaser.module_financials.tests import financials_rows


def _view(monkeypatch, annual=(), quarterly=(), view="annual") -> dict | None:
    monkeypatch.setattr(fundamentals_layer, "records", lambda t: (list(annual), list(quarterly), {}))
    return statement_history.history("ANY")[view]


def _year(fy: int, end: str | None = None, **figures) -> dict:
    return {"fiscal_year": str(fy), "period_ends": {"revenue": end or f"{fy}-12-31"}, **figures}


def _line(view: dict, name: str) -> list:
    return next(s["values"] for c in view["charts"] for s in c["series"] if s["name"] == name)


def test_every_line_is_the_stored_figure_and_every_margin_its_share_of_revenue(monkeypatch):
    years = [_year(2024, revenue=200.0, gross_profit=120.0, ebit=50.0, net_income=30.0, operating_cash_flow=60.0, capex=25.0, share_repurchases=10.0),
             _year(2025, revenue=250.0, gross_profit=160.0, ebit=70.0, net_income=-5.0, operating_cash_flow=80.0, capex=20.0, share_repurchases=0.0)]
    got = _view(monkeypatch, years)
    assert got["labels"] == ["FY2024", "FY2025"] and [c["key"] for c in got["charts"]] == ["income", "margins", "cash", "spent"]
    assert {name: _line(got, name) for name in ("Revenue", "Net income", "Gross margin", "Operating margin", "Net margin", "Operating cash flow",
                                                "Free cash flow", "Capital spending", "Share buybacks")} == {
        "Revenue": [200.0, 250.0], "Net income": [30.0, -5.0], "Gross margin": [60.0, 64.0], "Operating margin": [25.0, 28.0], "Net margin": [15.0, -2.0],
        "Operating cash flow": [60.0, 80.0], "Free cash flow": [35.0, 60.0], "Capital spending": [25.0, 20.0], "Share buybacks": [10.0, 0.0]}
    assert got["notes"] == [] and got["lead"] == "FY2025: revenue $250, up 25.0% on the year before; net loss $5."


def test_the_bridge_walks_from_revenue_to_net_income_and_adds_up(monkeypatch):
    got = _view(monkeypatch, [_year(2025, revenue=200.0, gross_profit=120.0, ebit=-40.0, net_income=-50.0)])["bridge"]
    assert [(r["label"], r["text"], r["share"], r["whole"]) for r in got["rows"]] == [
        ("Revenue", "$200", "100.0%", True), ("Cost of revenue", "-$80", "-40.0%", False), ("Gross profit", "$120", "60.0%", True),
        ("Operating expenses", "-$160", "-80.0%", False), ("Operating income", "-$40", "-20.0%", True),
        ("Interest, tax and other", "-$10", "-5.0%", False), ("Net income", "-$50", "-25.0%", True)]
    assert got["zero"] == 0.2                                       # the scale runs from -50 to 200
    steps = [r for r in got["rows"] if not r["whole"]]
    assert [s["to"] for s in steps] == [s["to"] for s in got["rows"][2::2]] and steps[0]["from"] == 1.0
    assert all(r["from"] == 0.2 for r in got["rows"] if r["whole"])


@pytest.mark.parametrize("figures, between", [
    ({"revenue": 9.0, "ebit": 4.0, "net_income": 3.0}, ["All operating costs", "Interest, tax and other"]),
    ({"revenue": 9.0, "gross_profit": 6.0, "net_income": 3.0}, ["Cost of revenue", "All other costs"]),
    ({"revenue": 9.0, "net_income": 3.0}, ["All costs"])])
def test_a_line_that_is_not_stored_is_skipped_in_the_bridge_and_what_lies_between_is_named_for_it(monkeypatch, figures, between):
    got = _view(monkeypatch, [_year(2025, **figures)])
    assert [r["label"] for r in got["bridge"]["rows"] if not r["whole"]] == between


def test_no_bridge_without_a_net_income_or_a_positive_revenue(monkeypatch):
    assert _view(monkeypatch, [_year(2025, revenue=9.0)])["bridge"] is None
    assert _view(monkeypatch, [_year(2025, revenue=0.0, net_income=-3.0)])["bridge"] is None


def test_a_missing_figure_is_a_gap_and_a_line_no_year_has_is_left_out_and_named(monkeypatch):
    got = _view(monkeypatch, [_year(2024, revenue=10.0, net_income=1.0, operating_cash_flow=3.0), _year(2025, revenue=12.0, operating_cash_flow=4.0, capex=1.0)])
    assert _line(got, "Net income") == [1.0, None] and _line(got, "Free cash flow") == [None, 3.0]
    assert got["notes"] == ["Not in the stored filings: gross margin, operating margin, share buybacks."]
    assert got["bridge"]["title"] == "From revenue to net income, FY2024"       # the newest year with both


def test_a_missing_year_keeps_its_place_and_a_year_of_52_weeks_is_none(monkeypatch):
    got = _view(monkeypatch, [_year(2022, revenue=1.0), _year(2024, revenue=3.0), _year(2025, revenue=4.0)])
    assert got["labels"] == ["FY2022", "—", "FY2024", "FY2025"] and _line(got, "Revenue") == [1.0, None, 3.0, 4.0]
    odd = _view(monkeypatch, [_year(2024, "2024-12-28", revenue=1.0), _year(2026, "2026-01-03", revenue=2.0)])
    assert odd["labels"] == ["FY2024", "FY2026"]


def test_growth_over_a_missing_year_is_not_said(monkeypatch):
    assert _view(monkeypatch, [_year(2023, revenue=1.0), _year(2025, revenue=4.0)])["lead"] == "FY2025: revenue $4."


def test_the_axis_ends_on_the_newest_year_with_a_revenue(monkeypatch):
    assert _view(monkeypatch, [_year(2024, revenue=1.0), _year(2025, net_income=2.0)])["labels"] == ["FY2024"]


def test_a_quarter_is_named_by_its_month_a_missing_one_is_a_gap_and_an_early_one_is_said(monkeypatch):
    quarters = [{"period": d, "revenue": v} for d, v in (("2025-03-29", 10.0), ("2025-06-28", 11.0), ("2025-12-27", 13.0), ("2026-03-28", 12.0))]
    quarters += [{"period": "2026-04-30", "cash": 4.0}, {"period": "2026-06-27", "revenue": 9.9, "preliminary": ["revenue"]}]
    got = _view(monkeypatch, quarterly=quarters, view="quarterly")
    assert got["labels"] == ["Mar 2025", "Jun 2025", "—", "Dec 2025", "Mar 2026", "Jun 2026"]
    assert got["lead"] == "Jun 2026: revenue $10, down 10.0% on the same quarter a year before."
    assert got["notes"][0] == "Jun 2026: from the earnings release, ahead of the 10-Q."


def test_a_bank_has_its_own_top_line_and_says_so(monkeypatch):
    years = [_year(2025, revenue_net_of_interest_expense=50.0, net_income=10.0)]
    got = _view(monkeypatch, years)
    assert _line(got, "Revenue") == [50.0] and _line(got, "Net margin") == [20.0]
    assert got["notes"][0] == "Revenue is the bank's own line: revenue net of interest expense."
    both = _view(monkeypatch, [{**years[0], "revenue": 70.0}])
    assert _line(both, "Revenue") == [70.0] and "bank" not in " ".join(both["notes"])


def test_a_company_without_statements_has_no_charts(monkeypatch):
    assert _view(monkeypatch) is None and _view(monkeypatch, view="quarterly") is None
    assert _view(monkeypatch, [_year(2025, total_assets=5.0)]) is None


def test_the_invented_companies_have_what_their_notes_say():
    annual, quarterly = financials_rows._stored("NORD")
    assert len(annual) == 5 and "2025-06-30" not in {q["period"] for q in quarterly} and quarterly[-1]["preliminary"]
