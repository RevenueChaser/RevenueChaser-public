"""M-SPX-2 (#376): no-data signals, deltas that match the card numbers, the no-flow badge.

- DF17 (SPX-2): empty spot exposures used to read Vanna "Long" (a bearish vote) and Charm "Agree"
  (a bullish vote), so the stance could be a consensus of missing data.
- DF19 (SPX-6): the 1D/1W deltas and the Delta pill measured other numbers than the cards show.
- DF26: missing flow data used to read "Wall Holding".
"""
from __future__ import annotations

import copy

from revenuechaser.module_spx_gamma import render, run as spx_run
from revenuechaser.module_spx_gamma.flow_signals import evaluate_flow_signal
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot
from revenuechaser.module_spx_gamma.relations import greek_relations
from revenuechaser.module_spx_gamma.summary import build_summary, charm_card, signal_matrix, vanna_card

from .conftest import make_raw

DAY = "2026-08-14"
PREV = "2026-08-13"


def _cards(snapshot):
    return {c["title"]: c for c in build_summary(snapshot)}


def _snapshot_without_spot_exposures():
    raw = make_raw()
    raw["spot_exposure"] = {"data": []}
    return normalize_snapshot(raw, DAY)


# ── DF17: no rows, no vote ──────────────────────────────────────────────────
def test_empty_spot_exposures_read_no_data():
    cards = _cards(_snapshot_without_spot_exposures())
    assert cards["Vanna"]["signal"]["label"] == "No data"
    assert cards["Charm"]["signal"]["label"] == "No data"
    assert cards["Vanna"].get("lean") is None and cards["Charm"].get("lean") is None


def test_the_stance_counts_only_real_signals():
    cards = build_summary(_snapshot_without_spot_exposures())
    m = signal_matrix(cards)
    # only Delta can vote here (Gamma is context, Vanna and Charm have no data)
    assert m["total_directional"] == 1


def test_vanna_card_without_rows_has_no_data():
    c = vanna_card([], None, 7800.0)
    assert c["signal"]["label"] == "No data"


def test_charm_card_without_rows_has_no_data():
    c = charm_card([], {}, 7800.0)
    assert c["signal"]["label"] == "No data" and c["lean"] is None


def test_charm_two_zero_sums_do_not_agree():
    rows = [{"strike": 7800.0, "call_charm_vol": 0.0, "put_charm_vol": 0.0,
             "call_charm_oi": 0.0, "put_charm_oi": 0.0}]
    c = charm_card(rows, {}, 7800.0)
    assert c["lean"] is None and c["signal"]["label"] != "Agree"


# ── DF19: each delta measures the number its card shows ────────────────────
def _snapshot_with_scaled_vanna(factor: float):
    raw = make_raw()
    raw = copy.deepcopy(raw)
    for r in raw["spot_exposure"]["data"]:
        for k in ("call_vanna_vol", "put_vanna_vol", "call_charm_vol", "put_charm_vol"):
            r[k] = str(float(r[k]) * factor)
    return normalize_snapshot(raw, DAY)


def test_snapshot_carries_the_card_numbers():
    s = normalize_snapshot(make_raw(), DAY)
    cards = _cards(s)
    assert cards["Vanna"]["rows"][0][1] != "N/A"
    assert s["vanna_at_spot"] is not None and s["charm_live_sum"] is not None
    assert s["vanna_at_spot"] != s["net_vanna"]          # nearest-spot strike, not the all-row sum
    assert s["charm_live_sum"] != s["live_charm"]        # summed live charm, not the peak strike


def test_history_records_the_card_numbers(tmp_path):
    s = normalize_snapshot(make_raw(), DAY)
    spx_run._record_history(s, DAY)
    rec = spx_run._load_history()[DAY]
    assert rec["vanna_at_spot"] == s["vanna_at_spot"]
    assert rec["charm_live_sum"] == s["charm_live_sum"]


def _render_cards(snapshot, history, prev_snapshot=None):
    from revenuechaser.module_spx_gamma import store
    root = snapshot["_root"]
    for day, rec in history.items():
        store.put_gex(day, rec)
    ctx = render.build_context(snapshot, prev_snapshot=prev_snapshot, data_root=root)
    return {c["title"]: c for c in ctx["summary"]}


def test_vanna_delta_is_the_change_of_the_total(tmp_path):
    s = _snapshot_with_scaled_vanna(2.0)
    s["_root"] = tmp_path
    hist = {PREV: {"is_friday_close": False, "vanna_at_spot": 0.0, "net_vanna": 1_000_000.0,
                   "charm_live_sum": 5.0, "live_charm": 0.0}}
    cards = _render_cards(s, hist)
    assert cards["Vanna"]["delta_1d"] == s["net_vanna"] - 1_000_000.0
    assert cards["Charm"]["delta_1d"] == s["charm_live_sum"] - 5.0


def test_history_records_without_the_card_numbers_give_no_vanna_or_charm_delta(tmp_path):
    s = normalize_snapshot(make_raw(), DAY)
    s["_root"] = tmp_path
    hist = {PREV: {"is_friday_close": False, "vanna_at_spot": 1.0, "live_charm": 1.0}}
    cards = _render_cards(s, hist)
    assert cards["Vanna"]["delta_1d"] is None and cards["Charm"]["delta_1d"] is None


def test_delta_pill_is_the_net_dex_change(tmp_path):
    s = normalize_snapshot(make_raw(), DAY)
    prev = copy.deepcopy(s)
    prev["current_level"] = (s["current_level"] or 0) - 50.0     # spot moved 50 points
    prev["net_dex"] = (s["net_dex"] or 0) - 2_000_000.0          # Net DEX moved 2M
    s["_root"] = tmp_path
    cards = _render_cards(s, {}, prev_snapshot=prev)
    assert cards["Delta"]["delta"] == 2_000_000.0


# ── #3065: a change stands on the row it belongs to, in that row's units, with its own tone ──
def test_a_change_stands_only_on_the_row_it_measures(tmp_path):
    s = normalize_snapshot(make_raw(), DAY)
    s["_root"] = tmp_path
    now = {"net_dex": s["net_dex"], "net_gex_oi": s["net_gamma_total"], "net_vanna": s["net_vanna"], "charm_live_sum": s["charm_live_sum"]}
    hist = {"2026-08-07": {"is_friday_close": True, **{k: v - 5_243_805.3 for k, v in now.items()}},
            PREV: {"is_friday_close": False, **{k: v + 34_873_878.2 for k, v in now.items()}}}
    cards = _render_cards(s, hist)
    own = {"Delta": "Net DEX", "Gamma": "Net dealer Γ (UW units)", "Vanna": "Net Vanna", "Charm": "Live charm"}
    dash = [{"t": "—", "tone": ""}] * 2
    for title, card in cards.items():
        moved = {row[0]: m for row, m in zip(card["rows"], card["moved"], strict=True)}
        assert [m["tone"] for m in moved.pop(own[title])] == ["neg", "pos"], title
        assert moved and all(m == dash for m in moved.values()), title
    assert [m["t"] for m in cards["Delta"]["moved"][0]] == ["-$34.87M", "+$5.24M"]


# ── #3003: the total of all strikes is the vanna side of the whole page ─────
def test_a_day_whose_spot_strike_disagrees_with_the_total_shows_one_vanna_side(tmp_path):
    raw = make_raw()
    near = min(raw["spot_exposure"]["data"], key=lambda r: abs(float(r["strike"]) - normalize_snapshot(make_raw(), DAY)["current_level"]))
    near["call_vanna_vol"], near["put_vanna_vol"] = "-300600", "0"
    s = normalize_snapshot(raw, DAY)
    assert s["vanna_at_spot"] < 0 < s["net_vanna"]
    card = _cards(s)["Vanna"]
    rows = {r[0]: r[1] for r in card["rows"]}
    assert card["signal"]["label"] == "Long" and rows["Net Vanna"].startswith("+") and rows["Vanna at spot"].startswith("-")
    assert next(r for r in signal_matrix(build_summary(s))["rows"] if "Vanna" in str(r)) == next(
        r for r in signal_matrix(build_summary(normalize_snapshot(make_raw(), DAY)))["rows"] if "Vanna" in str(r))
    ctx = render.build_context(s, data_root=tmp_path)
    assert "Long vanna:" in ctx["footer"]
    assert next(c for c in greek_relations(s) if c["greek"] == "Vanna")["headline"].startswith("Long vanna")


# ── DF26: no flow rows is not "Wall Holding" ───────────────────────────────
def test_no_flow_rows_read_no_flow_data():
    res = evaluate_flow_signal({"current_level": 7800.0, "levels": {}, "flow_strikes": []})
    assert res["label"] == "No flow data"
    assert res["signal"] is None


# ── Review S1: a no-data day makes no vanna claim in the footer ─────────────
def test_footer_has_no_vanna_claim_without_spot_exposures(tmp_path):
    s = _snapshot_without_spot_exposures()
    ctx = render.build_context(s, data_root=tmp_path)
    assert "Short vanna" not in ctx["footer"] and "Long vanna" not in ctx["footer"]


def test_footer_names_the_vanna_side_the_card_shows(tmp_path):
    s = normalize_snapshot(make_raw(), DAY)
    label = _cards(s)["Vanna"]["signal"]["label"]
    assert label in ("Long", "Short")
    ctx = render.build_context(s, data_root=tmp_path)
    assert f"{label} vanna:" in ctx["footer"]


def test_a_zero_gex_delta_is_printed_not_a_dash(tmp_path):
    """M3 5-B (12.2-F9): a 0.0 delta is a measurement; truthiness turned it into a dash."""
    from revenuechaser.module_spx_gamma import store
    s = normalize_snapshot(make_raw(), DAY)
    s["_root"] = tmp_path
    store.put_gex(PREV, {"is_friday_close": False, "net_gex_oi": s["net_gamma_total"], "source": "uw"})
    ctx = render.build_context(s, data_root=tmp_path)
    assert ctx["header_strip"]["net_gex_delta_1d"] != "—"
