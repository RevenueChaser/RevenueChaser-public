"""Net creations of a fund (#1675): the change in its shares outstanding times its price, as a share of its size.

An ETF's money flow is a change in units, not in holdings: weights sum to 100 % every day, so a creation does not move
them. The input is Compustat's daily fund shares outstanding (``comp.secd.cshoc``, served as
``price_bar_daily.shares_outstanding``) and the nominal close. Measured on 6 Dec 2026 (claude-coordinator
``repos/revenuechaser/board_sector_rotation/reviews/2026-12-06_0823_1675-etf-flows/``): the count on session S is the
issuer's count as of S−1, so the flow of day D is ``(shares[next session] − shares[D]) × close[D]``; dated that way the
11 sector SPDRs' monthly sums match their N-PORT sales − redemptions + reinvestment within 0.5 % of gross (median).

Descriptive only: no score reads it until a backtest passes and avo says so (rules section 9).
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

WINDOWS = {"1w": 5, "4w": 21}        # sessions
SPARSE_CHANGES = 100                 # fewer share-count changes over the last year: "sparse", no number
YEAR_SESSIONS = 252
JUMP = 0.3                           # |Δln shares| above this is checked against a split or a round trip
ROUND_TRIP = 0.05
GROUPS = frozenset({"sector", "industry", "style", "theme"})   # equity funds; bonds, regions, commodities are not
EXCLUDED = frozenset({"MOVE", "HYG", "LQD", "TLT", "GLD", "SLV", "USO"})


def _ok(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x)) and x > 0


def daily_flows(rows: list[dict], calendar: list) -> list[tuple]:
    """``(session D, flow in dollars or None, AUM at D or None)`` per session of one fund's bars (``session_date``,
    ``shares_outstanding``, ``close``, ``split_factor``; nominal, oldest first), the newest session left out (its flow
    needs the next count). ``calendar`` is every session in order: a fund missing one gets None across the gap.
    None also on a split (the split factor differs), a null or zero count, a |Δln| > 0.3 jump within one session of
    a split, or one that reverses the next session; a big one-way day stays."""
    by_day = {r["session_date"]: r for r in rows}
    days = [d for d in calendar if d in by_day]
    nxt = {calendar[i]: calendar[i + 1] for i in range(len(calendar) - 1)}
    steps: dict = {}      # D -> ln(shares[next] / shares[D]), or None
    split: dict = {}      # D -> the split factor changes between D and its next session
    for d in days:
        n = nxt.get(d)
        a, b = by_day[d], by_day.get(n)
        if b is None:
            continue
        split[d] = (a.get("split_factor") or 1) != (b.get("split_factor") or 1)
        so0, so1 = a.get("shares_outstanding"), b.get("shares_outstanding")
        steps[d] = math.log(so1 / so0) if _ok(so0) and _ok(so1) else None
    out = []
    for i, d in enumerate(days):
        if d not in steps:
            continue
        r, n = by_day[d], nxt[d]
        step, close = steps[d], r.get("close")
        bad = step is None or split[d] or not _ok(close)
        if not bad and abs(step) > JUMP:
            prev = days[i - 1] if i and nxt.get(days[i - 1]) == d else None
            near_split = split.get(prev, False) or split.get(n, False)

            def trip(other):  # the jump and its neighbour cancel: both legs of a one-session round trip
                return other is not None and abs(other) > JUMP and abs(step + other) <= ROUND_TRIP
            bad = near_split or trip(steps.get(n)) or trip(steps.get(prev))
        flow = None if bad else (by_day[n]["shares_outstanding"] - r["shares_outstanding"]) * close
        aum = r["shares_outstanding"] * close if _ok(r.get("shares_outstanding")) and _ok(close) else None
        out.append((d, flow, aum))
    return out


def window_pct(flows: list[tuple], sessions: int) -> Optional[dict]:
    """The sum of the last ``sessions`` daily flows as a percent of AUM on the window's first session; None when
    that AUM is unknown or no day of the window has a flow. ``days`` counts the days that had one."""
    w = flows[-sessions:]
    if len(w) < sessions or w[0][2] is None:
        return None
    vals = [f for _, f, _ in w if f is not None]
    if not vals:
        return None
    return {"pct": 100.0 * sum(vals) / w[0][2], "usd": sum(vals), "days": len(vals), "of": sessions,
            "start": w[0][0], "end": w[-1][0]}


def changes_last_year(rows: list[dict]) -> int:
    """How many sessions of the last year the share count moved on (the sparse rule)."""
    so = [r.get("shares_outstanding") for r in rows[-(YEAR_SESSIONS + 1):]]
    return sum(1 for a, b in zip(so, so[1:]) if _ok(a) and _ok(b) and a != b)


def fund_flows(rows_by_fund: dict[str, list[dict]]) -> dict[str, dict]:
    """``{ticker: {"sparse": bool, "1w": window or None, "4w": window or None}}`` from each fund's nominal bars."""
    calendar = sorted({r["session_date"] for rows in rows_by_fund.values() for r in rows})
    out = {}
    for t, rows in rows_by_fund.items():
        rows = sorted(rows, key=lambda r: r["session_date"])
        if changes_last_year(rows) < SPARSE_CHANGES:
            out[t] = {"sparse": True}
            continue
        flows = daily_flows(rows, calendar)
        out[t] = {"sparse": False, **{k: window_pct(flows, n) for k, n in WINDOWS.items()}}
    return out


def read_fund_flows(tickers: Iterable[str], groups: dict[str, str], today: Optional[date] = None) -> dict[str, dict]:
    """The board's read: equity map funds only (``groups`` gives each ticker's map section), the last ~400 days of
    nominal bars from rcdata. ``{}`` and a warning when the store cannot be read, never a failed board."""
    wanted = [t for t in tickers if groups.get(t) in GROUPS and t not in EXCLUDED]
    if not wanted:
        return {}
    try:
        from revenuechaser.rcdata import read
        ids = read.security_ids(wanted)
        start = (today or date.today()) - timedelta(days=400)
        rows_by_id: dict[str, list] = {}
        for r in read.bars(ids.values(), start=start, basis="nominal"):
            rows_by_id.setdefault(r["security_id"], []).append(r)
        return fund_flows({t: rows_by_id.get(sid, []) for t, sid in ids.items()})
    except Exception as exc:  # noqa: BLE001 - no bars is "no flow column", never a failed board
        logger.warning("rotation fund flows unread, the columns stay empty: %s: %s", type(exc).__name__, exc)
        return {}
