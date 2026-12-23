"""Net gamma, vega and vanna exposure by strike x expiry of one stored chain (#1842).

Signs are a convention, not known positions: calls count positive and puts negative (``core/gex.py``). Every figure
is ``greek x open interest`` with the 100-share multiplier inside its unit. A contract without the input a measure
needs is skipped and counted, never read as 0.
"""
from __future__ import annotations

import math

from . import config, uw_chain


def _d1(c: dict, spot: float, years: float) -> tuple[float, float]:
    """``(d1, sigma sqrt T)`` at the rate our stored IV was solved with (``alpaca_chain.ours``). A vendor's IV (old UW
    sessions, a ThetaData contract without a mid) was solved on its own rate, so vega and vanna are approximate there."""
    st = c["iv"] * math.sqrt(years)
    return (math.log(spot / c["strike"]) + config.RISK_FREE_RATE * years) / st + st / 2, st


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def gamma(c: dict, spot: float, years: float) -> float:
    return c["gamma"] * spot * spot


def vega(c: dict, spot: float, years: float) -> float:
    return spot * _pdf(_d1(c, spot, years)[0]) * math.sqrt(years)


def vanna(c: dict, spot: float, years: float) -> float:
    d1, st = _d1(c, spot, years)
    return -_pdf(d1) * (d1 - st) / c["iv"] * spot


#: ``(key, label, unit, the contract field it needs, exposure of one unit of open interest)``. The page draws one
#: switch button and one table per entry.
MEASURES = (
    ("gamma", "Gamma", "$ of stock to trade per 1% move in the share price", "gamma", gamma),
    ("vega", "Vega", "$ of option value per 1 point of implied volatility", "iv", vega),
    ("vanna", "Vanna", "$ of delta per 1 point of implied volatility", "iv", vanna),
)


def _measure(chains: list[tuple[int, list[dict]]], spot: float, need: str, fn) -> dict:
    """One measure over ``chains`` (``(dte, contracts with open interest)`` per expiry)."""
    nets: list[dict[float, float]] = []
    used = oi_all = oi_used = 0
    for dte, contracts in chains:
        net: dict[float, float] = {}
        for c in contracts:
            oi_all += c["open_interest"]
            value = c.get(need)
            if value is None or value < 0 or (need == "iv" and value == 0):
                continue
            used += 1
            oi_used += c["open_interest"]
            sign = 1 if c["option_type"] == "C" else -1
            net[c["strike"]] = net.get(c["strike"], 0.0) + sign * c["open_interest"] * fn(c, spot, dte / 365)
        nets.append(net)

    # Leaders, totals and shares use every strike; only the rows drawn are cut.
    leaders = [max(((k, v) for k, v in net.items() if v), key=lambda kv: (abs(kv[1]), -abs(kv[0] - spot), -kv[0]),
                   default=None) for net in nets]
    gross: dict[float, float] = {}
    for net in nets:
        for k, v in net.items():
            gross[k] = gross.get(k, 0.0) + abs(v)
    shown = set(sorted(gross, key=lambda k: (-gross[k], k))[:config.MAP_STRIKES]) | {ld[0] for ld in leaders if ld}
    total = sum(gross.values())
    return {
        "rows": [{"strike": k, "cells": [net.get(k) for net in nets]} for k in sorted(shown, reverse=True)],
        "totals": [sum(net.values()) if net else None for net in nets],
        "leaders": leaders,
        "strikes_total": len(gross),
        "gross_share": sum(gross[k] for k in shown) / total if total else None,
        "contracts_used": used,
        "oi_unused_share": 1 - oi_used / oi_all if oi_all else None,
    }


def build(contracts: list[dict], picked: list[dict], spot: float | None, asof: str) -> dict | None:
    """The map of the ``picked`` contracts' expiries (``engine.pick_expiries``) out of the whole chain; None without a
    spot or a picked expiry. It does not depend on the fit."""
    if not spot or spot <= 0 or not picked:
        return None
    by_expiry: dict[str, list[dict]] = {}
    for c in picked:
        by_expiry.setdefault(c["expiry"], []).append(c)
    expiries, chains, dropped, no_oi = [], [], set(), 0
    for expiry in sorted(by_expiry):
        chain, roots = uw_chain.one_root(by_expiry[expiry])
        dropped.update(roots)
        chain = [c for c in chain if c["strike"] > 0]
        held = [c for c in chain if c.get("open_interest") is not None]
        no_oi += len(chain) - len(held)
        dte = uw_chain.dte(asof, expiry)
        expiries.append({"date": expiry, "dte": dte})
        chains.append((dte, held))
    oi_all = sum(c.get("open_interest") or 0 for c in contracts)
    return {
        "spot": spot, "expiries": expiries,
        "expiries_total": len({c["expiry"] for c in contracts}),
        "oi_share": sum(c.get("open_interest") or 0 for c in picked) / oi_all if oi_all else None,
        "contracts": sum(len(held) for _, held in chains) + no_oi, "no_oi": no_oi, "roots_dropped": sorted(dropped),
        "measures": [{"key": key, "label": label, "unit": unit, "needs": need, **_measure(chains, spot, need, fn)}
                     for key, label, unit, need, fn in MEASURES],
    }
