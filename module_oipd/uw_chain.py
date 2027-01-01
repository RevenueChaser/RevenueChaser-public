"""Map Unusual Whales option-contract rows into the OIPD chain inputs.

The UW ``/option-contracts`` row is one contract: ``option_symbol`` (OCC),
``nbbo_bid``/``nbbo_ask``, ``last_price``, ``implied_volatility``,
``open_interest``, ``volume``, ``delta`` and ``last_tape_time``. This module
turns those into typed dicts, picks a sensible set of expiries from the
``/expiry-breakdown`` payload, and infers each expiry's forward from put-call
parity (the same convention OIPD uses — no dividend/borrow model required).
"""
from __future__ import annotations

import math
from datetime import date as _date
from datetime import datetime, timedelta

import numpy as np

from revenuechaser.core import calendar
from revenuechaser.core.config import to_float
from revenuechaser.core.options import parse_option_symbol

from . import opd_math


def dte(asof: str, expiry: str) -> int | None:
    """Whole days from ``asof`` to ``expiry`` (ISO strings); None when unparsable."""
    try:
        return (_date.fromisoformat(expiry) - _date.fromisoformat(asof)).days
    except (ValueError, TypeError):
        return None


def mid_price(bid: float | None, ask: float | None,
              last: float | None) -> float | None:
    """NBBO mid when both sides are live, else the last traded price."""
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return (bid + ask) / 2.0
    if last is not None and last > 0:
        return last
    return None


def map_rows(rows: list[dict]) -> list[dict]:
    """Normalise UW contract rows; unparsable symbols and unpriced rows drop out."""
    out: list[dict] = []
    for r in rows or []:
        sym = parse_option_symbol(r.get("option_symbol") or "")
        if sym is None:
            continue
        bid = to_float(r.get("nbbo_bid"))
        ask = to_float(r.get("nbbo_ask"))
        last = to_float(r.get("last_price"))
        mid = mid_price(bid, ask, last)
        out.append({
            "option_symbol": r.get("option_symbol"),
            "root": sym["root"],
            "expiry": sym["expiry"],
            "option_type": sym["type"],
            "strike": sym["strike"],
            "bid": bid, "ask": ask, "last_price": last, "mid": mid,
            "iv": to_float(r.get("implied_volatility")),
            "open_interest": to_float(r.get("open_interest")),
            "volume": to_float(r.get("volume")),
            "delta": to_float(r.get("delta")),
            "gamma": to_float(r.get("gamma")),
            "tape_time": r.get("last_tape_time"),
        })
    return out


def parse_instant(ts) -> datetime | None:
    """Parse an RFC-3339 / ISO-8601 timestamp with timezone (or tz-aware ``datetime``) into an aware ``datetime``.
    Fractions past 6 digits (Alpaca stamps nanoseconds) are cut; missing, naive or unparseable values return None."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo is not None else None
    if not isinstance(ts, str):
        return None
    s = ts.strip()
    if not s:
        return None
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    if "." in s:
        head, _, rest = s.partition(".")
        n = 0
        while n < len(rest) and rest[n].isdigit():
            n += 1
        digits, tz = rest[:n], rest[n:]
        if not digits:
            return None
        s = f"{head}.{digits[:6]}{tz}"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def map_quote_rows(rows: list[dict]) -> list[dict]:
    """Normalise ``option_quote`` rows (Alpaca or ThetaData, from the row's ``source``); unparsable symbols drop out."""
    out: list[dict] = []
    for r in rows or []:
        sym = parse_option_symbol(r.get("option_symbol") or "")
        if sym is None:
            continue
        bid = to_float(r.get("bid"))
        ask = to_float(r.get("ask"))
        last = to_float(r.get("last_price"))
        mid = mid_price(bid, ask, last)
        oi_raw = r.get("open_interest")
        out.append({
            "option_symbol": r.get("option_symbol"),
            "root": sym["root"],
            "expiry": sym["expiry"],
            "option_type": sym["type"],
            "strike": sym["strike"],
            "bid": bid, "ask": ask, "last_price": last, "mid": mid,
            "iv": to_float(r.get("iv")),
            "open_interest": None if oi_raw is None else to_float(oi_raw),
            "volume": to_float(r.get("volume")),
            "delta": to_float(r.get("delta")),
            "gamma": to_float(r.get("gamma")),
            "quote_at": r.get("quote_at"),
            "quote_cutoff": r.get("quote_cutoff"),
            "oi_date": None if r.get("oi_date") is None else str(r["oi_date"])[:10],
            "spot": to_float(r.get("spot")),
            "quote_source": r.get("source") or "alpaca",     # #2012: a ThetaData session is named as ThetaData
        })
    return out


def close_ny(asof) -> str:
    """When the market closed on ``asof``, New York time: ``"16:00"``, ``"13:00"`` on a half day (#2867)."""
    try:
        return f"{calendar.day_close(_date.fromisoformat(str(asof)[:10])):%H:%M}"
    except ValueError:
        return "16:00"


def filter_session_quotes(contracts: list[dict], asof: str) -> list[dict]:
    """Keep ``option_quote`` contracts stamped on ``asof``'s New York day up to the end of their ``quote_cutoff``
    second (16:00:00.999 for a 16:00:00 cutoff); missing or unparseable ``quote_at`` (or ``quote_cutoff``) is
    dropped; ``quote_stale`` is not used.

    The closing second counts as the close: the exchanges' last quote update of the session is stamped some
    milliseconds after 16:00:00 (9 Dec 2026, BAC: 69 % of its two-sided quotes at 21:00:00.1Z), and a cut at the
    exact instant left BAC with no fitted expiry and the option list at 84.3 % of its picked expiries (88.0 % with
    the second kept; #2001 live check)."""
    try:
        session = _date.fromisoformat(str(asof)[:10])
    except (ValueError, TypeError):
        return []
    out: list[dict] = []
    for c in contracts:
        qat = parse_instant(c.get("quote_at"))
        cutoff = parse_instant(c.get("quote_cutoff"))
        if qat is None or cutoff is None:
            continue
        if qat.astimezone(calendar.NY).date() == session and qat < cutoff + timedelta(seconds=1):
            out.append(c)
    return out


def infer_forward(contracts: list[dict], T: float, r: float, spot: float,
                  window: float = 0.20) -> float:
    """Forward from put-call parity: ``F = K + e^{rT}(C - P)``.

    Uses the median over near-the-money strikes (both legs quoted), falling back
    to ``spot * e^{rT}`` when too few pairs are available.
    """
    calls = {c["strike"]: c["mid"] for c in contracts
             if c["option_type"] == "C" and c.get("mid")}
    puts = {p["strike"]: p["mid"] for p in contracts
            if p["option_type"] == "P" and p.get("mid")}
    strikes = calls.keys() & puts.keys()
    disc_inv = math.exp(r * T)
    implied = [k + disc_inv * (calls[k] - puts[k]) for k in strikes]
    if spot and spot > 0:
        near = [k + disc_inv * (calls[k] - puts[k]) for k in strikes
                if abs(k / spot - 1.0) <= window]
        if len(near) >= 3:
            return float(np.median(near))
    if len(implied) >= 3:
        return float(np.median(implied))
    return float(spot * disc_inv) if spot and spot > 0 else float("nan")


def two_sided(c: dict) -> bool:
    """A live NBBO on both sides that is not crossed."""
    bid, ask = c.get("bid"), c.get("ask")
    return bid is not None and ask is not None and bid > 0 and ask >= bid


def rel_spread(c: dict) -> float:
    """``(ask - bid) / mid`` of a two-sided quote."""
    return (c["ask"] - c["bid"]) / ((c["ask"] + c["bid"]) / 2.0)


def fit_inputs(contracts: list[dict], F: float, max_rel_spread: float) -> list[dict]:
    """The contracts the smile is fitted on (review N3, N4; avo's D1, 18 Nov 2026): a two-sided quote within the
    relative-spread cap, and only the out-of-the-money leg of each strike (calls at ``K >= F``, puts below), so
    every strike counts once and the deep in-the-money leg, whose time value drowns in its spread, stays out."""
    return [c for c in contracts
            if c["strike"] > 0 and two_sided(c) and rel_spread(c) <= max_rel_spread
            and (c["option_type"] == "C") == (c["strike"] >= F)]


def one_root(contracts: list[dict]) -> tuple[list[dict], list[str]]:
    """One option root per expiry (review N10): SPX (AM-settled monthlies) and SPXW (PM-settled) share a date but are
    different contracts. The root with the most contracts stays; returns ``(kept, dropped roots)``."""
    roots: dict[str, int] = {}
    for c in contracts:
        roots[c.get("root") or ""] = roots.get(c.get("root") or "", 0) + 1
    if len(roots) < 2:
        return contracts, []
    keep = max(sorted(roots), key=lambda r: roots[r])
    return [c for c in contracts if (c.get("root") or "") == keep], sorted(r for r in roots if r != keep)


def contract_iv(c: dict, F: float, T: float, r: float) -> float | None:
    """IV for one contract, solved from its mid; None when it does not solve.

    No vendor-IV fallback (review N4): the surface is a function of *prices* (the OIPD convention), never of the
    vendor's own IV methodology.
    """
    if not c.get("mid"):
        return None
    solved = opd_math.implied_vol_black76(F, c["strike"], T, r, c["mid"], c["option_type"])
    return solved if solved is not None and 0.0 < solved < 5.0 else None
