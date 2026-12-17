"""T9 (#2063, avo D1 of 11 Dec 2026): EBIT derived from pretax income + interest expense when a US-GAAP filer tags
no operating-income subtotal; an IFRS filer stays unknown, and a derived year with no EBIT year to date on the
quarter reads the fiscal year (one period per card)."""
from __future__ import annotations

from copy import deepcopy

import pytest

from revenuechaser.module_fundamentals import config
from revenuechaser.module_fundamentals import pipeline as fp

YEAR = {"fiscal_year": "2025", "revenue": 1000.0, "total_debt": 500.0, "cash": 200.0,
        "total_equity": 900.0, "depreciation": 50.0,
        "period_starts": {"revenue": "2025-01-01"}, "period_ends": {"revenue": "2025-12-31"}}


def _year(**extra):
    rec = {**YEAR, **extra}
    return [{**rec, "period_starts": dict(rec["period_starts"]), "period_ends": dict(rec["period_ends"])}]


def _roic(ebit):
    return ebit * (1 - config.TAX_RATE) / (500.0 + 900.0 - 200.0)


def test_derived_ebit_feeds_roic_and_net_debt_ebitda_and_is_labelled():
    q = fp._quality_metrics(_year(pretax_income=80.0, interest_expense=20.0), derive_ebit=True)
    assert q["ebit_derived"] is True
    assert q["roic"] == pytest.approx(_roic(100.0))
    assert q["net_debt_ebitda"] == pytest.approx((500.0 - 200.0) / (100.0 + 50.0))


def test_an_ifrs_filer_stays_unknown():
    q = fp._quality_metrics(_year(pretax_income=80.0, interest_expense=20.0), derive_ebit=False)
    assert q["ebit_derived"] is False
    assert q["roic"] is None and q["net_debt_ebitda"] is None


def test_a_filed_ebit_wins_over_pretax_plus_interest():
    q = fp._quality_metrics(_year(ebit=50.0, pretax_income=80.0, interest_expense=20.0), derive_ebit=True)
    assert q["ebit_derived"] is False
    assert q["roic"] == pytest.approx(_roic(50.0))
    assert q["net_debt_ebitda"] == pytest.approx((500.0 - 200.0) / (50.0 + 50.0))


def test_negative_interest_is_not_derived():
    q = fp._quality_metrics(_year(pretax_income=80.0, interest_expense=-5.0), derive_ebit=True)
    assert q["ebit_derived"] is False
    assert q["roic"] is None and q["net_debt_ebitda"] is None


def _records_with_q1_2026():
    """FY2025 and the quarters to Q1 2026; the quarter's year to date carries revenue only, never EBIT."""
    annual = _year(pretax_income=80.0, interest_expense=20.0)
    quarters = [("2025-01-01", "2025-03-31", 240.0), ("2025-04-01", "2025-06-30", 250.0),
                ("2025-07-01", "2025-09-30", 250.0), ("2025-10-01", "2025-12-31", 260.0),
                ("2026-01-01", "2026-03-31", 270.0)]
    quarterly = []
    for start, end, rev in quarters:
        fy = start[:4]
        before = [q[2] for q in quarters if q[0][:4] == fy and q[0] <= start]
        rec = {"period": end, "revenue": rev, "period_starts": {"revenue": start}}
        if len(before) <= 3:
            rec["ytd"] = {"revenue": {"start": f"{fy}-01-01", "months": 3 * len(before), "val": sum(before)}}
        quarterly.append(rec)
    return annual, quarterly


def test_a_derived_year_without_quarterly_ebit_year_to_date_reads_the_fiscal_year():
    annual, quarterly = _records_with_q1_2026()
    q = fp._quality_metrics(annual, quarterly, derive_ebit=True)
    assert q["quality_basis"] == "FY"
    assert q["quality_ttm_why"] == "ebit_derived"
    # quarters that do file an EBIT year to date still never mix with the derived year
    for rec in quarterly:
        if "ytd" in rec:
            rec["ebit"] = 10.0
            rec["ytd"]["ebit"] = {**rec["ytd"]["revenue"], "val": 10.0 * rec["ytd"]["revenue"]["months"] / 3}
    assert fp._quality_metrics(annual, quarterly, derive_ebit=True)["quality_basis"] == "FY"


def test_a_pretax_line_of_another_span_is_not_summed():
    annual = _year(pretax_income=80.0, interest_expense=20.0)
    annual[0]["period_starts"]["pretax_income"] = "2025-07-01"
    q = fp._quality_metrics(annual, derive_ebit=True)
    assert q["ebit_derived"] is False and q["roic"] is None


def test_the_derived_note_rides_on_the_rules_it_made():
    from revenuechaser.module_fundamentals import screeners
    q = fp._quality_metrics(_year(pretax_income=-100.0, interest_expense=20.0), derive_ebit=True)
    labels = [r["label"] for r in screeners.evaluate_quality({**q, "rev_growth_ttm": 0.5})["rules"]]
    assert screeners.EBIT_DERIVED_NOTE in labels[0] and screeners.EBIT_DERIVED_NOTE in labels[2]
    assert screeners.EBIT_DERIVED_NOTE not in labels[1]
    assert q["ebit_derived"] is True


def test_the_callers_annual_list_and_record_are_not_mutated():
    annual = _year(pretax_income=80.0, interest_expense=20.0)
    before = deepcopy(annual)
    q = fp._quality_metrics(annual, derive_ebit=True)
    assert q["ebit_derived"] is True
    assert annual == before
    assert "ebit" not in annual[0] and "ebit_derived" not in annual[0]
    assert annual[0]["period_starts"] == {"revenue": "2025-01-01"}
    assert annual[0]["period_ends"] == {"revenue": "2025-12-31"}
