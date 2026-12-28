"""D2 (avo, 10 Dec 2026): a Fundamentals row carries the price's 1-day and 1-week change, and the card shows them."""
from __future__ import annotations

from revenuechaser.module_fundamentals import pipeline
from revenuechaser.module_fundamentals.report import render_fundamental_dashboard
from revenuechaser.module_fundamentals.tests.test_fundamentals_w3_386 import _annual_pair, _patch_row


def _row(monkeypatch, ind):
    _patch_row(monkeypatch, _annual_pair())
    monkeypatch.setattr(pipeline, "compute_indicators", lambda df, spy, **k: dict(ind))
    return pipeline._compute_row({"ticker": "T", "market_cap": 1000.0}, None, spine={}, drops=[])


def test_the_row_carries_the_one_day_and_one_week_change(monkeypatch):
    row = _row(monkeypatch, {"price": 10.0, "sma200": 5.0, "within_52w_high_pct": 0.9,
                             "change_pct": 0.012, "change_1w": -0.034})
    assert row["d1"] == 0.012 and row["w1"] == -0.034


def test_a_missing_change_stays_none(monkeypatch):
    row = _row(monkeypatch, {"price": 10.0, "sma200": 5.0, "within_52w_high_pct": 0.9})
    assert row["d1"] is None and row["w1"] is None


def test_the_card_draws_the_changes_under_the_price():
    html = render_fundamental_dashboard(pipeline.build_payload([], run_stats={}))
    assert "function priceMoves(c)" in html and "price(c.price) + priceMoves(c)" in html
