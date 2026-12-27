"""Tests for the Greek Relations engine (sign-aware, data-driven)."""
from __future__ import annotations

import pytest

from revenuechaser.module_spx_gamma import relations
from .conftest import make_snapshot


def test_relation_cards(snapshot):
    # A9 added the reports' vol/VIX and flow relations before Vomma (the caveat card stays last).
    cards = relations.greek_relations(snapshot)
    assert [c["greek"] for c in cards] == ["Gamma", "Vanna", "Charm", "Delta", "Vol / VIX", "Flow", "Vomma"]


def test_each_card_has_a_headline_and_english(snapshot):
    # The board is English (avo, 5 Nov 2026, again 19 Nov 2026): no card carries a second language.
    for c in relations.greek_relations(snapshot):
        assert c["headline"]
        assert c["english"]
        assert "turkish" not in c


def test_gamma_card_matches_regime(snapshot):
    cards = {c["greek"]: c for c in relations.greek_relations(snapshot)}
    gamma = cards["Gamma"]
    # conftest: spot is below the OI flip -> Short Gamma -> Amplifying
    assert "amplifying" in gamma["headline"].lower()


def test_vanna_card_sign(snapshot):
    cards = {c["greek"]: c for c in relations.greek_relations(snapshot)}
    vanna = cards["Vanna"]
    assert "vanna" in vanna["headline"].lower()


def test_causal_chain_has_four_steps(snapshot):
    chain = relations.causal_chain(snapshot)
    assert len(chain) == 4
    assert chain[0]["label"] == "IV rises"
    assert chain[3]["label"] == "Move damped / amplified"
    for s in chain:
        assert s["english"] and "turkish" not in s


def test_vomma_is_static_second_order():
    snap = make_snapshot()
    vomma = relations.greek_relations(snap)[-1]
    assert vomma["greek"] == "Vomma"
    assert "2nd order" in vomma["headline"].lower()


# ── M3 5-B ──────────────────────────────────────────────────────────────────
def _short_vanna_rows():
    return [{"strike": 7800.0, "call_vanna_vol": -5e7, "put_vanna_vol": 0.0}]


def test_short_vanna_under_negative_gamma_is_not_called_positive_gamma():
    """12.2-F5: short vanna alone used to print the positive-gamma cushion text on a negative-gamma day."""
    steps = relations.causal_chain({"spot_exposures": _short_vanna_rows(), "regime_detail": {"state": "short"}})
    text = " ".join(s["english"] for s in steps)
    assert "Positive gamma reinforces" not in text and "positive gamma)" not in text
    assert "negative gamma" in text.lower()
    long_steps = relations.causal_chain({"spot_exposures": _short_vanna_rows(), "regime_detail": {"state": "long"}})
    assert "Positive gamma reinforces" in long_steps[2]["english"], "positive gamma keeps the cushion text"


def _delta_card(rows):
    return {c["greek"]: c for c in relations.greek_relations({"strike_exposures": rows})}["Delta"]


def test_zero_net_delta_is_neutral_not_bearish():
    """12.2-F7."""
    card = _delta_card([{"strike": 7800.0, "net_delta": 5.0}, {"strike": 7810.0, "net_delta": -5.0}])
    assert card["headline"] == "Net delta neutral"


def test_rows_without_delta_are_unknown_not_neutral():
    """12.2-F7: all-missing rows used to sum to 0.0."""
    assert _delta_card([{"strike": 7800.0, "net_delta": None}])["headline"] == "Net Delta — unknown"


def test_rows_without_vanna_are_unknown_not_long():
    """#2259 F6: all-missing vanna summed to 0.0 and printed the "Long vanna" claim for absent data."""
    snap = {"spot_exposures": [{"strike": 7800.0}, {"strike": 7810.0}]}
    card = {c["greek"]: c for c in relations.greek_relations(snap)}["Vanna"]
    assert card["headline"] == "Vanna — unknown"


def test_the_snapshot_net_vanna_is_none_without_vanna():
    """#2259 F6: the snapshot's net_vanna (stored in the GEX row) summed missing vanna to 0."""
    from revenuechaser.module_spx_gamma.normalize import normalize_snapshot
    from .conftest import make_raw
    raw = make_raw()
    for r in raw["spot_exposure"]["data"]:
        for k in [k for k in r if "vanna" in k]:
            del r[k]
    assert normalize_snapshot(raw, "2026-08-14")["net_vanna"] is None


@pytest.mark.parametrize("net, side, calm", [
    (-1.0, "short vanna a rising VIX makes dealers buy", "short vanna a slowly falling VIX makes dealers sell"),
    (1.0, "long vanna a rising VIX makes dealers sell", "long vanna a slowly falling VIX makes dealers buy")])
def test_the_vix_card_has_a_title_of_its_own_per_state_and_the_vanna_cards_side(net, side, calm):
    """#3065: every state but full backwardation read "calm", and negative vanna made dealers sell here and buy above."""
    said = {}
    for mode in ("contango", "backwardation", "front backwardation", "flat", None):
        snap = make_snapshot()
        rows = [{**r, "call_vanna_vol": net, "put_vanna_vol": 0.0} for r in snap["spot_exposures"]]
        snap = {**snap, "spot_exposures": rows, "vix": {"vix": 21.67, "vix3m": None if mode is None else 22.0, "term_mode": mode}}
        said[mode] = next(c for c in relations.greek_relations(snap) if c["greek"] == "Vol / VIX")
    assert len({c["headline"] for c in said.values()}) == 5
    assert [m for m, c in said.items() if "calm" in c["headline"]] == ["contango"]
    assert [m for m, c in said.items() if side in c["english"]] == ["backwardation", "front backwardation"]
    assert [m for m, c in said.items() if calm in c["english"]] == ["contango"]
