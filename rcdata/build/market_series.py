"""``market_series``: the market-wide series in one serving table, keyed ``(series_id, obs_date, source)``.

Sources (``rcdata/build/sources/``): Treasury par yields, Cboe index files, FRED, CFTC COT (keyed on contract code),
FOMC meeting dates, CPI release dates, CFTC's COT release schedule (#227), Yahoo's daily history (MOVE, wheat, AUD/JPY,
copper, gold), Finnhub's country risk premiums (#1859, monthly), SSGA's daily shares outstanding for the 11 Select
Sector SPDRs (#1908; an xlsx, so ``parse`` gets bytes), and the Department of Labor's quarterly H-1B applications of
the largest companies (#1866). Each source writes raw files under ``raw/<source>/<dataset>/`` with a
``<name>.meta.json`` beside each (the as-of date, the fetch time, the run id and the URL without its query; written
first, so the raw file itself stays the resume marker), and the rows go to
``parquet/<source>/<dataset>/year=<YYYY>/part-0.parquet``, merged by key, the newest fetch winning a key. Nothing is
dropped from Parquet by a later fetch: a series that a source serves only for a window keeps the days it once had. A
Fed or BLS day that its page stopped listing while it was ahead is not served (``_drop_unlisted_days``, #3080), nor is an
SPX value dated on a day without a session (``_drop_closed_days``, #3011).

A source that fails is a build issue and the others go on; its earlier Parquet still builds, so its rows stay
served. All sources failing is a failed run.

``session_date`` is the New York session on or before ``obs_date`` from ``core/calendar.py``, and empty outside its
1993-2028 table (the calendar's rule C). A row typed before a year joined that table has none in its Parquet, so the
build sets it on the served row (#2250 SC007-P3-K1).
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import duckdb

from ...core import calendar
from .. import ops
from . import base, partitions
from . import dirty as dirty_set
from .sources import bls, cboe, cftc, cftc_schedule, dol, fed, finnhub_country, fred, ssga, treasury, yahoo

NAME = "market_series"
TABLE = "market_series"
SOURCES = (treasury, cboe, fred, cftc, cftc_schedule, fed, bls, yahoo, finnhub_country, ssga, dol)
SCHEMA = [("series_id", "TEXT"), ("obs_date", "DATE"), ("source", "TEXT"), ("value", "DOUBLE"),
          ("open", "DOUBLE"), ("high", "DOUBLE"), ("low", "DOUBLE"), ("close", "DOUBLE"), ("frequency", "TEXT"),
          ("session_date", "DATE"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
KEY = ["series_id", "obs_date", "source"]
# What makes a row "changed": its data, not when or by which run it was fetched (every fetch restamps those).
COMPARE = [c for c, _ in SCHEMA if c not in ("fetched_at", "run_id", "source_as_of")]
MOVED_DAYS = 2            # the days one moved Fed meeting takes off a page (``_drop_unlisted_days``)
MISSED_DAYS = 14          # a page that lacks a coming day for longer than this was not read half: the day is off it


meta_path = base.meta_path


def save_raw(ctx: base.RunContext, path: Path, content: bytes, as_of: date, url: str, **extra) -> Path:
    """Write one raw file and its metadata sidecar (the sidecar first: the raw file is the marker)."""
    base.write_raw_json(meta_path(path), {"as_of": as_of.isoformat(), "fetched_at": time.time(),
                                          "run_id": ctx.run_id, "url": url, **extra})
    return base.write_raw(path, content)


def _source_of(raw: Path):
    rel = raw.relative_to(base.raw_root())
    for src in SOURCES:
        if rel.parts[:2] == (src.SOURCE, src.DATASET_DIR):
            return src
    raise ValueError(f"{raw} is not a market_series raw file")


def partition_path(src, year: int) -> Path:
    return base.parquet_root() / src.SOURCE / src.DATASET_DIR / f"year={year}" / "part-0.parquet"


def _session_dates(ctx: base.RunContext, source: str, rows: list[dict]) -> None:
    """Set each row's session date. Before the calendar's table is expected (rule C); a date after it (a meeting
    already announced for a year the table does not cover yet) is reported once, and its rows keep no session."""
    cache: dict[date, date | None] = {}
    last_year = max(calendar.MARKET_HOLIDAYS)
    ahead = 0
    for r in rows:
        d = r["obs_date"]
        if d not in cache:
            cache[d] = base.session_date_of(d)
        r["session_date"] = cache[d]
        ahead += d.year > last_year
    if ahead:
        ctx.issue("outside_calendar", source,
                  f"{ahead} rows after {last_year}, the last year of core/calendar.py's table: no session date")


class MarketSeries:
    name = NAME
    kind = "market"
    providers = tuple(getattr(s, "PROVIDER", s.SOURCE) for s in SOURCES)   # Yahoo counts under yfinance
    tables = (TABLE,)
    # The sources' folders: this dataset has none of its own, so ``dirty.scan`` reads these (#446).
    parquet_reads = tuple(f"{s.SOURCE}/{s.DATASET_DIR}" for s in SOURCES)
    # A request's ``names`` are this dataset's sources (``CFTC``), so one source's backfill asks only that provider.
    # Not ``honours_scope``: that also offers the page's fill by tier, and a series has no tier.
    names_are_sources = True

    def default_as_of(self) -> date:
        # #643 F4: the evening of the close, as the UW datasets; "today" took Friday's close only on Monday.
        return calendar.latest_complete_session()

    def _each_source(self, ctx: base.RunContext, step) -> list[Path]:
        out, failed = [], []
        asked = [s for s in SOURCES if not ctx.scope.names or s.SOURCE.upper() in ctx.scope.names]
        unknown = set(ctx.scope.names) - {s.SOURCE.upper() for s in SOURCES}
        if unknown:
            raise ValueError(f"not a market_series source: {', '.join(sorted(unknown))}")
        for src in asked:
            try:
                out += step(src)
            except Exception as e:  # noqa: BLE001 - one source down must not stop the others
                failed.append(src.SOURCE)
                ctx.issue("source_failed", src.SOURCE, f"{type(e).__name__}: {e}"[:300])
        if failed:
            ctx.notes.append("failed sources: " + ", ".join(failed))
            if len(failed) == len(asked):
                raise base.SourceError("every market_series source asked failed")
        return out

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        return self._each_source(ctx, lambda src: src.fetch(ctx, as_of))

    def backfill(self, ctx: base.RunContext, start: date, end: date) -> None:
        self.to_parquet_all(ctx, self._each_source(ctx, lambda src: src.backfill(ctx, start, end)))

    def _typed_rows(self, ctx: base.RunContext, raw: Path):
        src = _source_of(raw)
        meta = base.read_raw_json(meta_path(raw))
        body = base.read_raw(raw)
        rows = src.parse(body if getattr(src, "BINARY", False) else body.decode("utf-8", errors="replace"), meta)
        if not rows:
            ctx.issue("no_rows", raw.relative_to(base.raw_root()).as_posix(), "the raw file parsed to no rows")
        as_of = date.fromisoformat(meta["as_of"])
        for r in rows:
            r.update(source=src.SOURCE, source_as_of=as_of, fetched_at=meta["fetched_at"], run_id=meta["run_id"])
        return src, rows

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        """Type every raw file of a run, then write each touched (source, year) partition once."""
        groups: dict[tuple[str, int], tuple[object, list[dict]]] = {}
        for raw in raws:
            src, rows = self._typed_rows(ctx, raw)
            _session_dates(ctx, src.SOURCE, rows)
            for r in rows:
                groups.setdefault((src.SOURCE, r["obs_date"].year), (src, []))[1].append(r)
        return [base.upsert_partition(rows, SCHEMA, KEY, partition_path(src, year))
                for (_, year), (src, rows) in sorted(groups.items(), key=lambda kv: kv[0])]

    def dirty(self, ctx: base.RunContext):
        """The ``<source>/<year>`` partitions that changed (#446); :data:`dirty.CLEAN` for none."""
        if ctx.changed is None:
            return dirty_set.ALL
        keys = set()
        for src in SOURCES:
            for year in dirty_set.keys_of(ctx.changed, _source_dir(src), "year"):
                keys.add(f"{src.SOURCE}/{year}")
        return dirty_set.Dirty(keys=frozenset(keys)) if keys else dirty_set.CLEAN

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = {f"{src.SOURCE}/{p.parent.name.split('=', 1)[1]}": p
                 for src in SOURCES for p in _source_dir(src).glob("year=*/part-0.parquet")}
        counts = partitions.load(ctx, con, NAME, TABLE, SCHEMA, KEY, parts, _where)
        counts[TABLE] -= _drop_unlisted_days(ctx, con)
        _fill_session_dates(con)
        counts[TABLE] -= _drop_closed_days(con)
        return counts

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = partitions.compare(ctx, con, self.kind, NAME, TABLE, COMPARE, _where)
        rows = int(con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()[0])
        sources = {r[0] for r in con.execute(f"SELECT DISTINCT source FROM {TABLE}").fetchall()}
        as_of = ctx.as_of or self.default_as_of()
        spx = con.execute(f"SELECT max(obs_date) FROM {TABLE} WHERE source = ? AND series_id = 'SPX'",
                          [cboe.SOURCE]).fetchone()[0]
        out = {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
               "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
               "coverage": round(len(sources) / len(SOURCES), 4)}
        if spx is None or spx < as_of:
            # shortcut: due again every hourly pass while Cboe lacks the close; no limit if Cboe stops publishing.
            out.update(next_check_due=as_of.isoformat(), note=f"Cboe SPX to {spx}, not {as_of}: the same session again")
        return out

    def after_swap(self, ctx: base.RunContext) -> None:
        if NAME in ctx.pending:
            ops.sync_issues(NAME, ("page_read_short",), ctx.pending[NAME], run_id=ctx.run_id)


def _drop_unlisted_days(ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> int:
    """Take a coming day the source's newest page no longer lists out of the served table; how many rows (#3080).

    The Fed moved its December 2027 meeting to November and the store served both: a fetch restamps every day its page
    lists and never removes one. Asked within a year's partition, so a page that lists nothing of that year (a changed
    page read short) removes nothing there. The Parquet keeps every row.

    A page drops the days that took place too. One that it listed to the end was last listed within ``MISSED_DAYS`` of its
    date and stays; one last listed longer before it was moved, and does not come back once its date has passed (#3294).
    shortcut: a source that was not read for over ``MISSED_DAYS`` up to a day, and has dropped that day since, loses it.

    A page read half would take the other coming days with it (#3203). A moved meeting is ``MOVED_DAYS`` days, so
    where more are missing, and more than a fifth of the year's days, or where the page lists no coming day of the year
    any more, they stay served and the build names them until a page lists enough again; the last coming meeting of a
    year, until pages have lacked it for ``MISSED_DAYS``."""
    pages = ", ".join(f"'{s.SOURCE}'" for s in (fed, bls))
    same_page = "OVER (PARTITION BY source, year(obs_date))"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _paged AS
        SELECT series_id, obs_date, source, year(obs_date) AS y, fetched_at = max(fetched_at) {same_page} AS listed,
               max(source_as_of) {same_page} AS page_day, obs_date > page_day AS coming,
               least(obs_date, page_day) - source_as_of > {MISSED_DAYS} AS long_off,
               NOT listed AND (coming OR long_off) AS gone
        FROM {TABLE} WHERE source IN ({pages})""")
    short = con.execute(f"""
        SELECT source, y, count(DISTINCT obs_date) FILTER (WHERE gone AND coming) AS n,
               count(DISTINCT obs_date) FILTER (WHERE listed) AS on_page
        FROM _paged GROUP BY ALL
        HAVING n > {MOVED_DAYS} AND n * 5 > n + on_page
            OR bool_or(gone AND NOT long_off) AND NOT bool_or(coming AND listed)
        ORDER BY ALL""").fetchall()
    for source, year, _, _ in short:
        # A day that is past and was off the page long before its date is no coming one: it goes on a short page too.
        con.execute("DELETE FROM _paged WHERE source = ? AND y = ? AND (coming OR NOT long_off)", [source, year])
    ctx.pending[NAME] = [("page_read_short", f"{source}:{year}",
                          f"the newest page lists {on_page} days of {year} and lacks {n} coming ones: they stay served")
                         for source, year, n, on_page in short]
    n = con.execute(f"DELETE FROM {TABLE} WHERE (series_id, obs_date, source) IN "
                    "(SELECT (series_id, obs_date, source) FROM _paged WHERE gone)").fetchone()[0]
    con.execute("DROP TABLE _paged")
    return int(n)


def _drop_closed_days(con: duckdb.DuckDBPyConnection) -> int:
    """Take an SPX value dated on a day without a session out of the served table; how many rows (#3011).

    Cboe's file held Friday's close again under Sunday 6 Dec 2026. The volatility indexes stay: Cboe dates VIX values on
    most US holidays since 2022 (37 such days of VIX and OVX, all weekdays), which nobody has called wrong. A day outside
    ``core/calendar.py``'s table has no session date and stays."""
    return int(con.execute(f"DELETE FROM {TABLE} WHERE source = '{cboe.SOURCE}' AND series_id = 'SPX' "
                           "AND session_date <> obs_date").fetchone()[0])


def _fill_session_dates(con: duckdb.DuckDBPyConnection) -> None:
    """Set the session date of each served row that was typed without one and whose day the calendar covers now."""
    days = [d for d, in con.execute(f"SELECT DISTINCT obs_date FROM {TABLE} WHERE session_date IS NULL").fetchall()]
    found = [(d, s) for d in days if (s := base.session_date_of(d))]
    if found:
        con.execute(f"UPDATE {TABLE} SET session_date = m.session FROM (SELECT unnest(?::DATE[]) AS day, "
                    f"unnest(?::DATE[]) AS session) m WHERE {TABLE}.session_date IS NULL AND {TABLE}.obs_date = m.day",
                    [[d for d, _ in found], [s for _, s in found]])


def _source_dir(src) -> Path:
    return base.parquet_root() / src.SOURCE / src.DATASET_DIR


def _where(key: str) -> str:
    """The served rows of partition ``<source>/<year>``: ``to_parquet_all`` writes a row to its source's folder,
    under the year of its ``obs_date``."""
    source, year = key.split("/")
    if source not in {s.SOURCE for s in SOURCES}:
        raise ValueError(f"not a market_series source: {source!r}")
    return f"source = '{source}' AND year(obs_date) = {int(year)}"


DATASET = MarketSeries()
