"""``thetadata/report_option_days`` (#2963, part 5): the option buying and selling of the ten sessions before each past
earnings report, loaded once from two finished files. No provider is asked.

**The files** stand in ``raw/thetadata/report_option_days/`` (:func:`folder`), copied there by hand from the backtest
that made them out of ThetaData's trades (claude-coordinator, Earnings Radar backtest BT06):

- ``days.10.parquet``: per report, session and group (``short`` or ``leaps``) the bullish and bearish dollars of the
  trades of 10 contracts and 10,000 dollars or more, packages in (``up``, ``down``) and single prints alone (``s_up``,
  ``s_down``). It has a row only for a session with such a trade;
- ``cover.10.parquet``: one row per report and asked session with what the provider answered. It is what tells "no big
  trade" (read, no row in the other file) from "not read".

**The lock.** ``load.json`` beside them names what may be loaded: ``{"days_sha256": ..., "cover_sha256": ...,
"ledger": ...}``, the last being the backtest ledger's row that says BT06 was run or stopped. Shown before that, these
days would spend the test's own reports. Without the file, with a ledger text that does not name BT06, or with a file
whose sha256 differs, the run fails and writes nothing. The dataset is ``attended``: no pass ever starts it, not after a
first load either; a person does (``python -m revenuechaser.rcdata.build run --dataset thetadata/report_option_days``),
whole: with ``--no-duckdb`` it is refused, because such a run holds no builder lock and a build beside it could read the
days of one pair and the cover of another.
The names stand in a file and not in the request, because a request carries dates, tiers and names only and the two
files are put there by hand anyway.

**The rows**: ``report_option_day`` and ``report_option_cover`` (``tables.py``, options 11), ``security_id`` being the
files' ``gvkey:iid``, the prices store's own key. Each table is one Parquet file, written whole, so a corrected pair of
files replaces every row and the same pair gives the same rows. A load writes the cover first with no session read
(``UNFINISHED``), then the days, then the true cover: a load that dies on the way, or a build that comes between, reads
as not read, never as quiet, and the next run does it again. Read by ``read.report_option_days``.
Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from . import KIND, tables

NAME = "thetadata/report_option_days"
SOURCE = tables.REPORT_OPTION_DAYS_SOURCE
OWNED = ("report_option_day", "report_option_cover")
DAYS_FILE, COVER_FILE, LOAD_FILE = "days.10.parquet", "cover.10.parquet", "load.json"
TEST = "BT06"                          # the ledger row must name it
STATES = ("answered", "no data", "unknown symbol", "no ticker that day")
GROUPS = ("short", "leaps")
UNFINISHED = "load not finished"      # the reason of every session while a load is under way


def folder() -> Path:
    return base.raw_root() / "thetadata" / "report_option_days"


def typed_path() -> Path:
    return folder() / "typed.json.gz"


def partition(table: str) -> Path:
    """The table's one file, under the partition name ``tables`` reloads whole when it changes."""
    return tables.ticker_partition_path(SOURCE, table, "all")


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_load() -> dict:
    """``load.json``, or a ``SourceError`` that says what is missing."""
    path = folder() / LOAD_FILE
    if not path.exists():
        raise base.SourceError(f"refused: no {LOAD_FILE} in {folder()}; it names the two sha256 and the ledger row")
    try:
        load = json.loads(path.read_text(encoding="utf-8"))
        load = {k: load[k].strip() for k in ("days_sha256", "cover_sha256", "ledger")}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        why = f"refused: {LOAD_FILE} needs days_sha256, cover_sha256 and ledger as text ({e!r})"
        raise base.SourceError(why) from e
    if not re.search(rf"\b{TEST}\b", load["ledger"]):
        raise base.SourceError(f"refused: {LOAD_FILE} names no ledger row that says {TEST} was run or stopped")
    return load


def check_files(load: dict) -> None:
    for name, want in ((DAYS_FILE, load["days_sha256"]), (COVER_FILE, load["cover_sha256"])):
        path = folder() / name
        if not path.exists():
            raise base.SourceError(f"refused: {name} is not in {folder()}")
        if (got := _sha256(path)) != want.lower():
            raise base.SourceError(f"refused: {name} has sha256 {got}, {LOAD_FILE} says {want}")


def _read(con: duckdb.DuckDBPyConnection) -> None:
    """The two files as temp tables ``cover`` and ``days``."""
    con.execute(f"""CREATE TEMP TABLE cover AS SELECT sid::TEXT AS security_id, rdq::DATE AS report_day, t0::DATE AS t0,
        d::DATE AS session_date, state, coalesce(close_t0 AND state = 'answered', false) AS read,
        CASE WHEN close_t0 IS NOT TRUE THEN 'no close on t0' WHEN state <> 'answered' THEN state END AS reason
        FROM read_parquet({base.sql_path(folder() / COVER_FILE)})""")
    con.execute(f"""CREATE TEMP TABLE days AS SELECT sid::TEXT AS security_id, rdq::DATE AS report_day, grp,
        d::DATE AS session_date, up::DOUBLE AS up, down::DOUBLE AS down, s_up::DOUBLE AS s_up, s_down::DOUBLE AS s_down
        FROM read_parquet({base.sql_path(folder() / DAYS_FILE)})""")


def _faults(con: duckdb.DuckDBPyConnection) -> list[str]:
    """What the tables could not say truly: each fault with its count, empty when the files are sound."""
    states, groups = (", ".join(f"'{v}'" for v in values) for values in (STATES, GROUPS))
    cover_key, day_key = "security_id, report_day, session_date", "security_id, report_day, grp, session_date"
    counts = {
        "cover rows with an unknown state": f"FROM cover WHERE state IS NULL OR state NOT IN ({states})",
        "cover rows without a key":
            "FROM cover WHERE coalesce(trim(security_id), '') = '' OR report_day IS NULL OR session_date IS NULL "
            "OR t0 IS NULL",
        "cover rows of a session after t0": "FROM cover WHERE session_date > t0",
        "cover keys twice": f"FROM (SELECT 1 FROM cover GROUP BY {cover_key} HAVING count(*) > 1)",
        "days of an unknown group": f"FROM days WHERE grp IS NULL OR grp NOT IN ({groups})",
        "days with dollars missing or below zero":
            "FROM days WHERE NOT coalesce(up >= 0 AND down >= 0 AND s_up >= 0 AND s_down >= 0 "
            "AND isfinite(up + down + s_up + s_down), false)",
        "day keys twice": f"FROM (SELECT 1 FROM days GROUP BY {day_key} HAVING count(*) > 1)",
        "days on a session the cover does not call read":
            f"FROM days ANTI JOIN (SELECT * FROM cover WHERE read) c USING ({cover_key})"}
    out = [f"{n:,} {what}" for what, sql in counts.items()
           if (n := con.execute(f"SELECT count(*) {sql}").fetchone()[0])]
    asked, read_, days = con.execute(
        "SELECT count(*), count(*) FILTER (read), (SELECT count(*) FROM days) FROM cover").fetchone()
    if not asked:
        out.append("the cover is empty")
    if read_ and not days:
        out.append(f"no day at all for {read_:,} read sessions")
    return out


class ReportOptionDays:
    name = NAME
    kind = KIND
    providers = ("thetadata",)         # whose trades these are; no call is made
    tables = OWNED
    cadence = "quarterly"              # what the screen shows; never due, see ``attended``
    attended = True                    # never due by itself, before or after the first load
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        load = read_load()
        if ctx.skip_build and not base.raw_only():
            raise base.SourceError("refused: this load runs whole, without --no-duckdb (see the module doc)")
        if typed_path().exists() and base.read_raw_json(typed_path())["load"] == load \
                and all(partition(t).exists() for t in OWNED):
            return []
        check_files(load)
        return [folder() / LOAD_FILE]

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        load = read_load()
        con = base.scratch_con()
        try:
            _read(con)
            check_files(load)          # after the read: what stands in ``con`` is what the lock names
            if faults := _faults(con):
                raise base.SourceError(f"refused: {'; '.join(faults)}")
            ledger = load["ledger"].replace("'", "''")
            run = ctx.run_id.replace("'", "''")
            extra = (f"'{ledger}' AS ledger, 'thetadata' AS source, session_date AS source_as_of, "
                     f"{time.time()!r}::DOUBLE AS fetched_at, '{run}' AS run_id, false AS observed")
            if not base.raw_only():    # from here until the end the pair on disk counts as not loaded
                base.write_raw_json(typed_path(), {"load": None, "run_id": ctx.run_id})
            days, cover = OWNED
            for name, rows in ((cover, f"(SELECT * REPLACE (false AS read, '{UNFINISHED}' AS reason) FROM cover)"),
                               (days, "days"), (cover, "cover")):          # the order is the module doc's
                t = tables.TABLES[name]
                cols = ", ".join(f'"{c}"' for c in t.columns)
                base.write_parquet(con, f"SELECT {cols} FROM (SELECT *, {extra} FROM {rows}) "
                                        f"ORDER BY {', '.join(t.key)}", partition(name))
        finally:
            con.close()
        if not base.raw_only():        # a raw-only run typed nothing: the next one still has to
            base.write_raw_json(typed_path(), {"load": load, "typed_at": time.time(), "run_id": ctx.run_id})
            ctx.pending[NAME] = {"loaded": True}
        return [partition(name) for name in OWNED]

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The same as a run: the files hold every report they will ever hold."""
        raws = self.fetch(ctx, end)
        if not base.raw_only():
            self.to_parquet_all(ctx, raws)

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "ticker")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return tables.build_tables(con, OWNED, ctx)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        loaded = bool((ctx.pending.get(NAME) or {}).get("loaded"))       # by this run; else by one whose build failed
        days = con.execute("SELECT count(*) FROM report_option_day").fetchone()[0]
        rows, reports, unread, newest = con.execute(
            "SELECT count(*), count(DISTINCT (security_id, report_day)), count(*) FILTER (NOT read), max(session_date) "
            "FROM report_option_cover").fetchone()
        moved = [tables.compare_by_day(con, tables.TABLES[t]) for t in OWNED]
        added, removed = sum(a for a, _ in moved), sum(r for _, r in moved)
        return {"dataset": NAME, "result": "changed" if loaded or added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(), "rows": rows + days,
                "added": added, "removed": removed, "coverage": None, "next_check_due": None,
                "note": f"{reports:,} reports, {rows:,} asked sessions ({unread:,} not read), "
                        f"{days:,} rows with a big trade"}


DATASET = ReportOptionDays()
