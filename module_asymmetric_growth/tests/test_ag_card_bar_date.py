"""Each Asymmetric Growth card says which session its price and momentum come from (AG review SF-1, PR 6).

The board says "data as of" the newest D01 session among its cards, but a name whose bars stop earlier (a halt, a
Daily Bars gap) was scored on its own older bars with nothing on the card to say so. Now the card carries its
own bar date (``period_ends["price_bar"]``, stored with the card) and a data check when that date is older than
the session the scan read up to; a card with no bars at all has no date and no check (its momentum is unknown).
"""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.tests import fund_store
from revenuechaser.module_asymmetric_growth import engine
from revenuechaser.module_asymmetric_growth.tests.test_ag_dated_momentum_380 import (
    SESSION, edgar, row, seed_momentum, sessions)


def test_a_card_whose_bars_stop_early_says_so(rawstore_tmp_db):
    seed_momentum(["FRESH"])
    early = sessions(SESSION, 262)[-3]                              # two sessions before the scan's
    seed_momentum(["HALTED"], session=early)
    fund_store.put_edgar([edgar("FRESH"), edgar("HALTED")])
    preload = engine._preload(["FRESH", "HALTED"], True)
    preload["as_of"] = date.min                                     # the fixture's 2023 year is not stale
    cards = {t: engine.enrich_and_score(t, row(t, quote={}), no_fetch=True, spine={}, preload=preload)
             for t in ("FRESH", "HALTED")}

    assert cards["FRESH"]["period_ends"]["price_bar"] == SESSION.isoformat()
    assert "price_bar_older" not in (cards["FRESH"].get("flags") or [])
    assert cards["HALTED"]["period_ends"]["price_bar"] == early.isoformat()
    assert "price_bar_older" in cards["HALTED"]["flags"]
