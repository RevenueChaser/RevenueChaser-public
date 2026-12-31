"""#3365: a filer without a capex or an operating cash flow line reads growth, its EBITDA margin and Quality on the
trailing year. NextEra (June 2026) stood on 2025 against 2024 although its quarters were all there."""
from __future__ import annotations

import copy

import pandas as pd
import pytest

from revenuechaser.module_fundamentals import pipeline, screeners
from revenuechaser.module_fundamentals.tests.test_quality_ttm_g6 import ANNUAL, QUARTERLY, _quarter
from revenuechaser.module_fundamentals.tests.test_stale_guards_259_261 import _patch_row_inputs

ORDER = [*QUARTERLY, _quarter("2024-06-30", {"revenue": 430.0}, {}, "2024-01-01")]


def test_growth_and_the_ebitda_margin_move_to_the_trailing_year_together():
    t = pipeline._ttm_metrics(ORDER, ANNUAL)
    assert t["ro40_basis"] == "TTM EBITDA" and t["ro40_ttm_why"] is None
    # Revenue 1000 + 550 - 450 = 1100 against 900 + 450 - 430 = 920; EBIT 240 and depreciation 52.
    assert t["rev_growth_ttm"] == pytest.approx(1100 / 920 - 1)
    assert t["fcf_margin"] == pytest.approx(292 / 1100)
    assert t["ro40"] == pytest.approx((1100 / 920 - 1 + 292 / 1100) * 100)
    assert screeners.evaluate_rule_of_40(t)["rules"][0]["passed"] is None      # shown, never decides


def test_without_depreciation_in_the_year_the_margin_is_ebit_alone():
    annual = copy.deepcopy(ANNUAL)
    annual[1]["depreciation"] = None
    t = pipeline._ttm_metrics(ORDER, annual)
    assert t["ro40_basis"] == "TTM EBITDA" and t["fcf_margin"] == pytest.approx(240 / 1100)


@pytest.mark.parametrize("field", ["ebit", "depreciation", "revenue"])
def test_a_quarter_that_lacks_a_figure_leaves_both_on_the_year(field):
    quarterly = copy.deepcopy(ORDER)
    del quarterly[1]["ytd"][field]
    t = pipeline._ttm_metrics(quarterly, ANNUAL)
    assert t["ro40_basis"] == "FY EBITDA" and t["ro40_ttm_why"] == "ytd_incomplete_current"
    assert t["rev_growth_ttm"] == pytest.approx(1000 / 900 - 1) and t["fcf_margin"] == pytest.approx(0.25)


def _row(monkeypatch, quarterly):
    metrics, quality = pipeline._ttm_metrics, pipeline._quality_metrics
    _patch_row_inputs(monkeypatch, pd.DataFrame({"Close": [1.0]}))
    monkeypatch.setattr(pipeline, "_ttm_metrics", metrics)
    monkeypatch.setattr(pipeline, "_quality_metrics", quality)
    monkeypatch.setattr(pipeline.fiscal_year, "latest_is_stale", lambda *a, **k: False)
    monkeypatch.setattr(pipeline.sec_edgar, "get_fundamentals", lambda t, no_fetch=False: (ANNUAL, quarterly, {}))
    return pipeline._compute_row({"ticker": "NEE"}, None, spine={})


def test_quality_and_the_period_go_with_it(monkeypatch):
    row = _row(monkeypatch, ORDER)
    assert row["metrics"]["ro40_basis"] == "TTM EBITDA" and row["quality_basis"] == "TTM"
    assert row["period"] == "Q2/2026 vs Q2/2025" and row["fy_reason"] is None


def test_quality_that_cannot_read_the_trailing_year_keeps_the_card_on_the_year(monkeypatch):
    """avo D1: one period per card."""
    quarterly = copy.deepcopy(ORDER)
    del quarterly[1]["total_debt"]
    row = _row(monkeypatch, quarterly)
    assert row["metrics"]["ro40_basis"] == "FY EBITDA" and row["quality_basis"] == "FY"
    assert row["metrics"]["rev_growth_ttm"] == pytest.approx(1000 / 900 - 1)
