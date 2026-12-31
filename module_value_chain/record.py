"""Every change of a supplier or customer link, in ``value_chain_record`` (#3019; avo, 27 Dec 2026: "Evet, altı pano").

``chain_mentions`` holds the last sync only. After a Fetch its links are compared with what the record last said of each, and
the ones that differ get a row; the first time all of them do. So a change that no record followed (a re-slice by hand, a
Fetch that ended before this step) is written by the next one. These are the stored links, more than the board shows:
``engine._board_payload`` leaves out filers outside the universe, excluded security types and unnamed parties at each render.
"""
from __future__ import annotations

import logging

from revenuechaser.core import board_record, ledger, rawstore

from . import config, engine

logger = logging.getLogger(__name__)

TABLE = "value_chain_record"
KEY = ("src", "counterparty", "relation")
#: What the record keeps of a link beside its key; a difference in any of them is a change.
FIELDS = ("dst_name", "dst_ticker", "snippet", "filed", "share_pct", "source", "accession")
COMPANY = ("security_id", "cik")


def _stored() -> dict[tuple, dict]:
    """The stored links of the served relations by key, one a pair by the board's own rule: a filer no sync covered since #2371
    can hold two rows of one."""
    marks = ", ".join("?" * len(config.SERVED_RELATIONS))
    rows = rawstore.query(f"SELECT * FROM chain_mentions WHERE relation IN ({marks}) ORDER BY ALL",
                          list(config.SERVED_RELATIONS), db="value_chain")
    keyed = (((r["src"], engine._counterparty(r), r["relation"]), r) for r in engine._one_per_pair(rows))
    return {key: {**dict(zip(KEY, key)), **{f: r[f] for f in FIELDS}} for key, r in keyed}


def _recorded() -> dict[tuple, dict]:
    """The newest record of each link."""
    rows = rawstore.query(f"SELECT * FROM {TABLE} QUALIFY row_number() OVER (PARTITION BY {', '.join(KEY)} "
                          "ORDER BY recorded_at DESC) = 1", db="value_chain")
    return {tuple(r[k] for k in KEY): r for r in rows}


def changes(links: dict[tuple, dict], last: dict[tuple, dict]) -> list[dict]:
    """The rows to write. A link keeps the company it was recorded with while it comes from the same filing, also when it was
    gone in between, and when it is removed: its ticker may stand for another company by then. An id that was missing is
    filled only from a company that shares the other one, so no row holds two companies; a link recorded with neither stays
    without until a new filing states it."""
    out = []
    for key, link in links.items():
        old = last.get(key)
        if old and (link["filed"], link["accession"]) == (old["filed"], old["accession"]):
            same = any(old[k] and old[k] == link[k] for k in COMPANY)
            link = {**link, **{k: old[k] or (link[k] if same else None) for k in COMPANY}}
        if old is None or old["change"] == "removed":
            out.append({**link, "change": "added" if last else "first"})
            continue
        if any(old[f] != link[f] for f in FIELDS) or any(link[k] and not old[k] for k in COMPANY):
            out.append({**link, "change": "changed"})
    return out + [{**{k: old[k] for k in KEY + FIELDS + COMPANY}, "change": "removed"}
                  for key, old in last.items() if key not in links and old["change"] != "removed"]


def write(*, read_from: dict, run_id: str) -> int:
    """Record what the Fetch changed; the outcome is also a job note. Returns the number of rows."""
    links = _stored()
    if not links:                         # an unread table looks the same, and no sync leaves the board without a link
        return 0
    try:
        known = board_record.companies(sorted({r["src"] for r in links.values()}))
    except LookupError as exc:
        ledger.add_note(f"Value Chain changes not recorded: {exc}; the next Fetch records them.")
        return 0
    last = _recorded()
    found = changes({key: {**r, **known[r["src"]]} for key, r in links.items()}, last)
    if not found:
        return 0
    of_run = board_record.stamp(read_from, run_id)
    if any(r["recorded_at"] >= of_run["recorded_at"] for r in last.values()):       # they would stand behind it for good
        ledger.add_note("Value Chain changes not recorded: the clock is behind the last record's; the next Fetch records them.")
        return 0
    rawstore.write_rows(TABLE, [{**r, **of_run} for r in found])
    note = f"Recorded {len(found):,} changed Value Chain links."
    ledger.add_note(note)
    logger.info("daily record: %s", note)
    return len(found)
