"""Say when a store build brought far fewer names for a session than for the sessions before it (#3168).

On 17 Dec 2026 ``iv_daily`` fell from 4,765 to 4,230 names of ThetaData, and nothing said so for eleven days: the
build was green, because its shrink check compares rows it already served, not a new session with the one before.

After a kind's file is built, ``after_build`` counts the distinct names per session, and per source where a table has
one, of **every** table with a session and a name column (avo, 28 Dec 2026), found in the file itself, so a new table
is counted from its first build. A session under ``LINE`` of the median of the ``BEFORE`` sessions before it is one
open ``build_issues`` row, which stays until a later session is back at that same median's line. A table with fewer
sessions than that, a table without a session (a filing, a holding, a security), a source of fewer than ``MIN_NAMES`` names, a source in ``ENDED`` and a table in ``NO_LINE`` are
not judged. The lines were set from the stored sessions of 1 Sep to 24 Dec 2026.

It reads the built file and writes ops rows only: it fails no build, and it judges a served session, so the number of
names a source asks a day (Yahoo's float and estimates) is not its business.

Outside ``rcdata/build`` for the reason ``retried_issues`` is: a change here restates no table.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from statistics import median

from . import ops, serving

logger = logging.getLogger(__name__)

ISSUE = "names_dropped"
BEFORE = 10
LINE = 0.90
MIN_NAMES = 20
#: Calendar days read back: about 80 sessions, so a drop stays named for about 70 when nothing ends it.
WINDOW_DAYS = 120
DAYS = ("session_date", "settlement_date", "list_date")
NAMES = ("security_id", "ticker", "symbol", "series_id")

#: A table's own line where ``LINE`` would ring on an ordinary session: under the lowest one stored.
LINES = {
    "option_far_contract": 0.80,        # 0.851 on 24 Dec 2026, a half day: only far contracts that traded have a row
    "regsho_threshold": 0.70,           # 0.80 on 11 Nov 2026, of about 95 names
    "sec_ftd": 0.80,                    # 0.904 on 29 Sep 2026
}
#: table -> why no share of its names says that a build went wrong.
NO_LINE = {
    "option_eod": "the names of the option watch list, which a person changes",
    "option_expiry": "the names of the option watch list, which a person changes",
    "option_strike": "the names of the option watch list, which a person changes",
    "option_daily": "the names of the option watch list, which a person changes",
    "option_quote": "the option watch list and the names that report soon, another number every week",
    "er_options": "the names that report soon, another number every day",
    "report_option_day": "the names that report within ten sessions, another number every day",
    "report_option_cover": "the names that report within ten sessions, another number every day",
    "price_revision": "a row only where a stored bar was corrected",
    "delisted_price_bar_daily": "names that stopped trading: the newest sessions always hold fewer",
}
#: source -> why it gives no session any more.
ENDED = {"uw": "Unusual Whales: the last session is 4 Dec 2026", "ibkr": "IBKR's option read was switched off on 10 Dec 2026 (#2019)"}


def owner(kind: str) -> str:
    """The ``build_issues`` dataset the kind's rows stand under."""
    return f"session_names/{kind}"


def dropped(sessions: list[tuple[date, int]], line: float = LINE) -> tuple[date, int, float] | None:
    """``(day, names, median before)`` of the drop that still stands at the newest session, or None."""
    held = None
    for i, (day, names) in enumerate(sessions):
        if held and names >= line * held[2]:
            held = None
        if held is None and i >= BEFORE:
            before = median(n for _, n in sessions[i - BEFORE:i])
            if before >= MIN_NAMES and names < line * before:
                held = (day, names, before)
    return held


def tables(con) -> list[tuple[str, str, str, bool]]:
    """``(table, day column, name column, has a source column)`` of every served table that has both."""
    cols: dict[str, dict[str, str]] = {}
    for table, column, kind in con.execute(
            "SELECT c.table_name, c.column_name, c.data_type FROM duckdb_columns() c JOIN duckdb_tables() t "
            "USING (database_name, schema_name, table_name) WHERE NOT t.internal AND c.table_name NOT LIKE 'stg_%' "
            "ORDER BY 1, c.column_index").fetchall():
        cols.setdefault(table, {})[column] = kind
    out = []
    for table, have in cols.items():
        day = next((c for c in DAYS if have.get(c) == "DATE"), None)
        name = next((c for c in NAMES if c in have), None)
        if day and name:
            out.append((table, day, name, "source" in have))
    return out


def counts(con, table: str, day: str, name: str, by_source: bool) -> dict[str | None, list[tuple[date, int]]]:
    """Per source (None: the table names none) its ``(session, distinct names)``, oldest first, from its own first
    session on. A session the table holds and the source gave no row for counts 0: a source that went away. The newest session is left out for a source that has no row of
    it yet, because sources land at their own hours (the ``index:SPX`` bar is a session ahead of the equity bars)."""
    source = "source" if by_source else "NULL"
    rows = con.execute(
        f"SELECT {source}, {day}, count(DISTINCT {name}) FROM {table} WHERE {day} <= current_date AND {day} > "
        f"(SELECT max({day}) FROM {table} WHERE {day} <= current_date) - {WINDOW_DAYS} GROUP BY 1, 2").fetchall()
    days = sorted({d for _, d, _ in rows})
    out = {}
    for src in sorted({s for s, _, _ in rows}, key=str):
        have = {d: n for s, d, n in rows if s == src}
        out[src] = [(d, have.get(d, 0)) for d in days
                    if d >= min(have) and (d in have or d != days[-1])]
    return out


def check(con) -> list[tuple[str, str, str]]:
    """The drops that stand in the open serving file ``con``, as ``sync_issues`` rows."""
    found = []
    for table, day, name, by_source in tables(con):
        if table in NO_LINE:
            continue
        for source, sessions in counts(con, table, day, name, by_source).items():
            drop = None if source in ENDED else dropped(sessions, LINES.get(table, LINE))
            if drop:
                at, names, before = drop
                found.append((ISSUE, f"{table} {source or ''} {at}".replace("  ", " "), json.dumps(
                    {"table": table, "source": source, "session": at.isoformat(), "names": names, "before": round(before)})))
    return found


def after_build(kind: str) -> int:
    """Count the live ``kind`` file and make its open rows what stands now; the number of drops. A failure is a line
    in the log, never the build's."""
    try:
        with serving.open_read(kind) as con:
            found = check(con)
        ops.sync_issues(owner(kind), [ISSUE], found)
    except Exception as e:  # noqa: BLE001 - the file is built and served; a count that failed is not its failure
        logger.warning("session names of %s not counted: %s: %s", kind, type(e).__name__, e)
        return 0
    return len(found)


def named(limit: int = 20) -> list[dict]:
    """The open drops of every kind, for home-server's Grafana Home."""
    return [{"kind": kind, **json.loads(row["detail"]), "found_on": row["found_on"]}
            for kind in serving.KINDS for row in ops.open_issues_of_kind(owner(kind), ISSUE, limit)]
