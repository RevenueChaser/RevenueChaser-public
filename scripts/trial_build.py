"""Build ``fundamentals.duckdb`` twice on a copy, with the live and the new code, and list what differs (#3297).

    set -a; . <the server's path file>; set +a        (RC_STORE_DIR, where the builder's lock is, and both RC_MARKET roots)
    python -m revenuechaser.scripts.trial_build BEFORE AFTER --out DIR [--no-live]

``sec_count.py`` stops at the Parquet of ``sec/companyfacts``. This goes on to the served tables, for a change to
``rcdata/build/fundamentals/tables.py`` and to what it calls: an old and a new company number joined, Compustat beside the SEC,
the segments, the calendars. ``BEFORE`` is the commit that is live, ``AFTER`` the head of the pull request. Each builds the whole
store with its own code (``base.build_kind``, so no step is repeated here) in its own process, one after the other.

Nothing live is written and nothing is asked of a provider; the operational store of a side (its build issues) is a file of its
own, never the server's Redis. Both sides read the same Parquet: hard links under DIR, taken once, so a fetch that replaces a
file meanwhile changes neither side. DIR must therefore be on the disk of ``RC_MARKET_RAW_DIR``. The other serving files (the
spine) are read where they are. The builder's lock is held from start to end: no build runs beside
these two, for the memory, and the hourly one waits for its next turn. A build or a heavy fetch that runs already stops the
command (exit 2). avo allowed this run for every change of that code without a question each time (30 Dec 2026, #3297).

``DIR/facts.csv`` holds every value of ``fundamental_fact`` that changed, came or went, with the marks of ``sec_count.py``.
Every table that differs has a ``DIR/<name>.csv`` with its rows of one side only, at most ``LISTED`` a side.

BEFORE must be the code the live file was built with, and hold about what it holds: another build code of any source of it, or a
table with more than 1 % fewer rows, stops the comparison (exit 2), since a source that is missing on both sides would else read
as "nothing changed". ``--no-live`` skips that, to look at a past change, and prints no ``Live check:`` line. The same commit
twice with ``--no-live`` shows what differs without any change: it should be nothing.

shortcut: the check against the live file counts rows and does not compare them, because the live file was built from
yesterday's and today's Parquet. A view is compared by its definition and not by its rows: DuckDB writes the keys of a JSON
object in no fixed order, so equal rows would differ. A view reads the tables, whose rows are all compared. The code a build
uses from outside its own folder (``rcdata/build/cik_history.py``) is not part of what the live file notes, so another
version of it goes unseen. A build on the live copy (the hourly one, changed companies only) is not tried, only the whole
build.
"""
from __future__ import annotations

import argparse
import errno
import os
import signal
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

KIND, DATASET = "fundamentals", "fundamentals/tables"
LISTED = 5000


def _worker(tree: str, as_of: str) -> int:
    """Build the store with the code under ``tree``/revenuechaser, into the folders the environment names."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, tree)
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build import DATASETS, base
    for path, home in ((base.__file__, tree), (serving.live_path(KIND), "."), (serving.prev_path(KIND), "."),
                       (base.parquet_root(), "..")):
        if not Path(path).resolve().is_relative_to(Path(home).resolve()):
            raise RuntimeError(f"{path} is outside {Path(home).resolve()}: wrong code, or a target that is not the trial's")
    # One run id and one day on both sides: the rows carry them.
    base.build_kind(base.RunContext(run_id="trial-build", dataset=DATASET, as_of=date.fromisoformat(as_of)), DATASETS[DATASET])
    return 0


def link_parquet(live: Path, copy: Path) -> None:
    """``copy``: the Parquet files of the tree ``live`` as they are now, each a hard link. ``base.write_parquet`` replaces such a
    file and never writes into it; the small notes beside them are rewritten in place, and no build reads one."""
    from revenuechaser.scripts.sec_count import Stop
    for folder, _, files in os.walk(live, followlinks=True):
        here = copy / Path(folder).relative_to(live)
        here.mkdir(parents=True)
        for name in (f for f in files if f.endswith(".parquet")):
            try:
                os.link(Path(folder, name), here / name)
            except FileNotFoundError:                # taken away since it was listed
                continue
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                raise Stop(f"{copy} is not on the disk of {live}: choose another --out") from None


def build_side(tree: Path, raw_root: Path, work: Path, as_of: str) -> Path:
    """The store built with the code in ``tree`` from the Parquet under ``raw_root``; its file, under ``work``."""
    from revenuechaser.core import config
    from revenuechaser.rcdata import serving
    from revenuechaser.scripts.sec_count import Stop
    market = work / "market"
    market.mkdir()
    for kind in serving.KINDS:
        live = Path(config.MARKET_DIR, f"{kind}.duckdb")
        if kind != KIND and live.exists():
            (market / live.name).symlink_to(live.resolve())
    # Empty and not absent, so that no ``.env`` fills them in: the server's operational store is on Redis.
    env = {**os.environ, "RC_REDIS_URL": "", "RC_REDIS_NAMESPACE": "",
           "RC_MARKET_DIR": str(market), "RC_MARKET_RAW_DIR": str(raw_root), "TMPDIR": str(work),
           **{name: str(work / name.lower()) for name in (
               "RC_STORE_DIR", "RC_CACHE_DIR", "RC_EDGAR_DOCS_DIR", "RC_TMP_DIR", "RC_TMP_HDD_DIR", "RC_DUCKDB_TEMP_DIR",
               "RC_SERVING_PREV_DIR")}}
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(tree), as_of], env=env, cwd=work)
    built = market / f"{KIND}.duckdb"
    if run.returncode or not built.exists():
        raise Stop(f"{work.name}: the store was not built with the code in {tree}")
    return built


def _tables(con, side: str) -> dict[str, dict[str, str]]:
    """Every table of the attached file ``side`` but the build's own notes: its columns, each with its type."""
    from revenuechaser.rcdata import serving
    out: dict[str, dict[str, str]] = {}
    for table, column, kind in con.execute("""
            SELECT table_name, column_name, data_type FROM duckdb_columns() SEMI JOIN duckdb_tables() USING (database_name, table_name)
            WHERE database_name = ? ORDER BY table_name, column_index""", [side]).fetchall():
        if table not in (*serving.META_TABLES, serving.VERSION_TABLE, serving.WINDOW_TABLE):
            out.setdefault(table, {})[column] = kind
    return out


def _views(con, side: str) -> dict[str, str]:
    """The definition of every view of the attached file ``side``."""
    return dict(con.execute("SELECT view_name, sql FROM duckdb_views() WHERE database_name = ? AND NOT internal", [side]).fetchall())


def check_live(con) -> None:
    """Stop when the attached ``live`` file was built by other code than ``old``, or a table of ``old`` holds clearly fewer rows."""
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build import dirty
    from revenuechaser.scripts.sec_count import Stop
    other = [name or "what every store shares" for (name,) in con.execute(
        f"""SELECT dataset FROM old.{dirty.RULES_TABLE} o FULL JOIN live.{dirty.RULES_TABLE} l USING (dataset)
            WHERE o.fingerprint IS DISTINCT FROM l.fingerprint ORDER BY dataset""").fetchall()]
    if other:
        raise Stop(f"the live file was not built with BEFORE's code ({', '.join(other)}): name the live commit, or wait for its "
                   "first build")
    built, short = _tables(con, "old"), []
    for table in _tables(con, "live"):
        live = con.execute(f'SELECT count(*) FROM live."{table}"').fetchone()[0]
        mine = con.execute(f'SELECT count(*) FROM old."{table}"').fetchone()[0] if table in built else 0
        if mine < live * (1 - serving.MAX_SHRINK) and table not in serving.SHRINKS_BY_CHOICE:
            short.append(f"{table} {mine} of {live} rows")
    if short:
        raise Stop(f"BEFORE does not hold what the live file holds: {', '.join(short)}. Is every source's Parquet there?")


def compare(con, out: Path) -> dict[str, int]:
    """Write how the attached files ``old`` and ``new`` differ to CSV files in ``out``; the counts of the facts, how many
    tables differ and how many views are defined in another way."""
    from revenuechaser.scripts import sec_count
    for table, side in (("before", "old"), ("after", "new")):
        con.execute(f"CREATE TABLE {table} AS SELECT cik, field, period_type, period_end, value, accn FROM {side}.fundamental_fact")
    con.execute("""CREATE TABLE names AS SELECT f.cik, any_value(coalesce(c.entity_name, c.name)) AS entity_name
                   FROM (SELECT cik FROM before UNION SELECT cik FROM after) f
                   LEFT JOIN old.fundamental_company c USING (cik) GROUP BY f.cik""")
    counts = sec_count.differences(con, out / "facts.csv")
    sec_count.print_marked(con)
    old, new = _tables(con, "old"), _tables(con, "new")
    counts["tables"] = 0
    for name in sorted({*old, *new}):
        if name not in old or name not in new:
            counts["tables"] += 1
            print(f"{name}: only {'AFTER' if name in new else 'BEFORE'} has it")
            continue
        columns = ", ".join(f'"{c}"' for c in old[name] if c in new[name])
        only = {}
        for side, other in (("old", "new"), ("new", "old")):
            con.execute(f'CREATE OR REPLACE TABLE only_{side} AS SELECT {columns} FROM {side}."{name}" '
                        f'EXCEPT ALL SELECT {columns} FROM {other}."{name}"')
            only[side] = con.execute(f"SELECT count(*) FROM only_{side}").fetchone()[0]
        moved = sorted({column for column, _ in {*old[name].items()} ^ {*new[name].items()}})
        if any(only.values()) or moved:
            counts["tables"] += 1
            print(f"{name}: {only['old']} rows only BEFORE has, {only['new']} only AFTER"
                  + (f"; columns new, gone or of another type: {', '.join(moved)}" if moved else ""))
            target = str(out / f"{name}.csv").replace("'", "''")
            con.execute(f"""COPY (FROM (SELECT 'before' AS side, * FROM only_old ORDER BY ALL LIMIT {LISTED}) UNION ALL
                                  FROM (SELECT 'after' AS side, * FROM only_new ORDER BY ALL LIMIT {LISTED}))
                            TO '{target}' (HEADER)""")
    old_views, new_views = _views(con, "old"), _views(con, "new")
    redefined = sorted(v for v in {*old_views, *new_views} if old_views.get(v) != new_views.get(v))
    counts["views"] = len(redefined)
    if redefined:
        print(f"views new, gone or defined in another way (their rows are not compared): {', '.join(redefined)}")
    return counts


def main(argv: list[str]) -> int:
    if argv[:1] == ["--worker"]:
        return _worker(*argv[1:])
    ap = argparse.ArgumentParser(prog="trial_build", description=__doc__.split("\n\n")[0])
    ap.add_argument("before", help="the live commit")
    ap.add_argument("after", help="the head of the pull request")
    ap.add_argument("--out", type=Path, required=True, metavar="DIR", help="an empty or new folder for the CSV files and the work")
    ap.add_argument("--no-live", action="store_true", help="do not compare BEFORE with the live file")
    a = ap.parse_args(argv)
    import duckdb

    from revenuechaser.core import calendar, config, job_lock
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build import base
    from revenuechaser.scripts.sec_count import Stop, commit, unpack
    live, repo = serving.live_path(KIND), Path(__file__).resolve().parents[1]
    unset = [name for name in ("RC_STORE_DIR", "RC_MARKET_DIR", "RC_MARKET_RAW_DIR") if not os.environ.get(name)]
    if unset:
        raise Stop(f"{', '.join(unset)} not set: they name the live roots, and the lock is in the first")
    if not live.exists() or not base.parquet_root().is_dir():
        raise Stop(f"no {live} or no {base.parquet_root()}")
    if a.out.resolve().is_relative_to(Path(config.MARKET_RAW_DIR).resolve()):
        raise Stop(f"{a.out} is inside the live raw root")
    a.out.mkdir(parents=True, exist_ok=True)
    if any(a.out.iterdir()):
        raise Stop(f"{a.out} is not empty: an older result must not look like this run's")
    commits, as_of = {side: commit(repo, getattr(a, side)) for side in ("before", "after")}, calendar.today_ny().isoformat()
    if commits["before"] == commits["after"] and not a.no_live:
        raise Stop("BEFORE and AFTER are the same commit: nothing to compare")
    busy = base.idle_problem()
    if busy:
        raise Stop(f"not started: {busy}")
    with (job_lock.acquire(base.BUILDER_LOCK) as got,
          tempfile.TemporaryDirectory(prefix="trial-build-", dir=a.out) as tmp):
        if not got:
            raise Stop("not started: another build has just begun")
        top, built = Path(tmp).resolve(), {}
        link_parquet(Path(config.MARKET_RAW_DIR, "parquet"), top / "parquet")
        with duckdb.connect(config={"memory_limit": "4GB", "temp_directory": str(top / "spill")}) as con:
            for side, name in (("before", "old"), ("after", "new")):
                (top / side).mkdir()
                built[name] = build_side(unpack(repo, commits[side], top / side), top, top / side, as_of)
                con.execute(f"ATTACH {base.sql_path(built[name])} AS {name} (READ_ONLY)")
                if name == "old" and not a.no_live:
                    con.execute(f"ATTACH {base.sql_path(live)} AS live (READ_ONLY)")
                    check_live(con)
                    con.execute("DETACH live")
            n = compare(con, a.out)
    print(f"{n['companies']} companies: {n['changed']} values changed, {n['new']} new, {n['lost']} lost, {n['marked']} marked; "
          f"{n['tables']} tables differ, {n['views']} views redefined; {a.out}")
    if a.no_live:
        print("BEFORE was not compared with the live file, so this is no live check")
        return 0
    print(f"\nLive check: {commits['after']}, trial build of {n['companies']} companies, {n['changed']} changed, {n['lost']} lost, "
          f"{n['marked']} marked, {n['tables']} tables differ, {n['views']} views redefined (against {commits['before'][:9]})")
    return 0


if __name__ == "__main__":
    # Stopped from outside, it ends like Ctrl-C: the running build is ended, the work folder removed, the lock given back.
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:               # ``nohup``: a logout does not end it
            signal.signal(number, lambda *_: sys.exit(1))
    sys.exit(main(sys.argv[1:]))
