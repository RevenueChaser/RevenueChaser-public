"""Tests for the new API-derived panels: max pain, IV rank, vol board, VIX, CFTC, skew."""
from __future__ import annotations

import pytest

from revenuechaser.module_spx_gamma import normalize as nm, render, v2_split
from revenuechaser.module_spx_gamma.vix import vix_term_mode

from .conftest import make_snapshot


# ── max pain ──
def test_max_pain_rows_with_distance():
    payload = {"data": [
        {"expiry": "2026-09-18", "max_pain": "7470"},
        {"expiry": "2026-10-16", "max_pain": "7405"},
    ]}
    rows = nm.normalize_max_pain(payload, spot=7711.74)
    assert len(rows) == 2
    assert rows[0]["expiry"] == "2026-09-18"
    assert rows[0]["max_pain"] == 7470.0
    # (7470 - 7711.74)/7711.74 = -3.13%
    assert abs(rows[0]["distance_pct"] - (-3.13)) < 0.01


def test_max_pain_empty():
    assert nm.normalize_max_pain(None, spot=7711.74) == []
    assert nm.normalize_max_pain({"data": []}, spot=7711.74) == []


# ── IV rank ──
def test_iv_rank_takes_newest():
    payload = {"data": [
        {"date": "2026-08-24", "iv_rank_1y": "16.7369", "volatility": "0.13"},
        {"date": "2026-08-25", "iv_rank_1y": "15.5", "volatility": "0.128"},
    ]}
    r = nm.normalize_iv_rank(payload)
    assert r["date"] == "2026-08-25"  # last (oldest-first series)
    assert r["iv_rank_1y"] == pytest.approx(15.5)


def test_iv_rank_missing():
    assert nm.normalize_iv_rank(None) is None


# ── options volume / P/C ──
def test_options_volume_pc_ratio():
    payload = {"data": [{"date": "2026-08-28", "call_volume": "171049", "put_volume": "260424",
                         "net_call_premium": "123848260.0", "net_put_premium": "35089636.0"}]}
    r = nm.normalize_options_volume(payload)
    assert r["pc_ratio"] == pytest.approx(260424 / 171049)
    assert r["call_volume"] == 171049
    assert r["net_call_premium"] == pytest.approx(123848260.0)


# ── vol term ──
def test_vol_term_sorted_by_dte():
    payload = {"data": [
        {"expiry": "2026-10-16", "dte": "49", "volatility": "0.125", "implied_move_perc": "0.031"},
        {"expiry": "2026-09-18", "dte": "21", "volatility": "0.11", "implied_move_perc": "0.017"},
    ]}
    rows = nm.normalize_vol_term(payload)
    assert rows[0]["expiry"] == "2026-09-18"  # lower DTE first
    assert rows[1]["dte"] == 49.0


# ── VRP / realized ──
def test_vrp_newest():
    payload = {"data": [
        {"date": "2025-09-29", "risk_premium": "0.042169", "rank": "0.831403"},
        {"date": "2025-09-30", "risk_premium": "0.068086", "rank": "0.888487"},
    ]}
    r = nm.normalize_vrp(payload)
    assert r["risk_premium"] == pytest.approx(0.068086)  # last = newest (oldest-first)
    assert r["date"] == "2025-09-30"


def test_realized_vol_spread():
    payload = {"data": [{"date": "2025-09-29", "implied_volatility": "0.121000",
                         "realized_volatility": "0.075686"}]}
    r = nm.normalize_realized_vol(payload)
    assert r["iv_minus_rv"] == pytest.approx(0.045314)


def test_iv30_is_the_days_own_and_the_pair_says_its_day():
    """#3045: UW's newest rows carry no realized vol yet; the 20 Nov page showed the implied vol of 23 Oct as IV30."""
    rows = [{"date": "2026-10-23", "implied_volatility": "0.155", "realized_volatility": "0.259"},
            {"date": "2026-11-19", "implied_volatility": "0.300", "realized_volatility": None},
            {"date": "2026-11-20", "implied_volatility": "0.321", "realized_volatility": None}]
    snap = make_snapshot()
    snap["realized_vol"] = nm.normalize_realized_vol({"data": rows})
    assert next(c for c in render.glance(snap, {})["cells"] if c["label"] == "IV30")["value"] == "32.1%"
    said = "IV 15.5% (quoted 2026-10-23) · RV 25.9% (the 30 days after it)"
    assert said in render.render_html(snap)
    assert said in str(v2_split._volatility(render.build_context(snap)))
    # a day whose file has no realized vol at all still has its implied vol, and no pair
    snap["realized_vol"] = nm.normalize_realized_vol({"data": rows[1:]})
    assert next(c for c in render.glance(snap, {})["cells"] if c["label"] == "IV30")["value"] == "32.1%"
    assert "Realized vs Implied" not in render.render_html(snap)


def test_iv30_of_another_day_names_that_day():
    """#3150: with no implied vol on the page's own day, the cell showed the last quoted day's and did not say so."""
    snap = make_snapshot()                       # the page of 2026-08-14
    rows = [{"date": "2026-08-13", "implied_volatility": "0.121"}, {"date": "2026-08-14", "implied_volatility": "0.130"}]

    def note(payload):
        snap["realized_vol"] = nm.normalize_realized_vol({"data": payload})
        return next(c for c in render.glance(snap, {})["cells"] if c["label"] == "IV30")["note"]
    assert "quoted 2026-08-13" in note([rows[0], {**rows[1], "implied_volatility": None}])
    assert "quoted" not in note(rows)


# ── skew: the twin-block guess is retired; test_skew_f3.py covers the chain-based skew (F3) ──


# ── VIX ──
def test_vix_normalize():
    payload = {"tickers": {"^VIX": 14.43, "^VIX3M": 17.48, "^VVIX": 86.63}, "term_mode": "contango"}
    v = nm.normalize_vix(payload)
    assert v["vix"] == 14.43
    assert v["term_mode"] == "contango"


def test_vix_term_mode():
    assert vix_term_mode({"^VIX": 14.43, "^VIX3M": 17.48}) == "contango"
    assert vix_term_mode({"^VIX": 20.0, "^VIX3M": 17.48}) == "backwardation"
    assert vix_term_mode({"^VIX": 14.43, "^VIX3M": None}) is None


# ── CFTC ──
def test_normalize_cftc_shape():
    payload = {"report_date": "2026-08-25", "open_interest": 2045669,
               "asset_manager": {"long": 1, "short": 2, "net": -1, "change": 0},
               "leveraged_funds": {"long": 1, "short": 2, "net": -1, "change": 0},
               "dealer": {"long": 1, "short": 2, "net": -1, "change": 0}}
    c = nm.normalize_cftc(payload)
    assert c["rows"][0]["group"] == "Asset Manager"
    assert len(c["rows"]) == 3
