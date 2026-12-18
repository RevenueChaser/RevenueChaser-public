"""Rotation snapshot persistence — DuckDB-backed session cross-sections + backfill.

A snapshot is the rotation engine's cross-section (A1: each ETF against its own history) keyed by its session (``as_of_date``, #283), stored
in the board file ``.store/boards/sector_rotation.duckdb`` (``rotation_snapshots``). Backfill reconstructs past sessions from the stored daily bars (the prices
store, ``rcdata.read.ticker_bars``; one read for the whole window, every session computed locally with ``engine.cross_section``, the live Fetch's
function: D-M3 "weekly, both", M-ROT-2), so the trail view works without waiting for live snapshots to accumulate.
It makes no provider call; the macro series are not on the map (B1) and are not backfilled.
"""
import logging
import time
from datetime import date, datetime, timedelta

from revenuechaser.core import calendar, rawstore
from revenuechaser.core import rotation_reference
from . import store_reads as sr
from .universe import MACRO_SERIES  # noqa: F401 - re-exported name tests patch
from . import engine
from .engine import _finite

logger = logging.getLogger(__name__)


class BackfillResult(int):
    """Days written (an int, so every caller and test that compares it keeps working) plus what
    stopped the rest: ``skipped`` days left unwritten. ``failed`` names tickers whose candles could not be read; since
    the backfill reads the prices store (M-ROT-2, PR 9) nothing is fetched, so it stays empty."""

    def __new__(cls, written: int, failed=(), skipped: int = 0, left_out=(), empty: int = 0):
        self = super().__new__(cls, written)
        self.failed = list(failed)
        self.skipped = int(skipped)
        self.left_out = list(left_out)
        self.empty = int(empty)       # sessions with SPY but no rotation ETF to plot (#2138)
        return self

    def message(self) -> str:
        """One line for the job message, or ``""`` when every day was written whole or already stored."""
        parts = []
        if self.skipped:
            noun = "day" if self.skipped == 1 else "days"
            if self.failed:
                parts.append(f"{self.skipped} {noun} not written, ETF fetch failed: {', '.join(self.failed)}.")
            else:
                parts.append(f"{self.skipped} {noun} not written: the prices store holds no SPY bar of that "
                             f"session or fewer than {engine.MIN_WEEKS} weeks of SPY history before it.")
        if self.empty:
            noun = "day" if self.empty == 1 else "days"
            parts.append(f"{self.empty} {noun} not written: SPY is there, but no rotation ETF could be computed "
                         f"for it (no bar in its week, or under {engine.MIN_WEEKS} weeks of bars).")
        if self.left_out:
            # The sessions are still written (the store is what it is; a re-run gives the same cross-section), but a gap in
            # a trail or a z-score shift between sessions is explained (review 2026-10-16).
            parts.append(f"{len(self.left_out)} rotation ETF(s) left out of written sessions (no stored bar in the "
                         f"session's week, or under {engine.MIN_WEEKS} weeks of them): {', '.join(self.left_out)}.")
        return " ".join(parts)


def load_holdings_cache(ticker: str, any_age: bool = False) -> dict | None:
    """Cached ETF holdings + RS rows (None if absent, or not from today unless ``any_age``).

    The store-only holdings view passes ``any_age=True``: the last fetched rows
    beat an empty row until the next Rotation Fetch.
    """
    row = rawstore.get(sr.HOLDINGS, ticker.upper())
    if not row:
        return None
    if not any_age and row.get("date") != date.today().isoformat():
        return None
    return row.get("rows")


def save_holdings_cache(ticker: str, rows: list[dict]) -> None:
    rawstore.write_rows(sr.HOLDINGS, [{
        "ticker": ticker.upper(),
        "date": date.today().isoformat(),
        "rows": rows,
        "fetched_at": time.time(),
    }])


def _snap_to_dict(s) -> dict:
    def _val(v):
        return v if _finite(v) else None
    return {
        "as_of_date": s.as_of_date.isoformat(),
        "ticker": s.ticker,
        "name": rotation_reference.rotation_etfs().get(s.ticker, {}).get("name", ""),
        "group": s.group_name,
        "close_price": s.close_price if _finite(s.close_price) else None,
        "rs_1w": _val(s.rs_1w), "rs_1m": _val(s.rs_1m), "rs_3m": _val(s.rs_3m),
        "rs_ratio": _val(s.rs_ratio), "rs_momentum": _val(s.rs_momentum),
        "rs_ratio_z": _val(s.rs_ratio_z), "rs_momentum_z": _val(s.rs_momentum_z),
        "quadrant": s.rrg_quadrant,
    }


def save_snapshot(snapshots: list, as_of: date = None, benchmark: str = "SPY") -> list[dict]:
    """Persist one snapshot per day (same-day rerun overwrites). Returns the rows written (``source`` ``live``), which a
    Rotation Fetch also records in its result history (#374)."""
    d = as_of or date.today()
    generated_at = datetime.now().isoformat()
    rows = []
    for s in snapshots:
        r = _snap_to_dict(s)
        r["as_of_date"] = d.isoformat()  # key by the requested as-of (file-name semantics)
        r["benchmark"] = benchmark
        r["generated_at"] = generated_at
        r["source"] = "live"
        rows.append(r)
    rawstore.write_rows(sr.SNAPSHOTS, rows)
    return rows


def load_snapshot(as_of: date) -> dict | None:
    rows = sr.snapshot_rows(as_of)
    if not rows:
        return None
    return {
        "as_of_date": as_of.isoformat(),
        "benchmark": rows[0].get("benchmark") or "SPY",
        "generated_at": rows[0].get("generated_at") or "",
        "etfs": rows,
    }


def list_snapshot_dates() -> list[str]:
    return sr.snapshot_dates()


def load_range(start: date, end: date) -> dict[str, list[dict]]:
    """Return {as_of_date: [etf dicts]} for every stored snapshot in range."""
    rows = sr.snapshot_rows_between(start, end)
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["as_of_date"], []).append(r)
    return out


def _sessions_back(latest: date, n: int) -> list[date]:
    """The ``n`` trading sessions up to ``latest``, oldest first (no weekend or holiday, #283)."""
    out: list[date] = []
    d = latest
    while len(out) < n:
        d = calendar.previous_trading_day(d)
        out.append(d)
        d -= timedelta(days=1)
    return list(reversed(out))


def backfill_snapshots(uw=None, days: int = 20, force: bool = False) -> BackfillResult:
    """Reconstruct the last ``days`` complete sessions of rotation snapshots from the prices store.

    ``force`` recomputes sessions already stored. A session is not written when the prices store holds no SPY bar of it or too
    little SPY history before it; the result counts them. ``uw`` is unused (the prices store, no provider call); kept for callers.
    """
    try:
        sessions = _sessions_back(calendar.latest_complete_session(), days)
    except ValueError as exc:                  # outside the holiday table
        logger.warning("rotation backfill: no sessions: %s", exc)
        return BackfillResult(0)
    return _write_days(sessions, force)


def _session_of(day: date, latest: date) -> date | None:
    """The session a requested day stands for: the latest trading day on or before it; ``None`` past ``latest`` (not
    complete yet) or outside the holiday table."""
    try:
        s = calendar.previous_trading_day(day)
    except ValueError:
        return None
    return s if s <= latest else None


# A1 (#1021) stores the axes as the value less 100; a session written before it keeps the pooled z (#2153).
SCALE_TOLERANCE = 0.01


def old_scale(rows: list[dict]) -> bool:
    """True when a stored session carries a row on the pre-A1 scale (``rs_ratio_z`` is not ``rs_ratio - 100``, or the
    same for momentum) for a map ETF: such a session is recomputed like a missing one, so the trail never mixes the two
    scales. A macro series row (on the map before B1) is not judged, since the engine no longer computes one; the
    table is written per session (``replace``), so a rewrite removes it (avo 18 Dec 2026, #2153 "A")."""
    return any(r.get("ticker") not in MACRO_SERIES and _finite(r.get(v)) and _finite(r.get(z))
               and abs(r[z] - (r[v] - 100)) > SCALE_TOLERANCE
               for r in rows for v, z in (("rs_ratio", "rs_ratio_z"), ("rs_momentum", "rs_momentum_z")))


def _needs_write(session: date) -> bool:
    rows = (load_snapshot(session) or {}).get("etfs") or []
    return not rows or old_scale(rows)


def _write_days(days: list[date], force: bool) -> BackfillResult:
    """Read the prices store once for the window and write every requested session that can be computed whole.

    Each day stands for its session (a Wednesday holiday for the Tuesday before), and a session that is not complete
    yet is not written. A session the store has no SPY bar of, or too little SPY history before, is skipped and counted.
    """
    try:
        latest = calendar.latest_complete_session()
    except ValueError as exc:
        logger.warning("rotation backfill: no latest session: %s", exc)
        return BackfillResult(0)
    sessions = sorted({s for d in days if (s := _session_of(d, latest))})
    todo = [s for s in sessions if force or _needs_write(s)]
    if not todo:
        return BackfillResult(0)
    tickers = engine.rrg_tickers()
    points = engine.bar_points(["SPY", *tickers], todo[0] - timedelta(weeks=engine.READ_WEEKS), todo[-1])
    spy_points = points.get("SPY") or []
    spy_days = {d for d, _ in spy_points}
    written = skipped = empty = 0
    left: set[str] = set()
    generated_at = datetime.now().isoformat()
    for as_of in todo:
        spy = engine.weekly_closes(spy_points, as_of)
        if as_of not in spy_days or len(spy) < engine.MIN_WEEKS:
            skipped += 1
            continue
        closes = {t: engine.aligned_weekly_closes(points.get(t) or [], spy_points, as_of) for t in tickers}
        snaps = engine.cross_section(closes, spy, as_of)
        if not snaps:
            empty += 1
            continue
        rows = []
        for snap in snaps:
            r = _snap_to_dict(snap)
            r["benchmark"] = "SPY"
            r["generated_at"] = generated_at
            r["source"] = "backfill"
            rows.append(r)
        rawstore.write_rows(sr.SNAPSHOTS, rows)
        written += 1
        left |= set(tickers) - {snap.ticker for snap in snaps}
    if skipped:
        logger.warning("rotation backfill: %d session(s) not written: the prices store lacks SPY for them", skipped)
    return BackfillResult(written, skipped=skipped, left_out=[t for t in tickers if t in left], empty=empty)


def _wednesdays(start: date, end: date) -> list[date]:
    """Every Wednesday in [start, end]."""
    out = []
    d = start
    while d.weekday() != 2:  # advance to the first Wednesday
        d += timedelta(days=1)
    while d <= end:
        out.append(d)
        d += timedelta(days=7)
    return out


def backfill_weekly(uw, start_date: date, end_date: date = None,
                    force: bool = False) -> BackfillResult:
    """Reconstruct one snapshot per Wednesday from start_date through end_date.

    One prices-store read for the window (no provider call; ``uw`` is unused and kept for callers). Each Wednesday is written
    as its session (the trading day on or before it); one that is not complete yet is not written. Skips stored
    sessions (idempotent). Sessions the store cannot cover (no SPY bar, SPY history short) are counted, not written.
    A stored session of any weekday in the window that is still on the pre-A1 scale (``old_scale``) is recomputed
    too (#2153), so a one-day window rewrites exactly that session."""
    end_date = end_date or calendar.today_ny()
    stale = [date.fromisoformat(d) for d, rows in load_range(start_date, end_date).items() if old_scale(rows)]
    days = _wednesdays(start_date, end_date) + stale
    if not days:
        return BackfillResult(0)
    return _write_days(days, force)
