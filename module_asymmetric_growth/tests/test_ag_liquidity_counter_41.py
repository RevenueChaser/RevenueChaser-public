"""#41 (#66 checkbox 5): the AG run summary says how many scored names are thin and how many have no EDGAR numbers.

Both figures are reporting only. AG has no liquidity floor (a thin name still gets a card), so the thin count is a
funnel **note**, never a drop: the drops must still add up to ``universe - scored``. The unreadable-SEC count is the
scored card whose ``source`` is not EDGAR — the Yahoo-statements fallback the card already carries; a name that got
no card for a filings reason is a drop (``no_annual`` / ``fetch_failed``) and is never counted here too.

The two figures OVERLAP by design: they answer independent questions — is this name too thin to read, and were
its financials read from EDGAR — so a name that is both thin and non-EDGAR is counted in both. "Counted once"
belongs to drops, which must sum to the universe; ``core.funnel.validate`` sums only ``kind == "drop"`` (#106
review).

Synthetic store, pinned session, no network.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import funnel
from revenuechaser.module_asymmetric_growth import engine
from revenuechaser.module_asymmetric_growth.tests.test_ag_dated_momentum_380 import bar, sessions
from revenuechaser.module_asymmetric_growth.tests.test_ag_info_only_150 import _edgar
from revenuechaser.rcdata.tests import fund_store


def test_a_scan_counts_the_scored_names_under_the_dollar_volume_line_as_a_note(rawstore_tmp_db):
    """Every bar closes at 100, so 2,499 shares a day are $249,900 (thin) and 2,500 are the $250,000 line itself (not
    thin). A name whose volume nobody read is not called thin. All three keep their card."""
    volumes = {"THIN": 2_499.0, "LINE": 2_500.0, "NOVOL": None}
    fund_store.put_edgar([_edgar(t) for t in volumes])
    days = sessions()
    preload = engine._preload(list(volumes), False)
    preload.update(drops=engine._Drops(), as_of=date(2024, 6, 1), earnings={}, session=days[-1],
                   bars={t: [bar(t, day, volume=v) for day in days] for t, v in volumes.items()})

    cards = [engine.enrich_and_score(t, {"ticker": t}, preload=preload) for t in volumes]

    assert [c["ticker"] for c in cards] == list(volumes) and preload["drops"].by_reason == {}
    assert preload["drops"].thin == ["THIN"]
    summary = engine._summary(cards, 0, {}, preload["drops"].thin)
    assert summary["low_liquidity"] == 1
    steps = engine._funnel_steps(3, 0, preload["drops"], {}, 3, summary["low_liquidity"], summary["unreadable_sec"])
    assert [(st["key"], st["count"]) for st in steps if st["kind"] == "note"] == [("low_liquidity", 1)]
    assert funnel.validate(steps) == []


def test_a_summary_counted_from_cards_alone_reports_unknown_liquidity_not_zero():
    """A Refresh whose stored header does not match the table counts the summary from the cards, which do not carry
    ``vol_90d``. ``low_liquidity`` is then None (unknown) and never 0: printing 0 for a figure nobody measured
    would be a claim about data that was never read. ``unreadable_sec`` is a card property, so it still counts."""
    cards = [{"ticker": "AAA", "sector": "Technology", "total_points": 5, "tier": 2, "themes": [],
              "tech_breakthrough": False, "flags": [], "source": "yfinance"},
             {"ticker": "BBB", "sector": "Technology", "total_points": 5, "tier": 2, "themes": [],
              "tech_breakthrough": False, "flags": [], "source": "sec_edgar"}]

    summary = engine._summary(cards, None, {})

    assert summary["low_liquidity"] is None
    assert summary["unreadable_sec"] == 1
    # the funnel leaves an unknown note out rather than showing it as zero
    steps = engine._funnel_steps(2, 0, engine._Drops(), {}, 2,
                                 summary["low_liquidity"], summary["unreadable_sec"])
    assert [st["key"] for st in steps if st["kind"] == "note"] == ["unreadable_sec"]
    assert funnel.validate(steps) == []
