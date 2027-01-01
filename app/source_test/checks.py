"""Do two sources of the same kind of data say the same? (#3290)

avo, 29 Dec 2026: a source test on Data sources; EPS estimates first, then every other kind it fits. One row of ``KINDS`` per
kind that has two or more sources, one reader per kind. A reader compares the providers' stored bytes with each other, never
through a served table that already mixes them, and gives counts only: no ticker and no provider value leaves it.
``GET /api/source-test`` gives the newest result of each kind and v2's Settings, Data sources shows it.

It reads only: it asks no provider, and it does not change which source a board shows. It waits until the dashboard says that
nothing writes a file it reads. A kind that could not be judged keeps its last result and its day and says why; an "agree" that a
run could not repeat reads "not tested", unless the run was only skipped for a busy store. ``app/number_check`` (#3026) is the other check: our own numbers against each other.

The plan: claude-coordinator ``repos/revenuechaser/board_settings/plans/2026-12-29_0043_claude-a_source-test-plan.md``.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from datetime import date, datetime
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
LEAD = 5.0                     # points a source must be ahead of the first one to be called closer: one row of 65 is 1.5
EXIT_FAILED, EXIT_NOT_RUN = 1, 3
NOT_RUN = "not run: the store was busy"
NO_ANSWER = "not run: the dashboard did not answer"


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
    read: Callable
    known: str | None = None       # what a measurement found about the gap, with its day


# ── the readers: each gives {source name: {"has", "of", "compared", "same"}}; the reference has no "same" ──
# ``equal``: rows that are one number, not two near ones. ``to``: the last day of a source that is not fetched any more.

def _parquet(pattern: str) -> str:
    """The Parquet files of ``pattern`` as a FROM item. ``hive_partitioning`` is off: a folder's name must not hide a column."""
    from revenuechaser.rcdata.build import base
    root = base.parquet_root()
    if not next(root.glob(pattern), None):
        raise NoInput(pattern.split("*")[0].rpartition("/")[0])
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


def _snapshot_day(table: str) -> str:
    """The day of the snapshot ``_snapshot`` reads."""
    return _snapshot(table).split("snapshot=")[1][:10]


def _day(con, sql: str) -> dict:
    """The day the compared rows are of, for a source that can stop: a run of today over old rows is not today's result."""
    day = con.execute(sql).fetchone()[0]
    return {"day": day and day.isoformat()}


def _companies(con) -> int:
    """``ids (ticker, cik)``: the companies the fundamentals sources are asked about, and how many they are."""
    from revenuechaser.core.identity.sources import norm_ticker
    from revenuechaser.rcdata.build.fundamentals import common
    asked = common.tickers_by_cik(common.universe())
    if not asked:
        raise NoInput("my_universe")
    con.execute("CREATE OR REPLACE TEMP TABLE ids (ticker TEXT, cik TEXT)")
    con.executemany("INSERT INTO ids VALUES (?, ?)", sorted({(norm_ticker(t), cik) for cik, names in asked.items() for t in names}))
    return len(asked)


def _pairs(con, sql: str) -> dict:
    compared, same = con.execute(sql).fetchone()
    return {"compared": int(compared or 0), "same": int(same or 0)}


def _count(con, sql: str) -> int:
    return int(con.execute(sql).fetchone()[0] or 0)


ROUND_DAYS = 14                # an answer older than this is not today's estimate


def _estimates(con) -> dict:
    """The quarter Yahoo calls current, at all three, its end at most 15 days apart. TradingView names the quarter reported last,
    so its estimate is of the one that ends 60 to 120 days later; in dollars only. ``equal``: to four decimals, with the same
    number of analysts, which two feeds of their own would not be. A round takes days, so each company's newest answer counts."""
    of = _companies(con)
    con.execute(f"""CREATE TEMP TABLE av AS SELECT i.cik, ticker, a.period_end, a.eps_estimate_average AS v, a.eps_estimate_analyst_count AS n, a.as_of
        FROM (SELECT * FROM {_parquet('alphavantage/earnings_estimates/day=*/*.parquet')} WHERE as_of > current_date - {ROUND_DAYS}
              QUALIFY dense_rank() OVER (PARTITION BY ticker ORDER BY as_of DESC) = 1) a JOIN ids i USING (ticker)
        WHERE a.horizon = 'fiscal quarter' AND a.eps_estimate_average IS NOT NULL AND a.period_end > current_date - 100""")
    con.execute(f"""CREATE TEMP TABLE ya AS SELECT cik, v, n, ends FROM (
            SELECT cik, eps_trend_current AS v, eps_est_analysts AS n, TRY_CAST(json_extract_string(payload, '$.period_end.endDate') AS DATE) AS ends
            FROM {_parquet('yfinance/estimates/date=*/*.parquet')} WHERE period = '0q' AND source_as_of > current_date - {ROUND_DAYS}
            QUALIFY row_number() OVER (PARTITION BY cik ORDER BY source_as_of DESC, fetched_at DESC) = 1)
        WHERE v IS NOT NULL AND cik IN (SELECT cik FROM ids)""")
    con.execute("""CREATE TEMP TABLE pair AS SELECT cik, av.ticker, ya.ends, av.v AS x, ya.v AS y, av.n = ya.n AS analysts FROM ya JOIN av USING (cik)
        WHERE abs(date_diff('day', av.period_end, ya.ends)) <= 15
        QUALIFY row_number() OVER (PARTITION BY cik ORDER BY abs(date_diff('day', av.period_end, ya.ends)), av.as_of DESC, av.v) = 1""")
    found = {"Alpha Vantage": {"has": _count(con, "SELECT count(DISTINCT cik) FROM av"), "of": of},
             "Yahoo": {"has": _count(con, "SELECT count(*) FROM ya"), "of": of,
                       **_pairs(con, "SELECT count(*), count(*) FILTER (WHERE round(abs(x - y), 6) <= 0.01) FROM pair"),
                       "equal": _count(con, "SELECT count(*) FROM pair WHERE abs(x - y) <= 0.0001 AND analysts")}}
    try:
        kept = _parquet("tradingview/estimates/date=*/*.parquet")
    except NoInput:                                     # the first day it is fetched makes the folder
        return found
    con.execute(f"""CREATE TEMP TABLE tv AS SELECT i.cik, ticker, t.eps_estimate AS v, t.last_period_end AS last FROM (
            SELECT * FROM {kept} WHERE source_as_of > current_date - {ROUND_DAYS}
            QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY source_as_of DESC) = 1) t JOIN ids i USING (ticker) WHERE t.currency = 'USD'""")
    return {**found, "TradingView": {"has": _count(con, "SELECT count(DISTINCT cik) FROM tv"), "of": of, **_pairs(con, """
        SELECT count(*), count(*) FILTER (WHERE round(abs(x - v), 6) <= 0.01) FROM pair JOIN tv USING (cik, ticker)
        WHERE date_diff('day', last, ends) BETWEEN 60 AND 120""")}}


REPORTED_DAYS = 180            # two rounds of reports: a feed that changes what it gives shows within a quarter


def _reported(con) -> dict:
    """The newest reports; Yahoo names the report's day, not the quarter's end, so the days join them."""
    from revenuechaser.rcdata.build.fundamentals import yf_earnings
    of = _companies(con)
    for name, table, key, order in (("av", "alphavantage/earnings/ticker=*", "period_end", "source_as_of DESC, fetched_at DESC"),
                                    ("ya", "yfinance/earnings/date=*", "report_date", yf_earnings.ROW_ORDER)):
        con.execute(f"""CREATE TEMP TABLE {name} AS SELECT cik, report_date, {key} AS key, eps_reported AS v FROM {_parquet(table + '/*.parquet')}
            WHERE eps_reported IS NOT NULL AND report_date > current_date - {REPORTED_DAYS} AND cik IN (SELECT cik FROM ids)
            QUALIFY row_number() OVER (PARTITION BY cik, {key} ORDER BY {order}) = 1""")
    return {"Alpha Vantage": {"has": _count(con, "SELECT count(DISTINCT cik) FROM av"), "of": of},
            "Yahoo": {"has": _count(con, "SELECT count(DISTINCT cik) FROM ya"), "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE round(abs(x - y), 6) <= 0.01) FROM (
                    SELECT av.v AS x, ya.v AS y FROM av JOIN ya ON ya.cik = av.cik AND abs(date_diff('day', av.report_date, ya.report_date)) <= 3
                    QUALIFY row_number() OVER (PARTITION BY av.cik, av.report_date
                                               ORDER BY abs(date_diff('day', av.report_date, ya.report_date)), av.key DESC, ya.key DESC) = 1)""")},
            **_day(con, "SELECT least((SELECT max(report_date) FROM av), (SELECT max(report_date) FROM ya))")}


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
    """The quarters of the last three years that Compustat (``rdq``) and the frozen Unusual Whales rows both have, each day
    against the days on which the company filed an 8-K item 2.02 between the quarter's end and 100 days later. The rows of Unusual Whales are
    frozen, so ``day`` is the newest filing one of the two names."""
    con.execute(f"""CREATE TEMP TABLE cs AS SELECT s.cik, q.datadate AS ends, q.rdq AS day FROM {_snapshot('fundq')} q
        JOIN (SELECT DISTINCT gvkey, cik FROM fundamentals.fundamental_company WHERE gvkey IS NOT NULL) s USING (gvkey) WHERE q.rdq IS NOT NULL""")
    con.execute(f"""CREATE TEMP TABLE uw AS SELECT cik, period_end AS ends, report_date AS day FROM {_parquet('uw/earnings/date=*/*.parquet')}
        WHERE report_date IS NOT NULL QUALIFY row_number() OVER (PARTITION BY cik, period_end ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    compared, compustat, unusual, day = con.execute("""
        WITH told AS (SELECT DISTINCT cik, coalesce(report_date, filing_date) AS day FROM fundamentals.filing_item WHERE item = '2.02' AND form = '8-K'),
             q AS (SELECT cs.cik, cs.ends, cs.day AS c, uw.day AS u FROM cs JOIN uw ON uw.cik = cs.cik AND abs(date_diff('day', cs.ends, uw.ends)) <= 7
                   WHERE cs.ends > current_date - 1100),
             m AS (SELECT q.cik, q.ends, bool_or(told.day = q.c) AS c, bool_or(told.day = q.u) AS u,
                              max(told.day) FILTER (WHERE told.day IN (q.c, q.u)) AS day FROM q JOIN told
                       ON told.cik = q.cik AND date_diff('day', q.ends, told.day) BETWEEN 1 AND 100 GROUP BY q.cik, q.ends)
        SELECT count(*), count(*) FILTER (WHERE c), count(*) FILTER (WHERE u), max(day) FROM m""").fetchone()
    return {"Compustat": {"has": _count(con, "SELECT count(DISTINCT cik) FROM cs"), "compared": compared, "same": compustat},
            "Unusual Whales": {"has": _count(con, "SELECT count(DISTINCT cik) FROM uw"), "compared": compared, "same": unusual},
            "day": day and day.isoformat()}


def _prices(con) -> dict:
    """The prices build's own difference report: Alpaca's close of the names it is asked for against Compustat's. A build can
    keep an older report, so ``day`` is its last session."""
    row = con.execute("""SELECT securities, sessions, close_differs, last_session FROM prices.wrds_price_diff WHERE comparison = 'compustat_vs_alpaca'
                         ORDER BY as_of DESC LIMIT 1""").fetchone()
    if row is None:
        raise NoInput("wrds_price_diff")
    return {"Compustat": {}, "Alpaca": {"has": row[0], "compared": row[1], "same": row[1] - (row[2] or 0)}} | ({"day": row[3].isoformat()} if row[3] else {})


def _float(con) -> dict:
    """A company with one listed line: for two, Yahoo gives the company's float on each. Both are asked daily, so an older
    answer than ``ROUND_DAYS`` is none."""
    of = _companies(con)
    con.execute(f"""CREATE TEMP TABLE tv AS SELECT DISTINCT ON (ticker) ticker, float_shares AS f FROM {_newest('tradingview/float')}
        WHERE float_shares > 0 AND source_as_of > current_date - {ROUND_DAYS} AND cik IN (SELECT cik FROM ids)""")
    con.execute(f"""CREATE TEMP TABLE ya AS SELECT ticker, float_shares AS f FROM {_parquet('yfinance/float/date=*/*.parquet')}
        WHERE float_shares > 0 AND source_as_of > current_date - {ROUND_DAYS} AND cik IN (SELECT cik FROM ids)
        QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    company = "SELECT count(DISTINCT cik) FROM ids WHERE ticker IN (SELECT ticker FROM {})"
    return {"TradingView": {"has": _count(con, company.format("tv")), "of": of},
            "Yahoo": {"has": _count(con, company.format("ya")), "of": of, **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE abs(tv.f / ya.f - 1) <= 0.05) FROM tv JOIN ya USING (ticker) JOIN ids USING (ticker)
                WHERE cik IN (SELECT cik FROM ids GROUP BY cik HAVING count(*) = 1)""")}}


def _statements(con) -> dict:
    """Quarterly revenue and net income of the last two years, by the build's own rule (``wrds_fund.agreement``): period ends
    within a week, 0.5 %; financials are left out of revenue, a filer outside US GAAP of both, and one that reports in another currency: our facts are
    in dollars, Compustat's row is not (``differences._currency``, read from the units of its segment lines)."""
    from revenuechaser.rcdata.build.fundamentals import wrds_fund as rule
    con.execute(f"""CREATE TEMP TABLE cs AS SELECT c.cik, q.datadate AS ends, q.revtq * {rule.MILLION} AS revenue, q.niq * {rule.MILLION} AS net_income,
            coalesce(c.gsector = '{rule.FINANCIALS_GSECTOR}', TRY_CAST(c.sic AS INTEGER) BETWEEN {rule.BANK_SIC[0]} AND {rule.BANK_SIC[1]}, false) AS bank
        FROM {_snapshot('fundq')} q JOIN (SELECT DISTINCT gvkey, cik, gsector, sic FROM fundamentals.fundamental_company
                                          WHERE gvkey IS NOT NULL AND us_gaap IS NOT false) c USING (gvkey)
        WHERE q.datadate > current_date - 730
          AND c.cik NOT IN (SELECT cik FROM fundamentals.segment_revenue WHERE source = 'sec/filings' AND unit <> 'USD')""")
    con.execute("""CREATE TEMP TABLE sec AS SELECT cik, field, period_end AS ends, value AS v, filed FROM fundamentals.fundamental_fact
        WHERE field IN ('revenue', 'net_income') AND period_type = 'quarterly' AND NOT preliminary AND period_end > current_date - 740
        QUALIFY row_number() OVER (PARTITION BY cik, field, period_end ORDER BY filed DESC NULLS LAST) = 1""")
    return {"SEC": {"has": _count(con, "SELECT count(DISTINCT cik) FROM sec")},
            "Compustat": {"has": _count(con, "SELECT count(DISTINCT cik) FROM cs"), **_pairs(con, f"""
                WITH w AS (SELECT cik, ends, 'revenue' AS field, revenue AS v FROM cs WHERE revenue IS NOT NULL AND NOT bank
                           UNION ALL SELECT cik, ends, 'net_income', net_income FROM cs WHERE net_income IS NOT NULL)
                SELECT count(*), count(*) FILTER (WHERE abs(sec.v - w.v) <= {rule.MONEY_TOLERANCE} * greatest(abs(sec.v), abs(w.v)))
                FROM w JOIN sec ON sec.cik = w.cik AND sec.field = w.field AND abs(date_diff('day', sec.ends, w.ends)) <= {rule.PERIOD_DAYS}""")},
            **_day(con, f"SELECT least(DATE '{_snapshot_day('fundq')}', (SELECT max(filed) FROM sec))")}


def _segments(con) -> dict:
    """The newest fiscal year both split a company into business segments for: does a list of each add up to the revenue the
    company reported? By the build's own rule (``segment_split.split``), because a report lists a parent beside its children.
    Compustat has two lists, business and operating, and one that adds up is enough. In dollars only: the revenue is."""
    from revenuechaser.rcdata.build.fundamentals import segment_split
    con.execute("""CREATE TEMP TABLE line AS SELECT cik, source, period_end AS ends, member, value, report_tables, document_date, source_as_of,
            CASE source WHEN 'sec/filings' THEN accession ELSE split_part(member, ' ', 1) END AS list
        FROM fundamentals.segment_revenue WHERE axis = 'business' AND unit = 'USD' AND period_end > current_date - 1100""")
    con.execute("""CREATE TEMP TABLE year AS SELECT a.cik, a.ends AS sec, b.ends AS compustat, r.value AS revenue
        FROM (SELECT DISTINCT cik, ends FROM line WHERE source = 'sec/filings') a
            JOIN (SELECT DISTINCT cik, ends FROM line WHERE source = 'wrds/segments') b ON b.cik = a.cik AND abs(date_diff('day', a.ends, b.ends)) <= 7
            JOIN fundamentals.fundamental_fact r ON r.cik = a.cik AND abs(date_diff('day', a.ends, r.period_end)) <= 7
                AND r.field = 'revenue' AND r.period_type = 'annual' AND NOT r.preliminary AND r.value > 0
        QUALIFY row_number() OVER (PARTITION BY a.cik ORDER BY a.ends DESC, b.ends DESC, r.period_end DESC, r.filed DESC NULLS LAST) = 1""")
    lists: dict[tuple, dict] = {}
    for cik, source, name, revenue, member, value, tables in con.execute("""
            SELECT y.cik, l.source, l.list, y.revenue, l.member, l.value, l.report_tables FROM year y JOIN line l
                ON l.cik = y.cik AND l.ends = CASE l.source WHEN 'sec/filings' THEN y.sec ELSE y.compustat END
            QUALIFY l.source <> 'sec/filings' OR dense_rank() OVER (PARTITION BY l.cik, l.source ORDER BY l.document_date DESC NULLS LAST, l.list) = 1
            ORDER BY ALL""").fetchall():
        lists.setdefault((source, cik, name, revenue), {})[member] = {"axis": "business", "segment": member, "value": value, "report_tables": tables}
    whole = {(source, cik) for (source, cik, _, revenue), rows in lists.items()
             if segment_split.PART in segment_split.split(list(rows.values()), revenue)}
    compared = _count(con, "SELECT count(*) FROM year")
    return {name: {"has": _count(con, f"""SELECT count(DISTINCT cik) FROM fundamentals.segment_revenue
                WHERE axis = 'business' AND source = '{source}' AND period_end > current_date - 1100"""),
                   "compared": compared, "same": sum(s == source for s, _ in whole)}
            for name, source in (("SEC", "sec/filings"), ("Compustat", "wrds/segments"))} | _day(con, """
        SELECT min(day) FROM (SELECT max(source_as_of) AS day FROM line GROUP BY source)""")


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
                SELECT count(*), count(*) FILTER (WHERE abs(cs.v / ya.v - 1) <= 0.01) FROM cs JOIN ya USING (currency, day)""")},
            **_day(con, "SELECT max(day) FROM cs JOIN ya USING (currency, day)")}


def _index(con) -> dict:
    """The members of the day of Compustat's newest snapshot (``day``), of the indexes both sources name then: a member only one
    of them has is not the same. Compustat comes monthly, so today's fund files would differ by what changed since."""
    day = con.execute("SELECT max(source_as_of) FROM spine.index_membership WHERE source = 'wrds/idxcst_his'").fetchone()[0]
    if day is None:
        raise NoInput("wrds/idxcst_his")
    con.execute(f"""CREATE TEMP TABLE m AS SELECT DISTINCT index_slug, ticker, source = 'wrds/idxcst_his' AS cs FROM spine.index_membership
        WHERE ticker IS NOT NULL AND valid_from <= DATE '{day}' AND (valid_to IS NULL OR valid_to > DATE '{day}')
        QUALIFY count(DISTINCT source = 'wrds/idxcst_his') OVER (PARTITION BY index_slug) = 2""")
    return {"Fund files": {"has": _count(con, "SELECT count(*) FROM m WHERE NOT cs")},
            "Compustat": {"has": _count(con, "SELECT count(*) FROM m WHERE cs"), **_pairs(con, """
                SELECT count(*), count(*) FILTER (WHERE n = 2) FROM (SELECT count(*) AS n FROM m GROUP BY index_slug, ticker)""")},
            "day": day.isoformat()}


ISSUERS = ("ssga", "ishares")  # the funds whose own file we read
WEIGHT_POINTS = 0.25           # most holdings of a broad fund weigh less than this, so the share of the weight counts too
WEIGHT_SHARE, WEIGHT_ROUND = 0.10, 0.01


def _etf(con) -> dict:
    """The funds whose issuer's own file we read, in TickerInside's newest list of them: a holding is the same when both name it
    with a weight at most ``WEIGHT_SHARE`` of it and ``WEIGHT_POINTS`` apart (``WEIGHT_ROUND``: files round to two decimals). Our rows have the day we read the file, not the file's own, and a file holds
    the close before; so a list of day D meets our first read after D. TickerInside is the only source of the other funds, so
    this says how well it reads."""
    con.execute(f"""CREATE TEMP TABLE own AS SELECT as_of, etf, ticker, sum(weight) AS w FROM {_parquet('funds/etf_holdings/date=*/*.parquet')}
        WHERE provider IN {ISSUERS} AND ticker IS NOT NULL AND as_of > current_date - 60 GROUP BY ALL""")
    con.execute(f"""CREATE TEMP TABLE ti AS SELECT etf, held, ticker, sum(weight) AS w FROM (
            SELECT fund AS etf, TRY_CAST(holdings_as_of AS DATE) AS held, ticker, weight FROM {_parquet('tickerinside/archive/fund_holdings/date=*/*.parquet')}
            WHERE fund IN (SELECT etf FROM own) QUALIFY dense_rank() OVER (PARTITION BY fund ORDER BY date DESC) = 1)
        WHERE ticker IS NOT NULL GROUP BY ALL""")
    con.execute("""CREATE TEMP TABLE pick AS SELECT DISTINCT ti.etf, own.as_of FROM ti JOIN own USING (etf) WHERE date_diff('day', ti.held, own.as_of) BETWEEN 1 AND 4
        QUALIFY dense_rank() OVER (PARTITION BY ti.etf ORDER BY own.as_of) = 1""")
    of = _count(con, "SELECT count(DISTINCT etf) FROM own")
    return {"Fund files": {"has": of, "of": of},
            "TickerInside": {"has": _count(con, "SELECT count(*) FROM pick"), "of": of, **_pairs(con, f"""
                SELECT count(*), count(*) FILTER (WHERE abs(a.w - b.w) <= least({WEIGHT_POINTS}, greatest({WEIGHT_SHARE} * greatest(abs(a.w), abs(b.w)), {WEIGHT_ROUND})) + 1e-9) FROM (SELECT own.* FROM own JOIN pick USING (etf, as_of)) a
                FULL JOIN (SELECT ti.* FROM ti WHERE etf IN (SELECT etf FROM pick)) b USING (etf, ticker)""")},
            **_day(con, "SELECT max(as_of) FROM pick")}


IV_SOURCES = {"ThetaData": "thetadata", "IBKR": "ibkr", "Unusual Whales": "uw"}
ENDED_DAYS = 14


def _iv(con) -> dict:
    """30-day implied volatility of the same company and session: each source's newest 40 days against ThetaData's. ``day`` is
    the newest session a source shares with ThetaData: each has its own, because two of them ended."""
    con.execute("""CREATE TEMP TABLE iv AS SELECT session_date, ticker, split_part(source, '/', 1) AS source, any_value(volatility) AS v
        FROM options.iv_daily WHERE days = 30 AND volatility > 0 AND session_date > current_date - 400 GROUP BY 1, 2, 3""")
    out = {}
    for name, source in IV_SOURCES.items():
        last = con.execute("SELECT max(session_date) FROM iv WHERE source = ?", (source,)).fetchone()[0]
        if last is None:
            continue
        newest = f"SELECT * FROM iv WHERE source = '{source}' AND session_date > DATE '{last}' - 40"
        out[name] = {"has": _count(con, f"SELECT count(DISTINCT ticker) FROM ({newest})")}
        if (date.today() - last).days > ENDED_DAYS:
            out[name]["to"] = last.isoformat()
        if name != "ThetaData":
            out[name] |= _pairs(con, f"""SELECT count(*), count(*) FILTER (WHERE abs(a.v / b.v - 1) <= 0.05)
                FROM iv a JOIN ({newest}) b USING (session_date, ticker) WHERE a.source = 'thetadata'""") | _day(con, f"""
                SELECT max(a.session_date) FROM iv a JOIN ({newest}) b USING (session_date, ticker) WHERE a.source = 'thetadata'""")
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
         (Source("Alpha Vantage", "first", rhythm="Mon, Thu, Sun"), Source("Yahoo", "fills", "yfinance/estimates", rhythm="Mon, Thu, Sun"),
          Source("TradingView", "check", "tradingview/float"), Source("EODHD", "check", note="the same feed", rhythm="Once")),
         ("Nasdaq", "FMP"), (), _estimates,
         "EODHD is that feed too: 31,610 of 31,612 past quarters are Alpha Vantage's numbers (26 Dec 2026). TradingView is another feed. "
         "29 Dec 2026: it was within 5 cents of Alpha Vantage for 80% of 2,888 companies."),
    Kind("earnings_calendar", "Earnings calendar", "same day as the 8-K", "earnings releases",
         (Source("Finnhub", "first", "finnhub/earnings_calendar"), Source("Alpha Vantage", "fills", "alphavantage/earnings_calendar"),
          Source("Nasdaq", "check", "nasdaq/earnings_calendar")), ("TradingView",), ("fundamentals",), _calendar,
         "29 Dec 2026: the three together had the right day for 39 of 65 releases, Nasdaq alone for 38."),
    Kind("reported_eps", "Reported EPS", "within 1 cent", "reports",
         (Source("Alpha Vantage", "first", "alphavantage/earnings"), Source("Yahoo", "first", "yfinance/earnings"),
          Source("SEC", "check", "sec/companyfacts", note="GAAP, another figure")), ("TradingView", "Nasdaq", "Finnhub"), (), _reported,
         "29 Dec 2026: 94% were the same for reports of April to June, 63% since July. Where they differ, Alpha Vantage has the GAAP "
         "number twice as often as Yahoo."),
    Kind("report_days", "Past report days", "same day as an 8-K", "quarters",
         (Source("Compustat", "first", "wrds/fundq"), Source("Unusual Whales", "fills", rhythm="Ended")), (), ("fundamentals",), _report_days),
    Kind("prices", "Daily prices", "within 0.01% or half a cent", "closes",
         (Source("Compustat", "first", "wrds/prices"), Source("Yahoo", "fills", "yfinance/bars", note="other companies"),
          Source("Alpaca", "check", "alpaca/bars")), (), ("prices",), _prices),
    Kind("float", "Free float", "within 5%", "companies",
         (Source("TradingView", "first", "tradingview/float"), Source("Yahoo", "check", "yfinance/float")), ("FMP",), (), _float,
         "29 Dec 2026: the two give the same total shares for 91%, so the gap is in the float itself, not in the share count or its age."),
    Kind("fundamentals", "Fundamentals", "within 0.5%", "quarterly values",
         (Source("SEC", "first", "sec/companyfacts"), Source("Compustat", "check", "wrds/fundq")), (), ("fundamentals",), _statements),
    Kind("segments", "Business segments", "add up to the revenue, 2%", "companies",
         (Source("SEC", "first", "sec/filings"), Source("Compustat", "fills", "wrds/segments")), (), ("fundamentals",), _segments,
         "Sales between segments count in a segment and not in the revenue, so a sum above it is not always an error."),
    Kind("fx", "Exchange rates", "within 1%", "currency days",
         (Source("Compustat", "first", "wrds/exrt"), Source("Yahoo", "fills", "yfinance/fx")), ("ECB", "Bank of Canada"), (), _fx,
         "29 Dec 2026: Yahoo's rate of a day is nearer to Compustat's of the day before. Compared that way 94% agree."),
    Kind("index_members", "Index membership", "in both lists", "members",
         (Source("Fund files", "first", "funds/index_holdings"), Source("Compustat", "check", "wrds/idxcst_his")), (), ("spine",), _index),
    Kind("etf_holdings", "ETF holdings", "weight within 10%, at most 0.25 points", "holdings",
         (Source("Fund files", "first", "funds/etf_holdings"), Source("TickerInside", "fills", "tickerinside/archive"),
          Source("SEC", "check", "sec/nport", note="no day in common yet")), ("Alpha Vantage",), (), _etf),
    Kind("iv", "Implied volatility, 30 days", "within 5%", "company days",
         (Source("ThetaData", "first", "thetadata/option_chain"), Source("IBKR", "check", "ibkr/iv_history"),
          Source("Unusual Whales", "check", "uw/iv_history")), (), ("options",), _iv,
         "29 Dec 2026: the gap grows with the level. IBKR and ThetaData agree on 78% of company days under 30% volatility, on 43% above 60%."),
    Kind("option_chain", "Option chain", "same open interest", "contracts",
         (Source("ThetaData", "first", "thetadata/option_chain"), Source("Alpaca", "check", rhythm="Until 10 Dec")), (), (), _chain,
         "Alpaca's chain was turned off on 11 Dec 2026, the day ThetaData's began: the two share no day to compare."),
)


# ── the rule ──

def _share(entry: dict) -> float | None:
    """Per cent, cut to one decimal and not rounded: 94.96 is not the 95 that "agree" asks, 99.96 not all of them."""
    return 1000 * entry["same"] // entry["compared"] / 10 if entry.get("compared", 0) >= LEAST else None


def word(share: float | None) -> str:
    return "not tested" if share is None else "agree" if share >= AGREE else "look" if share >= LOOK else "differ"


ORDER = ("differ", "look", "one feed", "agree", "not tested")      # what asks for a look comes first


def one_feed(entry: dict) -> bool:
    """From ``LOOK`` and not ``AGREE``: the two are fetched days apart, and a round that lags must not turn one feed into an
    agreement. Two feeds of their own are far below it (TradingView is within a whole cent for 60 %)."""
    return entry.get("compared", 0) >= LEAST and 100 * entry.get("equal", 0) / entry["compared"] >= LOOK


def judged(found: dict, day: str) -> dict:
    """A kind's stored entry after a read; too few rows at every source leave it unjudged. A reader whose sources no longer
    share today says which ``day`` its rows are of."""
    day = found.pop("day", None) or day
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
    """``--print``: read and say, store no result (a first look at a new reader)."""
    keep = "--print" not in (sys.argv[1:] if argv is None else argv)
    from revenuechaser.rcdata import ops
    from revenuechaser.scripts import board_fetch
    started = time.monotonic()
    skipped = NOT_RUN
    print(json.dumps({"status": "waiting", "for": "an idle dashboard", "at_most_minutes": WAIT_S // 60}), flush=True)
    try:
        busy = "; ".join(board_fetch._wait_idle(started + WAIT_S))
    except (httpx.HTTPError, ValueError) as exc:
        busy, skipped = f"the dashboard does not answer: {type(exc).__name__}", NO_ANSWER
    states, day, after, failed = _states(), datetime.now(AMS).date().isoformat(), {}, False
    for kind in KINDS:
        before = states.get(kind.key, {})
        if busy := busy or _building():
            # an earlier failure stands until a run judges the kind; the reason can name a folder: printed only
            old = before.get("why")
            after[kind.key] = {**before, "why": skipped if old in (None, NOT_RUN) else old}
            continue
        try:
            after[kind.key] = judged(_read(kind), day)
        except FileNotFoundError:                       # its name can be a ticker's
            after[kind.key] = {**before, "why": "no input: a file is gone"}
        except NoInput as exc:
            after[kind.key] = {**before, "why": f"no input: {exc}"}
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


def _rhythm(source: Source, to: str | None) -> str | None:
    if to:
        return f"Until {date.fromisoformat(to):%-d %b}"
    if source.rhythm or source.dataset is None:
        return source.rhythm
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import ops
    return newdata._cadence(source.dataset, ops.schedule_get(source.dataset)).capitalize()


def report() -> dict:
    """``{ran, kinds: [{key, name, rule, unit, state, share, compared, tested, why, says, candidates, sources: [{name, role, rhythm,
    note, reference, has, of, compared, share, closest}]}]}``: every kind, also one that was never tested, in ``ORDER``, the furthest apart first.

    A kind's own number and day are those of its source that is furthest apart, so that one that agrees hides none that differs. ``closest`` marks a source at least ``LEAD`` points nearer to the filing than the first one. ``says`` are
    the sentences under the name. Two sources that carry one feed agree and prove nothing: another source that was compared
    decides, and without one the state is ``one feed``."""
    states, kinds = _states(), []
    for kind in KINDS:
        entry = states.get(kind.key, {})
        found = entry.get("sources", {})
        rows = [{"name": s.name, "role": s.role, "rhythm": _rhythm(s, f.get("to")), "note": s.note, "has": f.get("has"), "of": f.get("of"),
                 "compared": f.get("compared"), "share": _share(f), "reference": bool(found) and s.name in found and "same" not in f,
                 "closest": False} for s in kind.sources for f in (found.get(s.name, {}),)]
        shares = [r for r in rows if r["share"] is not None]
        same = next((name for name, f in found.items() if one_feed(f)), None)
        checks = [r for r in shares if r["name"] != same] or shares
        lead, worst, says = shares[0] if shares else None, min(checks, key=lambda r: r["share"], default=None), []
        if len(shares) > 1 and not any(r["reference"] for r in rows):
            best = max(shares, key=lambda r: r["share"])
            if best["share"] >= lead["share"] + LEAD:
                best["closest"] = True
                says.append(f"{best['name']} passes this test more often than {lead['name']}, the first source.")
        if same:
            says.append(f"{same} gives the same number as {rows[0]['name']} to four decimals, with the same analysts, for "
                        f"{100 * found[same]['equal'] / found[same]['compared']:.0f}%: one feed, so {same} is no check.")
        says += [kind.known] if kind.known else []
        share, why = worst and worst["share"], entry.get("why") if entry else "never run"
        state = "one feed" if worst and worst["name"] == same else word(share)
        if state == "agree" and why not in (None, NOT_RUN):
            state = "not tested"
        kinds.append({"key": kind.key, "name": kind.name, "rule": kind.rule, "unit": kind.unit, "state": state, "share": share,
                      "compared": worst and worst["compared"],
                      "tested": (worst and found[worst["name"]].get("day")) or entry.get("tested"), "why": why, "says": says,
                      "candidates": list(kind.candidates), "sources": rows})
    kinds.sort(key=lambda k: (ORDER.index(k["state"]), k["share"] or 0))
    return {"ran": states.get("_run", {}).get("at"), "kinds": kinds}
