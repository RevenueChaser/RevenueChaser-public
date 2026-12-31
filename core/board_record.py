"""A board's own figures of each session, in the board's own file (#3019; avo, 27 Dec 2026: "Evet, altı pano").

A score table holds the last Fetch only. ``swing_record``, ``fundamentals_record`` and ``ag_record`` keep the same rows
once per New York session: every name the Fetch scored, also those that passed nothing (without them nobody can tell a good
rule from a good market), with the security id and CIK (a ticker can pass to another company), the rule version, the commit
and the store builds they came from. The first complete Fetch of a session writes it; nothing changes it after.

A row is known at ``recorded_at``, not at its session's close: the Fetch reads the stores of the next morning, or later still
when the first ones were refused. A test enters after ``recorded_at``.

Three boards record in their own shape: Chart Setups its matches by setup (``module_chart_setups/record.py``, written here),
Value Chain the links that changed (``module_value_chain/record.py``) and Relatedness every company's peers when a run
changed them (``module_relatedness/record.py``).

A record, not the ledger: ``forecast_ledger`` keeps what the board showed, under each board's own freeze rules.
The two meet on session and ticker, and may come from two Fetches of that session (``run_id``).
"""
from __future__ import annotations

import functools
import logging
import subprocess
import threading
import time
from datetime import date

from . import config, ledger, rawstore, screen_common

logger = logging.getLogger(__name__)

#: Above this share of names that failed to score, or were scored on an older bar, the day waits for a later Fetch.
MAX_FAILED = 0.01
_LOCK = threading.Lock()


@functools.lru_cache(maxsize=1)
def _head() -> str:
    return subprocess.run(["git", "-C", str(config.BASE_DIR), "rev-parse", "HEAD"], check=True, capture_output=True,
                          text=True, timeout=10).stdout.strip()


def commit() -> str:
    """The commit of the running code, "" when git gives none (asked again the next time). The app asks at its start: a deploy
    moves the checkout first and restarts after."""
    try:
        return _head()
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("the commit of the running code could not be read: %s", exc)
        return ""


def _on_older_bars(rows: list[dict], payload: dict) -> int:
    """How many rows an outage of the daily bars left on an older session's price; 0 for the few halted names of any day.

    Swing and Fundamentals drop those few themselves (``screen_common.stale_names``), so what they still count is an outage.
    Asymmetric Growth keeps them, each with its ``price_bar_older`` flag, so there the same share decides."""
    counted = (payload.get("data_quality") or {}).get("stale_ohlc") or 0
    flagged = sum("price_bar_older" in (r.get("flags") or ()) for r in rows)
    return max(counted, flagged if flagged > screen_common.STALE_DROP_MAX_SHARE * len(rows) else 0)


def builds() -> dict[str, str | None]:
    """The build of every market store that is live now."""
    from revenuechaser.rcdata import serving
    return {kind: (serving.live_stamp(kind) or {}).get("build_id") for kind in serving.KINDS}


def companies(tickers) -> dict[str, dict]:
    """``{ticker: {security_id, cik}}`` of ``tickers``, None for one that has none; ``LookupError`` when a store gives nothing
    for any of them, which is a store that could not be read."""
    from revenuechaser.rcdata import read
    ids = read.security_ids(tickers)
    ciks = {r["ticker"]: r["cik"] for r in read.fundamental_companies(tickers)}
    if not ids or not ciks:
        raise LookupError(f"no {'CIK' if ids else 'security id'} could be read")
    return {t: {"security_id": ids.get(t), "cik": ciks.get(t)} for t in tickers}


def stamp(read_from: dict, run_id: str, live: dict | None = None) -> dict:
    """What every row of one record says of its run. ``read_from`` is ``builds()`` from before the run; a store built anew
    since is named with both builds."""
    live = builds() if live is None else live
    return {"code_commit": commit(), "run_id": run_id, "recorded_at": time.time(),
            "builds": {k: b if live.get(k) == b else f"{b} > {live.get(k)}" for k, b in read_from.items()}}


def _problem(session: date, rows: list[dict], payload: dict, failed: int, before: dict, after: dict) -> str | None:
    """Why these rows are not the whole ``session``, or ``None``: the first write stands for good."""
    why = ledger.payload_problem({**payload, "rows": rows}, "rows")
    if why:
        return why
    scanned = str(payload.get("data_as_of") or "")[:10]
    if scanned != session.isoformat():
        return f"the scan read prices up to {scanned or 'no session'}, not {session}"
    summary = payload.get("summary") or {}
    if summary.get("spy_missing") or summary.get("spy_behind"):
        return f"the scan had no SPY bar of {session}"
    older = _on_older_bars(rows, payload)
    if older > MAX_FAILED * len(rows):
        return f"{older:,} of {len(rows):,} names were scored on an older session's bar"
    if not before.get("prices") or not after.get("prices"):
        return "the build of the prices store could not be read"
    if after["prices"] != before["prices"]:
        return "a new prices store went live during the scan"
    if failed > MAX_FAILED * (failed + len(rows)):
        return f"{failed:,} of {failed + len(rows):,} names could not be scored"
    return ledger.spy_anchor_problem(session)


def write(table: str, label: str, rows: list[dict], payload: dict, *, failed: int, rule_version: str, read_from: dict,
          run_id: str, now=None) -> ledger.Outcome:
    """Record ``rows`` (the score table's) as the session's day in ``table``; the outcome is also a job note.

    ``read_from`` is ``builds()`` from before the scan (``stamp``)."""
    outcome = _write(table, label, rows, payload, failed, rule_version, read_from, run_id, now)
    ledger.add_note(outcome.message)
    logger.info("daily record: %s", outcome.message)
    return outcome


def _write(table, label, rows, payload, failed, rule_version, read_from, run_id, now) -> ledger.Outcome:
    session, why = ledger.session_gate(now)
    live = builds()
    why = why or _problem(session, rows, payload, failed, read_from, live)
    if why:
        return ledger.skipped(table, label, why, session)
    try:
        known = companies([r["ticker"] for r in rows])
    except LookupError as exc:
        return ledger.skipped(table, label, str(exc), session)
    of_run = {"session_date": session, "rule_version": rule_version, **stamp(read_from, run_id, live)}
    day = [{**r, **known[r["ticker"]], **of_run} for r in rows]
    with _LOCK:
        if rawstore.query(f"SELECT 1 AS hit FROM {table} WHERE session_date = ? LIMIT 1", [session],
                          db=rawstore.MANIFEST[table]["db"]):
            return ledger.skipped(table, label, f"{session} stands already", session)
        rawstore.write_rows(table, day)
    return ledger.Outcome(table, label, frozen=len(day), forecast_date=session)
