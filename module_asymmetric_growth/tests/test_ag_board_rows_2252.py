"""#2252 board rows F7, F8, M3, F5 on the Asymmetric Growth board. Offline; synthetic cards."""
from __future__ import annotations

from revenuechaser.core import index_registry, ticker_store
from revenuechaser.module_asymmetric_growth import engine, report
from revenuechaser.module_asymmetric_growth.tests.test_score_ticker import _fin, _tech


def _summary_card(ticker: str, period_ends: dict | None = None, inst_ownership_pct: float | None = None) -> dict:
    return {"ticker": ticker, "sector": "Technology", "total_points": 7, "tier": None, "themes": [], "flags": [],
            "signals": [], "tech_breakthrough": False, "source": "sec_edgar", "period_ends": period_ends or {},
            "inst_ownership_pct": inst_ownership_pct}


# ── F7: ratios over a non-positive denominator are unknown ───────────────────

def test_f7_negative_anchor_revenue_leaves_ps_and_rd_unknown():
    fin = _fin()
    fin["annual"][2]["revenue"] = -100.0
    card = engine.score_ticker("TEST", fin, _tech(), spine={})
    assert card is not None
    assert card["ps_ratio"] is None
    assert card["rd_intensity"] is None


# ── F8: the header key follows points, model and price session ───────────────

def _key_card(ticker="AAA", points=7, model="12+abc", price_bar="2026-11-20"):
    return {"ticker": ticker, "total_points": points, "model_version": model,
            "period_ends": {"price_bar": price_bar}}


def test_f8_cards_key_changes_with_points_model_and_price_bar():
    base = _key_card()
    assert engine.cards_key([base]) != engine.cards_key([_key_card(points=8)])
    assert engine.cards_key([base]) != engine.cards_key([_key_card(model="12+def")])
    assert engine.cards_key([base]) != engine.cards_key([_key_card(price_bar="2026-11-19")])
    # The key still reads back equal from the typed table, in any order.
    assert engine.cards_key([_key_card(points=7)]) == engine.cards_key([_key_card(points=7.0)])
    a, b = _key_card("AAA"), _key_card("BBB")
    assert engine.cards_key([a, b]) == engine.cards_key([b, a])


# ── M3: the 13F provenance rides in period_ends and is restored ──────────────

def _stored(monkeypatch, cards):
    monkeypatch.setattr(ticker_store, "all_cards", lambda: cards)
    monkeypatch.setattr(ticker_store, "asof", lambda: "2026-11-17T00:00:00")
    monkeypatch.setattr(index_registry, "annotate_cards", lambda cards: None)
    return engine.stored_result()


def test_m3_stored_result_restores_ownership_from_period_ends(monkeypatch):
    prov = {"source": "sec13f", "session": "2026-03-31", "shares_out": "stored", "split_factor": 1.0}
    over = {**prov, "session": "2026-06-30", "over_100": True}
    cards = [_summary_card("AAA", {"inst_13f_source": prov}, inst_ownership_pct=0.4),
             _summary_card("BBB", {"inst_13f_source": None}),
             # #2399: a share above 100 % is stored unknown, so it is not counted as a 13F share.
             _summary_card("CCC", {"inst_13f_source": over})]
    result = _stored(monkeypatch, cards)
    by = {c["ticker"]: c for c in result["cards"]}
    assert by["AAA"]["ownership"] == prov
    assert by["BBB"]["ownership"] is None
    assert result["summary"]["ownership"] == {"sec13f": 1, "quarter": "2026-03-31"}
    # A row stored before the key keeps answering unknown, never 0.
    result = _stored(monkeypatch, [_summary_card("AAA", {"revenue": [None, None, None]})])
    assert result["cards"][0].get("ownership") is None
    assert result["summary"]["ownership"] == {"sec13f": None, "quarter": None}


# ── F5: the default rules reach at most 8 points ─────────────────────────────

def test_f5_no_nine_point_band_in_engine_or_page():
    assert engine._points_bucket(9) == "pts_8_7"
    card = _summary_card("AAA")
    summary = engine._summary([card], 0, {})
    assert "pts_9" not in summary and summary["pts_8_7"] == 1
    html = report.render_asymmetric_growth_hunter_html({
        "asof": "2026-11-17T00:00:00", "universe_total": 1, "summary": summary, "cards": [card],
        "thresholds": engine.THRESHOLDS})
    assert 'id="b-9"' not in html
    assert "0 to 8 with the default rules" in html and "Point buckets: 9" not in html
