"""Alpha Vantage ``EARNINGS_ESTIMATES``, every company of the universe three times a week for R1 (avo, 26 Dec 2026;
the first pass of 24-25 Dec 2026 asked each company once).

Not a dataset of its own: a lane of the ``earnings_transcripts`` run (``transcripts.fetch``), before its other work
and through the same keys.

**Rounds.** avo's times are Monday 00:15, Wednesday 22:00 and Saturday 23:00 Amsterdam. A key rests 24 hours after its
last call, so the calls of a round go out in the morning, from New York midnight on: a round starts on a New York
Monday, Thursday or Sunday (``ROUND_DAYS``). A company is due when it has no answer since the newest round day, so what
a round day leaves goes on the day after, until the next round starts (Sunday's round has one day). The companies that
report within ``SOON_DAYS`` first, then the watch lists, then the rest. A company whose last answer was empty waits
``EMPTY_DAYS``.

Kept per ticker: the whole answer as sent (``<ticker>/<day>.json.gz``) and its ``.meta.json`` with the fetch time, the
sha256 of the answer and its number of rows. A refusal is never kept as an answer: ``<ticker>/refused`` marks it and the
ticker is asked again a day later, ``<ticker>/unknown`` marks an ``Error Message`` (no such symbol there) and the ticker
is left alone. Parquet, one file per ask day with the day in every row (``SCHEMA``):
``parquet/alphavantage/earnings_estimates/day=<day>/part-0.parquet``.

Served (avo, 28 Dec 2026: "asil kaynak alpha vantage olsun"): ``estimate_latest`` holds these numbers for every company
they are usable for (``serve``), and Yahoo's (``estimates``) for the others.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import zlib
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import duckdb

from ....core.identity.sources import norm_ticker
from .. import base
from . import av_keys, common

FOLDER = "alphavantage/earnings_estimates"
FUNCTION = "EARNINGS_ESTIMATES"
#: This many refusals in a row stop the lane for 24 hours (``refused`` in the folder): the endpoint is refused, not one
#: ticker, and the rotation starts a run every two minutes.
REFUSED_IN_A_ROW = 10
#: The same stop for refused and unknown together: Alpha Vantage answers ``Error Message`` to a wrong function too, and
#: ``unknown`` is not asked again.
NO_ANSWER_IN_A_ROW = 30
#: The New York days a round starts on: Monday, Thursday, Sunday (``date.weekday``).
ROUND_DAYS = (0, 3, 6)
#: The first round. Before it, one answer per company is enough.
FIRST_ROUND = date(2026, 12, 28)
SOON_DAYS = 7
#: How long a company with an empty answer is left alone ("the empty ones once a month"; 493 on 25 Dec 2026).
EMPTY_DAYS = 30
#: The numbers of one row, as Alpha Vantage names them.
VALUES = (*(f"eps_estimate_{x}" for x in (
    "average", "high", "low", "analyst_count", "average_7_days_ago", "average_30_days_ago", "average_60_days_ago",
    "average_90_days_ago", "revision_up_trailing_7_days", "revision_down_trailing_7_days",
    "revision_up_trailing_30_days", "revision_down_trailing_30_days")),
    *(f"revenue_estimate_{x}" for x in ("average", "high", "low", "analyst_count")))
#: One row per company, ask day, period and horizon.
SCHEMA = [("ticker", "TEXT"), ("as_of", "DATE"), ("period_end", "DATE"), ("horizon", "TEXT"),
          *((v, "DOUBLE") for v in VALUES), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def newest_round(as_of: date) -> date:
    """The newest round day up to ``as_of``; Yahoo's estimates (``estimates``) keep the same rounds."""
    return next(d for n in range(7) if (d := as_of - timedelta(days=n)).weekday() in ROUND_DAYS)


#: ``serve``: how old an answer may be, in days (the need ``fundamentals.estimates`` reads no older one either).
MAX_AGE_DAYS = 14
#: Two period ends this close are one quarter (as Earnings Radar's quarter guard has it).
SAME_QUARTER_DAYS = 15
#: A period that ends at most this long after the newest reported one is that quarter itself: Alpha Vantage may name the
#: month's end where the 10-Q has the real one (a quarter to 9 May as 31 May), and no quarter is shorter than 11 weeks.
MONTH_END_DAYS = 30
#: The current quarter ends at most this long after the newest reported one. The answer lacks a quarter where the next one is
#: further off, or the company reports twice a year: Yahoo's then. (A quarter of 17 weeks has 119 days.)
NEXT_PERIOD_DAYS = 130
#: A quarter that ended longer ago than this is out, whatever the store holds of it (a yearly report's last day is 90
#: days after its end; ``tables.SEC_REPORT_DAYS`` has the same bound).
OUT_AFTER_DAYS = 120
#: The SEC forms that show a period as reported.
PERIODIC_FORMS = ("10-Q", "10-K", "20-F", "40-F")
STAGING = "stg_av_estimates"
#: ``estimate_latest``'s column for each of Alpha Vantage's numbers. It gives no estimate of a year ago and no growth.
SERVED = {"eps_estimate_average": ("eps_est_avg", "eps_trend_current"), "eps_estimate_high": ("eps_est_high",),
          "eps_estimate_low": ("eps_est_low",), "eps_estimate_analyst_count": ("eps_est_analysts",),
          "revenue_estimate_average": ("rev_est_avg",), "revenue_estimate_high": ("rev_est_high",),
          "revenue_estimate_low": ("rev_est_low",), "revenue_estimate_analyst_count": ("rev_est_analysts",),
          **{f"eps_estimate_average_{n}_days_ago": (f"eps_trend_{n}d",) for n in (7, 30, 60, 90)},
          **{f"eps_estimate_revision_{way}_trailing_{n}_days": (f"eps_rev_{way}_{n}d",)
             for way in ("up", "down") for n in (7, 30)}}


def stage(con: duckdb.DuckDBPyConnection) -> None:
    """``STAGING``: the answers of the last ``MAX_AGE_DAYS`` before the newest one, the running and coming periods only."""
    common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(FOLDER), "day=*/part-0.parquet", select=f"""
        SELECT * FROM {{src}} WHERE as_of >= (SELECT max(as_of) FROM {{src}}) - {MAX_AGE_DAYS}
        AND period_end >= as_of - 400""")


def serve(con: duckdb.DuckDBPyConnection, table: str, on: date) -> None:
    """``table``: the rows of ``estimate_latest`` that Alpha Vantage gives on day ``on``, in Yahoo's staging shape.

    **The source rule** (#3271). A company is here, with all its rows, when an answer of its newest day, at most
    ``MAX_AGE_DAYS`` old, is usable (of two share classes the first such one); every other company keeps Yahoo's rows.
    An older answer never stands in: after a report the newest one has moved on, and the one before it would serve the
    reported quarter. (An answer without any row leaves no day here, so the one before it still counts as the newest.)
    Usable: it has an EPS estimate, inside its own low and high (#2160), for the company's current quarter. The current
    quarter (``0q``) is the first one that ends more than ``MONTH_END_DAYS`` and at most ``NEXT_PERIOD_DAYS`` after the
    newest quarter the store shows as reported by ``on`` (a report day, a reported EPS or a periodic filing). It ended
    at most ``OUT_AFTER_DAYS`` before ``on``: an older one is out and the store lags. An 8-K with results (item 2.02)
    after its end leaves the company with Yahoo too, which names its quarter by itself: the quarter is out (also where
    the 8-K held only an early figure, or came late for the quarter before). The same where only Alpha Vantage's own
    report day, without an EPS, says that a newer quarter is out: it can be an expected day that passed (YCBD, 18 Dec
    2026). That day is read from Alpha Vantage's own answer: ``earnings_report_history`` keeps only the ones a filing
    shows (#3308), and a report of yesterday has none yet (#3409). A company without a reported quarter is not here.
    ``+1q`` is the next quarter of the answer, ``0y`` its first fiscal year that ends with the current quarter or later,
    ``+1y`` the next.

    It reads only stored rows (``STAGING``, ``av_earnings.STAGING``, ``fundamental_company``, ``earnings_report_history``,
    ``earnings_reported``, ``filing_item``) and ``on``, so the same rows always give the same source."""
    from . import av_earnings
    from .estimates import PERIOD_END, value_columns
    symbols = sorted({(norm_ticker(t), cik) for t, cik in con.execute(      # a set: two spellings are one ticker there
        "SELECT ticker, cik FROM fundamental_company WHERE ticker IS NOT NULL AND cik IS NOT NULL").fetchall()})
    con.execute("CREATE OR REPLACE TEMP TABLE _av_symbol (ticker TEXT, cik TEXT)")
    if symbols:
        con.executemany("INSERT INTO _av_symbol VALUES (?, ?)", symbols)
    column = {ours: f'"{theirs}"' for theirs, many in SERVED.items() for ours in many}
    values = ", ".join(f'{column.get(c, "NULL::DOUBLE")} AS "{c}"' for c in value_columns())
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table} AS
        WITH reported AS (SELECT cik, max(period_end) FILTER (WHERE sure) AS last FROM (
                              SELECT cik, period_end, report_date, source <> '{av_earnings.NAME}' AS sure FROM earnings_report_history
                              UNION ALL SELECT cik, period_end, report_date, true FROM earnings_reported
                              UNION ALL SELECT cik, period_end, report_date, false FROM {av_earnings.STAGING}
                                        WHERE eps_reported IS NULL AND report_date > period_end
                              UNION ALL SELECT cik, report_date, filing_date, true FROM filing_item WHERE form IN {PERIODIC_FORMS})
                          WHERE period_end < $on AND (report_date IS NULL OR report_date <= $on) GROUP BY cik
                          HAVING max(period_end) <= last + {MONTH_END_DAYS}),
             answer AS (SELECT s.cik, a.*, r.last
                        FROM {STAGING} a JOIN _av_symbol s ON s.ticker = a.ticker JOIN reported r ON r.cik = s.cik
                        WHERE a.as_of BETWEEN $on - {MAX_AGE_DAYS} AND $on
                        QUALIFY rank() OVER (PARTITION BY s.cik ORDER BY a.as_of DESC) = 1),
             quarter AS (SELECT *, row_number() OVER (PARTITION BY cik, ticker ORDER BY period_end) AS n FROM answer
                         WHERE horizon = 'fiscal quarter' AND period_end > last + {MONTH_END_DAYS}),
             now AS (SELECT cik, ticker, period_end AS ends FROM quarter
                     WHERE n = 1 AND period_end <= last + {NEXT_PERIOD_DAYS} AND period_end >= $on - {OUT_AFTER_DAYS}
                     AND eps_estimate_average BETWEEN coalesce(eps_estimate_low, eps_estimate_average)
                                              AND coalesce(eps_estimate_high, eps_estimate_average)
                     AND NOT EXISTS (SELECT 1 FROM filing_item f WHERE f.cik = quarter.cik AND f.form LIKE '8-K%'
                                     AND f.item = '2.02' AND coalesce(f.report_date, f.filing_date) > quarter.period_end
                                     AND coalesce(f.report_date, f.filing_date) <= $on)
                     QUALIFY row_number() OVER (PARTITION BY cik ORDER BY ticker) = 1),
             year AS (SELECT a.*, row_number() OVER (PARTITION BY cik ORDER BY a.period_end) AS n
                      FROM answer a JOIN now USING (cik, ticker)
                      WHERE a.horizon = 'fiscal year' AND a.period_end >= now.ends - {SAME_QUARTER_DAYS}),
             named AS (SELECT q.*, CASE n WHEN 1 THEN '0q' ELSE '+1q' END AS period
                       FROM quarter q JOIN now USING (cik, ticker) WHERE n <= 2
                       UNION ALL SELECT *, CASE n WHEN 1 THEN '0y' ELSE '+1y' END FROM year WHERE n <= 2)
        SELECT cik, ticker, period, {values},
               json_object('{PERIOD_END}', json_object('endDate', CAST(period_end AS TEXT)))::TEXT AS payload,
               as_of AS source_as_of, fetched_at, run_id
        FROM named""", {"on": on})


def round_day(as_of: date) -> date | None:
    """This lane's newest round day up to ``as_of``; None before the first round."""
    day = newest_round(as_of)
    return day if day >= FIRST_ROUND else None


def companies(as_of: date) -> list[str]:
    """One ticker per company of the universe: those that report within ``SOON_DAYS`` first, then the watch lists."""
    from ... import read
    from . import transcripts
    watch = transcripts.watch_tickers()
    soon = {common.norm_cik(e.get("cik"))
            for e in read.earnings_events(start=as_of, end=as_of + timedelta(days=SOON_DAYS))}
    ranked = []
    for cik, tickers in common.tickers_by_cik(common.universe()).items():
        names = [norm_ticker(t) for t in tickers]
        listed = next((t for t in names if t in watch), None)
        ranked.append((cik not in soon, listed is None, listed or names[0]))
    return list(dict.fromkeys(t for _, _, t in sorted(ranked)))


def _lately(mark: Path) -> bool:
    return mark.exists() and time.time() - mark.stat().st_mtime < av_keys.REST_S


def _raw(ticker: str, day: date | str) -> Path:
    return common.raw_dir(FOLDER) / ticker / f"{day}.json.gz"


def _newest(ticker: str) -> str | None:
    folder = common.raw_dir(FOLDER) / ticker
    names = [p.name for p in folder.iterdir()] if folder.is_dir() else []
    return max((n[:10] for n in names if re.fullmatch(r"\d{4}-\d\d-\d\d\.json\.gz", n)), default=None)


def _empty(ticker: str, day: str) -> bool:
    try:
        return not base.read_raw_json(common.meta_path(_raw(ticker, day)))["rows"]
    except (OSError, ValueError, KeyError, TypeError):
        return False                             # not readable: asked again like any other


def waiting(as_of: date) -> list[str]:
    """The companies this round still has to ask, in the order they are asked."""
    folder, since, out = common.raw_dir(FOLDER), round_day(as_of), []
    if _lately(folder / "refused"):
        return []
    round_days = [since + timedelta(days=n) for n in range((as_of - since).days + 1)] if since else []
    for ticker in companies(as_of):
        # The round's few days first: a folder gains two files a round, and most companies are answered.
        if any(_raw(ticker, d).exists() for d in round_days) or (folder / ticker / "unknown").exists() \
                or _lately(folder / ticker / "refused"):
            continue
        newest = _newest(ticker)
        if newest and (since is None or (as_of - date.fromisoformat(newest)).days < EMPTY_DAYS
                       and _empty(ticker, newest)):
            continue
        out.append(ticker)
    return out


def parse(text: str) -> list:
    """The answer's rows as sent; ``[]`` for a company Alpha Vantage has nothing for; ``SourceError`` for a refusal or
    an answer of another shape."""
    from . import transcripts
    try:
        body = json.loads(text or "")
    except ValueError as exc:
        raise base.SourceError(f"{FOLDER}: the answer is not JSON") from exc
    if not isinstance(body, dict):
        raise base.SourceError(f"{FOLDER}: the answer is not an object")
    transcripts.refuse(body, FOLDER)
    rows = body.get("estimates") if body else []
    if not isinstance(rows, list):
        raise base.SourceError(f"{FOLDER}: no estimates list in the answer")
    return rows


def ask(ctx: base.RunContext, ticker: str, key: av_keys.Key, as_of: date) -> int | None:
    """One request for ``ticker``: the rows kept, None when it was refused, -1 when Alpha Vantage does not know it. A
    key's own "per day" refusal goes up."""
    from . import transcripts
    url = f"{transcripts.base_url()}/query"
    r = common.get(ctx, key.counter, url, keyed=True, spacing=transcripts.av_pacer(ctx, key.counter),
                   http=av_keys.client(ctx, key),
                   params={"function": FUNCTION, "symbol": ticker, "apikey": key.value})
    raw = _raw(ticker, as_of)
    try:
        rows = parse(r.text)
    except transcripts.KeyRefused:
        raise
    except base.SourceError as exc:
        ctx.notes.append(f"{ticker}: {exc}")
        raw.parent.mkdir(parents=True, exist_ok=True)
        unknown = "Error Message" in str(exc)
        (raw.parent / ("unknown" if unknown else "refused")).touch()
        return -1 if unknown else None
    base.write_raw_json(common.meta_path(raw), {
        "ticker": ticker, "as_of": as_of.isoformat(), "fetched_at": time.time(), "run_id": ctx.run_id, "url": url,
        "rows": len(rows), "sha256": hashlib.sha256(r.content).hexdigest()})
    base.write_raw(raw, r.content)
    return len(rows)


def pull(ctx: base.RunContext, todo: list[str], with_key: Callable, as_of: date) -> bool:
    """Ask ``todo`` (``waiting``) through ``with_key`` and type the answers; True when the keys ran out before the
    companies did."""
    untyped = common.raw_dir(FOLDER) / "untyped"         # the ask days whose Parquet is behind; a killed run leaves it
    days = set(untyped.read_text().split()) if untyped.exists() else set()
    if not common.parquet_dir(FOLDER).is_dir():          # the first run: the answers of 24 and 25 December 2026 too
        days |= {p.name[:10] for p in common.raw_dir(FOLDER).glob("*/*.json.gz")}
    if todo:
        days.add(as_of.isoformat())
    if days:
        untyped.parent.mkdir(parents=True, exist_ok=True)
        untyped.write_text("\n".join(sorted(days)))
    try:
        return _ask_all(ctx, todo, with_key, as_of)
    finally:
        try:
            for day in sorted(days):
                to_parquet(ctx, day)
            untyped.unlink(missing_ok=True)
        except Exception as exc:                 # noqa: BLE001 - the transcripts after this lane do not wait for it
            ctx.issue("parquet", FOLDER, f"{type(exc).__name__}: {exc}")


def to_parquet(ctx: base.RunContext, day: str) -> Path:
    """The Parquet file of ask day ``day``, written whole from its answers."""
    rows = []
    for raw in sorted(common.raw_dir(FOLDER).glob(f"*/{day}.json.gz")):
        try:
            rows += _typed(raw, day)
        except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error, base.SourceError) as exc:
            ctx.issue("unreadable", f"{raw.parent.name} {day}", type(exc).__name__)
    con = base.scratch_con()
    try:
        base.rows_table(con, "rows", SCHEMA, rows)
        return base.write_parquet(con, "SELECT * FROM rows ORDER BY ticker, period_end, horizon",
                                  common.parquet_dir(FOLDER) / f"day={day}" / "part-0.parquet")
    finally:
        con.close()


def _typed(raw: Path, day: str) -> list[dict]:
    """One answer's rows in ``SCHEMA``'s shape."""
    from .av_earnings import _day, _num
    meta = base.read_raw_json(common.meta_path(raw))
    return [{"ticker": raw.parent.name, "as_of": date.fromisoformat(day), "period_end": _day(row.get("date")),
             "horizon": row.get("horizon"), **{v: _num(row.get(v)) for v in VALUES},
             "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            for row in parse(base.read_raw(raw).decode("utf-8", "replace")) if isinstance(row, dict)]


def _ask_all(ctx: base.RunContext, todo: list[str], with_key: Callable, as_of: date) -> bool:
    kept, empty, unknown, refused, capped = 0, 0, 0, 0, False
    refused_row = no_answer_row = 0
    for ticker in todo:
        done, rows = with_key(lambda k: ask(ctx, ticker, k, as_of))
        if not done:
            capped = True
            break
        refused_row = refused_row + 1 if rows is None else 0
        no_answer_row = no_answer_row + 1 if rows in (None, -1) else 0
        refused += rows is None
        unknown += rows == -1
        empty += rows == 0
        kept += (rows or 0) > 0
        if refused_row == REFUSED_IN_A_ROW or no_answer_row == NO_ANSWER_IN_A_ROW:
            (common.raw_dir(FOLDER) / "refused").touch()
            break
    if todo:
        ctx.notes.append(f"earnings estimates: {kept} answered, {empty} empty, {unknown} unknown, {refused} refused, "
                         f"{len(todo) - kept - empty - unknown - refused} left")
    return capped
