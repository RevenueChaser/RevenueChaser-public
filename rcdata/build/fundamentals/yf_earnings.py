"""``yfinance/earnings``: each company's report days with Yahoo's reported EPS, consensus and surprise (#1643).

The history half of the UW exit (avo, 1 Dec 2026 22:25: new quarters from Alpha Vantage, history from yfinance;
UW ends 5-6 Dec 2026). ``core/providers/yfinance.get_earnings_dates`` answers about 50 quarters a company
(measured 1 Dec 2026: ORCL 49 quarters from 2014). Yahoo gives the **report day, not the fiscal period end**, so
``fundamentals/tables`` gives a row its quarter from ``earnings_report_history`` (the period whose report day is
within ``MATCH_DAYS`` of Yahoo's); a row no dated quarter matches is not served.

**A weekly run; a company is asked again once its answer is ``REFRESH_DAYS`` old**, the longest without one first
(the pattern of ``yfinance/estimates``):
a past quarter does not change, so a month between asks keeps it current as the fallback for a quarter Alpha
Vantage's day cap did not reach. ``FAIL_STREAK`` failures in a row stop the run (Yahoo throttling) and fail it,
keeping what was answered. A coming report has no reported EPS and is staged but never served.

Raw: ``raw/yfinance/earnings/<as-of>/<ticker>.json.gz`` (the resume marker). Parquet:
``parquet/yfinance/earnings/date=<as-of>/part-0.parquet``, rewritten from the day's raw files. Staging:
``stg_yf_earnings``, the newest snapshot's row per company and report day (``ROW_ORDER`` where an answer has two).
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from .. import dirty as dirty_set
from . import KIND, common, estimates

NAME = "yfinance/earnings"
PROVIDER = "yfinance"
REFRESH_DAYS = 30
FAIL_STREAK = 10
#: Days between Yahoo's report day and ``earnings_report_history``'s for the two to be one quarter's report.
MATCH_DAYS = 3
STAGING = "stg_yf_earnings"
#: Which row of a company's report day is staged (#2718): the newest answer's. One answer can hold two rows of a day,
#: which tie there (133 of 4,691 companies among their newest 12 days, 23 Dec 2026; in 105 one of the rows has no
#: reported EPS). So a row with a reported EPS wins, then one with an estimate, then the EPS nearest zero, so that of two
#: such rows one that no company reports (``tables.EPS_REPORTED_MAX``) loses. The other values only make the choice the
#: same in every build.
ROW_ORDER = ("source_as_of DESC, fetched_at DESC, eps_reported IS NULL, eps_estimate IS NULL, "
             "abs(eps_reported), eps_reported, eps_estimate, surprise_pct, ticker")
SCHEMA = [("cik", "TEXT"), ("ticker", "TEXT"), ("report_date", "DATE"), ("eps_reported", "DOUBLE"),
          ("eps_estimate", "DOUBLE"), ("surprise_pct", "DOUBLE"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
          ("run_id", "TEXT")]


def day_dir(as_of: date | str) -> Path:
    return common.raw_dir(NAME) / str(as_of)


def _newest(ticker: str) -> date | None:
    root = common.raw_dir(NAME)
    days = sorted(d.name for d in root.iterdir() if (d / f"{ticker}.json.gz").exists()) if root.is_dir() else []
    return date.fromisoformat(days[-1]) if days else None


class YahooEarnings:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_reported", "source_difference")
    cadence = "weekly"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        from ....core.providers import yfinance as yf_provider
        due = []
        for cik, ticker in estimates.companies():
            newest = _newest(ticker)
            if newest is None or (as_of - newest).days >= REFRESH_DAYS:
                due.append((newest or date.min, ticker, cik))
        due.sort()
        out, failed, streak, not_asked = [], [], 0, 0
        for n, (_, ticker, cik) in enumerate(due):
            if streak >= FAIL_STREAK:
                not_asked = len(due) - n
                break
            ctx.check_cap(PROVIDER)
            ctx.count(PROVIDER, calls=1)
            with yf_provider.spend_owned_by_caller():
                res = yf_provider.get_earnings_dates(ticker)
            if res.status != "ok":
                ctx.count(PROVIDER, failures=1)
                failed.append(ticker)
                streak += 1
                ctx.issue("fetch_failed", ticker, f"yfinance earnings_dates: {(res.error or {}).get('error')}")
                continue
            streak = 0
            out.append(base.write_raw_json(day_dir(as_of) / f"{ticker}.json.gz",
                                           {"ticker": ticker, "cik": cik, "as_of": as_of.isoformat(),
                                            "fetched_at": time.time(), "run_id": ctx.run_id, "rows": res.data}))
        out = sorted(set(out) | set(day_dir(as_of).glob("*.json.gz")))
        if failed and not out:
            raise base.SourceError(f"yfinance earnings: every request failed ({len(failed)}, first {failed[0]})"
                                   + (f"; {FAIL_STREAK} in a row, {not_asked} not asked" if not_asked else ""))
        ctx.notes.append(f"{len(out)} companies read, {len(failed)} failed"
                         + (f"; {FAIL_STREAK} failures in a row, {not_asked} not asked" if not_asked else ""))
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # Yahoo serves the whole history in one answer: a backfill is the monthly rule at its end day.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for day in sorted({raw.parent.name for raw in raws}):
            rows = []
            for raw in sorted(day_dir(day).glob("*.json.gz")):
                doc = base.read_raw_json(raw)
                stamps = {"cik": common.norm_cik(doc["cik"]), "ticker": doc["ticker"],
                          "source_as_of": date.fromisoformat(doc["as_of"]), "fetched_at": float(doc["fetched_at"]),
                          "run_id": doc["run_id"]}
                for r in doc.get("rows") or []:
                    if r.get("report_date"):
                        rows.append({**stamps, "report_date": date.fromisoformat(r["report_date"]),
                                     "eps_reported": r.get("eps_reported"), "eps_estimate": r.get("eps_estimate"),
                                     "surprise_pct": r.get("surprise_pct")})
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY ticker, report_date",
                                              common.parquet_dir(NAME) / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "date=*/part-0.parquet",
                          select="SELECT * FROM {src} QUALIFY row_number() OVER (PARTITION BY cik, report_date "
                                 f"ORDER BY {ROW_ORDER}) = 1")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        on = ctx.as_of or self.default_as_of()
        names = con.execute(f"SELECT count(DISTINCT cik) FROM {STAGING} WHERE eps_reported IS NOT NULL").fetchone()[0]
        ctx.notes.append(f"{names} companies have a reported EPS from Yahoo")
        return {"dataset": NAME, "result": "changed" if names else "unchanged", "source_as_of": on.isoformat(),
                "rows": common.count(con, STAGING)}


DATASET = YahooEarnings()
