"""B1 of the Fundamentals plan of 13 Dec 2026: C16 (avo 12 Dec 2026 22:45 "A", RC-public #2171), the "FY EBITDA" Rule
of 40 in the order and the ledger (#2175 M6), and a UW-only quarter as no newer 10-Q (#2176 L11).

Records are the layer's shape (``core/fundamentals_layer``): discrete quarters, each with its fiscal year to date.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import trailing_year as ty
from revenuechaser.module_fundamentals import freeze
from revenuechaser.module_fundamentals import pipeline as fp

YEAR = ("2025-01-01", "2025-12-31")
BALANCE = {"total_debt": 500.0, "cash": 200.0, "short_term_investments": 100.0, "total_equity": 900.0}


def _records(newest: dict, prelim: tuple = ()):
    """FY2025 (revenue 1,000 and a full balance sheet) and Q1-Q3 2026; ``newest`` is Q3 2026's balance sheet."""
    annual = [{"fiscal_year": 2025, "revenue": 1000.0, **BALANCE,
               "period_starts": {"revenue": YEAR[0]}, "period_ends": {"revenue": YEAR[1]}}]
    quarters = [("2025-01-01", "2025-03-31", 240.0), ("2025-04-01", "2025-06-30", 250.0),
                ("2025-07-01", "2025-09-30", 250.0), ("2025-10-01", "2025-12-31", 260.0),
                ("2026-01-01", "2026-03-31", 270.0), ("2026-04-01", "2026-06-30", 280.0),
                ("2026-07-01", "2026-09-30", 290.0)]
    quarterly = []
    for start, end, rev in quarters:
        fy = start[:4]
        before = [q[2] for q in quarters if q[0][:4] == fy and q[0] <= start]
        rec = {"period": end, "revenue": rev, "period_starts": {"revenue": start}}
        if len(before) <= 3:
            rec["ytd"] = {"revenue": {"start": f"{fy}-01-01", "months": 3 * len(before), "val": sum(before)}}
        quarterly.append(rec)
    quarterly[-1].update(newest)
    if prelim:
        quarterly[-1]["preliminary"] = list(prelim)
    return annual, quarterly


def test_a_quarter_without_short_term_investments_keeps_the_trailing_year():
    """C16: the year carries the line, the quarter leaves it out; the trailing year stands and the line reads None,
    which ``core.liquidity`` counts as 0 beside the cash (it used to refuse the trailing year: ABBV, CL, TEAM, ITT)."""
    annual, quarterly = _records({"total_debt": 520.0, "cash": 210.0, "total_equity": 950.0})
    rec = fp._quality_ttm(annual, quarterly, 0)
    assert rec is not None and rec["short_term_investments"] is None and rec["cash"] == 210.0
    assert rec["revenue"] == pytest.approx(1000.0 + 840.0 - 740.0)


def test_the_quarters_own_short_term_investments_are_read_and_a_preliminary_one_is_not():
    annual, quarterly = _records({**BALANCE, "short_term_investments": 120.0})
    assert fp._quality_ttm(annual, quarterly, 0)["short_term_investments"] == 120.0
    annual, quarterly = _records({**BALANCE, "short_term_investments": 120.0}, prelim=("short_term_investments",))
    assert fp._quality_ttm(annual, quarterly, 0)["short_term_investments"] is None


def test_a_missing_or_preliminary_cash_still_refuses_and_says_why():
    why: list = []
    annual, quarterly = _records({"total_debt": 520.0, "total_equity": 950.0, "short_term_investments": 90.0})
    assert fp._quality_ttm(annual, quarterly, 0, why=why) is None and why == ["balance_missing:cash"]
    why = []
    annual, quarterly = _records({**BALANCE}, prelim=("cash",))
    assert fp._quality_ttm(annual, quarterly, 0, why=why) is None and why == ["balance_missing:cash"]


def test_trailing_year_reasons_name_what_was_missing():
    annual, quarterly = _records({**BALANCE})
    why: list = []
    assert ty.trailing_year(annual, quarterly[:4], 0, ("revenue",), why=why) is None and why == ["latest_is_fy"]


def test_the_card_names_its_reason_only_when_there_was_a_trailing_year_to_refuse():
    fy = {"ro40_basis": "FY", "ro40_ttm_why": "prior_year_inconsistent"}
    assert fp._fy_reason(fy, {}) == "prior_year_inconsistent"
    assert fp._fy_reason({"ro40_basis": "FY", "ro40_ttm_why": None}, {"quality_ttm_why": "flow_missing:ebit"}) == \
        "flow_missing:ebit"
    assert fp._fy_reason({"ro40_basis": "FY", "ro40_ttm_why": "latest_is_fy"}, {}) is None
    assert fp._fy_reason({"ro40_basis": "TTM", "ro40_ttm_why": None}, {"quality_ttm_why": "x"}) is None


def _card(ticker, ro40, basis="TTM", passed=1):
    return {"ticker": ticker, "ro40": ro40, "ro40_basis": basis, "passed_count": passed, "distorted": False}


def test_an_ebitda_rule_of_40_sorts_last_and_freezes_as_unknown():
    cards = [_card("AAA", 45.0), _card("BBB", 90.0, "FY EBITDA"), _card("CCC", None)]
    order = [c["ticker"] for c in sorted(cards, key=fp.card_order)]
    assert order == ["AAA", "BBB", "CCC"]                   # BBB's 90 is unknown: with the None, by ticker
    scores = {p["subject"]: p["score"] for p in freeze.picks(cards)}
    assert scores == {"AAA": 45.0, "BBB": None, "CCC": None}


def test_a_uw_only_quarter_is_no_newer_10q_but_a_10q_with_one_uw_field_is():
    q = [{"period": "2026-06-30", "revenue": 10.0},
         {"period": "2026-09-30", "revenue": 11.0, "net_income": 1.0, "preliminary": ["revenue", "net_income"]}]
    assert fp._latest_quarter_end(q) == "2026-06-30"
    q[1]["preliminary"] = ["net_income"]
    assert fp._latest_quarter_end(q) == "2026-09-30"
