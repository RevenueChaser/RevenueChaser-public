"""The ``fund-matrix`` v2 part: every scanned name's rule inputs, so the page can count the funnel at any threshold.

Plan: claude-coordinator ``repos/revenuechaser/board_fundamentals/plans/2026-12-11_0010_live-funnel-and-saved-thresholds-plan.md``
section 1, with the Grok corrections of section 8 (rounding direction, measured size).

Column form, one entry per scanned name (by ticker), the same index everywhere::

    {"n": 2248, "tickers": [...], "exit": "kkmjn...",
     "rules": {"ro40": {"s": "vvan...", "a": [41.2, ...]}, ..., "above_200d": {"s": "PFn..."}},
     "rev_growth_ttm": {"s": ..., "a": [...]}, "roic": {"s": ..., "a": [...]}}

``exit`` is the scan's own verdict: ``k`` a card, ``m`` Momentum only, ``j`` not judged, ``n`` passed nothing.
A state is ``v`` (a usable value: compare ``a`` with the threshold), ``P`` / ``F`` (a fixed pass or fail with no
number), ``n`` (no input) or ``a`` (set aside by the scan whatever the threshold; the value stays in ``a`` for
display). Every set-aside reason here reads no slider key, so the states hold at any threshold.

Values are rounded away from the pass side (Grok correction 1): floor for a ``>=`` or ``<`` rule, ceiling for a
``>`` rule, so a rounded value never clears a line the raw value does not (0.1996 never ships as 0.200).
"""
from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from . import config
from . import screeners

# (key, decimals, direction): the rule's comparison decides the rounding direction.
_GE, _LT, _GT = "ge", "lt", "gt"
_DIGITS = {"ro40": (1, _GE), "rev_growth_ttm": (3, _GE), "roic": (3, _GE), "gross_margin": (3, _GE),
           "net_debt_ebitda": (2, _LT), "near_52w_high": (3, _GE), "rs_6m": (3, _GT)}


def shown(key: str, value) -> float | None:
    """``value`` rounded for the part, away from the pass side of ``key``'s rule."""
    if value is None:
        return None
    digits, op = _DIGITS[key]
    mode = ROUND_CEILING if op == _GT else ROUND_FLOOR
    return float(Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-digits), rounding=mode)) + 0.0  # no -0.0


def _num(key: str, value) -> tuple[str, float | None]:
    return ("n", None) if value is None else ("v", shown(key, value))


def states(m: dict) -> dict[str, tuple[str, float | None]]:
    """One name's state and value per matrix column, read off the same inputs ``screeners.evaluate_*`` read."""
    mark = screeners.data_mark(m)
    old = bool(m.get("old_period"))
    rev = m.get("ttm_revenue")
    micro = rev is not None and rev < config.DISTORTED_REV_MIN

    ro40 = m.get("ro40")
    basis = m.get("ro40_basis") or ""
    st, val = _num("ro40", ro40)
    if ro40 is not None and ("EBITDA" in basis or abs(ro40) > config.RO40_BARRIER or mark):
        st = "a"

    growth = _num("rev_growth_ttm", m.get("rev_growth_ttm"))
    if mark and growth[0] == "v":
        growth = ("a", growth[1])
    roic = _num("roic", m.get("roic"))
    if old and roic[0] == "v":
        roic = ("a", roic[1])
    gm = _num("gross_margin", m.get("gross_margin"))
    if (micro or old) and gm[0] == "v":
        gm = ("a", gm[1])

    nde, net_cash = m.get("net_debt_ebitda"), m.get("net_cash")
    if nde is None and net_cash is True:
        lev = ("P", None)
    elif nde is None and net_cash is False:
        lev = ("F", None)
    else:
        lev = _num("net_debt_ebitda", nde)
    if old:
        lev = ("a", lev[1])

    above = m.get("above_200d")
    return {
        "ro40": (st, val),
        "rev_growth_ttm": growth,
        "roic": roic,
        "gross_margin": gm,
        "net_debt_ebitda": lev,
        "near_52w_high": _num("near_52w_high", m.get("dist_52w_pct")),
        "rs_6m": _num("rs_6m", m.get("rs_6m")),
        "above_200d": ("n", None) if above is None else ("P" if above is True else "F", None),
    }


_RULES = ("ro40", "gross_margin", "net_debt_ebitda", "near_52w_high", "rs_6m")
_HALVES = ("rev_growth_ttm", "roic")


def build(rows: list[tuple[str, dict, str]]) -> dict:
    """The part from ``(ticker, metrics, exit)`` per scanned name, in the order given."""
    cols: dict[str, tuple[list[str], list]] = {k: ([], []) for k in (*_RULES, *_HALVES, "above_200d")}
    for _, m, _ in rows:
        for key, (st, val) in states(m).items():
            cols[key][0].append(st)
            cols[key][1].append(val)

    def col(key: str, with_values: bool = True) -> dict:
        s, a = cols[key]
        return {"s": "".join(s), "a": a} if with_values else {"s": "".join(s)}

    return {
        "n": len(rows),
        "tickers": [t for t, _, _ in rows],
        "exit": "".join(e for _, _, e in rows),
        "rules": {**{k: col(k) for k in _RULES}, "above_200d": col("above_200d", with_values=False)},
        **{k: col(k) for k in _HALVES},
    }


def thresholds() -> dict:
    """The seven slider thresholds this scan ran with (the page's slider start; ``DIST_52W_MAX`` on its config
    scale, the page shows ``1 - DIST_52W_MAX``)."""
    return {"RO40_MIN": config.RO40_MIN, "GROWTH_MIN": config.GROWTH_MIN, "ROIC_MIN": config.ROIC_MIN,
            "GM_MIN": config.GM_MIN, "ND_EBITDA_MAX": config.ND_EBITDA_MAX, "DIST_52W_MAX": config.DIST_52W_MAX,
            "RS_6M_MIN": config.RS_6M_MIN}
