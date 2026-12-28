"""#481: Asymmetric Growth takes the institutional share from 13F, as every other board does (owner, 9 Nov 2026:
"#481 de 13F den alsin, 13F henuz zip yayinlanmamis ceyrekleri de dolduruyor artik").

The share is the newest **settled** 13F quarter's shares divided by the stored shares outstanding — the 13F board's
``% Out`` rule (``module_sec_13f/report.py``), read through ``core/ownership``. The yfinance
``heldPercentInstitutions`` is no longer read: a name with no settled 13F quarter shows no share. A quarter whose
filing deadline has not passed holds a part of itself (#514), so it feeds neither the share nor the 13F block.

Pure functions and the rendered page: no store, no network.
"""
from __future__ import annotations

import pytest

from revenuechaser.module_asymmetric_growth import engine


def _q(shares: float, complete: bool = True) -> dict:
    return {"holders": 10, "new_holders": 2, "exited_holders": 1, "buy_flow": 5.0, "sell_flow": 1.0,
            "shares": shares, "complete": complete}


TOTALS = {"AAA": {"2025-12-31": _q(300.0), "2026-03-31": _q(400.0), "2026-06-30": _q(50.0, complete=False)}}


def test_a_quarter_that_is_still_arriving_is_skipped():
    """The June quarter holds 50 of its shares so far: read, it would say 5 % held and -87.5 % on the quarter."""
    inst = engine._institutional("AAA", TOTALS, 1000.0, factors=dict.fromkeys(TOTALS["AAA"], 1.0))
    assert (inst["inst_prev_quarter"], inst["inst_quarter"]) == ("2025 Q4", "2026 Q1")
    assert inst["inst_ownership_pct"] == pytest.approx(0.4)
    assert inst["inst_shares_delta_pct"] == pytest.approx(1 / 3)
    assert inst["ownership"]["session"] == "2026-03-31"


def test_a_summary_counted_from_stored_cards_reports_the_counts_as_unknown():
    """``ticker_scores`` keeps no provenance, so a Refresh with no Fetch header cannot count them."""
    card = {"ticker": "AAA", "sector": "Technology", "total_points": 1, "themes": [], "flags": [],
            "tech_breakthrough": False, "source": "sec_edgar"}
    assert engine._summary([card], None, {})["ownership"] == {"sec13f": None, "quarter": None}


def test_a_share_above_100_percent_is_shown_as_a_check_not_a_number():
    """GOSS read 6,242 % on live data: 13F shares on a pre-reverse-split base. The card says so, not the number."""
    from revenuechaser.module_asymmetric_growth import report
    html = report.render_asymmetric_growth_hunter_html({"asof": "", "cards": [], "summary": {},
                                                        "thresholds": engine.THRESHOLDS})
    assert "inst_ownership_pct > 1" in html and "above 100%" in html
