"""Finnhub's IPO calendar by snapshot day (#1855, market 8; slice A: the table and its reader, no board yet).

``finnhub/ipo_calendar`` asks Finnhub once a run for the listings of the last :data:`PAST_DAYS` and the next
:data:`AHEAD_DAYS` (``/calendar/ipo``, through ``finnhub.get``: the shared pace file, the hard stops and the key
header live there) and serves the answer as ``ipo_event``, kept the way the FDA calendar is: a snapshot day is that
day's newest fetch, so a listing the source withdraws leaves the newest day and stays under the days that had it.

A row is what the calendar says, not an identity: ``calendar_symbol`` is the source's own text (empty where it gives
none) and is not a spine ticker. ``price_text`` is kept as received; ``price_low`` and
``price_high`` are filled only when it is one number or a ``low-high`` range. A row with no day or no name is left
out and counted; a row is never a reason for the run to fail.

An answer that is not the expected object, or whose list is empty, is refused before anything is kept: the window
always holds listings, so an empty one is the source failing, and the served day stays.

Raw: ``raw/finnhub/ipo_calendar/<YYYY-MM-DD>/<HHMMSS>.json.gz`` (the list as received).
Parquet: ``parquet/finnhub/ipo_calendar/date=<YYYY-MM-DD>/part-0.parquet``.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from ...core import calendar
from . import base
from . import dirty as dirty_set
from . import finnhub
from . import partitions

NAME = "finnhub/ipo_calendar"
TABLE = "ipo_event"
SCHEMA = [("snapshot_date", "DATE"), ("ipo_date", "DATE"), ("name", "TEXT"), ("calendar_symbol", "TEXT"),
          # ``ipo_status``, not ``status``: ``rcdata.read`` stamps every row it hands back with a ``status`` of its
          # own (the dataset's freshness), so a served column of that name never reaches a reader.
          ("exchange", "TEXT"), ("ipo_status", "TEXT"), ("price_text", "TEXT"), ("price_low", "DOUBLE"),
          ("price_high", "DOUBLE"), ("shares", "DOUBLE"), ("total_value", "DOUBLE"),
          ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
KEY = ("snapshot_date", "ipo_date", "name", "calendar_symbol", "source")
#: The Parquet folder the table is built from (``parquet/<folder>/ipo_calendar``) and the ``source`` it holds.
FOLDERS = {"finnhub": ("finnhub",)}
COMPARE = [c for c, _ in SCHEMA if c not in ("fetched_at", "run_id", "source_as_of")]
# Listings this far behind the snapshot. 120, not 30 (avo, 9 Dec 2026): a deal stays ``filed`` under its filing day
# for months before it prices, and a 30-day window lost it before it came up.
PAST_DAYS = 120
ROW_CAP = 200                            # the source answers this many rows at most and drops the oldest
AHEAD_DAYS = 120                         # and this far ahead (avo, 9 Dec 2026: 120 both ways)
_PRICE = re.compile(r"^\s*(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?\s*$")


def day_dir(day: date) -> Path:
    return base.dataset_dir("finnhub/ipo_calendar", "raw") / day.isoformat()


def partition_path(day: date) -> Path:
    return _source_dir("finnhub") / f"date={day.isoformat()}" / "part-0.parquet"


def _number(value) -> tuple[float | None, bool]:
    """``(the number or None, whether a value was there and did not read as one)``."""
    if value is None:
        return None, False
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None, True
    return (n, False) if math.isfinite(n) else (None, True)


def rows_of(items: list) -> tuple[list[dict], dict[str, int]]:
    """The calendar's rows of one answer (the last of two with one key stays) and what was left out, by issue kind."""
    by_key: dict[tuple, dict] = {}
    counts = {"no_date_or_name": 0, "bad_number": 0, "duplicate": 0}
    for it in items:
        name = str(it.get("name") or "").strip() if isinstance(it, dict) else ""
        try:
            when = date.fromisoformat(str(it.get("date"))[:10]) if name else None
        except ValueError:
            when = None
        if when is None:
            counts["no_date_or_name"] += 1
            continue
        symbol = str(it.get("symbol") or "").strip()
        shares, bad_shares = _number(it.get("numberOfShares"))
        value, bad_value = _number(it.get("totalSharesValue"))
        counts["bad_number"] += bad_shares + bad_value
        price = None if it.get("price") is None else str(it["price"])
        m = _PRICE.match(price) if price is not None else None
        low = float(m.group(1)) if m else None
        counts["duplicate"] += (when, name, symbol) in by_key
        by_key[(when, name, symbol)] = {
            "ipo_date": when, "name": name, "calendar_symbol": symbol,
            "exchange": None if it.get("exchange") is None else str(it["exchange"]),
            "ipo_status": None if it.get("status") is None else str(it["status"]),
            "price_text": price, "price_low": low,
            "price_high": (float(m.group(2)) if m.group(2) else low) if m else None,
            "shares": shares, "total_value": value, "source": "finnhub"}
    return list(by_key.values()), counts


class FinnhubIpoCalendar:
    name = NAME
    kind = "market"
    providers = (finnhub.PROVIDER,)
    tables = (TABLE,)
    cadence = "daily"
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        r = finnhub.get(ctx, "/calendar/ipo", {"from": (as_of - timedelta(days=PAST_DAYS)).isoformat(),
                                               "to": (as_of + timedelta(days=AHEAD_DAYS)).isoformat()})
        try:
            body = json.loads(r.content.decode("utf-8-sig"))
        except ValueError as e:
            raise base.SourceError(f"{NAME}: not JSON ({e})") from e
        items = body.get("ipoCalendar") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise base.SourceError(f"{NAME}: no ipoCalendar list in the answer")
        if not items:
            ctx.issue("source_empty", as_of.isoformat(), "the IPO calendar came back with no listing")
            raise base.ProviderEmpty(f"{NAME}: no listings")
        if len(items) >= ROW_CAP:
            ctx.issue("truncated", as_of.isoformat(), f"the answer holds {len(items)} listings, the source's "
                      "limit: the oldest of the window are not in it")
        now = time.time()
        raw = day_dir(as_of) / f"{datetime.fromtimestamp(now, timezone.utc):%H%M%S}.json.gz"
        return [base.write_raw_json(raw, {"snapshot_date": as_of.isoformat(), "fetched_at": now,
                                          "run_id": ctx.run_id, "ipoCalendar": items})]

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        day = date.fromisoformat(doc["snapshot_date"])
        rows, counts = rows_of(doc["ipoCalendar"])
        for kind, n in counts.items():
            if n:
                ctx.issue(kind, day.isoformat(), f"{n} of {len(doc['ipoCalendar'])} listings in {raw.name}")
        if not rows:
            raise base.SourceError(f"{NAME} {day}: no listing with a day and a name in {raw.name}")
        extra = {"snapshot_date": day, "source_as_of": day, "fetched_at": doc["fetched_at"], "run_id": doc["run_id"]}
        con = base.scratch_con()
        try:
            base.rows_table(con, "snap", SCHEMA, [{**r, **extra} for r in rows])
            return [base.write_parquet(con, "SELECT * FROM snap ORDER BY ipo_date, name, calendar_symbol",
                                       partition_path(day))]
        finally:
            con.close()

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        # Oldest first by day and fetch time, so a day's newest fetch is the one that stays.
        return [p for raw in sorted(raws, key=lambda r: (r.parent.name, r.name)) for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{NAME} has no history: a day's rows are what the source said on that day")

    def dirty(self, ctx: base.RunContext):
        if getattr(ctx, "changed", None) is None:
            return dirty_set.ALL
        keys = {f"{folder}/{day}" for folder in FOLDERS
                for day in dirty_set.keys_of(ctx.changed, _source_dir(folder), "date")}
        return dirty_set.Dirty(keys=frozenset(keys)) if keys else dirty_set.CLEAN

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = {f"{folder}/{p.parent.name.split('=', 1)[1]}": p
                 for folder in FOLDERS for p in _source_dir(folder).glob("date=*/part-0.parquet")}
        return partitions.load(ctx, con, NAME, TABLE, SCHEMA, KEY, parts, _where)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = partitions.compare(ctx, con, self.kind, NAME, TABLE, COMPARE, _where)
        rows = int(con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()[0])
        as_of = ctx.as_of or self.default_as_of()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
                "coverage": None}


def _source_dir(folder: str) -> Path:
    return base.dataset_dir(f"{folder}/ipo_calendar", "parquet")


def _where(key: str) -> str:
    """The served rows of partition ``<folder>/<snapshot day>``: that folder's source on that day."""
    folder, day = key.split("/")
    if folder not in FOLDERS:
        raise ValueError(f"not an ipo_event folder: {folder!r}")
    sources = ", ".join(f"'{s}'" for s in FOLDERS[folder])
    return f"source IN ({sources}) AND snapshot_date = DATE '{date.fromisoformat(day).isoformat()}'"


DATASET = FinnhubIpoCalendar()
