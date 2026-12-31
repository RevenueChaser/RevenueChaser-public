"""Plan 2026-11-16 decision B (avo, 17 Nov 2026): an ADR's market cap is the issuer's and ignores the depositary
ratio (BP: $718B, P/E 13,050), so its P/E and P/B are unknown ("–") until the WRDS ADR ratio arrives, and the row
says it is an ADR so the card can mark it."""
from __future__ import annotations

import pytest

from revenuechaser.core import universe
from revenuechaser.module_fundamentals import pipeline
from revenuechaser.module_fundamentals.report import render_fundamental_dashboard
from revenuechaser.module_fundamentals.tests.test_fundamentals_w3_386 import _annual_pair, _patch_row


def _row(monkeypatch, security_type, **caps):
    annual = _annual_pair()
    annual[-1]["total_equity"] = 50.0
    _patch_row(monkeypatch, annual)
    return pipeline._compute_row({"ticker": "T", "market_cap": 1000.0, "security_type": security_type, **caps}, None,
                                 spine={}, drops=[])


def test_an_adr_has_no_pe_or_pb_and_says_it_is_an_adr(monkeypatch):
    row = _row(monkeypatch, "adr")
    assert row["adr"] is True
    assert row["metrics"]["pe"] is None and row["metrics"]["pb"] is None


def test_a_common_stock_keeps_its_pb(monkeypatch):
    row = _row(monkeypatch, "common")
    assert row["adr"] is False
    assert row["metrics"]["pb"] == pytest.approx(1000.0 / 50.0)


def test_the_partners_of_an_up_c_are_not_in_its_pb(monkeypatch):
    """#3321: the cap is the whole company's, the filed equity the listed part's: the ratio takes the cap without them."""
    row = _row(monkeypatch, "common", income_cap=400.0)
    assert row["metrics"]["pb"] == pytest.approx(400.0 / 50.0) and row["market_cap"] == 1000.0


def test_the_universe_rows_carry_the_security_type(monkeypatch):
    monkeypatch.setattr(universe, "_spine_universe", lambda board=None: [{"ticker": "BP", "security_type": "adr"}])
    assert universe.load_cached_universe()[0]["security_type"] == "adr"


def test_the_card_marks_an_adr(tmp_path):
    from revenuechaser.core.tests.board_js import run_board_js
    from revenuechaser.module_fundamentals.tests.test_fundamentals_gates_148 import _m, _row as _scored
    ro40 = dict(rev_growth_ttm=0.30, fcf_margin=0.20, ro40=50.0, ttm_revenue=5e8)
    p = pipeline.build_payload([{**_scored("BP", _m(**ro40)), "adr": True}, _scored("T", _m(**ro40))], top_n=10)
    assert {c["ticker"]: c["adr"] for c in p["candidates"]} == {"BP": True, "T": False}
    out = run_board_js(render_fundamental_dashboard(p), """
render();
console.log(JSON.stringify({grid: _els['grid'].innerHTML}));
""", tmp_path)
    assert out["grid"].count("⚠ ADR") == 1                          # the ADR card only
    assert "P/E – P/B –" not in out["grid"]                         # avo F1: P/E and P/B left the card


def test_the_card_s_price_keeps_its_cents(tmp_path):
    """#3077: 5.57 stood as "$6" on 588 of 605 cards."""
    from revenuechaser.core.tests.board_js import run_board_js
    out = run_board_js(render_fundamental_dashboard(pipeline.build_payload([], top_n=1)), """
console.log(JSON.stringify([5.57, 8.5, 1234.5, null].map(price)));
""", tmp_path)
    assert out == ["$5.57", "$8.50", "$1,234.50", "N/A"]
