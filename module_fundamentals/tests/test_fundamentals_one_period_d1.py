"""avo D1 (17 Nov 2026): one period per card, the trailing year else the fiscal year, for every rule.

Review N1: Quality used to fall back to the fiscal year whenever the trailing year left a figure undefined that the
year had, so a company that turned to a loss kept its older, profitable leverage ratio. Now the trailing year stands.
Fixtures: the G6 test's records (``test_quality_ttm_g6``).
"""
from __future__ import annotations

import copy

import pytest

from revenuechaser.module_fundamentals import pipeline, screeners
from revenuechaser.module_fundamentals.tests.test_quality_ttm_g6 import ANNUAL, QUARTERLY


def _loss_quarters():
    quarterly = copy.deepcopy(QUARTERLY)
    quarterly[1]["ytd"]["ebit"]["val"] = -300.0     # TTM EBIT 200 - 300 - 80 = -180, EBITDA -128; net debt 150
    return quarterly


def test_a_trailing_loss_with_net_debt_is_read_on_the_trailing_year_and_fails_leverage():
    q = pipeline._quality_metrics(ANNUAL, _loss_quarters())
    assert (q["quality_basis"], q["quality_period_end"]) == ("TTM", "2026-06-30")   # was FY, ratio 1.6
    assert q["net_debt_ebitda"] is None and q["net_cash"] is False
    rule = next(r for r in screeners.evaluate_quality(q)["rules"] if r["id"] == "net_debt_ebitda")
    assert rule["passed"] is False


def test_quality_reads_the_year_when_the_rule_of_40_does():
    q = pipeline._quality_metrics(ANNUAL, QUARTERLY, trailing=False)
    assert (q["quality_basis"], q["quality_period_end"]) == ("FY", "2025-12-31")
    assert q["net_debt_ebitda"] == pytest.approx(1.6)


def test_the_d1_fallback_carries_the_fiscal_years_revenue_into_the_10m_mark(monkeypatch):
    # unknown-rules plan v2, E2 (AGPU): Quality cannot read the trailing year, so the Rule of 40 falls back to the
    # fiscal year; the $10M mark (``ttm_revenue``) must read that same year, not the four-quarter sum.
    import pandas as pd

    from revenuechaser.module_fundamentals.tests.test_stale_guards_259_261 import _patch_row_inputs
    _patch_row_inputs(monkeypatch, pd.DataFrame({"Close": [1.0]}))
    monkeypatch.setattr(pipeline.sec_edgar, "get_fundamentals",
                        lambda t, no_fetch=False: ([{"x": 1}], [{"q": 1}], {}))

    def ttm(q, a):
        basis, rev = ("TTM", 10.6e6) if q else ("FY", 125284.0)
        return {"rev_growth_ttm": 0.5, "fcf_margin": 0.1, "ro40": 60.0, "ro40_basis": basis, "ttm_revenue": rev,
                "ttm_net_income": None}
    monkeypatch.setattr(pipeline, "_ttm_metrics", ttm)
    monkeypatch.setattr(pipeline, "_quality_metrics", lambda a, q=None, **_: {
        "gross_margin": None, "roic": None, "net_debt_ebitda": None, "total_equity": None, "quality_basis": "FY"})
    row = pipeline._compute_row({"ticker": "AGPU"}, None, spine={})
    assert row["metrics"]["ttm_revenue"] == 125284.0


def test_a_fiscal_year_basis_reads_that_years_revenue_even_with_four_quarters():
    annual = [{"fiscal_year": "2024", "revenue": 84812.0},
              {"fiscal_year": "2025", "revenue": 125284.0, "operating_cash_flow": 20000.0, "capex": 0.0}]
    ends = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    quarters = [{"period": e, "revenue": 2.65e6, "net_income": 1.0} for e in ends]   # sums to 10.6M
    t = pipeline._ttm_metrics(quarters, annual)
    assert t["ro40_basis"] == "FY" and t["ttm_revenue"] == 125284.0
