"""Gamma exposure from a chain we own (lane A of #1431): the profile without a vendor exposure payload.

``core/gex_profile.py`` reads UW's ready-made per-strike exposures. This module computes the same numbers
from a plain chain — strike, right, open interest, contract gamma and a spot — which is what IBKR gives us
after Unusual Whales ends on 6 December 2026.

**Measured, session 2026-11-20** (read-only, no new UW call; 65 names, 9,010 strike rows of the serving
store): UW's own ``call_gamma_oi`` / ``put_gamma_oi`` equal ``gamma * open_interest * spot ** 2`` exactly,
the put side carried negative — the dollar-gamma-per-1 %-move convention
``module_spx_gamma/dealer_book.py`` already uses (``oi * 100 * gamma * spot ** 2 * 0.01``). So the exposure
side of this module is parity with UW, not an approximation.

The three levels are **ours**. Fed UW's own per-strike exposures, UW's written wall and flip rules do not
reproduce UW's own ``gex-levels`` answer for the same session: call wall 3/65 exact, put wall 12/65, flip
0/65 (median error 31 % of spot). Side-only concentration comes closest — put wall 28/65 exact, median
error 0.62 % of spot; call wall 10/65, 5.74 % — so that is the rule here.
shortcut: UW's `gex-levels` numbers are not reproducible from any basis we hold, so these levels are our
own rule and not a reproduction; revisit only if a vendor level source replaces UW.

Every row given is summed, so an expiry window is the caller's filter, not an argument here.
"""
from __future__ import annotations

import math

import numpy as np

from .config import to_float
from .gex_profile import cumulative_crossings, nearest_crossing

CALL, PUT = "call", "put"
FLIP_RANGE = 0.10                  # the zero-gamma sweep covers spot +-10 %
FLIP_STEPS = 80
MIN_YEARS = 0.25 / 365.0


def bs_gamma(s: float, k: float, t: float, iv: float) -> float:
    """Black-Scholes gamma of one contract, r = 0."""
    sd = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * iv * iv * t) / sd
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2.0 * math.pi) * s * sd)


def zero_gamma(book: list[tuple[float, float, float, float]], spot: float) -> list[float]:
    """Spot levels where the book's dealer gamma changes sign, nearest to ``spot`` first (#2445, avo "A").

    ``book`` is ``(strike, years, iv, signed OI)``, calls positive and puts negative. The book is re-priced at each
    spot of a +-10 % sweep (Black-Scholes gamma x S^2); the zeros are interpolated between grid points. A cumulative
    crossing over strikes never crosses when the book is short gamma at every strike, so this is the flip.
    """
    if not book or not spot:
        return []
    grid = [spot * (1 - FLIP_RANGE + 2 * FLIP_RANGE * i / FLIP_STEPS) for i in range(FLIP_STEPS + 1)]
    k, t, iv, w = np.array(book, dtype=float).T
    sd = iv * np.sqrt(t)
    prof = []
    for s in grid:                                                     # ``bs_gamma`` over the whole book at once
        d1 = np.log(s / k) / sd + 0.5 * sd
        gamma = np.exp(-0.5 * d1 * d1) / sd
        prof.append((s, float((w * gamma).sum()) / math.sqrt(2.0 * math.pi) * s))
    if all(g == 0 for _, g in prof):
        return []                     # gamma underflowed everywhere (strikes far off): no level, not spot
    out = []
    for (s0, g0), (s1, g1) in zip(prof, prof[1:]):
        if g0 == 0:
            out.append(s0)
        elif g1 != 0 and (g0 < 0) != (g1 < 0):   # an exact zero at s1 is the next step's, counted once
            out.append(s0 + (s1 - s0) * (-g0) / (g1 - g0))
    return sorted(out, key=lambda x: abs(x - spot))


def _book(rows: list[dict]) -> list[tuple[float, float, float, float]]:
    """``zero_gamma``'s book from rows carrying ``iv`` and ``years``; a row missing one is left out, never 0."""
    book = []
    for r in rows:
        strike, iv, oi, years = (to_float(r.get(k)) for k in ("strike", "iv", "open_interest", "years"))
        side = (r.get("option_type") or "").lower()
        if not strike or strike <= 0 or not iv or iv <= 0 or not oi or years is None or side not in (CALL, PUT):
            continue
        book.append((strike, max(years, MIN_YEARS), iv, oi if side == CALL else -oi))
    return book


def strike_exposure(rows: list[dict], spot: float | None) -> list[dict]:
    """Per-strike dollar gamma exposure per 1 % move, in UW's signs: calls positive, puts negative.

    ``rows`` carry ``strike``, ``option_type`` (``call``/``put``), ``gamma`` and ``open_interest``
    (``option_eod``'s own column names). A row missing any of them is skipped, never counted as 0.
    """
    spot = to_float(spot)
    if not rows or not spot:
        return []
    agg: dict[float, dict] = {}
    for r in rows:
        strike = to_float(r.get("strike"))
        gamma = to_float(r.get("gamma"))
        oi = to_float(r.get("open_interest"))
        side = (r.get("option_type") or "").lower()
        if strike is None or gamma is None or oi is None or side not in (CALL, PUT):
            continue
        row = agg.setdefault(strike, {"strike": strike, "call": 0.0, "put": 0.0})
        row[side] += gamma * oi * spot * spot * (1.0 if side == CALL else -1.0)
    out = sorted(agg.values(), key=lambda r: r["strike"])
    for row in out:
        row["net"] = row["call"] + row["put"]
    return out


def chain_profile(rows: list[dict], spot: float | None) -> dict:
    """The exposure profile and its three levels; ``{}`` without usable rows or a spot.

    ``call_wall`` is the strike above spot with the largest call exposure, ``put_wall`` the strike below
    with the largest put exposure. ``flip`` is the zero-gamma level nearest spot (:func:`zero_gamma`) when rows carry
    ``iv`` and ``years`` (``flip_method`` ``repriced``; None when no zero lies in the sweep), else the zero crossing
    of cumulative net exposure nearest spot (``cumulative``). A level with no strike on its side of spot stays None.
    """
    strikes = strike_exposure(rows, spot)
    if not strikes:
        return {}
    spot = to_float(spot)
    above = [r for r in strikes if r["strike"] > spot]
    below = [r for r in strikes if r["strike"] < spot]
    book = _book(rows)
    if book:
        zeros = zero_gamma(book, spot)
        flip, method = (zeros[0] if zeros else None), "repriced"
    else:
        flip = nearest_crossing(cumulative_crossings([(r["strike"], r["net"]) for r in strikes]), spot)
        method = "cumulative"
    return {
        "strikes": strikes,
        "spot": spot,
        "call_wall": max(above, key=lambda r: r["call"])["strike"] if above else None,
        "put_wall": min(below, key=lambda r: r["put"])["strike"] if below else None,
        "flip": flip,
        "flip_method": method,
    }
