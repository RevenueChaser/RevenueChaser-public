"""``finnhub/earnings_calendar``: the coming report days of the next four weeks, with their hour, from Finnhub (#1860).

The served report date of Earnings Radar and the Welcome calendar while UW is off (avo, 9 Dec 2026 19:30 Amsterdam:
"Sen direk finnhub kullanmaya basla"); Alpha Vantage's weekly calendar stays the fallback.

``GET /calendar/earnings?from=<as-of>&to=<as-of + 28 d>`` through :func:`finnhub.get` (the shared pacer of #1854)
answers ``{"earningsCalendar": [{symbol, date, hour, year, quarter, epsEstimate, ...}]}``. One call a run, one run a
New York day. ``hour`` is ``bmo`` / ``amc`` / ``dmh`` or empty; it is stored in Alpha Vantage's wording
(``pre-market`` / ``post-market`` / ``during-market``) so every reader maps one vocabulary. Rows are matched to the
spine by the ticker of the fetch day (the identity rule N3 of ``rcdata/build/finnhub.py``), never by ``period``.

**Terms (N1):** personal use only; no Finnhub row, body or screenshot in this public repository.

Raw: ``raw/finnhub/earnings_calendar/<as-of>.json.gz`` + ``.meta.json``. Parquet:
``parquet/finnhub/earnings_calendar/date=<as-of>/part-0.parquet``, every snapshot kept (the measurement of #1860
reads them). Staging: ``stg_finnhub_calendar``, the newest snapshot's row per symbol and fiscal year and quarter.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.identity.sources import norm_ticker
from .. import base, finnhub
from .. import dirty as dirty_set
from . import KIND, common

NAME = "finnhub/earnings_calendar"
STAGING = "stg_finnhub_calendar"
DAYS_AHEAD = 28           # the Radar's window (``uw_screener.DAYS_AHEAD``); avo asked for 3+ weeks
HOURS = {"bmo": "pre-market", "amc": "post-market", "dmh": "during-market"}
SCHEMA = [("symbol", "TEXT"), ("report_date", "DATE"), ("time_of_day", "TEXT"), ("fiscal_year", "INTEGER"),
          ("fiscal_quarter", "INTEGER"), ("estimate", "DOUBLE"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
          ("run_id", "TEXT")]


def raw_path(as_of: date) -> Path:
    return common.raw_dir(NAME) / f"{as_of.isoformat()}.json.gz"


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse(body: bytes | str) -> list[dict]:
    """The calendar's rows; ``SourceError`` when the answer is not ``{"earningsCalendar": [...]}`` (named from our
    side, never echoed: the body is Finnhub's)."""
    try:
        data = json.loads(body)
    except ValueError:
        raise base.SourceError("finnhub earnings calendar: the answer is not JSON") from None
    items = data.get("earningsCalendar") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise base.SourceError("finnhub earnings calendar: no earningsCalendar list in the answer")
    out = []
    for r in items:
        if not isinstance(r, dict):
            continue
        symbol = norm_ticker(r.get("symbol"))
        try:
            report = date.fromisoformat(str(r.get("date") or "")[:10])
        except ValueError:
            continue
        if not symbol:
            continue
        out.append({"symbol": symbol, "report_date": report,
                    "time_of_day": HOURS.get(str(r.get("hour") or "").strip().lower()),
                    "fiscal_year": _int(r.get("year")), "fiscal_quarter": _int(r.get("quarter")),
                    "estimate": _num(r.get("epsEstimate"))})
    return out


class FinnhubEarningsCalendar:
    name = NAME
    kind = KIND
    providers = (finnhub.PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_event",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        raw = raw_path(as_of)
        if raw.exists():
            return [raw]
        to = as_of + timedelta(days=DAYS_AHEAD)
        r = finnhub.get(ctx, "/calendar/earnings", {"from": as_of.isoformat(), "to": to.isoformat()})
        rows = parse(r.content)                      # refuse a malformed answer before it is kept
        base.write_raw_json(common.meta_path(raw), {"as_of": as_of.isoformat(), "fetched_at": time.time(),
                                                    "run_id": ctx.run_id, "to": to.isoformat(), "rows": len(rows)})
        return [base.write_raw(raw, r.content)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # Only the coming calendar is asked: a backfill is one fetch.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(common.meta_path(raw))
            as_of = date.fromisoformat(meta["as_of"])
            stamps = {"source_as_of": as_of, "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            rows = [{**r, **stamps} for r in parse(base.read_raw(raw))]
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY report_date, symbol",
                                              common.parquet_dir(NAME) / f"date={as_of.isoformat()}" /
                                              "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Small and not partitioned by company: reloaded whole by every build."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # One row per name and fiscal quarter, the newest snapshot's: a moved day replaces the old one.
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "date=*/part-0.parquet",
                          select="SELECT * FROM {src} QUALIFY row_number() OVER (PARTITION BY symbol, "
                                 "coalesce(fiscal_year * 10 + fiscal_quarter, epoch(report_date)::BIGINT) "
                                 "ORDER BY source_as_of DESC) = 1")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "report_date", "report_time", "eps_estimate"]
        where = f"source = '{NAME}'"
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM earnings_event WHERE {where}",
                                             "earnings_event", cols, where=where)
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING}").fetchone()[0]
        on = ctx.as_of or self.default_as_of()
        dated, timed = con.execute(
            f"SELECT count(DISTINCT cik), count(DISTINCT cik) FILTER (WHERE report_time IS NOT NULL) "
            f"FROM earnings_event WHERE {where} AND report_date >= DATE '{on.isoformat()}'").fetchone()
        ctx.notes.append(f"{dated} Tier A companies have a coming report day, {timed} of them with an hour")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or on).isoformat(), "rows": common.count(con, STAGING), "added": added,
                "removed": removed}


DATASET = FinnhubEarningsCalendar()
