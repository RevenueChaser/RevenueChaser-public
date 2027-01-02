"""Kalshi's market odds for Fed decisions and US inflation, by snapshot day (#1819, market 10).

``kalshi/macro_odds`` asks Kalshi's public, keyless API for the open events of :data:`SERIES` with their contracts and
serves them as ``prediction_market``, kept the way the IPO calendar is: a snapshot day is that day's newest fetch, and
a contract that closed leaves the newest day and stays under the days that had it.

**The data never leaves the machine.** Kalshi's written permission is for personal, non-commercial use on this one
machine (#1819, avo 6 Dec 2026): no price, volume, contract or raw reply goes into this repository, a log, an issue, a
test or a prompt. So what this module logs and records is counts only, and ``rc-github-rebuild`` refuses ``market``.

**One polite reader.** One request at a time, one attempt each, never through ``http_get``'s own ladder (it tries a 429
three times and cuts ``Retry-After`` at a minute). ``not_before`` beside the raw folder is written **before** the first
request: no run, a press included, asks again within :data:`EVERY_S`, nor before a 429's ``Retry-After`` has passed.
A 429 ends the run as skipped, so the storage fetch does not try it again an hour later. A run that failed otherwise
is tried again an hour later only when that tick starts no earlier within its minute than the failed run did; else the
next slot reads.

A price is dollars from 0 to 1. What is missing or does not read as a number is NULL, never 0. A bid of 0 or an ask of
1 is kept as received: the reader decides that it is no quote.

Raw: ``raw/kalshi/macro_odds/<YYYY-MM-DD>/<HHMMSS>.json.gz`` (the events as received, by series).
Parquet: ``parquet/kalshi/macro_odds/date=<YYYY-MM-DD>/part-0.parquet``.
"""
from __future__ import annotations

import email.utils
import json
import math
import time
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import httpx

from ...core import calendar
from . import base
from . import dirty as dirty_set
from . import partitions

NAME = "kalshi/macro_odds"
TABLE = "prediction_market"
PROVIDER = "kalshi"
URL = "https://external-api.kalshi.com/trade-api/v2/events"
#: This dataset's own, because the builder's may carry a contact address.
USER_AGENT = "market-data-reader/1.0 (personal, non-commercial)"
#: What the Fed does at a meeting; CPI and core CPI over 12 months, each a ladder of "above X" contracts.
SERIES = ("KXFEDDECISION", "KXCPIYOY", "KXCPICOREYOY")
PAGE = 200
MAX_PAGES = 5                            # of one series; each has one page today (25 Dec 2026)
EVERY_S = 3600.0                         # the least time from one run's start to the next
LONG_WAIT_S = 86_400.0                   # a Retry-After beyond a day is kept like any other, and raised as an issue
PAUSE_S = 1.0                            # between two requests of one run

SCHEMA = [("snapshot_date", "DATE"), ("series_ticker", "TEXT"), ("event_ticker", "TEXT"), ("market_ticker", "TEXT"),
          ("event_title", "TEXT"), ("event_subtitle", "TEXT"), ("label", "TEXT"), ("strike_type", "TEXT"),
          ("floor_strike", "DOUBLE"), ("cap_strike", "DOUBLE"), ("yes_bid", "DOUBLE"), ("yes_ask", "DOUBLE"),
          ("last_price", "DOUBLE"), ("volume", "DOUBLE"), ("volume_24h", "DOUBLE"), ("open_interest", "DOUBLE"),
          # ``market_status``, not ``status``: ``rcdata.read`` stamps a ``status`` of its own on every row.
          ("closes_at", "DOUBLE"), ("market_status", "TEXT"),
          ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
KEY = ("snapshot_date", "market_ticker", "source")
COMPARE = [c for c, _ in SCHEMA if c not in ("fetched_at", "run_id", "source_as_of")]
_PRICES = {"yes_bid": "yes_bid_dollars", "yes_ask": "yes_ask_dollars", "last_price": "last_price_dollars"}
_NUMBERS = {"floor_strike": "floor_strike", "cap_strike": "cap_strike", "volume": "volume_fp",
            "volume_24h": "volume_24h_fp", "open_interest": "open_interest_fp"}


def raw_dir() -> Path:
    return base.raw_root() / "kalshi" / "macro_odds"


def partition_path(day: date) -> Path:
    return _source_dir() / f"date={day.isoformat()}" / "part-0.parquet"


# ── The gate ────────────────────────────────────────────────────────────────────────────────────────────────────

def _gate() -> Path:
    return raw_dir() / "not_before"


def not_before() -> float:
    """Epoch seconds before which Kalshi is not asked; 0 when no run was made yet. An unreadable file raises: asking
    too early cannot be taken back."""
    try:
        return float(_gate().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0.0


def _hold(until: float) -> None:
    path = _gate()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(repr(float(until)), encoding="utf-8")
    tmp.replace(path)


def retry_after(r: httpx.Response, now: float) -> float:
    """The epoch second a 429's ``Retry-After`` names (seconds or an HTTP date), never
    shortened; 0 when it names none."""
    text = str(r.headers.get("Retry-After") or "").strip()
    try:
        until = now + float(text)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return 0.0
        until = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
    return 0.0 if math.isnan(until) else until


# ── One answer ──────────────────────────────────────────────────────────────────────────────────────────────────

def _number(value, top: float = math.inf) -> tuple[float | None, bool]:
    """``(the number or None, whether a value was there and is not a number up to ``top``)``; a price is never below 0."""
    if value is None or value == "":
        return None, False
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None, True
    return (n, False) if math.isfinite(n) and (top == math.inf or 0 <= n <= top) else (None, True)


def _text(value) -> str | None:
    return str(value).strip() or None if value is not None else None


def _epoch(value) -> float | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def rows_of(series: dict[str, list]) -> tuple[list[dict], dict[str, int]]:
    """The contracts of one fetch (the last of two with one ticker stays) and what was left out, by issue kind."""
    by_ticker: dict[str, dict] = {}
    counts = {"unkeyed": 0, "bad_number": 0, "duplicate": 0}
    for name, events in series.items():
        for event in events:
            markets = event.get("markets") if isinstance(event, dict) else None
            if not isinstance(markets, list):
                counts["unkeyed"] += 1
                continue
            for m in markets:
                ticker = _text(m.get("ticker")) if isinstance(m, dict) else None
                if ticker is None:
                    counts["unkeyed"] += 1
                    continue
                row = {"series_ticker": name, "event_ticker": _text(event.get("event_ticker")), "market_ticker": ticker,
                       "event_title": _text(event.get("title")), "event_subtitle": _text(event.get("sub_title")),
                       "label": _text(m.get("yes_sub_title")), "strike_type": _text(m.get("strike_type")),
                       "closes_at": _epoch(m.get("close_time")), "market_status": _text(m.get("status")),
                       "source": PROVIDER}
                for fields, top in ((_PRICES, 1.0), (_NUMBERS, math.inf)):
                    for column, field in fields.items():
                        row[column], bad = _number(m.get(field), top)
                        counts["bad_number"] += bad
                counts["duplicate"] += ticker in by_ticker
                by_ticker[ticker] = row
    return list(by_ticker.values()), counts


class KalshiMacroOdds:
    name = NAME
    kind = "market"
    providers = (PROVIDER,)
    tables = (TABLE,)
    cadence = "hourly"                   # the market kind's own hours make it two reads a day (07:45 and 22:45)
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        if as_of != self.default_as_of():
            raise base.SourceError(f"{NAME}: only today can be asked; a kept day is not written over")
        start = time.time()
        if start < not_before():
            raise base.ProviderStop(f"{NAME}: Kalshi was asked less than an hour ago, or asked us to wait", failed=False)
        _hold(start + EVERY_S)
        series: dict[str, list] = {}
        for name in SERIES:
            series[name] = self._events(ctx, name, first=not series)
        empty = sum(not events for events in series.values())
        if empty:
            ctx.issue("source_empty", as_of.isoformat(), f"{empty} of {len(SERIES)} series came back with no open event")
        if empty == len(SERIES):
            raise base.ProviderEmpty(f"{NAME}: no open event")
        now = time.time()
        raw = raw_dir() / as_of.isoformat() / f"{datetime.fromtimestamp(now, timezone.utc):%H%M%S}.json.gz"
        return [base.write_raw_json(raw, {"snapshot_date": as_of.isoformat(), "fetched_at": now, "run_id": ctx.run_id,
                                          "series": series})]

    def _events(self, ctx: base.RunContext, series: str, first: bool) -> list:
        events, cursor = [], None
        for page in range(MAX_PAGES):
            if page or not first:
                ctx.sleep(PAUSE_S)
            params = {"series_ticker": series, "status": "open", "with_nested_markets": "true", "limit": PAGE}
            r = base.http_get(ctx, PROVIDER, URL, params=params | ({"cursor": cursor} if cursor else {}),
                              headers={"User-Agent": USER_AGENT}, accept=(429,), attempts=1, follow_redirects=False)
            if r.status_code == 429:
                now = time.time()
                until = max(not_before(), retry_after(r, now), now + EVERY_S)
                _hold(until)
                if until > now + LONG_WAIT_S:
                    ctx.issue("long_wait", None, "a 429 asked for a wait of more than a day: no read until it is over")
                raise base.ProviderStop(f"{NAME}: HTTP 429, Kalshi asked us to wait", failed=False)
            if r.status_code != 200:
                raise base.SourceError(f"{NAME}: HTTP {r.status_code}", status=r.status_code)
            try:
                body = json.loads(r.content.decode("utf-8-sig"))
            except ValueError:
                raise base.SourceError(f"{NAME}: the answer is not JSON") from None
            found = body.get("events") if isinstance(body, dict) else None
            if not isinstance(found, list):
                raise base.SourceError(f"{NAME}: no list of events in the answer")
            events += found
            cursor = body.get("cursor")
            if not cursor:
                return events
        raise base.SourceError(f"{NAME}: a series has more than {MAX_PAGES} pages")

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        day = date.fromisoformat(doc["snapshot_date"])
        rows, counts = rows_of(doc["series"])
        for kind, n in counts.items():
            if n:
                ctx.issue(kind, day.isoformat(), f"{n} in a fetch of {len(rows)} contracts")
        if not rows:
            raise base.SourceError(f"{NAME} {day}: no contract in {raw.name}")
        extra = {"snapshot_date": day, "source_as_of": day, "fetched_at": doc["fetched_at"], "run_id": doc["run_id"]}
        con = base.scratch_con()
        try:
            base.rows_table(con, "snap", SCHEMA, [{**r, **extra} for r in rows])
            return [base.write_parquet(con, "SELECT * FROM snap ORDER BY series_ticker, market_ticker",
                                       partition_path(day))]
        finally:
            con.close()

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        # Oldest first, so a day's newest fetch is the one that stays. By the time in the file, not by its name: a folder is a
        # New York day and a name the UTC time, so a fetch of the evening (00:10 UTC) sorts before the morning's (#3512).
        return [p for raw in sorted(raws, key=lambda r: base.read_raw_json(r)["fetched_at"]) for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{NAME} has no history: a day's rows are what the source said on that day")

    def dirty(self, ctx: base.RunContext):
        if getattr(ctx, "changed", None) is None:
            return dirty_set.ALL
        keys = frozenset(dirty_set.keys_of(ctx.changed, _source_dir(), "date"))
        return dirty_set.Dirty(keys=keys) if keys else dirty_set.CLEAN

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = {p.parent.name.split("=", 1)[1]: p for p in _source_dir().glob("date=*/part-0.parquet")}
        return partitions.load(ctx, con, NAME, TABLE, SCHEMA, KEY, parts, _where)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = partitions.compare(ctx, con, self.kind, NAME, TABLE, COMPARE, _where)
        rows = int(con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()[0])
        as_of = ctx.as_of or self.default_as_of()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
                "coverage": None}


def _source_dir() -> Path:
    return base.parquet_root() / "kalshi" / "macro_odds"


def _where(key: str) -> str:
    """The served rows of partition ``<snapshot day>``."""
    return f"snapshot_date = DATE '{date.fromisoformat(key).isoformat()}'"


DATASET = KalshiMacroOdds()
