"""``alphavantage/earnings``: the reported EPS, consensus and surprise of each company's newest quarters (#1643).

The new-quarter half of the UW exit (avo, 1 Dec 2026 22:25: new quarters from Alpha Vantage, history from yfinance;
UW ends 5-6 Dec 2026). ``GET <RC_ALPHAVANTAGE_BASE>/query?function=EARNINGS&symbol=<t>&apikey=...`` answers
``quarterlyEarnings``, each with ``fiscalDateEnding``, ``reportedDate``, ``reportedEPS``, ``estimatedEPS``,
``surprise``, ``surprisePercentage`` and ``reportTime`` (measured 1 Dec 2026: ORCL 123 quarters from 1996; a
delisted name, FRC, answers empty). A value of ``"None"`` is no value. The surprise is the provider's own, never
recomputed.

**Only a company that has just reported is asked.** The free key's 25 requests a day (``caps.DAY_CAPS``, shared with
``alphavantage/earnings_transcripts`` and the spine) cannot sweep the universe, so a company is due when
``earnings_event`` holds a report of it within ``RECENT_DAYS`` before the run and no answer of ours was fetched on
or after that report day. The run stops cleanly at the cap; the names it did not reach are the next day's work, and
``yfinance/earnings`` is the fallback for a quarter that is never reached.

``Note`` / ``Information`` / ``Error Message`` is a refusal, not an empty company: ``SourceError``-shaped, no raw
kept, asked again next run (the rule of ``transcripts.py``).

Raw: ``raw/alphavantage/earnings/<ticker>/<as-of>.json.gz`` with a ``.meta.json``. Parquet:
``parquet/alphavantage/earnings/ticker=<t>/part-0.parquet``, the newest answer's quarters. Staging:
``stg_av_earnings`` in ``SCHEMA``'s shape, which ``yfinance/earnings``' rows and the frozen UW rows (``uw_frozen``)
share, so ``fundamentals/tables`` reads them alike.

**Alpha Vantage's fiscal calendar, from the same answer** (#1870; avo, 7 Dec 2026 11:07 Amsterdam: "direk AV nin
verdigine gore yapalim ... nereye kayit edilecek bu FiscalYearEnd ve LatestQuarter alanlari"). ``OVERVIEW`` carries
``FiscalYearEnd`` and ``LatestQuarter`` but is premium on our keys, so the free answer's own fields stand in:
the fiscal year end month is the most common month of ``annualEarnings[1..3].fiscalDateEnding`` (row 0 can be a
year-to-date row, as NVDA's was), the newest quarter is the reported ``quarterlyEarnings`` row with the latest
``fiscalDateEnding``, and its label is Alpha Vantage's ``YYYYQn`` (``label_of``). One row per company:
``parquet/alphavantage/earnings_fiscal/ticker=<t>/part-0.parquet`` -> staging ``stg_av_fiscal`` -> the served
``fiscal_calendar`` table. ``earnings_transcripts`` asks this endpoint itself, through its keys, for a company it
has no answer of (``ask``), because the call's label comes from here.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar, credentials
from ....core.identity.sources import norm_ticker
from ... import retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, common, transcripts

NAME = "alphavantage/earnings"
PROVIDER = "alphavantage"
KEY = "alphavantage"
FUNCTION = "EARNINGS"
STAGING = "stg_av_earnings"
#: One row per company and reported quarter: the source's three numbers as it serves them, and the day it reported.
SCHEMA = [("cik", "TEXT"), ("ticker", "TEXT"), ("period_end", "DATE"), ("report_date", "DATE"),
          ("eps_reported", "DOUBLE"), ("eps_estimate", "DOUBLE"), ("surprise_pct", "DOUBLE"),
          ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
RECENT_DAYS = 10
FISCAL = "alphavantage/earnings_fiscal"
FISCAL_STAGING = "stg_av_fiscal"
#: One row per company: Alpha Vantage's fiscal year end month and its newest reported quarter, with that quarter's
#: label.
FISCAL_SCHEMA = [("cik", "TEXT"), ("ticker", "TEXT"), ("fiscal_year_end_month", "INTEGER"),
                 ("latest_period_end", "DATE"), ("latest_report_date", "DATE"), ("latest_label", "TEXT"),
                 ("previous_label", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
#: The kinds a later run that asks the same ticker again closes (#1423 G-13): a refusal is asked again while the
#: company's report is inside ``RECENT_DAYS``.
RETRIED_KINDS = ("source",)


def raw_path(ticker: str, as_of: date | str) -> Path:
    return common.raw_dir(NAME) / str(ticker) / f"{as_of}.json.gz"


def _newest(ticker: str) -> date | None:
    folder = common.raw_dir(NAME) / str(ticker)
    days = sorted(p.name.split(".")[0] for p in folder.glob("*.json.gz")) if folder.is_dir() else []
    return date.fromisoformat(days[-1]) if days else None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _num(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def parse(text: str) -> list[dict]:
    """The quarters of one answer: ``[{period_end, report_date, eps_reported, eps_estimate, surprise_pct}]``;
    ``SourceError`` for a refusal or an answer of another shape. A quarter with no fiscal period end is skipped."""
    try:
        body = json.loads(text or "")
    except ValueError as exc:
        raise base.SourceError(f"{NAME}: the answer is not JSON") from exc
    if not isinstance(body, dict):
        raise base.SourceError(f"{NAME}: the answer is not an object")
    transcripts.refuse(body, NAME)
    quarters = body.get("quarterlyEarnings")
    if not isinstance(quarters, list):
        raise base.SourceError(f"{NAME}: no quarterlyEarnings list in the answer")
    out = []
    for q in quarters:
        if not isinstance(q, dict) or _day(q.get("fiscalDateEnding")) is None:
            continue
        out.append({"period_end": _day(q.get("fiscalDateEnding")), "report_date": _day(q.get("reportedDate")),
                    "eps_reported": _num(q.get("reportedEPS")), "eps_estimate": _num(q.get("estimatedEPS")),
                    "surprise_pct": _num(q.get("surprisePercentage"))})
    return out


def label_of(period_end: date, end_month: int) -> str | None:
    """Alpha Vantage's ``YYYYQn`` of a quarter ending ``period_end`` for a fiscal year ending in ``end_month``.

    The year is the calendar year the fiscal year ends in (NVDA, January year end: the October 2026 quarter is
    ``2027Q3``; MSFT, June: September 2024 is ``2025Q1``). A 52/53-week end in a month's first week counts for the
    month before; a quarter that is not a whole number of quarters from the year end has no label."""
    if not isinstance(period_end, date) or not 1 <= int(end_month or 0) <= 12:
        return None
    d = period_end - timedelta(days=7) if period_end.day <= 7 else period_end
    gap = (d.month - end_month) % 12
    if gap % 3:
        return None
    return f"{d.year + (1 if d.month > end_month else 0)}Q{gap // 3 or 4}"


def fiscal(text: str) -> dict | None:
    """``{fiscal_year_end_month, latest_period_end, latest_report_date, latest_label}`` of one answer, or None."""
    from collections import Counter
    try:
        body = json.loads(text or "")
        quarters = parse(text)
    except (ValueError, base.SourceError):
        return None
    annual = [_day(a.get("fiscalDateEnding")) for a in (body.get("annualEarnings") or []) if isinstance(a, dict)]
    months = [d.month for d in annual[1:4] if d] or [d.month for d in annual[:1] if d]
    reported = [q for q in quarters if q["report_date"] is not None]
    if not months or not reported:
        return None
    end = Counter(months).most_common(1)[0][0]
    ordered = sorted(reported, key=lambda q: q["period_end"], reverse=True)
    latest, previous = ordered[0], (ordered[1] if len(ordered) > 1 else None)
    return {"fiscal_year_end_month": end, "latest_period_end": latest["period_end"],
            "latest_report_date": latest["report_date"], "latest_label": label_of(latest["period_end"], end),
            "previous_label": label_of(previous["period_end"], end) if previous else None}


def fiscal_of(ticker: str) -> dict | None:
    """The fiscal calendar of ``ticker``'s newest stored answer, or None when there is none on disk."""
    newest = _newest(ticker)
    if newest is None:
        return None
    return fiscal(base.read_raw(raw_path(ticker, newest)).decode("utf-8", "replace"))


def labels_between(ticker: str, start: date, end: date) -> list[str]:
    """Alpha Vantage's labels of ``ticker``'s quarters reported from ``start`` to ``end``, newest first, read off its
    newest stored answer; empty when there is none on disk or its fiscal year end cannot be told."""
    newest = _newest(ticker)
    if newest is None:
        return []
    text = base.read_raw(raw_path(ticker, newest)).decode("utf-8", "replace")
    f = fiscal(text)
    if f is None:
        return []
    rows = sorted((q for q in parse(text) if q["report_date"] and start <= q["report_date"] <= end),
                  key=lambda q: q["period_end"], reverse=True)
    return [label for q in rows if (label := label_of(q["period_end"], f["fiscal_year_end_month"]))]


def due(events: list[dict], tickers: dict[str, list[str]], newest, as_of: date) -> list[tuple[str, str]]:
    """``[(cik, ticker)]``: companies with a report in ``events`` (``earnings_event`` rows) within ``RECENT_DAYS``
    before ``as_of`` whose newest answer (``newest(ticker)``) predates that report; the oldest report first."""
    reported: dict[str, date] = {}
    for e in events:
        cik, day = common.norm_cik(e.get("cik")), e.get("report_date")
        if cik and isinstance(day, date) and as_of - timedelta(days=RECENT_DAYS) <= day <= as_of:
            reported[cik] = max(reported.get(cik, day), day)
    out = []
    for cik, day in reported.items():
        held = tickers.get(cik) or []
        ticker = norm_ticker(sorted(held, key=lambda t: (len(t), t))[0]) if held else None
        if not ticker:
            continue
        last = newest(ticker)
        if last is None or last < day:
            out.append((day, cik, ticker))
    return [(c, t) for _, c, t in sorted(out)]


class AlphaVantageEarnings:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_reported", "fiscal_calendar", "source_difference")
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        from ... import read
        events = read.earnings_events(start=as_of - timedelta(days=RECENT_DAYS), end=as_of)
        todo = due(events, common.tickers_by_cik(common.universe()), _newest, as_of)
        if not todo:
            ctx.notes.append(f"no company reported in the last {RECENT_DAYS} days without an answer")
            return []
        key = credentials.key_for(KEY)
        if not key:
            ctx.issue("missing_key", KEY, credentials.missing_message(KEY))
            ctx.notes.append("no ALPHAVANTAGE_API_KEY: nothing asked")
            return []
        out: list[Path] = []
        for cik, ticker in todo:
            try:
                ctx.check_cap(PROVIDER)
                raw = self._read_one(ctx, cik, ticker, key, as_of)
            except base.CapReached:
                ctx.notes.append(f"day cap reached: {len(todo) - len(out)} company(ies) left for the next run")
                break
            if raw is not None:
                out.append(raw)
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.notes.append(f"{len(out)} of {len(todo)} recently reported companies read")
        return out

    def _read_one(self, ctx: base.RunContext, cik: str, ticker: str, key: str, as_of: date) -> Path | None:
        from .av_keys import Key
        return self.ask(ctx, cik, ticker, Key(PROVIDER, key, None), as_of)

    def ask(self, ctx: base.RunContext, cik: str, ticker: str, key, as_of: date) -> Path | None:
        """One ``EARNINGS`` request for ``ticker`` with ``key`` (an ``av_keys.Key``: its counter, its exit IP)."""
        from . import av_keys
        url = f"{transcripts.base_url()}/query"
        r = common.get(ctx, key.counter, url, keyed=True, spacing=transcripts.av_pacer(ctx, key.counter),
                       http=av_keys.client(ctx, key),
                       params={"function": FUNCTION, "symbol": ticker, "apikey": key.value})
        if r is None:
            return None
        retried_issues.tried(ctx, ticker)
        try:
            quarters = parse(r.text)
        except base.CapReached:
            raise                                 # this key's day is over: the caller drops it
        except base.SourceError as exc:
            retried_issues.issue(ctx, "source", ticker, str(exc))
            return None
        raw = raw_path(ticker, as_of)
        base.write_raw_json(common.meta_path(raw), {"ticker": ticker, "cik": cik, "as_of": as_of.isoformat(),
                                                   "fetched_at": time.time(), "run_id": ctx.run_id, "url": url,
                                                   "quarters": len(quarters)})
        return base.write_raw(raw, r.content)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for ticker in sorted({raw.parent.name for raw in raws}):
            newest = _newest(ticker)
            raw = raw_path(ticker, newest)
            meta = base.read_raw_json(common.meta_path(raw))
            stamps = {"cik": common.norm_cik(meta["cik"]), "ticker": ticker, "source": NAME,
                      "source_as_of": date.fromisoformat(meta["as_of"]), "fetched_at": float(meta["fetched_at"]),
                      "run_id": meta["run_id"]}
            text = base.read_raw(raw).decode("utf-8", "replace")
            rows = [{**q, **stamps} for q in parse(text)]
            cal = fiscal(text)
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY period_end",
                                              common.parquet_dir(NAME) / f"ticker={ticker}" / "part-0.parquet"))
                if cal is not None:
                    base.rows_table(con, "cal", FISCAL_SCHEMA,
                                    [{**cal, **{k: stamps[k] for k in ("cik", "ticker", "source_as_of",
                                                                       "fetched_at", "run_id")}}])
                    out.append(base.write_parquet(con, "SELECT * FROM cal", common.parquet_dir(FISCAL) /
                                                  f"ticker={ticker}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "ticker=*/part-0.parquet",
                          select="SELECT * FROM {src} QUALIFY row_number() OVER (PARTITION BY cik, period_end "
                                 "ORDER BY source_as_of DESC, fetched_at DESC) = 1")
        common.stage_glob(con, FISCAL_STAGING, FISCAL_SCHEMA, common.parquet_dir(FISCAL), "ticker=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        on = ctx.as_of or self.default_as_of()
        names = con.execute(f"SELECT count(DISTINCT cik) FROM {STAGING}").fetchone()[0]
        ctx.notes.append(f"{names} companies have an Alpha Vantage earnings answer")
        return {"dataset": NAME, "result": "changed" if names else "unchanged", "source_as_of": on.isoformat(),
                "rows": common.count(con, STAGING)}


DATASET = AlphaVantageEarnings()
