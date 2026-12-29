"""Do two sources of the same kind of data say the same? (#3290)

avo, 29 Dec 2026: a source test on Data sources; EPS estimates first, then every other kind it fits. One row of ``KINDS`` per
kind that has two or more sources, one reader per kind. A reader compares the providers' stored bytes with each other, never
through a served table that already mixes them, and gives counts only: no ticker and no provider value leaves it.
``GET /api/source-test`` gives the newest result of each kind and v2's Settings, Data sources shows it.

It reads only: it asks no provider, and it does not change which source a board shows. It waits until the dashboard says that
nothing writes a file it reads. A kind that could not be judged keeps its last result and its day and says why; it never reads
"agree". ``app/number_check`` (#3026) is the other check: our own numbers against each other.

The plan: claude-coordinator ``repos/revenuechaser/board_settings/plans/2026-12-29_0043_claude-a_source-test-plan.md``.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, NamedTuple

import httpx

from revenuechaser.app.number_check.checks import NoInput, _building
from revenuechaser.core import settings_store
from revenuechaser.core.calendar import AMS
from revenuechaser.rcdata import serving

STATE = "source_test"          # the ops store's settings key: per kind its newest result, and ``_run``
WAIT_S = 60 * 60
KIND_SECONDS = 300
AGREE, LOOK = 95.0, 80.0       # per cent of the compared rows; the calendar's own rule asks 95 % too (EC02, #1860)
LEAST = 30                     # fewer compared rows are not judged
EXIT_FAILED, EXIT_NOT_RUN = 1, 3


class Source(NamedTuple):
    name: str
    role: str                      # ``first``, ``fills`` or ``check``, as rcdata/needs/screen.py's cards say
    dataset: str | None = None     # its fetch rhythm is read from the schedule; None: not fetched any more
    note: str | None = None        # said in place of a result
    rhythm: str | None = None      # where the schedule's own word would mislead


class Kind(NamedTuple):
    key: str
    name: str
    rule: str                      # when two answers count as the same
    unit: str                      # what is compared
    sources: tuple[Source, ...]
    candidates: tuple[str, ...]
    files: tuple[str, ...]         # the served files it reads
    read: Callable | None          # None: no reader yet, "not tested"


# ── the readers: each gives {source name: {"has", "of", "compared", "same"}}; the reference has no "same" ──

def _parquet(pattern: str) -> str:
    """The Parquet files of ``pattern`` as a FROM item. ``hive_partitioning`` is off: a folder's name must not hide a column."""
    from revenuechaser.rcdata.build import base
    root = base.parquet_root()
    if not next(root.glob(pattern), None):
        raise NoInput(pattern.split("*")[0].rstrip("/"))
    path = str(root / pattern).replace("'", "''")
    return f"read_parquet('{path}', union_by_name = true, hive_partitioning = false)"


def _newest(folder: str, key: str = "date") -> str:
    """The newest partition of ``folder`` (``date=...``) as a FROM item."""
    from revenuechaser.rcdata.build import base
    days = sorted(p.name for p in (base.parquet_root() / folder).glob(f"{key}=*"))
    if not days:
        raise NoInput(folder)
    return _parquet(f"{folder}/{days[-1]}/*.parquet")


def _snapshot(table: str) -> str:
    return _newest(f"wrds/{table}", "snapshot")


def _companies(con) -> int:
    """``ids (ticker, cik)``: the companies the fundamentals sources are asked about, and how many they are."""
    from revenuechaser.core.identity.sources import norm_ticker
    from revenuechaser.rcdata.build.fundamentals import common
    asked = common.tickers_by_cik(common.universe())
    if not asked:
        raise NoInput("my_universe")
    con.execute("CREATE OR REPLACE TEMP TABLE ids (ticker TEXT, cik TEXT)")
    con.executemany("INSERT INTO ids VALUES (?, ?)", [(norm_ticker(t), cik) for cik, names in asked.items() for t in names])
    return len(asked)


def _pairs(con, sql: str) -> dict:
    compared, same = con.execute(sql).fetchone()
    return {"compared": int(compared or 0), "same": int(same or 0)}


def _count(con, sql: str) -> int:
    return int(con.execute(sql).fetchone()[0] or 0)


def _estimates(con) -> dict:
    """The quarter Yahoo calls current, at both, its end at most 15 days apart."""
    of = _companies(con)
    con.execute(f"""CREATE TEMP TABLE av AS SELECT i.cik, a.period_end, a.eps_estimate_average AS v
        FROM {_newest('alphavantage/earnings_estimates', 'day')} a JOIN ids i USING (ticker)
        WHERE a.horizon = 'fiscal quarter' AND a.eps_estimate_average IS NOT NULL AND a.period_end > current_date - 100""")
    con.execute(f"""CREATE TEMP TABLE ya AS SELECT cik, v, ends FROM (
            SELECT cik, eps_trend_current AS v, TRY_CAST(json_extract_string(payload, '$.period_end.endDate') AS DATE) AS ends
            FROM {_parquet('yfinance/estimates/date=*/*.parquet')} WHERE period = '0q'
            QUALIFY row_number() OVER (PARTITION BY cik ORDER BY source_as_of DESC, fetched_at DESC) = 1)
        WHERE v IS NOT NULL AND cik IN (SELECT cik FROM ids)""")
    return {"Alpha Vantage": {"has": _count(con, "SELECT count(DISTINCT cik) FROM av"), "of": of},
            "Yahoo": {"has": _count(con, "SELECT count(*) FROM ya"), "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE round(abs(x - y), 6) <= 0.01) FROM (
                    SELECT av.v AS x, ya.v AS y FROM ya JOIN av USING (cik) WHERE abs(date_diff('day', av.period_end, ya.ends)) <= 15
                    QUALIFY row_number() OVER (PARTITION BY cik ORDER BY abs(date_diff('day', av.period_end, ya.ends))) = 1)""")}}


def _reported(con) -> dict:
    """The reports of the last 400 days; Yahoo names the report's day, not the quarter's end, so the days join them."""
    of = _companies(con)
    for name, table, key in (("av", "alphavantage/earnings/ticker=*", "period_end"), ("ya", "yfinance/earnings/date=*", "report_date")):
        con.execute(f"""CREATE TEMP TABLE {name} AS SELECT cik, report_date, eps_reported AS v FROM {_parquet(table + '/*.parquet')}
            WHERE eps_reported IS NOT NULL AND report_date > current_date - 400 AND cik IN (SELECT cik FROM ids)
            QUALIFY row_number() OVER (PARTITION BY cik, {key} ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    return {"Alpha Vantage": {"has": _count(con, "SELECT count(DISTINCT cik) FROM av"), "of": of},
            "Yahoo": {"has": _count(con, "SELECT count(DISTINCT cik) FROM ya"), "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE round(abs(x - y), 6) <= 0.01) FROM (
                    SELECT av.v AS x, ya.v AS y FROM av JOIN ya ON ya.cik = av.cik AND abs(date_diff('day', av.report_date, ya.report_date)) <= 3
                    QUALIFY row_number() OVER (PARTITION BY av.cik, av.report_date
                                               ORDER BY abs(date_diff('day', av.report_date, ya.report_date))) = 1)""")}}


CALENDAR_DAYS = 28             # the releases looked back at
CALENDARS = {"Finnhub": "finnhub", "Alpha Vantage": "alphavantage", "Nasdaq": "nasdaq"}


def _calendar(con) -> dict:
    """Each source's newest snapshot from before the release, against the day the 8-K item 2.02 names: the same releases for
    all of them, so one that a source has no earlier snapshot for is left out. A company that is not in the snapshot within a
    week of the day is not the same, and it is not in ``has``."""
    _companies(con)
    con.execute(f"""CREATE TEMP TABLE told AS SELECT cik, coalesce(report_date, filing_date) AS day FROM fundamentals.filing_item
        WHERE item = '2.02' AND form = '8-K' AND cik IN (SELECT cik FROM ids)
          AND coalesce(report_date, filing_date) BETWEEN current_date - {CALENDAR_DAYS} AND current_date
        QUALIFY row_number() OVER (PARTITION BY cik ORDER BY coalesce(report_date, filing_date) DESC) = 1""")
    con.execute("CREATE TEMP TABLE snap (name TEXT, cik TEXT, report_date DATE, as_of DATE)")
    for name, folder in CALENDARS.items():
        con.execute(f"""INSERT INTO snap SELECT DISTINCT '{name}', i.cik, r.report_date, r.source_as_of
            FROM {_parquet(f"{folder}/earnings_calendar/date=*/*.parquet")} r JOIN ids i ON i.ticker = r.symbol
            WHERE r.source_as_of > current_date - {CALENDAR_DAYS + 30}""")
    con.execute(f"""CREATE TEMP TABLE event AS SELECT d.name, t.cik, t.day, max(d.as_of) AS as_of
        FROM told t JOIN (SELECT DISTINCT name, as_of FROM snap) d ON d.as_of < t.day GROUP BY d.name, t.cik, t.day
        QUALIFY count(*) OVER (PARTITION BY t.cik) = {len(CALENDARS)}""")
    rows = {name: (n, has, same) for name, n, has, same in con.execute("""
        WITH m AS (SELECT e.name, e.cik, min(abs(date_diff('day', s.report_date, e.day))) AS apart FROM event e LEFT JOIN snap s
                       ON s.name = e.name AND s.cik = e.cik AND s.as_of = e.as_of AND abs(date_diff('day', s.report_date, e.day)) <= 7
                   GROUP BY e.name, e.cik)
        SELECT name, count(*), count(apart), count(*) FILTER (WHERE apart = 0) FROM m GROUP BY name""").fetchall()}
    return {name: {"has": has, "of": n, "compared": n, "same": same}
            for name in CALENDARS for n, has, same in (rows.get(name, (0, 0, 0)),)}


def _report_days(con) -> dict:
    """Compustat's ``rdq`` against the frozen Unusual Whales day of the same quarter, both from their own Parquet."""
    con.execute(f"""CREATE TEMP TABLE cs AS SELECT s.cik, q.datadate AS ends, q.rdq AS day FROM {_snapshot('fundq')} q
        JOIN (SELECT DISTINCT gvkey, cik FROM fundamentals.fundamental_company WHERE gvkey IS NOT NULL) s USING (gvkey) WHERE q.rdq IS NOT NULL""")
    con.execute(f"""CREATE TEMP TABLE uw AS SELECT cik, period_end AS ends, report_date AS day FROM {_parquet('uw/earnings/date=*/*.parquet')}
        WHERE report_date IS NOT NULL QUALIFY row_number() OVER (PARTITION BY cik, period_end ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    return {"Compustat": {"has": _count(con, "SELECT count(DISTINCT cik) FROM cs")},
            "Unusual Whales": {"has": _count(con, "SELECT count(DISTINCT cik) FROM uw"), **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE cs.day = uw.day) FROM cs JOIN uw
                    ON uw.cik = cs.cik AND abs(date_diff('day', cs.ends, uw.ends)) <= 7""")}}


def _prices(con) -> dict:
    """The prices build's own difference report: Alpaca's close of the names it is asked for against Compustat's."""
    row = con.execute("""SELECT securities, sessions, close_differs FROM prices.wrds_price_diff WHERE comparison = 'compustat_vs_alpaca'
                         ORDER BY as_of DESC LIMIT 1""").fetchone()
    if row is None:
        raise NoInput("wrds_price_diff")
    return {"Compustat": {}, "Alpaca": {"has": row[0], "compared": row[1], "same": row[1] - (row[2] or 0)}}


def _float(con) -> dict:
    of = _companies(con)
    con.execute(f"""CREATE TEMP TABLE tv AS SELECT DISTINCT ON (ticker) ticker, float_shares AS f FROM {_newest('tradingview/float')}
        WHERE float_shares > 0 AND cik IN (SELECT cik FROM ids)""")
    con.execute(f"""CREATE TEMP TABLE ya AS SELECT ticker, float_shares AS f FROM {_parquet('yfinance/float/date=*/*.parquet')}
        WHERE float_shares > 0 AND cik IN (SELECT cik FROM ids)
        QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    company = "SELECT count(DISTINCT cik) FROM ids WHERE ticker IN (SELECT ticker FROM {})"
    return {"TradingView": {"has": _count(con, company.format("tv")), "of": of},
            "Yahoo": {"has": _count(con, company.format("ya")), "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE abs(tv.f / ya.f - 1) <= 0.05) FROM tv JOIN ya USING (ticker)""")}}


def _statements(con) -> dict:
    """Quarterly revenue and net income of the last two years, by the build's own rule (``wrds_fund.agreement``): period ends
    within a week, 0.5 %; financials are left out of revenue, a filer outside US GAAP of both."""
    from revenuechaser.rcdata.build.fundamentals import wrds_fund as rule
    con.execute(f"""CREATE TEMP TABLE cs AS SELECT c.cik, q.datadate AS ends, q.revtq * {rule.MILLION} AS revenue, q.niq * {rule.MILLION} AS net_income,
            coalesce(c.gsector = '{rule.FINANCIALS_GSECTOR}', TRY_CAST(c.sic AS INTEGER) BETWEEN {rule.BANK_SIC[0]} AND {rule.BANK_SIC[1]}, false) AS bank
        FROM {_snapshot('fundq')} q JOIN (SELECT DISTINCT gvkey, cik, gsector, sic FROM fundamentals.fundamental_company
                                          WHERE gvkey IS NOT NULL AND us_gaap IS NOT false) c USING (gvkey)
        WHERE q.datadate > current_date - 730""")
    con.execute("""CREATE TEMP TABLE sec AS SELECT cik, field, period_end AS ends, value AS v FROM fundamentals.fundamental_fact
        WHERE field IN ('revenue', 'net_income') AND period_type = 'quarterly' AND NOT preliminary AND period_end > current_date - 740
        QUALIFY row_number() OVER (PARTITION BY cik, field, period_end ORDER BY filed DESC NULLS LAST) = 1""")
    return {"SEC": {"has": _count(con, "SELECT count(DISTINCT cik) FROM sec")},
            "Compustat": {"has": _count(con, "SELECT count(DISTINCT cik) FROM cs"), **_pairs(con, f"""
                WITH w AS (SELECT cik, ends, 'revenue' AS field, revenue AS v FROM cs WHERE revenue IS NOT NULL AND NOT bank
                           UNION ALL SELECT cik, ends, 'net_income', net_income FROM cs WHERE net_income IS NOT NULL)
                SELECT count(*), count(*) FILTER (WHERE abs(sec.v - w.v) <= {rule.MONEY_TOLERANCE} * greatest(abs(sec.v), abs(w.v)))
                FROM w JOIN sec ON sec.cik = w.cik AND sec.field = w.field AND abs(date_diff('day', sec.ends, w.ends)) <= {rule.PERIOD_DAYS}""")}}


def _segments(con) -> dict:
    """The newest shared fiscal year of a company, business segments: do they add up to the same revenue?"""
    con.execute("""CREATE TEMP TABLE sums AS SELECT cik, source, period_end AS ends, sum(value) AS v FROM fundamentals.segment_revenue
        WHERE axis = 'business' AND value > 0 AND period_end > current_date - 1100 GROUP BY ALL""")
    has = "SELECT count(DISTINCT cik) FROM sums WHERE source = '{}'"
    return {"SEC": {"has": _count(con, has.format("sec/filings"))},
            "Compustat": {"has": _count(con, has.format("wrds/segments")), **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE abs(x / y - 1) <= 0.01) FROM (
                    SELECT a.v AS x, b.v AS y FROM sums a JOIN sums b ON b.cik = a.cik AND abs(date_diff('day', a.ends, b.ends)) <= 7
                    WHERE a.source = 'sec/filings' AND b.source = 'wrds/segments'
                    QUALIFY row_number() OVER (PARTITION BY a.cik ORDER BY a.ends DESC) = 1)""")}}


def _fx(con) -> dict:
    from revenuechaser.rcdata.build.fundamentals import fx_rates
    snapshot = fx_rates.exrt_snapshot()
    if snapshot is None:
        raise NoInput("wrds/exrt")
    file = str(snapshot).replace("'", "''")
    con.execute(f"""CREATE TEMP TABLE cs AS SELECT currency, CAST(day AS DATE) AS day, usd_per_unit AS v
        FROM ({fx_rates.cross_sql(f"read_parquet('{file}')")}) WHERE day > current_date - 365""")
    con.execute(f"""CREATE TEMP TABLE ya AS SELECT currency, CAST(day AS DATE) AS day, usd_per_unit AS v
        FROM {_parquet('yfinance/fx/*.parquet')} WHERE day > current_date - 365 AND usd_per_unit > 0""")
    of = _count(con, "SELECT count(DISTINCT currency) FROM ya")
    return {"Compustat": {"has": _count(con, "SELECT count(DISTINCT currency) FROM cs WHERE currency IN (SELECT currency FROM ya)"), "of": of},
            "Yahoo": {"has": of, "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE abs(cs.v / ya.v - 1) <= 0.01) FROM cs JOIN ya USING (currency, day)""")}}


def _index(con) -> dict:
    """The members of today, of the indexes both sources name: a member only one of them has is not the same."""
    con.execute("""CREATE TEMP TABLE m AS SELECT DISTINCT index_slug, ticker, source = 'wrds/idxcst_his' AS cs FROM spine.index_membership
        WHERE valid_to IS NULL AND ticker IS NOT NULL
          AND index_slug IN (SELECT index_slug FROM spine.index_membership WHERE valid_to IS NULL
                             GROUP BY 1 HAVING count(DISTINCT source = 'wrds/idxcst_his') = 2)""")
    return {"Fund files": {"has": _count(con, "SELECT count(*) FROM m WHERE NOT cs")},
            "Compustat": {"has": _count(con, "SELECT count(*) FROM m WHERE cs"), **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE n = 2) FROM (SELECT count(*) AS n FROM m GROUP BY index_slug, ticker)""")}}


IV_SOURCES = {"IBKR": "ibkr", "Unusual Whales": "uw", "ThetaData": "thetadata"}


def _iv(con) -> dict:
    """The last 40 days, 30-day implied volatility of the same company and session, each against IBKR's."""
    con.execute("""CREATE TEMP TABLE iv AS SELECT session_date, ticker, split_part(source, '/', 1) AS source, any_value(volatility) AS v
        FROM options.iv_daily WHERE days = 30 AND volatility > 0 AND session_date > current_date - 40 GROUP BY ALL""")
    out = {}
    for name, source in IV_SOURCES.items():
        out[name] = {"has": _count(con, f"SELECT count(DISTINCT ticker) FROM iv WHERE source = '{source}'")}
        if name != "IBKR":
            out[name] |= _pairs(con, f"""SELECT count(*), count(*) FILTER (WHERE abs(a.v / b.v - 1) <= 0.05) FROM iv a JOIN iv b
                USING (session_date, ticker) WHERE a.source = 'ibkr' AND b.source = '{source}'""")
    return out


CHAINS = {"ThetaData": "thetadata", "Alpaca": "alpaca"}


def _chain(con) -> dict:
    """The contracts of the newest session both hold: the open interest of the same day. ``day`` is that session."""
    from revenuechaser.rcdata.build import base
    held = {name: {p.name for p in (base.parquet_root() / folder / "option_chain/option_quote").glob("date=*")} for name, folder in CHAINS.items()}
    shared = sorted(set.intersection(*held.values()))
    if not shared:
        raise NoInput("no shared session")
    for name, folder in CHAINS.items():
        con.execute(f"""CREATE TEMP TABLE {folder} AS SELECT option_symbol, ticker, open_interest, oi_date
            FROM {_parquet(f"{folder}/option_chain/option_quote/{shared[-1]}/*.parquet")} WHERE open_interest IS NOT NULL""")
    found = {name: {"has": _count(con, f"SELECT count(DISTINCT ticker) FROM {folder}")} for name, folder in CHAINS.items()}
    found["Alpaca"] |= _pairs(con, """SELECT count(*), count(*) FILTER (WHERE a.open_interest = t.open_interest)
        FROM alpaca a JOIN thetadata t USING (option_symbol, oi_date)""")
    return {**found, "day": shared[-1].removeprefix("date=")}


KINDS = (
    Kind("eps_estimates", "EPS estimates", "within 1 cent", "same quarters",
         (Source("Alpha Vantage", "first", rhythm="Mon, Thu, Sun"), Source("Yahoo", "fills", "yfinance/estimates"),
          Source("EODHD", "check", note="one copy, not compared yet", rhythm="Once")),
         ("TradingView", "Nasdaq", "FMP"), (), _estimates),
    Kind("earnings_calendar", "Earnings calendar", "same day as the 8-K", "earnings releases",
         (Source("Finnhub", "first", "finnhub/earnings_calendar"), Source("Alpha Vantage", "fills", "alphavantage/earnings_calendar"),
          Source("Nasdaq", "check", "nasdaq/earnings_calendar")), ("TradingView",), ("fundamentals",), _calendar),
    Kind("reported_eps", "Reported EPS", "within 1 cent", "reports",
         (Source("Alpha Vantage", "first", "alphavantage/earnings"), Source("Yahoo", "first", "yfinance/earnings"),
          Source("SEC", "check", "sec/companyfacts", note="GAAP, another figure")), ("TradingView", "Nasdaq", "Finnhub"), (), _reported),
    Kind("report_days", "Past report days", "same day", "quarters",
         (Source("Compustat", "first", "wrds/fundq"), Source("Unusual Whales", "fills", rhythm="Ended")), (), ("fundamentals",), _report_days),
    Kind("prices", "Daily prices", "within half a cent", "closes",
         (Source("Compustat", "first", "wrds/prices"), Source("Yahoo", "fills", "yfinance/bars", note="other companies"),
          Source("Alpaca", "check", "alpaca/bars")), (), ("prices",), _prices),
    Kind("float", "Free float", "within 5 %", "companies",
         (Source("TradingView", "first", "tradingview/float"), Source("Yahoo", "check", "yfinance/float")), ("FMP",), (), _float),
    Kind("fundamentals", "Fundamentals", "within 0.5 %", "quarterly values",
         (Source("SEC", "first", "sec/companyfacts"), Source("Compustat", "check", "wrds/fundq")), (), ("fundamentals",), _statements),
    Kind("segments", "Segments and customers", "same total, 1 %", "companies",
         (Source("SEC", "first", "sec/filings"), Source("Compustat", "fills", "wrds/segments")), (), ("fundamentals",), _segments),
    Kind("fx", "Exchange rates", "within 1 %", "currency days",
         (Source("Compustat", "first", "wrds/exrt"), Source("Yahoo", "fills", "yfinance/fx")), ("ECB", "Bank of Canada"), (), _fx),
    Kind("index_members", "Index membership", "in both lists", "members",
         (Source("Fund files", "first", "funds/index_holdings"), Source("Compustat", "check", "wrds/idxcst_his")), (), ("spine",), _index),
    Kind("etf_holdings", "ETF holdings", "same holdings", "funds",
         (Source("Fund files", "first", "funds/etf_holdings"), Source("Unusual Whales", "fills", rhythm="Every 30 days"),
          Source("SEC", "check", "sec/nport")), ("Alpha Vantage",), ("spine",), None),
    Kind("iv", "Implied volatility, 30 days", "within 5 %", "company days",
         (Source("IBKR", "first", "ibkr/iv_history"), Source("Unusual Whales", "first", "uw/iv_history"),
          Source("ThetaData", "first", "thetadata/option_chain")), (), ("options",), _iv),
    Kind("option_chain", "Option chain", "same open interest", "contracts",
         (Source("ThetaData", "first", "thetadata/option_chain"), Source("Alpaca", "check", "alpaca/option_chain")), (), (), _chain),
)


# ── the rule ──

def _share(entry: dict) -> float | None:
    return 100 * entry["same"] / entry["compared"] if entry.get("compared", 0) >= LEAST else None


def word(share: float | None) -> str:
    return "not tested" if share is None else "agree" if share >= AGREE else "look" if share >= LOOK else "differ"


def judged(found: dict, day: str) -> dict:
    """A kind's stored entry after a read; too few rows at every source leave it unjudged. A reader whose sources no longer
    share today says which ``day`` its rows are of."""
    day = found.pop("day", day)
    if all(_share(entry) is None for entry in found.values()):
        raise NoInput(f"{max((e.get('compared', 0) for e in found.values()), default=0)} rows")
    return {"tested": day, "why": None, "sources": found}


# ── the run ──

def _read(kind: Kind) -> dict:
    if missing := next((file for file in kind.files if not serving.live_path(file).exists()), None):
        raise NoInput(f"{missing}.duckdb")
    con = serving.connect_scratch()
    timer = threading.Timer(KIND_SECONDS, con.interrupt)
    try:
        con.execute("SET memory_limit = '2GB'; SET threads = 2")
        for file in kind.files:
            path = str(serving.live_path(file)).replace("'", "''")
            con.execute(f"ATTACH '{path}' AS {file} (READ_ONLY)")
        timer.start()
        return kind.read(con)
    finally:
        timer.cancel()
        con.close()


def _states() -> dict[str, dict]:
    from revenuechaser.rcdata import ops
    return {key: json.loads(text) for key, text in settings_store.fold(ops.setting_changes(STATE)).items()}


def main(argv: list[str] | None = None) -> int:
    """``--print``: read and say, store nothing (a first look at a new reader)."""
    keep = "--print" not in (sys.argv[1:] if argv is None else argv)
    from revenuechaser.rcdata import ops
    from revenuechaser.scripts import board_fetch
    started = time.monotonic()
    try:
        busy = "; ".join(board_fetch._wait_idle(started + WAIT_S))
    except (httpx.HTTPError, ValueError) as exc:
        busy = f"the dashboard does not answer: {type(exc).__name__}"
    states, day, after, failed = _states(), datetime.now(AMS).date().isoformat(), {}, False
    for kind in KINDS:
        if kind.read is None:
            continue
        before = states.get(kind.key, {})
        if busy := busy or _building():
            after[kind.key] = {**before, "why": f"not run: {busy}"}
            continue
        try:
            after[kind.key] = judged(_read(kind), day)
        except (NoInput, FileNotFoundError) as exc:
            after[kind.key] = {**before, "why": f"no input: {Path(str(exc)).name if isinstance(exc, FileNotFoundError) else exc}"}
        except Exception as exc:  # noqa: BLE001 - one kind must not stop the next; its type is all that is said
            failed, after[kind.key] = True, {**before, "why": f"failed: {type(exc).__name__}"}
    for key, entry in after.items():
        print(json.dumps({"kind": key, **entry}))
    changed = {key: entry for key, entry in after.items() if entry != states.get(key)}
    changed["_run"] = {"at": datetime.now(AMS).isoformat(timespec="seconds"), "seconds": round(time.monotonic() - started)}
    if keep:
        ops.setting_change(STATE, {k: json.dumps(v, separators=(",", ":")) for k, v in changed.items()}, by="source test")
    if busy:
        print(json.dumps({"status": "not_ready", "reason": busy}))
        return EXIT_NOT_RUN
    return EXIT_FAILED if failed else 0


def _rhythm(source: Source) -> str | None:
    if source.rhythm or source.dataset is None:
        return source.rhythm
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import ops
    return newdata._cadence(source.dataset, ops.schedule_get(source.dataset)).capitalize()


def report() -> dict:
    """``{ran, kinds: [{key, name, rule, unit, state, share, compared, tested, why, candidates, sources: [{name, role, rhythm,
    note, reference, has, of, compared, share, closest}]}]}``: every kind, also one that was never tested, the furthest apart first.

    A kind's own number is that of its first source that was compared: against the filing the first source itself, else the
    source beside it. ``closest`` marks a source that stands nearer to the filing than the first one."""
    states, kinds = _states(), []
    for kind in KINDS:
        entry = states.get(kind.key, {})
        found = entry.get("sources", {})
        rows = [{"name": s.name, "role": s.role, "rhythm": _rhythm(s), "note": s.note, "has": f.get("has"), "of": f.get("of"),
                 "compared": f.get("compared"), "share": _share(f), "reference": bool(found) and s.name in found and "same" not in f,
                 "closest": False} for s in kind.sources for f in (found.get(s.name, {}),)]
        shares = [r for r in rows if r["share"] is not None]
        lead = shares[0] if shares else None
        if len(shares) > 1 and not any(r["reference"] for r in rows):
            best = max(shares, key=lambda r: r["share"])
            best["closest"] = best is not lead
        share = lead and lead["share"]
        kinds.append({"key": kind.key, "name": kind.name, "rule": kind.rule, "unit": kind.unit, "state": word(share), "share": share,
                      "compared": lead and lead["compared"], "tested": entry.get("tested"),
                      "why": entry.get("why") or (None if entry else "no reader yet" if kind.read is None else "never run"),
                      "candidates": list(kind.candidates), "sources": rows})
    kinds.sort(key=lambda k: (k["share"] is None, k["share"] or 0))
    return {"ran": states.get("_run", {}).get("at"), "kinds": kinds}
