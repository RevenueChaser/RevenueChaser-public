"""What v2's SPX Gamma screen reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0645_claude-a_v2-spx-gamma-plan.md``): v1's own page as data, in the words v1's page writes and in its order.

The web and the phone both draw a list of ``groups`` (v1's cards) of ``blocks``, so v1's sentences stand once, here:
``note``, ``head``, ``pairs``, ``table``, ``cards``, ``list``, ``fold`` and a few that belong to one group. It is read
live: the newest day from the snapshot v1's page was drawn from, any other from the stored day, as v1 opens it. No provider call, no
write, no file.
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta

from revenuechaser.core.html_safe import plain
from revenuechaser.core.reporting_common import provider_health_html

from . import chain_day, expected_move, render, run, store
from .charts import position_map, tornado
from .render import _fmt_num as num, fmt_signed_compact as compact

CALENDAR_DAYS = 45
#: v1's help ends with what its Fetch and Refresh do; v2 says it of its own two presses.
REFRESH_WORDS = ("The nightly run at 09:45 builds the newest session from the evening SPX option chain the store holds from "
                 "ThetaData (days before 7 Dec 2026 came from Unusual Whales). Fetch builds one picked day from that chain "
                 "(a stored one from its own data) and asks no provider. REFRESH builds the open day again from the stored data, "
                 "with no network call.")
EMPTY = "No SPX Gamma day is stored yet. The nightly run stores the first one."
STORED, REBUILT = "stored snapshot", "rebuilt from the stored day"


# ── blocks ───────────────────────────────────────────────────────────────────

def _cell(text, tone: str = "") -> dict | str:
    return {"t": str(text), "tone": tone} if tone else str(text)


def _note(text, tone: str = "") -> dict:
    return {"kind": "note", "text": text, "tone": tone}


def _table(head: list[str], rows: list[list], note: str = "") -> dict:
    return {"kind": "table", "head": head, "rows": rows, "note": note}


def _pairs(*rows) -> dict:
    """Names and values; ``more`` is what v1 prints after the value without its colour."""
    return {"kind": "pairs", "rows": [{"k": k, "v": v, "tone": tone, "more": "".join(more)} for k, v, tone, *more in rows]}


def _head(text: str) -> dict:
    return {"kind": "head", "text": text}


def _fold(title: str, blocks: list) -> dict:
    return {"kind": "fold", "title": title, "blocks": blocks}


def _sign(v) -> str:
    return "pos" if (v or 0) > 0 else "neg" if (v or 0) < 0 else ""


_TONES = {"green": "pos", "red": "neg", "amber": "amber", "pos": "pos", "neg": "neg", "warn": "amber"}


def _tone(name) -> str:
    return _TONES.get(name or "", "")


# ── the groups, in v1's order ────────────────────────────────────────────────

def _close_check(c: dict) -> dict:
    steps = c["close_check"]["steps"]
    open_at = next((i for i, s in enumerate(steps) if s["state"] is None), 0)
    rows = []
    for i, s in enumerate(steps):
        state = s["state"]
        text = ("n/a" if state is None else c["week_gamma"]["net_gamma"] if s["step"] == "Week gamma" and c["week_gamma"]
                else state.capitalize())
        tone = ("neg" if state in ("stress", "negative", "downside") else "pos" if state in ("calm", "positive", "upside")
                else "amber" if state is None else "")
        rows.append({"n": i + 1, "step": s["step"], "reading": s["reading"], "state": text, "tone": tone, "on": i == open_at})
    band = steps[0]["state"]
    return {"id": "g1", "title": "Close check (22:00 Amsterdam)", "label": "02–06 Nov rule", "blocks": [
        {"kind": "steps", "rows": rows},
        {"kind": "verdict", "label": "The close reads", "value": band.capitalize() if band else "Price band n/a",
         "note": c["close_check"]["note"]}]}


#: The levels of v1's first four tiles, which v2 draws on one line in price order (#3265).
_LEVELS = ("gamma_flip_all", "upper_resistance_band", "lower_support_band", "equilibrium_point")


def _iv30(snapshot: dict) -> float | None:
    """The 30-day IV of the board's own chain, by the rule of every other name's (``iv_at_30``)."""
    from ..rcdata.build.options.thetadata_option_chain import IV_MIN_DTE, iv_at_30

    return iv_at_30([(r["dte"], r["volatility"]) for r in snapshot.get("vol_term") or []
                     if r.get("volatility") and r.get("dte") is not None and r["dte"] >= IV_MIN_DTE])


def _expires(front: dict, rows: list[dict]) -> str:
    """"Expires tonight" of the nearest expiry, unless a weekend or a holiday stands before it."""
    dte = next((r.get("dte") for r in rows if r.get("expiry") == front["expiry"]), None)
    return "Expires tonight" if dte is not None and dte <= 1 else "Expires next"


def _chain_tiles(snapshot: dict, c: dict) -> dict[str, dict]:
    """What a day of the ThetaData chain shows in the three tiles v1 has no figure for there (#3264), by v1's name of the
    tile. The chain holds no quotes, so the move is the one its volatility implies; nothing stands in for the net premium."""
    em, iv, front = expected_move.shown(snapshot), _iv30(snapshot), c["front_share"]
    out = {}
    if iv is not None:
        out["IV30"] = {"label": "IV30", "value": f"{iv:.1%}", "note": "at the money, from the chain", "tone": ""}
    if em:
        out["Straddle"] = {"label": "Expected move", "value": f"±{em['points']:,.1f}", "note": "one session, from IV", "tone": ""}
    if front:
        share = snapshot["front_expiry_share"]["share_pct"]
        out["Net premium"] = {
            "label": _expires(front, snapshot["expiry_distribution"]), "value": front["front"], "tone": _sign(snapshot["front_expiry_share"]["front_net_gex"]),
            "note": f"{front['expiry']}, " + (f"{share:.0f}% of net gamma" if 0 <= share <= 100 else f"all expiries {front['total']}")}
    return out


def _glance(snapshot: dict, c: dict) -> dict:
    g, h = c["glance"], c["header_strip"]
    tiles = [{"label": x["label"], "value": x["value"], "note": x["note"], "tone": _tone(x.get("tone"))} for x in g["cells"]]
    own, at = _chain_tiles(snapshot, c) if c["from_chain"] else {}, snapshot.get("levels") or {}
    return {"id": "g2", "title": "At a glance", "label": "", "blocks": [
        {"kind": "hero", "label": "SPX", "value": g["spot"], "note": g["to_flip"]},
        {"kind": "levels", "spot": snapshot.get("current_level"), "flip": at.get("gamma_flip_all"),
         "rows": [{"label": x["label"], "value": x["value"], "note": x["note"], "at": at.get(key)} for x, key in zip(tiles, _LEVELS)]},
        {"kind": "tiles", "tiles": [own.get(x["label"], x) for x in tiles[len(_LEVELS):]]},
        _pairs(("Regime", h["regime"], ""),
               ("Net GEX (OI, UW units) · 1D / 1W", h["net_gex"], _tone(h["net_gex_tone"]),
                f" · {h['net_gex_delta_1d']} / {h['net_gex_delta_1w']}"),
               ("Net DEX · net vanna · live charm", f"{h['net_dex']} · {h['net_vanna']} · {h['live_charm']}", ""),
               ("Charm pin · vanna pin", f"{h['charm']} · {h['vanna']}", ""),
               ("VIX", h["vix"], ""))]}


def _regime(c: dict) -> dict:
    rows = c["regime_conditions"]
    return {"id": "g3", "title": "What would change the regime", "label": "", "blocks": [
        {"kind": "rules", "rows": [{"k": r["trigger"], "v": r["then"]} for r in rows]} if rows
        else _note("Not enough levels in this snapshot to state the regime conditions.")]}


def _scenarios(c: dict) -> dict:
    s, b, hourly = c["scenarios"], c["brier"], c["scenarios"].get("hourly_source")
    rows = []
    for x in s["scenarios"]:
        asym = f" · asymmetry {x['asymmetry']:.2f}" if x["asymmetry"] is not None else ""
        rows.append({"name": x["name"], "pct": f"{int(round((x['p'] or 0) * 100, 0))}%", "text": f"{x['range']} · {x['trade']}{asym}",
                     "hourly": f"Hourly close: {x['hourly_text']}" if hourly and x.get("hourly_text") else "",
                     "tone": "pos" if x["name"] == "Upside" else "neg" if x["name"] == "Downside" else ""})
    blocks = [{"kind": "odds", "rows": rows}, _fold("How the bands are built", [_note(s["note"])])]
    if hourly:
        last = hourly["rows"][-1] if hourly["rows"] else None
        blocks.append(_note(
            f"Hourly closes from {hourly['week_start']} ({len(hourly['rows'])} so far): UW {hourly['source']} 30-minute bars at "
            f"the report times (10:30 … 15:30 New York and the close), scaled to SPX by {hourly['ratio']:.4f} (stored SPX close "
            f"/ SPY close of the last shared session). A proxy: the report reads IBKR's SPX hourly close."
            + (f" Last: {last['amsterdam']} Amsterdam, {last['close']:,.1f}." if last else "")))
    if c["historical"].get("hourly_triggers"):
        blocks.append(_note("n/a (historical): The SPY 30-minute bars were fetched in a later session than this day, so no "
                            "hourly-close state is shown."))
    reference, skill, base = b["equal_weight_reference"], b.get("skill_score"), b.get("base_rate_reference")
    line = (f"avg {b['average'] if b['average'] is not None else '—'} · ref "
            f"{f'{reference:.4f}' if isinstance(reference, (int, float)) else reference}"
            + (f" · Skill score: {skill:+.2f}" if isinstance(skill, (int, float)) else "")
            + (f" · base rate {base:.4f}" if isinstance(base, (int, float)) else ""))
    blocks += [_pairs((f"Brier · Scored days: {b['scored_count']}", line, "")), _note(b["verdict"])]
    return {"id": "g4", "title": "Scenarios", "label": f"{s['report_as_of']} rule", "blocks": blocks}


def _week(c: dict) -> dict | None:
    w = c["week_gamma"]
    if not w:
        return None
    zones = [{"name": z["kind"], "range": z["range"], "gamma": z["gamma"], "note": f"{z['share']} of the window's |gamma|",
              "tone": _tone(z["tone"]) or ("amber" if z["kind"] == "Braked staircase" else "")} for z in w["zones"]]
    chart = [] if not c["week_chart"] else [{"kind": "week", **c["week_chart"]}, {"kind": "legend", "rows": [
        _cell("positive gamma (brakes)", "pos"), _cell("negative gamma (accelerates)", "neg"), _cell("spot", "spot"),
        _cell("HVL", "flip")]}]
    return {"id": "g5", "title": "Week gamma map", "label": f"through {w['target']} · net {w['net_gamma']}", "blocks": [
        *chart,
        _pairs(("Turning point", f"{w['turning_point']} · {w['expiries']} expiries", "")),
        {"kind": "zones", "rows": zones}, _note(w["rule"], "foot")]}


EXPIRIES = 11        # as many as stand under each other at a glance; the later ones are one bar


def _hedge(snapshot: dict) -> dict:
    """What dealers long the calls and short the puts would trade to stay hedged after a 1 % move, in dollars: the board's own
    dollar gamma per 1 % move (``core/gex.py``), summed over every strike. Against the move while it is positive, with it while not."""
    spot, dollars = snapshot.get("current_level"), [r["dollar_gamma_oi"] for r in snapshot.get("strike_exposures") or [] if r.get("dollar_gamma_oi") is not None]
    if not spot or not dollars:
        return _note("Not enough of this day is stored to say what dealers would trade.")
    book = sum(dollars)
    size = compact(abs(book)).lstrip("+")
    return _table(["SPX moves", "Dealers would"], [
        [f"{'+' if up else '−'}1% to {num(spot * (1.01 if up else 0.99))}", f"{'sell' if up == (book > 0) else 'buy'} ${size}"]
        for up in (True, False)],
        "Assumes that dealers are long the calls and short the puts; whether they are is not known. Read from the gamma at this day's spot, which "
        "changes as the price moves.")


def _expiry_group(snapshot: dict, c: dict) -> dict | None:
    """Net GEX by expiry with the one that goes next marked, and the hedge for 1 % (#3261). The bars are the live expiries
    ``front_expiry_share`` reads, so they add up to its total."""
    front = snapshot.get("front_expiry_share")
    if not front:
        return None
    live = [r for r in snapshot["expiry_distribution"] if r.get("net_gex") is not None and str(r.get("expiry") or "") >= front["expiry"]]
    later, total, top = live[EXPIRIES:], front["total_net_gex"], snapshot.get("net_gamma_total")
    gone = "gone tonight" if _expires(front, live) == "Expires tonight" else "expires next"
    rows = [{"name": r["expiry"], "value": r["net_gex"], "text": compact(r["net_gex"]), "mark": "" if i else gone} for i, r in enumerate(live[:EXPIRIES])]
    if later:
        rest = sum(r["net_gex"] for r in later)
        rows.append({"name": f"Later ({len(later)})", "value": rest, "text": compact(rest), "mark": ""})
    blocks = [{"kind": "expiries", "rows": rows, "total": compact(total)}, _head("Hedging a 1% move"), _hedge(snapshot)]
    if top is not None and compact(top) != compact(total):
        blocks.append(_note(f"The Net GEX at a glance, {compact(top)}, is summed over the strikes; the source's own sum over the expiries differs.", "foot"))
    return {"id": "g5b", "title": "Gamma by expiry", "label": "", "blocks": blocks}


GRID_EXPIRIES, GRID_STEP, GRID_ROWS = 8, 25, 8      # columns, the points a row stands for, rows on each side of the price


def _grid_group(snapshot: dict, c: dict) -> dict:
    """Net GEX by strike and expiry around the price (#3546), from the stored ThetaData chain: a row sums the strikes nearest to it,
    the strikes and expiries outside the window stand in rows and a column of their own, so every column adds up to its expiry."""
    group = {"id": "g5c", "title": "Gamma by strike and expiry", "label": ""}
    spot, day = snapshot.get("current_level"), str(snapshot.get("asof_date") or "")
    live = chain_day._live(chain_day.chain(date.fromisoformat(day)), date.fromisoformat(day)) if c["from_chain"] and spot and day else []
    if not live:
        return {**group, "blocks": [_note("No option chain by strike and expiry is stored for this day.")]}
    days = {str(r["expiry"])[:10]: r["dte_days"] for r in live}
    near, later = sorted(days)[:GRID_EXPIRIES], len(days) - GRID_EXPIRIES
    middle = GRID_STEP * round(spot / GRID_STEP)
    top, low = middle + GRID_STEP * GRID_ROWS, middle - GRID_STEP * GRID_ROWS
    sums: dict[tuple, float] = {}
    for r in live:
        sides = [r[k] for k in ("call_gex", "put_gex") if r.get(k) is not None]
        if not sides:
            continue
        at, expiry = GRID_STEP * round(float(r["strike"]) / GRID_STEP), str(r["expiry"])[:10]
        row = "over" if at > top else "under" if at < low else at
        for key in ((row, expiry if expiry in near else "later"), (row, "all")):
            sums[key] = sums.get(key, 0.0) + sum(sides)
    strikes = sorted({k for k, _ in sums if not isinstance(k, str)}, reverse=True)
    cols = [*near, *(["later"] if later > 0 else []), "all"]
    tinted = {(k, e): v for (k, e), v in sums.items() if k in strikes and e in near}
    peak = max(map(abs, tinted.values()), default=0.0)
    lead = {e: max((k for k in strikes if sums.get((k, e))), key=lambda k: abs(sums[k, e]), default=None) for e in cols if e != "later"}

    def cells(k) -> list[dict]:
        out = []
        for e in cols:
            v = sums.get((k, e))
            share = abs(tinted.get((k, e), 0.0)) / peak if peak else 0.0
            step = math.ceil(4 * share) if share >= 0.01 else 0
            out.append({"t": "—" if v is None else compact(v), "step": step if (v or 0) > 0 else -step, "lead": k == lead.get(e)})
        return out

    def outside(k, name: str) -> list[dict]:
        return [{"strike": name, "cells": cells(k), "outside": True}] if (k, "all") in sums else []

    over = outside("over", f"Over {num(top)}")
    rows = [*over, *({"strike": num(k), "cells": cells(k), "outside": False} for k in strikes),
            *outside("under", f"Under {num(low)}")]
    ends = [(name, pick(tinted, key=tinted.get)) for name, pick, sign in (("Largest positive", max, 1), ("Largest negative", min, -1))
            if tinted and sign * pick(tinted.values()) > 0]
    return {**group, "label": "net GEX", "blocks": [
        *([_pairs(*((name, compact(tinted[k, e]), _sign(tinted[k, e]), f" · {num(k)} · {e}") for name, (k, e) in ends))] if ends else []),
        {"kind": "grid", "rows": rows,
         "columns": [{"name": e, "note": f"{days[e]}d"} if e in near else {"name": f"Later ({later})" if e == "later" else "All expiries", "note": ""}
                     for e in cols],
         "totals": [compact(sum(v for (_, x), v in sums.items() if x == e)) for e in cols],
         "spot": f"Spot {num(spot)}", "spot_at": len(over) + sum(k > spot for k in strikes)},
        _note(f"Each row sums the strikes up to {GRID_STEP // 2} points from it. The tint grows with the size, against the largest figure shown; "
              "★ is the largest of its column. Calls count positive and puts negative, as if dealers were long the calls and short the "
              "puts; whether they are is not known. A strike on it is not a price forecast.", "foot")]}


def _butterfly(b: dict, signal: str, historical: bool, from_chain: bool) -> dict:
    card = {"title": "Iron Butterfly — Pin Harvest", "tag": signal, "legs": [], "blocks": []}
    if historical:
        card["blocks"] = [_note("n/a (historical): The option chain was fetched in a later session than this day.")]
        return card
    card["legs"] = [{"t": f"{'+' if x['action'] == 'BUY' else '−'}{num(x['strike'], '{:.0f}')}{x['type'][:1]}",
                     "tone": "pos" if x["action"] == "BUY" else "neg"} for x in b["legs"]]
    w, foot = b["width_source"], ""
    if b.get("source") in ("model", "mixed"):
        foot = ("The stored ThetaData chain table has no quotes: all legs are modeled (Black-Scholes on the chain's IV); a model "
                "price is not a market price. " if from_chain else
                f"No live quotes at the Fetch: {'all' if b['source'] == 'model' else 'some'} legs are modeled (Black-Scholes on "
                "UW's IV); a model price is not a market price. ")
    foot += (f"Wing width from expected move ({num(w['em_points'])} pts @ IV {num(w['iv_used'], '{:,.2f}')}) on the {w['band']} "
             f"grid. {b['signal'].get('action')}" + (f" → target {num(b['signal']['target'])}" if b["signal"].get("target") else "")
             + ".")
    card["blocks"] = [
        _pairs(("Center (Pin) · Wing Width", f"{num(b['center_strike'])} · {num(b['wing_width'])}", ""),
               ("Net Credit", f"+{num(b['net_credit'])}", "pos"), ("Max Risk", num(b["max_risk"]), "neg"),
               ("Return on Risk", f"1 : {num(b['return_on_risk'], '{:,.2f}')}", ""), ("Net Theta /day", num(b["net_theta"]), ""),
               ("Breakevens", f"{num(b['lower_breakeven'])} – {num(b['upper_breakeven'])}", "")),
        _note(foot, "foot"),
        _fold("Leg quotes", [_table(["Action", "Type", "Strike", "Mid", "IV", "Θ /day"], [
            [_cell(x["action"], "neg" if x["action"] == "SELL" else "pos"), x["type"], num(x["strike"]), num(x["mid"], "{:,.2f}"),
             num(x["iv"], "{:,.1%}"), num(x["theta"], "{:,.1f}")] for x in b["legs"]])])]
    return card


def _structures(c: dict) -> dict | None:
    s, b, na, old = c["structures"], c["iron_butterfly"], c["iron_butterfly_na"], c["historical"].get("structures")
    if not (s or b or na or old or c["structures_na"]):
        return None
    blocks = []
    if old:
        blocks.append(_note("n/a (historical): The target expiry's option chain was fetched in a later session than this day, so "
                            "no structure is priced."))
    elif c["structures_na"]:
        blocks.append(_note(c["structures_na"]))
    elif s:
        blocks.append({"kind": "cards", "cards": [{
            "title": r["name"], "tag": r["family"],
            "legs": [{"t": x["text"], "tone": "pos" if x["long"] else "neg"} for x in r.get("leg_chips") or []],
            "blocks": [_pairs(("Net (SPX pts)", r["net"] + (f" no quote: {r['missing']}" if r["missing"] else ""), ""),
                              ("Max profit / max loss", f"{r['max_profit']} / {r['max_loss']}", ""), ("Breakevens", r["breakevens"], ""),
                              ("Reward / risk · XSP", f"{r['reward_risk']} · {r['xsp']}", ""))]} for r in s["rows"]]})
        blocks.append(_note(
            "Strikes are this week's band edges snapped to the 25-point grid; wings 50 points beyond the short leg; the debit "
            "spreads buy at the confirm level. Mid prices at expiry payoff, before fees and slippage. The report's entry, stop "
            "and sizing rules are not applied.", "foot"))
    if na and not b:
        blocks.append(_note(f"Iron Butterfly n/a: {na}."))
    if b:
        blocks.append({"kind": "cards", "cards": [_butterfly(b, c["iron_butterfly_signal"], bool(c["historical"].get("iron_butterfly")), c["from_chain"])]})
    return {"id": "g6", "title": "Trade structures" + (f" ({s['expiry']})" if s else ""),
            "label": s["label"] if s else "report structure · not advice", "blocks": blocks}


# ── the three charts of the position map ─────────────────────────────────────

def _map_chart(snapshot: dict) -> dict | None:
    """v1's position map, read off the figure v1 draws: its closes, axis, titles and labelled levels, and the zones."""
    fig = position_map.build(snapshot, include_tornado=False)
    if fig is None:
        return None
    lo, hi = fig.layout.yaxis.range
    trace = fig.data[0]
    notes = [a for a in fig.layout.annotations if a.yref == "paper"]
    levels = [{"label": a.text.split("<b>")[1].split("</b>")[0], "value": a.y} for a in fig.layout.annotations if a.yref == "y"]
    flip = (snapshot.get("levels") or {}).get("regime_threshold")
    env, em = snapshot.get("gex_envelope") or {}, expected_move.shown(snapshot)
    # ``said`` is the zone in the legend's words: the regime zones end at the drawing's edge and a band can end at its window's.
    zones = [] if flip is None else [
        {"name": "Above the flip", "lo": flip, "hi": hi, "tone": "pos", "back": None, "said": f"above {num(flip)}"},
        {"name": "Below the flip", "lo": lo, "hi": flip, "tone": "neg", "back": None, "said": f"below {num(flip)}"}]
    for key, name, tone in (("absorption", "Absorption band", "pos"), ("air_gap", "Air gap", "neg")):
        a, b = (env.get(key) or {}).get("lo"), (env.get(key) or {}).get("hi")
        if a is not None and b is not None and lo <= a < b <= hi:
            ends = env[key].get("window_ends") or []
            zones.append({"name": name, "lo": a, "hi": b, "tone": tone, "back": None,
                          "said": " – ".join(num(k) + (" (end of the window)" if k in ends else "") for k in (a, b))})
    if em:
        zones.append({"name": "One-day implied range", "lo": em["lower"], "hi": em["upper"], "tone": "amber", "back": 4,
                      "said": f"{num(em['lower'])} – {num(em['upper'])}"})
    closes = list(trace.close if trace.type == "candlestick" else trace.y)
    return {"kind": "map", "title": fig.layout.title.text, "lines": [n.text for n in notes], "lo": lo, "hi": hi,
            "dates": list(trace.x), "closes": closes, "levels": levels, "zones": zones}


def bars(title: str, rows: list[dict], levels: list[dict], unit: str = "") -> dict | None:
    """The strike chart of ``rows`` (``tornado.tornado_rows``); None without one. ``unit`` marks a single stock's chart: v1's words of
    dealer gamma are not said of it, and its strikes and levels keep their cents."""
    _, top = tornado.tornado_range(rows)
    if top is None:
        return None
    cap = top / 1.15
    marks = {True: "▸ ", False: "◂ "}
    return {"kind": "tornado", "title": title, "range": top,
            "strikes": [r["strike"] for r in rows], "values": [r["net_gamma"] for r in rows],
            "texts": [(marks[r["net_gamma"] > 0] if tornado.bar_value_and_overflow(r["net_gamma"], cap)[1] else "")
                      + compact(r["net_gamma"]) for r in rows],
            "levels": [{"label": e["label"], "value": e["value"]} for e in levels], **({"unit": unit} if unit else {})}


def _tornado_chart(snapshot: dict) -> dict | None:
    rows = tornado.tornado_rows(snapshot)
    levels = tornado._level_entries(snapshot, rows[0]["strike"], rows[-1]["strike"]) if rows else []
    return bars(f"Strike-Based Signed Net GEX — {snapshot.get('asof_date', '')}", rows, levels)


def _cumulative_chart(snapshot: dict) -> dict | None:
    fig = position_map.build_envelope_fig(snapshot)
    if fig is None:
        return None
    env = snapshot.get("gex_envelope") or {}
    marks = [{"label": f"{name} {edge}", "value": (env.get(key) or {}).get(part)}
             for key, name in (("absorption", "Absorption band"), ("air_gap", "Air gap")) for part, edge in (("lo", "from"), ("hi", "to"))]
    # A band that reaches the end of the drawing has no level there to mark.
    ends = [k for key in ("absorption", "air_gap") for k in (env.get(key) or {}).get("window_ends") or []]
    marks = [m for m in marks if m["value"] not in ends] + [{"label": "Zero crossing", "value": env.get("zero_crossing")}]
    return {"kind": "cumulative", "title": fig.layout.title.text, "strikes": list(fig.data[0].x), "values": list(fig.data[0].y),
            "levels": [m for m in marks if m["value"] is not None]}


def _map_group(snapshot: dict, c: dict) -> dict:
    chain, env = c["from_chain"], c["gex_envelope"]
    drawn, bars, line = _map_chart(snapshot), _tornado_chart(snapshot), _cumulative_chart(snapshot)
    walls = [[w["band"] + (" (Put Wall standard)" if w["band"] == "181-365" else ""), w["put_wall"], w["put_wall_net"],
              w["call_wall"], w["call_wall_net"]] for w in [*c["dte_band_walls"], *([c["target_walls"]] if c["target_walls"] else [])]]
    bands = [{"title": title, "tag": sub, "tone": tone, "value": env[key]["range"],
              "text": f"Net GEX {env[key]['net_gex']} · {env[key]['per_25pt']} hedge per 25 pt" + (f" · {env[key]['edge_note']}" if env[key]["edge_note"] else "")}
             for key, title, sub, tone in (
                 ("absorption", "Absorption Band", "(positive gamma — dealers trade against the move)", "pos"),
                 ("air_gap", "Air Gap", "(negative gamma — dealers trade with the move)", "neg"))]
    return {"id": "g6b", "title": "Position map and strike profile", "label": "", "fold": True, "blocks": [
        _head("SPX Option Position Map"), *([drawn] if drawn else []),
        *([_note(c["store_labels"]["candles"], "foot")] if c["store_labels"].get("candles") else []),
        _head("Net GEX Tornado — Strike Profile"), bars or _note("Tornado data unavailable for this snapshot."),
        _head("Liquidity Layer — Dealer Flow"), *([line] if line else []), {"kind": "bands", "rows": bands},
        _pairs(("Zero crossing within 5 % of the index:", env["zero_crossing"], "")),
        _note("Hedge per 25 pt = band Net GEX × (25 / spot × 100 %), the reports' formula; both in UW units, not dollars.", "foot"),
        _fold("DTE Band Walls", [_table(
            ["DTE Band", "Put Wall", "Put Wall Net GEX", "Call Wall", "Call Wall Net GEX"], walls,
            "Put Wall (main level) is taken from the 181-365 day band. The ALL row is the all-expiry max(+net) reference "
            f"({'ThetaData chain, our rule' if chain else 'UW gex-levels put_wall'}).")])]}


def _greeks(c: dict) -> dict:
    chain, cards = c["from_chain"], []
    for x in c["summary"]:
        delta = x.get("delta")
        cards.append({
            "title": x["title"], "tag": x["tag"], "legs": [],
            "badges": ([{"t": x["delta_text"], "tone": _sign(delta), "title": "vs previous report"}]
                       if delta is not None else []) + [{"t": x["signal"]["label"], "tone": _tone(x["signal"]["tone"])}],
            "blocks": [_note(x["narrative"]), _table(["Metric", "Current", "1D\u00a0Δ", "1W\u00a0Δ", "Context"], [
                [label, value, *(_cell(m["t"], _tone(m["tone"])) for m in moved), note]
                for (label, value, note), moved in zip(x["rows"], x["moved"])])]})
    blocks = [_head("Summary"), {"kind": "cards", "cards": cards}]
    book = c["dealer_book"]
    if c["historical"].get("dealer_book"):
        blocks.append(_note("n/a (historical): The option chains behind the dealer book were fetched in a later session than this day."))
    elif book:
        blocks.append(_fold("Dealer book", [
            _table(["Greek", "(a) long calls, short puts", "(b) short all"], [[r["label"], r["a"], r["b"]] for r in book["rows"]]),
            _pairs(("(a)", book["words_a"], ""), ("(b)", book["words_b"], "")),
            _note(f"Black-Scholes greeks (r = 0) from each {'ThetaData' if chain else 'UW'} contract's IV, summed over open "
                  f"interest: {book['contracts']} contracts, expiries {book['expiries']}. Which assumption holds is not known; the "
                  "reports show both.", "foot")]))
    blocks.append(_fold("Gamma flip methods", [_table(
        ["Method", "Flip", "Spot is", "Note"], [[m["method"], m["value"], m["side"], m["note"]] for m in c["flip_methods"]],
        ("The flip is our rule on the ThetaData chain, which has no volume flip." if chain else
         "UW does not document how it computes its gamma flip, and the open-interest and volume flips can differ.")
        + " The regime follows the open-interest flip; the other rows are cross-checks and do not vote. Put Wall uses the "
        + ("chain's" if chain else "UW") + " 181-365 day band.")]))
    blocks.append(_fold("Greek Relations — How They Interact", [
        {"kind": "chain", "rows": [{"icon": s["icon"], "label": s["label"], "text": s["english"]} for s in c["chain"]]},
        {"kind": "cards", "cards": [{
            "title": r["greek"], "tag": r["headline"], "legs": [],
            "blocks": [_note(r["english"]), *([_table([], [list(x) for x in r["row"]])] if r["row"] else [])]} for r in c["relations"]]}]))
    return {"id": "g7", "title": "7 · Greeks and the dealer book", "label": "", "fold": True, "blocks": blocks}


def _volatility_rows(c: dict) -> list[list]:
    old, rows, na = c["historical"], [], "n/a (historical)"
    vix, st, flow, book = c["vix"], c["straddle"], c["vega_flow"], c["vix_greeks"]
    if vix:
        parts = [("VIX", "vix"), ("· 9D", "vix9d"), ("· 3M", "vix3m"), ("· 6M", "vix6m"), ("· 1Y", "vix1y"), ("· VVIX", "vvix")]
        mode = vix.get("term_mode")
        slope = {"contango": " — short-dated calm, longer-dated more expensive (normal).",
                 "backwardation": " — near-term stress priced in (early warning).",
                 "front backwardation": (" — the next 9 days priced above the month while the 3M curve still slopes up (first sign "
                                         "of near-term stress).")}.get(mode, "")
        rows.append(["VIX family", " ".join(f"{name} {round(vix[k], 2)}" for name, k in parts if vix.get(k)),
                     f"Term structure is {mode or 'n/a'}" + (f" (IVTS {round(vix['ivts'], 4)})" if vix.get("ivts") else "") + slope])
    if st:
        rows.append(["Straddle expected move", na if old.get("straddle") else
                     f"±{num(st['points'], '{:,.1f}')} ({num(st['lower'])} – {num(st['upper'])})",
                     f"The {st['expiry']} at-the-money straddle at {num(st['strike'])} (UW quotes): the market's own expected move to "
                     "that expiry, beside the 1-sd move."])
    if flow:
        rows.append(["Directional vega flow", num(flow["dir_vega_flow"], "{:+,.0f}")
                     + (f" ({flow['buckets']} buckets)" if flow.get("buckets") else "") + (f" · {flow['verdict']}" if flow.get("verdict") else ""),
                     "Vega that changed hands today, cumulative. Its sign is the reading, not its size — and this is flow, not the net "
                     "vega sitting in the book."])
    if book:
        rows.append(["VIX option book", f"net vanna {num(book['net_vanna'], '{:+,.0f}')} · net charm {num(book['net_charm'], '{:+,.0f}')}"
                     + (f" ({book['expiries']} expiries)" if book.get("expiries") else ""),
                     "VIX's own dealer book. Only its vanna and charm are published by this provider, so its gamma levels are not shown."])
    if c["iv_rank"]:
        rows.append(["IV Rank (1Y)", na if old.get("iv_rank") else num(c["iv_rank"].get("iv_rank_1y"), "{:,.1f}%"),
                     "Where today's IV sits vs the past year; low = cheap options."])
    if c["skew"]:
        s = c["skew"]
        rows.append(["Skew (25Δ put − call IV)", na if old.get("skew") else " · ".join(
            f"{num(s.get(k), '{:.1%}')} ({name})" for k, name in (("put_bias_0dte", "0DTE"), ("put_bias_1m", "1M"), ("put_bias_3m", "3M"))),
            f"Cost of downside protection vs upside bets. {s.get('note') or ''}".rstrip()])
    if c["realized_vol"]:
        r = c["realized_vol"]
        rows.append(["Realized vs Implied", na if old.get("realized_vol") else
                     f"IV {num(r.get('implied_volatility'), '{:.1%}')}" + (f" (quoted {r['date']})" if r.get("date") else "")
                     + f" · RV {num(r.get('realized_volatility'), '{:.1%}')}" + (" (the 30 days after it)" if r.get("date") else ""),
                     "VRP posture: IV premium over realized = vol selling gets paid."])
    if c["vrp"]:
        rows.append(["Variance Risk Premium", na if old.get("vrp") else
                     f"{num(c['vrp'].get('risk_premium'), '{:.2%}')} (rank {num(c['vrp'].get('rank'), '{:,.2f}')})",
                     "Compensation for holding short vol; higher = richer sellers."])
    return rows


def _volatility(c: dict) -> dict:
    blocks = [_head("Volatility Board"), _note("What it tells you — whether implied vol is cheap or expensive, how the term structure "
                                               "slopes, and what the skew costs.")]
    rows = _volatility_rows(c)
    if rows:
        blocks.append(_table(["Metric", "Value", "Meaning"], rows))
        if c["tails"]:
            blocks.append(_table(["5-session move", "Implied probability", "Realized (stored closes)"],
                                 [[t["move"], t["implied"], t["realized"]] for t in c["tails"]],
                                 "Implied: normal on the 5-session log return, sigma = ATM IV nearest five sessions x sqrt(5/252). Realized: "
                                 "overlapping 5-session windows of the stored closes, a small sample."))
    else:
        blocks.append(_note("Volatility data unavailable for this snapshot."))
    if c["store_labels"].get("vix"):
        blocks.append(_note(c["store_labels"]["vix"], "foot"))
    blocks.append(_head("Vol Term Structure"))
    if c["vol_term"] and c["historical"].get("vol_term"):
        blocks.append(_note("n/a (historical): The term structure was fetched in a later session than this day."))
    elif c["vol_term"]:
        blocks.append(_table(["Expiry", "DTE", "IV", "Implied move"], [
            [str(v["expiry"]), v["dte"], v["volatility"], v["implied_move_perc"]] for v in c["vol_term"]]))
    else:
        blocks.append(_note("Vol term structure unavailable."))
    return {"id": "g8", "title": "8 · Volatility", "label": "", "fold": True, "blocks": blocks}


def _prediction(c: dict) -> list:
    p = c["prediction"]
    if not p.get("bias"):
        return []
    bias, confidence = p["bias"], p.get("confidence")
    tone = "pos" if bias.startswith("BULLISH") else "neg" if bias.startswith("BEARISH") else ""
    facts = [("Active Pin", p.get("active_pin"), "", " ⚑" if p.get("pin_flag") == "EXPIRING_PIN_FLIP" else ""),
             ("Accel Trigger", p.get("upside_trigger"), "> ", ""), ("Bounce Floor", p.get("downside_floor"), "", "")]
    decays = [("WALL_DECAYING" == d["flag"], d) for d in (p.get("divergence") or [])[:4]]
    return [
        {"kind": "bias", "text": f"EXPECTED DIRECTION: {bias}" + (f" ({confidence}% Conf)" if confidence is not None else ""), "tone": tone,
         "facts": [{"label": k, "value": f"{a}{num(v)}{z}"} for k, v, a, z in facts if v is not None]},
        *([_note(c["pin_line"], "foot")] if c["pin_line"] else []),
        _table(["Scenario", "Trigger Level", "Dealer Hedging Action", "Target Zone"],
               [[str(s["name"]), str(s["trigger"]), str(s["hedging"]), str(s["target"])] for s in p.get("scenarios") or []]),
        *([_pairs(*((f"{num(d['strike'])} {d['side']}:", f"{'DECAYING' if fades else 'FORTIFYING'} (OI: {compact(d['gex_oi'])} | "
                     f"Vol: {compact(d['gex_vol'])})", "amber" if fades else "neg") for fades, d in decays))] if decays else []),
        *([_note(f"ⓘ {p['note']}", "foot")] if p.get("note") else [])]


def _flow(c: dict) -> dict:
    blocks, signal, v, m = [], c["flow_signal"], c["options_volume"], c["signal_matrix"]
    if c["session_flow"]:
        keys = ("expiry", "net_gex", "hedge_50pt", "net_charm", "net_vanna", "effect")
        blocks += [_head("Session hedge flow"), _table(
            ["Expiry (session)", "Net gamma", "Hedge per 50 pt", "Net charm", "Net vanna", "Effect"],
            [[str(r[k]) for k in keys] for r in c["session_flow"]],
            f"Each session's expiring book through the target day ({'ThetaData chain' if c['from_chain'] else 'UW greek exposure'} by "
            "expiry). Charm sign caveat applies. Expiring open interest is not shown yet.")]
    if signal:
        blocks += [_head("Volume & Flow Confluence Analysis"),
                   {"kind": "bias", "text": signal["label"], "tone": _tone(signal["tone"]), "facts": []}, _note(signal["narrative"])]
    blocks.append(_head("Options Volume & P/C"))
    if v and c["historical"].get("options_volume"):
        blocks.append(_note("n/a (historical): Options volume was fetched in a later session than this day."))
    elif v:
        blocks += [_note("What it tells you — whether options flow is protective (put-heavy) or directional, and how rich the premium is."),
                   _table(["Metric", "Value"], [list(r) for r in v])]
    else:
        blocks.append(_note("Options volume data unavailable."))
    blocks += [_head("Cross-Signal Synthesis"), _pairs(("Stance:", m["stance"], _tone(m["tone"]) if m["tone"] in ("green", "red") else "",
                                                               f" · {m['summary']}")),
               _table(["Signal", "Lean"], [[r["title"], _cell(r["label"], _tone(r["tone"]))] for r in m["rows"]]), *_prediction(c)]
    return {"id": "g9", "title": "9 · Flow", "label": "", "fold": True, "blocks": blocks}


def _cot(c: dict) -> list:
    cot = c["cftc"]
    if not cot:
        return [_note(c["store_notes"].get("cftc") or "CFTC COT data unavailable.")]
    label = c["store_labels"].get("cftc")
    gap = cot.get("change_gap")
    return [_note("What it tells you — how big players (asset managers, leveraged funds, dealers) are positioned; weekly-delayed but regular."),
            _note(f"Report date {cot.get('report_date') or 'n/a'} · Open interest {num(cot.get('open_interest'))}"
                  + (f" · {label}" if label else ""), "foot"),
            _table(["Group", "Long", "Short", "Net", "Weekly Δ long"], [
                [r["group"], num(r["long"]), num(r["short"]), _cell(num(r["net"], "{:+,.0f}"), "pos" if (r["net"] or 0) >= 0 else "neg"),
                 "n/a (gap)" if gap and r["change"] is None else num(r["change"], "{:+,.0f}")] for r in cot["rows"]])]


def _trend(t: dict) -> list:
    words = _note("What it tells you — one week's hedging direction can mislead; the trend only shows over consecutive weeks. This is the "
                  "summed call and put delta across every expiry, at each week's last close.")
    if not t["rows"]:
        return [words, _note("No weekly close stored before this day yet, so there is no weekly trend to show.")]
    went = f"; over this window the total went {t['direction']}" if t["direction"] else ""
    return [words, _table(["Week's close", "Call + put delta"], [[str(r["date"]), num(r["net_delta"])] for r in t["rows"]],
                          f"{t['have']} of {t['want']} weekly closes stored{went}. The board keeps one row per rendered day and the provider "
                          "does not serve old days, so the table fills forward one row a week.")]


def _positioning(c: dict) -> dict:
    share, pain, n = c["front_share"], c["max_pain"], c["max_pain_count"]
    blocks = [_pairs(("Front-expiry share of Net GEX —", f"{share['share']} ({share['expiry']}: {share['front']} of {share['total']})", ""))
              ] if share else []
    blocks.append(_head("Max Pain"))
    if pain and c["historical"].get("max_pain"):
        blocks.append(_note("n/a (historical): Max pain was fetched in a later session than this day."))
    elif pain:
        blocks += [_note("What it tells you — the strike where the most options expire worthless; a structural gravity center, NOT a "
                         "directional signal."),
                   _table(["Expiry", "Max Pain", "% from Spot"], [[str(m["expiry"]), m["max_pain"], m["distance_pct"]] for m in pain],
                          f"{n['below']} below spot · {n['above']} above" + (f" · {n['at']} at spot" if n["at"] else "") if n else "")]
    else:
        blocks.append(_note("Max pain data unavailable."))
    blocks += [
        _head("Expiry Distribution"), _table(["Expiry", "DTE", "Band", "Net GEX", "Net DEX"], [
            [str(e[k]) for k in ("expiry", "dte", "band", "net_gex", "net_dex")] for e in c["summary_expiry"]]),
        _head("CFTC COT — E-mini S&P 500 (TFF)"), *_cot(c), _head("Net Delta — Weekly Trend"), *_trend(c["net_delta_trend"]),
        _head("Level Migration vs Prior Snapshot"), _table(["Level", *c["migration_days"], "Δ"], [
            [m["level"], num(m["now"]), num(m["prev"]), num(m["delta"], "{:+,.1f}")] for m in c["migration"]])
        if c["migration_days"] else _note(c["no_migration"]),
        _head("Top-10 GEX Strikes"), _table(["#", "Strike", "Net GEX", "Gamma-Flip Side"], [
            [str(i), str(int(round(t["strike"], 0))), _cell(num(t["net_gex"], "{:+,.1f}"), "pos" if t["net_gex"] >= 0 else "neg"), t["side"]]
            for i, t in enumerate(c["top_gex"], 1)])]
    return {"id": "g10", "title": "10 · Positioning", "label": "", "fold": True, "blocks": blocks}


def _reference(c: dict) -> dict:
    h, blocks = c["how_to_read"], []
    if c["vol_calendar"]:
        blocks += [_head("Volatility calendar to the target day"), _table(["When (Amsterdam)", "Event", "Prior", "Forecast"], [
            [str(e["local"]), _cell(f"{e['event']} high impact", "amber") if e.get("high_impact") else str(e["event"]),
             str(e.get("prev") or ""), str(e.get("forecast") or "")] for e in c["vol_calendar"]])]
    blocks += [
        _fold("Details", [_table(["Level", "Value", "Reference Type", "Method / Disclosure"],
                                 [[r["level"], r["value"], r["ref"], r["method"]] for r in c["details"]])]),
        _fold("How to read this map (Gamma)", [
            {"kind": "list", "items": [
                f"Call Wall ({h['call_wall']}): magnetic ceiling — dealers may sell into rallies (take-profit zone).",
                f"Put Wall ({h['put_wall']}): trampoline floor — dealers may buy into dips (bounce zone)."]},
            _note(f"Gamma Flip ({h['flip']}) — the volatility turning point:"),
            {"kind": "scale", "rows": [["ABOVE FLIP LEVEL", "Positive Gamma Zone", "Volatility Suppressed (Calm)"],
                                       ["GAMMA FLIP LEVEL", "The Volatility Turning Point"],
                                       ["BELOW FLIP LEVEL", "Negative Gamma Zone", "Volatility Accelerated (Wild)"]]},
            {"kind": "list", "items": [
                "Crossing below the flip -> Danger zone: reduce position sizes, expect wider price swings, or buy protective puts.",
                "Crossing above the flip -> Safety zone: expect steady, grinding upward movement with low volatility."]}]),
        _fold("Delta Map — Walkthrough", [{"kind": "list", "items": list(c["walkthrough"])}])]
    return {"id": "g11", "title": "11 · Calendar and reference", "label": "", "fold": True, "blocks": blocks}


# ── the answers ──────────────────────────────────────────────────────────────

def _stored_snapshot(day: str) -> dict | None:
    """The snapshot v1's page of ``day`` was drawn from, or None when the cache holds none that can be read."""
    try:
        return json.loads(_snapshot_file(day).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _snapshot_file(day: str):
    return run.DATA_ROOT / "parsed" / day / "snapshot.json"


def stamp(day: str) -> tuple | None:
    """Changes when a Fetch or v1's Refresh writes the day's snapshot again: the cache is no data file of the dashboard."""
    try:
        st = _snapshot_file(day).stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _rebuilt(day: str) -> dict:
    """The stored day's snapshot as v1's Refresh builds it (``run.build_day``), without its files."""
    effective, snapshot, _ = run._rebuilt(day)
    snapshot["historical_live_files"] = run._historical_live_files(effective)
    return snapshot


def page(snapshot: dict, prev_snapshot: dict | None = None) -> dict:
    """v1's page of ``snapshot``: every sentence and number it prints, in its order."""
    c = render.build_context(snapshot, prev_snapshot, data_root=run.DATA_ROOT)
    head = c["header"]
    groups = [_close_check(c), _glance(snapshot, c), _regime(c), _scenarios(c), _week(c), _expiry_group(snapshot, c), _grid_group(snapshot, c), _structures(c), _map_group(snapshot, c), _greeks(c),
              _volatility(c), _flow(c), _positioning(c), _reference(c)]
    return {
        "day": head["report_date"], "from_chain": c["from_chain"],
        "banners": [t for t in (plain(provider_health_html(snapshot.get("provider_health"))), c["quality_notice"]) if t],
        "builder": c["builder_line"] or "", "title": "SPX Gamma",
        "chips": [{"t": x["text"], "tone": _tone(x["tone"])} for x in c["chips"]],
        "line": (f"{head['ticker']} · Price {head['price_source']} · Report date {head['report_date']} · Sessions {head['sessions']} · "
                 f"Last sync: {head['last_sync']} EOD · {head['source']}"),
        "help": [plain(render.HELP.split("</summary>")[1].split("<b>Fetch</b>")[0]), REFRESH_WORDS],
        "groups": [{"fold": False, **g} for g in groups if g], "footer": c["footer"], "source": head["source"],
    }


def _drawn(day: str, snapshot: dict) -> dict:
    return page(snapshot, run._load_prev_snapshot(run.DATA_ROOT, snapshot.get("asof_date") or day, run.day_source(snapshot)))


def newest() -> str | None:
    """The day v1's page opens on: the newest built one, else the newest stored."""
    return (store.latest() or {}).get("asof_date") or store.latest_day()


def answer(day: str | None = None, rebuild: bool = False) -> dict | None:
    """The page of ``day`` (the newest without one); None for a day neither the cache nor the store holds.

    As v1 does it: the newest day is drawn from its last snapshot, any other is built from the stored day with today's
    code and today's stored inputs, because its file can be as old as its Fetch. A snapshot this code cannot read is built
    again too. ``FileNotFoundError`` when a stored day's chain cannot be read."""
    day = day or newest()
    if day is None:
        return {"ok": True, "day": None, "message": EMPTY}
    stored, body, built = store.has_day(day), None, STORED
    snapshot = None if (rebuild and stored) or day != newest() else _stored_snapshot(day)
    if snapshot is not None:
        try:
            body = _drawn(day, snapshot)
        except (KeyError, TypeError, ValueError, AttributeError):       # an older build's snapshot
            if not stored:
                raise
    if body is None:
        if not stored:
            return None
        body, built = _drawn(day, _rebuilt(day)), REBUILT
    out = {"ok": True, "built_from": built, "newest": newest(), **body}
    # v1's page is text; a JSON answer that holds a NaN cannot be read at all.
    return json.loads(json.dumps(out, default=str), parse_constant=lambda _: None)


def days(today: date | None = None) -> dict:
    """v1's calendar: the weekdays of the last weeks, each with its gamma sign, and whether v2 can open it."""
    today, rows = today or date.today(), store.gex_days()
    kept = set(store.stored_days())
    out = []
    for back in range(CALENDAR_DAYS, -1, -1):
        d = today - timedelta(days=back)
        if d.weekday() > 4:
            continue
        iso, r = d.isoformat(), rows.get(d.isoformat())
        net = (r or {}).get("net_gex_oi")
        up = r is not None and ((r.get("source_chip") or "").upper() == "POSITIVE" or (net or 0) > 0)
        out.append({"day": iso, "weekday": d.weekday(), "stored": iso in kept, "tone": "" if r is None else "pos" if up else "neg",
                    "title": "" if r is None else
                    f"{iso} · Net GEX {'n/a' if net is None else math.floor(net + 0.5)} · {r.get('regime') or ''}"})
    return {"ok": True, "days": out}
