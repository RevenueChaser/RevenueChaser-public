"""``yfinance/estimates``: analyst estimates per Tier A company, three rounds a week (Earnings Radar's D14 fields, #323).

One request per company (``core/providers/yfinance.get_earnings_trend``: Yahoo's ``earningsTrend``, the four blocks
``earnings_estimate``, ``revenue_estimate``, ``eps_trend``, ``eps_revisions`` for the periods ``0q``, ``+1q``,
``0y``, ``+1y``), for its shortest ticker (HEI, not HEI-A), when it has no answer since the newest round day. The
rounds are Alpha Vantage's: New York Monday, Thursday and Sunday (``av_estimates.newest_round``; avo, 28 Dec 2026; once
a week before). The companies longest without an answer first, but those whose last request failed after all others,
the one tried longest ago first: they never stop a new round at its start. Mapped to columns by ``trend_rows`` (the D14
mapping, moved here from Earnings Radar's old sweep when the old store went, #860); a field Yahoo does not give, or
gives as NaN, stays NULL. Counted under ``yfinance``, with no window of ours (avo 23 Nov 2026, #1473); ``FAIL_STREAK``
failures in a row stop the run (Yahoo throttling or down), and such a run is a failed run when it got no answer, unless
only a round's few leftovers were left. yfinance can swallow an HTTP error and give four empty blocks, so ``EMPTY_RUN``
answers in a row without one value stop the run the same way, and none of them counts as read (#2642). The cadence is
daily: the day after, a Saturday too, asks what a stopped run left and what failed (#2636); a run that left nothing is
due again on the next round day (``_next_run``).

Raw: ``raw/yfinance/estimates/<as-of>/<ticker>.json.gz`` (the blocks, NaN as null; the resume marker). Since
#2721 with ``period_end``, the day each period ends when Yahoo gives it (``0q`` alone does not name its quarter); in
Parquet it stands in ``payload``. Parquet:
``parquet/yfinance/estimates/date=<as-of>/part-0.parquet``, every answer of that day (rewritten from the day's raw
files, so a resumed day loses none), every day kept. Staging: ``stg_yf_estimates``, the newest per ticker and period.

Served: ``estimate_latest``, the newest snapshot per company, ticker and period, where Alpha Vantage's answer is not usable
(``av_estimates.serve``, the main source since avo's word of 28 Dec 2026); the view ``estimate_snapshots``
gives it the old ``raw.duckdb`` shape (``session_date`` the day it was asked).
"""
from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ... import ops, retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, av_estimates, common

NAME = "yfinance/estimates"
PROVIDER = "yfinance"
FAIL_STREAK = 5
#: 4 to 9 companies a round have no estimate at Yahoo (5 Nov to 20 Dec 2026): a few of those in a row are no fault.
EMPTY_RUN = 20
#: The kinds a later run that asks the same ticker again closes (#1423 G-13): a failed ticker is due again at once.
RETRIED_KINDS = ("fetch_failed",)
STAGING = "stg_yf_estimates"
#: The provider's key for the day each period ends (``core/providers/yfinance.PERIOD_END``; that module is imported
#: inside ``fetch`` only, as in the other Yahoo datasets).
PERIOD_END = "period_end"


PERIODS = ("0q", "+1q", "0y", "+1y")
# block -> (column prefix, {lower-case yfinance field: column suffix}); the mapping Earnings Radar's D14 sweep used.
MAP = {
    "earnings_estimate": ("eps_est", {"numberofanalysts": "analysts", "avg": "avg", "low": "low", "high": "high",
                                      "yearagoeps": "year_ago", "growth": "growth"}),
    "revenue_estimate": ("rev_est", {"numberofanalysts": "analysts", "avg": "avg", "low": "low", "high": "high",
                                     "yearagorevenue": "year_ago", "growth": "growth"}),
    "eps_trend": ("eps_trend", {"current": "current", "7daysago": "7d", "30daysago": "30d", "60daysago": "60d",
                                "90daysago": "90d"}),
    "eps_revisions": ("eps_rev", {"uplast7days": "up_7d", "uplast30days": "up_30d", "downlast7days": "down_7d",
                                  "downlast30days": "down_30d"}),
}
VALUE_COLUMNS = tuple(f"{prefix}_{suffix}" for prefix, fields in MAP.values() for suffix in fields.values())


def _num(value) -> float | None:
    """A finite float, or None (a Yahoo ``{"raw": x}`` cell is read as ``x``); never 0 for a missing value."""
    if isinstance(value, dict):
        value = value.get("raw")
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def json_safe(value):
    """``value`` with every non-finite float as None and dates as ISO text, so a JSON column accepts it."""
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def trend_rows(ticker: str, blocks: dict, session_date: date, stamps: dict) -> list[dict]:
    """The rows of one answer: one per period that has at least one value. Field names are matched without case
    (Yahoo has served ``downLast7Days`` as well as ``downLast7days``)."""
    rows = []
    for period in PERIODS:
        values = dict.fromkeys(VALUE_COLUMNS)
        payload: dict = {}
        for block, (prefix, fields) in MAP.items():
            for field, by_period in ((blocks or {}).get(block) or {}).items():
                if not isinstance(by_period, dict) or period not in by_period:
                    continue
                payload.setdefault(block, {})[str(field)] = json_safe(by_period[period])
                suffix = fields.get(str(field).lower())
                if suffix:
                    values[f"{prefix}_{suffix}"] = _num(by_period[period])
        if all(v is None for v in values.values()):
            continue
        ends = ((blocks or {}).get(PERIOD_END) or {}).get("endDate") or {}
        if ends.get(period):
            payload[PERIOD_END] = {"endDate": ends[period]}
        rows.append({"ticker": ticker, "session_date": session_date, "period": period, **values,
                     "payload": payload, "source": "yfinance", **stamps})
    return rows


def value_columns() -> tuple[str, ...]:
    return VALUE_COLUMNS


def schema() -> list[tuple[str, str]]:
    return ([("cik", "TEXT"), ("ticker", "TEXT"), ("period", "TEXT")] + [(c, "DOUBLE") for c in value_columns()]
            + [("payload", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")])


def day_dir(as_of: date | str) -> Path:
    return common.raw_dir(NAME) / str(as_of)


def _newest(ticker: str) -> date | None:
    root = common.raw_dir(NAME)
    days = sorted(d.name for d in root.iterdir() if (d / f"{ticker}.json.gz").exists()) if root.is_dir() else []
    return date.fromisoformat(days[-1]) if days else None


def _next_run(as_of: date, left: bool) -> str:
    """The day the next run is due: tomorrow while companies are ``left`` to ask, else the next round day."""
    day = as_of + timedelta(days=1)
    while not left and av_estimates.newest_round(day) != day:
        day += timedelta(days=1)
    return day.isoformat()


def _unbuilt(as_of: date) -> list[Path]:
    """The answers of the last seven days that a stopped or paused run left without Parquet."""
    out: list[Path] = []
    for n in range(7, 0, -1):
        day = as_of - timedelta(days=n)
        raws = list(day_dir(day).glob("*.json.gz"))
        parquet = common.parquet_dir(NAME) / f"date={day}" / "part-0.parquet"
        if raws and (not parquet.exists() or parquet.stat().st_mtime < max(r.stat().st_mtime for r in raws)):
            out += raws
    return out


def companies() -> list[tuple[str, str]]:
    """``(cik, ticker)`` per Tier A company: its shortest ticker."""
    return [(cik, sorted(tickers, key=lambda t: (len(t), t))[0])
            for cik, tickers in common.tickers_by_cik(common.universe()).items()]


class Estimates:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("estimate_latest",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        from ....core.providers import yfinance as yf_provider
        due, since = [], av_estimates.newest_round(as_of)
        for cik, ticker in companies():
            newest = _newest(ticker)
            if newest is None or newest < since:
                due.append((newest or date.min, ticker, cik))
        tried: dict[str, int] = {}                          # ticker -> its newest open failure, a running number
        for row in ops.open_issues_of_kind(NAME, "fetch_failed", limit=100_000):
            tried.setdefault(row["key"], row["id"])
        due.sort(key=lambda d: (tried.get(d[1], 0), d))
        read = len(companies()) - len(due)
        out, empty, failed, streak, not_asked, no_end = [], [], [], 0, 0, 0

        def keep(raw: Path, doc: dict) -> Path:
            retried_issues.tried(ctx, doc["ticker"])        # only an answer that counts closes the ticker's open failure
            return base.write_raw_json(raw, doc)

        for n, (_, ticker, cik) in enumerate(due):
            raw = day_dir(as_of) / f"{ticker}.json.gz"
            if streak >= FAIL_STREAK:
                not_asked = len(due) - n
                break
            if len(empty) >= EMPTY_RUN:
                not_asked = len(due) - n
                break
            ctx.check_cap(PROVIDER)
            ctx.count(PROVIDER, calls=1)
            # As in ``fx_rates``: counted once, here, not again inside the provider module (#1277).
            with yf_provider.spend_owned_by_caller():
                res = yf_provider.get_earnings_trend(ticker)
            if res.status != "ok":
                ctx.count(PROVIDER, failures=1)
                failed.append(ticker)
                streak += 1
                retried_issues.tried(ctx, ticker)
                retried_issues.issue(ctx, "fetch_failed", ticker,
                                     f"yfinance earningsTrend: {(res.error or {}).get('error')}")
                continue
            no_end += any(res.data.values()) and PERIOD_END not in res.data
            doc = {"ticker": ticker, "cik": cik, "as_of": as_of.isoformat(), "fetched_at": time.time(),
                   "run_id": ctx.run_id, "blocks": json_safe(res.data)}
            if trend_rows(ticker, doc["blocks"], as_of, {}):
                # Yahoo does answer: the empty ones before it are companies without an estimate.
                out += [keep(*e) for e in empty] + [keep(raw, doc)]
                empty, streak = [], 0                       # an empty answer does not show that Yahoo is back
            else:
                empty.append((raw, doc))
        if len(empty) < EMPTY_RUN:
            if streak < FAIL_STREAK:                        # before a dead source an empty answer says nothing either
                out += [keep(*e) for e in empty]
        else:                                               # an open failure each, so the next run asks the others first
            for _, doc in empty:
                retried_issues.issue(ctx, "fetch_failed", doc["ticker"], "one of the empty answers that do not count as read")
        # A round's few leftovers may all fail: that is their issue rows, not a dead source, and a failed run is due again
        # on every pass.
        few = read and not_asked * 10 <= read
        if len(empty) >= EMPTY_RUN and not (out or few):
            raise base.SourceError(f"yfinance estimates: {len(empty)} empty answers in a row (first "
                                   f"{empty[0][1]['ticker']}), none counts as read; {not_asked} not asked")
        if len(empty) >= EMPTY_RUN:
            ctx.notes.append(f"{len(empty)} empty answers in a row, none counts as read; {not_asked} not asked")
        if streak >= FAIL_STREAK and not (out or few):
            raise base.SourceError(f"yfinance estimates: every request failed ({len(failed)}, first {failed[0]})"
                                   + (f"; {FAIL_STREAK} in a row, {not_asked} not asked" if not_asked else ""))
        # The day's earlier answers too (a resumed day): its Parquet is rewritten from all of them.
        out = sorted(set(out) | set(day_dir(as_of).glob("*.json.gz")))
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.next_check_due = _next_run(as_of, left=bool(failed or not_asked or len(empty) >= EMPTY_RUN))
        ctx.notes.append(f"{len(out)} companies read, {len(failed)} failed"
                         + (f"; {no_end} answers without a period end date" if no_end else "")
                         + (f"; {FAIL_STREAK} failures in a row, {not_asked} not asked"
                            if streak >= FAIL_STREAK and not_asked else "")
                         + (f"; {read} read since {since}" if due else
                            f"; every company read since {since}"))
        return out + _unbuilt(as_of)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # Yahoo serves only the current estimates: a backfill is the round of its end day.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        import json
        out = []
        for day in sorted({raw.parent.name for raw in raws}):
            rows = []
            for raw in sorted(day_dir(day).glob("*.json.gz")):
                doc = base.read_raw_json(raw)
                stamps = {"source_as_of": date.fromisoformat(doc["as_of"]), "fetched_at": float(doc["fetched_at"]),
                          "run_id": doc["run_id"]}
                for r in trend_rows(doc["ticker"], doc.get("blocks") or {}, stamps["source_as_of"], {}):
                    rows.append({**r, "cik": common.norm_cik(doc["cik"]), "payload": json.dumps(r["payload"]),
                                 **stamps})
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", schema(), rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY ticker, period",
                                              common.parquet_dir(NAME) / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Small and not partitioned by company: reloaded whole by every build, on the live copy too (#446)."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # Only the newest answer of each ticker and period: a year of rounds is 3 million rows, and nothing reads the rest.
        common.stage_glob(con, STAGING, schema(), common.parquet_dir(NAME), "date=*/part-0.parquet", select="""
            SELECT * FROM {src} QUALIFY row_number() OVER (PARTITION BY cik, ticker, period
                                                           ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
        av_estimates.stage(con)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "ticker", "period", "source", "source_as_of"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM estimate_latest",
                                             "estimate_latest", cols)
        on = ctx.as_of or self.default_as_of()
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING}").fetchone()[0]
        since = av_estimates.newest_round(as_of or on)
        if ctx.next_check_due is None:                      # a build of what a fetch staged: the day that fetch set
            ran = next((c for c in ops.recent_checks(NAME, 200) if c["next_check_due"] and (
                c["result"] in ("changed", "unchanged") or str(c["note"] or "").startswith(base.NO_DUCKDB_NOTE))), None)
            ctx.next_check_due = ran["next_check_due"] if ran else _next_run(on - timedelta(days=1), left=False)
        tier_a = con.execute("SELECT count(DISTINCT cik) FROM fundamental_company").fetchone()[0]
        have, main = con.execute(f"""
            SELECT count(DISTINCT cik), count(DISTINCT cik) FILTER (WHERE source = '{av_estimates.FOLDER}')
            FROM estimate_latest WHERE cik IN (SELECT cik FROM fundamental_company)""").fetchone()
        fresh = common.count(con, f"(SELECT DISTINCT cik FROM {STAGING} WHERE source_as_of >= DATE '{since}' "
                                  "AND cik IN (SELECT cik FROM fundamental_company))")
        ctx.notes.append(f"{have} of {tier_a} Tier A companies have estimates, {main} of them Alpha "
                         f"Vantage's ({fresh} read from Yahoo since {since})")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or on).isoformat(), "rows": common.count(con, STAGING), "added": added,
                "removed": removed, "coverage": round(have / tier_a, 4) if tier_a else None}


DATASET = Estimates()
