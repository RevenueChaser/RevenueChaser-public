"""``tickerinside/ownership``: TickerInside's ETF ownership ledger, each stock's percent held by the covered US ETFs
(#1678, avo 6 Dec 2026 "1678 ve 1679 başlasın").

``GET <RC_TICKERINSIDE_BASE>/ownership.json`` (keyless, ~95 KB, built weekday nights; measured 6 Dec 2026: as of
2026-12-04, 3,372 stocks, basis ``company`` 3,290 and ``class`` 82, 1,664 refused over 9 reasons). Each stock is
``[ticker, percent, funds counted, basis]``: the summed share count of the covered ETFs over the shares outstanding of
the SEC filing, stated by the file as a **lower bound**. With basis ``class`` the percent is of that class's shares
alone, not of the company. The file gives no share counts and no CUSIP (so it is no fix for the 13F ETF CUSIPs, G-11).

**Licence:** a CC BY 4.0 snapshot, a nightly copy allowed; a screen that shows the figure links
``https://tickerinside.com`` (``core/providers/tickerinside.SITE``). Not a history path: ``check_path`` allows it.

Raw: ``raw/tickerinside/ownership/<as_of>.json`` with a ``.meta.json`` sidecar; a day already held is not kept again.
Parquet: ``parquet/tickerinside/ownership/date=<as_of>/part-0.parquet``. Served: ``etf_passive_ownership``, the
newest day only, the rows whose key is a US ticker (``served_ticker``), built whole when its Parquet changed.
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.providers import tickerinside as ti
from .. import base, dirty
from ..spine.stage import partitions
from . import KIND, common

NAME = "tickerinside/ownership"
TABLE = "etf_passive_ownership"
SCHEMA = [("as_of", "DATE"), ("ticker_raw", "TEXT"), ("ticker", "TEXT"), ("pct_etf", "DOUBLE"), ("funds", "INTEGER"),
          ("basis", "TEXT"), ("method", "TEXT"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA
META_SUFFIX = ".meta.json"


def raw_dir() -> Path:
    return base.raw_root() / "tickerinside" / "ownership"


def parquet_dir() -> Path:
    return base.parquet_root() / "tickerinside" / "ownership"


def raw_path(day: str) -> Path:
    return raw_dir() / f"{date.fromisoformat(day).isoformat()}.json"


def _meta(raw: Path) -> Path:
    return raw.with_name(raw.name + META_SUFFIX)


class TiOwnership:
    name = NAME
    kind = KIND
    providers = (ti.PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()       # it serves its own table; no 13F table is built from its rows
    cadence = "daily"
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        """One request. The file names its own day; a day already held is a note, not a second copy."""
        r = base.http_get(ctx, ti.PROVIDER, ti.ownership_url())
        try:
            day = ti.parse_ownership(r.content)["as_of"]
            raw = raw_path(day)
        except ValueError as e:
            raise base.SourceError(f"{NAME}: {e}") from e
        if raw.exists():
            ctx.notes.append(f"{NAME}: {day} held")
            return []
        base.write_raw_json(_meta(raw), {"day": day, "fetched_at": time.time(), "run_id": ctx.run_id,
                                         "url": ti.ownership_url()})
        return [base.write_raw(raw, r.content)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The file is one day; there is no history to walk (the history paths are refused by licence)."""
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = ti.parse_ownership(base.read_raw(raw))
        meta = base.read_raw_json(_meta(raw))
        day = date.fromisoformat(doc["as_of"])
        rows = [{**s, "pct_etf": s["pct"], "as_of": day, "method": doc["method"], "fetched_at": meta["fetched_at"],
                 "run_id": meta["run_id"]} for s in doc["stocks"]]
        refused = ", ".join(f"{k} {v}" for k, v in sorted(doc["refused"].items()))
        ctx.notes.append(f"{NAME} {day}: {len(rows)} stocks, {doc['skipped']} rows skipped; refused: {refused or '-'}")
        con = base.scratch_con()
        try:
            base.rows_table(con, "rows", SCHEMA, rows)
            return [base.write_parquet(con, "SELECT * FROM rows ORDER BY pct_etf DESC, ticker_raw",
                                       parquet_dir() / f"date={day.isoformat()}" / "part-0.parquet")]
        finally:
            con.close()

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def dirty(self, ctx: base.RunContext):
        changed = getattr(ctx, "changed", None)
        root = parquet_dir().resolve()
        if changed is not None and not any(root in Path(p).resolve().parents for p in changed):
            return dirty.CLEAN
        return dirty.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        """The newest day's rows that name a US ticker; the rest (a foreign or preferred key) stay in Parquet."""
        plan = getattr(ctx, "incremental", None)
        if plan is not None and common.has_table(con, TABLE) and plan.dirty.get(NAME, dirty.ALL).clean:
            return {TABLE: common.count(con, TABLE)}
        con.execute(f"DROP TABLE IF EXISTS {TABLE}")
        held = partitions(parquet_dir(), "date")
        if not held:
            ctx.notes.append(f"{TABLE}: no typed day")
            return {TABLE: common.create_table(con, TABLE, SERVED)}
        day, newest = held[-1]
        n = common.create_table(con, TABLE, SERVED, f"SELECT * FROM read_parquet({base.sql_path(newest)}) "
                                                    f"WHERE ticker IS NOT NULL ORDER BY ticker")
        ctx.notes.append(f"{TABLE}: {n} tickers as of {day}")
        return {TABLE: n}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE, ["as_of", "ticker", "pct_etf", "funds"])
        newest = con.execute(f"SELECT max(as_of) FROM {TABLE}").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, TABLE), "added": added, "removed": removed}


DATASET = TiOwnership()
