"""#2431 BD-P9-D10: the board serves the links of its universe's filers only.

A sync covers the universe's filers, so a filer that left it kept its stored links forever and the board served them
(338 edges of 39 sources outside the fundamental company map, Muse's 13 Dec 2026 copy). The stored rows stay -- a
store may hold wider than the universe (rules.md section 4) -- and only the served payload drops them.
"""
from __future__ import annotations

from revenuechaser.core import universe
from revenuechaser.module_value_chain import engine
from revenuechaser.rcdata.tests import universe_store


def _edge(src):
    return {"src": src, "dst_ticker": "ZZZ", "dst_name": "Z", "relation": "customer"}


def test_a_filer_outside_the_universe_is_not_served(tmp_path):
    universe_store.replace([{"ticker": "AAA", "market_cap": 1.0e9, "name": "AAA", "price": 1.0,
                             "quote": {"symbol": "AAA"}}])
    filings = [{"ticker": "AAA", "form": "10-K", "filed": "2026-02-01", "quality": "ok"}]
    payload = engine._board_payload(filings, [_edge("AAA"), _edge("GONE")], "x", None)
    assert [e["src"] for e in payload["edges"]] == ["AAA"]
    assert payload["outside_universe"] == 1


def test_an_empty_universe_filters_nothing(monkeypatch):
    monkeypatch.setattr(universe, "classification_universe", lambda **k: [])
    payload = engine._board_payload([], [_edge("AAA"), _edge("GONE")], "x", None)
    assert sorted(e["src"] for e in payload["edges"]) == ["AAA", "GONE"]
    assert payload["outside_universe"] == 0
