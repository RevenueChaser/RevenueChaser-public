"""Comps peers are the fundamentals layer's ``peer_group`` (avo, 2 Dec 2026: "eski methodu silip peer_group
kullanalim"): the rows of the target's CIK, nearest first, each with the GICS level it came from."""
from __future__ import annotations

from revenuechaser.module_financials import peers


def _store(monkeypatch, companies, rows):
    monkeypatch.setattr(peers.read, "fundamental_companies", lambda tickers: [r for r in companies
                                                                             if r["ticker"] in tickers])
    monkeypatch.setattr(peers.read, "peers", lambda cik: [r for r in rows if r["cik"] == cik])


def test_the_peers_are_peer_group_rows_nearest_first_with_their_level(monkeypatch):
    # MU, 2 Dec 2026: the chip makers of its own sub-industry, not the equipment makers the spine's label mixed in.
    _store(monkeypatch, [{"ticker": "MU", "cik": "723125"}], [
        {"cik": "723125", "rank": 1, "peer_ticker": "TSM", "level": "gsubind", "peer_revenue": 90.1e9},
        {"cik": "723125", "rank": 2, "peer_ticker": "NVDA", "level": "gsubind", "peer_revenue": 215.9e9},
        {"cik": "1", "rank": 1, "peer_ticker": "XOM", "level": "gsubind", "peer_revenue": 1.0}])
    assert peers.peer_set("mu") == [
        {"ticker": "TSM", "rank": 1, "rung": "gsubind", "revenue": 90.1e9},
        {"ticker": "NVDA", "rank": 2, "rung": "gsubind", "revenue": 215.9e9}]


def test_a_ticker_the_layer_does_not_carry_has_no_peers(monkeypatch):
    _store(monkeypatch, [], [])
    assert peers.peer_set("NOPE") == [] and peers.peer_set("") == []
