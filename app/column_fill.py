"""Which shown column of a board stands empty (#2910).

After a job wrote its board, ``jobs.execute`` calls ``after_job`` (``jobs.count_columns``): it reads the files the job left, counts per shown column
the rows that have a value, and gives the counts to the job's record (``ops.job_runs2.counts["fill"]``). A column that had
values and has almost none now is named from that day until it has values again, or stands on
``EMPTY_ON_PURPOSE``. ``GET /api/column-fill`` gives the names; home-server's Grafana Home shows them.

It sees a missing value, not a wrong one. Nothing here opens a board's store, asks a provider or changes a page.
"""
from __future__ import annotations

import gzip
import json
import logging
import math
from datetime import datetime
from pathlib import Path

from revenuechaser.core import settings_store
from revenuechaser.core.calendar import AMS

logger = logging.getLogger(__name__)

# Set on the Earnings Radar's stored pages of 11 to 24 Dec 2026 and the other boards' pages of 25 Dec (#2910): a lost column
# held 0 or 1 value in 82 rows, a sound one 6 % at the least, and GEX 20 % on its best day, so one half would never see it go.
EMPTY = 0.02       # under this share of the rows a column is empty
FILLED = 0.10      # from this share on it is filled
MIN_ROWS = 10      # a shorter table is counted and not judged
MISSED = 5         # a column is named when its last filled share would have given this many values here

#: (board, column) that is empty on purpose -> the issue that says why. A listed column that fills again is named, so that
#: the entry goes and cannot hide a later loss.
EMPTY_ON_PURPOSE = {
    ("module_earnings_radar", "edge"): 2825,
}

STATE = "column_fill"        # the ops store's settings key: per board its columns, as ``app/board_alerts.py`` keeps its own
BY = "column fill"
_NOTHING = {"—", "–", "-", "N/A", "n/a"}


def filled(value) -> bool:
    """Whether a cell shows something. A zero and a No are values; a text of dashes only is none."""
    if value is None:
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return any(word not in _NOTHING for word in value.split())
    if isinstance(value, (list, tuple)):
        return any(filled(v) for v in value)
    return True


# ── the boards: each reader gives {table: (rows, {column: (label, read)})} of the files the last job wrote ──

def _json(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


def _radar(page: Path) -> dict:
    from revenuechaser.module_earnings_radar import v2_split
    board = v2_split.read_page(page.read_text(encoding="utf-8"))
    if board["state"] != "page":
        return {}
    rows = [row["cells"] for section in board["sections"] for row in section["rows"]]
    return {"rows": (rows, {c["id"]: (c["label"], lambda cells, key=c["id"]: (cells.get(key) or {}).get("t"))
                            for c in board["columns"]})}


#: A column that each client builds from other fields of the row, so the row has no such key.
_BUILT = {
    "module_swing_potential": {
        "levels": lambda r: [r.get("stop"), r.get("entry"), r.get("target")],
        **{m: lambda r, m=m: ((r.get("gates") or {}).get(m) or {}).get("score") for m in ("minervini", "weinstein", "qullamaggie")}},
    "module_fundamentals": {"status": lambda r: r.get("ticker")},          # the list a row stands in, never missing
    "module_asymmetric_growth": {
        k: lambda r, k=k: next((s["known"] or None for s in r.get("signals") or [] if s["key"] == k), None)
        for k in ("growth", "survival", "momentum")},
}


def _declared(board: str, layout: dict, data: dict) -> dict:
    """The tables a v2 layout draws from ``data``, by the list each reads."""
    built, out = _BUILT.get(board, {}), {}
    for panel in layout["panels"]:
        body = panel["body"]
        rows = data.get(body.get("rowsFrom"))
        if body["kind"] == "table" and isinstance(rows, list):
            table = "" if body["rowsFrom"] == "rows" else f"{panel['title']} "        # a second list says which it is
            out[body["rowsFrom"]] = (rows, {c["key"]: (table + c["label"], built.get(c["key"]) or (lambda row, key=c["key"]: row.get(key)))
                                            for c in body["columns"]})
    return out


def _enveloped(board: str):
    def read(page: Path) -> dict:
        from revenuechaser.core import v2_envelope
        envelope = _json(v2_envelope.envelope_path(page))
        return _declared(board, envelope["layout"], envelope["data"])
    return read


def _growth(page: Path) -> dict:
    from revenuechaser.core.reporting_common import payload_path
    from revenuechaser.module_asymmetric_growth import report, v2_layout
    return _declared("module_asymmetric_growth", v2_layout.layout(), {"rows": report.payload_cards(_json(payload_path(page)))})


def _holdings(page: Path) -> dict:
    from revenuechaser.core.reporting_common import payload_path
    from revenuechaser.module_sec_13f import report, v2_split
    payload = _json(payload_path(page))
    names = {"sh": "Shares", "ch": "Change", **dict(report._SNAP_COLS)}
    columns = {}
    for col in v2_split.table_cols(payload["cols"]):
        kind, _, quarter = col.partition("_") if col.startswith(ARRIVING) else (col, "", "")
        label = f"{names[kind]} {report._qlabel(quarter)}".strip()
        columns[col] = (label, lambda row, at=payload["cols"].index(col): row[3][at][0])
    return {"rows": (payload["rows"], columns)}


#: SEC 13F's columns of one quarter: a new one starts empty while its filings arrive, so it is not named for that.
ARRIVING = ("sh_", "ch_")

#: board -> its name, its page in ``app/runners.py`` and its reader. The boards without a table over many names (Welcome,
#: News, SPX Gamma, Implied Probability, Financials, VIX and the like) have none.
READERS = {
    "module_earnings_radar": ("Earnings Radar", "EARNINGS_LATEST", _radar),
    "module_fundamentals": ("Fundamentals", "FUNDAMENTALS_LATEST", _enveloped("module_fundamentals")),
    "module_swing_potential": ("Swing Potential", "SWING_LATEST", _enveloped("module_swing_potential")),
    "module_asymmetric_growth": ("Asymmetric Growth", "ASYMMETRIC_GROWTH_LATEST", _growth),
    "module_lifecycle": ("Lifecycle", "LIFECYCLE_LATEST", _enveloped("module_lifecycle")),
    "module_sec_13f": ("SEC 13F", "SEC_13F_LATEST", _holdings),
}


def count(board: str, page: Path | None = None) -> dict:
    """``{table: {"rows": n, "cols": {column: [label, rows with a value]}}}`` of the board's page, {} without one."""
    from revenuechaser.app import runners
    _, name, read = READERS[board]
    try:
        tables = read(page or getattr(runners, name))
    except FileNotFoundError:
        return {}
    return {table: {"rows": len(rows), "cols": {key: [label, sum(filled(value(row)) for row in rows)]
                                                for key, (label, value) in columns.items()}}
            for table, (rows, columns) in tables.items()}


# ── the rule ──

def band(n: int, rows: int) -> str:
    """``f`` filled, ``e`` empty, ``m`` between."""
    return "f" if n >= FILLED * rows else "e" if n < EMPTY * rows else "m"


def judged(counts: dict, before: dict, day: str) -> dict:
    """The board's columns after a page of ``day``: ``{"table.column": {label, now, was, since?, kind?}}``.

    ``now`` is the band of this page, ``was`` the share of the last page that had the column filled (a tenth is as fine as
    it gets, so the state seldom changes), 0 before there was one. ``since`` is the day the column was found empty and
    stands until it is filled again: ``kind`` is ``went`` when it was filled before, ``start`` when it was empty the first
    time it was counted. A table under ``MIN_ROWS`` changes nothing, and a column the page no longer has is forgotten.
    """
    after = {}
    for table, page in counts.items():
        rows = page["rows"]
        for column, (label, n) in page["cols"].items():
            key = f"{table}.{column}"
            old = before.get(key)
            if rows < MIN_ROWS:
                if old:
                    after[key] = old
                continue
            now, was = band(n, rows), old["was"] if old else 0
            named = {k: old[k] for k in ("since", "kind") if old and k in old and now != "f"}
            if now == "e" and not named:
                if was * rows >= MISSED:
                    named = {"since": day, "kind": "went"}
                elif not old and not column.startswith(ARRIVING):
                    named = {"since": day, "kind": "start"}
            after[key] = {"label": label, "now": now, "was": round(n / rows, 1) if now == "f" else was, **named}
    return after


# ── what the jobs and the route call ──

def _states() -> dict[str, dict]:
    from revenuechaser.rcdata import ops
    return {board: json.loads(text) for board, text in settings_store.fold(ops.setting_changes(STATE)).items()}


def after_job(boards: list[str]) -> dict:
    """Count the boards a job wrote and judge each: ``{board: {table: {"rows", "cols": {column: rows with a value}}}}``."""
    from revenuechaser.rcdata import ops
    counted = {board: counts for board in boards if board in READERS and (counts := count(board))}
    if not counted:
        return {}
    states, day = _states(), datetime.now(AMS).date().isoformat()
    after = {board: judged(counts, states.get(board, {}), day) for board, counts in counted.items()}
    if changed := {b: json.dumps(s, ensure_ascii=False, separators=(",", ":")) for b, s in after.items() if s != states.get(b, {})}:
        ops.setting_change(STATE, changed, by=BY)
    return {board: {table: {"rows": page["rows"], "cols": {c: n for c, (_, n) in page["cols"].items()}}
                    for table, page in counts.items()} for board, counts in counted.items()}


def named() -> list[dict]:
    """The columns to look at, oldest first: ``{board, name, column, label, kind, since}``. ``kind`` ``listed`` is a column of
    ``EMPTY_ON_PURPOSE`` that has values again; it has the entry's ``issue`` and no ``since``."""
    out = []
    for board, columns in _states().items():
        if board not in READERS:
            continue
        for key, state in columns.items():
            table, column = key.split(".", 1)
            item = {"board": board, "name": READERS[board][0], "column": column if table == "rows" else key, "label": state["label"]}
            issue = EMPTY_ON_PURPOSE.get((board, item["column"]))
            if issue and state["now"] == "f":
                out.append({**item, "kind": "listed", "since": None, "issue": issue})
            elif not issue and state["now"] == "e" and "since" in state:
                out.append({**item, "kind": state["kind"], "since": state["since"]})
    return sorted(out, key=lambda i: (i["since"] or "", i["name"], i["label"]))
