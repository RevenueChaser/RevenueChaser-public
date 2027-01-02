"""The read API of the market store (D4): the only place a board gets market data, and the only SQL it runs.

Five serving kinds: ``market`` (``market_series``, ``spx_expiry_strike``), since PR 5 the identity ``spine``
(``universe``, ``identity``, ``membership``), since PR 7 ``prices`` (``security_ids``, ``bars``, ``actions``,
``shares``, ``market_cap``, ``latest_market``), since PR 16 ``ownership`` (``holders_13f``, ``periods_13f``,
``finra_short_interest``, ``shortable``, ``threshold_list``, ``fails_to_deliver``, ``insider_transactions``,
``beneficial_ownership``), and since PR 12 the ``fundamentals`` layer (``statements``, ``earnings_events``,
``estimates``, ``filing_text``, ``segments``, ``customers``, ``peers``, ``revisions``).

Every row comes back with its provenance (``session_date``, ``source``, ``fetched_at``, ``source_as_of``, ``run_id``)
and ``status``, the newest ``dataset_check`` result of its dataset (``never_checked`` before the first,
``status_unknown`` when ``ops.sqlite`` cannot be read, #228). Each call
opens the live serving file read-only and closes it again (``serving.read_live`` over ``serving.open_read``), and
counts one read of its table in the read log. No serving file yet means no rows, not an error: the status says
why; a file the builder swapped away while the read was in hand is read again on the new build (#1182), because
for a board row an empty answer is read as data and not as an absence.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, timedelta
from typing import Iterable, Mapping

from ..core import calendar
from . import ops, serving

logger = logging.getLogger(__name__)

NEVER_CHECKED = "never_checked"
# #228 item 5: the status read failed (a locked ops.sqlite); the rows were read and are served.
STATUS_UNKNOWN = "status_unknown"
DATASET_OF_TABLE = {"market_series": "market_series", "spx_gamma_expiry_strike": "uw/spot_expiry_strike",
                    "spx_greek_expiry_strike": "uw/greek_expiry_strike",
                    "economic_event": "public/economic_calendar", "fda_event": "public/fda_calendar",
                    "ai_debt": "tickerinside/ai_debt", "ipo_event": "finnhub/ipo_calendar",
                    "market_news": "finnhub/market_news", "company_news": "finnhub/company_news",
                    "prediction_market": "kalshi/macro_odds",
                    "security": "spine/security", "security_history": "spine/security",
                    "gics_history": "spine/security", "index_membership": "funds/index_holdings",
                    "fund": "sec/company_tickers_mf", "etf_holdings": "funds/etf_holdings", "etf": "spine/security",
                    "my_universe": "spine/security", "my_universe_changes": "spine/security",
                    "etf_class": "spine/security", "etf_class_changes": "spine/security",
                    "etf_theme": "spine/security"}
KIND_OF_TABLE = {"market_series": "market", "spx_gamma_expiry_strike": "market",
                 "spx_greek_expiry_strike": "market", "economic_event": "market",
                 "fda_event": "market", "ai_debt": "market", "ipo_event": "market",
                 "market_news": "market", "company_news": "market", "prediction_market": "market",
                 "security": "spine", "security_history": "spine", "gics_history": "spine",
                 "index_membership": "spine", "fund": "spine", "etf_holdings": "spine", "etf": "spine",
                 "my_universe": "spine", "my_universe_changes": "spine",
                 "etf_class": "spine", "etf_class_changes": "spine", "etf_theme": "spine"}
# The ownership store (PR 16).
DATASET_OF_TABLE.update({"sec13f_ticker_period": "ownership/serve", "sec13f_periods": "ownership/serve",
                         "sec13f_cusip_map": "ownership/serve", "sec13f_filer_breaks": "ownership/serve",
                         "sec13f_type_holdings": "ownership/serve", "sec13f_type_sector": "ownership/serve",
                         "sec13f_type_flow": "ownership/serve", "sec13f_filer_style": "ownership/serve",
                         "sec13f_filer_holdings": "ownership/serve", "sec13f_corrected": "ownership/serve",
                         "sec13f_filer_type": "ownership/serve",
                         **{t: "ownership/serve" for t in ("sec13f_option_exposure", "sec13f_filer_options",
                                                           "sec13f_prn_par", "sec13f_reported_by",
                                                           "sec13f_late_reveals", "sec13f_option_holders",
                                                           "sec13f_prn_holders")},
                         "sec13f_filer_period": "ownership/serve",
                         "sec13f_filings": "sec/13f", "sec13f_data_sets": "sec/13f_sets_listed",
                         "finra_short_interest": "finra/short_interest", "ibkr_shortable": "ibkr/shortable",
                         "regsho_threshold": "regsho/threshold", "sec_ftd": "sec/ftd",
                         "insider_transactions": "sec/form4", "beneficial_ownership": "sec/13dg",
                         "uw_institution": "ownership/serve",                 # frozen since F31 (uw_frozen)
                         "uw_institution_succession": "ownership/serve", "etf_holdings_nport": "sec/nport",
                         "etf_holdings_nport_history": "sec/nport", "fund_swap_exposure": "sec/nport",
                         "fund_private_holding": "sec/nport", "fund_debt_holding": "sec/nport",
                         "mf_holdings_nport": "sec/nport",
                         "mf_ticker_ownership": "sec/nport",
                         "etf_passive_ownership": "tickerinside/ownership", "house_ptr": "house/ptr", "senate_ptr": "senate/ptr",
                         "lobbying_filing": "lda/lobbying",
                         "gleif_isin_lei": "gleif/lei"})
KIND_OF_TABLE.update({t: "ownership" for t in ("sec13f_ticker_period", "sec13f_periods", "sec13f_cusip_map",
                                               "sec13f_filer_breaks", "sec13f_type_holdings",
                                               "sec13f_type_sector", "sec13f_type_flow", "sec13f_filer_style",
                                               "sec13f_filer_holdings", "sec13f_corrected", "sec13f_filer_period",
                                               "sec13f_filer_type",
                                               "sec13f_option_exposure", "sec13f_filer_options", "sec13f_prn_par",
                                               "sec13f_reported_by", "sec13f_late_reveals",
                                               "sec13f_option_holders", "sec13f_prn_holders",
                                               "sec13f_filings", "sec13f_data_sets",
                                               "finra_short_interest",
                                               "ibkr_shortable", "regsho_threshold", "sec_ftd",
                                               "insider_transactions", "beneficial_ownership",
                                               "uw_institution", "uw_institution_succession",
                                               "etf_holdings_nport", "etf_holdings_nport_history", "fund_swap_exposure",
                                               "fund_private_holding", "fund_debt_holding", "mf_holdings_nport",
                                               "mf_ticker_ownership",
                                               "etf_passive_ownership",
                                               "house_ptr", "senate_ptr", "lobbying_filing",
                                               "gleif_isin_lei")})


def missing(kind: str, dataset: str | None = None) -> str | None:
    """Why a board has no rows from ``kind``'s builder file, or None when it is there (and ``dataset`` has built).

    A read of a missing file returns no rows (``_rows``), so a board that shows "no data" says why with this: the
    one reason text for every board once the old-store fallbacks are gone (#642 F3). ``dataset`` names the dataset
    whose first build the board waits for. Never creates ``ops.sqlite`` (a page read, #336)."""
    if not serving.live_path(kind).exists():
        return f"no {kind}.duckdb yet"
    if dataset is not None:
        try:
            built = ops.ever_built(dataset)
        except Exception as exc:  # noqa: BLE001 - an unreadable ops store must not blank a file that is there
            logger.warning("build state read failed for %s: %s", dataset, exc)
            return None
        if not built:
            return f"{dataset} has not built yet"
    return None


_WARNED_NO_FILE: set[str] = set()


def _warn_no_file(kind: str) -> None:
    """One WARNING a process and kind for a read that found no live file (#1644). The empty answer is right for a
    board, which shows ``missing()``'s reason; a script that reads with the data root unset (``RC_MARKET_DIR``) got
    the same empty answer and could not tell "no bars" from "wrong folder"."""
    if kind in _WARNED_NO_FILE:
        return
    _WARNED_NO_FILE.add(kind)
    hint = "" if os.getenv("RC_MARKET_DIR", "").strip() else "; RC_MARKET_DIR is not set, so this is the checkout's folder"
    logger.warning("no %s.duckdb at %s: the read returns no rows%s", kind, serving.live_path(kind), hint)


def dataset_status(dataset: str) -> str:
    try:
        check = ops.read_latest_check(dataset)      # never creates ops.sqlite: a page read (#336)
    except Exception as exc:  # noqa: BLE001 - #228 item 5: a locked ops.sqlite must not blank rows already read
        logger.warning("status read failed for %s: %s", dataset, exc)
        return STATUS_UNKNOWN
    return check["result"] if check else NEVER_CHECKED


def _rows(table: str, sql: str, params: list, *, missing_table_ok: bool = False) -> list[dict]:
    """The rows of one SELECT, through a read-only handle on the table's kind.

    ``missing_table_ok`` is for a table that a file built before it existed does not have - a report added to a
    kind later. Without it such a read raises a catalog error, which on a page render is a 500 where "no rows yet"
    is the truth. It is off by default on purpose: for every other table, a name the file does not have is a typo,
    and the catalog's column guard exists to make that loud rather than silent.
    """
    ops.read_log.bump(table)

    def query(con):
        # A table this module also names as a reader (``etf_holdings``) would otherwise resolve to the Python
        # function through DuckDB's replacement scan, not to "does not exist", when the file lacks the table.
        con.execute("SET python_enable_replacements = false")
        try:
            cur = con.execute(sql, params)
        except Exception as exc:  # noqa: BLE001 - duckdb's catalog error is not a public class here
            if missing_table_ok and "does not exist" in str(exc) and table in str(exc):
                return None
            raise
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    try:
        # #1182: a read the builder's swap caught mid-flight is read again on the new build, not a 500.
        rows = serving.read_live(KIND_OF_TABLE[table], query)
    except serving.ServingFileMissing:
        _warn_no_file(KIND_OF_TABLE[table])
        return []
    if rows is None:                       # the table is not in this file (``missing_table_ok``)
        return []
    dataset = DATASET_OF_TABLE[table]
    if dataset is None:
        # A table several datasets write: each row's status is its own source's newest check.
        seen: dict[str, str] = {}
        for r in rows:
            src = str(r.get("source") or "")
            r["status"] = seen[src] if src in seen else seen.setdefault(src, dataset_status(src))
        return rows
    status = dataset_status(dataset)
    for r in rows:
        r["status"] = status
    return rows


def _day(value) -> date | None:
    return None if value is None else (value if isinstance(value, date) else date.fromisoformat(str(value)))


def market_series(series_ids: Iterable[str] = (), start=None, end=None, prefix: str | None = None) -> list[dict]:
    """Observations of ``series_ids`` with ``start <= obs_date <= end`` (either bound optional), by series and date.

    ``prefix`` takes every series whose id starts with it instead of naming them one by one: the CFTC report's
    fields are built from the provider's own row, so the caller has a common start and not a list. Naming neither
    is no rows, as an empty list has always been - never the whole table.
    """
    ids = [str(s) for s in series_ids]
    if not ids and not prefix:
        return []
    if ids:
        sql = f"SELECT * FROM market_series WHERE series_id IN ({', '.join('?' * len(ids))})"
        params: list = list(ids)
    else:
        sql, params = "SELECT * FROM market_series WHERE series_id LIKE ?", [f"{prefix}%"]
    if start is not None:
        sql += " AND obs_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND obs_date <= ?"
        params.append(_day(end))
    return _rows("market_series", sql + " ORDER BY series_id, obs_date, source", params)


def economic_calendar(snapshot_date=None) -> list[dict]:
    """The economic calendar as of one snapshot day (default: the newest held), by event time: TradingView's and the
    Fed's rows when that day has them, else UW's (market 6, #1433).

    A file built before market 3 has no ``economic_event``: that reads as no rows, not an error."""
    where, params = "snapshot_date = (SELECT max(snapshot_date) FROM economic_event)", []
    if snapshot_date is not None:
        where, params = "snapshot_date = ?", [_day(snapshot_date)]
    return _rows("economic_event", f"SELECT * FROM economic_event WHERE {where} AND {_ECON_PREFERRED} "
                 "ORDER BY event_ts, event, type", params, missing_table_ok=True)


def economic_events(fetched_after: float | None = None) -> list[dict]:
    """Every held snapshot day of the economic calendar, oldest fetch first; ``fetched_after`` (epoch seconds) keeps
    only the rows of newer fetches. Each snapshot day holds that day's newest fetch (``public/economic_calendar``).

    A file built before market 3 has no ``economic_event``: that reads as no rows, not an error."""
    sql, params = f"SELECT * FROM economic_event WHERE {_ECON_PREFERRED}", []
    if fetched_after is not None:
        sql, params = sql + " AND fetched_at > ?", [float(fetched_after)]
    return _rows("economic_event", sql + " ORDER BY fetched_at, event_ts, event, type", params, missing_table_ok=True)


#: Market 6 (#1433): a snapshot day that holds a keyless source's rows (TradingView, the Fed) is read from them, and
#: UW's rows of that day are left out, so a board never sees one release twice under two names. A day only UW
#: fetched reads as before. A file built before market 6 has every row from UW, so this reads it unchanged.
_ECON_PREFERRED = ("(source <> 'uw' OR snapshot_date NOT IN "
                   "(SELECT snapshot_date FROM economic_event WHERE source <> 'uw'))")
#: The same rule for the FDA calendar: the SEC's and the Federal Register's rows of a day, else UW's.
_FDA_PREFERRED = "(source <> 'uw' OR snapshot_date NOT IN (SELECT snapshot_date FROM fda_event WHERE source <> 'uw'))"


def fda_calendar(snapshot_date=None) -> list[dict]:
    """The FDA calendar (the SEC's 8-Ks and the Federal Register, else UW; market 6, #1433) as of one snapshot day (default: the newest held), by target date.

    A row's ``target_date`` is the day its ``target_text`` resolves to, and ``target_precision`` says what the text
    said (``day``, ``month``, ``quarter``, ``half``, ``mid``, ``late``), so a quarter is never read as a day.

    A file built before market 5 has no ``fda_event``: that reads as no rows, not an error."""
    where, params = "snapshot_date = (SELECT max(snapshot_date) FROM fda_event)", []
    if snapshot_date is not None:
        where, params = "snapshot_date = ?", [_day(snapshot_date)]
    return _rows("fda_event", f"SELECT * FROM fda_event WHERE {where} AND {_FDA_PREFERRED} "
                 "ORDER BY target_date, ticker, drug", params, missing_table_ok=True)


def fda_events(fetched_after: float | None = None) -> list[dict]:
    """Every held snapshot day of the FDA calendar, oldest fetch first; ``fetched_after`` (epoch seconds) keeps only
    the rows of newer fetches. Each snapshot day holds that day's newest fetch (``public/fda_calendar``).

    A file built before market 5 has no ``fda_event``: that reads as no rows, not an error."""
    sql, params = f"SELECT * FROM fda_event WHERE {_FDA_PREFERRED}", []
    if fetched_after is not None:
        sql, params = sql + " AND fetched_at > ?", [float(fetched_after)]
    return _rows("fda_event", sql + " ORDER BY fetched_at, target_date, ticker, drug", params,
                 missing_table_ok=True)


def ipo_calendar(snapshot_date=None) -> list[dict]:
    """Finnhub's IPO calendar (#1855) as of one snapshot day (default: the newest held), by listing day.

    ``calendar_symbol`` is the source's own text, empty where it gives none: not a spine ticker.
    A file built before market 8 has no ``ipo_event``: that reads as no rows, not an error."""
    where, params = "snapshot_date = (SELECT max(snapshot_date) FROM ipo_event)", []
    if snapshot_date is not None:
        where, params = "snapshot_date = ?", [_day(snapshot_date)]
    return _rows("ipo_event", f"SELECT * FROM ipo_event WHERE {where} ORDER BY ipo_date, name", params,
                 missing_table_ok=True)


def market_news(fetched_after: float | None = None) -> list[dict]:
    """Finnhub's market stories of the last week (#1857), oldest fetch first; ``fetched_after`` (epoch seconds)
    keeps only the rows of newer fetches, which is how the News pass copies each story into its Market lane once.

    A file built before market 9 has no ``market_news``: that reads as no rows, not an error."""
    sql, params = "SELECT * FROM market_news", []
    if fetched_after is not None:
        sql, params = sql + " WHERE fetched_at > ?", [float(fetched_after)]
    return _rows("market_news", sql + " ORDER BY fetched_at, news_id", params, missing_table_ok=True)


def company_news(ticker: str, published_from: float = 0.0) -> list[dict]:
    """Finnhub's stories on ``ticker`` published at or after ``published_from`` (epoch seconds), newest first
    (#1857). Read only by the list a click on a name opens: never a lane of the News page, never the reading.

    A file built before market 9 has no ``company_news``: that reads as no rows, not an error."""
    return _rows("company_news", "SELECT * FROM company_news WHERE ticker = ? AND published_at >= ? "
                 "ORDER BY published_at DESC, news_id", [str(ticker).strip().upper(), float(published_from)],
                 missing_table_ok=True)


def ipo_events(fetched_after: float | None = None) -> list[dict]:
    """Every held snapshot day of the IPO calendar, oldest fetch first; ``fetched_after`` (epoch seconds) keeps only
    the rows of newer fetches. Each snapshot day holds that day's newest fetch (``finnhub/ipo_calendar``).

    A file built before market 8 has no ``ipo_event``: that reads as no rows, not an error."""
    sql, params = "SELECT * FROM ipo_event", []
    if fetched_after is not None:
        sql, params = sql + " WHERE fetched_at > ?", [float(fetched_after)]
    return _rows("ipo_event", sql + " ORDER BY fetched_at, ipo_date, name", params, missing_table_ok=True)


def prediction_odds(snapshot_date=None) -> list[dict]:
    """Kalshi's contracts on Fed decisions and inflation (#1819) as of one snapshot day (default: the newest held), by
    series, closing time and strike. For the Implied Probability board only: Kalshi's permission keeps the rows on
    this machine, so no job, mail, prompt or log reads them (``test_kalshi_macro_odds_1819.py`` holds it).

    A file built before market 10 has no ``prediction_market``: that reads as no rows, not an error."""
    where, params = "snapshot_date = (SELECT max(snapshot_date) FROM prediction_market)", []
    if snapshot_date is not None:
        where, params = "snapshot_date = ?", [_day(snapshot_date)]
    return _rows("prediction_market", f"SELECT * FROM prediction_market WHERE {where} "
                 "ORDER BY series_ticker, closes_at, event_ticker, floor_strike, market_ticker", params,
                 missing_table_ok=True)


def ai_debt() -> list[dict]:
    """Every data set of TickerInside's AI infrastructure debt (#1753): its ``total``, ``kind`` and ``borrower`` rows,
    by data set. A file built before market 7 has no ``ai_debt``: that reads as no rows, not an error."""
    return _rows("ai_debt", "SELECT * FROM ai_debt ORDER BY dataset, row_kind, row_key", [], missing_table_ok=True)


def spx_expiry_strike(session_date, min_dte: int = 0, max_dte: int = 1) -> list[dict]:
    """SPX spot gamma by expiry and strike for one session, ``min_dte <= dte <= max_dte``."""
    sql = ("SELECT * FROM spx_gamma_expiry_strike WHERE session_date = ? AND dte BETWEEN ? AND ? "
           "ORDER BY expiry, strike")
    return _rows("spx_gamma_expiry_strike", sql, [_day(session_date), int(min_dte), int(max_dte)])


def spx_greek_expiry_strike(session_date, min_dte: int = 0, max_dte: int = 3_650) -> list[dict]:
    """SPX greek exposure (gex, delta, charm, vanna) by expiry and strike for one session, ``min_dte <= dte <=
    max_dte``.

    ``dte`` is UW's own **calendar**-day count, the measure the SPX Gamma board's DTE bands are written in; the
    sibling ``spx_expiry_strike`` counts NYSE sessions, so the two columns are not interchangeable. The default
    range is the whole chain, because the bands this feeds (0-30 … 365+ and ALL) read every expiry.
    """
    sql = ("SELECT * FROM spx_greek_expiry_strike WHERE session_date = ? AND dte BETWEEN ? AND ? "
           "ORDER BY expiry, strike")
    return _rows("spx_greek_expiry_strike", sql, [_day(session_date), int(min_dte), int(max_dte)])


def watchlists() -> dict[str, list[dict]]:
    """The two lists the jobs read (D2), for a page: ``{"option": rows, "stock": rows}``, each by ticker, a row
    ``{ticker, added_at, added_by, note}``. Operational state, not market data: no provenance and no ``status``.
    They live in ``boards/watchlists.duckdb`` as the lists marked ``option`` and ``stock`` (plan v5 step 7g; avo,
    18 Nov 2026: "listeni tek bir kaynaktan almalisin"). A page shows an unreadable list as empty; a job never
    calls this, it calls :func:`watched`, which raises."""
    out = {}
    for kind in ops.WATCH_KINDS:
        ops.read_log.bump(f"watchlist_{kind}")
        try:
            out[kind] = _job_items(kind)
        except JobListUnreadable:
            out[kind] = []
    return out


def watched(kind: str) -> set[str]:
    """The tickers of one job list (``option`` or ``stock``): the one accessor a job and a board use. Strict
    (:func:`job_list`): an unreadable list raises :class:`JobListUnreadable`, it is never an empty set."""
    ops.read_log.bump(f"watchlist_{kind}")
    return set(job_list(kind))


#: The lists a board treats as avo's picks: every list of his own (``feeds`` ``""``) and the stock job list (avo,
#: 18 Nov 2026 22:31 Amsterdam: "Artik watchlist.duckbd den secmeliler"; a watch list holds tickers picked inside
#: My Universe). Earnings Radar, Welcome and News read this; LEAPS' "My lists" reads the same lists in the page.
PICKED = ("", "stock")


def picked(feeds: Iterable[str] = PICKED) -> set[str]:
    """The tickers on any list marked one of ``feeds`` (:func:`job_list`), for a board's "watched" names. A list
    that cannot be read is logged and left out, so one bad list never empties the others; a job that must fail on
    an unreadable list calls :func:`job_list` itself."""
    out: set[str] = set()
    for feeds_ in feeds:
        try:
            out.update(job_list(feeds_))
        except JobListUnreadable as e:
            logger.warning("watch lists %r not read: %s", feeds_ or "own", e)
    return out


class JobListUnreadable(RuntimeError):
    """A job's watch list could not be read: no file, no list marked for the job, a lock that did not clear, or a
    failed query. Never an empty answer: a job that reads "no names" for any of these would drop its whole list."""


def job_list(feeds: str) -> list[str]:
    """The US-listed tickers (a spread, a series or a foreign symbol is no ticker a job can fetch) of every
    watch list marked for the job group ``feeds`` (``wl_list.feeds``), sorted, read from
    ``boards/watchlists.duckdb`` (plan v5 step 7c of the spine classification, avo's A: the jobs read the lists he
    edits).

    Strict, unlike ``module_watchlists.store`` (whose readers answer ``[]`` for a missing file, a lock and a SQL
    error alike): an empty list here only ever means a marked list that holds no ticker. Everything else raises
    :class:`JobListUnreadable`, so the run fails and the next one tries again. The handle is ``rawstore.connect``
    (the one opener of a board file), which waits out the dashboard's lock: it holds the file while it serves a
    watch-list request and a second process is refused at once (measured on homesrv, 18 Nov 2026: 9 of 20 opens
    refused during 40 page loads, 20 of 20 open when idle). ``connect`` applies no schema, and the file is checked
    first because a read-write open would create it.
    """
    return sorted({r["ticker"] for r in _job_items(feeds)})


_BARE_TICKER = ("i.ticker <> '' "
                # shortcut: a bare ``A-B`` reads as one ticker (BRK-B is on the option list), split it when a
                # marked list ever holds a bare spread
                "AND (i.coverage = 'us_equity' OR (i.exchange = '' AND i.ticker NOT LIKE '%/%'))")


def _job_query(feeds: str, sql: str) -> list[tuple]:
    """``sql`` (one ``?``: the feed) over the lists marked ``feeds``, strict: see :func:`job_list`."""
    import duckdb

    from ..core import rawstore
    path = rawstore.board_db_path("watchlists")
    if not path.is_file():
        raise JobListUnreadable(f"{path.name}: no such file")
    try:
        with rawstore.connect(read_only=True, db="watchlists") as con:
            if not con.execute("SELECT 1 FROM wl_list WHERE feeds = ?", [feeds]).fetchone():
                raise JobListUnreadable(f"{path.name}: no list is marked for {feeds!r}")
            return con.execute(sql, [feeds]).fetchall()
    except (duckdb.Error, rawstore.RawStoreError) as e:
        raise JobListUnreadable(f"{path.name}: {type(e).__name__}: {str(e)[:200]}") from e


def _job_items(feeds: str) -> list[dict]:
    """The rows behind :func:`job_list`, by ticker: ``{ticker, added_at, added_by, note}``. A bare ticker (no
    exchange prefix, what a board's button writes to a job list) counts beside a ``us_equity`` spelling."""
    rows = _job_query(feeds, "SELECT i.ticker, min(i.added_at), any_value(i.added_by), any_value(i.note) "
                             f"FROM wl_item i JOIN wl_list l USING (list_id) WHERE l.feeds = ? AND {_BARE_TICKER} "
                             "GROUP BY 1 ORDER BY 1")
    return [dict(zip(("ticker", "added_at", "added_by", "note"), r)) for r in rows]


def job_sections(feeds: str) -> list[dict]:
    """The lists marked ``feeds`` with their sections, in avo's order: ``{section, name, ticker, note}`` per fund
    (``section`` is the section's id, ``name`` its heading, ``note`` the item's hand-written note), and one row
    with ``ticker`` None for a section that holds no fund. Strict like :func:`job_list`. The Sector Rotation map
    and its industry layer read this (plan v5 step 7b): the section is the fund's group."""
    rows = _job_query(feeds, "SELECT s.section_id, s.name, i.ticker, i.note FROM wl_section s "
                             "JOIN wl_list l USING (list_id) LEFT JOIN wl_item i "
                             f"ON i.list_id = s.list_id AND i.section_id = s.section_id AND {_BARE_TICKER} "
                             "WHERE l.feeds = ? ORDER BY l.position, l.list_id, s.position, s.name, i.position, "
                             "i.symbol")
    return [dict(zip(("section", "name", "ticker", "note"), r)) for r in rows]


def job_lists_stamp() -> tuple:
    """What changes when the watch-list file is written: its path, and size and mtime of the file and of its
    write-ahead log. A reader that keeps a list in memory reads again when this differs."""
    from ..core import rawstore
    path = rawstore.board_db_path("watchlists")
    out = [str(path)]
    for p in (path, path.with_name(path.name + ".wal")):
        try:
            st = p.stat()
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


# ── The identity spine (PR 5) ─────────────────────────────────────────────────────────────────────────────────

def universe(tiers: Iterable[str] = ("A",)) -> list[dict]:
    """The ``security`` rows of ``tiers`` (Tier A by default: the names the boards screen), by ticker.

    Provenance: ``source`` / ``source_as_of`` / ``fetched_at`` / ``run_id`` of the SEC file the row came from, and each
    identifier's own ``*_source``; ``status`` is ``spine/security``'s newest check.
    """
    tiers = [str(t) for t in tiers]
    if not tiers:
        return []
    sql = f"SELECT * FROM security WHERE tier IN ({', '.join('?' * len(tiers))}) ORDER BY ticker"
    return _rows("security", sql, tiers)


def my_universe(kinds: Iterable[str] = ()) -> list[dict]:
    """The names we keep (``my_universe``, ``build/spine/my_universe.py``), by ticker; ``kinds`` narrows to
    ``stock``, ``etf`` or ``trust``.

    One row per ticker: what it is to us (``kind``, ``security_type``), the rule that let it in (``rule``,
    ``reason``), the ETF numbers behind that rule (``aum``, ``adv_usd_20d``) and the day it entered
    (``entered_on``). A spine file built before the table existed reads as no rows, not as an error, so a board
    that asks early shows "nothing yet" instead of a 500.
    """
    wanted = [str(k).strip().lower() for k in kinds if str(k or "").strip()]
    sql = "SELECT * FROM my_universe"
    if wanted:
        sql += f" WHERE kind IN ({', '.join('?' * len(wanted))})"
    return _rows("my_universe", sql + " ORDER BY ticker", wanted, missing_table_ok=True)


def my_universe_tickers(kinds: Iterable[str] = ()) -> set[str] | None:
    """The tickers of avo's own list, or ``None`` when the spine holds no ``my_universe`` table at all.

    ``my_universe`` answers [] both for a spine built before the table existed and for a list avo has emptied, and
    those mean opposite things: the first says "no list, apply your own rule", the second "keep nothing". Every
    caller that has a rule of its own to fall back on asks through here instead -- the boards' universe
    (``core/universe.py``), the companies the fundamentals build asks about
    (``rcdata/build/fundamentals/common.universe``) and the securities the prices store keeps
    (``rcdata/build/prices/universe.stored_tickers``) -- so one list decides all three.

    One open, not ``my_universe``'s read after a check of its own: a board render opens the spine once per distinct
    answer (``core/spine_reads``), and this is one of them.
    """
    wanted = [str(k).strip().lower() for k in kinds if str(k or "").strip()]
    ops.read_log.bump("my_universe")

    def query(con):
        if not con.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'my_universe'").fetchone()[0]:
            return None
        sql = "SELECT ticker FROM my_universe WHERE ticker IS NOT NULL"
        if wanted:
            sql += f" AND kind IN ({', '.join('?' * len(wanted))})"
        return {r[0] for r in con.execute(sql, wanted).fetchall()}

    try:
        return serving.read_live("spine", query)               # #1182
    except serving.ServingFileMissing:
        return None


def my_universe_changes(limit: int = 200) -> list[dict]:
    """The newest ``my_universe_changes`` rows (who entered or left, when and why), the most recent first.

    The table is append-only across builds, so this is the whole history the live file holds; ``limit`` is the
    board's page, not a window of the data.
    """
    return _rows("my_universe_changes", "SELECT * FROM my_universe_changes ORDER BY as_of DESC, change, ticker "
                                        f"LIMIT {int(limit)}", [], missing_table_ok=True)


def my_universe_spans(kinds: Iterable[str] = ()) -> list[dict]:
    """The dated universe: ``{ticker, kind, entered_on, left_on}``, one row per stay of a name in avo's list, from
    ``my_universe_changes``; ``kinds`` narrows to ``stock``, ``etf`` or
    ``trust``.

    A name is a member at the end of day ``D`` when ``entered_on <= D`` and ``left_on`` is NULL (still in) or after
    ``D``. Each build applies the rules to that build's own spine, so a span is the rule as it read on those days,
    and a name that has since left keeps its span (no survivorship). The record starts at the first build that wrote
    the table: before its ``as_of`` no span exists, which says "no snapshot", never "nobody". Rows are read in
    insertion order within a day (``rowid``): the build appends them chronologically (``spine/my_universe._changes``).
    """
    wanted = [str(k).strip().lower() for k in kinds if str(k or "").strip()]
    sql = "SELECT ticker, kind, change, as_of FROM my_universe_changes WHERE ticker IS NOT NULL AND as_of IS NOT NULL"
    if wanted:
        sql += f" AND kind IN ({', '.join('?' * len(wanted))})"
    rows = _rows("my_universe_changes", sql + " ORDER BY as_of, rowid", wanted, missing_table_ok=True)
    spans: list[dict] = []
    stay: dict[str, dict] = {}
    for r in rows:
        ticker, day = r["ticker"], _day(r["as_of"])
        if r["change"] == "entered" and ticker not in stay:          # ``my_universe.ENTERED`` / ``LEFT``
            stay[ticker] = {"ticker": ticker, "kind": r["kind"], "entered_on": day, "left_on": None}
            spans.append(stay[ticker])
        elif r["change"] == "left" and ticker in stay:
            stay.pop(ticker)["left_on"] = day
    return sorted(spans, key=lambda s: (s["ticker"], s["entered_on"]))


def etf_class(etfs: Iterable[str] = (), include_hidden: bool = True) -> list[dict]:
    """What each ETF of ``my_universe`` is (``etf_class``, ``build/spine/etf_class.py``, #1031), by ticker; ``etfs``
    narrows to those tickers. ``include_hidden=False`` leaves out the swap, leveraged and option-income funds
    (``hidden_by_default``; avo's B of 17 Nov 2026: hidden on a board unless its filter is switched on). A spine
    file built before the table existed reads as no rows."""
    wanted = sorted({str(e).strip().upper() for e in etfs if str(e or "").strip()})
    where = []
    if wanted:
        where.append(f"ticker IN ({', '.join('?' * len(wanted))})")
    if not include_hidden:
        where.append("NOT coalesce(hidden_by_default, false)")
    sql = "SELECT * FROM etf_class" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ticker"
    return _rows("etf_class", sql, wanted, missing_table_ok=True)


# Unusual Whales answers at most this many holdings a fund (measured on VTI, avo 2 Nov 2026, #358): a UW list of
# exactly this length is cut, not complete, so ``etf_holdings`` flags it (#354 C5).
UW_HOLDINGS_CAP = 250
#: How many days before a fund's newest day of ``etf_holdings`` a better source still wins over it (#1365 T4): a
#: week covers a holiday week and an issuer file a few days late, and a list older than that is no answer for today.
HOLDINGS_FRESH_DAYS = 7
#: The order a fund's sources are read in (#1365 T4): the issuer's own file (SPDR, iShares, ARK; any other provider
#: name is read as one), then TickerInside's daily layer, then its N-PORT layer, then Unusual Whales, whose list is
#: cut at ``UW_HOLDINGS_CAP``. ``etf_holdings_nport`` comes after all of them, in the board (#1063).
HOLDINGS_RANK = ("CASE WHEN provider = 'tickerinside' AND source_layer = 'sec_nport' THEN 3 "
                 "WHEN provider = 'tickerinside' THEN 2 WHEN provider = 'uw' THEN 4 ELSE 1 END")


def _holdings_day(marks: str) -> str:
    """``(etf, as_of)`` of the day each fund is read from: among its days within :data:`HOLDINGS_FRESH_DAYS` of its
    newest one, the best-ranked source (:data:`HOLDINGS_RANK`), then the newest of those. A fund's day holds one
    provider (the fetch writes one file a fund a day), so a day has one rank."""
    return (f"SELECT etf, as_of FROM (SELECT h.etf, h.as_of, min({HOLDINGS_RANK}) AS src_rank, f.newest FROM etf_holdings h "
            f"JOIN (SELECT etf, max(as_of) AS newest FROM etf_holdings WHERE etf IN ({marks}) GROUP BY etf) f "
            f"ON h.etf = f.etf WHERE h.as_of >= f.newest - INTERVAL {HOLDINGS_FRESH_DAYS} DAY GROUP BY h.etf, h.as_of, "
            "f.newest) QUALIFY row_number() OVER (PARTITION BY etf ORDER BY src_rank, as_of DESC) = 1")


def etf_holdings(etfs: Iterable[str]) -> list[dict]:
    """Every line (``etf``, ``as_of``, ``provider``, ``source_layer``, ``ticker``, ``name``, ``weight``) of each of
    ``etfs`` (upper-cased) on the day :func:`_holdings_day` picks for that fund (its best source within a week of
    its newest day, #1365 T4), by fund and weight (largest first). A line with no US ticker (a foreign
    listing) is not served (the build keeps ``ticker IS NOT NULL``); ``weight`` is NULL for a fund that publishes none.
    No line, or no spine file at all, is no rows (#642 F9; Sector Rotation reads this).

    Every row also carries ``truncated``: True when the fund's day came from Unusual Whales and holds exactly
    ``UW_HOLDINGS_CAP`` lines, which is UW's own answer cap (measured on VTI, avo 2 Nov 2026) and so says "this
    list is cut, not complete" (#354 C5). A reader that needs a whole list takes :func:`etf_holdings_nport`
    instead; a list from an issuer file is never flagged, however long it is."""
    wanted = sorted({str(e).strip().upper() for e in etfs if str(e or "").strip()})
    if not wanted:
        return []
    marks = ", ".join("?" * len(wanted))
    sql = (f"SELECT h.etf, h.as_of, h.provider, h.source_layer, h.ticker, h.name, h.weight FROM etf_holdings h "
           f"JOIN ({_holdings_day(marks)}) d ON h.etf = d.etf AND h.as_of = d.as_of "
           "ORDER BY h.etf, h.weight DESC NULLS LAST, h.ticker NULLS LAST")
    rows = _rows("etf_holdings", sql, wanted, missing_table_ok=True)
    lines: dict[str, int] = {}
    for r in rows:
        lines[r["etf"]] = lines.get(r["etf"], 0) + 1
    for r in rows:
        r["truncated"] = r.get("provider") == "uw" and lines[r["etf"]] == UW_HOLDINGS_CAP
    return rows


def etf_holdings_nport(etfs: Iterable[str]) -> list[dict]:
    """The lines (``etf``, ``as_of``, ``provider``, ``ticker``, ``name``, ``weight``), in :func:`etf_holdings`'s
    shape, of each of ``etfs`` (upper-cased) from its newest Form N-PORT report (``etf_holdings_nport``, the
    ownership store): ``as_of`` is the report date, ``weight`` the line's percent of net assets, ``provider``
    ``nport``. Only the lines whose CUSIP the spine holds are served there. Quarterly, so a reader takes it for a
    fund the daily file does not hold (#1063). No line, or no ownership file at all, is no rows."""
    wanted = sorted({str(e).strip().upper() for e in etfs if str(e or "").strip()})
    if not wanted:
        return []
    marks = ", ".join("?" * len(wanted))
    sql = ("SELECT etf_ticker AS etf, report_date AS as_of, 'nport' AS provider, ticker, issuer_name AS name, "
           f"pct_of_net_assets AS weight FROM etf_holdings_nport WHERE etf_ticker IN ({marks}) "
           "ORDER BY etf_ticker, pct_of_net_assets DESC NULLS LAST, ticker NULLS LAST")
    return _rows("etf_holdings_nport", sql, wanted, missing_table_ok=True)


# The 13F report period a fund's report date falls in: the last quarter end on or before it (a July 31 report is
# named with the June quarter's map, the newest a 13F filer can have answered by then).
_NPORT_PERIOD = "CAST(date_trunc('quarter', h.report_date + INTERVAL 1 DAY) - INTERVAL 1 DAY AS DATE)"


def etf_nport_quarters(etf: str) -> list[dict]:
    """The N-PORT quarters held for ``etf`` (upper-cased), newest first: ``quarter``, ``report_date``, ``holdings``
    (long-equity holdings), ``value`` (their dollars) and ``no_ticker`` (holdings no spine ticker names), from
    ``etf_holdings_nport_history`` (#1441). No quarter, or no ownership file, is no rows."""
    e = str(etf or "").strip().upper()
    if not e:
        return []
    sql = ("SELECT quarter, max(report_date) AS report_date, count(*) AS holdings, sum(currency_value) AS value, "
           "count(*) - count(ticker) AS no_ticker FROM etf_holdings_nport_history WHERE etf_ticker = ? "
           "GROUP BY quarter ORDER BY report_date DESC, quarter DESC")
    return _rows("etf_holdings_nport_history", sql, [e], missing_table_ok=True)


def etf_nport_date_pairs(limit: int = 3) -> list[tuple[date, date]]:
    """The ``(report date before, newest report date)`` pairs most funds share, the most common first: funds report on
    three staggered quarters (30 Sep, 31 Oct, 30 Nov), so three pairs are nearly all of them (#3036)."""
    sql = ("WITH q AS (SELECT etf_ticker, quarter, max(report_date) AS day FROM etf_holdings_nport_history "
           "GROUP BY etf_ticker, quarter), p AS (SELECT day AS now, lead(day) OVER w AS was, row_number() OVER w AS n "
           "FROM q WINDOW w AS (PARTITION BY etf_ticker ORDER BY day DESC, quarter DESC)) "
           "SELECT was, now FROM p WHERE n = 1 AND was IS NOT NULL GROUP BY was, now "
           "ORDER BY count(*) DESC, now, was LIMIT ?")
    return [(r["was"], r["now"]) for r in _rows("etf_holdings_nport_history", sql, [int(limit)], missing_table_ok=True)]


def etf_holdings_history(etf: str, quarters: Iterable[str]) -> list[dict]:
    """Every long-equity holding of ``etf`` (upper-cased) in each of ``quarters`` (``2026q3``), largest first:
    ``quarter``, ``report_date``, ``ticker``, ``ticker_source``, ``cusip``, ``isin``, ``name``, ``country``,
    ``shares`` (``balance``), ``value``, ``weight`` (percent of net assets) and ``lines``.

    ``ticker`` is the 13F CUSIP map's of the report's quarter when it names one (``sec13f_cusip_map``,
    ``ticker_source`` ``13f``), so a CUSIP reads the same here as on the 13F board; else the spine's current owner of
    the CUSIP (``spine``); else NULL, a foreign or private holding shown by ``name``, ``isin`` and ``country`` (#1441).
    No quarter, or no ownership file, is no rows."""
    e = str(etf or "").strip().upper()
    qs = sorted({str(q).strip().lower() for q in quarters if str(q or "").strip()})
    if not e or not qs:
        return []
    marks = ", ".join("?" * len(qs))
    rows = _history_rows(e, qs, marks, with_map=True)
    return rows if rows is not None else _history_rows(e, qs, marks, with_map=False)


def _history_rows(e: str, qs: list[str], marks: str, *, with_map: bool) -> list[dict] | None:
    """``etf_holdings_history``'s read; with ``with_map``, None when the file has no ``sec13f_cusip_map`` yet (an
    ownership file built before 13F), so the read falls back to the spine's names instead of a 500."""
    if not with_map:
        sql = ("SELECT h.quarter, h.report_date, h.ticker, CASE WHEN h.ticker IS NOT NULL THEN 'spine' END AS "
               "ticker_source, h.cusip, h.isin, h.issuer_name AS name, h.country, h.balance AS shares, "
               "h.currency_value AS value, h.pct_of_net_assets AS weight, h.lines FROM etf_holdings_nport_history h "
               f"WHERE h.etf_ticker = ? AND h.quarter IN ({marks}) "
               "ORDER BY h.quarter DESC, h.currency_value DESC NULLS LAST, h.issuer_name")
        return _rows("etf_holdings_nport_history", sql, [e, *qs], missing_table_ok=True)
    sql = (f"SELECT h.quarter, h.report_date, coalesce(m.ticker, h.ticker) AS ticker, "
           f"CASE WHEN m.ticker IS NOT NULL THEN '13f' WHEN h.ticker IS NOT NULL THEN 'spine' END AS ticker_source, "
           f"h.cusip, h.isin, h.issuer_name AS name, h.country, h.balance AS shares, h.currency_value AS value, "
           f"h.pct_of_net_assets AS weight, h.lines FROM etf_holdings_nport_history h "
           f"LEFT JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = {_NPORT_PERIOD} "
           f"AND m.ticker IS NOT NULL "
           f"WHERE h.etf_ticker = ? AND h.quarter IN ({marks}) "
           f"ORDER BY h.quarter DESC, h.currency_value DESC NULLS LAST, h.issuer_name")
    try:
        return _rows("etf_holdings_nport_history", sql, [e, *qs], missing_table_ok=True)
    except Exception as exc:  # noqa: BLE001 - duckdb's catalog error is not a public class here
        if "sec13f_cusip_map" in str(exc) and "does not exist" in str(exc):
            return None
        raise


def etf_search(query: str, limit: int = 20) -> list[dict]:
    """The spine ETFs that file N-PORT (a ``series_id``, no ETN) whose ticker or name holds ``query``, for the 13F
    board's ETF picker (#1441): ``ticker``, ``name``, ``aum``. The exact ticker first, then ticker prefixes, then
    name matches, each by AUM. Fewer than one character, or no spine file, is no rows."""
    q = str(query or "").strip().upper()
    if not q:
        return []
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    sql = ("SELECT ticker, name, aum FROM etf WHERE series_id IS NOT NULL AND NOT coalesce(is_etn, false) "
           "AND (upper(ticker) LIKE ? ESCAPE '\\' OR upper(name) LIKE ? ESCAPE '\\') "
           "ORDER BY CASE WHEN upper(ticker) = ? THEN 0 WHEN upper(ticker) LIKE ? ESCAPE '\\' THEN 1 ELSE 2 END, "
           "aum DESC NULLS LAST, ticker LIMIT ?")
    prefix = like[1:]
    return _rows("etf", sql, [like, like, q, prefix, int(limit)])


def etf_tickers(tickers: Iterable[str]) -> set[str]:
    """The ``tickers`` that are funds in the spine's ``etf`` table (#1436): a board shows an ETF's 13F owners as
    holders and $ held, never as a share of its outstanding units. No spine file is no ETF."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return set()
    sql = f"SELECT DISTINCT ticker FROM etf WHERE ticker IN ({', '.join('?' * len(wanted))})"
    return {r["ticker"] for r in _rows("etf", sql, wanted)}


def etf_holding_tickers(etfs: Iterable[str] | None = None) -> dict[str, set[str]]:
    """The holding tickers of each of ``etfs`` (upper-cased; every fund the spine holds when None) on the day
    :func:`_holdings_day` picks, the whole lists ``funds/etf_holdings`` serves. A fund with no line, or no spine
    file at all, is an empty set; a line with no ticker (a foreign listing) is no holding. Relatedness reads this
    (D4 of the 9 Nov 2026 review, E1 #342; every fund for the peers' ETF co-holding, #1673).
    """
    if etfs is None:
        etfs = [r["etf"] for r in _rows("etf_holdings", "SELECT DISTINCT etf FROM etf_holdings", [],
                                        missing_table_ok=True)]
    wanted = sorted({str(e).strip().upper() for e in etfs if str(e or "").strip()})
    out: dict[str, set[str]] = {e: set() for e in wanted}
    if not wanted:
        return out
    marks = ", ".join("?" * len(wanted))
    sql = (f"SELECT h.etf, h.ticker FROM etf_holdings h JOIN ({_holdings_day(marks)}) d "
           "ON h.etf = d.etf AND h.as_of = d.as_of WHERE h.ticker IS NOT NULL")
    for r in _rows("etf_holdings", sql, wanted, missing_table_ok=True):
        out[r["etf"]].add(r["ticker"])
    return out


def identity(tickers: Iterable[str] | None = None) -> list[dict]:
    """The ``security`` rows of ``tickers`` (upper-cased; any tier), or of every ticker when None, by ticker."""
    if tickers is None:
        return _rows("security", "SELECT * FROM security ORDER BY ticker", [])
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("security", f"SELECT * FROM security WHERE ticker IN ({', '.join('?' * len(wanted))}) "
                             "ORDER BY ticker", wanted)


def company_tickers(ticker: str) -> list[str]:
    """Every ticker of the company ``ticker`` belongs to (its share classes, by CIK); ``ticker`` alone when the spine
    gives it no CIK."""
    t = str(ticker or "").strip().upper()
    rows = _rows("security", "SELECT ticker FROM security WHERE cik = (SELECT cik FROM security WHERE ticker = ?) "
                 "ORDER BY ticker", [t])
    return [r["ticker"] for r in rows] or [t]


def etf_names(tickers: Iterable[str] | None = None) -> list[dict]:
    """The spine's funds (``etf``) of ``tickers`` (upper-cased), or every fund when None, by ticker. The table has
    no exchange column, so a reader that needs ``EXCHANGE:TICKER`` cannot build it from here. A spine file built
    before the table existed reads as no rows."""
    if tickers is None:
        return _rows("etf", "SELECT * FROM etf ORDER BY ticker", [], missing_table_ok=True)
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("etf", f"SELECT * FROM etf WHERE ticker IN ({', '.join('?' * len(wanted))}) ORDER BY ticker",
                 wanted, missing_table_ok=True)


def membership(index: str | None = None, on=None, source: str = "funds/index_holdings",
               ticker: str | None = None) -> list[dict]:
    """``index_membership`` rows of ``index`` (every index when None) from ``source`` that hold on day ``on``
    (``valid_from <= on < valid_to``), or the current ones (``valid_to`` NULL) when ``on`` is None.

    ``source`` is the fund files (the membership) by default; ``"wrds/idxcst_his"`` is Compustat's history, the
    check, which also covers days before the first fund file. A row whose ticker the spine could not name is left
    out. ``status`` is the fund files' newest check. ``ticker`` (upper case): that one's rows only.
    """
    sql = "SELECT * FROM index_membership WHERE source = ? AND ticker IS NOT NULL"
    params: list = [source]
    if index is not None:
        sql += " AND index_slug = ?"
        params.append(str(index))
    if ticker is not None:
        sql += " AND ticker = ?"
        params.append(ticker)
    if on is None:
        sql += " AND valid_to IS NULL"
    else:
        sql += " AND valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)"
        params += [_day(on), _day(on)]
    return _rows("index_membership", sql + " ORDER BY index_slug, ticker", params)


# ── The prices store (PR 7, G2) ───────────────────────────────────────────────────────────────────────────────
# ``prices.duckdb``, keyed on the security id (``gvkey:iid``, ``figi:...``, ``cik:...:TICKER``, ``sym:TICKER``;
# ``security_ids`` maps tickers to it). Bars are stored nominal; ``bars`` applies ``adj_factor`` on read. ``status``
# is the newest check of the daily source each table follows.

# ``price_bar_daily`` follows Compustat's dataset since Alpaca is only the tester (avo, 3 Nov 2026 ~11:20 Amsterdam,
# decision 2 of docs/compustat_primary_switch.md: "2 evet").
# ``security_symbol`` and ``market_cap_daily`` are derived from those same bars, so they follow the same daily
# source: they named ``alpaca/bars``, the tester that is compared and never served, so the freshness a card showed
# for them was the test source's and not the served data's (the data audit of 21 Nov 2026, section 10).
DATASET_OF_TABLE.update({"price_bar_daily": "wrds/prices", "security_symbol": "wrds/prices",
                         "market_cap_daily": "wrds/prices", "corporate_action": "alpaca/corporate_actions",
                         "shares_class": "sec/cover_shares",
                         # The two second-source reports a cross-check reads (Karar 32-B): the monthly WRDS
                         # comparison, written by the attended WRDS run, and the revisions the serving build writes
                         # when a later run replaces a stored bar.
                         "wrds_price_diff": "wrds/prices", "price_revision": "prices/serving",
                         # The split factors the serving build derives from the actions (#646 PR 4 reads them to
                         # put an old Form 4 share count into today's basis).
                         "adj_factor": "prices/serving"})
KIND_OF_TABLE.update({t: "prices" for t in ("price_bar_daily", "security_symbol", "market_cap_daily",
                                            "corporate_action", "shares_class", "wrds_price_diff",
                                            "price_revision", "adj_factor")})
BASES = ("nominal", "split", "total_return")
# The factor period of a bar: ``valid_from <= session_date < valid_to`` (no row: factor 1), found by an ASOF join on
# the nearest ``valid_to`` after the session: ``rcdata.build.prices.serving.AS_OF_PERIOD``, the same lookup and the
# same preconditions on ``adj_factor``. A range join here is a blockwise nested loop over every bar read.
_FACTOR_JOIN = ("ASOF LEFT JOIN adj_factor a ON a.security_id = b.security_id "
                "AND coalesce(b.session_date, DATE '9999-12-31') < a.valid_to")


def _ids(security_ids: Iterable[str]) -> list[str]:
    return sorted({str(s) for s in security_ids if str(s or "").strip()})


def _bounded(sql: str, params: list, column: str, start, end) -> str:
    if start is not None:
        sql += f" AND {column} >= ?"
        params.append(_day(start))
    if end is not None:
        sql += f" AND {column} <= ?"
        params.append(_day(end))
    return sql


def security_ids(tickers: Iterable[str]) -> dict[str, str]:
    """``{ticker: security_id}`` for the tickers (upper-cased, the SEC form ``BRK-B``) a security trades under now;
    of two securities whose newest symbol is the ticker (a delisted one kept its last), the one with the newer bar."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return {}
    sql = (f"SELECT s.symbol, s.security_id FROM security_symbol s LEFT JOIN (SELECT security_id, "
           "max(session_date) AS last FROM price_bar_daily GROUP BY ALL) b USING (security_id) "
           f"WHERE s.valid_to IS NULL AND s.symbol IN ({', '.join('?' * len(wanted))}) "
           "QUALIFY row_number() OVER (PARTITION BY s.symbol ORDER BY b.last DESC NULLS LAST, s.security_id) = 1")
    return {r["symbol"]: r["security_id"] for r in _rows("security_symbol", sql, wanted)}


def bars(security_ids: Iterable[str], start=None, end=None, basis: str = "nominal") -> list[dict]:
    """Daily bars of ``security_ids`` with ``start <= session_date <= end`` (either bound optional), by security and
    session, on one ``basis``: ``nominal`` (as traded), ``split`` (open, high, low, close and vwap times the bar's
    ``split_factor``, volume and shares divided by it: today's share basis) or ``total_return`` (the prices times
    ``tr_factor``, which also takes out every cash dividend after the bar; volume and shares as ``split``). Each row
    carries ``basis``, ``split_factor`` and ``tr_factor``."""
    if basis not in BASES:
        raise ValueError(f"unknown basis {basis!r}: one of {', '.join(BASES)}")
    ids = _ids(security_ids)
    if not ids:
        return []
    price = {"nominal": "1.0", "split": "coalesce(a.split_factor, 1)", "total_return": "coalesce(a.tr_factor, 1)"}[basis]
    shares = "1.0" if basis == "nominal" else "coalesce(a.split_factor, 1)"
    sql = (f"SELECT b.security_id, b.session_date, b.symbol, b.cik, b.open * {price} AS open, b.high * {price} AS high, "
           f"b.low * {price} AS low, b.close * {price} AS close, b.volume / {shares} AS volume, "
           f"b.vwap * {price} AS vwap, b.trade_count, b.shares_outstanding / {shares} AS shares_outstanding, "
           f"'{basis}' AS basis, coalesce(a.split_factor, 1) AS split_factor, coalesce(a.tr_factor, 1) AS tr_factor, "
           "b.source, b.source_as_of, b.fetched_at, b.run_id "
           f"FROM price_bar_daily b {_FACTOR_JOIN} "
           f"WHERE b.security_id IN ({', '.join('?' * len(ids))})")
    params: list = list(ids)
    sql = _bounded(sql, params, "b.session_date", start, end)
    return _rows("price_bar_daily", sql + " ORDER BY b.security_id, b.session_date", params)


def actions(security_ids: Iterable[str], start=None, end=None) -> list[dict]:
    """``corporate_action`` rows of ``security_ids`` with ``start <= ex_date <= end``, by security, ex-date and action;
    ``applied`` says whether the factors use it (``not_applied_why`` when not)."""
    ids = _ids(security_ids)
    if not ids:
        return []
    params: list = list(ids)
    sql = _bounded(f"SELECT * FROM corporate_action WHERE security_id IN ({', '.join('?' * len(ids))})", params,
                   "ex_date", start, end)
    return _rows("corporate_action", sql + " ORDER BY security_id, ex_date, action, source_id", params)


def shares(security_ids: Iterable[str], measure: str | None = None, start=None, end=None) -> list[dict]:
    """``shares_class`` rows of ``security_ids`` (``measure`` ``outstanding`` or ``float``, both when None) with
    ``start <= as_of <= end``, by security, measure, day and source. The counts are as reported on their day."""
    ids = _ids(security_ids)
    if not ids:
        return []
    params: list = list(ids)
    sql = f"SELECT * FROM shares_class WHERE security_id IN ({', '.join('?' * len(ids))})"
    if measure is not None:
        sql += " AND measure = ?"
        params.append(str(measure))
    sql = _bounded(sql, params, "as_of", start, end)
    return _rows("shares_class", sql + " ORDER BY security_id, measure, as_of, source", params)


def market_cap(security_ids: Iterable[str], start=None, end=None) -> list[dict]:
    """``market_cap_daily`` rows of ``security_ids`` with ``start <= session_date <= end``, by security and session:
    the nominal close times the shares of that day, and the issuer's sum over its listed common classes."""
    ids = _ids(security_ids)
    if not ids:
        return []
    params: list = list(ids)
    sql = _bounded(f"SELECT * FROM market_cap_daily WHERE security_id IN ({', '.join('?' * len(ids))})", params,
                   "session_date", start, end)
    return _rows("market_cap_daily", sql + " ORDER BY security_id, session_date", params)


# The newest close and cap of a security count only this close to the store's newest session; an older one (a name
# Alpaca stopped answering, a history-only security) is no current value.
LATEST_WITHIN_DAYS = 14

# A Compustat carried-forward row (open and volume both NULL) is not a session bar (#2165, #2189).
_TRADED = "NOT (b.open IS NULL AND b.volume IS NULL)"


def traded_range(col: str) -> str:
    """The SQL of bar ``b``'s ``high`` or ``low``. On a day without a trade (volume 0) Compustat gives the ask and the
    bid there, prices nobody paid, so the bar's close stands for both (#3009)."""
    return f"coalesce(CASE WHEN b.volume = 0 THEN b.close END, b.{col})"


def latest_market(tickers: Iterable[str]) -> dict[str, dict]:
    """``{ticker: row}`` for the tickers (upper-cased, the SEC form ``BRK-B``) a security trades under now: its newest
    nominal close (``price``, ``price_session``) and its newest market cap (``market_cap``, the class's own;
    ``issuer_market_cap``, the sum over the issuer's listed common classes; ``cap_session``), each only when it is at most
    ``LATEST_WITHIN_DAYS`` before the store's newest session. A bar with no shares has a price and no cap (None). Of
    two securities whose newest symbol is the ticker, the one with the newer bar, as ``security_ids``. A carried-forward
    row (open and volume both NULL) is not a session bar (#2189)."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return {}
    sql = f"""
        WITH since AS (SELECT max(session_date) - INTERVAL {int(LATEST_WITHIN_DAYS)} DAY AS d FROM price_bar_daily
                       WHERE security_id NOT LIKE 'index:%'),
             bar AS (SELECT b.security_id, arg_max(b.close, b.session_date) AS price,
                            max(b.session_date) AS price_session
                     FROM price_bar_daily b WHERE b.close IS NOT NULL AND b.session_date >= (SELECT d FROM since)
                     AND {_TRADED}
                     GROUP BY ALL),
             cap AS (SELECT security_id, arg_max(market_cap, session_date) AS market_cap,
                            arg_max(issuer_market_cap, session_date) AS issuer_market_cap,
                            max(session_date) AS cap_session
                     FROM market_cap_daily m WHERE market_cap IS NOT NULL AND session_date >= (SELECT d FROM since)
                     -- a cap on a carried-forward row is no session's cap either (#2189, OpenCode review)
                     AND NOT EXISTS (SELECT 1 FROM price_bar_daily b WHERE b.security_id = m.security_id
                                     AND b.session_date = m.session_date AND NOT ({_TRADED}))
                     GROUP BY ALL)
        SELECT s.symbol AS ticker, s.security_id, bar.price, bar.price_session, cap.market_cap, cap.issuer_market_cap,
               cap.cap_session
        FROM security_symbol s JOIN bar USING (security_id) LEFT JOIN cap USING (security_id)
        WHERE s.valid_to IS NULL AND s.symbol IN ({', '.join('?' * len(wanted))})
        QUALIFY row_number() OVER (PARTITION BY s.symbol ORDER BY bar.price_session DESC, s.security_id) = 1"""
    return {r["ticker"]: r for r in _rows("market_cap_daily", sql, wanted)}


VOLUME_SESSIONS = 20


def latest_volume(tickers: Iterable[str], sessions: int = VOLUME_SESSIONS) -> dict[str, dict]:
    """``{ticker: row}``: each ticker's newest close (``price``, on its ``session_date``) and its average daily volume
    over its last ``sessions`` bars with a volume (``avg_volume``, ``volume_sessions`` = how many it had), the two a
    screener prefilter tests together (price, then price times volume: ``core/screen_common.py``). Both are on
    today's share basis (``split``), so a split inside the window moves neither. Only a bar at most
    ``LATEST_WITHIN_DAYS`` before the store's newest session counts, as :func:`latest_market`; a ticker with no such
    bar is absent. ``avg_volume`` is None when no bar in the window has a volume (#642 F9). A carried-forward row
    (open and volume both NULL) is not a session bar (#2189)."""
    names = _bar_tickers(tickers)
    if not names:
        return {}
    sql = f"""
        WITH {_now_cte(len(names))},
             since AS (SELECT max(session_date) - INTERVAL {int(LATEST_WITHIN_DAYS)} DAY AS d FROM price_bar_daily
                       WHERE security_id NOT LIKE 'index:%'),
             w AS (SELECT now.ticker, b.security_id, b.session_date, b.close * coalesce(a.split_factor, 1) AS close,
                          b.volume / coalesce(a.split_factor, 1) AS volume
                   FROM price_bar_daily b JOIN now USING (security_id) {_FACTOR_JOIN}
                   WHERE b.close IS NOT NULL AND NOT isnan(b.close) AND b.session_date >= (SELECT d FROM since)
                   AND {_TRADED}
                   QUALIFY row_number() OVER (PARTITION BY now.ticker ORDER BY b.session_date DESC) <= {int(sessions)})
        SELECT ticker, security_id, arg_max(close, session_date) AS price, max(session_date) AS session_date,
               avg(volume) AS avg_volume, count(volume) AS volume_sessions
        FROM w GROUP BY ALL"""
    return {r["ticker"]: r for r in _rows("price_bar_daily", sql, names)}


# ── The price boards' by-ticker reads (G3: PR 8 Co-movement, PR 9 Sector Rotation, PR 11 Asymmetric Growth) ─────────
# A board names tickers; a ticker is the security trading under it now (``security_symbol``, valid_to NULL; of two,
# the one with the newer bar, as ``security_ids``), so a renamed name keeps its bars from before the rename. The index
# level (``index:SPX``) is never a ticker here. Each read is one query over the live file.

def _bar_tickers(tickers: Iterable[str]) -> list[str]:
    if isinstance(tickers, str):
        tickers = [tickers]
    return sorted({str(t).strip().upper() for t in tickers or () if str(t or "").strip()})


def _now_cte(n: int) -> str:
    """``now (ticker, security_id)``: the security each of ``n`` asked tickers (the first ``n`` parameters) is."""
    return ("now AS (SELECT s.symbol AS ticker, s.security_id FROM security_symbol s LEFT JOIN (SELECT security_id, "
            "max(session_date) AS last FROM price_bar_daily GROUP BY ALL) l USING (security_id) "
            f"WHERE s.valid_to IS NULL AND s.security_id NOT LIKE 'index:%' AND s.symbol IN ({', '.join('?' * n)}) "
            "QUALIFY row_number() OVER (PARTITION BY s.symbol ORDER BY l.last DESC NULLS LAST, s.security_id) = 1)")


def _frame(table: str, sql: str, params: list, columns: list[str]):
    """The rows of ``sql`` as a pandas DataFrame (DuckDB's own conversion: a bar read can be a million rows), with
    ``status``; an empty frame with ``columns`` when there is no file yet."""
    import pandas as pd
    ops.read_log.bump(table)
    try:
        frame = serving.read_live(KIND_OF_TABLE[table], lambda con: con.execute(sql, params).df())   # #1182
    except serving.ServingFileMissing:
        _warn_no_file(KIND_OF_TABLE[table])
        return pd.DataFrame(columns=[*columns, "status"])
    frame["status"] = dataset_status(DATASET_OF_TABLE[table])
    return frame


TICKER_BAR_COLUMNS = ["ticker", "security_id", "session_date", "open", "high", "low", "close", "volume", "source",
                      "fetched_at", "basis"]


def ticker_bars(tickers: Iterable[str], start=None, end=None, basis: str = "split"):
    """Daily bars of ``tickers`` with ``start <= session_date <= end`` as a DataFrame (``TICKER_BAR_COLUMNS``), by
    ticker and session, on one of ``bars``'s bases. ``session_date`` is a pandas datetime (midnight, no zone).

    ``split`` is the price as the old D01 store served it as "nominal" (splits applied, dividends not: the level a
    chart shows); ``total_return`` its "adjusted" (every cash dividend after the bar taken out too: the returns). A bar
    with no close (NULL or NaN, a halt row) and a carried-forward row (open and volume both NULL, #2189) are left out,
    as the other by-ticker reads leave them out. A day without a trade has its close as high and low (``traded_range``)."""
    if basis not in BASES:
        raise ValueError(f"unknown basis {basis!r}: one of {', '.join(BASES)}")
    import pandas as pd
    names = _bar_tickers(tickers)
    if not names:
        return pd.DataFrame(columns=TICKER_BAR_COLUMNS)
    price = {"nominal": "1.0", "split": "coalesce(a.split_factor, 1)", "total_return": "coalesce(a.tr_factor, 1)"}[basis]
    shares = "1.0" if basis == "nominal" else "coalesce(a.split_factor, 1)"
    sql = (f"WITH {_now_cte(len(names))} SELECT now.ticker, b.security_id, CAST(b.session_date AS TIMESTAMP) AS "
           f"session_date, b.open * {price} AS open, {traded_range('high')} * {price} AS high, "
           f"{traded_range('low')} * {price} AS low, "
           f"b.close * {price} AS close, b.volume / {shares} AS volume, b.source, b.fetched_at, '{basis}' AS basis "
           f"FROM price_bar_daily b JOIN now USING (security_id) {_FACTOR_JOIN} "
           f"WHERE b.close IS NOT NULL AND NOT isnan(b.close) AND {_TRADED}")
    params: list = list(names)
    sql = _bounded(sql, params, "b.session_date", start, end)
    frame = _frame("price_bar_daily", sql + " ORDER BY now.ticker, b.session_date", params, TICKER_BAR_COLUMNS)
    return frame.drop(columns=["status"])


def last_sessions(tickers: Iterable[str]) -> dict[str, date]:
    """``{ticker: newest session with a close}`` of the ``tickers`` the store has a bar of (a carried-forward row
    with open and volume both NULL is not a session, #2189)."""
    names = _bar_tickers(tickers)
    if not names:
        return {}
    sql = (f"WITH {_now_cte(len(names))} SELECT now.ticker, max(b.session_date) AS d FROM price_bar_daily b "
           f"JOIN now USING (security_id) WHERE b.close IS NOT NULL AND NOT isnan(b.close) AND {_TRADED} GROUP BY ALL")
    return {r["ticker"]: r["d"] for r in _rows("price_bar_daily", sql, names)}


def first_sessions(tickers: Iterable[str]) -> dict[str, date]:
    """``{ticker: oldest session with a close}``, on ``last_sessions``' rules."""
    names = _bar_tickers(tickers)
    if not names:
        return {}
    sql = (f"WITH {_now_cte(len(names))} SELECT now.ticker, min(b.session_date) AS d FROM price_bar_daily b "
           f"JOIN now USING (security_id) WHERE b.close IS NOT NULL AND NOT isnan(b.close) AND {_TRADED} GROUP BY ALL")
    return {r["ticker"]: r["d"] for r in _rows("price_bar_daily", sql, names)}


def newest_session() -> date | None:
    """The store's newest session with a close of any security (the index level left out); None when empty."""
    rows = _rows("price_bar_daily", "SELECT max(session_date) AS d FROM price_bar_daily WHERE close IS NOT NULL "
                                    "AND NOT isnan(close) AND security_id NOT LIKE 'index:%'", [])
    return rows[0]["d"] if rows else None


def changed_at(tickers: Iterable[str]) -> float:
    """When the store last changed under ``tickers``: the newest ``fetched_at`` of their bars and actions (0.0 when
    none). An action revises every bar before it without adding one, so a board's stored run older than this is
    stale even when the newest session has not moved."""
    names = _bar_tickers(tickers)
    if not names:
        return 0.0
    sql = (f"WITH {_now_cte(len(names))} SELECT greatest("
           "coalesce((SELECT max(fetched_at) FROM price_bar_daily WHERE security_id IN (SELECT security_id FROM now)), 0), "
           "coalesce((SELECT max(fetched_at) FROM corporate_action WHERE security_id IN (SELECT security_id FROM now)), "
           "0)) AS t")
    rows = _rows("price_bar_daily", sql, names)
    return float((rows[0]["t"] if rows else None) or 0.0)


def bar_sessions(tickers: Iterable[str], start=None) -> list[date]:
    """The sessions, oldest first, on which any of ``tickers`` has a close (from ``start`` on when given). A
    carried-forward row (open and volume both NULL) is not a session (#2189)."""
    names = _bar_tickers(tickers)
    if not names:
        return []
    sql = (f"WITH {_now_cte(len(names))} SELECT DISTINCT b.session_date AS d FROM price_bar_daily b "
           f"JOIN now USING (security_id) WHERE b.close IS NOT NULL AND NOT isnan(b.close) AND {_TRADED}")
    params: list = list(names)
    sql = _bounded(sql, params, "b.session_date", start, None)
    return [r["d"] for r in _rows("price_bar_daily", sql + " ORDER BY d", params)]


def bar_facts(tickers: Iterable[str], start, flat_run: int) -> dict:
    """What a windowed read cannot see, over the bars of ``tickers`` from ``start`` on (Co-movement, #379 COM-3):

    - ``first`` / ``last``: each ticker's first and last session with a close (``YYYY-MM-DD``);
    - ``sessions``: the sessions on which any of them has one, oldest first (``YYYY-MM-DD``);
    - ``flat``: the tickers with ``flat_run`` steps in a row on which the close did not move. The bars are as traded,
      so a step counts as unmoved when the stored close is equal OR an applied action has its ex-date inside it (its
      adjusted closes can be equal while the stored ones are not); the caller judges these candidates on their
      adjusted closes. A split needs no rule of its own here: a bar is as traded whenever it was fetched. A
      carried-forward row (open and volume both NULL) is not a session bar (#2189).
    """
    names = _bar_tickers(tickers)
    empty = {"first": {}, "last": {}, "sessions": [], "flat": []}
    if not names or start is None:
        return empty
    run = max(2, int(flat_run))
    lo = _day(start)
    bars = (f"WITH {_now_cte(len(names))}, bars AS (SELECT now.ticker, b.security_id, b.session_date AS d, b.close "
            f"FROM price_bar_daily b JOIN now USING (security_id) WHERE b.session_date >= ? AND b.close IS NOT NULL "
            f"AND NOT isnan(b.close) AND {_TRADED})")
    sql = (bars + ", ex AS (SELECT DISTINCT security_id, ex_date FROM corporate_action WHERE applied AND ex_date > ? "
           "AND security_id IN (SELECT security_id FROM now)), "
           "steps AS (SELECT ticker, security_id, d, close, lag(close) OVER w AS pc, lag(d) OVER w AS pd FROM bars "
           "WINDOW w AS (PARTITION BY ticker ORDER BY d)), "
           "moves AS (SELECT s.ticker, s.d, CASE WHEN s.pc IS NULL THEN NULL WHEN s.close = s.pc THEN 0 "
           "WHEN EXISTS (SELECT 1 FROM ex WHERE ex.security_id = s.security_id AND ex.ex_date > s.pd "
           "AND ex.ex_date <= s.d) THEN 0 ELSE 1 END AS moved FROM steps s), "
           "runs AS (SELECT ticker, d, count(moved) OVER r = ? AND sum(moved) OVER r = 0 AS flat FROM moves "
           f"WINDOW r AS (PARTITION BY ticker ORDER BY d ROWS BETWEEN {run - 1} PRECEDING AND CURRENT ROW)) "
           "SELECT ticker, CAST(min(d) AS VARCHAR) AS first, CAST(max(d) AS VARCHAR) AS last, "
           "bool_or(coalesce(flat, false)) AS flat FROM runs GROUP BY ticker")
    rows = _rows("price_bar_daily", sql, [*names, lo, lo, run])
    if not rows:
        return empty
    sessions = _rows("price_bar_daily", bars + " SELECT DISTINCT CAST(d AS VARCHAR) AS d FROM bars ORDER BY d",
                     [*names, lo])
    return {"first": {r["ticker"]: r["first"] for r in rows},
            "last": {r["ticker"]: r["last"] for r in rows},
            "sessions": [r["d"] for r in sessions],
            "flat": sorted(r["ticker"] for r in rows if r["flat"])}


PEAK_SPIKE = 1.5            # a close this many times BOTH its neighbours is a bad print, never a peak (or a trough, inverted)
PEAK_RELISTED_DAYS = 90     # no bar for longer than this: the shares after it are read as a new listing


def peak_facts(tickers: Iterable[str], session, *, spike: float = PEAK_SPIKE,
               relisted_days: int = PEAK_RELISTED_DAYS) -> dict[str, dict]:
    """``{ticker: row}``: where each ticker's close stands against its own history, over every stored bar up to and
    including ``session`` (Lifecycle, #65). Nothing after ``session`` is read, so the answer for a past session is the
    one that day would have given on today's share basis.

    One aggregate in the store: the history is thousands of bars a name, too many to hand to pandas for a whole
    universe. Closes are on the ``split`` basis; a carried-forward row (open and volume both NULL) is no bar (#2189).

    - ``close``, ``session_date``: the newest bar; ``bars``, ``first_session``: the history that counts. After a hole of
      more than ``relisted_days`` it starts anew (``relisted``: the first day after it), so cancelled shares of the same
      security id are no peak.
    - ``peak``, ``peak_session``: the highest close (of equals the latest). ``trough``, ``trough_session``: the lowest close after
      it, None when the peak is the newest bar. A one-day print more than ``spike`` times both neighbours, or under
      both by the same factor, is passed over, in the averages and ``high252`` too; ``spikes`` counts them. The first bar has one neighbour
      and stands.
    - ``tr_ratio``: the newest close over the peak day's, dividends counted (``total_return`` basis).
    - ``sma150``, ``sma200``, ``sma200_before`` (the same average 21 bars earlier), ``high252`` (highest close of 252 bars): None
      while there are too few bars.
    - ``close_1d``, ``close_1w``: the closes 1 and 5 bars back. ``dollar_volume``: the mean traded value of the last 20 bars.
    - ``spin_off``: the newest spin-off day after the peak that the store knows; the factors do not carry one.
    """
    names = _bar_tickers(tickers)
    if not names or session is None:
        return {}
    k, hole = float(spike), int(relisted_days)
    if k <= 1:
        raise ValueError("spike must be above 1")
    sql = f"""
        WITH {_now_cte(len(names))},
             b0 AS (SELECT now.ticker, b.security_id, b.session_date AS d, b.close * coalesce(a.split_factor, 1) AS close,
                           b.close * coalesce(a.tr_factor, 1) AS tr, b.close * b.volume AS traded
                    FROM price_bar_daily b JOIN now USING (security_id) {_FACTOR_JOIN}
                    WHERE b.close > 0 AND NOT isnan(b.close) AND {_TRADED} AND b.session_date <= ?),
             w AS (SELECT *, lag(close) OVER o AS pc, lead(close) OVER o AS nc, lag(d) OVER o AS pd,
                          row_number() OVER (PARTITION BY ticker ORDER BY d DESC) AS rn
                   FROM b0 WINDOW o AS (PARTITION BY ticker ORDER BY d)),
             cut AS (SELECT ticker, max(d) FILTER (WHERE date_diff('day', pd, d) > {hole}) AS relisted
                     FROM w GROUP BY ticker),
             s AS (SELECT w.*, cut.relisted, w.d IS DISTINCT FROM cut.relisted AS inside,
                          coalesce(inside AND close > {k} * pc AND close > {k} * nc, false) AS high_print,
                          coalesce(inside AND close * {k} < pc AND close * {k} < nc, false) AS low_print,
                          high_print OR low_print AS odd
                   FROM w JOIN cut USING (ticker) WHERE cut.relisted IS NULL OR w.d >= cut.relisted),
             top AS (SELECT ticker, max(close) AS peak FROM s WHERE NOT high_print GROUP BY ticker),
             pk AS (SELECT s.ticker, top.peak, max(s.d) AS peak_session, arg_max(s.tr, s.d) AS peak_tr
                    FROM s JOIN top ON top.ticker = s.ticker AND s.close >= top.peak * (1 - 1e-9)
                    WHERE NOT s.high_print GROUP BY ALL),
             low AS (SELECT s.ticker, min(s.close) AS trough FROM s JOIN pk USING (ticker)
                     WHERE s.d > pk.peak_session AND NOT s.low_print GROUP BY ALL),
             tr AS (SELECT s.ticker, low.trough, max(s.d) AS trough_session
                    FROM s JOIN pk USING (ticker) JOIN low ON low.ticker = s.ticker AND s.close <= low.trough * (1 + 1e-9)
                    WHERE s.d > pk.peak_session AND NOT s.low_print GROUP BY ALL),
             f AS (SELECT ticker, any_value(security_id) AS security_id, count(*) AS bars, min(d) AS first_session,
                          max(d) AS session_date, any_value(relisted) AS relisted,
                          count(*) FILTER (WHERE odd) AS spikes,
                          max(close) FILTER (WHERE rn = 1) AS close, max(tr) FILTER (WHERE rn = 1) AS close_tr,
                          max(close) FILTER (WHERE rn = 2) AS close_1d, max(close) FILTER (WHERE rn = 6) AS close_1w,
                          avg(traded) FILTER (WHERE rn <= 20) AS dollar_volume,
                          CASE WHEN count(*) >= 150 THEN avg(close) FILTER (WHERE rn <= 150 AND NOT odd) END AS sma150,
                          CASE WHEN count(*) >= 200 THEN avg(close) FILTER (WHERE rn <= 200 AND NOT odd) END AS sma200,
                          CASE WHEN count(*) >= 221 THEN avg(close) FILTER (WHERE rn BETWEEN 22 AND 221 AND NOT odd) END
                              AS sma200_before,
                          CASE WHEN count(*) >= 252 THEN max(close) FILTER (WHERE rn <= 252 AND NOT odd) END AS high252
                   FROM s GROUP BY ticker),
             spin AS (SELECT pk.ticker, max(c.ex_date) AS spin_off
                      FROM pk JOIN now USING (ticker) JOIN corporate_action c USING (security_id)
                      WHERE c.action = 'spin_off' AND c.ex_date > pk.peak_session AND c.ex_date <= ? GROUP BY ALL)
        SELECT f.* EXCLUDE (close_tr), pk.peak, pk.peak_session, f.close_tr / pk.peak_tr AS tr_ratio, tr.trough,
               tr.trough_session, spin.spin_off
        FROM f JOIN pk USING (ticker) LEFT JOIN tr USING (ticker) LEFT JOIN spin USING (ticker)"""
    day = _day(session)
    return {r["ticker"]: r for r in _rows("price_bar_daily", sql, [*names, day, day])}


def index_bars(symbol: str, start=None) -> list[dict]:
    """``{session_date, close}`` of the stored index level ``index:<symbol>`` (``index:SPX``, the Cboe S&P 500
    close), oldest first, from ``start`` on; ``session_date`` as ``YYYY-MM-DD``. Nominal: a level has no factor and
    no symbol row, so the by-ticker reads above never see it. ``[]`` when none is stored (Co-movement's benchmark
    fallback, #393)."""
    sql = ("SELECT CAST(session_date AS VARCHAR) AS session_date, close FROM price_bar_daily WHERE security_id = ? "
           "AND close IS NOT NULL AND NOT isnan(close)")
    params: list = [f"index:{str(symbol).strip().upper()}"]
    sql = _bounded(sql, params, "session_date", start, None)
    return _rows("price_bar_daily", sql + " ORDER BY session_date", params)


# ── The ownership store (PR 16) ───────────────────────────────────────────────────────────────────────────────

def _tickers(tickers: Iterable[str] | None) -> list[str] | None:
    return None if tickers is None else sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})


def _where(tickers: list[str] | None, day_col: str, start, end, extra: str = "") -> tuple[str, list]:
    """`` WHERE`` over ``tickers`` (all when None) and ``start <= day_col <= end`` (either bound optional)."""
    parts, params = ["ticker IS NOT NULL"] + ([extra] if extra else []), []
    if tickers is not None:
        parts.append(f"ticker IN ({', '.join('?' * len(tickers))})")
        params += tickers
    if start is not None:
        parts.append(f"{day_col} >= ?")
        params.append(_day(start))
    if end is not None:
        parts.append(f"{day_col} <= ?")
        params.append(_day(end))
    return " WHERE " + " AND ".join(parts), params


def _completed(rows: list[dict]) -> list[dict]:
    """Mark each period ``complete``: once the SEC has published the 13F data set that holds its filing deadline
    (``closed``, #732, owner 12 Nov 2026: a quarter closes on the SEC's zip), or, where the store has not read the
    SEC's data-set page yet (``closed`` NULL or absent), when its filing deadline has passed in New York.

    A period with **no** deadline counts as complete, and says so once: the flag exists so a reader can hold back
    a quarter that is still arriving, and reading "unknown" as "arriving" would hold back a whole board over
    missing metadata instead (#514 review). Failing open keeps the old behaviour for such a row."""
    today = calendar.today_ny()
    unknown = 0
    for r in rows:
        if r.get("closed") is not None:
            r["complete"] = bool(r["closed"])
            continue
        deadline = r.get("filing_deadline")
        r["complete"] = deadline is None or deadline < today
        unknown += deadline is None
    if unknown:
        logger.warning("13F: %d row(s) with no filing deadline, counted as a settled period", unknown)
    return rows


def holders_13f(tickers: Iterable[str] | None = None, periods: Iterable | None = None) -> list[dict]:
    """``sec13f_ticker_period`` rows (13F institutional holders per ticker and report period: shares, value, holders,
    concentration, flows against the calendar quarter before, breadth) of ``tickers`` (every ticker when None) and
    ``periods`` (every period when None), by ticker and period. ``complete`` is :func:`_completed`'s: the SEC data
    set covering the deadline is published (``closed``), else the filing deadline has passed (New York today);
    before it, the quarter is still arriving."""
    wanted = _tickers(tickers)
    if wanted == []:
        return []
    sql, params = _where(wanted, "period", None, None)
    if periods is not None:
        days = sorted({_day(p) for p in periods})
        if not days:
            return []
        sql += f" AND period IN ({', '.join('?' * len(days))})"
        params += days
    return _completed(_rows("sec13f_ticker_period",
                            f"SELECT * FROM sec13f_ticker_period{sql} ORDER BY ticker, period", params))


def _columns(table: str) -> set[str]:
    """The column names of a served table (none when it is not there)."""
    return {r["column_name"] for r in _rows(table, "SELECT column_name FROM information_schema.columns "
                                                   "WHERE table_name = ?", [table], missing_table_ok=True)}


def tickers_13f(period=None) -> list[str]:
    """The tickers the 13F store holds for one report period, sorted; by default the newest **settled** one.

    That default is the live universe. Every ticker of every period would reach back to 2013 and carry names
    delisted years ago, and a caller that rotates through the list asking a provider never-stored-first would let
    that dead tail own the rotation for good (#515 review). A caller that wants the rows and not the names uses
    ``holders_13f``; this exists so one does not pull a quarter of a million rows to build a list of eight
    thousand."""
    if period is None:
        # The newest settled period by ``_completed``'s rule (#732 F3): closed once the SEC lists its data set; where
        # no listing is read (``closed`` NULL), its deadline has passed; no deadline counts as settled. A store built
        # before the ``closed`` column has only the deadline.
        deadline = "filing_deadline IS NULL OR filing_deadline < ?"
        settled = f"coalesce(closed, {deadline})" if "closed" in _columns("sec13f_ticker_period") else deadline
        sql = ("SELECT DISTINCT ticker FROM sec13f_ticker_period WHERE period = "
               f"(SELECT max(period) FROM sec13f_ticker_period WHERE {settled}) ORDER BY ticker")
        params = [calendar.today_ny()]
    else:
        sql = "SELECT DISTINCT ticker FROM sec13f_ticker_period WHERE period = ? ORDER BY ticker"
        params = [_day(period)]
    return [r["ticker"] for r in _rows("sec13f_ticker_period", sql, params) if r.get("ticker")]


def filer_breaks_13f(tickers: Iterable[str] | None = None, periods: Iterable | None = None,
                     kind: str | None = None) -> list[dict]:
    """``sec13f_filer_breaks`` rows of ``tickers``, ``periods`` and ``kind`` (every one when None): per ticker and
    settled quarter, each filer that started reporting (``started``: no holdings report in the quarter before) or
    stopped (``stopped``: none in the quarter), with the shares it held. The flows leave these filers out
    (#732), so this is where a ticker's series broke. By ticker, period, kind and shares, largest first.
    Kind ``reportable`` (#2664) is the ticker's own: its share entered the SEC's 13(f) list in the quarter, or came
    back to it, so no flow is known; its ``cik`` is empty. A store built before the table existed gives no rows."""
    wanted = _tickers(tickers)
    if wanted == []:
        return []
    sql, params = _where(wanted, "period", None, None)
    if periods is not None:
        days = sorted({_day(p) for p in periods})
        if not days:
            return []
        sql += f" AND period IN ({', '.join('?' * len(days))})"
        params += days
    if kind is not None:
        sql += " AND kind = ?"
        params.append(kind)
    return _rows("sec13f_filer_breaks", f"SELECT * FROM sec13f_filer_breaks{sql} "
                 "ORDER BY ticker, period, kind, shares DESC, cik", params, missing_table_ok=True)


def type_holdings_13f(tags: Iterable[str] | None = None, periods: Iterable | None = None) -> list[dict]:
    """``sec13f_type_holdings`` rows of investor ``tags`` (every type when None; ``all`` is every filer) and
    ``periods`` (every period when None): per type and quarter its largest tickers by value with their ``share`` (%)
    of the type's portfolio, and the rest as one row whose ``ticker`` is None (#760). The types are Unusual Whales'
    institution tags of the ``snapshot_date`` snapshot. By tag, period and rank, the rest last. A store built before
    the table existed gives no rows."""
    sql, params = " WHERE true", []
    if tags is not None:
        wanted = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
        if not wanted:
            return []
        sql += f" AND tag IN ({', '.join('?' * len(wanted))})"
        params += wanted
    if periods is not None:
        days = sorted({_day(p) for p in periods})
        if not days:
            return []
        sql += f" AND period IN ({', '.join('?' * len(days))})"
        params += days
    return _rows("sec13f_type_holdings", f"SELECT * FROM sec13f_type_holdings{sql} "
                 "ORDER BY tag, period, rank NULLS LAST", params, missing_table_ok=True)


def _type_filter(tags: Iterable[str] | None, periods: Iterable | None) -> tuple[str, list] | None:
    """The ``WHERE`` of a per-type 13F table for ``tags`` and ``periods`` (None: every one), None when either asks for
    nothing."""
    sql, params = " WHERE true", []
    if tags is not None:
        wanted = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
        if not wanted:
            return None
        sql += f" AND tag IN ({', '.join('?' * len(wanted))})"
        params += wanted
    if periods is not None:
        days = sorted({_day(p) for p in periods})
        if not days:
            return None
        sql += f" AND period IN ({', '.join('?' * len(days))})"
        params += days
    return sql, params


def type_sector_13f(tags: Iterable[str] | None = None, periods: Iterable | None = None) -> list[dict]:
    """``sec13f_type_sector`` rows of investor ``tags`` and ``periods`` (None: every one): per type, quarter and
    sector (the spine's, today's) the value its filers hold and its ``share`` (%) of the type's portfolio (#788). By
    tag, period and value, largest first. A store built before the table existed gives no rows."""
    where = _type_filter(tags, periods)
    if where is None:
        return []
    return _rows("sec13f_type_sector", f"SELECT * FROM sec13f_type_sector{where[0]} "
                 "ORDER BY tag, period, value DESC, sector", where[1], missing_table_ok=True)


def type_flow_13f(tags: Iterable[str] | None = None, periods: Iterable | None = None) -> list[dict]:
    """``sec13f_type_flow`` rows of investor ``tags`` and ``periods`` (None: every one): per type and quarter the
    dollars its continuing filers bought and sold, split-adjusted, and the net (#788). By tag and period. A store
    built before the table existed gives no rows."""
    where = _type_filter(tags, periods)
    if where is None:
        return []
    return _rows("sec13f_type_flow", f"SELECT * FROM sec13f_type_flow{where[0]} ORDER BY tag, period", where[1],
                 missing_table_ok=True)


def filer_style_13f(query: str | None = None, ciks: Iterable[str] | None = None, limit: int = 20) -> list[dict]:
    """``sec13f_filer_style`` rows (#779): each filer's style over the newest settled quarters, one row per filer.
    ``ciks`` picks filers by CIK (leading zeros ignored); ``query`` finds them by a piece of the name or a CIK, for
    the board's filer picker (#928). Largest book first, at most ``limit`` rows. Neither given: no rows. A store
    built before the table existed gives no rows."""
    if ciks is not None:
        wanted = sorted({str(c).strip().lstrip("0") for c in ciks if str(c).strip().lstrip("0")})
        if not wanted:
            return []
        sql, params = f"ltrim(cik, '0') IN ({', '.join('?' * len(wanted))})", wanted
    elif query and query.strip():
        q = query.strip()
        sql, params = "(filer_name ILIKE ? OR ltrim(cik, '0') = ?)", [f"%{q}%", q.lstrip("0")]
    else:
        return []
    return _rows("sec13f_filer_style", f"SELECT * FROM sec13f_filer_style WHERE {sql} "
                 "ORDER BY value DESC NULLS LAST, cik LIMIT ?", params + [int(limit)], missing_table_ok=True)


def filer_holdings_13f(cik: str) -> list[dict]:
    """``sec13f_filer_holdings`` rows of one filer (#928): per quarter its largest named tickers with their ``weight``
    (%) of its book, and the rest as one row whose ``ticker`` is None. By period and rank, the rest last. A store
    built before the table existed gives no rows."""
    bare = str(cik or "").strip().lstrip("0")
    if not bare:
        return []
    return _rows("sec13f_filer_holdings", "SELECT * FROM sec13f_filer_holdings WHERE ltrim(cik, '0') = ? "
                 "ORDER BY period, rank NULLS LAST", [bare], missing_table_ok=True)


def corrected_13f(tickers: Iterable[str] | None = None, cik: str | None = None, start=None) -> list[dict]:
    """``sec13f_corrected`` rows (#3167): per ticker, quarter and filer the lines the build corrected, as used and as
    filed; of ``tickers``, one filer (``cik``, leading zeros ignored) and the quarters from ``start`` on (None: every
    one). By ticker, period and CIK. A store built before the table existed gives no rows."""
    wanted = _tickers(tickers)
    if wanted == []:
        return []
    sql, params = _where(wanted, "period", start, None)
    if cik is not None:
        sql += " AND ltrim(cik, '0') = ?"
        params = [*params, str(cik).strip().lstrip("0")]
    return _rows("sec13f_corrected", f"SELECT * FROM sec13f_corrected{sql} ORDER BY ticker, period, cik", params,
                 missing_table_ok=True)


def fund_swap_exposure(tickers: Iterable[str]) -> list[dict]:
    """``fund_swap_exposure`` rows of ``tickers`` (#1448): the registered funds' single-name swaps on each stock in
    the newest typed N-PORT quarter, biggest notional first. A store built before the table existed gives no rows."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("fund_swap_exposure", f"SELECT * FROM fund_swap_exposure WHERE ticker IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY ticker, abs(notional_usd) DESC, series_id", wanted,
                 missing_table_ok=True)


def fund_private_marks(keys: Iterable[str] | None = None) -> list[dict]:
    """``fund_private_holding`` rows (#1674): the private companies two or more registered funds hold in the newest
    typed N-PORT quarter, one per company key (``rcdata.private_names.company_key``), biggest value first. ``keys``
    names company keys; None is every row. A store built before the table existed gives no rows."""
    if keys is None:
        return _rows("fund_private_holding", "SELECT * FROM fund_private_holding ORDER BY value_usd DESC NULLS LAST, "
                     "company_key", [], missing_table_ok=True)
    wanted = sorted({str(k).strip() for k in keys if str(k or "").strip()})
    if not wanted:
        return []
    return _rows("fund_private_holding", f"SELECT * FROM fund_private_holding WHERE company_key IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY value_usd DESC NULLS LAST, company_key", wanted,
                 missing_table_ok=True)


def fund_debt(tickers: Iterable[str] = ()) -> list[dict]:
    """``fund_debt_holding`` rows of ``tickers`` (#1925): per company and N-PORT quarter, the debt registered funds
    hold (``funds``, ``value_usd``, straight and convertible apart), oldest quarter first. A company is one row under
    one ticker, its first share class's (GOOG; GOOGL has none, #3018). A store built before the table existed gives no
    rows."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("fund_debt_holding", f"SELECT * FROM fund_debt_holding WHERE ticker IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY ticker, quarter", wanted, missing_table_ok=True)


def mf_ownership(tickers: Iterable[str]) -> list[dict]:
    """``mf_ticker_ownership`` rows of ``tickers`` (#1679): per stock and kind (``index``, ``active``, ``unknown``),
    how many mutual fund series hold it and their shares and value in the newest typed N-PORT quarter. A store built
    before the table existed gives no rows."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("mf_ticker_ownership", f"SELECT * FROM mf_ticker_ownership WHERE ticker IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY ticker, kind", wanted, missing_table_ok=True)


def passive_ownership(tickers: Iterable[str]) -> list[dict]:
    """``etf_passive_ownership`` rows of ``tickers`` (#1678): TickerInside's lower-bound percent of each stock held by
    the covered US ETFs (``pct_etf``), the funds counted and the basis (``company``, or ``class``: of that class's
    shares only). A screen that shows it links ``https://tickerinside.com`` (CC BY 4.0). A store built before the
    table existed gives no rows."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("etf_passive_ownership", f"SELECT * FROM etf_passive_ownership WHERE ticker IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY ticker", wanted, missing_table_ok=True)


def mf_holders(ticker: str, limit: int = 10) -> list[dict]:
    """The ``limit`` largest mutual fund holders of ``ticker`` by value (#1679), from ``mf_holdings_nport``."""
    t = str(ticker or "").strip().upper()
    if not t:
        return []
    return _rows("mf_holdings_nport", "SELECT * FROM mf_holdings_nport WHERE ticker = ? "
                 "ORDER BY value_usd DESC NULLS LAST, series_id LIMIT ?", [t, int(limit)], missing_table_ok=True)


def institution_tags(cik: str) -> list[str]:
    """One 13F filer's types (#779: shown beside the style our own data measures), sorted: ``sec13f_filer_type``'s
    rows, a tag of our own followed by its origin (``hedge_fund (sec/adv)``, #1653) and UW's frozen tags plain;
    else the newest ``uw_institution`` snapshot's (a store from before that table); ``[]`` when the filer is not
    there."""
    bare = str(cik or "").strip().lstrip("0")
    if not bare:
        return []
    typed = _rows("sec13f_filer_type", "SELECT tag, origin FROM sec13f_filer_type WHERE ltrim(cik, '0') = ? "
                  "ORDER BY tag, origin", [bare], missing_table_ok=True)
    if typed:
        return sorted({r["tag"] if r["origin"] == "uw/frozen" else f"{r['tag']} ({r['origin']})" for r in typed})
    rows = _rows("uw_institution", "SELECT DISTINCT unnest(tags) AS tag FROM uw_institution "
                 "WHERE ltrim(cik, '0') = ? AND snapshot_date = (SELECT max(snapshot_date) FROM uw_institution) "
                 "ORDER BY 1", [bare], missing_table_ok=True)
    return [r["tag"] for r in rows if r["tag"]]


def _newest_period_rows(table: str, ticker: str) -> list[dict]:
    t = str(ticker or "").strip().upper()
    if not t:
        return []
    return _rows(table, f"SELECT * FROM {table} WHERE ticker = ? AND period = (SELECT max(period) FROM {table} "
                 "WHERE ticker = ?) ORDER BY cik", [t, t], missing_table_ok=True)


def option_holders_13f(ticker: str) -> list[dict]:
    """``sec13f_option_holders`` rows of one ticker in its newest quarter (#1447): per filer its call and put lines,
    in underlying shares and dollars. A store built before the table existed gives no rows."""
    return _newest_period_rows("sec13f_option_holders", ticker)


def prn_holders_13f(ticker: str) -> list[dict]:
    """``sec13f_prn_holders`` rows of one issuer ticker in its newest quarter (#1450): per filer and note its
    principal and dollars. A store built before the table existed gives no rows."""
    return _newest_period_rows("sec13f_prn_holders", ticker)


def reported_by_13f(query: str = "", limit: int = 200) -> list[dict]:
    """``sec13f_reported_by`` rows of the newest quarter (#1449), the filers whose name holds ``query`` (all when
    empty), at most ``limit`` rows, by filer and the list's order."""
    like = "%" + str(query or "").strip().upper().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return _rows("sec13f_reported_by", "SELECT * FROM sec13f_reported_by WHERE period = "
                 "(SELECT max(period) FROM sec13f_reported_by) AND (upper(filer_name) LIKE ? ESCAPE '\\' "
                 "OR upper(coalesce(manager_name, '')) LIKE ? ESCAPE '\\') ORDER BY filer_name, cik, seq NULLS FIRST "
                 "LIMIT ?", [like, like, int(limit)], missing_table_ok=True)


def late_reveals_13f(limit: int = 20) -> list[dict]:
    """``sec13f_late_reveals`` (#1450): the newest reveals first, at most ``limit``."""
    return _rows("sec13f_late_reveals", "SELECT * FROM sec13f_late_reveals ORDER BY filed DESC, value DESC NULLS LAST "
                 "LIMIT ?", [int(limit)], missing_table_ok=True)


def congress_reports(since: date) -> list[dict]:
    """The Congress transaction reports filed on or after ``since`` (#1864), House then Senate: every parsed trade
    (``report_status`` ``ok``) and one row per report nobody could read (``paper``: a scan, or a PDF with no text),
    with its ``chamber``, ``report_id`` and ``office``. ``account`` is the House's; the Senate's report has none."""
    out = []
    for table, chamber, report, office, account in (
            ("house_ptr", "House", "doc_id", "state_district", "account"),
            ("senate_ptr", "Senate", "report_id", "office", "NULL")):
        out += _rows(table, f"SELECT '{chamber}' AS chamber, {report} AS report_id, {office} AS office, filer_name, "
                     f"filing_date, CASE status WHEN 'no_text' THEN 'paper' ELSE status END AS report_status, line, owner, "
                     f"{account} AS account, asset_name, asset_type, ticker, txn_type, txn_type_raw, "
                     f"transaction_date, amount_range, amount_min, amount_max, url FROM {table} "
                     "WHERE status IN ('ok', 'paper', 'no_text') AND filing_date >= ?", [_day(since)], missing_table_ok=True)
    return out


def lobbying_filings(tickers: Iterable[str]) -> list[dict]:
    """``lobbying_filing`` rows that count (``effective``) for ``tickers`` (#1864), by quarter, largest amount first."""
    wanted = sorted({str(t).strip().upper() for t in tickers})
    if not wanted:
        return []
    return _rows("lobbying_filing", f"SELECT * FROM lobbying_filing WHERE effective AND ticker IN "
                 f"({', '.join('?' * len(wanted))}) ORDER BY quarter, coalesce(expenses, income) DESC NULLS LAST, "
                 "registrant_name", wanted, missing_table_ok=True)


def lobbying_whole_quarters() -> set[str]:
    """The quarters of ``lobbying_filing`` whose list was read to its end (``whole``): in any other, a company with no
    report may only not be fetched yet (#1864)."""
    return {r["quarter"] for r in _rows("lobbying_filing", "SELECT DISTINCT quarter FROM lobbying_filing "
                                        "WHERE whole", [], missing_table_ok=True)}


def periods_13f() -> list[dict]:
    """``sec13f_periods``: per report period its filers, value, the share of value named a ticker (``coverage``) and
    ``complete``, by period."""
    return _completed(_rows("sec13f_periods", "SELECT * FROM sec13f_periods ORDER BY period", []))


def cusip_map_13f(periods: Iterable | None = None) -> list[dict]:
    """``sec13f_cusip_map`` rows a ticker was named for (``period``, ``cusip``, ``ticker``, ``map_source``), of
    ``periods`` (every period when None), by period and CUSIP. A CUSIP the spine could not name is left out: it has
    no ticker to belong to."""
    sql, params = "", []
    if periods is not None:
        days = sorted({_day(p) for p in periods})
        if not days:
            return []
        sql = f" AND period IN ({', '.join('?' * len(days))})"
        params = days
    return _rows("sec13f_cusip_map",
                 f"SELECT period, cusip, ticker, map_source FROM sec13f_cusip_map WHERE ticker IS NOT NULL{sql} "
                 "ORDER BY period, cusip", params)


def finra_short_interest(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """FINRA's consolidated short interest of ``tickers`` by settlement date (``start <= settlement_date <= end``),
    by ticker and date: the ``finra_short_interest`` table, not the ``short_interest`` bridge view (review N3)."""
    wanted = _tickers(tickers)
    if not wanted:
        return []
    sql, params = _where(wanted, "settlement_date", start, end)
    return _rows("finra_short_interest", f"SELECT * FROM finra_short_interest{sql} ORDER BY ticker, settlement_date, "
                                         "symbol", params)


def shortable(tickers: Iterable[str] | None = None, session=None) -> list[dict]:
    """IBKR's borrow fee, rebate and shares available for ``tickers`` (every named ticker when None) in the snapshot of
    ``session`` (the newest session stored when None), by ticker."""
    wanted = _tickers(tickers)
    if wanted == []:
        return []
    sql, params = _where(wanted, "session_date", None, None)
    if session is None:
        sql += " AND session_date = (SELECT max(session_date) FROM ibkr_shortable)"
    else:
        sql += " AND session_date = ?"
        params.append(_day(session))
    return _rows("ibkr_shortable", f"SELECT * FROM ibkr_shortable{sql} ORDER BY ticker, snapshot_at", params)


def threshold_list(on=None) -> list[dict]:
    """The Reg SHO threshold securities of day ``on`` (the newest list stored when None), every market, by market and
    symbol; a symbol the spine does not name is kept (``ticker`` None)."""
    if on is None:
        sql, params = "list_date = (SELECT max(list_date) FROM regsho_threshold)", []
    else:
        sql, params = "list_date = ?", [_day(on)]
    return _rows("regsho_threshold", f"SELECT * FROM regsho_threshold WHERE {sql} ORDER BY market, symbol", params)


def threshold_days(ticker: str, start=None) -> tuple[list, list]:
    """``(the list days ticker was on, every list day stored)``, both since ``start`` and ascending: the Reg SHO
    threshold history of one ticker, every market, for the 13F row's short-pressure section (#1423)."""
    t, since = str(ticker or "").strip().upper(), _day(start) or date(1900, 1, 1)
    days = [r["list_date"] for r in _rows(
        "regsho_threshold", "SELECT DISTINCT list_date FROM regsho_threshold WHERE ticker = ? AND list_date >= ? "
                            "ORDER BY list_date", [t, since])]
    every = [r["list_date"] for r in _rows(
        "regsho_threshold", "SELECT DISTINCT list_date FROM regsho_threshold WHERE list_date >= ? ORDER BY list_date",
        [since])]
    return days, every


def fails_to_deliver(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """The SEC's fails-to-deliver of ``tickers`` (``start <= settlement_date <= end``), by ticker and date."""
    wanted = _tickers(tickers)
    if not wanted:
        return []
    sql, params = _where(wanted, "settlement_date", start, end)
    return _rows("sec_ftd", f"SELECT * FROM sec_ftd{sql} ORDER BY ticker, settlement_date, cusip", params)


def insider_transactions(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """The Form 4 transactions of ``tickers`` filed ``start <= filed <= end``, by ticker, newest filing first. Only
    rows that are a transaction (the table's ``status`` ok, here ``parse_status``, since ``status`` is the dataset's
    check): a filing that did not parse or reported none is left out."""
    wanted = _tickers(tickers)
    if not wanted:
        return []
    sql, params = _where(wanted, "filed", start, end, "status = 'ok'")
    return _rows("insider_transactions", f"SELECT * EXCLUDE (status), status AS parse_status "
                                         f"FROM insider_transactions{sql} "
                                         "ORDER BY ticker, filed DESC, accession, tx_table DESC, line", params)


def insider_transactions_filed(since: date, ciks: Iterable[str] | None = None, days: Iterable[date] = ()) -> list[dict]:
    """``insider_transactions`` of every issuer filed on or after ``since``, the rows that no ticker was named for among
    them; of ``ciks`` (no leading zeros) and their trades on ``days`` only, when given. In the order of
    ``company_insider_transactions``."""
    wanted, days = None if ciks is None else sorted(ciks), sorted(days)
    if wanted == []:
        return []
    of = "" if wanted is None else f"AND ltrim(issuer_cik, '0') IN ({', '.join('?' * len(wanted))}) "
    of += f"AND transaction_date IN ({', '.join('?' * len(days))}) " if days else ""
    return _rows("insider_transactions", "SELECT * EXCLUDE (status), status AS parse_status FROM insider_transactions "
                 f"WHERE status = 'ok' AND filed >= ? {of}ORDER BY filed DESC, accession, tx_table DESC, line",
                 [_day(since), *(wanted or []), *days])


def company_insider_transactions(ticker: str, start=None, end=None) -> list[dict]:
    """``insider_transactions`` of ``ticker``'s company, whichever of its share classes the store named (GOOG's are under
    GOOGL) and also where it named none, as for a filing whose symbol box holds two ("HEI, HEI.A"): the issuer's CIK decides."""
    tickers = company_tickers(ticker)
    cik = next((str(r["cik"]).lstrip("0") for r in identity([ticker]) if r.get("cik")), None)
    return _rows("insider_transactions", "SELECT * EXCLUDE (status), status AS parse_status FROM insider_transactions "
                 f"WHERE status = 'ok' AND (ticker IN ({', '.join('?' * len(tickers))}) OR ltrim(issuer_cik, '0') = ?) "
                 "AND filed BETWEEN ? AND ? ORDER BY filed DESC, accession, tx_table DESC, line",
                 [*tickers, cik, _day(start or date.min), _day(end or date.max)])


def beneficial_ownership(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """The Schedule 13D and 13G rows of ``tickers`` filed ``start <= filed <= end``, by ticker, newest filing first:
    one per reporting person (``parse_status`` ok), or one ``header_only`` row for a text filing (who filed on whom,
    no amounts). A filing whose document did not parse is left out."""
    wanted = _tickers(tickers)
    if not wanted:
        return []
    sql, params = _where(wanted, "filed", start, end, "status <> 'unparsed'")
    return _rows("beneficial_ownership", f"SELECT * EXCLUDE (status), status AS parse_status "
                                         f"FROM beneficial_ownership{sql} "
                                         "ORDER BY ticker, filed DESC, accession, person_line", params)


# ── The fundamentals layer (PR 12) ────────────────────────────────────────────────────────────────────────────

# A table several datasets write maps to None: each row's ``status`` is the newest check of its ``source``.
DATASET_OF_TABLE.update({"fundamental_company": "fundamentals/tables", "fundamental_fact": None, "earnings_event": None, "estimate_latest": "yfinance/estimates",
                         "recommendation_trend": "finnhub/recommendation",
                         "analyst_action": "yfinance/upgrades", "earnings_release": None,
                         "bond": "wrds/bonds", "bond_day": "wrds/bonds",
                         "filing_item": "sec/filings", "segment_revenue": None, "customer_share": None,
                         "peer_group": "fundamentals/tables", "fundamental_revision": None,
                         "earnings_reported": None, "earnings_report_history": None,
                         "earnings_transcript": "alphavantage/earnings_transcripts",
                         "fiscal_calendar": "alphavantage/earnings",
                         "audit_flag": "wrds/audit", "source_difference": None})
KIND_OF_TABLE.update({t: "fundamentals" for t in ("fundamental_company", "fundamental_fact", "earnings_event", "estimate_latest",
                                                  "recommendation_trend", "analyst_action", "earnings_release", "bond", "bond_day",
                                                  "filing_item", "segment_revenue", "customer_share", "peer_group",
                                                  "fundamental_revision", "earnings_reported",
                                                  "earnings_report_history", "earnings_transcript",
                                                  "fiscal_calendar",
                                                  "audit_flag", "source_difference")})


def _cik(cik) -> str:
    """A CIK as the layer keys it: digits without leading zeros (``0000789019`` and 789019 are ``789019``)."""
    text = str(cik or "").strip()
    return str(int(text)) if text.isdigit() else text


def recommendation(ticker: str) -> dict | None:
    """The newest month of ``recommendation_trend`` of the company ``ticker`` belongs to: its five analyst rating counts,
    under whichever of its share classes they were asked. ``period`` is the month they are of, and may be an old one."""
    wanted = company_tickers(ticker)
    return next(iter(_rows("recommendation_trend", f"SELECT * FROM recommendation_trend WHERE ticker IN "
                           f"({', '.join('?' * len(wanted))}) ORDER BY period DESC, ticker LIMIT 1", wanted)), None)


def statements(cik, period_type: str = "quarterly", n: int = 8, fields: Iterable[str] | None = None) -> list[dict]:
    """``fundamental_fact`` rows of company ``cik``: its ``n`` newest period ends of ``period_type`` (``annual`` or
    ``quarterly``), one row per field (``fields`` only, when given), newest first. Every SEC row carries its
    accession, filed date and form; a ``preliminary`` row (UW's, ahead of the 10-Q) has none.

    The ``n`` period ends are the company's, counted over every field, before ``fields`` narrows the rows: a field
    missing on some of those ends gets fewer than ``n`` rows, and its older values are not reached for (so the
    rows of several fields line up on the same ends)."""
    sql = "SELECT * FROM fundamental_fact WHERE cik = ? AND period_type = ?"
    params: list = [_cik(cik), str(period_type)]
    wanted = [str(f) for f in fields or []]
    if wanted:
        sql += f" AND field IN ({', '.join('?' * len(wanted))})"
        params += wanted
    sql += (" AND period_end IN (SELECT DISTINCT period_end FROM fundamental_fact WHERE cik = ? AND period_type = ? "
            "ORDER BY period_end DESC LIMIT ?) ORDER BY period_end DESC, field")
    return _rows("fundamental_fact", sql, params + [_cik(cik), str(period_type), int(n)])


def fundamental_companies(tickers: Iterable[str]) -> list[dict]:
    """``fundamental_company`` rows of ``tickers`` (upper-cased): the CIK a ticker's statements are filed under, the
    filer's kind (``is_us``, ``us_gaap``, ``non_usd_units``), the day its facts were last read (``facts_as_of``) and
    its filing list (``submissions_as_of``), and its newest statement (``newest_filed``, ``newest_period_end``)."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("fundamental_company", f"SELECT * FROM fundamental_company WHERE ticker IN "
                                        f"({', '.join('?' * len(wanted))}) ORDER BY ticker", wanted)


def statements_many(ciks: Iterable, annual_years: int, quarters: int) -> list[dict]:
    """``fundamental_fact`` rows of several companies at once (a board's batch): per company its ``annual_years``
    newest fiscal years and ``quarters`` newest quarter ends (and as many ends of the filer's ``ytd`` rows), every field, preliminary rows included (they carry
    ``preliminary`` true and no accession), by company, period type and period end. The window is counted per company
    over every field, as ``statements`` counts it (fiscal years for annual rows, period ends for quarterly ones)."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    marks = ", ".join("?" * len(wanted))
    # An annual record is a fiscal year (its fields may end on two days), a quarterly one a period end.
    def key(t: str) -> str:
        return (f"CASE WHEN {t}.period_type = 'annual' THEN CAST({t}.fiscal_year AS VARCHAR) "
                f"ELSE CAST({t}.period_end AS VARCHAR) END")
    sql = f"""
        WITH ends AS (
            SELECT cik, period_type, pkey, dense_rank() OVER (PARTITION BY cik, period_type ORDER BY pkey DESC) AS k
            FROM (SELECT DISTINCT cik, period_type, {key("x")} AS pkey FROM fundamental_fact x WHERE cik IN ({marks})))
        SELECT f.* FROM fundamental_fact f JOIN ends e
          ON e.cik = f.cik AND e.period_type = f.period_type AND e.pkey = {key("f")}
        WHERE f.cik IN ({marks})
          AND ((f.period_type = 'annual' AND e.k <= ?) OR (f.period_type IN ('quarterly', 'ytd') AND e.k <= ?))
        ORDER BY f.cik, f.period_type, f.period_end, f.field"""
    return _rows("fundamental_fact", sql, wanted + wanted + [int(annual_years), int(quarters)])


def earnings_reported(cik=None, since=None) -> list[dict]:
    """``earnings_reported`` rows (of ``cik``, or every company; reported on or after ``since``, when given) by company and quarter: the EPS a company reported
    as its source serves it (Alpha Vantage, Yahoo, or the frozen UW rows), with that source's consensus and surprise.

    Not the SEC's GAAP EPS, which is ``fundamental_fact``'s ``eps_diluted``. A reported EPS is usually the
    company's adjusted figure, so the two are comparable only when the difference is stated; ``source`` is on
    every row for that reason.
    """
    sql, params = "SELECT * FROM earnings_reported WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(str(cik))
    if since is not None:
        sql += " AND report_date >= ?"
        params.append(_day(since))
    return _rows("earnings_reported", sql + " ORDER BY cik, period_end", params, missing_table_ok=True)


def fiscal_calendar(tickers: Iterable = ()) -> list[dict]:
    """Alpha Vantage's fiscal calendar of each company (``earnings.fiscal_calendar``, #1870): the month its fiscal
    year ends, its newest reported quarter and that quarter's ``YYYYQn`` label as Alpha Vantage names it. Every
    company when ``tickers`` is empty."""
    names = sorted({str(t).strip().upper() for t in (tickers or ()) if str(t or "").strip()})
    if names:
        marks = ", ".join("?" for _ in names)
        return _rows("fiscal_calendar", f"SELECT * FROM fiscal_calendar WHERE ticker IN ({marks}) ORDER BY ticker",
                     names, missing_table_ok=True)
    return _rows("fiscal_calendar", "SELECT * FROM fiscal_calendar ORDER BY ticker", [], missing_table_ok=True)


def earnings_transcript(tickers: Iterable = (), quarter: str | None = None, text: bool = True) -> list[dict]:
    """The turns of an earnings call (``earnings.transcript``), in the order spoken.

    One company's newest stored quarter unless ``quarter`` names one (``YYYYQn``, the company's **fiscal**
    quarter, which is how the provider labels a call). Newest is the quarter ``fiscal_calendar`` names as the last
    reported one when that call is stored, else the highest stored label. ``text=False`` leaves the words out, for a
    caller that only wants to know which calls are held and how long they are.

    The turns are **not** split into prepared remarks and Q&A, because the provider sends no such field: the first
    analyst turn is the boundary, and splitting there is the caller's step
    (``module_earnings_radar.rules.transcript_split``). A caller that scores a report **before** it is published
    must check the quarter against the one it is scoring: the newest stored call is the last **reported**
    quarter's, which is the only call that exists.
    """
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    cols = "*" if text else "* EXCLUDE (content)"
    marks = ", ".join("?" * len(wanted))
    params: list = list(wanted)
    if quarter is not None:
        sql = (f"SELECT {cols} FROM earnings_transcript WHERE ticker IN ({marks}) AND quarter = ? "
               "ORDER BY ticker, seq")
        params.append(str(quarter).strip().upper())
    else:
        # Never by ``source_as_of``, the day the call was fetched: a backfilled old call is the newest fetch (#2618).
        # The calendar's label goes before the highest one, because a company that changed its fiscal year can hold a
        # lower label for a later call.
        sql = ("WITH newest AS (SELECT t.ticker, coalesce(max(t.quarter) FILTER (WHERE t.quarter = c.latest_label), "
               "max(t.quarter)) AS quarter FROM earnings_transcript t LEFT JOIN fiscal_calendar c "
               f"ON c.ticker = t.ticker WHERE t.ticker IN ({marks}) GROUP BY t.ticker) "
               f"SELECT {cols} FROM earnings_transcript SEMI JOIN newest USING (ticker, quarter) "
               f"WHERE ticker IN ({marks}) ORDER BY ticker, seq")
        params = params * 2
    return _rows("earnings_transcript", sql, params, missing_table_ok=True)


def earnings_transcript_calls() -> list[dict]:
    """Every stored earnings call, one row each: ``ticker``, ``quarter``, ``source_as_of``, ``turns`` and ``chars``
    (``earnings.transcript`` without its words), by ticker and quarter. The call reader's scope (#1915)."""
    return _rows("earnings_transcript",
                 "SELECT ticker, quarter, max(source_as_of) AS source_as_of, count(*) AS turns, "
                 "sum(length(coalesce(content, ''))) AS chars FROM earnings_transcript GROUP BY ticker, quarter "
                 "ORDER BY ticker, quarter", [], missing_table_ok=True)


def earnings_report_history(cik=None, start=None, end=None) -> list[dict]:
    """``earnings_report_history`` rows (of ``cik``, or every company) with ``start <= report_date <= end``, by
    company and quarter: the day each past quarter's results were made public.

    Compustat's ``rdq`` where it has one, else the 8-K, Alpha Vantage's or the frozen UW day; ``source`` says which.
    A past date only: a coming report is ``earnings_event``. A file built before the table existed answers []."""
    sql, params = "SELECT * FROM earnings_report_history WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(_cik(cik))
    if start is not None:
        sql += " AND report_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND report_date <= ?"
        params.append(_day(end))
    return _rows("earnings_report_history", sql + " ORDER BY cik, period_end", params, missing_table_ok=True)


def audit_flags(cik=None, kind=None, start=None, end=None) -> list[dict]:
    """``audit_flag`` rows (of ``cik``, or every company; of one ``kind``, or all four) with
    ``start <= file_date <= end``, newest first within a company: the restatements (``restatement``), late-filing
    notices (``late_filing``), director and officer changes (``officer_change``) and auditors' opinions
    (``audit_opinion``, for the fiscal year ``period_end``: ``going_concern`` in ``flags`` when the auditor doubts the
    company can go on, no flag when not) Audit Analytics recorded.

    ``flags`` is the list of what the feed marked (``fraud``, ``adverse``, ``ceo``, ``interim``, ...). A history:
    WRDS renews the feeds once a quarter, so the newest event can be more than three months old and a company's newest
    events are ``filing_items`` first. **An opinion is about one fiscal year and is no news after the next annual report**:
    a reader that calls a warning current has to check that the company filed none after ``file_date``. A file built
    before the table existed answers []."""
    sql, params = "SELECT * FROM audit_flag WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(_cik(cik))
    if kind is not None:
        sql += " AND kind = ?"
        params.append(str(kind))
    if start is not None:
        sql += " AND file_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND file_date <= ?"
        params.append(_day(end))
    return _rows("audit_flag", sql + " ORDER BY cik, file_date DESC, kind, event_key, person_key", params,
                 missing_table_ok=True)


def earnings_events(cik=None, start=None, end=None) -> list[dict]:
    """``earnings_event`` rows (of ``cik``, or every company) with ``start <= report_date <= end``, by date: a
    coming report from a calendar (``confirmed`` false) or one that happened (an 8-K item 2.02, its accession)."""
    sql, params = "SELECT * FROM earnings_event WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(_cik(cik))
    if start is not None:
        sql += " AND report_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND report_date <= ?"
        params.append(_day(end))
    return _rows("earnings_event", sql + " ORDER BY report_date, cik, source", params)


def recommendation_trend(tickers: Iterable[str]) -> list[dict]:
    """``recommendation_trend`` rows of ``tickers`` (upper-cased): each company's analyst rating counts by month,
    oldest first (#1856). A month whose ``source_as_of`` lies inside it is still being restated by the source."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("recommendation_trend",
                 f"SELECT * FROM recommendation_trend WHERE ticker IN ({', '.join('?' * len(wanted))}) "
                 "ORDER BY ticker, period", wanted)


def analyst_actions(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """``analyst_action`` rows of ``tickers`` (upper-cased), by ticker and moment: each analyst's dated change of grade
    and price target, published in New York from ``start`` to ``end`` (#3449). A company is under its one ticker; one that left and whose
    ticker is another company's now has none."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    params: list = list(wanted)
    sql = _bounded(f"SELECT * FROM analyst_action WHERE ticker IN ({', '.join('?' * len(wanted))})", params,
                   "graded_on", start, end)
    return _rows("analyst_action", sql + " ORDER BY ticker, graded_at, firm", params)


def earnings_releases(ciks: Iterable, start=None, end=None) -> list[dict]:
    """``earnings_release`` rows of ``ciks`` filed from ``start`` to ``end``, by company and time: when each results 8-K was
    public on EDGAR, in UTC (``accepted_at``) and in New York (``accepted_ny``). A company that left the market has its
    rows too, with no ``ticker``; its CIK is on ``delisted_security`` (#3449)."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    params: list = list(wanted)
    sql = _bounded(f"SELECT * FROM earnings_release WHERE cik IN ({', '.join('?' * len(wanted))})", params,
                   "filing_date", start, end)
    return _rows("earnings_release", sql + " ORDER BY cik, accepted_at, filing_date, accession", params)


def bonds(tickers: Iterable[str]) -> list[dict]:
    """``bond`` rows of ``tickers`` (upper-cased), by company and maturity: every corporate bond of theirs TRACE knows,
    with its terms, matured ones included (#3456). A company is under its one ticker. ``grade`` is TRACE's ``I``
    (investment grade) or ``H`` (high yield), ``maturity`` NULL for a bond that has none, and ``name_source`` says how the
    bond was matched to the company."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("bond", f"SELECT * FROM bond WHERE ticker IN ({', '.join('?' * len(wanted))}) "
                         "ORDER BY ticker, maturity NULLS LAST, cusip", wanted)


def bond_days(tickers: Iterable[str], start=None, end=None) -> list[dict]:
    """``bond_day`` rows of ``tickers`` from ``start`` to ``end``, by company, bond and day: the high, low and closing price
    (per 100 of face value) and yield (in percent, NULL where TRACE gives none) of each day a bond traded, the newest 504
    trading days of the table (#3456). **A history one to two months behind, not a quote**, and with no volume."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    params: list = list(wanted)
    sql = _bounded(f"SELECT * FROM bond_day WHERE ticker IN ({', '.join('?' * len(wanted))})", params,
                   "trade_date", start, end)
    return _rows("bond_day", sql + " ORDER BY ticker, cusip, trade_date", params)


def estimates(tickers: Iterable[str]) -> list[dict]:
    """``estimate_latest`` rows of ``tickers`` (upper-cased): each ticker's newest estimates per period."""
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return []
    return _rows("estimate_latest", f"SELECT * FROM estimate_latest WHERE ticker IN ({', '.join('?' * len(wanted))}) "
                                    "ORDER BY ticker, period", wanted)


def filing_items(ciks: Iterable, form: str, since=None) -> list[dict]:
    """The listed filings of several companies, one row per filing and 8-K item (``item`` NULL for a filing without
    items): ``cik``, ``accession``, ``form``, ``filing_date``, ``report_date`` (the end of the period a periodic report is
    about), ``item`` and ``accepted_at`` (when EDGAR accepted it, UTC), of ``form`` only and filed on or after ``since``
    (when given), by company, filing date and item. A file built before version 12 has no ``accepted_at``: its rows come
    without that key, which is why the columns are picked by pattern."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    sql = ("SELECT COLUMNS('^(cik|accession|form|filing_date|report_date|item|accepted_at)$') FROM filing_item "
           "WHERE kind = 'item' AND form = ? "
           f"AND cik IN ({', '.join('?' * len(wanted))})")
    params: list = [str(form), *wanted]
    if since is not None:
        sql += " AND filing_date >= ?"
        params.append(_day(since))
    return _rows("filing_item", sql + " ORDER BY cik, filing_date, accession, item", params)


# ── The three document readers, since the one-cutter change (#858) over ``filing_section`` ─────────────────────
#
# ``sec/filings`` cut the same documents a second time and stored the result as ``filing_item``'s
# ``kind = 'document'`` rows. Since #858 it cuts nothing: the one cutter is ``sec/forms``, and these three keep
# their names and their row shape so the boards that call them read the single cut without changing. ``item`` is
# the section (``business``, ``whole``, ``proxy``), and ``document`` is served as ``primary_document`` and
# ``section`` as ``item``, which is what a caller of the ``filing_item`` days reads. One value differs:
# ``primary_document`` is the **stored file** the section was cut out of (``<accession>.html.gz``, or an
# exhibit's own name), not the SEC's primary-document name that ``filing_item``'s ``kind = 'item'`` rows carry.
# A caller that builds an EDGAR link reads the filing list for the name; Value Chain is the only one, and #856
# is where it does. Each is a step on the way
# out: Value Chain (#856) and Relatedness (#841) move to ``form_business`` / ``form_whole``, and then these go.
#
# The two shapes differ in two places, and a caller that cares reads ``form_sections`` instead:
#   * a 40-F's AIF exhibit is a ``business`` row here (``filing_item`` called it ``aif``), so for such a filing
#     the exhibit can be the newest document and win;
#   * no row is ever ``capped``: ``ours-2`` stores a section whole (#847).
_DOC_COLUMNS = ("cik, accession, form, filing_date, report_date, document AS primary_document, "
                "section AS item, text, chars, quality, method, rules_version, "
                "source_as_of, fetched_at, run_id")
_DOC_COLUMNS_NO_TEXT = _DOC_COLUMNS.replace("section AS item, text, chars", "section AS item, chars")


def _newest_section_sql(cols: str, n: int) -> str:
    """Per company the newest ``filing_section`` row of one section: params ``[section, *ciks] * 2``.

    The window ranks the keys only and the text is fetched after, by key: a window over the text column held every
    candidate's text in its buffers, and eight SEC-read workers doing that at once ran out of a 1 GiB and a 3 GiB
    read limit (rc-sec-read, 16-17 Nov 2026).
    """
    where = f"section = ? AND cik IN ({', '.join('?' * n)})"
    return (f"WITH newest AS (SELECT cik, accession, document FROM filing_section WHERE {where} "
            "QUALIFY row_number() OVER (PARTITION BY cik ORDER BY filing_date DESC, accession DESC, "
            "document DESC) = 1) "
            f"SELECT {cols} FROM filing_section SEMI JOIN newest USING (cik, accession, document) "
            f"WHERE {where} ORDER BY cik")


def filing_text(cik, item: str = "business") -> dict | None:
    """The served text of company ``cik``'s newest annual report (``item`` ``business`` or ``whole``) or proxy
    (``proxy``), with its ``quality``; None when there is none."""
    rows = _rows("filing_section", f"SELECT {_DOC_COLUMNS} FROM filing_section WHERE cik = ? AND section = ? "
                                   "ORDER BY filing_date DESC, accession DESC, document DESC LIMIT 1",
                 [_cik(cik), str(item)])
    return rows[0] if rows else None


def filing_documents(cik, item: str = "business") -> list[dict]:
    """Every served document of ``item`` of company ``cik``, newest filing first. The form reader serves the
    newest filing only, so this is one row per document of it (#841 removed Relatedness's previous-year link)."""
    return _rows("filing_section", f"SELECT {_DOC_COLUMNS} FROM filing_section WHERE cik = ? AND section = ? "
                                   "ORDER BY filing_date DESC, accession DESC, document DESC",
                 [_cik(cik), str(item)])


def filing_texts(ciks: Iterable, item: str = "business", text: bool = True) -> list[dict]:
    """``filing_text`` of several companies at once: per company the newest served document of ``item``, one row
    each (a company with none is absent). ``text=False`` leaves the text out (a board's filing list)."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    cols = _DOC_COLUMNS if text else _DOC_COLUMNS_NO_TEXT
    return _rows("filing_section", _newest_section_sql(cols, len(wanted)), [str(item), *wanted] * 2)


def segments(cik, axis: str | None = None, source: str | None = None) -> list[dict]:
    """``segment_revenue`` rows of company ``cik`` (``axis`` ``business``, ``product`` or ``geographic``; ``source``
    ``sec/filings`` or ``wrds/segments``; each optional), newest period first, the biggest value first."""
    sql, params = "SELECT * FROM segment_revenue WHERE cik = ?", [_cik(cik)]
    for col, value in (("axis", axis), ("source", source)):
        if value is not None:
            sql += f" AND {col} = ?"
            params.append(str(value))
    return _rows("segment_revenue", sql + " ORDER BY period_end DESC, source, axis, value DESC", params)


def segments_many(ciks: Iterable, axis: str | None = None) -> list[dict]:
    """``segment_revenue`` rows of several companies at once (a board's batch; ``axis`` optional), by company, newest
    period first, then source and the biggest value first. A Compustat geographic segment with one area carries
    that area's member (``country:US``, as the annual report's own; ``region:<code>`` for a Compustat region),
    #1351."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    sql, params = f"SELECT * FROM segment_revenue WHERE cik IN ({', '.join('?' * len(wanted))})", list(wanted)
    if axis is not None:
        sql += " AND axis = ?"
        params.append(str(axis))
    # A board's batch: a file without the table (a partial build, a test's store) answers no rows, not a 500.
    return _rows("segment_revenue", sql + " ORDER BY cik, period_end DESC, source, value DESC", params,
                 missing_table_ok=True)


def segment_sets(rows: Iterable[dict], total: float | None, tolerance: float = 0.02) -> list[dict]:
    """The member sets among one filing's ``segment_revenue`` rows that add up to the company's revenue (#1048).

    The rows of one axis are a flat list in which a parent stands beside its children (Amazon: Product and Service
    beside the seven lines they split into), so the list sums to more than the revenue. The members one table of
    the report declares together on one axis (``report_tables``) are one set, and a set is usable when its values
    sum to ``total`` within ``tolerance``. Every usable set, the one with the most members first:
    ``{table, axis, members, shares}``, members by value, ``shares`` their values over ``total``. No choice is made
    among them here. No I/O: ``rows`` are :func:`segments` rows of one filing, ``total`` its annual revenue.
    """
    if not total or total <= 0:
        return []
    sets: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        for table in r.get("report_tables") or ():
            sets.setdefault((table, r["axis"]), []).append(r)
    out = []
    for (table, axis), members in sets.items():
        if abs(sum(m["value"] for m in members) - total) <= tolerance * total:
            members = sorted(members, key=lambda m: -m["value"])
            out.append({"table": table, "axis": axis, "members": [m.get("segment") or m.get("member") for m in members],
                        "shares": [m["value"] / total for m in members]})
    return sorted(out, key=lambda s: (-len(s["members"]), s["table"], s["axis"]))


def customers(cik) -> list[dict]:
    """``customer_share`` rows of company ``cik``, newest period first, the biggest share first."""
    return _rows("customer_share", "SELECT * FROM customer_share WHERE cik = ? "
                                   "ORDER BY period_end DESC, share DESC NULLS LAST, customer", [_cik(cik)])


#: The ``benchmark`` of a share that is of a segment's or another part of the revenue (``ixbrl.PART_OF_REVENUE``, #3086).
PART_OF_REVENUE = "part of revenue"


def customer_shares(ciks: Iterable, *benchmarks: str) -> list[dict]:
    """``customer_share`` rows of several companies at once: per company its newest period's customers with a share
    of one of ``benchmarks`` ("revenue" alone when none is named), the biggest share first, the annual report's own row
    first on a tie.

    Compustat dates a 52-week filer's year at the month's end, so one fiscal year has two period ends: each source
    gives its newest period, when that is within 31 days of the company's newest (#2637)."""
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    benchmarks = benchmarks or ("revenue",)
    return _rows("customer_share", f"SELECT * FROM customer_share WHERE benchmark IN ({', '.join('?' * len(benchmarks))}) "
                                   "AND share IS NOT NULL "
                                   f"AND cik IN ({', '.join('?' * len(wanted))}) "
                                   "QUALIFY rank() OVER (PARTITION BY cik, source ORDER BY period_end DESC) = 1 "
                                   "AND period_end >= max(period_end) OVER (PARTITION BY cik) - INTERVAL 31 DAY "
                                   "ORDER BY cik, share DESC, source <> 'sec/filings', customer, "
                                   "accession DESC NULLS LAST, member", [*benchmarks, *wanted])


def confirmed_customer_shares(ciks: Iterable) -> dict[str, list[dict]]:
    """``{cik: customers}`` with a share of revenue that the annual report's own sentence and a second source, its XBRL tag
    or Compustat's row, give alike (#2928; :func:`rcdata.customer_shares.confirmed`). Each is ``{name, share, source, quote,
    accession, report_date}``. A company whose question ``company.customers`` has no answer is absent; one with an answer
    and no such customer has an empty list.

    The sources are compared here and not when the question is asked: Compustat's row of a year comes weeks after the
    filing."""
    from . import customer_shares as cs
    answers = {_cik(a["cik"]): a for a in sec_reads(ciks, "company.customers") if isinstance(a.get("answer"), dict)}
    if not answers:
        return {}
    vendor: dict[str, list[dict]] = {}
    for r in _rows("customer_share", f"SELECT * FROM customer_share WHERE cik IN ({', '.join('?' * len(answers))}) "
                                     "ORDER BY cik, period_end DESC, share DESC NULLS LAST, customer", sorted(answers)):
        vendor.setdefault(r["cik"], []).append(r)
    out = {}
    for cik, a in answers.items():
        got, year_end = a["answer"], cs.day(a.get("report_date"))
        rows = cs.confirmed(got.get("statements") or [], got.get("tags") or [],
                            cs.listed(vendor.get(cik, []), year_end, str(got.get("sic") or "")), year_end)
        out[cik] = [{**r, "accession": a.get("accession"), "report_date": year_end} for r in rows]
    return out


def peers(cik) -> list[dict]:
    """``peer_group`` rows of company ``cik``, nearest first (``rank``)."""
    return _rows("peer_group", "SELECT * FROM peer_group WHERE cik = ? ORDER BY rank", [_cik(cik)])


def revisions(cik=None, since=None) -> list[dict]:
    """``fundamental_revision`` rows (of ``cik``, or every company), Compustat snapshots from ``since`` on."""
    sql, params = "SELECT * FROM fundamental_revision WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(_cik(cik))
    if since is not None:
        sql += " AND new_as_of >= ?"
        params.append(_day(since))
    return _rows("fundamental_revision", sql + " ORDER BY new_as_of DESC, cik, datadate, item", params)


def source_differences(cik=None, unexplained: bool = False) -> list[dict]:
    """``source_difference`` rows (of ``cik``, or every company): Compustat's value or a feed's EPS beside the SEC's,
    with the ``reason`` of the gap; ``unexplained``: only the rows no reason explains."""
    sql, params = "SELECT * FROM source_difference WHERE true", []
    if cik is not None:
        sql += " AND cik = ?"
        params.append(_cik(cik))
    if unexplained:
        sql += " AND reason IS NULL"
    return _rows("source_difference", sql + " ORDER BY cik, period_end DESC, period_type, field, source", params,
                 missing_table_ok=True)       # a file built before version 11 has none


def price_source_diff(comparison: str | None = None) -> list[dict]:
    """``wrds_price_diff`` rows, newest report first: our closes and returns against WRDS's, per comparison.

    The second source of the prices field (Karar 32-B, avo 29 Oct 2026). One row per comparison and report day,
    with how many securities and sessions it covered and how many differed by more than the 1-bp rule.
    """
    sql, params = "SELECT * FROM wrds_price_diff WHERE true", []
    if comparison is not None:
        sql += " AND comparison = ?"
        params.append(str(comparison))
    return _rows("wrds_price_diff", sql + " ORDER BY as_of DESC, comparison", params, missing_table_ok=True)


def price_revisions(security_ids: Iterable[str] | None = None, start=None, end=None) -> list[dict]:
    """``price_revision`` rows: every stored bar a later run replaced, newest session first.

    The other half of the prices cross-check: not a second provider's answer but our own, before and after. A
    security with no revision has no row, which is the answer "nothing was revised" and not missing data.
    """
    sql, params = "SELECT * FROM price_revision WHERE true", []
    ids = _ids(security_ids) if security_ids is not None else []
    if security_ids is not None:
        if not ids:
            return []
        sql += f" AND security_id IN ({', '.join('?' * len(ids))})"
        params.extend(ids)
    sql = _bounded(sql, params, "session_date", start, end)
    return _rows("price_revision", sql + " ORDER BY session_date DESC, security_id", params,
                 missing_table_ok=True)


def _summary_filter(key_column: str | None, key_values, key_prefix) -> tuple[str, list]:
    """``(" WHERE ...", params)`` for a summary over part of a table, or ``("", [])`` for the whole of it."""
    values = [str(v) for v in (key_values or ())]
    if not key_column or (not values and not key_prefix):
        return "", []
    if values:
        return f" WHERE {key_column} IN ({', '.join('?' * len(values))})", list(values)
    return f" WHERE {key_column} LIKE ?", [f"{key_prefix}%"]


def table_summary(table: str, day_column: str | None = None, key_column: str | None = None,
                  sample: int = 0, key_values: Iterable[str] = (), key_prefix: str | None = None,
                  where: str | None = None) -> dict:
    """How much one serving table holds and how new it is: ``row_count``, ``key_count``, ``newest_day``, ``status``.

    ``sample`` asks for that many whole rows as well (``sample_rows``, newest first where the table has a day), so a
    screen can show what the data looks like without opening the serving file itself.

    The Settings / Data screen asks for a dataset's state without naming a ticker, and the by-key readers above
    cannot answer that. One query, here, where the store's SQL lives; ``table`` must be a table this module already
    knows (a ``KeyError`` otherwise, so a typo is never a query). No serving file yet is an empty summary, not an
    error, as everywhere else.
    """
    kind = KIND_OF_TABLE[table]
    dataset = DATASET_OF_TABLE[table]
    ops.read_log.bump(table)
    empty = {"table": table, "dataset": dataset, "row_count": 0, "key_count": 0, "newest_day": None,
             "status": dataset_status(dataset) if dataset else NEVER_CHECKED, "sample_rows": []}
    parts = ["count(*) AS row_count"]
    parts.append(f"count(DISTINCT {key_column}) AS key_count" if key_column else "0 AS key_count")
    parts.append(f"max({day_column}) AS newest_day" if day_column else "NULL AS newest_day")
    # The caller's own rows inside a table several of them share (``market_series``): counting the whole table
    # would let one caller's dead series read as fresh on another's current one.
    clause, where_params = _summary_filter(key_column, key_values, key_prefix)
    # A need whose rows are told apart by a column that is **not** the key column (``section`` of
    # ``filing_section``): the catalog owns the text, which is why it is a SQL fragment and never a caller's input.
    if where:
        clause = f"{clause} AND ({where})" if clause else f" WHERE {where}"
    where = clause

    def query(con):
        rows: list[dict] = []
        try:
            row = con.execute(f"SELECT {', '.join(parts)} FROM {table}{where}", where_params).fetchone()
            if sample > 0:
                order = f" ORDER BY {day_column} DESC" if day_column else ""
                cur = con.execute(f"SELECT * FROM {table}{where}{order} LIMIT ?", [*where_params, int(sample)])
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        except Exception as exc:  # noqa: BLE001 - duckdb's catalog error is not a public class here
            # A file built before this table was added to its kind: "no rows yet" is the truth, and the screen
            # summarises every table on every render, so raising here is a 500 (the review's m1). The same guard
            # ``_rows`` carries, and as narrow: the message must name this very table.
            if "does not exist" in str(exc) and table in str(exc):
                return None
            raise
        return row, rows

    try:
        answer = serving.read_live(kind, query)                # #1182
    except serving.ServingFileMissing:
        return empty
    if answer is None:                                         # the table is not in this file
        return empty
    row, rows = answer
    if row is None:
        return empty
    return {**empty, "row_count": int(row[0] or 0), "key_count": int(row[1] or 0), "newest_day": _day(row[2]),
            "sample_rows": rows}


def as_frame(rows: list[dict]):
    """The rows as a pandas DataFrame (the one helper; pandas is imported only here)."""
    import pandas as pd
    return pd.DataFrame(rows)


# ── The options data (G8): ``options.duckdb`` ─────────────────────────────────────────────────────────────────

DATASET_OF_TABLE.update({**{t: "uw/option_list" for t in ("option_eod", "option_strike", "option_expiry",
                                                          "option_daily", "option_print", "iv_daily")},
                         **{t: "uw/option_screener" for t in ("option_screener_daily", "er_options",
                                                              "option_far_print", "earnings_tape")},
                         "option_far_contract": "ibkr/far_contracts",
                         "option_expiry_liquidity": "alpaca/option_chain",
                         "option_quote": "alpaca/option_chain",
                         "spx_chain_expiry_strike": "thetadata/spx_chain",
                         "vix_chain_expiry_strike": "thetadata/vix_chain",
                         "option_flow_daily": "thetadata/option_trades",
                         "report_option_day": "thetadata/report_option_days",
                         "report_option_cover": "thetadata/report_option_days"})
KIND_OF_TABLE.update({t: "options" for t in ("option_eod", "option_strike", "option_expiry", "option_daily",
                                             "option_print", "iv_daily", "option_screener_daily", "er_options",
                                             "option_far_print", "earnings_tape", "option_far_contract",
                                             "option_expiry_liquidity", "option_quote", "spx_chain_expiry_strike",
                                             "vix_chain_expiry_strike", "option_flow_daily", "report_option_day",
                                             "report_option_cover")})
# Rows a table shares between datasets: the earnings set (``set_name`` earnings) is uw/option_screener's, the IBKR
# year of ``iv_daily`` (``source`` ibkr) is ibkr/iv_history's, a row the ThetaData chain derived (``source`` thetadata,
# #2017/#2019) is thetadata/option_chain's. Their ``status`` is that dataset's newest check; the last match wins.
# The ThetaData entry holds for the derived tables only: ``iv_daily`` also has thetadata/iv_history's thetadata rows.
_DERIVED = ("option_eod", "option_strike", "option_expiry", "option_daily", "er_options")
_SHARED_STATUS = (("set_name", "earnings", "uw/option_screener", None), ("source", "ibkr", "ibkr/iv_history", None),
                  ("source", "thetadata", "thetadata/option_chain", _DERIVED),
                  ("source", "thetadata", "thetadata/option_trades", ("option_print",)))


def _ticker_list(tickers: Iterable[str] | str) -> list[str]:
    if isinstance(tickers, str):
        tickers = [tickers]
    return sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})


def _option_rows(table: str, sql: str, params: list) -> list[dict]:
    rows = _rows(table, sql, params)
    for column, value, dataset, only in _SHARED_STATUS:
        if (only is None or table in only) and any(r.get(column) == value for r in rows):
            status = dataset_status(dataset)
            for r in rows:
                if r.get(column) == value:
                    r["status"] = status
    return rows


def _session_clause(table: str, session_date, ticker_param: str) -> tuple[str, list]:
    """``session_date = ?`` for a given day, else the newest session the table holds for the ticker."""
    if session_date is not None:
        return "session_date = ?", [_day(session_date)]
    return f"session_date = (SELECT max(session_date) FROM {table} WHERE ticker = ?)", [ticker_param]


def option_chain(ticker: str, session_date=None) -> list[dict]:
    """``option_eod``: every contract of one list name (SPX or the option watch list), or of an earnings-set name on its
    evening (avo's F2), at one session's close, the newest served when ``session_date`` is None (the file serves the last 30), by expiry, strike and type."""
    t = str(ticker).strip().upper()
    where, params = _session_clause("option_eod", session_date, t)
    return _option_rows("option_eod", f"SELECT * FROM option_eod WHERE ticker = ? AND {where} "
                                      "ORDER BY expiry, strike, option_type", [t, *params])


def option_quotes(ticker: str, session_date=None) -> list[dict]:
    """``option_quote`` (options 6, #2001): every contract of one served name from the nightly Alpaca chain at one
    session's close, the newest served for that ticker when ``session_date`` is None (the file serves the last 30),
    by expiry, strike and type. A file built before options 6 has no such table: that reads as no rows, not an error."""
    t = str(ticker).strip().upper()
    where, params = _session_clause("option_quote", session_date, t)
    return _rows("option_quote", f"SELECT * FROM option_quote WHERE ticker = ? AND {where} "
                                 "ORDER BY expiry, strike, option_type", [t, *params], missing_table_ok=True)


def straddles_before(report_days: Mapping[str, date], reach_days: int) -> list[dict]:
    """The at-the-money call and put mid of every expiry on each name's newest ``option_quote`` session strictly before its
    day in ``report_days``, at most ``reach_days`` calendar days back (#2822), by ticker and expiry. The fields, the mid and
    the strike (nearest the spot with both mids) are ``option_expiry_liquidity``'s, which serves the last 5 sessions only;
    this table serves 30. A name with no such session has no row; an expiry with no strike of two mids has a NULL one."""
    days = [(str(t).strip().upper(), _day(d)) for t, d in report_days.items()]
    if not days:
        return []
    usable = "bid > 0 AND ask >= bid"
    return _rows("option_quote", f"""
        WITH report(ticker, day) AS (VALUES {', '.join(['(?, CAST(? AS DATE))'] * len(days))}),
        evening AS (SELECT q.ticker, max(q.session_date) AS session_date FROM option_quote q JOIN report r ON r.ticker = q.ticker
                    WHERE q.session_date < r.day AND q.session_date >= r.day - CAST(? AS INTEGER) GROUP BY q.ticker),
        pair AS (SELECT q.ticker, q.session_date, q.expiry, q.strike, max(q.spot) AS spot,
                        max((bid + ask) / 2) FILTER (WHERE option_type = 'call' AND {usable}) AS call_mid,
                        max((bid + ask) / 2) FILTER (WHERE option_type = 'put' AND {usable}) AS put_mid
                 FROM option_quote q JOIN evening e ON e.ticker = q.ticker AND e.session_date = q.session_date
                 GROUP BY q.ticker, q.session_date, q.expiry, q.strike)
        SELECT ticker, session_date, expiry, spot, strike AS atm_strike, call_mid AS atm_call_mid, put_mid AS atm_put_mid
        FROM pair QUALIFY row_number() OVER (PARTITION BY ticker, expiry
            ORDER BY (call_mid IS NULL OR put_mid IS NULL), abs(strike - spot), strike) = 1
        ORDER BY ticker, expiry""", [v for pair in days for v in pair] + [int(reach_days)], missing_table_ok=True)


def option_quote_tickers(min_usable: int = 0, min_dte: int = 1, max_dte: int = 365,
                         max_rel_spread: float = 0.5) -> list[str]:
    """Tickers that hold an ``option_quote`` row on the table's newest session, sorted.
    A file built before options 6 has no such table: that reads as no tickers, not an error.

    With ``min_usable`` > 0, only the tickers with at least one expiry (``min_dte``-``max_dte`` days out) that holds
    that many quotes a fit could use: two-sided, within the spread cap, out of the money by the spot, stamped on the
    session's day up to the end of the cutoff second. It mirrors ``module_oipd``'s ``fit_inputs`` and
    ``filter_session_quotes`` in SQL (out of the money by the spot, not the forward), so the board can grey a name
    with no fittable expiry in its picker without fitting every name (avo, 10 Dec 2026: "onlari greyout göster. Ama
    yine de seçilebilirler"; on the 9 Dec session it named the 37 of 141 reporting names that fitted, none wrongly)."""
    newest = "session_date = (SELECT max(session_date) FROM option_quote)"
    if min_usable <= 0:
        sql, params = f"SELECT DISTINCT ticker FROM option_quote WHERE {newest} ORDER BY ticker", []
    else:
        sql = ("SELECT DISTINCT ticker FROM (SELECT ticker, expiry FROM option_quote "
               f"WHERE {newest} AND expiry - session_date BETWEEN ? AND ? "
               "AND strike > 0 AND bid > 0 AND ask >= bid AND (ask - bid) / ((ask + bid) / 2) <= ? "
               "AND (option_type = 'call') = (strike >= spot) "
               "AND CAST(TRY_CAST(quote_at AS TIMESTAMPTZ) AT TIME ZONE 'America/New_York' AS DATE) = session_date "
               "AND TRY_CAST(quote_at AS TIMESTAMPTZ) < TRY_CAST(quote_cutoff AS TIMESTAMPTZ) + INTERVAL 1 SECOND "
               "GROUP BY ticker, expiry HAVING count(*) >= ?) ORDER BY ticker")
        params = [int(min_dte), int(max_dte), float(max_rel_spread), int(min_usable)]
    rows = _rows("option_quote", sql, params, missing_table_ok=True)
    return [r["ticker"] for r in rows if r.get("ticker")]


def option_coverage(tickers: Iterable[str] | str) -> dict[str, dict]:
    """How far back and how far forward the stored option data of each name reaches, in one read for the whole set
    (plan v6 step 16): ``{ticker: {first, last, iv_to, iv_source}}``, ``first`` / ``last`` being that ticker's own
    first and last ``option_quote`` session and ``iv_to`` its last ``iv_daily`` session with that row's ``source``.
    A ticker with nothing stored has no entry; a file built before ``option_quote`` existed reads as no rows."""
    names = _ticker_list(tickers)
    if not names:
        return {}
    marks = ", ".join("?" * len(names))
    out: dict[str, dict] = {}
    for r in _rows("option_quote", "SELECT ticker, min(session_date) AS first, max(session_date) AS last "
                                   f"FROM option_quote WHERE ticker IN ({marks}) GROUP BY ticker",
                   names, missing_table_ok=True):
        out[r["ticker"]] = {"first": r["first"], "last": r["last"]}
    for r in _rows("iv_daily", "SELECT ticker, max(session_date) AS iv_to, arg_max(source, session_date::VARCHAR || source) AS iv_source "
                               f"FROM iv_daily WHERE ticker IN ({marks}) GROUP BY ticker",
                   names, missing_table_ok=True):
        out.setdefault(r["ticker"], {}).update(iv_to=r["iv_to"], iv_source=r["iv_source"])
    return out


def option_strikes(ticker: str, session_date, set_name: str = "list") -> list[dict]:
    """``option_strike``: spot and greek exposure by strike of one name and session, in the set ``list`` (SPX and the
    option watch list) or ``earnings`` (the evening before a report), by strike."""
    t = str(ticker).strip().upper()
    return _option_rows("option_strike", "SELECT * FROM option_strike WHERE ticker = ? AND session_date = ? "
                                         "AND set_name = ? ORDER BY strike", [t, _day(session_date), set_name])


def option_expiries(ticker: str, session_date, set_name: str = "list") -> list[dict]:
    """``option_expiry``: contracts, open interest, volume, greek exposure, flow and term structure by expiry."""
    t = str(ticker).strip().upper()
    return _option_rows("option_expiry", "SELECT * FROM option_expiry WHERE ticker = ? AND session_date = ? "
                                         "AND set_name = ? ORDER BY expiry", [t, _day(session_date), set_name])


def option_daily(tickers: Iterable[str] | str, start=None, end=None) -> list[dict]:
    """``option_daily``: the GEX levels, the day's option volume and premium and IV rank of list names, by ticker and
    session, ``start <= session_date <= end`` (either bound optional)."""
    names = _ticker_list(tickers)
    if not names:
        return []
    sql = f"SELECT * FROM option_daily WHERE ticker IN ({', '.join('?' * len(names))})"
    params: list = list(names)
    if start is not None:
        sql += " AND session_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND session_date <= ?"
        params.append(_day(end))
    return _option_rows("option_daily", sql + " ORDER BY ticker, session_date", params)


def option_prints(ticker: str, session_date, set_name: str | None = None) -> list[dict]:
    """``option_print``: the last 50 prints of one name and session, newest first, with ``side`` (ask, bid, mid or
    NULL) and ``package``; of either set when ``set_name`` is None. ``set_name="big"``: the session's 50 largest by
    premium instead (ThetaData's sessions only)."""
    t = str(ticker).strip().upper()
    sql = "SELECT * FROM option_print WHERE ticker = ? AND session_date = ?"
    params: list = [t, _day(session_date)]
    if set_name is not None:
        sql += " AND set_name = ?"
        params.append(set_name)
    else:
        sql += " AND set_name <> 'big'"
    return _option_rows("option_print", sql + " ORDER BY executed_at DESC, print_id", params)


def option_flow(tickers: Iterable[str] | str, start=None, end=None) -> list[dict]:
    """``option_flow_daily`` (options 10, #2018): the day's option volume and premium of each name by side, by ticker
    and session. A file built before options 10 has no such table: that reads as no rows, not an error."""
    names = _ticker_list(tickers)
    if not names:
        return []
    sql = f"SELECT * FROM option_flow_daily WHERE ticker IN ({', '.join('?' * len(names))})"
    params: list = list(names)
    if start is not None:
        sql += " AND session_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND session_date <= ?"
        params.append(_day(end))
    return _rows("option_flow_daily", sql + " ORDER BY ticker, session_date", params, missing_table_ok=True)


def report_option_days(security_ids: Iterable[str] | str, start=None, end=None) -> list[dict]:
    """The option days before the past earnings reports of ``security_ids`` whose report day lies in ``start`` to ``end``
    (options 11, #2963), one row per report and asked session, by security, report day and session. ``read`` false: the
    session was not read, ``reason`` says why. ``read`` true: ``short_*`` and ``leaps_*`` are the bullish (``up``) and
    bearish (``down``) dollars of the big trades, with packages and without (``s_``); NULL when none was made. A file
    built before options 11 has no such table: that reads as no rows, not an error."""
    ids = [str(i).strip() for i in ([security_ids] if isinstance(security_ids, str) else security_ids)]
    if not ids:
        return []
    of_ids = f"security_id IN ({', '.join('?' * len(ids))})"
    where, params = of_ids, list(ids)
    for bound, op in ((start, ">="), (end, "<=")):
        if bound is not None:
            where += f" AND report_day {op} ?"
            params.append(_day(bound))
    sides = ", ".join(f"{g}.{c} AS {name}_{c}" for g, name in (("s", "short"), ("l", "leaps"))
                      for c in ("up", "down", "s_up", "s_down"))
    # Both tables are cut to the asked securities before they meet, and the joins hold equalities only: a bare
    # ``AND c.read`` in them made DuckDB compare every row of one table with every row of the other (85 s a panel).
    joins = " ".join(f"LEFT JOIN d {g} ON {g}.grp = '{name}' AND {g}.security_id = c.security_id AND {g}.report_day = "
                     f"c.report_day AND {g}.session_date = CASE WHEN c.read THEN c.session_date END"
                     for g, name in (("s", "short"), ("l", "leaps")))
    sql = (f"WITH c AS MATERIALIZED (SELECT * FROM report_option_cover WHERE {where}), "
           f"d AS MATERIALIZED (SELECT * FROM report_option_day WHERE {of_ids}) "
           f"SELECT c.*, {sides} FROM c {joins} ORDER BY c.security_id, c.report_day, c.session_date")
    return _rows("report_option_cover", sql, params + ids, missing_table_ok=True)


def iv_history(tickers: Iterable[str] | str, start=None, end=None, days: int | None = 30,
               source: str | None = None) -> list[dict]:
    """``iv_daily``: implied volatility of ``tickers`` at the tenor ``days`` (every tenor when None), by ticker,
    session and source. ``observed`` tells the day UW's daily run saw (``uw``) from IBKR's backfilled year (``ibkr``,
    30 days only); a board showing a past day's IV reads ``observed`` before calling it that day's."""
    names = _ticker_list(tickers)
    if not names:
        return []
    sql = f"SELECT * FROM iv_daily WHERE ticker IN ({', '.join('?' * len(names))})"
    params: list = list(names)
    for clause, value in (("days = ?", days), ("source = ?", source), ("session_date >= ?", _day(start)),
                          ("session_date <= ?", _day(end))):
        if value is not None:
            sql += f" AND {clause}"
            params.append(value)
    return _option_rows("iv_daily", sql + " ORDER BY ticker, session_date, source, days", params)


def option_screener(session_date=None, passing_only: bool = False) -> list[dict]:
    """``option_screener_daily``: every name reporting in the 28 days after the session, with its screener row and
    whether it passes the Earnings Radar gates, by ticker; the newest session when ``session_date`` is None."""
    if session_date is None:
        where, params = "session_date = (SELECT max(session_date) FROM option_screener_daily)", []
    else:
        where, params = "session_date = ?", [_day(session_date)]
    if passing_only:
        where += " AND passes_gates"
    return _option_rows("option_screener_daily",
                        f"SELECT * FROM option_screener_daily WHERE {where} ORDER BY ticker", params)


# #746 step 6: ``option_far_contract`` holds UW's sessions (source ``uw``) and IBKR's (``ibkr``); each row's status is
# its own source's dataset's newest check, not only the table's builder's.
_FAR_DATASET_OF_SOURCE = {"uw": "uw/far_contracts", "ibkr": "ibkr/far_contracts",
                          "thetadata": "thetadata/far_contracts"}


def _far_status(rows: list[dict]) -> list[dict]:
    seen: dict[str, str] = {}
    for r in rows:
        ds = _FAR_DATASET_OF_SOURCE.get(str(r.get("source") or ""))
        if ds is not None:
            r["status"] = seen[ds] if ds in seen else seen.setdefault(ds, dataset_status(ds))
    return rows


def far_contracts(session_date=None, *, start=None, end=None, tickers: Iterable[str] | None = None) -> list[dict]:
    """``option_far_contract`` (#746): the market's far-dated contracts (183 days or more, $50k premium or more), one
    row per contract and session, with the next session's open interest and ``opened_share`` once ``oi_status`` is
    ``matched``. One session (the newest when nothing is given), or ``start <= session_date <= end``; by session,
    ticker and option symbol."""
    sql, params = "SELECT * FROM option_far_contract WHERE true", []
    if session_date is not None:
        sql += " AND session_date = ?"
        params.append(_day(session_date))
    elif start is None and end is None:
        sql += " AND session_date = (SELECT max(session_date) FROM option_far_contract)"
    if start is not None:
        sql += " AND session_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND session_date <= ?"
        params.append(_day(end))
    if tickers is not None:
        names = _ticker_list(tickers)
        if not names:
            return []
        sql += f" AND ticker IN ({', '.join('?' * len(names))})"
        params += names
    # A live file built before options 3 has no such table: "no rows yet", not a 500.
    return _far_status(_rows("option_far_contract", sql + " ORDER BY session_date, ticker, option_symbol", params,
                             missing_table_ok=True))


def far_opened(sessions: int) -> list[dict]:
    """Per ticker, the far contracts opened over the newest ``sessions`` matched evening sessions of
    ``option_far_contract``: ``net`` (calls minus puts), ``gross`` (every change by size), ``largest`` (the one contract
    that changed most, by size), the name's own ``sessions``, and the window's ``first``, ``last`` and ``days``.

    A row whose open interest moved by more than its volume is no opening and is left out. #61, the Long-term list."""
    return _rows("option_far_contract",
                 "WITH good AS (SELECT * FROM option_far_contract WHERE oi_status = 'matched' "
                 "AND source IN ('ibkr', 'thetadata') AND abs(oi_change) <= volume), "
                 "span AS (SELECT DISTINCT session_date FROM good ORDER BY session_date DESC LIMIT ?), "
                 "one AS (SELECT ticker, option_symbol, "
                 "sum(CASE WHEN option_type = 'call' THEN oi_change ELSE -oi_change END) AS net, "
                 "sum(abs(oi_change)) AS gross FROM good JOIN span USING (session_date) GROUP BY ticker, option_symbol), "
                 "seen AS (SELECT ticker, count(DISTINCT session_date) AS sessions "
                 "FROM good JOIN span USING (session_date) GROUP BY ticker) "
                 "SELECT ticker, sum(net) AS net, sum(gross) AS gross, max(gross) AS largest, any_value(sessions) AS sessions, "
                 "(SELECT min(session_date) FROM span) AS first, (SELECT max(session_date) FROM span) AS last, "
                 "(SELECT count(*) FROM span) AS days "
                 "FROM one JOIN seen USING (ticker) GROUP BY ticker ORDER BY ticker",
                 [int(sessions)], missing_table_ok=True)


def far_prints(session_date=None, *, start=None, end=None, tickers: Iterable[str] | None = None,
               min_premium: float | None = None) -> list[dict]:
    """``option_far_print``: the market's prints of far-dated contracts (183 days or more, $50k premium or more), one
    row per print, built by ``uw/option_screener`` and read by nothing until now (#1423 scan of 26 Nov 2026; avo
    2 Dec 2026, "Hepsi kalsin, ve panolarda nasil gosterilecekleri arastirilsin"). One session (the newest when
    nothing is given), or ``start <= session_date <= end``; ``min_premium`` keeps the larger ones. By session,
    premium (largest first) and print id. The source is UW: it stops when UW ends."""
    sql, params = "SELECT * FROM option_far_print WHERE true", []
    if session_date is not None:
        sql += " AND session_date = ?"
        params.append(_day(session_date))
    elif start is None and end is None:
        sql += " AND session_date = (SELECT max(session_date) FROM option_far_print)"
    if start is not None:
        sql += " AND session_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND session_date <= ?"
        params.append(_day(end))
    if tickers is not None:
        names = _ticker_list(tickers)
        if not names:
            return []
        sql += f" AND ticker IN ({', '.join('?' * len(names))})"
        params += names
    if min_premium is not None:
        sql += " AND premium >= ?"
        params.append(float(min_premium))
    return _option_rows("option_far_print", sql + " ORDER BY session_date, premium DESC, print_id", params)


def far_contract_sessions() -> list[dict]:
    """Per session of ``option_far_contract``: the contracts swept and how many have each ``oi_status``, newest
    first; what a board says while it is collecting."""
    return _far_status(_rows("option_far_contract",
                 "SELECT session_date, max(source) AS source, count(*) AS contracts, count(DISTINCT ticker) AS tickers, "
                 "count(*) FILTER (WHERE oi_status = 'matched') AS matched, "
                 "count(*) FILTER (WHERE oi_status = 'pending') AS pending, "
                 "count(*) FILTER (WHERE oi_status = 'stale') AS stale, "
                 "count(*) FILTER (WHERE oi_status = 'missing') AS missing, "
                 # #3063: of the stale and the missing, those whose own day has no open interest: no late read
                 "count(*) FILTER (WHERE oi_status IN ('stale', 'missing') AND open_interest IS NULL) AS no_own, "
                 # #2910: how many have a value, for ``app/column_fill.py``
                 "count(premium) AS with_premium, count(volume) AS with_volume, count(open_interest) AS with_open_interest, "
                 "count(opened_share) AS with_opened_share, "
                 # #746 step 6: only the evening sources' sessions count toward the 20 (UW's are another source);
                 # ThetaData's since the move (avo 10 Dec 2026), under the same name
                 "count(*) FILTER (WHERE oi_status = 'matched' AND source IN ('ibkr', 'thetadata')) AS ibkr_matched "
                 "FROM option_far_contract GROUP BY session_date ORDER BY session_date DESC", [], missing_table_ok=True))


def earnings_options(start=None, end=None, tickers: Iterable[str] | None = None) -> list[dict]:
    """``er_options``: the earnings set, one row per name and the evening it was fetched (``session_date``), with
    the ``report_date`` it was fetched for, by session and ticker."""
    sql, params = "SELECT * FROM er_options WHERE true", []
    if tickers is not None:
        names = _ticker_list(tickers)
        if not names:
            return []
        sql += f" AND ticker IN ({', '.join('?' * len(names))})"
        params += names
    if start is not None:
        sql += " AND session_date >= ?"
        params.append(_day(start))
    if end is not None:
        sql += " AND session_date <= ?"
        params.append(_day(end))
    return _option_rows("er_options", sql + " ORDER BY session_date, ticker", params)


def expiry_liquidity(tickers: Iterable[str] | None = None) -> list[dict]:
    """``option_expiry_liquidity``: the newest session's per-expiry call and put volume, open interest, premium and
    at-the-money mids of the nightly Alpaca chain (options 4), by ticker and expiry; only ``tickers`` when given."""
    sql = ("SELECT * FROM option_expiry_liquidity "
           "WHERE session_date = (SELECT max(session_date) FROM option_expiry_liquidity)")
    params: list = []
    if tickers is not None:
        names = _ticker_list(tickers)
        if not names:
            return []
        sql += f" AND ticker IN ({', '.join('?' * len(names))})"
        params += names
    return _option_rows("option_expiry_liquidity", sql + " ORDER BY ticker, expiry", params)


def spx_chain_expiry_strike(session_date, min_dte: int = 0, max_dte: int = 3_650, *, days: bool = False) -> list[dict]:
    """``spx_chain_expiry_strike`` (options 5): the evening SPX and SPXW chain from IBKR by expiry and strike for one
    session, ``min_dte <= dte <= max_dte``. ``dte`` counts NYSE sessions (the measure of UW's spot exposures);
    ``days=True`` filters on ``dte_days``, calendar days (the measure of UW's greek exposure and the board's bands).
    A file built before options 5 has no such table: that reads as no rows, not an error."""
    col = "dte_days" if days else "dte"
    sql = (f"SELECT * FROM spx_chain_expiry_strike WHERE session_date = ? AND {col} BETWEEN ? AND ? "
           "ORDER BY expiry, strike")
    return _rows("spx_chain_expiry_strike", sql, [_day(session_date), int(min_dte), int(max_dte)],
                 missing_table_ok=True)


def vix_chain_expiry_strike(session_date, min_dte_days: int = 0, max_dte_days: int = 3_650) -> list[dict]:
    """``vix_chain_expiry_strike`` (options 8): the evening VIX and VIXW chain (``thetadata_vix_chain.py``) by
    expiry and strike for one session, ``min_dte_days <= dte_days <= max_dte_days`` calendar days to expiry. Both
    option classes are summed in one row per session, expiry and strike; the greeks are ThetaData's on the VIX
    spot, which the board labels indicative (a VIX option prices off its own future). A file built before options 8
    has no such table: that reads as no rows, not an error."""
    sql = ("SELECT * FROM vix_chain_expiry_strike WHERE session_date = ? AND dte_days BETWEEN ? AND ? "
           "ORDER BY expiry, strike")
    return _rows("vix_chain_expiry_strike", sql, [_day(session_date), int(min_dte_days), int(max_dte_days)],
                 missing_table_ok=True)


def vix_sessions(limit: int | None = None) -> list[date]:
    """The sessions ``vix_chain_expiry_strike`` holds, newest first; ``limit`` takes only the newest that many
    (``vix_sessions(2)`` is the latest session and its prior one). A file built before options 8 has no such
    table: that reads as no sessions, not an error."""
    sql = "SELECT DISTINCT session_date FROM vix_chain_expiry_strike ORDER BY session_date DESC"
    params: list = []
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = _rows("vix_chain_expiry_strike", sql, params, missing_table_ok=True)
    return [r["session_date"] if isinstance(r["session_date"], date)
            else date.fromisoformat(str(r["session_date"])) for r in rows]


def vix_front_history(start) -> list[dict]:
    """One row per session from ``start`` on for the front MONTHLY expiry of ``vix_chain_expiry_strike``: the
    smallest standard (monthly) expiry strictly after ``session_date``, with that expiry's summed call and put open
    interest (``call_oi``, ``put_oi``) and the session's VIX spot (``spot``, the index close). Ordered oldest first.

    Monthly, not the nearest weekly: the table sums VIX and VIXW, and the nearest expiry is a weekly whose open
    interest restarts at every weekly roll, so a "front-month" line drawn from it saw-tooths every week.
    A standard VIX expiry is the Wednesday 30 days before the third Friday of the next month; when that Friday or
    Wednesday is a holiday the expiry moves one business day earlier, which this test meets as ``expiry + 31`` days
    being the third Friday (a Tuesday expiry). shortcut: a holiday-moved WEEKLY Tuesday whose +31 days lands on a
    third Friday would also pass; none is known in the data, upgrade to the exchange's expiry list if one appears.
    A session with no unexpired monthly expiry has no row. A file built before options 8 has no such table: that
    reads as no rows, not an error."""
    third_friday = ("(dayofweek(expiry + INTERVAL {d} DAY) = 5 "
                    "AND day(expiry + INTERVAL {d} DAY) BETWEEN 15 AND 21)")
    monthly = f"({third_friday.format(d=30)} OR {third_friday.format(d=31)})"
    sql = ("WITH front AS ("
           "SELECT session_date, min(expiry) AS expiry FROM vix_chain_expiry_strike "
           f"WHERE session_date >= ? AND expiry > session_date AND {monthly} GROUP BY session_date) "
           "SELECT t.session_date AS session_date, f.expiry AS expiry, "
           "sum(t.call_oi) AS call_oi, sum(t.put_oi) AS put_oi, max(t.spot) AS spot "
           "FROM vix_chain_expiry_strike t "
           "JOIN front f ON t.session_date = f.session_date AND t.expiry = f.expiry "
           "GROUP BY t.session_date, f.expiry ORDER BY t.session_date")
    return _rows("vix_chain_expiry_strike", sql, [_day(start)], missing_table_ok=True)


def earnings_tape(tickers: Iterable[str] | None = None, *, session_date=None) -> list[dict]:
    """``earnings_tape``: one row per report of the ``/earnings/{ticker}`` answer, as the earnings set's evening
    fetch stored it (#644).

    The whole tape of a name — the completed prints with their EPS, the straddle and the move columns, and the
    upcoming event — so the Earnings Radar board reads its history instead of asking ``/earnings/{t}`` per name.
    ``session_date`` picks one evening; without it every stored session comes back and the caller takes the newest
    it wants (a name is only in the set on the two evenings before its report, so the newest session differs per
    name and a single ``max(session_date)`` over the table would drop most names).

    By ticker, then **report date descending**: the order UW's own answer has, which the board's readers rely on
    (``rows[0]`` is the upcoming event, and the edge and straddle medians take the newest completed prints).
    """
    sql, params = "SELECT * FROM earnings_tape WHERE true", []
    if tickers is not None:
        names = _ticker_list(tickers)
        if not names:
            return []
        sql += f" AND ticker IN ({', '.join('?' * len(names))})"
        params += names
    if session_date is not None:
        sql += " AND session_date = ?"
        params.append(_day(session_date))
    return _option_rows("earnings_tape", sql + " ORDER BY ticker, report_date DESC", params)


# ── Insider %, reported from Form 4 (#646 PR 4) ──────────────────────────────────────────────────────────────
# What the 13F board's Insider % column reads once Yahoo's ``heldPercentInsiders`` goes with the old store. The
# rule was settled over four cross-reviews (Grok and Claude, 11 Nov 2026; ``claude-coordinator``
# ``reviews/2026-11-11_2215_insider-pct-key-divisor-xreview-round4.md``), and what it mostly says is "do not
# print a number you cannot stand behind":
#
# - Form 4 reports a holding only when it is traded, so this is the **last reported** share of the company, not
#   today's. Its date and its coverage travel with it.
# - Officers and directors count whatever their ten-percent flag says, so a founder's stake counts and an index
#   fund's does not (the fund is in the board's 13F total already).
# - One position per owner per **security key**, and the key has to keep apart what the title keeps apart:
#   class, series, voting and a tracking stock's business name. Collapsing them was the blocker of two rounds.
# - A class is divided by **its own** shares outstanding, never by another class's and never by the issuer's
#   total. If any kept class has no figure of its own, the ticker has no number at all.

#: A security the column is not about. Checked before the common test, so ``Class A Preferred Stock`` never
#: reaches the key and cannot replace ``Class A Common Stock`` (round 2's blocker).
_NOT_COMMON = re.compile(r"\b(preferred|warrant|option|note|notes|debenture|bond|phantom|restricted\s+stock\s+unit"
                         r"|rsu|deferred\s+stock\s+unit|dsu|stock\s+appreciation)\b", re.I)
#: Common equity, in the spellings this corpus actually uses: 6,283 distinct titles on 11 Nov 2026, of which the
#: common ones are ``Common Stock``, ``Class A Common Stock``, ``Common Shares``, ``Ordinary Shares``, ``Common``,
#: ``Capital Stock``, and the voting-share forms of the Canadian issuers.
_COMMON = re.compile(r"\b(common|ordinary|capital|registered)\b"
                     r"|\b(subordinate|multiple|limited)\s+voting\s+shares?\b"
                     r"|\bclass\s+[a-z0-9]\b.*\bshares?\b", re.I)
#: A depositary receipt. Kept apart from plain common on purpose: ``shares_class`` holds an ADR issuer's count
#: **in ordinary shares, not in ADSs** (``rcdata/build/prices/serving.py:20-22``), so dividing an ADS holding by
#: it is wrong by the depositary ratio. It gets its own key and matches only an ADR shares row.
_DEPOSITARY = re.compile(r"\b(american\s+depositary|depositary\s+(share|receipt|unit))", re.I)
#: The voting form, when the title says one. ``nonvoting`` and the Canadian ``subordinate`` / ``multiple``
#: voting shares are different securities from plain common and from each other (one vote against ten), so the
#: voting form is part of the key rather than a word the business name swallows.
_VOTING = ((re.compile(r"\bnon[-\s]?voting\b", re.I), "nonvoting"),
           (re.compile(r"\bsubordinate[d]?\s+voting\b", re.I), "subordinate"),
           (re.compile(r"\bmultiple\s+voting\b", re.I), "multiple"),
           (re.compile(r"\blimited\s+voting\b", re.I), "limited"))
#: ``Class A``, ``Class A-1``, ``Class 1``. The letter or number is the key's class; ``A-1`` stays apart from ``A``.
_CLASS = re.compile(r"\bclass\s+([a-z](?:-\d+)?|\d+)\b", re.I)
#: ``Series A``, ``Series 1``. A series marker is not always a letter in this corpus (``Series 1 Common Stock``).
_SERIES = re.compile(r"\bseries\s+([a-z](?:-\d+)?|\d+)\b", re.I)
#: Words that say what kind of security it is, and the par-value tail. What is left over is the key's fourth
#: part, and its job is to **detect** rather than to classify: measured over the whole corpus (6,283 titles,
#: 11 Nov 2026) a leftover is as often the issuer's own name (``Disney Common Stock``, ``First BanCorp Common
#: Stock``) as a tracking stock (``Series C Liberty SiriusXM Common Stock``), and no rule here can tell them
#: apart. So one issuer whose titles leave different remainders under one (class, series, voting) is
#: **ambiguous** and gets no number at all, instead of a merge that double counts or a split that deletes.
_BOILERPLATE = re.compile(r"\b(class|series|common|ordinary|capital|stock|shares?|units?|voting|subordinate"
                          r"|subordinated|multiple|limited|non|par|value|per|share|new|the|of|and|a"
                          r"|no|without|stated|registered|nonvoting|non-voting"
                          r"|american|depositary|receipts?)\b|[$%,.]|\d+(\.\d+)?", re.I)


def _ads(business: str) -> bool:
    """A depositary key: ``security_key`` writes ``ads`` plus the title's leftover words, so ``ads`` alone or first."""
    return business == "ads" or business.startswith("ads ")


def security_key(title: str) -> tuple[str, str, str, str] | None:
    """``(class, series, voting, business)`` for a Form 4 ``security_title`` that is common equity, else None.

    None means "not the security this column is about" - a preferred, a warrant, an option, a note, a phantom or
    restricted unit. Those are counted in the coverage line, never summed and never keyed, because a
    ``Class A Preferred Stock`` keyed as ``class a`` replaced a real ``Class A Common Stock`` balance in an
    earlier draft of this rule.

    Every part of the key is a lower-cased token or empty. ``voting`` is ``nonvoting`` or empty; ``business`` is
    whatever distinctive words are left once the kind words and the par value are gone, which is how a tracking
    stock stays apart from the plain class of the same letter.
    """
    text = " ".join(str(title or "").split())
    if not text or _NOT_COMMON.search(text):
        return None
    depositary = bool(_DEPOSITARY.search(text))
    if not depositary and not _COMMON.search(text):
        return None
    klass = _CLASS.search(text)
    series = _SERIES.search(text)
    business = " ".join(sorted(w for w in _BOILERPLATE.sub(" ", text.lower()).split() if len(w) > 1))
    if depositary:
        business = ("ads " + business).strip()
    voting = next((name for pattern, name in _VOTING if pattern.search(text)), "")
    return (klass.group(1).lower() if klass else "",
            series.group(1).lower() if series else "",
            voting, business)


#: ``class_member`` as the SEC covers tag it, to the key's class letter. ``CommonStockMember`` and a NULL tag are
#: the issuer's single unlabelled figure: usable only when the issuer has one kept class (see ``insider_reported``).
_CLASS_MEMBER = re.compile(r"CommonClass([A-Z])Member", re.I)
_MEMBER_NONVOTING = re.compile(r"Non[-]?voting", re.I)
_MEMBER_ADR = re.compile(r"AdrMember", re.I)
#: Rows older than this are a filing error, not a holding: the corpus runs from year 12 to 2047.
_FORM4_FROM = date(1990, 1, 1)
#: A position whose newest filing is older than this is stale and is left out of the sum (D2 of 10 Nov 2026, put
#: into the reader by decision D, avo 16 Nov 2026 "Hepsine evet"). 82.6% of the reported shares were older on
#: 11 Nov 2026, so the cut shrinks the number a lot: ``stale_share`` says how much it left out, and the column stays
#: off the board until the fresh-only comparison is shown to avo.
_STALE_DAYS = 730


def _member_key(member: str | None) -> str | None:
    """The key's class letter a ``class_member`` tag divides, ``""`` for the issuer's unlabelled figure, or None
    for a tag this rule does not match (a preferred class, an unknown member)."""
    if member is None or not str(member).strip():
        return ""
    text = str(member)
    if _MEMBER_ADR.search(text):
        return "ads"
    if _MEMBER_NONVOTING.search(text):
        return "nonvoting"
    got = _CLASS_MEMBER.search(text)
    if got:
        return got.group(1).lower()
    return "" if "CommonStockMember" in text else None


def insider_reported(tickers: Iterable[str], as_of=None) -> dict[str, dict]:
    """``{ticker: row}``: the share of each company its officers and directors **last reported** holding.

    One row per ticker that has a number, plus one for every ticker that has none and why. The fields:

    - ``pct``: the summed, split-adjusted shares of the positions filed inside ``_STALE_DAYS`` over the matched
      shares outstanding, times 100, or None.
    - ``owners`` / ``owners_recent``: officers and directors found, and how many filed inside two years (only those
      are summed).
    - ``newest_filed``: the newest filing the sum rests on.
    - ``stale_share``: the fraction of the reported shares left out as older than two years. Over 0.5 the number is
      ``partial``: most of what the insiders ever reported was last confirmed years ago.
    - ``state``: ``ok``, ``partial``, ``inconsistent`` (over 100%, shown and marked, never capped and never
      blanked - a cap hides the fault and a blank only hides the loud ones), or a reason when ``pct`` is None:
      ``no positions``, ``only stale positions``, ``no shares outstanding``, ``unmatched class``,
      ``ambiguous titles``.
    - ``other_securities``: positions dropped because they are not common equity (a preferred, a warrant, a
      unit), so the cell can say what it left out.

    Three things this cannot do, and says so rather than guessing: a holder whose only filing is a Form 3 is not
    in the data at all; one block reported by two insiders (a trust and a spouse) is counted once per reporter;
    a joint filing is attributed to its first owner. No network, one read of each serving file.
    """
    wanted = _tickers(tickers)
    if not wanted:
        return {}
    today = _day(as_of) or date.today()
    rows = [r for r in insider_transactions(wanted)
            if r.get("tx_table") == "non_derivative" and r.get("shares_after") is not None
            and (r.get("is_officer") or r.get("is_director"))
            and r.get("transaction_date") is not None
            and _FORM4_FROM <= _day(r["transaction_date"]) <= today + timedelta(days=7)]
    out: dict[str, dict] = {t: {"ticker": t, "pct": None, "owners": 0, "owners_recent": 0, "newest_filed": None,
                                "stale_share": None, "state": "no positions", "other_securities": 0}
                            for t in wanted}
    # Newest row per (ticker, owner, security key, direct/indirect). The order is the whole of the rule: a 4/A
    # filed later corrects its original, and a same-day tranche in one filing keeps its last line, not its first.
    newest: dict[tuple, dict] = {}
    for r in rows:
        key = security_key(r.get("security_title"))
        if key is None:
            out[r["ticker"]]["other_securities"] += 1
            continue
        at = (_day(r["transaction_date"]), _day(r.get("filed")) or _FORM4_FROM, str(r.get("accession") or ""),
              int(r.get("line") or 0))
        group = (r["ticker"], str(r.get("owner_cik") or ""), key, str(r.get("direct_indirect") or ""))
        held = newest.get(group)
        if held is None or at >= held["at"]:
            newest[group] = {"at": at, "row": r, "key": key}
    if not newest:
        return out
    ids = security_ids({t for t, *_ in newest})
    factors = _split_factors(set(ids.values()))
    divisors = _class_divisors(set(ids.values()))
    per_ticker: dict[str, list[dict]] = {}
    for (ticker, owner, key, _direct), got in newest.items():
        per_ticker.setdefault(ticker, []).append({**got, "owner": owner, "key": key})
    for ticker, positions in per_ticker.items():
        out[ticker] = _insider_cell(ticker, positions, ids.get(ticker), factors, divisors, today,
                                    out[ticker]["other_securities"])
    return out


def _split_factors(security_ids_set: set[str]) -> dict[str, list[dict]]:
    """``{security_id: [adj_factor periods]}`` by ``valid_from``, the oldest period (it has no start) last, so sort
    by ``valid_to`` where the order matters. ``split_factor`` is splits and stock
    dividends only - ``tr_factor`` is the one that also carries cash dividends, and a dividend does not change a
    share count (``rcdata/build/prices/serving.py:15-18``)."""
    if not security_ids_set:
        return {}
    ids = sorted(security_ids_set)
    out: dict[str, list[dict]] = {}
    for r in _rows("adj_factor", f"SELECT security_id, valid_from, valid_to, split_factor FROM adj_factor "
                                 f"WHERE security_id IN ({', '.join('?' * len(ids))}) "
                                 "ORDER BY security_id, valid_from", ids):
        out.setdefault(r["security_id"], []).append(r)
    return out


def split_tickers(after: date, until: date) -> set[str]:
    """The tickers with a split or stock dividend recorded with ``after < ex-date <= until``: one read of the factor
    periods for the whole market, so a caller with thousands of names prices only the few that split (#3036)."""
    sql = ("SELECT DISTINCT s.symbol FROM (SELECT security_id, valid_to, split_factor, coalesce(lead(split_factor) OVER "
           "(PARTITION BY security_id ORDER BY valid_to), 1) AS next FROM adj_factor) a "
           "JOIN security_symbol s ON s.security_id = a.security_id AND s.valid_to IS NULL "
           "WHERE a.valid_to > ? AND a.valid_to <= ? AND abs(a.split_factor / a.next - 1) > 1e-9")
    return {r["symbol"] for r in _rows("adj_factor", sql, [after, until])}


def _class_divisors(security_ids_set: set[str]) -> dict[str, dict[str, float]]:
    """``{security_id: {class key part: newest outstanding}}``. The key part is the class letter, ``ads``,
    ``nonvoting``, or ``""`` for the issuer's one unlabelled figure; a tag this rule does not know is left out
    rather than matched to the wrong class."""
    if not security_ids_set:
        return {}
    out: dict[str, dict[str, float]] = {}
    for r in shares(security_ids_set, measure="outstanding"):
        if r.get("value") is None or float(r["value"]) <= 0:
            continue
        part = _member_key(r.get("class_member"))
        if part is None:
            continue
        out.setdefault(r["security_id"], {})[part] = float(r["value"])   # rows come oldest first: newest wins
    return out


def _adjust(shares_after: float, when: date, periods: list[dict]) -> float | None:
    """``shares_after`` in today's share basis, or None when no factor period covers its day.

    ``split_factor`` turns a nominal price of the period into today's, so shares - which move the other way -
    are divided by it: a 2-for-1 split has factor 0.5 and turns 100 shares into 200.
    """
    for p in periods:
        start, end = _day(p.get("valid_from")), _day(p.get("valid_to"))
        if (start is None or when >= start) and (end is None or when < end):
            factor = p.get("split_factor")
            return float(shares_after) if not factor else float(shares_after) / float(factor)
    # The factor build writes no open last period (#2161): a day on or after the last period's end is already in
    # today's basis, as ``bars`` reads it with factor 1.
    ends = [_day(p.get("valid_to")) for p in periods]
    if periods and None not in ends and when >= max(ends):
        return float(shares_after)
    return float(shares_after) if not periods else None


def _insider_cell(ticker: str, positions: list[dict], security_id: str | None,
                  factors: dict[str, list[dict]], divisors: dict[str, dict[str, float]],
                  today: date, other: int) -> dict:
    """One ticker's cell. Every kept class must have its own divisor, or the ticker has no number: a matched
    subset printed as the company's figure is the error the fourth cross-review refused."""
    cell = {"ticker": ticker, "pct": None, "owners": 0, "owners_recent": 0, "newest_filed": None,
            "stale_share": None, "state": "no positions", "other_securities": other}
    periods = factors.get(security_id or "", [])
    stale_from = today - timedelta(days=_STALE_DAYS)
    shares_by_class: dict[str, float] = {}
    stale, total, owners, recent, newest_filed, unadjustable = 0.0, 0.0, set(), set(), None, 0
    # One issuer whose titles leave different remainders under one (class, series, voting) is ambiguous: the
    # remainder is as often its own name as a tracking stock, so neither merging nor splitting is safe.
    remainders: dict[tuple, set[str]] = {}
    for p in positions:
        klass, series, voting, remainder = p["key"]
        remainders.setdefault((klass, series, voting), set()).add(remainder)
    if any(len(seen) > 1 for seen in remainders.values()):
        cell["state"] = "ambiguous titles"
        return cell
    for p in positions:
        row, (klass, _series, voting, business) = p["row"], p["key"]
        adjusted = _adjust(float(row["shares_after"]), _day(row["transaction_date"]), periods)
        if adjusted is None:
            unadjustable += 1
            continue
        owners.add(p["owner"])
        if _day(row["transaction_date"]) < stale_from:
            stale += adjusted                   # the two-year cut: counted in stale_share, not summed
            continue
        recent.add(p["owner"])
        part = "ads" if _ads(business) else (voting or klass)
        shares_by_class[part] = shares_by_class.get(part, 0.0) + adjusted
        total += adjusted
        filed = _day(row.get("filed"))
        if newest_filed is None or (filed is not None and filed > newest_filed):
            newest_filed = filed
    cell.update({"owners": len(owners), "owners_recent": len(recent), "newest_filed": newest_filed,
                 "other_securities": other + unadjustable})
    if stale + total > 0:
        cell["stale_share"] = stale / (stale + total)
    if not shares_by_class or total <= 0:
        if stale > 0:
            cell["state"] = "only stale positions"
        return cell
    held = divisors.get(security_id or "", {})
    # The issuer's one unlabelled cover figure serves its single kept class, never one class of several.
    outstanding = 0.0
    for part in sorted(shares_by_class):
        figure = held.get(part)
        if figure is None and len(shares_by_class) == 1 and part != "ads":
            figure = held.get("")     # never for depositary shares: the unlabelled figure counts ordinaries (#2151)
        if figure is None:
            cell["state"] = "unmatched class"
            return cell
        outstanding += figure
    if outstanding <= 0:
        cell["state"] = "no shares outstanding"
        return cell
    cell["pct"] = 100.0 * total / outstanding
    cell["state"] = ("inconsistent" if cell["pct"] > 100.0
                     else "partial" if cell["stale_share"] > 0.5 else "ok")
    return cell


# ── The SEC form reader (#757): ``sec_forms.duckdb`` ──────────────────────────────────────────────────────────

DATASET_OF_TABLE.update({"filing_section": "sec/forms", "filing_note": "sec/forms"})
KIND_OF_TABLE.update({t: "sec_forms" for t in ("filing_section", "filing_note")})

#: What ``filing_section.section`` can hold. ``risk_factors`` and ``mdna`` are in the plan's schema and have no
#: rule yet, so no row carries them: a reader that asks for one gets no rows, not an error.
#: ``release`` is the earnings press release of an 8-K item 2.02 filing (#1214), not a section of a periodic
#: report: one uncut row per filing, which is why it is the only one here that is not an annual report's or a
#: proxy's.
FORM_SECTIONS = ("whole", "proxy", "business", "release")


def form_sections(ciks: Iterable = (), *, section: str, text: bool = True) -> list[dict]:
    """Per company the newest ``section`` row of ``sec_forms``, one each (a company with none is absent).

    ``text=False`` leaves the text out, for a list that only needs the lengths and the quality. A 40-F whose
    business section is an exhibit has two documents under one accession, so the newest **document** of the newest
    filing wins, as ``filing_texts`` picks the newest accession.
    """
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    cols = "*" if text else "* EXCLUDE (text)"
    return _rows("filing_section", _newest_section_sql(cols, len(wanted)), [str(section), *wanted] * 2)


def form_release(ciks: Iterable = (), text: bool = True) -> list[dict]:
    """Each company's newest earnings press release (``sec.release``): the EX-99.1 exhibit of its newest 8-K
    carrying item 2.02, stored whole.

    The newest filing wins, as everywhere in this reader -- so a caller that scores a report **before** it is
    published must check ``filing_date`` against the report it is scoring, because on the day of a report the
    newest release is that morning's.
    """
    return form_sections(ciks, section="release", text=text)


def form_whole(ciks: Iterable = (), text: bool = True) -> list[dict]:
    """The whole text of each company's newest annual report (``sec.whole``)."""
    return form_sections(ciks, section="whole", text=text)


def form_business(ciks: Iterable = (), text: bool = True) -> list[dict]:
    """The business section of each company's newest annual report (``sec.business``)."""
    return form_sections(ciks, section="business", text=text)


def form_proxy(ciks: Iterable = (), text: bool = True) -> list[dict]:
    """The whole text of each company's newest proxy statement (``sec.proxy``)."""
    return form_sections(ciks, section="proxy", text=text)


def form_notes(ciks: Iterable = (), local_name: str | None = None, kind: str | None = None,
               text: bool = True) -> list[dict]:
    """The note blocks of each company's newest annual report (``sec.note``), by company and document order.

    ``local_name`` is the tag without its prefix (``DebtDisclosureTextBlock``), so one ask reaches ``us-gaap``,
    ``ifrs-full`` and a filer's own prefix alike; ``kind`` is ``disclosure``, ``table`` or ``policy``. Only the
    newest filing's blocks: an older year's note is a row of its own and is asked for by accession.
    """
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted:
        return []
    cols = "*" if text else "* EXCLUDE (text)"
    where = f"cik IN ({', '.join('?' * len(wanted))})"
    params: list = list(wanted)
    if local_name is not None:
        where += " AND local_name = ?"
        params.append(str(local_name))
    if kind is not None:
        where += " AND kind = ?"
        params.append(str(kind))
    # The newest accession is ranked without the text, then its blocks are read by key (``_newest_section_sql``).
    sql = (f"WITH newest AS (SELECT cik, accession FROM filing_note WHERE {where} "
           "QUALIFY dense_rank() OVER (PARTITION BY cik ORDER BY filing_date DESC, accession DESC) = 1) "
           f"SELECT {cols} FROM filing_note SEMI JOIN newest USING (cik, accession) WHERE {where} "
           "ORDER BY cik, document, seq")
    return _rows("filing_note", sql, params * 2)


# ── The SEC reader tool: ``sec_reads.duckdb`` ───────────────────────────────────────────────────────────────────

DATASET_OF_TABLE.update({"read_answer": "sec/reads"})
KIND_OF_TABLE.update({"read_answer": "sec_reads"})


def sec_reads(ciks: Iterable = (), question: str | None = None, *, provider: str | None = None,
              model: str | None = None, raw: bool = False,
              statuses: Iterable[str] = ("ok", "partial")) -> list[dict]:
    """Per company the newest answer to ``question`` (``sec.read``), one each; a company with none is absent.

    An answer is current whoever wrote it, so every writer's rows are read: an answer under the question's current
    prompt version wins over any other, then a complete ``ok`` answer over a ``partial`` one (#1555: avo, 5 Dec 2026,
    a newer partial read must not hide an older complete one), then the newest filing, then the newest asked. An
    earnings call, whose accession is ``<ticker>:<quarter>``, has its highest quarter before all of these. A
    company whose only answers are ``partial`` still gets its newest. In a process that has not
    registered the question the prompt version is not known and the newest filing decides. ``provider`` / ``model`` narrow the read to
    one writer (a comparison). ``answer`` is the parsed JSON; only ``ok`` and ``partial`` rows are
    answers. ``statuses`` widens the read to other rows (``no_text``: the service found no text to read).
    ``raw=False`` leaves the replies out.
    """
    wanted = sorted({_cik(c) for c in ciks if str(c or "").strip()})
    if not wanted or not question:
        return []
    from .build.sec_reads.questions import QUESTIONS
    q = QUESTIONS.get(str(question))
    states = [str(x) for x in statuses]
    if not states:
        return []
    # ``_rows`` sets every row's ``status`` to the dataset's freshness; the answer's own status rides apart (#1618).
    sql = (f"SELECT {'*' if raw else '* EXCLUDE (raw)'}, status AS answer_status FROM read_answer WHERE question = ? "
           f"AND status IN ({', '.join('?' * len(states))}) AND cik IN ({', '.join('?' * len(wanted))})")
    params: list = [str(question), *states, *wanted]
    for col, value in (("provider", provider), ("model", model)):
        if value:
            sql += f" AND {col} = ?"
            params.append(str(value))
    # The current prompt's row first, even over a newer filing read under an older prompt (an imported or rolled
    # back row); bound last, as the QUALIFY is last in the SQL. Within it ``ok`` before ``partial`` (#1555): a
    # partial read misses chunks, and a year-older complete description is the better profile.
    # An earnings call's quarter goes before all of that: an old call, read by mistake under the current prompt, must
    # not stand for the newest one (#2618). An SEC accession holds no quarter and ties here.
    # shortcut: the highest label wins, so a company whose year-end moved its labels back keeps the older call;
    # join ``fiscal_calendar`` as ``earnings_transcript`` does if one shows up.
    sql += (" QUALIFY row_number() OVER (PARTITION BY cik ORDER BY "
            "regexp_extract(accession, ':([0-9]{4}Q[1-4])', 1) DESC, (prompt_version = ?) DESC, (status = 'ok') DESC, "
            "filing_date DESC NULLS LAST, fetched_at DESC) = 1 ORDER BY cik")
    params.append(q.prompt_version if q else "")
    rows = _rows("read_answer", sql, params)
    for r in rows:
        r["status"] = r.pop("answer_status")
        r["answer"] = json.loads(r["answer"]) if r.get("answer") else None
    return rows


# ── The delisted serving layer: ``delisted.duckdb`` (#1219) ─────────────────────────────────────────────────────
# A file of its own, never merged into ``prices.duckdb``: the served universe there is today's (avo, 4 Nov 2026), so
# a reader that is measuring the past unions the two **deliberately**. Keyed on ``permno:<PERMNO>``, and every ticker
# carries the session range it was in use (``delisted_symbols``), because a dead company's ticker and a live one's
# are two securities: nothing here may be joined on ticker alone.
DATASET_OF_TABLE.update({t: "delisted/serving" for t in ("delisted_security", "delisted_security_symbol",
                                                         "delisted_price_bar_daily", "delisted_corporate_action")})
KIND_OF_TABLE.update({t: "delisted" for t in ("delisted_security", "delisted_security_symbol",
                                              "delisted_price_bar_daily", "delisted_corporate_action")})


def delisted_securities(security_ids: Iterable[str] | None = None, delisted_from=None, delisted_to=None) -> list[dict]:
    """The delisted securities (``delisted_security``): their delisting day, price and return, their Compustat
    ``gvkey``/``iid`` and CIK where the link exists, and what their bars span. ``security_ids`` are
    ``permno:<PERMNO>`` ids; with none, every delisted security in the window
    ``delisted_from <= delisting_date <= delisted_to`` (either bound optional).

    The default is ``None``, not ``()``: in this module an empty collection means "nothing was asked for" and
    ``None`` means every row, and the needs layer reads the difference off this signature
    (``test_a_need_whose_reader_answers_nothing_by_default_declares_that_it_must_be_asked``).
    """
    ids = _ids(security_ids or ())
    params: list = []
    sql = "SELECT * FROM delisted_security WHERE 1 = 1"
    if ids:
        sql += f" AND security_id IN ({', '.join('?' * len(ids))})"
        params.extend(ids)
    sql = _bounded(sql, params, "delisting_date", delisted_from, delisted_to)
    return _rows("delisted_security", sql + " ORDER BY security_id", params)


def delisted_symbols(security_ids: Iterable[str] | None = None, symbols: Iterable[str] | None = None) -> list[dict]:
    """The tickers delisted securities traded under, each with the session range it was in use (``valid_from`` and
    ``valid_to``, both inclusive; a dead security has no open-ended range). Narrowed by ``security_ids``, by
    ``symbols``, or by neither. A ticker several dead companies used is several rows: the caller picks by date."""
    ids = _ids(security_ids or ())
    wanted = sorted({str(s).strip().upper() for s in (symbols or ()) if str(s or "").strip()})
    params: list = []
    sql = "SELECT * FROM delisted_security_symbol WHERE 1 = 1"
    if ids:
        sql += f" AND security_id IN ({', '.join('?' * len(ids))})"
        params.extend(ids)
    if wanted:
        sql += f" AND symbol IN ({', '.join('?' * len(wanted))})"
        params.extend(wanted)
    return _rows("delisted_security_symbol", sql + " ORDER BY security_id, valid_from, symbol", params)


def delisted_bars(security_ids: Iterable[str], start=None, end=None) -> list[dict]:
    """Daily bars of delisted ``security_ids`` with ``start <= session_date <= end``, by security and session, in
    ``price_bar_daily``'s own columns and **nominal** (as traded).

    No basis argument and no factor join: this layer serves no ``adj_factor``, so a caller that wants one basis
    applies ``delisted_actions`` itself. Nothing here is ever unioned into ``prices.bars`` by this module: a study
    that wants the full past does it in its own query and says so.
    """
    ids = _ids(security_ids)
    if not ids:
        return []
    params: list = list(ids)
    sql = _bounded(f"SELECT * FROM delisted_price_bar_daily WHERE security_id IN ({', '.join('?' * len(ids))})",
                   params, "session_date", start, end)
    return _rows("delisted_price_bar_daily", sql + " ORDER BY security_id, session_date", params)


def delisted_actions(security_ids: Iterable[str], start=None, end=None) -> list[dict]:
    """``delisted_corporate_action`` rows of ``security_ids`` with ``start <= ex_date <= end``: the splits CRSP's
    cumulative price factor records and the ordinary cash dividends, in ``corporate_action``'s own columns."""
    ids = _ids(security_ids)
    if not ids:
        return []
    params: list = list(ids)
    sql = _bounded(f"SELECT * FROM delisted_corporate_action WHERE security_id IN ({', '.join('?' * len(ids))})",
                   params, "ex_date", start, end)
    return _rows("delisted_corporate_action", sql + " ORDER BY security_id, ex_date, action, source_id", params)
