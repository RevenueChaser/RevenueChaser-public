"""``uw/iv_history``: UW's interpolated IV (days 1 to 365) for every past session since ``START``, per name, resumable.

avo, 2 Dec 2026 ("Tum myuniverse icin calisabilir o zaman?" ... "Tamam baslat"): a back-fill of ``iv_daily`` (source
``uw``) while UW is still paid, so IV rank and the IV history survive the UW exit. ``uw/option_list`` keeps the daily
row of the list names; this dataset fills the past.

**Names, in order:** the Option watch + earnings list (``names.watch_earnings_names``: SPX, the option watch list, Earnings Radar's reporters), then the
names of ``RC_UW_IV_NAMES`` (a file, one ticker a line, option volume high to low; on homesrv the ``uw_parallel``
names file), each once.

**Sessions:** every trading day from ``START`` (2024-01-04, the oldest ``date=`` UW answers with our key: Need map
options M22) to the run's session. One call per name and session: ``/api/stock/{ticker}/interpolated-iv?date=S``.

**Raw** ``raw/uw/iv_history/<TICKER>.json.gz``: ``{"ticker", "sessions": {S: body or null}}``, rewritten once per
name per run; a session in it is never asked again (null is a 4xx answer, stored empty). **Seed:** when
``RC_UW_IV_ARCHIVE`` holds ``<TICKER>.jsonl.gz`` (``uw_parallel``'s ``interpolated-iv`` folder: one line per session,
``{"date", "status", "body"}``) its 200 answers go into the raw file first, at no call (6,963 names, 2024-11-25 to
2026-11-23, measured 2 Dec 2026).

**Pace:** at most ``PER_MINUTE`` calls a minute (``RC_UW_IV_PER_MINUTE``), from ``RC_UW_IV_WORKERS`` workers (one
by default), one name each. ``uw_parallel`` measured 1,417 a minute on average (best hour 2,567) with 8-16 workers
and 0.09 % 429s. One worker is latency-bound (about 270 a minute, 3 Dec 2026), so the long back-fill runs with
several on the unlimited UW_paper key. A run stops starting calls after ``uw.RUN_BUDGET_S`` and the next run goes
on (the raw file is the resume marker).

Parquet ``parquet/uw/iv_history/iv_daily/ticker=<TICKER>/part-0.parquet``; rows ``source`` ``uw``, ``observed`` false.
``iv_daily`` dedups a key across folders by the newest ``fetched_at``, so a session ``uw/option_list`` also holds is
one row.
"""
from __future__ import annotations

import gzip
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from . import KIND, names, rows, tables, uw

NAME = "uw/iv_history"
SOURCE = tables.UW_IV_SOURCE
START = date(2024, 1, 4)
PER_MINUTE = 1000
ARCHIVE_ENV, NAMES_ENV = "RC_UW_IV_ARCHIVE", "RC_UW_IV_NAMES"
# Workers and pace from the environment (avo 3 Dec 2026: the UW_paper key is unlimited, "Sinirsiz bir sekilde"): one
# worker and PER_MINUTE when unset, so a run without them behaves as before.
WORKERS_ENV, PER_MINUTE_ENV = "RC_UW_IV_WORKERS", "RC_UW_IV_PER_MINUTE"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _locked(lock: threading.Lock, fn, *a, **k):
    with lock:
        return fn(*a, **k)


def raw_path(ticker: str) -> Path:
    return base.raw_root() / "uw" / "iv_history" / f"{ticker}.json.gz"


def partition(ticker: str) -> Path:
    return tables.ticker_partition_path(SOURCE, "iv_daily", ticker)


def sessions(end: date) -> list[str]:
    """Every trading day from ``START`` to ``end``, newest first (the recent past matters most to IV rank)."""
    out, d = [], end
    while d >= START:
        if calendar.is_trading_day(d):
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out


def wanted_names(as_of: date) -> list[str]:
    first = names.watch_earnings_names(as_of, after_days=0)
    path = os.environ.get(NAMES_ENV, "").strip()
    more = [ln.strip().upper() for ln in open(path)] if path and os.path.exists(path) else []
    seen = set(first)
    return [*first, *[t for t in more if t and not (t in seen or seen.add(t))]]


def _seed(ticker: str) -> dict:
    """The archive's 200 answers of ``ticker``, ``{S: body}``; empty when there is no archive file."""
    root = os.environ.get(ARCHIVE_ENV, "").strip()
    path = Path(root) / f"{ticker}.jsonl.gz" if root else None
    if path is None or not path.exists():
        return {}
    out = {}
    with gzip.open(path, "rt") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("status") == 200 and rec.get("date"):
                out[rec["date"]] = json.loads(rec["body"]) if isinstance(rec.get("body"), str) else rec.get("body")
    return out


class UWIVHistory:
    name = NAME
    kind = KIND
    providers = ("uw",)
    tables = ()                      # iv_daily is built by uw/option_list from every source folder
    starts_by_hand = True
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        days = sessions(as_of)
        state = ctx.pending.setdefault(NAME, {"names": 0, "complete": 0, "stopped": None})
        start, lock = ctx.clock(), threading.Lock()
        pacer = base.Pacer(_env_int(PER_MINUTE_ENV, PER_MINUTE), clock=ctx.clock, sleep=ctx.sleep)
        # The workers share the run context: its counter and issue book are guarded here, the pacer too.
        # shortcut: the UW client's retry and breaker state is shared unguarded; a breaker that trips a call late
        # or early is the cost, and a failed name is asked again next run.
        count, issue = ctx.count, ctx.issue
        ctx.count = lambda *a, **k: _locked(lock, count, *a, **k)
        ctx.issue = lambda *a, **k: _locked(lock, issue, *a, **k)

        def over() -> bool:
            if ctx.clock() - start >= uw.RUN_BUDGET_S:
                state["stopped"] = f"the run's {uw.RUN_BUDGET_S // 60} min budget"
            return bool(state["stopped"])

        def one(ticker: str) -> Path | None:
            if over():
                return None
            path = raw_path(ticker)
            doc = base.read_raw_json(path) if path.exists() else {"ticker": ticker, "sessions": {}}
            have, changed = doc["sessions"], not path.exists()
            if not have:
                have.update(_seed(ticker))
            for day in [d for d in days if d not in have]:
                if over():
                    break
                with lock:
                    pacer.wait()
                errors: dict = {}
                try:
                    body = uw.get(ctx, uw.stock(ticker, "interpolated-iv"), {"date": day}, "iv", errors)
                except uw.NameFailed as e:       # a 429, 5xx or transport failure: this name goes on next run
                    ctx.issue("fetch_failed", ticker, str(e)[:300])
                    break
                have[day], changed = body, True
            with lock:
                state["names"] += 1
                state["complete"] += all(d in have for d in days)
            if not changed:
                # A raw file a stopped run wrote but never typed (no partition yet) is typed now, at no call.
                return None if partition(ticker).exists() else path
            doc.update(fetched_at=time.time(), run_id=ctx.run_id)
            return base.write_raw_json(path, doc)

        try:
            with ThreadPoolExecutor(max_workers=max(1, _env_int(WORKERS_ENV, 1))) as pool:
                out = [p for p in pool.map(one, wanted_names(as_of)) if p is not None]
        finally:
            ctx.count, ctx.issue = count, issue
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        ticker = doc["ticker"]
        out = []
        for day, body in doc["sessions"].items():
            session = date.fromisoformat(day)
            prov = {"source": "uw", "source_as_of": session, "fetched_at": doc["fetched_at"], "run_id": doc["run_id"],
                    "observed": False}
            out += rows.iv_rows(session, ticker, body, prov)
        t = tables.TABLES["iv_daily"]
        return [base.upsert_partition(out, t.schema, list(t.key), partition(ticker))]

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.as_of = end
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "ticker")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        n, done = state.get("names", 0), state.get("complete", 0)
        rows_ = int(con.execute("SELECT count(*) FROM iv_daily WHERE source = 'uw'").fetchone()[0])
        note = [f"{done}/{n} names complete back to {START}"]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        return {"dataset": NAME, "result": "changed" if ctx.calls.get("uw", [0])[0] else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows_, "added": None, "removed": None,
                "coverage": round(done / n, 4) if n else None,
                "next_check_due": as_of.isoformat() if state.get("stopped") else base.next_due(as_of),
                "note": "; ".join(note)}


DATASET = UWIVHistory()
