"""The float: TradingView's ``float_shares_outstanding`` (``tradingview/float``) and Yahoo's ``floatShares``
(``yfinance/float``, the check).

**``yfinance/float``** asks Yahoo (the ``yfinance`` library, one ``Ticker.get_info`` per name) for every Tier A
name a run, with no pause and no window of ours between two names (avo 23 Nov 2026, #1473): the names never asked
first (by ticker), then the longest ago, so a run cut short goes on where the last one stopped. Yahoo publishes no
rate limit, so a 401 or a 429 (its refusal) is the only pace there is: the same name is asked again after the
keyless ladder's wait (``_lookup_waiting``, ``base.HTTP_ATTEMPTS``), and only a refusal that outlasts the ladder
stops the run's lookups, naming in the run's note how many names it had asked. What was read is kept -- the
partial batch too, whatever ends the run (a ``Paused`` from the fetch switch leaves through ``check_cap``) -- and
the next run goes on from there. ``yfinance`` (1.7.0, measured 28 Oct 2026) raises nothing for a refusal: it logs
the 401 or 429 on its ``yfinance`` logger and answers an empty info, so ``_lookup`` listens to that logger and raises
the refusal it logged when the answer is empty; an empty answer with no refusal logged is that name's error row
(``EMPTY_ANSWER``). Raw: ``raw/yfinance/float/<as_of>/batch-<n>.json.gz``, ``BATCH`` names a file;
a name a file of the day holds is not asked again that day. Parquet: ``parquet/yfinance/float/date=<as_of>/
part-0.parquet`` keyed on the ticker. ``_lookup`` is the one function that talks to Yahoo (the tests replace it).

**``tradingview/float``** asks TradingView's public stock scanner (``TV_URL``, no key) once a run for every US listing
and keeps the asked names (``asked``): the main float. It replaced Unusual Whales' ``total_float`` (#1473, avo 23 Nov
2026). A ticker on two venues keeps the row that is not OTC. Raw: ``raw/tradingview/float/<as_of>.json.gz``. Parquet:
``parquet/tradingview/float/date=<as_of>/part-0.parquet`` keyed on the ticker. A second request brings the EPS estimate
of the quarter a company reports next (#3290), once the float is stored: ``raw/tradingview/estimates/<as_of>.json.gz`` and
``parquet/tradingview/estimates/date=<as_of>/part-0.parquet``. No build reads it, the source test (``app/source_test``) holds
Alpha Vantage's and Yahoo's one feed against it. Whatever goes wrong with it is a note: it never fails the float's run.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from . import KIND, scope, sec_ticker, stage

YAHOO = "yfinance/float"
TV = "tradingview/float"
TV_URL = "https://scanner.tradingview.com/america/scan"
TV_COLUMNS = ("name", "float_shares_outstanding", "total_shares_outstanding", "exchange", "type")
TV_ESTIMATE_COLUMNS = ("earnings_per_share_forecast_next_fq", "earnings_release_next_date", "fiscal_period_end_fq", "fundamental_currency_code")
TV_RANGE = 25_000                 # every US listing in one answer (20,390 rows on 23 Nov 2026)
BATCH = 50
FIELDS = ("floatShares", "sharesOutstanding", "impliedSharesOutstanding", "quoteType", "currency", "exchange")
STOP = re.compile(r"\b(401|429)\b|rate.?limit|too many requests|unauthori[sz]ed|invalid crumb", re.I)
EMPTY_ANSWER = "empty answer: Yahoo returned none of the fields"
YAHOO_SCHEMA = [("ticker", "TEXT"), ("cik", "TEXT"), ("security_id", "TEXT"), ("float_shares", "DOUBLE"),
                ("shares_outstanding", "DOUBLE"), ("implied_shares", "DOUBLE"), ("quote_type", "TEXT"),
                ("currency", "TEXT"), ("error", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
                ("run_id", "TEXT")]
TV_SCHEMA = [("ticker", "TEXT"), ("cik", "TEXT"), ("security_id", "TEXT"), ("tv_symbol", "TEXT"),
             ("float_shares", "DOUBLE"), ("total_shares", "DOUBLE"), ("exchange", "TEXT"), ("type", "TEXT"),
             ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
# ``last_period_end``: the quarter reported last, so the estimate is of the one after it.
TV_ESTIMATE_SCHEMA = [("ticker", "TEXT"), ("cik", "TEXT"), ("eps_estimate", "DOUBLE"), ("currency", "TEXT"),
                      ("last_period_end", "DATE"), ("next_report_date", "DATE"), ("source_as_of", "DATE"),
                      ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


class _Logged(logging.Handler):
    """The ``yfinance`` logger's messages during one lookup."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


class YahooRefused(RuntimeError):
    """Yahoo refused a lookup (a 401 or 429 the library only logged)."""


def heard(ask):
    """``ask()``'s answer, and what the ``yfinance`` logger said meanwhile when that was Yahoo refusing (a 401 or 429
    the library only logs), else None."""
    log, seen = logging.getLogger("yfinance"), _Logged()
    log.addHandler(seen)
    try:
        answer = ask()
    finally:
        log.removeHandler(seen)
    refused = [m for m in seen.messages if STOP.search(m) and "continuing without crumb" not in m]
    if not refused:
        return answer, None
    # The 300 characters that hold what ``STOP`` found: the caller's stop rule reads this text again (#2717).
    return answer, refused[-1][max(0, STOP.search(refused[-1]).start() - 200):][:300]


def _lookup(ticker: str) -> dict:
    """Yahoo's fields of ``FIELDS`` for one ticker (the SEC file's form, which is Yahoo's: ``BRK-B``). An empty
    answer after a logged 401 or 429 raises ``YahooRefused`` with the logged text (the run's stop rule reads it)."""
    import yfinance as yf
    info, refused = heard(lambda: yf.Ticker(ticker).get_info() or {})
    out = {k: info.get(k) for k in FIELDS}
    if refused and all(v is None for v in out.values()):
        raise YahooRefused(refused)
    return out


def _refused(text: str) -> bool:
    """Whether a failed lookup's text is Yahoo refusing rather than one name's own error."""
    return bool(STOP.search(text)) or "YFRateLimitError" in text


def _lookup_waiting(ctx: base.RunContext, ticker: str, lookup=None):
    """:func:`_lookup` (or ``lookup``, as ``yfinance/bars`` has its own), asking the same name again after the keyless
    ladder's wait while Yahoo refuses (``base.HTTP_ATTEMPTS``, ``base.HTTP_BACKOFF_S``: no pace of our own
    invented here).

    Yahoo publishes no rate limit, so its refusal is the only pace there is, and a transient one must not end the
    day's run (avo, 26 Nov 2026: "gercek rate limit ne ise onu uygula"). The waits happen **only** after a refusal:
    between two ordinary names there is still no pause of ours (avo, 23 Nov 2026, #1473).
    """
    for attempt in range(1, base.HTTP_ATTEMPTS + 1):
        ctx.count("yfinance", calls=1)
        try:
            return (lookup or _lookup)(ticker)
        except Exception as e:  # noqa: BLE001 - the caller decides what one name's failure means
            if attempt == base.HTTP_ATTEMPTS or not _refused(f"{type(e).__name__}: {e}"):
                raise
            ctx.count("yfinance", failures=1, http_429=1)
            ctx.sleep(base.HTTP_BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("unreachable: the last attempt either returns or raises")


def _num(value) -> float | None:
    """``value`` as a finite float, else None: Yahoo answers NaN for a missing price (review N5)."""
    try:
        f = float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return f if f is not None and math.isfinite(f) else None


def _tier_a() -> list[dict]:
    return [n for n in scope() if n.get("tier") == "A"]


def _nothing_to_ask(ctx: base.RunContext) -> base.SourceError:
    """Why a float run has no name to ask: the request's scope, or a spine that was never built.

    A scope the Tier A rule answers nothing for is the request's own doing and a ``skipped`` row (review F4 of
    #294); no spine at all is a broken build and stays a failure.
    """
    if ctx.scope:
        return base.NothingInScope(f"no Tier A name in {ctx.scope.text()}: a fund has no float (#265)")
    return base.SourceError("nothing to ask: no Tier A name (spine.duckdb not built?)")


def asked(want=None) -> list[dict]:
    """The names one float run asks: the scope's Tier A names, because a fund (Tier B) has no float (#265). An
    explicit name list in the request is taken as it is: a person asking for one name means that name."""
    names = scope(want=want)
    if want is not None and want.names:
        return names
    return [n for n in names if n.get("tier") == "A"]


def _partitions(*parts: str) -> list[Path]:
    return [f for _, f in stage.partitions(base.parquet_root().joinpath(*parts), "date")]


class YahooFloat:
    name = YAHOO
    kind = KIND
    providers = ("yfinance",)
    tables = ("shares_class",)
    feeds = ("market_cap_daily",)                  # a class count times the close is the cap
    cadence = "daily"
    starts_by_hand = True
    honours_scope = True              # the request's names, else the scope's Tier A (``asked``)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def raw_dir(self, as_of: date) -> Path:
        return base.raw_root() / "yfinance" / "float" / as_of.isoformat()

    def _order(self, names: list[dict]) -> list[dict]:
        """Never asked first (by ticker), then the longest ago."""
        parts = _partitions("yfinance", "float")
        last: dict[str, float] = {}
        if parts:
            con = base.scratch_con()
            try:
                last = dict(con.execute("SELECT ticker, max(fetched_at) FROM read_parquet(["
                                        + ", ".join(base.sql_path(p) for p in parts) + "]) GROUP BY ticker").fetchall())
            finally:
                con.close()
        return sorted(names, key=lambda n: (n["ticker"] in last, last.get(n["ticker"], 0.0), n["ticker"]))

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        names = asked(ctx.scope)
        if not names:
            raise _nothing_to_ask(ctx)
        folder = self.raw_dir(as_of)
        have = sorted(folder.glob("batch-*.json.gz")) if folder.is_dir() else []
        done = {t for p in have for t in base.read_raw_json(p)["rows"]}
        todo = [n for n in self._order(names) if n["ticker"] not in done]
        out, batch, seq = list(have), {}, len(have)

        def flush():
            nonlocal batch, seq
            if batch:
                out.append(base.write_raw_json(folder / f"batch-{seq:04d}.json.gz", {
                    "as_of": as_of.isoformat(), "rows": batch, "fetched_at": calendar._now().timestamp(),
                    "run_id": ctx.run_id}))
                seq, batch = seq + 1, {}
        asked_names = 0
        try:
            for n in todo:
                ctx.check_cap("yfinance")
                entry = {"cik": n.get("cik"), "security_id": n["security_id"]}
                try:
                    entry.update(_lookup_waiting(ctx, n["ticker"]))
                    if all(entry.get(k) is None for k in FIELDS):
                        ctx.count("yfinance", failures=1)
                        entry["error"] = EMPTY_ANSWER
                except Exception as e:  # noqa: BLE001 - one name's failure is that name's row, a refusal stops the run
                    text = f"{type(e).__name__}: {e}"
                    if _refused(text):
                        ctx.count("yfinance", failures=1, http_429=int("429" in text or "rate" in text.lower()))
                        ctx.notes.append(f"yfinance stopped at {n['ticker']} after {asked_names} names asked "
                                         f"this run: {text[:120]}")
                        break
                    ctx.count("yfinance", failures=1)
                    entry["error"] = text[:200]
                batch[n["ticker"]] = entry
                asked_names += 1
                if len(batch) >= BATCH:
                    flush()
        finally:
            # ``check_cap`` leaves through ``Paused`` (the fetch switch, a paused schedule) before the loop ends, and
            # the names asked since the last batch file went with it: a day then read as a round quota of whole
            # batches, which is what sent us looking for a Yahoo limit that is not published (avo, 26 Nov 2026).
            flush()
        return out

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        days: dict[str, list[dict]] = {}
        for raw in raws:
            p = base.read_raw_json(raw)
            for ticker, e in p["rows"].items():
                days.setdefault(p["as_of"], []).append({
                    "ticker": ticker, "cik": e.get("cik"), "security_id": e.get("security_id"),
                    "float_shares": _num(e.get("floatShares")), "shares_outstanding": _num(e.get("sharesOutstanding")),
                    "implied_shares": _num(e.get("impliedSharesOutstanding")), "quote_type": e.get("quoteType"),
                    "currency": e.get("currency"), "error": e.get("error"), "source_as_of": date.fromisoformat(
                        p["as_of"]), "fetched_at": p["fetched_at"], "run_id": p["run_id"]})
        return [base.upsert_partition(rows, YAHOO_SCHEMA, ["ticker"], base.parquet_root() / "yfinance" / "float"
                                      / f"date={d}" / "part-0.parquet") for d, rows in sorted(days.items())]

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        stage.create(con, "stg_yahoo_float", YAHOO_SCHEMA, _partitions("yfinance", "float"))
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        return _float_check(ctx, con, YAHOO, "stg_yahoo_float", "float_shares", self.default_as_of())


def _utc_day(stamp) -> date | None:
    """The day of TradingView's epoch seconds, which are UTC."""
    try:
        return datetime.fromtimestamp(stamp, timezone.utc).date() if stamp else None
    except (TypeError, ValueError, OverflowError, OSError):     # a check's column must not fail the float's run
        return None


class TradingViewFloat:
    name = TV
    kind = KIND
    providers = ("tradingview",)
    tables = ("shares_class",)
    feeds = ("market_cap_daily",)                  # a class count times the close is the cap
    cadence = "daily"
    starts_by_hand = True
    honours_scope = True              # the request's names, else the scope's Tier A (``asked``)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def raw_path(self, as_of: date, scope=None) -> Path:
        """The day's raw file, and a file of its own for a scoped ask.

        One file a day was the resume marker, and ``fetch`` returned it before looking at the scope: a
        ``names=["KO"]`` press wrote a one-row file and the day's later full run was handed that same file back, so
        the day ended with a float for one name (review F3 of #294). A scoped ask keys its own file, and both type
        into the same day's partition by upsert, so a narrow run and a later full run compose.
        """
        stem = as_of.isoformat()
        if scope:
            # Every part of the ask, groups included: without them ``include=["watchlist"]`` and
            # ``include=["cover_classes"]`` shared one file on the same day and the first one run was handed back
            # to the other (review D1 of #294).
            key = "\n".join([*scope.tiers, "|", *scope.names, "|", *scope.include])
            stem += "-" + hashlib.sha1(key.encode()).hexdigest()[:8]
        return base.raw_root() / "tradingview" / "float" / f"{stem}.json.gz"

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        path = self.raw_path(as_of, ctx.scope)
        body = {"markets": ["america"], "symbols": {"query": {"types": []}, "tickers": []},
                "options": {"lang": "en"}, "columns": list(TV_COLUMNS), "range": [0, TV_RANGE]}
        if path.exists():
            # The float is asked once a day; estimates that failed are asked again the same day, not later: the answer is
            # today's, whatever day is asked for (#3512).
            if as_of == calendar.today_ny() and not self._estimates_path(path.name).exists():
                self._estimates(ctx, body, as_of, path.name, base.read_raw_json(path)["rows"])
            return [path]
        names = {n["ticker"]: {"cik": n.get("cik"), "security_id": n["security_id"]} for n in asked(ctx.scope)}
        if not names:
            raise _nothing_to_ask(ctx)
        answer = base.http_post(ctx, "tradingview", TV_URL, json=body).json()
        rows = {}
        for item in answer.get("data") or []:
            d = dict(zip(TV_COLUMNS, item.get("d") or []))
            t = sec_ticker(d.get("name") or "")
            if t not in names or (t in rows and d.get("exchange") == "OTC"):
                continue
            rows[t] = {**names[t], "tv_symbol": item.get("s"), "float_shares": d.get("float_shares_outstanding"),
                       "total_shares": d.get("total_shares_outstanding"), "exchange": d.get("exchange"),
                       "type": d.get("type")}
        if not rows:
            raise base.SourceError(f"tradingview scan answered none of the {len(names)} names asked")
        raw = base.write_raw_json(path, {"as_of": as_of.isoformat(), "rows": rows, "status": "ok",
                                         "fetched_at": calendar._now().timestamp(), "run_id": ctx.run_id})
        self.to_parquet_all(ctx, [raw])            # the float stands, raw and typed, before the check's numbers are asked:
        self._estimates(ctx, body, as_of, path.name, rows)      # a pause or a kill in there costs the estimates alone
        if as_of == calendar.today_ny() and not self._estimates_path(path.name).exists():
            ctx.next_check_due = as_of.isoformat()              # the next pass asks them once more (#3512), then a press by hand
        return [raw]

    @staticmethod
    def _estimates_path(file: str) -> Path:
        return base.raw_root() / "tradingview" / "estimates" / file

    def _estimates(self, ctx: base.RunContext, body: dict, as_of: date, file: str, floats: dict[str, dict]) -> None:
        """The next quarter's EPS estimate of the listings in ``floats``, asked, kept and typed on its own; a failure is a note."""
        try:
            symbols = {e["tv_symbol"]: t for t, e in floats.items()}
            answer = base.http_post(ctx, "tradingview", TV_URL, json={**body, "columns": list(TV_ESTIMATE_COLUMNS)}).json()
            kept = {t: dict(zip(TV_ESTIMATE_COLUMNS, item.get("d") or []))
                    for item in answer["data"] if (t := symbols.get(item.get("s"))) is not None}
            now = calendar._now().timestamp()
            base.write_raw_json(self._estimates_path(file),
                                {"as_of": as_of.isoformat(), "rows": kept, "fetched_at": now, "run_id": ctx.run_id})
            rows = []
            for t, d in sorted(kept.items()):
                eps, currency = _num(d.get("earnings_per_share_forecast_next_fq")), d.get("fundamental_currency_code")
                if eps is not None:
                    rows.append({"ticker": t, "cik": floats[t].get("cik"), "eps_estimate": eps, "currency": currency,
                                 "last_period_end": _utc_day(d.get("fiscal_period_end_fq")),
                                 "next_report_date": _utc_day(d.get("earnings_release_next_date")),
                                 "source_as_of": as_of, "fetched_at": now, "run_id": ctx.run_id})
            if rows:
                base.upsert_partition(rows, TV_ESTIMATE_SCHEMA, ["ticker"], base.parquet_root() / "tradingview" / "estimates"
                                      / f"date={as_of}" / "part-0.parquet")
        except Exception as exc:  # noqa: BLE001 - a check's numbers must not cost the boards their float
            ctx.notes.append(f"tradingview estimates of {as_of} not stored: {type(exc).__name__}")

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            p = base.read_raw_json(raw)
            rows = [{"ticker": t, "cik": e.get("cik"), "security_id": e.get("security_id"),
                     "tv_symbol": e.get("tv_symbol"),
                     "float_shares": _num(e.get("float_shares")), "total_shares": _num(e.get("total_shares")),
                     "exchange": e.get("exchange"), "type": e.get("type"),
                     "source_as_of": date.fromisoformat(p["as_of"]),
                     "fetched_at": p["fetched_at"], "run_id": p["run_id"]} for t, e in sorted(p["rows"].items())]
            out.append(base.upsert_partition(rows, TV_SCHEMA, ["ticker"], base.parquet_root() / "tradingview" / "float"
                                             / f"date={p['as_of']}" / "part-0.parquet"))
        return out

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        stage.create(con, "stg_tv_float", TV_SCHEMA, _partitions("tradingview", "float"))
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        return _float_check(ctx, con, TV, "stg_tv_float", "float_shares", self.default_as_of())


def _float_check(ctx, con, name: str, staging: str, column: str, default: date) -> dict:
    """The check row of a float source: its ``shares_class`` rows against the live file, and the share of Tier A
    with a value on any stored day (Yahoo asks a slice of the names a day)."""
    cols = ["security_id", "measure", "as_of", "value", "source"]
    added, removed = stage.compare_live(con, "shares_class", cols, f"source = '{name}'")
    tier_a = {n["ticker"] for n in _tier_a()}
    have = {r[0] for r in con.execute(f"SELECT DISTINCT ticker FROM {staging} WHERE {column} IS NOT NULL").fetchall()}
    as_of = ctx.as_of or default
    return {"dataset": name, "result": "changed" if added or removed else "unchanged",
            "source_as_of": as_of.isoformat(), "rows": stage.count(con, staging), "added": added, "removed": removed,
            "coverage": round(len(tier_a & have) / len(tier_a), 4) if tier_a else None}


YAHOO_FLOAT = YahooFloat()
TV_FLOAT = TradingViewFloat()
