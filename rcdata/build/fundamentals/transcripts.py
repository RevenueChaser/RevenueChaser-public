"""``alphavantage/earnings_transcripts``: the words spoken on each company's last reported earnings call.

``GET <RC_ALPHAVANTAGE_BASE>/query?function=EARNINGS_CALL_TRANSCRIPT&symbol=<t>&quarter=<YYYYQn>&apikey=...``
answers JSON: top-level ``symbol``, ``quarter`` and ``transcript``, a list of turns each with exactly ``speaker``,
``title``, ``content`` and ``sentiment``. Measured on the live key 21 Nov 2026 (#1214): 48 turns and ~48 KB of text
for one call, titles ``Analyst``, ``CEO``, ``CFO``, ``Operator`` and ``Vice President of Investor Relations``, and
**the free tier serves it** (no ``Note`` / ``Information`` / ``Error Message`` key on an answer that carries a call).

**The quarter is the company's fiscal quarter, not a calendar one** (measured 21 Nov 2026: ``MSFT`` ``2025Q1``
answers the call whose prepared remarks open "we are off to a solid start to our fiscal year" and report $65.6bn of
revenue -- Microsoft's fiscal Q1, the quarter that ended in September). So the label cannot be derived from a date
alone: it comes from ``earnings_report_history.fiscal_year`` and ``.fiscal_quarter``, which carry Compustat's
``fyearq`` and ``fqtr`` for the quarters Compustat dates. **Alpha Vantage names the fiscal year by the calendar year
it ends in; Compustat's ``fyearq`` is one lower when the fiscal year ends January-May** (#1870, measured 7 Dec 2026:
NVDA ``2027Q3`` is "the third quarter of fiscal 2027", the Nov 2026 call; 20 of the first 56 stored calls were a year
old because ``fyearq`` was asked as is). So ``av_label`` adds one year for those companies. A quarter with no
Compustat label is labelled from the company's own fiscal year end, read off one of its labelled quarters; a company
with none is **not asked about** -- its transcript would need a guessed label -- and R8 abstains for it.

**One request per (ticker, fiscal quarter), and a raw file is the resume marker.** A past quarter's call does not
change, so a quarter already on disk is never fetched again; the free tier's 25 requests a day
(``caps.DAY_CAPS``) therefore buy ~22 *new* transcripts a day beside the spine's own three, and coverage climbs
day by day instead of costing anything per run. The run stops cleanly at the cap (``base.CapReached`` from
``ctx.check_cap``) and the names it did not reach are the next day's work. That shape is the owner's decision of
21 Nov 2026 (the free tier, not a paid plan).

``Information`` is **a refusal, not an empty call.** The same measurement asked ``NVDA`` ``2025Q4`` and got
``{"Information": ...}`` with no ``transcript``: that is the provider declining (a limit, or an endpoint it will
not serve), and treating it as "this company has no transcript" would write a false absence and never retry. So
``parse`` raises ``SourceError`` for it and no raw file is kept.

Raw: ``raw/alphavantage/earnings_transcripts/<ticker>/<quarter>.json.gz`` with a ``.meta.json`` (the URL without
its query -- the key travels in the query string and is never logged or stored). Parquet:
``parquet/alphavantage/earnings_transcripts/ticker=<t>/quarter=<q>/part-0.parquet``, one row per turn. Staging:
``stg_av_transcript``; ``fundamentals/tables`` builds ``earnings_transcript`` from it.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar, credentials
from ....core.identity.sources import norm_ticker
from ... import retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, av_keys, common

NAME = "alphavantage/earnings_transcripts"
PROVIDER = "alphavantage"
KEY = "alphavantage"
STAGING = "stg_av_transcript"
FUNCTION = "EARNINGS_CALL_TRANSCRIPT"
#: The provider's own refusal keys. An answer carrying one is a refusal, never a call with no turns.
REFUSALS = ("Note", "Information", "Error Message")
#: A turn's own fields, in the order the provider sends them.
TURN_FIELDS = ("speaker", "title", "content", "sentiment")
#: One call every 2 s. Alpha Vantage's own refusal text (read 7 Dec 2026, #1323): "Please consider spreading out
#: your free API requests more sparingly (1 request per second) ... raise the per-second burst limit". A window of
#: 5 a minute (#1807) still let 5 calls go in the same second, so a run kept 5 of 24; the burst limit is per second.
#: Alpha Vantage publishes no window on its limits page, so this stays here and not in ``caps``.
AV_PACE = (1, 2.0)
SCHEMA = [("ticker", "TEXT"), ("quarter", "TEXT"), ("seq", "INTEGER"), ("speaker", "TEXT"), ("title", "TEXT"),
          ("content", "TEXT"), ("provider_sentiment", "DOUBLE"), ("source_as_of", "DATE"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def base_url() -> str:
    return (os.getenv("RC_ALPHAVANTAGE_BASE") or "https://www.alphavantage.co").rstrip("/")


def av_pacer(ctx: base.RunContext, counter: str = PROVIDER) -> base.Pacer:
    """The run's Alpha Vantage pacer (``AV_PACE``) of one key (``av_keys``), shared by every dataset of the run."""
    key = f"_pacer_{counter}_measured"
    if key not in ctx.pending:
        ctx.pending[key] = base.Pacer(*AV_PACE, clock=ctx.clock, sleep=ctx.sleep)
    return ctx.pending[key]


def quarter_label(fiscal_year, fiscal_quarter) -> str | None:
    """``YYYYQn`` for a fiscal year and quarter, or ``None`` when either is missing or out of range."""
    try:
        year, quarter = int(fiscal_year), int(fiscal_quarter)
    except (TypeError, ValueError):
        return None
    return f"{year}Q{quarter}" if 1900 <= year <= 2200 and 1 <= quarter <= 4 else None


def _month(period_end: date) -> date:
    """A 52/53-week quarter that ends in a month's first week belongs to the month before (Compustat's rule)."""
    return period_end - timedelta(days=7) if period_end.day <= 7 else period_end


def fiscal_year_end_month(period_end: date, fiscal_quarter) -> int | None:
    """The calendar month the company's fiscal year ends in, read off one labelled quarter."""
    try:
        q = int(fiscal_quarter)
    except (TypeError, ValueError):
        return None
    if not 1 <= q <= 4 or not isinstance(period_end, date):
        return None
    return (_month(period_end).month - 1 + 3 * (4 - q)) % 12 + 1


def av_label(fiscal_year, fiscal_quarter, period_end) -> str | None:
    """Alpha Vantage's ``YYYYQn`` for a Compustat (``fyearq``, ``fqtr``) quarter: the year plus one when the fiscal
    year ends January-May (#1870); ``None`` when the pair or the period end is missing."""
    label, end = quarter_label(fiscal_year, fiscal_quarter), fiscal_year_end_month(period_end, fiscal_quarter)
    if label is None or end is None:
        return None
    return quarter_label(int(fiscal_year) + (1 if end <= 5 else 0), fiscal_quarter)


def derived_label(period_end: date, end_month: int) -> str | None:
    """Alpha Vantage's label for a quarter Compustat has not labelled, from the company's fiscal year end month."""
    if not isinstance(period_end, date) or not 1 <= int(end_month or 0) <= 12:
        return None
    d = _month(period_end)
    after = (d.month - end_month) % 12 or 12                     # months from the fiscal year's start to this end
    return quarter_label(d.year + (1 if d.month > end_month else 0), (after - 1) // 3 + 1)


#: "third quarter of fiscal 2027", "second quarter 2026", "fiscal year 2025 fourth quarter": what a call says it is.
SPOKEN = re.compile(r"\b(first|second|third|fourth)[- ]quarter(?:\s+of)?(?:\s+fiscal)?(?:\s+year)?\s+(20\d\d)\b"
                    r"|\bfiscal(?:\s+year)?\s+(20\d\d)\s+(first|second|third|fourth)[- ]quarter\b", re.I)
ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def spoken_label(turns: list[dict], first: int = 4) -> str | None:
    """The ``YYYYQn`` a call names for itself in its first turns, or None when it names none."""
    for t in turns[:first]:
        m = SPOKEN.search(str(t.get("content") or ""))
        if m:
            word, year = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
            return quarter_label(year, ORDINAL[word.lower()])
    return None


def raw_path(ticker: str, quarter: str) -> Path:
    return common.raw_dir(NAME) / str(ticker) / f"{quarter}.json.gz"


def held(ticker: str, quarter: str) -> bool:
    """Whether this (ticker, quarter) is already on disk. A past quarter's call never changes, so this is the
    resume marker: it is what keeps a backfill from spending the day's budget on the same names again."""
    return raw_path(ticker, quarter).exists()


def parse(text: str) -> list[dict]:
    """The call's turns, in the order spoken; ``SourceError`` for a refusal or an answer of another shape."""
    try:
        body = json.loads(text or "")
    except ValueError as exc:
        raise base.SourceError(f"{NAME}: the answer is not JSON") from exc
    if not isinstance(body, dict):
        raise base.SourceError(f"{NAME}: the answer is not an object")
    refused = [k for k in REFUSALS if k in body]
    if refused:
        # Named from our own list, never echoed from the answer: it could repeat the request, and the key is in it.
        raise base.SourceError(f"{NAME}: the provider refused ({', '.join(refused)})")
    turns = body.get("transcript")
    if not isinstance(turns, list):
        raise base.SourceError(f"{NAME}: no transcript list in the answer")
    out = []
    for seq, turn in enumerate(turns):
        if not isinstance(turn, dict):
            continue
        out.append({"seq": seq,
                    "speaker": (str(turn.get("speaker") or "").strip() or None),
                    "title": (str(turn.get("title") or "").strip() or None),
                    "content": (str(turn.get("content") or "").strip() or None),
                    "provider_sentiment": _num(turn.get("sentiment"))})
    return out


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def wanted(rows: list[dict], tickers: dict[str, list[str]]) -> list[tuple[str, str]]:
    """``[(ticker, Alpha Vantage quarter label)]``: the last reported quarter of each company we hold a ticker for.

    ``rows`` are ``earnings_report_history`` rows (keyed by CIK, which is why ``tickers`` -- the universe's
    ``{cik: [ticker]}`` -- is passed in; the table carries no ticker and the provider asks by symbol). The newest
    ``period_end`` of a company wins. Its label is Compustat's pair moved to Alpha Vantage's year (``av_label``), or,
    for a quarter Compustat has not labelled yet, derived from the company's fiscal year end month read off any of
    its labelled quarters (``derived_label``). A company with no labelled quarter at all is left out, and R8 abstains.
    """
    end_month: dict[str, int] = {}
    for r in rows:
        cik = common.norm_cik(r.get("cik"))
        m = fiscal_year_end_month(r.get("period_end"), r.get("fiscal_quarter"))
        if cik and m and quarter_label(r.get("fiscal_year"), r.get("fiscal_quarter")):
            end_month.setdefault(cik, m)
    best: dict[str, tuple[date, str]] = {}
    for r in rows:
        cik = common.norm_cik(r.get("cik"))
        period_end = r.get("period_end")
        held_tickers = tickers.get(cik or "") or []
        if not cik or not held_tickers or not isinstance(period_end, date):
            continue
        label = av_label(r.get("fiscal_year"), r.get("fiscal_quarter"), period_end)
        if label is None and cik in end_month:
            label = derived_label(period_end, end_month[cik])
        ticker = norm_ticker(held_tickers[0])
        if label is None or not ticker:
            continue
        if ticker not in best or period_end > best[ticker][0]:
            best[ticker] = (period_end, label)
    return sorted((t, q) for t, (_, q) in best.items())


def by_next_report(pairs: list[tuple[str, str]], events: list[dict]) -> list[tuple[str, str]]:
    """``pairs`` ordered by each ticker's next report day, soonest first; a ticker with no coming report on the
    calendar goes after them, alphabetically (avo, 7 Dec 2026 00:30 Amsterdam: "earnings takvimi önümüzdekilere bakalım, en kısa
    zamandan en uzuna"). The day cap buys ~22 calls a day, so the order is which companies R8 can read first."""
    nxt: dict[str, date] = {}
    for e in events:
        t, day = norm_ticker(e.get("ticker") or ""), e.get("report_date")
        if t and isinstance(day, date) and (t not in nxt or day < nxt[t]):
            nxt[t] = day
    return sorted(pairs, key=lambda p: (p[0] not in nxt, nxt.get(p[0], date.max), p))


#: How far ahead the calendar is read for the order. Alpha Vantage's calendar covers three months.
CALENDAR_DAYS = 120


#: How far back a reported quarter may be and still be the one R8 reads. A company reports every quarter, so a
#: newest labelled quarter older than this means the label source is behind, not that the call is the current one.
HISTORY_DAYS = 400

#: The kinds a later run that asks the same ``"<ticker> <quarter>"`` again closes (#1423 G-13): a refusal (the day
#: cap's ``Note``, a premium ``Information``) is asked again while the quarter is due.
RETRIED_KINDS = ("source",)


class EarningsTranscripts:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    cap_providers = av_keys.COUNTERS     # skipped whole only when every key's day is spent (``base.cap_problem``)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_transcript",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True
    honours_scope = True              # a request's ``names``: those tickers' missing quarters only (``_due``)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _due(self, ctx: base.RunContext, as_of: date) -> list[tuple[str, str]]:
        from ... import read                  # the live serving copy, as ``common.universe`` reads it
        rows = read.earnings_report_history(start=as_of - timedelta(days=HISTORY_DAYS), end=as_of)
        pairs = wanted(rows, common.tickers_by_cik(common.universe()))
        if not pairs:
            ctx.notes.append("no labelled reported quarter yet (no fundamentals file, or no Compustat dates)")
        if ctx.scope and ctx.scope.names:
            # A request that names tickers means those tickers (#265), which is what makes a one-name fill
            # possible on a provider whose day cap is this small. Tiers alone narrow nothing here: the universe
            # is already avo's own stock list, else Tier A (``common.universe``).
            asked = set(ctx.scope.names)
            pairs = [(t, q) for t, q in pairs if t in asked]
            if not pairs:
                ctx.notes.append(f"no reported quarter for {ctx.scope.text()}")
        events = read.earnings_events(start=as_of, end=as_of + timedelta(days=CALENDAR_DAYS))
        return by_next_report([(t, q) for t, q in pairs if not held(t, q)], events)

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        due = self._due(ctx, as_of)
        if not due:
            return []
        if not credentials.key_for(KEY):
            ctx.issue("missing_key", KEY, credentials.missing_message(KEY))
            ctx.notes.append("no ALPHAVANTAGE_API_KEY: nothing asked")
            return []
        keys = av_keys.pool(ctx)
        out: list[Path] = []
        asked, turn = 0, 0
        try:
            for ticker, quarter in due:
                raw = None
                while keys:
                    k = keys[turn % len(keys)]
                    try:
                        ctx.check_cap(k.counter)     # before the request, so no key's cap is ever overspent
                        raw = self._read_one(ctx, ticker, quarter, k, as_of)
                    except base.CapReached:
                        keys.remove(k)               # this key's day is spent; the others go on
                        continue
                    except base.SourceError:
                        if k.proxy is None:
                            raise
                        # Its VPN container stopped answering: the key is out for this run, never sent another way.
                        ctx.notes.append(f"{k.counter}: no answer through {k.proxy}, the key is not used again today")
                        keys.remove(k)
                        continue
                    turn += 1
                    break
                if not keys:
                    # Every key's budget is spent. What is left is the next day's work and not a failure, so the
                    # run ends cleanly and says how much is left.
                    ctx.notes.append(f"day cap reached: {len(due) - asked} transcript(s) left for the next run")
                    break
                asked += 1
                if raw is not None:
                    out.append(raw)
        finally:
            av_keys.close(ctx)
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.notes.append(f"{len(out)} new transcript(s) of {len(due)} missing")
        return out

    def _read_one(self, ctx: base.RunContext, ticker: str, quarter: str, key: av_keys.Key,
                  as_of: date) -> Path | None:
        url = f"{base_url()}/query"
        r = common.get(ctx, key.counter, url, keyed=True, spacing=av_pacer(ctx, key.counter),
                       http=av_keys.client(ctx, key),
                       params={"function": FUNCTION, "symbol": ticker, "quarter": quarter, "apikey": key.value})
        if r is None:                            # no ``missing`` status is passed, so this cannot happen today
            return None
        retried_issues.tried(ctx, f"{ticker} {quarter}")
        try:
            turns = parse(r.text)                 # refuse a provider refusal before it is kept as an empty call
        except base.SourceError as exc:
            retried_issues.issue(ctx, "source", f"{ticker} {quarter}", str(exc))
            return None
        if not turns:
            # A real answer with no turns: the call is not published. Nothing is kept, so a later run asks again.
            ctx.notes.append(f"{ticker} {quarter}: no turns in the answer")
            return None
        # What the call says it is, kept beside the file for the serve-time date check (#1872). Not compared here:
        # measured over 113 calls on 7 Dec 2026, retailers name a fiscal year by the year it starts (OLLI's Aug 2025
        # call is "second quarter of fiscal 2025", Alpha Vantage's 2026Q2) and an opening that compares with last
        # year names the other quarter, so a plain mismatch flagged 11 of 94 right calls.
        spoken = spoken_label(turns)
        raw = raw_path(ticker, quarter)
        base.write_raw_json(common.meta_path(raw), {"ticker": ticker, "quarter": quarter, "spoken": spoken,
                                                   "as_of": as_of.isoformat(), "fetched_at": time.time(),
                                                   "run_id": ctx.run_id, "url": url, "turns": len(turns)})
        return base.write_raw(raw, r.content)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The provider serves one quarter per request, so a backfill is the same bounded pass as a run.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(common.meta_path(raw))
            ticker, quarter = str(meta["ticker"]), str(meta["quarter"])
            stamps = {"ticker": ticker, "quarter": quarter,
                      "source_as_of": date.fromisoformat(meta["as_of"]),
                      "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            rows = [{**t, **stamps} for t in parse(base.read_raw(raw).decode("utf-8", "replace"))]
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY seq",
                                              common.parquet_dir(NAME) / f"ticker={ticker}" /
                                              f"quarter={quarter}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Keyed by ticker and quarter, not by company: the staging is reloaded whole, as the calendar's is."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "ticker=*/quarter=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        names = con.execute(f"SELECT count(DISTINCT ticker) FROM {STAGING}").fetchone()[0]
        quarters = con.execute(f"SELECT count(DISTINCT quarter) FROM {STAGING}").fetchone()[0]
        calls = con.execute(f"SELECT count(*) FROM (SELECT DISTINCT ticker, quarter FROM {STAGING})").fetchone()[0]
        on = ctx.as_of or self.default_as_of()
        universe = len(common.tickers_by_cik(common.universe()))
        ctx.notes.append(f"{names} of {universe} companies have a transcript ({calls} calls, {quarters} quarters)")
        # A backfill that is still climbing is the expected state, so coverage is a note, never a failed check.
        return {"dataset": NAME, "result": "changed" if calls else "unchanged",
                "source_as_of": on.isoformat(), "rows": common.count(con, STAGING)}


DATASET = EarningsTranscripts()
