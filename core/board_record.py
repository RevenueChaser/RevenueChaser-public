"""A board's own figures of each session, in the board's own file (#3019; avo, 27 Dec 2026: "Evet, altı pano").

A score table holds the last Fetch only. ``swing_record``, ``fundamentals_record`` and ``ag_record`` keep the same rows
once per New York session: every name the Fetch scored, also those that passed nothing (without them nobody can tell a good
rule from a good market), with the security id and CIK (a ticker can pass to another company), the rule version, the commit
and the store builds they came from. The first complete Fetch of a session writes it; nothing changes it after.

A record, not the ledger: ``forecast_ledger`` keeps what the board showed, and refuses a day on one shown name without a bar.
The two meet on session and ticker, and may come from two Fetches of that session (``run_id``).
"""
from __future__ import annotations

import functools
import logging
import subprocess
import threading
import time
from datetime import date

from . import config, ledger, rawstore

logger = logging.getLogger(__name__)

#: Above this share of names that failed to score, the day waits for a later Fetch (Asymmetric Growth's ledger rule).
MAX_FAILED = 0.01
_LOCK = threading.Lock()


@functools.lru_cache(maxsize=1)
def commit() -> str:
    """The commit of the running code, "" outside a checkout. The app asks at its start: a deploy moves the checkout first
    and restarts after."""
    try:
        return subprocess.run(["git", "-C", str(config.BASE_DIR), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def builds() -> dict[str, str | None]:
    """The build of every market store that is live now."""
    from revenuechaser.rcdata import serving
    return {kind: (serving.live_stamp(kind) or {}).get("build_id") for kind in serving.KINDS}


def _problem(session: date, rows: list[dict], payload: dict, failed: int, before: dict, after: dict) -> str | None:
    """Why these rows are not the whole ``session``, or ``None``: the first write stands for good."""
    why = ledger.payload_problem({**payload, "rows": rows}, "rows")
    if why:
        return why
    scanned = str(payload.get("data_as_of") or "")[:10]
    if scanned != session.isoformat():
        return f"the scan read prices up to {scanned or 'no session'}, not {session}"
    if after.get("prices") != before.get("prices"):
        return "a new prices store went live during the scan"
    if failed > MAX_FAILED * (failed + len(rows)):
        return f"{failed:,} of {failed + len(rows):,} names could not be scored"
    return ledger.spy_anchor_problem(session)


def write(table: str, label: str, rows: list[dict], payload: dict, *, failed: int, rule_version: str, read_from: dict,
          run_id: str, now=None) -> ledger.Outcome:
    """Record ``rows`` (the score table's) as the session's day in ``table``; the outcome is also a job note.

    ``read_from`` is ``builds()`` from before the scan; a store built anew since is named with both builds."""
    outcome = _write(table, label, rows, payload, failed, rule_version, read_from, run_id, now)
    ledger.add_note(outcome.message)
    logger.info("daily record: %s", outcome.message)
    return outcome


def _write(table, label, rows, payload, failed, rule_version, read_from, run_id, now) -> ledger.Outcome:
    from revenuechaser.rcdata import read
    session, why = ledger.session_gate(now)
    live = builds()
    why = why or _problem(session, rows, payload, failed, read_from, live)
    if why:
        return ledger.skipped(table, label, why, session)
    tickers = [r["ticker"] for r in rows]
    ids = read.security_ids(tickers)
    if not ids:
        return ledger.skipped(table, label, "no security id could be read", session)
    ciks = {r["ticker"]: r["cik"] for r in read.fundamental_companies(tickers)}
    stamp = {"session_date": session, "rule_version": rule_version, "code_commit": commit(), "run_id": run_id,
             "recorded_at": time.time(),
             "builds": {k: b if live.get(k) == b else f"{b} > {live.get(k)}" for k, b in read_from.items()}}
    day = [{**r, "security_id": ids.get(r["ticker"]), "cik": ciks.get(r["ticker"]), **stamp} for r in rows]
    with _LOCK:
        if False and rawstore.query(f"SELECT 1 AS hit FROM {table} WHERE session_date = ? LIMIT 1", [session],
                          db=rawstore.MANIFEST[table]["db"]):
            return ledger.skipped(table, label, f"{session} stands already", session)
        rawstore.write_rows(table, day)
    return ledger.Outcome(table, label, frozen=len(day), forecast_date=session)
