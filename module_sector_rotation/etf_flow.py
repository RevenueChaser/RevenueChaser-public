"""Net creations of a fund (#1675): the change in its shares outstanding times its price, as a share of its size.

An ETF's money flow is a change in units, not in holdings: weights sum to 100 % every day, so a creation does not move
them. The input is Compustat's daily fund shares outstanding (``comp.secd.cshoc``, served as
``price_bar_daily.shares_outstanding``) and the nominal close. Measured on 6 Dec 2026 (claude-coordinator
``repos/revenuechaser/board_sector_rotation/reviews/2026-12-06_0823_1675-etf-flows/``): the count on session S is the
issuer's count as of S−1, so the flow of day D is ``(shares[next session] − shares[D]) × close[D]``; dated that way the
11 sector SPDRs' monthly sums match their N-PORT sales − redemptions + reinvestment within 0.5 % of gross (median).

For the 11 Select Sector SPDRs the count is SSGA's own daily one (#1908, avo 7 Dec 2026 "SPDR için kaynak SSGA
olsun"): the stored count matched the issuer's day on only about half the days, and 1W / 4W cells were wrong on
30-33 %. Any other fund, and an SPDR without SSGA rows, keeps the stored count.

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
    """``(session D, flow in dollars or None, AUM at D or None)`` per calendar session of one fund's span, from its
    bars (``session_date``, ``shares_outstanding``, ``close``, ``split_factor``; nominal, oldest first), the newest
    session left out (its flow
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
    # every session of the fund's own span (#2139): a session it lacks, or one whose next it lacks, is a None flow, so
    # a window of N sessions covers N calendar sessions
    span = [d for d in calendar if days and days[0] <= d < days[-1]]
    for i, d in enumerate(span):
        if d not in steps:
            r = by_day.get(d) or {}
            close, so = r.get("close"), r.get("shares_outstanding")
            out.append((d, None, so * close if _ok(so) and _ok(close) else None))
            continue
        r, n = by_day[d], nxt[d]
        step, close = steps[d], r.get("close")
        bad = step is None or split[d] or not _ok(close)
        if not bad and abs(step) > JUMP:
            prev = span[i - 1] if i else None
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


def with_issuer_counts(rows: list[dict], counts: dict, calendar: list) -> list[dict]:
    """The bars with the issuer's own count in place of the stored one (#1908): the bar of session S takes the
    issuer's count dated the session before S, the same one-session lag the stored count has, so ``daily_flows``
    dates a flow on the day the issuer booked it. A session with no issuer count gets None (no flow, never filled)."""
    prev = {calendar[i]: calendar[i - 1] for i in range(1, len(calendar))}
    return [{**r, "shares_outstanding": counts.get(prev.get(r["session_date"]))} for r in rows]


def fund_flows(rows_by_fund: dict[str, list[dict]], issuer_counts: Optional[dict[str, dict]] = None
               ) -> dict[str, dict]:
    """``{ticker: {"sparse": bool, "1w": window or None, "4w": window or None}}`` from each fund's nominal bars.
    ``issuer_counts`` (``{ticker: {date: shares}}``) replaces the stored count of the funds it holds; their rows
    carry ``"source": "ssga"``."""
    calendar = sorted({r["session_date"] for rows in rows_by_fund.values() for r in rows})
    issuer_counts = issuer_counts or {}
    out = {}
    for t, rows in rows_by_fund.items():
        rows = sorted(rows, key=lambda r: r["session_date"])
        if issuer_counts.get(t):
            rows = with_issuer_counts(rows, issuer_counts[t], calendar)
        if changes_last_year(rows) < SPARSE_CHANGES:
            out[t] = {"sparse": True}
            continue
        flows = daily_flows(rows, calendar)
        out[t] = {"sparse": False, **{k: window_pct(flows, n) for k, n in WINDOWS.items()}}
    for t in issuer_counts:
        if t in out and issuer_counts[t]:
            out[t]["source"] = "ssga"
    return out


def read_issuer_counts(tickers: Iterable[str], start: date) -> dict[str, dict]:
    """SSGA's daily shares outstanding for the Select Sector SPDRs among ``tickers`` (#1908, ``market_series``);
    a fund with no rows is left out and keeps the stored count."""
    from revenuechaser.rcdata import read
    from revenuechaser.rcdata.build.sources import ssga
    wanted = [t for t in tickers if t in ssga.FUNDS]
    if not wanted:
        return {}
    out: dict[str, dict] = {}
    for r in read.market_series([ssga.series_id(t) for t in wanted], start=start):
        out.setdefault(r["series_id"][: -len(ssga.SUFFIX)], {})[r["obs_date"]] = r["value"]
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
        try:
            counts = read_issuer_counts(ids, start)
        except Exception as exc:  # noqa: BLE001 - no SSGA rows: the stored count, as before #1908
            logger.warning("rotation SSGA counts unread, the stored count is used: %s: %s", type(exc).__name__, exc)
            counts = {}
        return fund_flows({t: rows_by_id.get(sid, []) for t, sid in ids.items()}, counts)
    except Exception as exc:  # noqa: BLE001 - no bars is "no flow column", never a failed board
        logger.warning("rotation fund flows unread, the columns stay empty: %s: %s", type(exc).__name__, exc)
        return {}
