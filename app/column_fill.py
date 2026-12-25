"""Which shown column of a board stands empty (#2910).

After a job wrote its board, ``jobs.execute`` calls ``after_job`` (``jobs.count_columns``): it reads the files the job left, counts per shown column
the rows that have a value, and gives the counts to the job's record (``ops.job_runs2.counts["fill"]``). A column that had
values and has almost none now is named from that day until it has values again, or stands on
``EMPTY_ON_PURPOSE``. ``GET /api/column-fill`` gives the names; home-server's Grafana Home shows them.

A board without a file of its own (Sector Rotation, LEAPS, Watch lists) is counted from what its screen reads, after the
first job that ends once a build has changed the market data, at most every hour. Every board's standing page is counted
once after a restart.

It sees a missing value, not a wrong one. Nothing here asks a provider or changes a page.
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import threading
import time
from datetime import datetime
from pathlib import Path

from revenuechaser.core import config, settings_store
from revenuechaser.core.calendar import AMS
from revenuechaser.core.gics_map import UNCLASSIFIED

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
    ("module_leaps", "prem"): 1778,          # IBKR and ThetaData give no premium
}

STATE = "column_fill"        # the ops store's settings key: per board its columns, as ``app/board_alerts.py`` keeps its own
BY = "column fill"
_NOTHING = {"—", "–", "-", "N/A", "n/a", UNCLASSIFIED}


def filled(value) -> bool:
    """Whether a cell shows something. A zero and a No are values; a text of dashes only and "Unclassified" are none."""
    if value is None:
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return any(word not in _NOTHING for word in value.split())
    if isinstance(value, (list, tuple)):
        return any(filled(v) for v in value)
    return True


# ── the boards: each reader gives {table: (rows, {column: (label, read)})} of the files the last job wrote, or of the
# board's own answer where there is no file ──

def _keyed(labels: dict) -> dict:
    """The columns of rows that hold each value under the column's own key."""
    return {key: (label, lambda row, key=key: row.get(key)) for key, label in labels.items()}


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


#: What a screen says and filters of each company; a name falls back to its ticker, so it is never missing.
_COMPANY = {"sector": "Sector", "industry": "Industry", "market_cap": "Market cap", "earnings_date": "Earnings date"}
PARTS = 32          # detail parts read of a board: each holds a few companies, picked by a hash of the ticker


def _companies(prefix: str, detail) -> object:
    """Relatedness and Value Chain: the companies of the envelope, and the rows of a company's own table from ``PARTS`` of
    its parts: ``detail`` is ``(table, the rows' key in the part, its columns)``."""
    def read(page: Path) -> dict:
        from revenuechaser.core import v2_envelope, v2_parts
        table, key, columns = detail
        paths = [path for part, path in sorted(v2_parts.existing(page).items()) if part.startswith(prefix)][:PARTS]
        rows = [row for path in paths for company in _json(path)["data"]["tickers"].values() for row in company[key]]
        return {"rows": (_json(v2_envelope.envelope_path(page))["data"]["companies"], _keyed(_COMPANY)), table: (rows, columns)}
    return read


_PEERS = {**_keyed({"score": "Peer score", "percentile": "Peer percentile", "n_shared": "Peer shared tags"}),
          **{f"d{h}": (f"Peer {h}d", lambda peer, h=h: (peer.get("move") or {}).get(h)) for h in ("1", "3", "5", "10")},
          "beyond": ("Peer beyond SPY", lambda peer: peer.get("beyond_spy"))}


def _groups(page: Path) -> dict:
    from revenuechaser.core import v2_envelope
    data = _json(v2_envelope.envelope_path(page))["data"]
    names = [dict(zip(data["name_keys"], name)) for name in data["names"]]
    words = {key: (_COMPANY[key], lambda name, key=key: None if name.get(key) is None else data["vocab"][name[key]])
             for key in ("sector", "industry")}
    return {"rows": (names, {**_keyed(_COMPANY), **words}),
            "groups": (list(data["groups"].values()), {
                **_keyed({"mean_corr": "Tightness", "last_residual_pct": "Last move"}),
                "persist": ("Stability", lambda group: (group["persist"] or {}).get("jaccard"))})}


#: v2's fund table (``v2/web/src/rotation/data.ts``) and the macro table under it.
_FUND = {"quadrant": "Quadrant", "rs_1w": "RS 1W", "rs_1m": "RS 1M", "rs_3m": "RS 3M", "ratio": "RS-Ratio", "momentum": "RS-Mom",
         "close": "Price", "flow_1w": "Flow 1W", "flow_4w": "Flow 4W", "holders": "Holders", "held": "$ held"}
_MACRO = {"last": "Macro last", "chg_1w": "Macro 1w", "chg_4w": "Macro 4w", "chg_13w": "Macro 13w", "pct_1y": "Macro 1y pct"}


def _rotation(_page) -> dict:
    from revenuechaser.module_sector_rotation import v2_split
    board = v2_split.answer()
    if board["as_of"] is None:
        return {}
    money = v2_split.extras()["funds"]
    said = {key: (_FUND[key], lambda fund, key=key: money.get(fund["ticker"], {}).get(key, {}).get("text"))
            for key in ("flow_1w", "flow_4w", "holders", "held")}
    changes = {key: (_MACRO[key], lambda row, key=key: row[key]["n"]) for key in ("chg_1w", "chg_4w", "chg_13w")}
    return {"rows": (board["rows"], {**_keyed(_FUND), **said}),
            "macro": ((board["macro"] or {}).get("rows") or [], {**_keyed(_MACRO), **changes})}


def _leaps(_page) -> dict:
    from revenuechaser.module_leaps import board
    from revenuechaser.rcdata import read
    newest = board.payload()
    if newest is None:
        return {}
    # The opened share of a session needs the next evening's open interest: it is counted on the one before while the newest waits.
    sessions = read.far_contract_sessions()[:2]
    day = next((s for s in sessions if s["matched"]), sessions[-1])["session_date"]
    matched = newest if day.isoformat() == newest["session"] else board.payload(day)
    return {"rows": (newest["rows"], _keyed({"prem": "Premium", "vol": "Volume", "oi": "Open int."})),
            "matched": (matched["rows"], _keyed({"share": "Opened share"}))}


def _lists(_page) -> dict:
    """The US names of the longest list, on each tab, and the dates of the option names."""
    from revenuechaser.module_watchlists import board
    data = board.payload()
    if data is None:
        return {}
    longest = max((x for x in data["lists"] if x["id"] != board.SET_VIEW_ID), key=lambda x: x["symbols"] or 0)["id"]
    rows = [row for section in board.payload(longest)["sections"] for row in section["rows"] if row["cov"] == "us_equity"]
    out = {}
    for tab, title in board.TABS:
        columns = {key: f"{title} {label}" for key, label, *_ in board.COLUMNS[tab] if key != "t"}
        if tab == board.FIRST_TAB:
            out["rows"] = (rows, _keyed(columns))
        else:
            values = board.columns(longest, tab)["values"]
            out[tab] = ([values.get(row["sym"]) or {} for row in rows], _keyed(columns))
    options = list(board.columns(board.SET_VIEW_ID, "options")["values"].values())
    return {**out, "options": (options, _keyed({"qto": "Quotes to", "ivto": "IV to"}))}


#: SEC 13F's columns of one quarter: a new one starts empty while its filings arrive, so it is not named for that.
ARRIVING = ("sh_", "ch_")

#: board -> its name, its page in ``app/runners.py`` (None: no file, its reader asks the board) and its reader. The boards
#: without a table over many names (Welcome, News, SPX Gamma, Implied Probability, Financials, VIX and the like) have none.
READERS = {
    "module_earnings_radar": ("Earnings Radar", "EARNINGS_LATEST", _radar),
    "module_fundamentals": ("Fundamentals", "FUNDAMENTALS_LATEST", _enveloped("module_fundamentals")),
    "module_swing_potential": ("Swing Potential", "SWING_LATEST", _enveloped("module_swing_potential")),
    "module_asymmetric_growth": ("Asymmetric Growth", "ASYMMETRIC_GROWTH_LATEST", _growth),
    "module_lifecycle": ("Lifecycle", "LIFECYCLE_LATEST", _enveloped("module_lifecycle")),
    "module_sec_13f": ("SEC 13F", "SEC_13F_LATEST", _holdings),
    "module_relatedness": ("Relatedness", "RELATEDNESS_LATEST", _companies("peers-", ("peers", "peers", _PEERS))),
    "module_value_chain": ("Value Chain", "VALUE_CHAIN_LATEST", _companies(
        "graph-", ("links", "links", _keyed({"snippet": "Link evidence", "share_pct": "Link share of sales"})))),
    "module_comovement": ("Co-movement", "COMOVEMENT_LATEST", _groups),
    "module_sector_rotation": ("Sector Rotation", None, _rotation),
    "module_leaps": ("LEAPS", None, _leaps),
    "module_watchlists": ("Watch lists", None, _lists),
}


def count(board: str, page: Path | None = None) -> dict:
    """``{table: {"rows": n, "cols": {column: [label, rows with a value]}}}`` of the board's page, {} without one."""
    from revenuechaser.app import runners
    _, name, read = READERS[board]
    try:
        tables = read(page or (name and getattr(runners, name)))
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


#: board -> when this process last counted it, and the market data of that moment. A board without a file is due again after
#: ``EVERY`` seconds when a build has changed that data: the three take about 21 s together (Dell, 25 Dec 2026).
_counted: dict[str, tuple] = {}
EVERY = 3600
_LOCK = threading.Lock()      # two lanes end jobs at the same time, and each reads the state before it writes it


def _built() -> list:
    return sorted((p.name, p.stat().st_mtime_ns) for p in Path(config.MARKET_DIR).glob("*.duckdb"))


def after_job(boards: list[str]) -> dict:
    """Count the boards a job wrote and those that are due, and judge each. The answer is what the job's record keeps, of the
    boards it wrote: ``{board: {table: {"rows", "cols": {column: rows with a value}}}}``."""
    from revenuechaser.rcdata import ops
    with _LOCK:
        now, built = time.monotonic(), _built()
        due = [b for b, (_, page, _) in READERS.items()
               if b not in _counted or (page is None and now - _counted[b][0] >= EVERY and _counted[b][1] != built)]
        counted = {}
        for board in dict.fromkeys([*(b for b in boards if b in READERS), *due]):
            _counted[board] = (now, built)
            try:
                counts = count(board)
            except Exception:  # noqa: BLE001 - a board that cannot be read must not hide the others
                logger.exception("column fill of %s", board)
                continue
            if counts:
                counted[board] = counts
        if not counted:
            return {}
        states, day = _states(), datetime.now(AMS).date().isoformat()
        after = {board: judged(counts, states.get(board, {}), day) for board, counts in counted.items()}
        if changed := {b: json.dumps(s, ensure_ascii=False, separators=(",", ":")) for b, s in after.items() if s != states.get(b, {})}:
            ops.setting_change(STATE, changed, by=BY)
    return {board: {table: {"rows": page["rows"], "cols": {c: n for c, (_, n) in page["cols"].items()}}
                    for table, page in counted[board].items()} for board in boards if board in counted}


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
