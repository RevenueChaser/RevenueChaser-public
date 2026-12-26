"""Staging of the prices store: the spine's helpers (``create``, ``count``, ``partitions``) and the live comparison
against ``prices.duckdb``.

A TEMP table lives in the build connection, not in the file, so staging never reaches ``prices.duckdb``; every
source creates its staging tables even with no Parquet yet (empty, typed), so ``prices/serving`` never meets a
missing table.
"""
from __future__ import annotations

import os
from pathlib import Path

import duckdb

from .. import base
from ..spine.stage import count, create, partitions  # noqa: F401 - the one staging helper, shared with the spine
from . import KIND

#: How many security chunks a whole ``prices`` build runs in (#654): each chunk stages and builds the WRDS history of
#: one contiguous range of security ids, so the spill is about 1/N of a single pass. ``1`` is the single pass.
CHUNKS_ENV = "RC_PRICES_CHUNKS"
CHUNKS_DEFAULT = 16


def chunks() -> int:
    """``RC_PRICES_CHUNKS`` as a positive whole number; empty or invalid keeps ``CHUNKS_DEFAULT``."""
    try:
        n = int(os.getenv(CHUNKS_ENV, "").strip())
    except ValueError:
        return CHUNKS_DEFAULT
    return n if n > 0 else CHUNKS_DEFAULT


def write_rows(rows: list[dict], schema: list[tuple[str, str]], final: Path, order: str = "") -> Path:
    """Write ``rows`` typed by ``schema`` to the Parquet file ``final`` (``.tmp`` and a rename)."""
    con = base.scratch_con()
    try:
        base.rows_table(con, "rows_out", schema, rows)
        return base.write_parquet(con, "SELECT * FROM rows_out" + (f" ORDER BY {order}" if order else ""), final)
    finally:
        con.close()


def read_rows(path: Path) -> list[dict]:
    """Every row of one Parquet file, as dicts (``[]`` when it does not exist)."""
    if not path.is_file():
        return []
    con = base.scratch_con()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(path)})")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()


def compare_live(con: duckdb.DuckDBPyConnection, table: str, columns: list[str], where: str = "") -> tuple[int, int]:
    """``(added, removed)``: rows of the build's ``table`` against the live ``prices.duckdb`` on ``columns``, both
    sides filtered by ``where``. No live file or table: every row is added."""
    cols = ", ".join(f'"{c}"' for c in columns)
    cond = f" WHERE {where}" if where else ""
    new = f'SELECT {cols} FROM "{table}"{cond}'
    new_rows = int(con.execute(f"SELECT count(*) FROM ({new})").fetchone()[0])
    from ... import serving
    live = serving.live_path(KIND)
    if not live.exists():
        return new_rows, 0
    con.execute(f"ATTACH {base.sql_path(live)} AS live_prices (READ_ONLY)")
    try:
        known = {r[0] for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'live_prices'").fetchall()}
        if table not in known:
            return new_rows, 0
        old = f'SELECT {cols} FROM live_prices."{table}"{cond}'
        added = con.execute(f"SELECT count(*) FROM ({new} EXCEPT ALL {old})").fetchone()[0]
        removed = con.execute(f"SELECT count(*) FROM ({old} EXCEPT ALL {new})").fetchone()[0]
        return int(added), int(removed)
    finally:
        con.execute("DETACH live_prices")


def live_served(con: duckdb.DuckDBPyConnection, table: str = "price_bar_daily") -> dict[str, int]:
    """Rows per security id the live ``prices.duckdb``'s ``table`` serves, the index bars aside; empty with no live
    file or table. Read from the file on disk, so a build on the live copy sees what is live, not its own
    half-rebuilt copy."""
    from ... import serving
    live = serving.live_path(KIND)
    if not live.exists():
        return {}
    con.execute(f"ATTACH {base.sql_path(live)} AS live_served (READ_ONLY)")
    try:
        if not con.execute("SELECT count(*) FROM duckdb_tables() WHERE database_name = 'live_served' "
                           "AND table_name = ?", [table]).fetchone()[0]:
            return {}
        return dict(con.execute(f'SELECT security_id, count(*) FROM live_served."{table}" '
                                "WHERE security_id NOT LIKE 'index:%' GROUP BY 1").fetchall())
    finally:
        con.execute("DETACH live_served")


def carry_live(con: duckdb.DuckDBPyConnection, ids: list[str], table: str = "price_bar_daily") -> int:
    """Copy the live file's ``table`` rows of ``ids`` into the build's (by column name); the rows copied."""
    from ... import serving
    if not ids:
        return 0
    con.execute(f"ATTACH {base.sql_path(serving.live_path(KIND))} AS live_carry (READ_ONLY)")
    try:
        before = count(con, table)
        con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM live_carry."{table}" '
                    "WHERE security_id IN (SELECT unnest(?))", [ids])
        return count(con, table) - before
    finally:
        con.execute("DETACH live_carry")


def carry_live_days(con: duckdb.DuckDBPyConnection, days: str, source: str) -> tuple[int, list[str]]:
    """Copy the live file's ``source`` bars of the ``(security_id, session_date, close)`` rows of ``days`` that the
    build holds no ``source`` bar for, in place of another source's bar of that day; the number copied and their
    security ids."""
    from ... import serving
    con.execute(f"ATTACH {base.sql_path(serving.live_path(KIND))} AS live_carry (READ_ONLY)")
    try:
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _carried AS
            SELECT l.* FROM live_carry.price_bar_daily l SEMI JOIN {days} d USING (security_id, session_date, close)
            WHERE l.source = ? AND NOT EXISTS (
                SELECT 1 FROM price_bar_daily b WHERE b.security_id = l.security_id
                AND b.session_date = l.session_date AND b.source = l.source)""", [source])
        con.execute("DELETE FROM price_bar_daily WHERE (security_id, session_date) IN "
                    "(SELECT (security_id, session_date) FROM _carried)")
        con.execute("INSERT INTO price_bar_daily BY NAME SELECT * FROM _carried")
        ids = con.execute("SELECT DISTINCT security_id FROM _carried ORDER BY 1").fetchall()
        return count(con, "_carried"), [i for (i,) in ids]
    finally:
        con.execute("DETACH live_carry")


def carry_reports(con: duckdb.DuckDBPyConnection, table: str = "wrds_price_diff") -> int:
    """Copy the live file's older reports into the build's ``table`` (by column name): every live row whose
    ``(comparison, as_of)`` the build does not hold, so a whole build keeps the ``as_of`` series instead of
    starting it again (plan v2 step 3, #1413 P-C). A row with no ``as_of`` is no report and is not kept. The rows
    copied; none with no live file or table."""
    from ... import serving
    live = serving.live_path(KIND)
    if not live.exists():
        return 0
    con.execute(f"ATTACH {base.sql_path(live)} AS live_reports (READ_ONLY)")
    try:
        if not con.execute("SELECT count(*) FROM duckdb_tables() WHERE database_name = 'live_reports' "
                           "AND table_name = ?", [table]).fetchone()[0]:
            return 0
        before = count(con, table)
        con.execute(f'''INSERT INTO "{table}" BY NAME SELECT l.* FROM live_reports."{table}" l
            WHERE l.as_of IS NOT NULL AND NOT EXISTS (SELECT 1 FROM "{table}" b
                  WHERE b.comparison = l.comparison AND b.as_of = l.as_of)''')
        return count(con, table) - before
    finally:
        con.execute("DETACH live_reports")


def carry_live_as(con: duckdb.DuckDBPyConnection, pairs: dict[str, str], table: str = "price_bar_daily") -> int:
    """Copy the live file's ``table`` rows of each old id of ``pairs`` under its new id, for the sessions the build
    holds no row of the new id for (the build's own row wins its session); the rows copied."""
    from ... import serving
    if not pairs:
        return 0
    con.execute("CREATE OR REPLACE TEMP TABLE _rekey (old_id TEXT, new_id TEXT)")
    con.executemany("INSERT INTO _rekey VALUES (?, ?)", sorted(pairs.items()))
    con.execute(f"ATTACH {base.sql_path(serving.live_path(KIND))} AS live_carry (READ_ONLY)")
    try:
        before = count(con, table)
        con.execute(f'''INSERT INTO "{table}" BY NAME
            SELECT l.* REPLACE (k.new_id AS security_id) FROM live_carry."{table}" l
            JOIN _rekey k ON k.old_id = l.security_id
            WHERE NOT EXISTS (SELECT 1 FROM "{table}" b WHERE b.security_id = k.new_id
                              AND b.session_date = l.session_date)''')
        return count(con, table) - before
    finally:
        con.execute("DETACH live_carry")


def view(con: duckdb.DuckDBPyConnection, name: str, schema: list[tuple[str, str]], files=(),
         added_later=()) -> None:
    """``CREATE TEMP VIEW name`` over ``files`` (Parquet, by name), typed by ``schema``: what :func:`create` would
    load, read where it is used instead of copied into the build. A build on the live copy (#446) reads the WRDS
    history whole only for the identity (the universe, the PERMNO link) and stages a narrow slice of it for the rows
    it rebuilds (``incremental``); a whole TEMP copy of 40 years of ``comp.secd`` is what filled 92 GB of spill."""
    files = sorted(Path(f) for f in files)
    if not files:
        empty = ", ".join(f'CAST(NULL AS {t}) AS "{c}"' for c, t in schema)
        con.execute(f"CREATE OR REPLACE TEMP VIEW {name} AS SELECT {empty} WHERE false")
        return
    src = f"read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true)"
    later = set(added_later)
    if later:
        have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
        later &= {c for c, _ in schema} - have
    typed = ", ".join(f'CAST(NULL AS {t}) AS "{c}"' if c in later else f'CAST("{c}" AS {t}) AS "{c}"'
                      for c, t in schema)
    con.execute(f"CREATE OR REPLACE TEMP VIEW {name} AS SELECT {typed} FROM {src}")
