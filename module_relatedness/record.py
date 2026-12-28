"""Every company's peers and scores, in ``relatedness_record``, of each whole-board run that changed any (#3019; avo,
27 Dec 2026: "Evet, altı pano"). ``relatedness_scores`` holds the last run only."""
from __future__ import annotations

import json
import logging

from revenuechaser.core import board_record, ledger, rawstore

from . import config

logger = logging.getLogger(__name__)

TABLE = "relatedness_record"


def _last() -> dict[str, dict[str, float]]:
    """``{ticker: {peer: score}}`` of the newest record."""
    rows = rawstore.query(f"SELECT ticker, peers FROM {TABLE} WHERE recorded_at = (SELECT max(recorded_at) FROM {TABLE})",
                          db="relatedness")
    return {r["ticker"]: {p["peer"]: p["score"] for p in json.loads(r["peers"])} for r in rows}


def write(peers: dict[str, list[dict]], *, read_from: dict, run_id: str) -> int:
    """Record a run's ``{ticker: [{peer, score}, ...]}``, a company without a peer too; the outcome is also a job note. A run
    that scored nothing is no run (``store.save_scores``). Returns the number of companies."""
    now = {t: {p["peer"]: p["score"] for p in scored} for t, scored in peers.items()}
    if not any(now.values()) or now == _last():
        return 0
    try:
        known = board_record.companies(list(now))
    except LookupError as exc:
        ledger.add_note(f"Relatedness peers not recorded: {exc}; the next Fetch records its own.")
        return 0
    of_run = {"rule_version": config.SCORE_RULE, **board_record.stamp(read_from, run_id)}
    rawstore.write_rows(TABLE, [{"ticker": t, "peers": [{"peer": p, "score": s} for p, s in scored.items()], **known[t], **of_run}
                                for t, scored in now.items()])
    note = f"Recorded the peers of {len(now):,} companies on Relatedness."
    ledger.add_note(note)
    logger.info("daily record: %s", note)
    return len(now)
