"""Every company's peers and scores, in ``relatedness_record``, of each dashboard Fetch, or ``--score`` by hand, that changed any
(#3019; avo, 27 Dec 2026: "Evet, altı pano"). ``relatedness_scores`` holds the last of them only. A Refresh between two
Fetches can rescore the companies with a new profile; it stores nothing, so the record has them from the next Fetch on."""
from __future__ import annotations

import json
import logging
from datetime import datetime

from revenuechaser.core import board_record, ledger, rawstore

from . import store_reads as sr

logger = logging.getLogger(__name__)


def write(payload: dict, *, read_from: dict, run_id: str) -> int:
    """Record a run's peers, a company without one too; the outcome is also a job note. A run that scored nothing is no run
    (``store.save_scores``). Returns the number of companies."""
    now = {t: {p["peer"]: p["score"] for p in scored} for t, scored in (payload.get("peers") or {}).items()}
    newest = sr.newest_record()
    if not any(now.values()) or now == {r["ticker"]: {p["peer"]: p["score"] for p in json.loads(r["peers"])} for r in newest}:
        return 0
    if newest and newest[0]["recorded_at"] >= datetime.fromisoformat(payload["as_of"]).timestamp():
        ledger.add_note("Relatedness peers not recorded: the record already holds a newer run.")
        return 0
    try:
        known = board_record.companies(list(now))
    except LookupError as exc:
        ledger.add_note(f"Relatedness peers not recorded: {exc}; the next Fetch records its own.")
        return 0
    # Without the embedder the board shows tag scores (``engine._peers``), which no embedding score compares with.
    rule = payload["score_rule"] + ("/tags" if payload["similarity"] == "tags" else "")
    of_run = {"rule_version": rule, **board_record.stamp(read_from, run_id)}
    rawstore.write_rows(sr.RECORD, [{"ticker": t, "peers": [{"peer": p, "score": s} for p, s in scored.items()], **known[t],
                                     **of_run} for t, scored in now.items()])
    note = f"Recorded the peers of {len(now):,} companies on Relatedness."
    ledger.add_note(note)
    logger.info("daily record: %s", note)
    return len(now)
