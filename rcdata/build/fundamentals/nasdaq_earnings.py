"""``nasdaq/earnings_calendar``: Nasdaq's coming report days, kept as daily snapshots for the calendar measurement.

A cross-check, not served (avo, 10 Dec 2026 22:56 Amsterdam "Aç"): the EC02 measurement compares Finnhub, Alpha
Vantage and Nasdaq as each stood the day before the company's 8-K item 2.02. Nothing reads it into
``earnings_event``.

``GET api.nasdaq.com/api/calendar/earnings?date=<day>`` answers one day: ``{"data": {"rows": [{symbol, time,
fiscalQuarterEnding, epsForecast, ...}]}}``, ``rows`` null on a day with none. One call per weekday of the next
``DAYS_AHEAD`` days, one run a New York day, with the browser headers avo approved for Nasdaq (``spine.funds``).
``time`` is ``time-pre-market`` / ``time-after-hours`` / ``time-not-supplied``; stored in Alpha Vantage's wording.

Raw: ``raw/nasdaq/earnings_calendar/<as-of>.json.gz`` (``{day: answer}``) + ``.meta.json``. Parquet:
``parquet/nasdaq/earnings_calendar/date=<as-of>/part-0.parquet``, every snapshot kept.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.identity.sources import norm_ticker
from .. import base
from .. import dirty as dirty_set
from ..spine.funds import NASDAQ_BROWSER
from . import KIND, common

NAME = "nasdaq/earnings_calendar"
PROVIDER = "nasdaq"
URL = "https://api.nasdaq.com/api/calendar/earnings"
DAYS_AHEAD = 28                       # the same window as ``finnhub/earnings_calendar``
PAUSE_S = 1.0                         # between the day calls: about 20 a run
HOURS = {"time-pre-market": "pre-market", "time-after-hours": "post-market"}
SCHEMA = [("symbol", "TEXT"), ("report_date", "DATE"), ("time_of_day", "TEXT"), ("fiscal_period", "TEXT"),
          ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def raw_path(as_of: date) -> Path:
    return common.raw_dir(NAME) / f"{as_of.isoformat()}.json.gz"


def days(as_of: date) -> list[date]:
    return [d for d in (as_of + timedelta(days=i) for i in range(DAYS_AHEAD + 1)) if d.weekday() < 5]


def parse_day(day: date, answer) -> list[dict]:
    """One day's rows; ``SourceError`` when the answer has no ``data`` object (named from our side, never echoed)."""
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict):
        raise base.SourceError("nasdaq earnings calendar: no data object in the answer")
    out = []
    for r in data.get("rows") or []:
        symbol = norm_ticker(r.get("symbol")) if isinstance(r, dict) else None
        if symbol:
            out.append({"symbol": symbol, "report_date": day,
                        "time_of_day": HOURS.get(str(r.get("time") or "").strip().lower()),
                        "fiscal_period": str(r.get("fiscalQuarterEnding") or "") or None})
    return out


def parse(body: bytes | str) -> list[dict]:
    try:
        held = json.loads(body)
    except ValueError:
        raise base.SourceError("nasdaq earnings calendar: the raw file is not JSON") from None
    return [r for day, answer in sorted(held.items()) for r in parse_day(date.fromisoformat(day), answer)]


class NasdaqEarningsCalendar:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds: tuple[str, ...] = ()
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        raw = raw_path(as_of)
        if raw.exists():
            return [raw]
        held = {}
        for i, day in enumerate(days(as_of)):
            if i:
                time.sleep(PAUSE_S)
            r = base.http_get(ctx, PROVIDER, URL, params={"date": day.isoformat()}, headers=NASDAQ_BROWSER)
            try:
                answer = r.json()
            except ValueError:
                raise base.SourceError("nasdaq earnings calendar: the answer is not JSON") from None
            parse_day(day, answer)                       # refuse a malformed answer before it is kept
            held[day.isoformat()] = answer
        body = json.dumps(held).encode()
        base.write_raw_json(common.meta_path(raw), {"as_of": as_of.isoformat(), "fetched_at": time.time(),
                                                    "run_id": ctx.run_id, "days": len(held)})
        return [base.write_raw(raw, body)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))   # only the coming calendar is asked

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
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}                                        # a cross-check: nothing served

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        on = ctx.as_of or self.default_as_of()
        part = common.parquet_dir(NAME) / f"date={on.isoformat()}" / "part-0.parquet"
        rows = timed = 0
        if part.exists():
            rows, timed = con.execute("SELECT count(*), count(time_of_day) FROM read_parquet(?)",
                                      [str(part)]).fetchone()
        ctx.notes.append(f"{rows} coming report days in the snapshot, {timed} of them with an hour")
        return {"dataset": NAME, "result": "changed" if rows else "unchanged", "source_as_of": on.isoformat(),
                "rows": rows, "added": rows, "removed": 0}


DATASET = NasdaqEarningsCalendar()
