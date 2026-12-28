"""The board counts the cards whose momentum is unknown (Asymmetric Growth review N-2, PR 6).

A name with a price but no D01 bars keeps its card with unknown momentum (#380 S4, decision 3), so it can never
pass the momentum signal; nothing on the board said how many cards that is. The summary now counts them
(``momentum_unknown``) and the funnel shows them as a note step, like the Yahoo-statements note.
"""
from __future__ import annotations

from revenuechaser.core import funnel
from revenuechaser.module_asymmetric_growth import engine

KNOWN = {"ticker": "A", "sector": "X", "total_points": 5, "themes": [], "tech_breakthrough": False,
         "signals": [{"key": "momentum", "known": 3, "total": 3}]}
UNKNOWN = dict(KNOWN, ticker="B", signals=[{"key": "momentum", "known": 0, "total": 3}])


def test_a_summary_counted_from_cards_counts_them_too():
    assert engine._summary([KNOWN, UNKNOWN], 0, {})["momentum_unknown"] == 1


def test_the_funnel_names_them_in_a_note_and_never_drops_them():
    steps = engine._funnel_steps(2, 0, engine._Drops(), {}, 2,
                                 momentum_unknown=engine._momentum_unknown([KNOWN, UNKNOWN]))
    note = next(st for st in steps if st["key"] == "momentum_unknown")
    assert (note["kind"], note["count"], note["tickers"]) == ("note", 1, ["B"])
    assert funnel.validate(steps) == []
