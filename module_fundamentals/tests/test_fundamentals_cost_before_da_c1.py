"""Unknown-rules C1 (avo, 11 Dec 2026): a cost of revenue tagged only before D&A gives a margin with a note.

DASH tags ``CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization`` (6.74 bn) and no full-cost line, so its
gross margin was unknown. The tag is its own layer-only field: ``cost_of_revenue`` and the gross profit it derives
stay full-cost, and only this board reads it. Synthetic records, no store.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.core.providers import sec_edgar as se
from revenuechaser.module_fundamentals import pipeline, screeners

EX_DA = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"


def _rule(m):
    return next(r for r in screeners.evaluate_quality(m)["rules"] if r["id"] == "gross_margin")


def test_a_cost_before_da_alone_gives_a_margin_with_the_note():
    q = pipeline._quality_of({"revenue": 100.0, "cost_of_revenue_ex_da": 60.0})
    assert q["gross_margin"] == pytest.approx(0.4) and q["gross_margin_before_da"] is True
    rule = _rule({"gross_margin": q["gross_margin"], "gross_margin_before_da": True, "ttm_revenue": 5e8})
    assert rule["passed"] is True and screeners.BEFORE_DA_NOTE in rule["label"]


def test_a_tagged_gross_profit_or_full_cost_keeps_the_full_cost_margin():
    q = pipeline._quality_of({"revenue": 100.0, "gross_profit": 25.0, "cost_of_revenue_ex_da": 60.0})
    assert q["gross_margin"] == pytest.approx(0.25) and q["gross_margin_before_da"] is False
    q = pipeline._quality_of({"revenue": 100.0, "cost_of_revenue": 75.0, "cost_of_revenue_ex_da": 60.0})
    assert q["gross_margin_before_da"] is False
    assert screeners.BEFORE_DA_NOTE not in _rule({"gross_margin": 0.25, "ttm_revenue": 5e8})["label"]


def test_a_negative_cost_before_da_is_unknown():
    q = pipeline._quality_of({"revenue": 100.0, "cost_of_revenue_ex_da": -10.0})    # gross profit above revenue
    assert q["gross_margin"] is None and q["gross_margin_before_da"] is False


def test_the_extraction_keeps_the_tag_apart_from_cost_of_revenue():
    def fy(year, val):
        end = f"{year}-12-31"
        return {"start": (date.fromisoformat(end) - timedelta(days=364)).isoformat(), "end": end, "val": val,
                "form": "10-K", "fp": "FY", "filed": f"{year + 1}-02-15"}
    facts = {"entityName": "Delivery Co", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [fy(2025, 13_717.0)]}}, EX_DA: {"units": {"USD": [fy(2025, 6_738.0)]}}}}}
    rec = se.extract_annual(facts)[-1]
    assert rec["cost_of_revenue_ex_da"] == 6_738.0
    assert rec["cost_of_revenue"] is None and rec["gross_profit"] is None


def test_the_extraction_gives_the_cost_before_da_a_period_end():
    # Gemini review 1: without an end, a trailing year never sums it and the card's margin went unknown
    def fy(year, val):
        end = f"{year}-12-31"
        return {"start": f"{year}-01-01", "end": end, "val": val, "form": "10-K", "fp": "FY", "filed": f"{year + 1}-02-15"}
    facts = {"entityName": "Delivery Co", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [fy(2025, 13_717.0)]}}, EX_DA: {"units": {"USD": [fy(2025, 6_738.0)]}}}}}
    rec = se.extract_annual(facts)[-1]
    assert rec["period_ends"]["cost_of_revenue_ex_da"] == "2025-12-31"
    assert rec["period_starts"]["cost_of_revenue_ex_da"] == "2025-01-01"
