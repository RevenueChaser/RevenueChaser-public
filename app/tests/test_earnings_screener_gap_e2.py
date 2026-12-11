"""E2 (#372): a board with only "no screener row" exclusions says so, and gate failures are still blamed on the gates.

Since #1860 the rows are the stored liquidity rows (the nightly Alpaca chain); there is no UW screener answer to
report. Offline.
"""
from __future__ import annotations

from revenuechaser.app import runners


def test_no_cards_text_blames_the_missing_screener_row():
    stats = {"total": 3, "passed": 0, "bypassed": 0, "filtered": 3,
             "by_reason": {"no screener row": 3},
             "excluded": [{"ticker": t, "reasons": ["no screener row"]} for t in ("A", "B", "C")]}
    text = runners._no_cards_text(3, stats)
    assert text == "No stored options liquidity row for any of the 3 calendar tickers; nothing was scored."
    assert "UW" not in text


def test_no_cards_text_still_blames_the_gates_when_that_is_the_reason():
    stats = {"total": 2, "passed": 0, "bypassed": 0, "filtered": 2, "by_reason": {"OI": 2}, "excluded": []}
    assert "failed the filter gates" in runners._no_cards_text(2, stats)
