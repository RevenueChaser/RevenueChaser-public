"""``sec/company_tickers_exchange``: the SEC ticker and exchange file, weekly, with ``If-Modified-Since``.

``GET <RC_SEC_WWW_BASE>/files/company_tickers_exchange.json`` (``{"fields": ["cik", "name", "ticker", "exchange"],
"data": [[789019, "MICROSOFT CORP", "MSFT", "Nasdaq"], ...]}``) with the builder's User-Agent (the contact from
``RC_HTTP_CONTACT``; the SEC refuses a client without one). The request carries the ``Last-Modified`` of the newest
stored copy as ``If-Modified-Since``: a ``304`` writes nothing and the run is ``unchanged``. One request a run, inside
the sec day cap.

Raw: ``raw/sec/company_tickers_exchange/<as-of>.json.gz`` with a ``.meta.json`` sidecar (written first: the raw file
is the resume marker). Parquet: ``parquet/sec/company_tickers_exchange/date=<as-of>/part-0.parquet``, one snapshot per
fetch that changed, every snapshot kept (``security_history`` is built from them). Tickers are normalised as the
identity job does (``BRK.B`` -> ``BRK-B``); a repeated ticker keeps its first row. An empty or malformed body is a
failed run, never an empty snapshot.

**A list that lost many names at once waits for the next one** (#3517). The spine has one ``security`` row per ticker
of this list, so one short list drops a company with all its identifiers. A list with over ``MAX_DROP`` names fewer
than the one in use is kept in Parquet but not used, until a list fetched ``CONFIRM_AFTER`` or more later is as short;
that later list is then used. Until then the list before the drop stays in use, with its day and age in the run's note
and in one ``sec_list_short`` issue. A name that left for a known reason (a Form 15, a new ticker) waits with the rest.

Staging: ``stg_sec`` (the list in use) and ``stg_sec_all`` (every list that was used; one held back never counts).
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.identity.sources import norm_ticker
from .. import base
from . import DERIVED, KIND, stage

NAME = "sec/company_tickers_exchange"
PROVIDER = "sec"
PATH = "/files/company_tickers_exchange.json"
SCHEMA = [("ticker", "TEXT"), ("cik", "TEXT"), ("name", "TEXT"), ("exchange", "TEXT"), ("source_as_of", "DATE"),
          ("last_modified", "TEXT"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# A list over this many names shorter than the one in use waits for the next list. A normal week loses about 30 of
# 10,300 (18 to 25 Dec 2026); the list of 1 Jan 2027 lost 924.
MAX_DROP = 300
# How much later the list that confirms a short one is fetched: the next weekly run, never a second look by hand the
# same week.
CONFIRM_AFTER = timedelta(days=6)


def url() -> str:
    from ....core.providers import sec_edgar
    return sec_edgar.SEC_WWW_BASE.rstrip("/") + PATH


def raw_dir() -> Path:
    return base.raw_root() / "sec" / "company_tickers_exchange"


def parquet_dir() -> Path:
    return base.parquet_root() / "sec" / "company_tickers_exchange"


def raw_path(as_of: date) -> Path:
    return raw_dir() / f"{as_of.isoformat()}.json.gz"


meta_path = base.meta_path


def parse(body: dict) -> list[dict]:
    """The file's rows as ``{ticker, cik, name, exchange}``; ``SourceError`` for an empty or malformed body."""
    try:
        fields, data = body["fields"], body["data"]
        idx = {name: fields.index(name) for name in ("cik", "name", "ticker", "exchange")}
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise base.SourceError(f"sec {PATH}: not the documented shape ({type(e).__name__}: {e})") from e
    rows: dict[str, dict] = {}
    for rec in data or []:
        ticker = norm_ticker(rec[idx["ticker"]])
        if not ticker or ticker in rows or rec[idx["cik"]] in (None, ""):
            continue
        exchange = rec[idx["exchange"]]
        rows[ticker] = {"ticker": ticker, "cik": str(int(rec[idx["cik"]])), "name": rec[idx["name"]],
                        "exchange": str(exchange).strip() if exchange not in (None, "") else None}
    if not rows:
        raise base.SourceError(f"sec {PATH}: the file came back empty")
    return list(rows.values())


def lists(con: duckdb.DuckDBPyConnection) -> tuple[list[tuple[date, Path, int]], list[tuple[date, Path, int]]]:
    """``(used, held)``, each ``[(day, file, rows)]`` by day: the stored lists the spine reads (the last one is the list
    in use) and the short ones after it that no later list has confirmed yet."""
    used: list[tuple[date, Path, int]] = []
    held: list[tuple[date, Path, int]] = []
    for value, path in stage.partitions(parquet_dir(), "date"):
        day, rows = date.fromisoformat(value), stage.count(con, f"read_parquet({base.sql_path(path)})")
        confirmed = any(day - d >= CONFIRM_AFTER and rows >= n - MAX_DROP for d, _, n in held)
        if used and rows < used[-1][2] - MAX_DROP and not confirmed:
            held.append((day, path, rows))
        else:
            used.append((day, path, rows))
            held = []
    return used, held


def in_use() -> Path | None:
    """The Parquet file of the list in use, for a reader outside the build; None before the first fetch."""
    con = base.scratch_con()
    try:
        used, _ = lists(con)
    finally:
        con.close()
    return used[-1][1] if used else None


def held_back(con: duckdb.DuckDBPyConnection, today: date) -> str | None:
    """One sentence on the short list that waits and the age of the list in use; None when nothing waits."""
    used, held = lists(con)
    if not held:
        return None
    (day, _, rows), (last, _, n) = used[-1], held[-1]
    return (f"the SEC list of {last} has {n:,} names, {rows - n:,} fewer than the list in use, which is of {day} and "
            f"{(today - day).days} days old: not used until a list fetched {CONFIRM_AFTER.days} or more days later is "
            "as short")


class SecTickers:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = DERIVED                   # the spine starts here: every served table is built over these tickers
    cadence = "weekly"
    backfill_needs_from = False
    starts_by_hand = True             # not due until a first CLI run or Fetch built it (review should-fix 2)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        raw = raw_path(as_of)
        if raw.exists():
            return [raw]
        headers = {}
        prev = base.newest_meta(raw_dir())
        if prev and prev.get("last_modified"):
            headers["If-Modified-Since"] = prev["last_modified"]
        r = base.http_get(ctx, PROVIDER, url(), headers=headers or None)
        if r.status_code == 304:
            ctx.notes.append(f"not modified since {prev['last_modified']}")
            return []
        try:
            body = r.json()
        except ValueError as e:
            raise base.SourceError(f"sec {PATH}: the answer is not JSON") from e
        parse(body)                                       # refuse an empty or malformed file before it is kept
        base.write_raw_json(meta_path(raw), {"as_of": as_of.isoformat(), "fetched_at": time.time(),
                                             "run_id": ctx.run_id, "url": url(),
                                             "last_modified": r.headers.get("last-modified")})
        return [base.write_raw_json(raw, body)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The SEC serves only today's file: a backfill is one fetch.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(meta_path(raw))
            as_of = date.fromisoformat(meta["as_of"])
            rows = [{**r, "source_as_of": as_of, "last_modified": meta.get("last_modified"),
                     "fetched_at": meta["fetched_at"], "run_id": meta["run_id"]}
                    for r in parse(base.read_raw_json(raw))]
            final = parquet_dir() / f"date={as_of.isoformat()}" / "part-0.parquet"
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY ticker", final))
            finally:
                con.close()
        return out

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        used, _ = lists(con)
        stage.create(con, "stg_sec_all", SCHEMA, [f for _, f, _ in used])
        stage.create(con, "stg_sec", SCHEMA, [used[-1][1]] if used else [])
        note = held_back(con, calendar.today_ny())
        if note:
            ctx.notes.append(note)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["ticker", "cik", "name", "exchange"]
        added, removed = stage.compare_live(con, "SELECT ticker, cik, name, exchange FROM security", "security", cols)
        as_of = con.execute("SELECT max(source_as_of) FROM stg_sec").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": stage.count(con, "stg_sec"), "added": added, "removed": removed}


DATASET = SecTickers()
