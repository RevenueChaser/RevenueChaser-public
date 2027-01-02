"""``sec/nport``: the SEC's Form N-PORT data sets, every registered fund's holdings, newest quarter only (#354, C1).

``GET <RC_NPORT_INDEX_URL>`` (default ``<www.sec.gov>/data-research/sec-markets-data/form-n-port-data-sets``) links
one zip per quarter, ``<yyyy>q<n>_nport.zip`` (2019q4 on; about 440 MB each, measured 1 Nov 2026 on 2026q3). The
index read and the TSV load are the 13F sets' own (``sec13f_sets.listed``, ``sec13f_sets._load``). A daily run holds
the newest listed set only (decision G, avo 16 Nov 2026). A set held is never asked again; one held raw but not
typed is typed on the next run.

**History (C7, avo 22 Nov 2026: "eski ceyrekleride indir").** A backfill with a first day takes every listed
quarter whose filing window reaches it, **oldest first**, at most :data:`MAX_SETS_PER_RUN` a run, each under the
``sec`` cap and ``Pacer`` like the first one. 2019q4 to 2026q2 is 27 further sets, about 12 GB of raw zip, so a run
stops before the disk does: each download is refused when the raw disk has less free space than
:data:`MIN_FREE_SETS` (the zip plus the room its typing spills), with a note and a ``no_space`` issue, and the sets
already held are kept. A stopped or killed run resumes where it left off, because a held and typed set is skipped
and each quarter reports its own counts as it lands. **The served table is unchanged by history:** it is still
built from the newest typed quarter only, so no further quarter means a version bump or a store write.

The download is streamed to disk (``_download``): the zip never sits whole in the builder's memory, which a
``sec13f_sets.download`` of 440 MB would (twice, the answer and its zip check). Typing runs in a DuckDB file beside
the raw zip (``serving.connect_scratch_file``) under :data:`MEMORY_LIMIT` and two threads, so the 5.6M holding rows
spill to the HDD instead of the RAM.

Read members: ``SUBMISSION``, ``REGISTRANT``, ``FUND_REPORTED_INFO`` (the series, its assets) and
``FUND_REPORTED_HOLDING`` with ``IDENTIFIERS`` (the ISIN and ticker of a holding, the first of each when a holding
carries several). A CUSIP is kept only when it is nine letters or digits and not all zeros (the set writes ``N/A``
and ``000000000`` for none). Columns a set lacks are added empty (``sec13f_sets._load``'s ``add_missing``).

Raw: ``raw/sec/nport/<zip>`` with a ``.meta.json`` sidecar. Parquet: ``parquet/sec/nport/quarter=<set>/fund.parquet``
(one row per filing and series), ``holdings.parquet`` (one row per reported holding) and ``swaps.parquet`` (each
swap holding with exactly one reference, ``NONFOREIGN_EXCHANGE_SWAP`` and ``DESC_REF_OTHER``, #1448; a quarter typed
before it gets this file alone, from the two small members, without its holdings being typed again) and
``private.parquet`` (#1674: the fair-value level and the restricted mark of every holding that is level 3 or
restricted, keyed by accession and holding id; a quarter typed before it gets this file alone, from the holdings member,
and ``holdings.parquet`` is not written again). ``heavy``: one run at a time per builder process (#812). Starts by
hand.

Served, fourth table (#1674): ``fund_private_holding``, the private companies two or more registered funds hold in
the newest quarter that has ``private.parquet``, one row per company key (``Nport._private_holding``).

Served, fifth and sixth tables (#1679): ``mf_holdings_nport``, the long equity of every mutual fund series (not an
ETF, a money market fund or a fund of funds by N-CEN) in the newest typed quarter, ``kind`` index or active, and
``mf_ticker_ownership``, the same summed per ticker and kind (``Nport._mutual_funds``).

Served, third table (#1448): ``fund_swap_exposure``, every registered fund's single-name swaps in the newest
quarter that has ``swaps.parquet`` (``Nport._swap_exposure``).

Served (C2, avo 16 Nov 2026, Q11 of the 13F plan): ``etf_holdings_nport``, the holdings of the spine's ETFs only
(``etf.series_id``, ETNs left out; a series with no report yet is read on the ticker's N-CEN series until it has one,
``_with_old_series``), from each series' newest report in the newest typed quarter (report date, then
filing date, then accession), and only the positions this kind can name: by the CUSIP one spine ticker holds today
(``common.spine_cusips``), else by the one ticker that held it at the report date (``common.spine_cusip_history``,
#1831: Exxon's CUSIP changed on 2 Jul 2026, after the 30 Jun reports, and 303 series lost XOM), else -- for a
position reported with no CUSIP, or with one the spine does not hold (#1560) -- by the ISIN Compustat's identifier
history gives one spine ticker today (``common.spine_isin_history``, #1564: a foreign issuer that trades in the US
has no spine ISIN, because the spine derives one from the CUSIP and a CINS cannot be turned into a real ISIN;
Accenture is reported as ``IE00B4BNMY34`` with no CUSIP, $191bn of ETF rows), else -- a local foreign listing
the spine does not hold -- by the company's US line, one spine ticker of the same LEI whose name fits the fund's
(``_local_listings``, #1981, avo 8 Dec 2026 option A: TSMC's ``TW0002330008`` is TSM; a local line's shares are not
added to the US line's in ``mf_holdings_nport``). Bonds, derivatives, cash and
positions neither identifier names stay in Parquet. Built whole, from one quarter,
whenever this dataset's Parquet changed or the live tables serve an ETF ticker the spine no longer pairs with its
series (``_stale_etfs``); kept as it is on the live copy otherwise. Long equity only (``asset_cat`` ``EC``,
``payoff_profile`` ``Long``): a short, a bond, a derivative or cash with a spine CUSIP is not a holding of the fund's
stock list (#1441, measured 22 Nov 2026: ~3,950 such rows were served).

**Mixed series (#1891, avo 11 Dec 2026 option A, every quarter, the history too).** N-PORT reports a **series**,
and a Vanguard ETF (VTI, VOO, BND, ...) is one share class of a series whose mutual-fund classes (VTSAX, VFIAX, ...)
hold most of its assets: 69 such series, about $4.0T of mutual-fund class assets that were counted as ETF. A series is
mixed when its newest N-CEN filing lists a listed and an unlisted class (``spine.ncen``'s ``class.parquet``,
:func:`_mixed_series`). Each listed ETF class's share of a report (:func:`_class_shares`) is its shares
outstanding times its close (Compustat ``secd``, ``cshoc`` x ``prccd``, on the newest priced day at most
:data:`SHARE_WINDOW_DAYS` before the report date, of the Compustat series that carries the ticker on that date: the
spine's ``shares_x_close`` rule dated to the report) over the series' N-PORT net assets that day, capped at 1 (one
:data:`SHARE_CAPPED` issue when it came out more than :data:`SHARE_CAP_SLACK` above, or when the listed classes'
known shares sum above it; when the known shares of a report sum above 1 they are scaled to sum 1, #2095).
``etf_holdings_nport`` and its
history then serve each ETF class's part (``balance`` and ``currency_value`` times ``etf_class_share``, the raw figure
in ``series_balance``), and ``mf_holdings_nport`` serves the rest (times ``class_share`` = 1 minus the ETF classes'
shares; never a money market fund or a fund of funds). ``pct_of_net_assets`` is the series' weight, the same for every
class: it is left alone in both tables and must not be summed across them. A pure ETF series has share 1. A report
from before the ETF class's launch day has share 0 (the mutual funds hold it all, no ETF row): the launch day is the
first priced day of the Compustat series that carries the ticker as of its newest day (#2095), so a reused ticker
starts at its new owner's first day and a ticker no series carries today has no launch day. A mixed report
with no share otherwise (no claimed day in the window, no net assets) is served whole on the ETF side with
``etf_class_share`` NULL, left out of the mutual funds, and raises one :data:`SHARE_MISSING` issue per series. A
report is served when the history's pick for its quarter and ticker chooses it (:func:`_history_quarter`'s order
over every history series, #2095).

shortcut: the mixed list is the newest N-CEN's (four quarters held), applied to every quarter of the history; a
series that became mixed or stopped being so is read as it is today. The share's own date makes the split right per
report. A Compustat restatement of an old day, or a day that lands after a build that missed it, does
not rebuild this dataset (``dirty`` tracks the N-PORT and N-CEN Parquet, N-CEN through ``parquet_reads``, not
``secd``, which changes every day): a :data:`SHARE_MISSING` issue stays until the next N-PORT or N-CEN change.

**History (#1441, avo 22 Nov 2026):** ``etf_holdings_nport_history`` holds every typed quarter (2019q4 on): per
quarter, each spine ETF's newest report in that quarter and its long equity, **one row per holding** (a fund reports a
security on several lines: VXUS lists Banco Santander twice in 2026q3, 212,710,002 and 4 shares), keyed by its CUSIP,
else its ISIN, else its name. A holding no spine ticker holds is kept with ``ticker`` NULL (a foreign share by its
ISIN and country: TSMC in VXUS, $26.5B; a private share by its name), so the board shows the fund's whole stock list.
``ticker`` here is the spine ticker that held the CUSIP at the report date (#1559: an undated map named a 2019q4
holding after today's owner); ``rcdata.read.etf_holdings_history`` overlays the 13F CUSIP map
of the report's quarter (``sec13f_cusip_map``, Compustat's dated history first), so N-PORT and 13F name a CUSIP alike.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.identity.types import EXCLUDED_TYPES, OPERATING_TYPES
from ... import private_names, serving
from .. import base, dirty, secd
from ..spine import ncen
from ..spine.etf import nport_reports
from ..spine.stage import partitions
from . import KIND, common, gleif, sec, sec13f_sets

NAME = "sec/nport"
TABLE = "etf_holdings_nport"
SERVED = [("etf_ticker", "TEXT"), ("series_id", "TEXT"), ("report_date", "DATE"), ("filed", "DATE"),
          ("accession", "TEXT"), ("ticker", "TEXT"), ("cusip", "TEXT"), ("issuer_name", "TEXT"),
          ("balance", "DOUBLE"), ("unit", "TEXT"), ("currency_value", "DOUBLE"), ("pct_of_net_assets", "DOUBLE"),
          ("asset_cat", "TEXT"), ("quarter", "TEXT"), ("etf_class_share", "DOUBLE"), ("series_balance", "DOUBLE")]
HISTORY = "etf_holdings_nport_history"
HISTORY_SERVED = [("etf_ticker", "TEXT"), ("series_id", "TEXT"), ("quarter", "TEXT"), ("report_date", "DATE"),
                  ("filed", "DATE"), ("accession", "TEXT"), ("ticker", "TEXT"), ("cusip", "TEXT"), ("isin", "TEXT"),
                  ("issuer_name", "TEXT"), ("country", "TEXT"), ("balance", "DOUBLE"), ("currency_value", "DOUBLE"),
                  ("pct_of_net_assets", "DOUBLE"), ("lines", "INTEGER"), ("etf_class_share", "DOUBLE"),
                  ("series_balance", "DOUBLE")]
# #1448 (avo, 4 Dec 2026, "OK." to the plan's cut, a card per stock on the 13F board): every registered fund's
# single-name swaps (N-PORT C.11) in the newest typed quarter, so a reader can say who is levered to a stock.
SWAPS = "fund_swap_exposure"
SWAPS_SERVED = [("quarter", "TEXT"), ("report_date", "DATE"), ("series_id", "TEXT"), ("series_name", "TEXT"),
                ("net_assets", "DOUBLE"), ("accession", "TEXT"), ("holding_id", "TEXT"), ("cusip", "TEXT"),
                ("isin", "TEXT"), ("ticker", "TEXT"), ("notional_usd", "DOUBLE"), ("swap_kind", "TEXT"),
                ("side", "TEXT"), ("share_of_net_assets", "DOUBLE")]
# #1674 (avo, 6 Dec 2026, option B "özel şirket çipi"): the private companies registered funds hold, per company, so
# the Value Chain board can say beside a private customer or supplier what funds mark it at.
PRIVATE = "fund_private_holding"
PRIVATE_SERVED = [("quarter", "TEXT"), ("company_key", "TEXT"), ("company_name", "TEXT"), ("funds", "INTEGER"),
                  ("value_usd", "DOUBLE"), ("period_from", "DATE"), ("period_to", "DATE"), ("filed_last", "DATE"),
                  ("lines", "INTEGER"), ("issuer_names", "TEXT")]
#: A company two or more fund series hold; one fund's mark alone is not shown (TickerInside's rule too).
PRIVATE_MIN_FUNDS = 2
# #1679 (avo, 6 Dec 2026 "1678 ve 1679 başlasın"): the mutual funds' side of a stock's ownership, the open-end
# series that are not ETFs, split index / active by N-CEN, from the same newest typed quarter.
MF = "mf_holdings_nport"
MF_SERVED = [("quarter", "TEXT"), ("series_id", "TEXT"), ("series_name", "TEXT"), ("cik", "TEXT"), ("kind", "TEXT"),
             ("report_date", "DATE"), ("accession", "TEXT"), ("ticker", "TEXT"), ("cusip", "TEXT"),
             ("issuer_name", "TEXT"), ("shares", "DOUBLE"), ("value_usd", "DOUBLE"), ("pct_of_net_assets", "DOUBLE"),
             ("lines", "INTEGER"), ("class_share", "DOUBLE")]
# #1925 (avo, 11 Dec 2026, option A): the debt registered funds hold, per listed company and quarter.
DEBT = "fund_debt_holding"
DEBT_SERVED = [("quarter", "TEXT"), ("ticker", "TEXT"), ("funds", "INTEGER"), ("value_usd", "DOUBLE"),
               ("via_parent_usd", "DOUBLE"), ("straight_usd", "DOUBLE"), ("convertible_usd", "DOUBLE"),
               ("period_from", "DATE"), ("period_to", "DATE"), ("lines", "INTEGER"), ("issuer_names", "TEXT")]
#: The N-PORT member with a debt security's terms (C.9), typed into ``debt.parquet``; a set without it types empty.
DEBT_MEMBER = "DEBT_SECURITY"
DEBT_COLUMNS = ("HOLDING_ID", "MATURITY_DATE", "COUPON_TYPE", "ANNUALIZED_RATE", "IS_DEFAULT",
                "IS_CONVTIBLE_MANDATORY", "IS_CONVTIBLE_CONTINGENT")
#: A set holds what was filed in its calendar quarter, up to 60 days after the report's month end, so its own reports
#: end from two months before the quarter's first day on: 2026q3's end 29 May to 31 Jul, 2026q2's from February. A
#: fund's newest report counts in a quarter's debt only from there; an amendment for an older month is an older
#: quarter's (#1925). Counted from the quarter and never from its newest report: a few funds file a month early, and
#: three months back from 31 May is 28 Feb, which cut February whole (#3017).
DEBT_LEAD_MONTHS = 2
#: A 60-day deadline on a weekend moves the report into the next set (31 Oct 2023 in 2024q1, #3156): a report that ends
#: this many days before the quarter counts too when it was filed on time, within DEBT_FILED_DAYS of its date.
DEBT_LEAD_DAYS = 62
DEBT_FILED_DAYS = 64
#: The spine types that are a company's stock (#3018): its debt is named after one of these, never after its listed note
#: (``etp``), preferred, unit or warrant while it has one. An ADR is the US stock of its company, so it counts here;
#: the issuer's market cap (#2987) leaves it out, because its share count is the ordinary shares'.
STOCK_TYPES = OPERATING_TYPES | {"spac", "cef"}
#: The spine types that are never the stock. A listed name the spine leaves untyped is neither: it stands for the
#: company only where no security of :data:`STOCK_TYPES` does. An untyped line over the counter never does.
NOT_STOCK_TYPES = EXCLUDED_TYPES - STOCK_TYPES
#: The spine tiers of a listed security (``spine.tier``): A, and B for a listed SPAC or closed-end fund.
LISTED_TIERS = ("A", "B")
MF_TICKER = "mf_ticker_ownership"
MF_TICKER_SERVED = [("quarter", "TEXT"), ("ticker", "TEXT"), ("kind", "TEXT"), ("funds", "INTEGER"),
                    ("shares", "DOUBLE"), ("value_usd", "DOUBLE"), ("report_date", "DATE")]
#: A series' kind from its newest N-CEN row: an ETF, a money market fund or a fund of funds is not served here (the
#: ETF tables hold the first; a fund of funds would count its underlying funds' stocks twice). No N-CEN row: unknown.
MF_KINDS = ("index", "active", "unknown")
#: A report older than this before the quarter's newest report is stale (2026q3's file reaches back to 2024-04-30).
MF_STALE_MONTHS = 9
#: #1891: the newest priced Compustat day of an ETF at most this many days before a report date dates its class share.
SHARE_WINDOW_DAYS = 7
#: The issue a mixed series' report with no ETF class share raises (one per series and build).
SHARE_MISSING = "nport_class_share_missing"
#: The issue an ETF class whose dated figure is more than this fraction above its whole series raises (it is capped).
SHARE_CAP_SLACK = 0.05
SHARE_CAPPED = "nport_class_share_capped"
SCHEMAS = {TABLE: SERVED, HISTORY: HISTORY_SERVED, SWAPS: SWAPS_SERVED, PRIVATE: PRIVATE_SERVED, MF: MF_SERVED,
           MF_TICKER: MF_TICKER_SERVED, DEBT: DEBT_SERVED}
#: The swap members, typed into ``swaps.parquet`` beside the quarter's holdings (they are 10 and 12 MB, so a quarter
#: typed before #1448 gets its swaps without reading its holdings zip member again).
SWAP_MEMBERS = ("NONFOREIGN_EXCHANGE_SWAP", "DESC_REF_OTHER")
SWAP_OPTIONAL = {"NONFOREIGN_EXCHANGE_SWAP": ("NOTIONAL_AMOUNT", "CURRENCY_CODE", "FIXED_OR_FLOATING_RECEIPT",
                                              "FIXED_OR_FLOATING_PAYMENT", "UNREALIZED_APPRECIATION"),
                 "DESC_REF_OTHER": ("ISSUER_NAME", "CUSIP", "ISIN", "TICKER")}
#1674 (avo, 6 Dec 2026, option B "özel şirket çipi"): the two holding columns that tell a private share apart,
#: typed into ``private.parquet`` beside the quarter's holdings, so a quarter typed before them is not typed again.
PRIVATE_OPTIONAL = {"FUND_REPORTED_HOLDING": ("FAIR_VALUE_LEVEL", "IS_RESTRICTED_SECURITY")}
#: One fund in ``fund.parquet``: its series, else its registrant (#1925). A closed-end or interval fund files with no
#: series id, one fund per registrant (737 of 2026q3's 14,066 filings); keyed by series alone it was dropped.
FUND_KEY = "coalesce(series_id, 'cik:' || cik)"
#: The side files a typed quarter carries beside ``holdings.parquet``; ``fund.parquet`` is written last as the mark.
SIDE_FILES = ("swaps.parquet", "private.parquet", "debt.parquet")
# A fund's stock list: long equity lines only (shorts, bonds, derivatives and cash stay in Parquet).
LONG_EQUITY = "h.asset_cat = 'EC' AND h.payoff_profile = 'Long'"
INDEX_ENV = "RC_NPORT_INDEX_URL"
INDEX_PATH = "/data-research/sec-markets-data/form-n-port-data-sets"
SUFFIX = "_nport"
SUB = "nport"
LABEL = "N-PORT"
MEMBERS = ("SUBMISSION", "REGISTRANT", "FUND_REPORTED_INFO", "FUND_REPORTED_HOLDING", "IDENTIFIERS")
# The non-key columns read; a set without one gets it empty rather than failing the quarter.
OPTIONAL = {
    "SUBMISSION": ("FILING_DATE", "SUB_TYPE", "REPORT_ENDING_PERIOD", "REPORT_DATE"),
    "REGISTRANT": ("CIK", "REGISTRANT_NAME"),
    "FUND_REPORTED_INFO": ("SERIES_ID", "SERIES_NAME", "TOTAL_ASSETS", "NET_ASSETS"),
    "FUND_REPORTED_HOLDING": ("ISSUER_NAME", "ISSUER_TITLE", "ISSUER_LEI", "ISSUER_CUSIP", "BALANCE", "UNIT",
                              "CURRENCY_CODE", "CURRENCY_VALUE", "PERCENTAGE", "PAYOFF_PROFILE", "ASSET_CAT",
                              "ISSUER_TYPE", "INVESTMENT_COUNTRY"),
    "IDENTIFIERS": ("IDENTIFIER_ISIN", "IDENTIFIER_TICKER"),
}
MEMORY_LIMIT = "1GB"
# C7: at most this many quarters a run, so one run is bounded in time and disk even when 27 are wanted; the next
# run takes the next ones, since a held and typed set is skipped.
MAX_SETS_PER_RUN = 4
# Free space the raw disk must keep before a set is asked: a zip is about 440 MB (measured 1 Nov 2026 on 2026q3)
# and typing it spills the unpacked TSVs beside it, so a quarter wants several GB in hand, not one.
MIN_FREE_SETS = 8 * 2**30


def index_url() -> str:
    return os.getenv(INDEX_ENV) or sec.www_base() + INDEX_PATH


def raw_dir() -> Path:
    return sec13f_sets.raw_dir(SUB)


def raw_dir_for_free() -> Path:
    """The existing folder whose disk the raw zips land on: the raw dir itself once made, else its nearest made
    parent, because ``shutil.disk_usage`` needs a path that is there."""
    path = raw_dir()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def parquet_dir() -> Path:
    return base.parquet_root() / "sec" / "nport"


def quarter_of(name: str) -> str:
    """The partition key of a set: its zip name without the suffix (``2026q3``)."""
    return name[: -len(SUFFIX + ".zip")].lower()


def first_day(folder: Path) -> date:
    """The first filing day of a typed quarter's set (``quarter=2026q3``: 1 Jul 2026); the oldest date for a name that
    says none."""
    return (sec13f_sets.window(folder.name[8:] + SUFFIX + ".zip", SUFFIX) or (date.min,))[0]


def typed(name: str) -> bool:
    folder = parquet_dir() / f"quarter={quarter_of(name)}"
    return all((folder / f).exists() for f in ("fund.parquet", "holdings.parquet", *SIDE_FILES))


def _download(ctx: base.RunContext, pacer: sec.Pacer, name: str, url: str) -> Path:
    """Stream the set to ``raw/sec/nport/<name>`` through ``.tmp`` and ``base.publish`` (``common.stream_zip``)."""
    path = sec13f_sets.raw_path(name, SUB)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    pacer.wait()
    last_modified = common.stream_zip(ctx, sec.PROVIDER, url, tmp, f"{LABEL} data set {name}")
    base.write_raw_json(sec13f_sets._meta(path), {"url": url, "last_modified": last_modified,
                                                  "fetched_at": time.time(), "run_id": ctx.run_id,
                                                  "bytes": tmp.stat().st_size})
    base.publish(tmp, path)
    return path


def _spine_etfs() -> list[tuple[str, str]]:
    """``(ticker, series_id)`` of the live spine's ETFs that carry a series and are not notes; empty without a spine
    or its ``etf`` table."""
    try:
        con = serving.open_read(common.SPINE)
    except serving.ServingFileMissing:
        return []
    try:
        return con.execute("SELECT ticker, series_id FROM etf WHERE series_id IS NOT NULL "
                           "AND NOT coalesce(is_etn, false) ORDER BY ticker").fetchall()
    except duckdb.Error:
        return []
    finally:
        con.close()


def _ncen_series() -> dict[str, str]:
    """``{ticker: series_id}`` of each ETF ticker's newest N-CEN filing over the held ``sec/ncen`` quarters."""
    files = [f for _, f in partitions(ncen.parquet_dir(), "quarter")]
    if not files:
        return {}
    con = base.scratch_con()
    try:
        return dict(con.execute(f"""
            SELECT ticker, series_id FROM read_parquet([{', '.join(base.sql_path(f) for f in files)}],
                                                       union_by_name = true)
            WHERE is_etf AND ticker IS NOT NULL AND series_id IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY ticker
                                       ORDER BY filing_date DESC NULLS LAST, accession DESC, series_id) = 1
            """).fetchall())
    finally:
        con.close()


def _with_old_series(etfs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """``etfs`` with each series that has no N-PORT report in a held quarter replaced by the ticker's N-CEN series
    where that one has: #1507 moved MAGA, YALL, EVNT and ARB to the SEC fund file's new series, whose first N-PORT
    is not due yet, and the spine reads their old series' reports for asset class the same way (avo's option A,
    25 Nov 2026). The new series wins once it reports. The served spine names only the new series, so the old one
    is read from N-CEN's Parquet, as the spine's own build reads it. Never taken: an old series another spine ETF
    carries (SPLG's is SPYM's), or one that two tickers ask for, since one fund would be served twice.

    shortcut: should N-CEN list the new series before its first N-PORT is out, the holdings go until it is."""
    ncen_of = _ncen_series()
    taken = {s for _, s in etfs}
    want = {t: p for t, s in etfs if (p := ncen_of.get(t)) and p not in taken}
    asked = list(want.values())
    want = {t: p for t, p in want.items() if asked.count(p) == 1}
    if not want:
        return etfs
    reports = nport_reports([s for t, s in etfs if t in want] + list(want.values()))
    return [(t, want[t]) if t in want and s not in reports and want[t] in reports else (t, s) for t, s in etfs]


def _series_named(names: set[str]) -> dict[str, set[str]]:
    """``{series_id: the names its reports carry}`` over every held N-PORT quarter, for the series whose reports
    carry one of ``names``; empty with no name or no quarter. The spine links a series to a fund by that name
    (``spine.etf.nport_reports`` reads the same column), so this finds the other series one fund has filed under."""
    wanted = sorted({n for n in names if n})
    files = [f for _, f in partitions(parquet_dir(), "quarter", "fund.parquet")]
    if not wanted or not files:
        return {}
    con = base.scratch_con()
    try:
        rows = con.execute(f"""
            SELECT series_id, list(DISTINCT series_name)
            FROM read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true)
            WHERE series_id IS NOT NULL AND series_name IN ({', '.join('?' * len(wanted))}) GROUP BY 1""",
            wanted).fetchall()
    finally:
        con.close()
    return {str(s): {n for n in got if n} for s, got in rows}


def _history_series(etfs: list[tuple[str, str]]) -> list[tuple[str, str, int]]:
    """``(etf_ticker, series_id, prefer)`` of every series the **history** reads: the pair the newest quarter is
    served on (``prefer`` 0), plus the other series the same fund has filed its own N-PORT reports under
    (``prefer`` 1), so a fund whose SEC series changed keeps the quarters it filed under the old one.

    Why it is not the served pair alone: #1507 moved MAGA, ARB and EVNT to a new series, and once that series
    reports, :func:`_with_old_series` rightly serves it -- but the history is keyed by ``series_id``, so the whole
    rebuild of 26 Nov 2026 dropped their 85 earlier filings (6,556 rows, 2020q2 onward). avo's word of that day:
    fix it before the swap, not after.

    The other series is found two ways, and a candidate must pass both the sources' own guards: the ticker's newest
    N-CEN series (what :func:`_with_old_series` compares, and what the spine's own build reads), and the series
    whose N-PORT reports carry the served series' fund name (:func:`_series_named`), which still works once N-CEN
    has caught up with the new series. Never taken: a series a spine ETF is served on (one fund would be read under
    two tickers), one that two tickers ask for, or one with no N-PORT report at all.
    """
    chosen = [(t, s, 0) for t, s in etfs]
    served = {s for _, s in etfs}
    ncen_of = _ncen_series()
    names = nport_reports(sorted(served))
    want: dict[str, set[str]] = {}
    for t, s in etfs:
        if (p := ncen_of.get(t)) and p not in served:
            want.setdefault(t, set()).add(p)
        for other in _series_named(names.get(s, (None, set()))[1]):
            if other not in served:
                want.setdefault(t, set()).add(other)
    asked = [p for ps in want.values() for p in ps]
    extra = sorted((t, p) for t, ps in want.items() for p in ps if asked.count(p) == 1)
    if not extra:
        return chosen
    reports = nport_reports(sorted({p for _, p in extra}))
    return chosen + [(t, p, 1) for t, p in extra if p in reports]


def _stale_etfs() -> bool:
    """True when the live tables serve an ``(etf_ticker, series_id)`` the build would no longer pair (a renamed
    ETF, a series moved to another ticker; the pairs as :func:`_with_old_series` reads them, so a fund held on its
    old series is not stale every run). An unreadable spine or live file is not stale.

    Only this direction: most spine ETFs have no long equity of a spine CUSIP, so they are never served, and "the
    pairs differ" would rebuild on every run. shortcut: a newly added spine ETF waits for the next N-PORT quarter."""
    etfs = {(t, s) for t, s, _ in _history_series(_with_old_series(_spine_etfs()))}
    if not etfs:
        return False
    live = dirty._live_rows(KIND, f"SELECT DISTINCT etf_ticker, series_id FROM {TABLE} "
                                  f"UNION SELECT DISTINCT etf_ticker, series_id FROM {HISTORY}")
    return bool(live) and not set(live) <= etfs


def _mixed_series() -> set[str]:
    """The series whose newest N-CEN filing (over the held ``sec/ncen`` quarters) is an ETF's and lists both a listed
    and an unlisted share class (#1891): the ETF is one class of a series that has mutual-fund classes too. Empty
    with no N-CEN Parquet or no ``class.parquet`` yet (a quarter typed before #1891), so nothing is split."""
    series = [f for _, f in partitions(ncen.parquet_dir(), "quarter")]
    classes = ncen.class_files()
    if not series or not classes:
        return set()
    con = base.scratch_con()
    try:
        rows = con.execute(f"""
            WITH n AS (SELECT series_id, accession, is_etf
                       FROM read_parquet([{', '.join(base.sql_path(f) for f in series)}], union_by_name = true)
                       WHERE series_id IS NOT NULL
                       QUALIFY row_number() OVER (PARTITION BY series_id
                                                  ORDER BY filing_date DESC NULLS LAST, accession DESC) = 1),
                 c AS (SELECT series_id, accession, listed
                       FROM read_parquet([{', '.join(base.sql_path(f) for f in classes)}], union_by_name = true))
            SELECT n.series_id FROM n JOIN c ON c.series_id = n.series_id AND c.accession = n.accession
            WHERE n.is_etf GROUP BY 1 HAVING bool_or(c.listed) AND bool_or(NOT c.listed)""").fetchall()
    finally:
        con.close()
    return {str(r[0]) for r in rows}


def _ncen_without_classes() -> list[str]:
    """The held N-CEN quarters typed before #1891 (no ``class.parquet``): their filings name no mixed series."""
    return sorted(q for q, f in partitions(ncen.parquet_dir(), "quarter") if not (f.parent / "class.parquet").exists())


def _class_shares(con: duckdb.DuckDBPyConnection, held: list[Path],
                  triples: list[tuple[str, str, int]]) -> None:
    """TEMP ``_np_mixed`` (``etf_ticker``, ``series_id``: the mixed series among ``triples``) and ``_np_share``: per
    report of a mixed series in the ``held`` quarters and per listed ETF class of it, the class's share of the series
    on the report date (#1891), and ``_np_rest`` per report, what the mutual-fund classes hold.

    The ETF's figure is ``spine.etf.shares_x_close`` dated to the report: a Compustat series (``gvkey:iid``) claims
    the ticker when its own newest priced US-dollar day on or before the report date carries it, within
    :data:`SHARE_WINDOW_DAYS`; ``aum`` is that series' shares outstanding times close on its newest such day with a
    share count (``cshoc`` > 0), also within the window; two series claiming one ticker: the larger. ``ratio`` is
    ``aum`` over the report's net assets, ``share`` that capped at 1. ``share`` is 0 before the ETF class's launch
    day (#2095): the first priced day of the Compustat series that carries the ticker on its own newest day, so a
    reused ticker starts at its new owner and a ticker no series carries today has no launch day (share NULL before
    any priced row). On a report whose known shares of two or more listed classes sum above 1, each non-NULL share
    is scaled down to sum 1 (NULL stays NULL; #2095). ``served`` marks the report the tables serve: the history
    quarter's pick over every series (``_history_quarter``'s order, #2095)."""
    mixed = _mixed_series()
    rows = sorted({(t, s) for t, s, _ in triples if s in mixed})
    common.temp_rows(con, "_np_mixed", [("etf_ticker", "TEXT"), ("series_id", "TEXT")],
                     [{"etf_ticker": t, "series_id": s} for t, s in rows])
    common.temp_rows(con, "_np_hist", [("etf_ticker", "TEXT"), ("series_id", "TEXT"), ("prefer", "INTEGER")],
                     [{"etf_ticker": t, "series_id": s, "prefer": p} for t, s, p in triples])
    con.execute("CREATE OR REPLACE TEMP TABLE _np_share (series_id TEXT, accession TEXT, quarter TEXT, "
                "report_date DATE, net_assets DOUBLE, etf_ticker TEXT, aum DOUBLE, aum_day DATE, ratio DOUBLE, "
                "share DOUBLE, served BOOLEAN)")
    funds = [base.sql_path(q / "fund.parquet") for q in held]
    if rows and funds:
        files = secd.files()
        tickers = sorted({t for t, _ in rows})
        # the raw ``tic`` (and its dotted form) is filtered as stored, so the Parquet scan can skip row groups;
        # raw tic is upper case in secd (measured 0 mixed-case rows)
        raw = sorted({v for t in tickers for v in (t, t.replace("-", "."))})
        tic = "replace(upper(tic), '.', '-')"
        empty = ("SELECT NULL::TEXT AS gid, NULL::TEXT AS ticker, NULL::DATE AS datadate, NULL::DOUBLE AS aum "
                 "WHERE false")
        if files:
            src = f"read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true)"
            gids = (f"SELECT DISTINCT gvkey || ':' || iid FROM {src} WHERE {secd.PRICED_USD} "
                    f"AND tic IN ({', '.join(_quote(v) for v in raw)})")
            priced = (f"SELECT gvkey || ':' || iid AS gid, {tic} AS ticker, datadate, "
                      f"CASE WHEN cshoc > 0 THEN prccd * cshoc END AS aum FROM {src} "
                      f"WHERE {secd.PRICED_USD} AND tic IS NOT NULL AND gvkey || ':' || iid IN ({gids})")
        else:
            priced = empty
        con.execute(f"CREATE OR REPLACE TEMP TABLE _np_px AS {priced}")
        all_funds = f"read_parquet([{', '.join(funds)}], union_by_name = true)"
        con.execute(f"""
            INSERT INTO _np_share
            WITH r AS (SELECT DISTINCT f.series_id, f.accession, f.quarter, f.report_date, f.filed, f.net_assets,
                              m.etf_ticker
                       FROM {all_funds} f
                       JOIN _np_mixed m ON m.series_id = f.series_id),
                 g AS (SELECT DISTINCT gid, ticker FROM _np_px),
                 rg AS (SELECT r.*, g.gid FROM r JOIN g ON g.ticker = r.etf_ticker WHERE r.report_date IS NOT NULL),
                 -- each Compustat series' own newest priced day on or before the report, and the ticker it carried
                 lastday AS (SELECT rg.*, p.ticker AS gid_ticker, p.datadate AS claim_day
                             FROM rg ASOF LEFT JOIN _np_px p ON p.gid = rg.gid AND rg.report_date >= p.datadate),
                 claim AS (SELECT * FROM lastday
                           WHERE gid_ticker = etf_ticker
                             AND claim_day >= report_date - INTERVAL {SHARE_WINDOW_DAYS} DAY),
                 counted AS (SELECT c.series_id, c.accession, c.etf_ticker, c.report_date, p.aum,
                                    p.datadate AS aum_day, c.gid
                             FROM claim c ASOF LEFT JOIN (SELECT * FROM _np_px WHERE aum IS NOT NULL) p
                               ON p.gid = c.gid AND c.report_date >= p.datadate),
                 best AS (SELECT series_id, accession, etf_ticker, aum, aum_day FROM counted
                          WHERE aum_day >= report_date - INTERVAL {SHARE_WINDOW_DAYS} DAY
                          QUALIFY row_number() OVER (PARTITION BY series_id, accession, etf_ticker
                                                     ORDER BY aum DESC, gid) = 1),
                 -- #2095: launch day is the first priced day of the series that carry the ticker as of their newest
                 -- day, every such series within the window of the newest one (two lines of one ETF keep the older
                 -- start, Fable r2 F3); a ticker nobody carries today has none
                 holder AS (SELECT gid, ticker, datadate FROM _np_px
                            QUALIFY row_number() OVER (PARTITION BY gid ORDER BY datadate DESC) = 1),
                 owners AS (SELECT gid, ticker, datadate FROM holder
                            QUALIFY datadate >= max(datadate) OVER (PARTITION BY ticker)
                                                - INTERVAL {SHARE_WINDOW_DAYS} DAY),
                 launch AS (SELECT o.ticker, min(p.datadate) AS first_day
                            FROM owners o JOIN _np_px p ON p.gid = o.gid GROUP BY 1),
                 -- #2095: the history's pick for each quarter and ticker, over every series it reads
                 pick AS (SELECT p.quarter, p.series_id, p.accession, e.etf_ticker
                          FROM {all_funds} p JOIN _np_hist e ON e.series_id = p.series_id
                          QUALIFY row_number() OVER (PARTITION BY p.quarter, e.etf_ticker
                                                     ORDER BY e.prefer, p.report_date DESC NULLS LAST, p.filed DESC,
                                                              p.accession DESC) = 1),
                 a AS (SELECT r.*, b.aum, b.aum_day, fd.first_day,
                              CASE WHEN b.aum > 0 AND r.net_assets > 0 THEN b.aum / r.net_assets END AS ratio
                       FROM r LEFT JOIN best b USING (series_id, accession, etf_ticker)
                       LEFT JOIN launch fd ON fd.ticker = r.etf_ticker)
            SELECT series_id, accession, quarter, report_date, net_assets, etf_ticker, aum, aum_day, ratio,
                   CASE WHEN report_date < first_day THEN 0.0
                        WHEN ratio IS NOT NULL THEN least(ratio, 1.0) END AS share,
                   EXISTS (SELECT 1 FROM pick k WHERE k.quarter = a.quarter AND k.series_id = a.series_id
                                                    AND k.accession = a.accession AND k.etf_ticker = a.etf_ticker)
                       AS served
            FROM a""")
        con.execute("DROP TABLE _np_px")
    con.execute("DROP TABLE _np_hist")
    # #2095: two listed classes can each have a share while together claiming more than the whole series
    con.execute("CREATE OR REPLACE TEMP TABLE _np_total AS "
                "SELECT series_id, accession, sum(share) AS total FROM _np_share WHERE share IS NOT NULL "
                "GROUP BY 1, 2 HAVING sum(share) > 1.0")
    con.execute("UPDATE _np_share SET share = share / t.total FROM _np_total t "
                "WHERE _np_share.series_id = t.series_id AND _np_share.accession = t.accession "
                "AND _np_share.share IS NOT NULL")
    con.execute("DROP TABLE _np_total")
    con.execute("""CREATE OR REPLACE TEMP TABLE _np_rest AS
                   SELECT series_id, accession,
                          -- shares scaled to sum 1 can sum to 1 - 2^-53: no dust mutual-fund part (Fable r3 F2)
                          CASE WHEN bool_and(share IS NOT NULL) THEN CASE WHEN sum(share) > 1.0 - 1e-9 THEN 0.0
                                                               ELSE 1.0 - sum(share) END END AS rest
                   FROM _np_share GROUP BY 1, 2""")


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _share_issues(ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> None:
    """Over the reports the tables serve (``served``): one :data:`SHARE_MISSING` issue per mixed series with one that
    has no ETF class share, one :data:`SHARE_CAPPED` issue per series whose ETF class came out more than
    :data:`SHARE_CAP_SLACK` above the whole series (a wrong Compustat match looks like that) or whose listed
    classes' known shares together sum more than that (#2095), and a note with the counts (#1891)."""
    n, missing, capped, early = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE share IS NULL), count(*) FILTER (WHERE ratio > 1.0), "
        "count(*) FILTER (WHERE share = 0.0) FROM _np_share WHERE served").fetchone()
    series, two = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE n > 1) FROM "
        "(SELECT series_id, count(DISTINCT etf_ticker) AS n FROM _np_mixed GROUP BY 1)").fetchone()
    note = (f"{LABEL}: {series} mixed series, {n} reports split by the ETF class's share ({missing} without a share, "
            f"served whole; {capped} capped at 1; {early} before the ETF class was priced, served as mutual funds)")
    if two:
        note += f"; {two} series with more than one listed ETF class, each served its own share"
    unclassed = _ncen_without_classes()
    if unclassed:
        note += f"; N-CEN quarters with no class list (typed before #1891): {', '.join(unclassed)}"
    ctx.notes.append(note)
    for s, t, k, total, last in con.execute("""
            SELECT series_id, string_agg(DISTINCT etf_ticker ORDER BY etf_ticker) FILTER (WHERE share IS NULL),
                   count(*) FILTER (WHERE share IS NULL), count(*),
                   max(report_date) FILTER (WHERE share IS NULL)
            FROM _np_share WHERE served GROUP BY 1 HAVING count(*) FILTER (WHERE share IS NULL) > 0
            ORDER BY 1""").fetchall():
        ctx.issue(SHARE_MISSING, s, f"{t}: {k} of {total} served reports have no ETF class share (newest {last}); "
                                    f"served whole as the ETF's")
    for s, t, day, ratio in con.execute(f"""
            WITH p AS (
                SELECT series_id, accession, etf_ticker, report_date, ratio, share,
                       sum(ratio) OVER (PARTITION BY series_id, accession) AS total_ratio,
                       sum(CASE WHEN ratio IS NOT NULL AND share > 0 THEN least(ratio, 1.0) ELSE 0.0 END)
                           OVER (PARTITION BY series_id, accession) AS capped_total
                FROM _np_share WHERE served)
            SELECT series_id, etf_ticker, report_date, total_ratio FROM p
            WHERE (ratio > 1.0 + {SHARE_CAP_SLACK} AND share > 0)
               OR capped_total > 1.0 + {SHARE_CAP_SLACK}
            QUALIFY row_number() OVER (PARTITION BY series_id ORDER BY report_date DESC, etf_ticker) = 1
            ORDER BY 1""").fetchall():
        ctx.issue(SHARE_CAPPED, s, f"{t}: its Compustat shares x close is {ratio:.3f} x the series' net assets on "
                                   f"{day} (newest such report); capped at the whole series, no mutual-fund part")


#: The ETF class's multiplier of a holding's figures: 1 for a pure ETF series (no ``_np_share`` row), the class's
#: share for a mixed one, NULL for a mixed report with no share (the figures then stay whole). ``s`` is the holding's
#: ``_np_share`` row, joined on the series, the accession and the ETF ticker.
_ETF_SHARE = "CASE WHEN s.series_id IS NULL THEN 1.0 ELSE s.share END"


def _text(col: str) -> str:
    return f"nullif(trim({col}), '')"


def _fund_sql(quarter: str, fetched_at: float, run_id: str | None) -> str:
    day = sec13f_sets._day
    return f"""
        WITH s AS (SELECT * FROM z_submission
                   QUALIFY row_number() OVER (PARTITION BY trim(ACCESSION_NUMBER) ORDER BY rowid) = 1),
             r AS (SELECT * FROM z_registrant
                   QUALIFY row_number() OVER (PARTITION BY trim(ACCESSION_NUMBER) ORDER BY rowid) = 1)
        SELECT '{quarter}' AS quarter, trim(f.ACCESSION_NUMBER) AS accession,
               CAST(TRY_CAST(trim(r.CIK) AS BIGINT) AS VARCHAR) AS cik, {_text('r.REGISTRANT_NAME')} AS registrant,
               {_text('f.SERIES_ID')} AS series_id, {_text('f.SERIES_NAME')} AS series_name,
               upper({_text('s.SUB_TYPE')}) AS form, {day('s.FILING_DATE')} AS filed,
               {day('s.REPORT_ENDING_PERIOD')} AS period_end, {day('s.REPORT_DATE')} AS report_date,
               {sec13f_sets.num('f.TOTAL_ASSETS')} AS total_assets, {sec13f_sets.num('f.NET_ASSETS')} AS net_assets,
               CAST({float(fetched_at)!r} AS DOUBLE) AS fetched_at, {f"'{run_id}'" if run_id else 'NULL'} AS run_id
        FROM z_fund_reported_info f
        LEFT JOIN s ON trim(s.ACCESSION_NUMBER) = trim(f.ACCESSION_NUMBER)
        LEFT JOIN r ON trim(r.ACCESSION_NUMBER) = trim(f.ACCESSION_NUMBER)
        ORDER BY accession"""


# #1981 (avo 8 Dec 2026, option A): a local foreign listing is named after the company's US line. Words a name
# check skips: connectors and the Spanish and Indonesian legal-form words the company key keeps.
_NAME_STOP = {"sab", "cia", "tbk", "del", "des", "and", "de", "of", "do", "da", "y", "e"}
# A spine ticker's LEI from the funds' own reports counts once this many lines of its CUSIP report it.
LOCAL_MIN_LINES = 3


def _name_words(name: str | None) -> set[str]:
    return {w for w in private_names.company_key(name).split() if w not in _NAME_STOP}


def _same_company(fund_name: str | None, spine_name: str | None) -> bool:
    """Every word of the fund's name is in the spine's, or the two share two words (#1981). An LEI a fund typed wrong
    names another company -- Wal-Mart de Mexico under Walmart's LEI, ORION Holdings under Otter Tail's -- and a
    subsidiary or a sister company shares one word at most (Walmart de Mexico / Walmart, Toyota Industries / Toyota
    Motor). A translated name fails too (NTT, FEMSA): left unnamed, never named wrong."""
    a, b = _name_words(fund_name), _name_words(spine_name)
    return bool(a and b) and (a <= b or len(a & b) >= 2)


def _local_listings(con: duckdb.DuckDBPyConnection, holdings: Path, names: dict[str, str]) -> list[dict]:
    """``[{isin, ticker}]``: each non-US ISIN of the newest quarter's long equity that the spine does not hold
    (``_np_isin_at``), named after the one spine ticker of the same legal entity (#1981, avo 8 Dec 2026 option A:
    TSMC's ``TW0002330008`` is TSM, SK hynix's ``KR7000660001`` is SKHY; $1.96T of 2026q3's ETF rows were local
    listings, about $0.34T of them have a US line in the spine).

    The holding's LEI is GLEIF's for the ISIN (``gleif/lei``'s newest Parquet), else the one most of the funds'
    lines of that ISIN report (more than half). A spine ticker's LEI is GLEIF's for its in-force ISIN, or the one
    more than half of its CUSIP's lines report, at least :data:`LOCAL_MIN_LINES` of them. An LEI two spine tickers
    carry (PBR and PBR-A) names neither, and the fund's name must fit the spine's (:func:`_same_company`).

    shortcut: the map is today's (the newest quarter's lines, GLEIF's newest file) and names every quarter of the
    history with an open period; a US line listed later still names older quarters. Upgrade to dated periods if a
    company's US line is seen to change."""
    gleif_sql = _gleif_sql()
    rows = con.execute(f"""
        WITH h AS (SELECT upper(trim(h.isin)) AS isin, h.cusip, h.issuer_lei AS lei, h.issuer_name
                   FROM read_parquet({base.sql_path(holdings)}) h WHERE {LONG_EQUITY}),
             g AS ({gleif_sql}),
             spine_lei AS (
                 SELECT g.lei, i.ticker FROM _np_isin i JOIN g USING (isin)
                 UNION
                 SELECT lei, ticker FROM (
                     SELECT c.ticker, h.lei, count(*) AS n, sum(count(*)) OVER (PARTITION BY c.ticker) AS total
                     FROM h JOIN _np_cusip c USING (cusip) WHERE length(h.lei) = 20 GROUP BY 1, 2)
                 WHERE n >= {LOCAL_MIN_LINES} AND 2 * n > total),
             lei_ticker AS (SELECT lei, min(ticker) AS ticker FROM spine_lei GROUP BY 1
                            HAVING count(DISTINCT ticker) = 1),
             fund_lei AS (SELECT isin, lei FROM (
                              SELECT isin, lei, count(*) AS n, sum(count(*)) OVER (PARTITION BY isin) AS total
                              FROM h WHERE isin IS NOT NULL AND length(lei) = 20 GROUP BY 1, 2)
                          WHERE 2 * n > total),
             held AS (SELECT isin, mode(issuer_name) AS issuer_name FROM h WHERE length(isin) = 12 GROUP BY 1)
        SELECT x.isin, l.ticker, x.issuer_name
        FROM held x LEFT JOIN g USING (isin) LEFT JOIN fund_lei f USING (isin)
        JOIN lei_ticker l ON l.lei = coalesce(g.lei, f.lei)
        WHERE x.isin NOT LIKE 'US%' AND x.isin NOT IN (SELECT isin FROM _np_isin_at WHERE isin IS NOT NULL)
        ORDER BY x.isin""").fetchall()
    return [{"isin": i, "ticker": t} for i, t, n in rows if _same_company(n, names.get(t))]


def _gleif_sql() -> str:
    """``(isin, lei)`` of ``gleif/lei``'s newest Parquet, one LEI per ISIN: an ISIN GLEIF gives two LEIs is left to
    the funds' own; no Parquet, no row."""
    g = partitions(gleif.parquet_dir(), "date")[-1:]
    return (f"SELECT upper(isin) AS isin, min(lei) AS lei FROM read_parquet({base.sql_path(g[0][1])}) "
            f"GROUP BY 1 HAVING count(DISTINCT lei) = 1" if g
            else "SELECT NULL::TEXT AS isin, NULL::TEXT AS lei WHERE false")


def _stocks(con: duckdb.DuckDBPyConnection) -> None:
    """Temp table ``_np_stock (ticker, company, typed, listed, stock)`` (#3018): per spine ticker its registrant (the
    SEC's CIK) and its company's stock. A listed stock (``typed``, :data:`STOCK_TYPES`) is its own. Any other ticker
    takes the registrant's: a typed stock (a listed one before one over the counter: HBCYF is HSBC, and Nissan's NSANY,
    with none listed, is NSANF, #3155), else a listed untyped name, the first by ticker; NULL where the
    registrant has none. T-Mobile's bonds and its listed notes carry the CUSIP-6 of T-Mobile USA, TMUS another, and the
    CIK is what ties the two."""
    common.temp_rows(con, "_np_listing", [("ticker", "TEXT"), ("cik", "TEXT"), ("security_type", "TEXT"),
                                          ("tier", "TEXT")], common.spine_listings())
    stock, never = (", ".join(f"'{t}'" for t in sorted(types)) for types in (STOCK_TYPES, NOT_STOCK_TYPES))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _np_stock AS
        WITH s AS (SELECT ticker, coalesce(cik, ticker) AS company,
                          coalesce(security_type IN ({stock}), false) AS typed,
                          coalesce(security_type IN ({never}), false) AS never,
                          coalesce(tier IN {LISTED_TIERS}, false) AS listed FROM _np_listing),
             r AS (SELECT company, first(ticker ORDER BY typed DESC, listed DESC, ticker) AS ticker
                   FROM s WHERE typed OR (listed AND NOT never) GROUP BY company)
        SELECT s.ticker, s.company, s.typed, s.listed,
               CASE WHEN s.typed AND s.listed THEN s.ticker ELSE r.ticker END AS stock
        FROM s LEFT JOIN r ON r.company = s.company""")
    con.execute("DROP TABLE _np_listing")


def _stock_of(keyed: str) -> str:
    """SQL ``(key, stock)`` over ``keyed``'s ``(key, ticker)``, an issuer's number (a CUSIP-6 or an LEI) and each spine
    ticker that carries it: the company's stock (``_np_stock``) by the stocks among them, else by the rest. Two share
    classes are one company and the first by ticker names it (GOOG for GOOGL). Tickers of two registrants give no
    stock."""
    return f"""
        SELECT key, first(stock ORDER BY listed DESC, stock) AS stock
        FROM (SELECT k.key, s.*, bool_or(s.typed) OVER (PARTITION BY k.key) AS has_stock
              FROM ({keyed}) k JOIN _np_stock s USING (ticker))
        WHERE typed OR NOT has_stock GROUP BY key
        HAVING count(DISTINCT company) = 1"""


def _foreign_leis(con: duckdb.DuckDBPyConnection, holdings: Path) -> list[dict]:
    """``[{lei, ticker}]``: the LEIs the funds' equity lines give a ticker although they are another company's (#3155:
    three of five lines of LFAC, a new SPAC, carry Landsea Homes' LEI, and its bonds stood under LFAC). GLEIF says so
    when none of the LEI's ISINs holds an issuer number the ticker ever had, and neither GLEIF's name for the LEI nor
    the funds' name for its other lines fits the spine's. Each alone is not enough: GLEIF keeps an old name for years
    (72 tickers with bonds, Labcorp's $19.8bn among them) and lists only some ISINs. So a ticker with no spine name keeps
    its LEI, and so does a pair that GLEIF's own ISIN list gives (``_lei_tickers``): that ties the LEI to the security,
    whatever the names say. A translated name fits where its first word stays: IRSA Inversiones y Representaciones is IRSA
    Investments & Representations, whose bonds before 2022q4 carry an LEI and no CUSIP (#3460). A one-word company fits
    every longer name with that word, a subsidiary's most often: measured on 2026q3 (#3171), asking for more took QXO its
    $2.2bn of bonds and Avantor its $0.8bn, and found no wrong LEI."""
    g = partitions(gleif.parquet_dir(), "date")[-1:]
    if not g:
        return []
    names = common.spine_names()
    numbers: dict[str, set[str]] = {}
    for c, t in con.execute("SELECT left(cusip, 6), ticker FROM _np_cusip UNION SELECT left(cusip, 6), ticker "
                            "FROM _np_cusip_at").fetchall():
        numbers.setdefault(t, set()).add(c)
    rows = con.execute(f"""
        WITH h AS (SELECT h.cusip, h.issuer_lei AS lei, h.issuer_name, c.ticker,
                          {LONG_EQUITY} AS equity
                   FROM read_parquet({base.sql_path(holdings)}) h LEFT JOIN _np_cusip c USING (cusip)
                   WHERE length(h.issuer_lei) = 20),
             t AS (SELECT DISTINCT lei, ticker FROM h WHERE equity AND ticker IS NOT NULL),
             l AS (SELECT lei, min(legal_name) AS name, list(DISTINCT substr(isin, 3, 6)) AS numbers
                   FROM read_parquet({base.sql_path(g[0][1])}) GROUP BY 1),
             o AS (SELECT t.lei, t.ticker, mode(h.issuer_name) AS name FROM t JOIN h USING (lei)
                   WHERE h.ticker IS DISTINCT FROM t.ticker GROUP BY ALL)
        SELECT t.lei, t.ticker, l.name, l.numbers, o.name FROM t JOIN l USING (lei) LEFT JOIN o USING (lei, ticker)
        """).fetchall()

    def fits(name: str | None, ticker: str) -> bool:
        own = names.get(ticker)
        # the company's own first word is enough to keep the LEI: a translated name can share no more (IRSA, #3460). An
        # initial is no word: the "a" of A. O. Smith stands in every "... S.A."
        first = {w for w in private_names.company_key(own).split()[:1] if len(w) > 1}
        return (not _name_words(name) or not own or _same_company(name, own) or _same_company(own, name)
                or bool(first & _name_words(name)))
    # with no other line held there is no bond to name wrong, and no second name to judge by
    return [{"lei": lei, "ticker": t} for lei, t, legal, nums, other in rows
            if other and not numbers.get(t, set()) & set(nums) and not fits(legal, t) and not fits(other, t)]


def _lei_tickers(con: duckdb.DuckDBPyConnection, holdings: Path) -> None:
    """Temp table ``_np_lei (lei, ticker, stock, one_stock)``: a spine ticker's LEI, as :func:`_local_listings` reads
    it -- GLEIF's for its in-force ISIN, or the one more than half of its CUSIP's long-equity lines report, at least
    :data:`LOCAL_MIN_LINES` of them. ``ticker`` is the LEI's one ticker, NULL where two carry it (#1925); ``stock`` is
    its company's stock (:func:`_stock_of`, #3018), ``one_stock`` the same where one ticker carries the LEI. An LEI that
    is another company's (:func:`_foreign_leis`) names nothing. shortcut: today's map, the newest quarter's lines, used
    for every quarter."""
    common.temp_rows(con, "_np_foreign", [("lei", "TEXT"), ("ticker", "TEXT")], _foreign_leis(con, holdings))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _np_lei AS
        WITH h AS (SELECT h.cusip, h.issuer_lei AS lei FROM read_parquet({base.sql_path(holdings)}) h
                   WHERE {LONG_EQUITY}),
             g AS ({_gleif_sql()}),
             spine_lei AS (
                 SELECT g.lei, i.ticker FROM _np_isin i JOIN g USING (isin) WHERE NOT i.local
                 UNION
                 SELECT lei, ticker FROM (
                     SELECT c.ticker, h.lei, count(*) AS n, sum(count(*)) OVER (PARTITION BY c.ticker) AS total
                     FROM h JOIN _np_cusip c USING (cusip) WHERE length(h.lei) = 20 GROUP BY 1, 2)
                 WHERE n >= {LOCAL_MIN_LINES} AND 2 * n > total
                   AND (lei, ticker) NOT IN (SELECT (lei, ticker) FROM _np_foreign)),
             one AS (SELECT lei, CASE WHEN count(DISTINCT ticker) = 1 THEN min(ticker) END AS ticker
                     FROM spine_lei GROUP BY 1)
        SELECT one.lei, one.ticker, s.stock, CASE WHEN one.ticker IS NOT NULL THEN s.stock END AS one_stock FROM one
        LEFT JOIN ({_stock_of("SELECT lei AS key, ticker FROM spine_lei")}) s ON s.key = one.lei""")


def _parent_leis(con: duckdb.DuckDBPyConnection) -> None:
    """Temp table ``_np_parent (lei, parent_lei, kind, start_date, until)`` (#1925) from ``gleif/lei``'s
    ``parent.parquet``: each child LEI's one ACTIVE ultimate (``IS_ULTIMATELY_CONSOLIDATED_BY``,
    ``kind = 'ultimate'``) or direct (``IS_DIRECTLY_CONSOLIDATED_BY``, ``kind = 'direct'``) parent, with the first
    relationship period's start date; a child two parents of one kind claim has no row, and no
    ``parent.parquet`` makes an empty table. A child's rows are those of the newest file that has any: GLEIF leaves an
    LEI out while it moves to another issuer (TD Securities, 31 Dec 2026, #3465). One that the newest file leaves out
    names the reports up to the day it was last seen (``until``) and no later one. shortcut: that file's ACTIVE
    statuses only; an inactive relationship names no quarter."""
    files = partitions(gleif.parquet_dir(), "date", "parent.parquet")
    if not files:
        con.execute("CREATE OR REPLACE TEMP TABLE _np_parent (lei TEXT, parent_lei TEXT, kind TEXT, "
                    "start_date DATE, until DATE)")
        return
    rows = " UNION ALL ".join(f"SELECT DATE '{day}' AS seen, upper(trim(child_lei)) AS lei, parent_lei, "
                              f"relationship_type, relationship_status, start_date "
                              f"FROM read_parquet({base.sql_path(path)})" for day, path in files)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _np_parent AS
        WITH a AS ({rows}),
             last AS (SELECT lei, max(seen) AS seen FROM a GROUP BY lei),
             r AS (
            SELECT lei, upper(trim(a.parent_lei)) AS parent_lei,
                   CASE upper(trim(a.relationship_type))
                       WHEN 'IS_ULTIMATELY_CONSOLIDATED_BY' THEN 'ultimate'
                       WHEN 'IS_DIRECTLY_CONSOLIDATED_BY' THEN 'direct' END AS kind, a.start_date,
                   CASE WHEN seen < DATE '{files[-1][0]}' THEN seen ELSE DATE '9999-12-31' END AS until
            FROM a JOIN last USING (lei, seen)
            WHERE upper(trim(a.relationship_status)) = 'ACTIVE'
              AND upper(trim(a.relationship_type)) IN ('IS_ULTIMATELY_CONSOLIDATED_BY',
                                                       'IS_DIRECTLY_CONSOLIDATED_BY'))
        SELECT lei, min(parent_lei) AS parent_lei, kind, min(start_date) AS start_date, min(until) AS until
        FROM r WHERE kind IS NOT NULL
        GROUP BY lei, kind HAVING count(DISTINCT parent_lei) = 1""")


def _debt_sql(quarter: str, holdings: Path) -> str:
    """One row per holding with a ``DEBT_SECURITY`` row (#1925): its maturity, coupon type, rate, default mark and
    whether it converts (mandatory or contingent), keyed by accession and holding id like ``swaps.parquet``."""
    def yes(col: str) -> str:
        return f"coalesce({sec13f_sets.flag(col)}, false)"        # a blank is "not flagged" here, not unknown
    return f"""
        SELECT '{quarter}' AS quarter, h.accession, trim(d.HOLDING_ID) AS holding_id,
               {sec13f_sets._day('d.MATURITY_DATE')} AS maturity, {_text('d.COUPON_TYPE')} AS coupon_type,
               {sec13f_sets.num('d.ANNUALIZED_RATE')} AS rate, {yes('d.IS_DEFAULT')} AS is_default,
               {yes('d.IS_CONVTIBLE_MANDATORY')} OR {yes('d.IS_CONVTIBLE_CONTINGENT')} AS convertible
        FROM z_debt_security d
        JOIN (SELECT accession, holding_id FROM read_parquet({base.sql_path(holdings)})) h
          ON h.holding_id = trim(d.HOLDING_ID)
        ORDER BY h.accession, holding_id"""


def _load_debt(con: duckdb.DuckDBPyConnection, raw: Path, tmp: Path, notes: list[str]) -> None:
    """``z_debt_security`` from the zip, or empty where a set has no such member (the tests' small sets)."""
    with zipfile.ZipFile(raw) as z:
        held = any(m.upper().rsplit("/", 1)[-1] == DEBT_MEMBER + ".TSV" for m in z.namelist())
    if held:
        sec13f_sets._load(con, raw, tmp, raw.name, notes, (DEBT_MEMBER,), {DEBT_MEMBER: DEBT_COLUMNS[1:]}, LABEL)
    else:
        con.execute(f"CREATE TABLE z_debt_security ({', '.join(c + ' VARCHAR' for c in DEBT_COLUMNS)})")


def _holdings_sql(quarter: str) -> str:
    cusip = "upper(trim(h.ISSUER_CUSIP))"
    return f"""
        WITH i AS (SELECT trim(HOLDING_ID) AS holding_id, min({_text('IDENTIFIER_ISIN')}) AS isin,
                          min(upper({_text('IDENTIFIER_TICKER')})) AS ticker
                   FROM z_identifiers GROUP BY 1)
        SELECT '{quarter}' AS quarter, trim(h.ACCESSION_NUMBER) AS accession, trim(h.HOLDING_ID) AS holding_id,
               {_text('h.ISSUER_NAME')} AS issuer_name, {_text('h.ISSUER_TITLE')} AS issuer_title,
               {_text('h.ISSUER_LEI')} AS issuer_lei,
               CASE WHEN regexp_full_match({cusip}, '[0-9A-Z]{{9}}') AND {cusip} <> '000000000' THEN {cusip} END
                   AS cusip,
               i.isin, i.ticker, {sec13f_sets.num('h.BALANCE')} AS balance, {_text('h.UNIT')} AS unit,
               {_text('h.CURRENCY_CODE')} AS currency, {sec13f_sets.num('h.CURRENCY_VALUE')} AS currency_value,
               {sec13f_sets.num('h.PERCENTAGE')} AS pct_of_net_assets, {_text('h.PAYOFF_PROFILE')} AS payoff_profile,
               {_text('h.ASSET_CAT')} AS asset_cat, {_text('h.ISSUER_TYPE')} AS issuer_type,
               {_text('h.INVESTMENT_COUNTRY')} AS country
        FROM z_fund_reported_holding h LEFT JOIN i ON i.holding_id = trim(h.HOLDING_ID)
        ORDER BY accession"""


def _swaps_sql(quarter: str, holdings: Path) -> str:
    """One row per swap holding with exactly one reference (``DESC_REF_OTHER``): an index or a basket says nothing
    about one stock, so it stays out (#1448 version 1). The accession is the holding's, from ``holdings.parquet``."""
    cusip = "upper(trim(r.CUSIP))"
    return f"""
        WITH r AS (SELECT * FROM z_desc_ref_other
                   QUALIFY count(*) OVER (PARTITION BY trim(HOLDING_ID)) = 1)
        SELECT '{quarter}' AS quarter, h.accession, trim(s.HOLDING_ID) AS holding_id,
               {sec13f_sets.num('s.NOTIONAL_AMOUNT')} AS notional, upper({_text('s.CURRENCY_CODE')}) AS currency,
               upper({_text('s.FIXED_OR_FLOATING_RECEIPT')}) AS leg_receipt,
               upper({_text('s.FIXED_OR_FLOATING_PAYMENT')}) AS leg_payment,
               {sec13f_sets.num('s.UNREALIZED_APPRECIATION')} AS unrealized,
               CASE WHEN regexp_full_match({cusip}, '[0-9A-Z]{{9}}') AND {cusip} <> '000000000' THEN {cusip} END
                   AS ref_cusip,
               upper({_text('r.ISIN')}) AS ref_isin, upper({_text('r.TICKER')}) AS ref_ticker,
               {_text('r.ISSUER_NAME')} AS ref_name
        FROM z_nonforeign_exchange_swap s JOIN r ON trim(r.HOLDING_ID) = trim(s.HOLDING_ID)
        JOIN read_parquet({base.sql_path(holdings)}) h ON h.holding_id = trim(s.HOLDING_ID)
        ORDER BY h.accession, holding_id"""


def _private_sql(quarter: str) -> str:
    """One row per holding the fund marks at fair-value level 3 or calls restricted (#1674): the two marks, keyed by
    accession and holding id, so a reader joins ``holdings.parquet`` for the name, title, category and value. Every
    other holding stays out, which keeps the file small (level 1 and 2 are most of the 5.6M rows)."""
    return f"""
        SELECT * FROM (
            SELECT '{quarter}' AS quarter, trim(ACCESSION_NUMBER) AS accession, trim(HOLDING_ID) AS holding_id,
                   {_text('FAIR_VALUE_LEVEL')} AS fair_value_level,
                   CASE upper({_text('IS_RESTRICTED_SECURITY')}) WHEN 'Y' THEN true WHEN 'N' THEN false END
                       AS is_restricted
            FROM z_fund_reported_holding)
        WHERE fair_value_level = '3' OR is_restricted
        ORDER BY accession, holding_id"""


def _swap_kind(receipt: str, payment: str) -> str:
    """SQL: what a swap is by its legs (measured on 2026q3, the plan of #1448): a ``FIXED`` leg is a credit or rate
    swap; one ``OTHER`` and one ``FLOATING`` leg is a total-return swap; anything else is neither."""
    return (f"CASE WHEN 'FIXED' IN ({receipt}, {payment}) THEN 'credit_or_rate' "
            f"WHEN ({receipt} = 'OTHER' AND {payment} = 'FLOATING') OR ({receipt} = 'FLOATING' AND {payment} = 'OTHER') "
            f"THEN 'total_return' ELSE 'other' END")


def _live_rows(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """``{table: live row count}`` for this dataset's two tables, read from the live ownership file; ``{}`` when
    there is no live file yet (a first build has nothing to lose).

    ``SourceError`` when the live file's tables cannot be listed at all. An empty catalog answer must not read as
    "the live file holds neither table": that would be a fail-open, and the one thing this function exists to stop
    is a 0 published over live rows (#1544, Grok xReview round 2 (a)). A live ownership file always holds tables.
    """
    live = serving.live_path(KIND)
    if not live.exists():
        return {}
    con.execute(f"ATTACH {base.sql_path(live)} AS nport_live (READ_ONLY)")
    try:
        known = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables() "
                                           "WHERE database_name = 'nport_live'").fetchall()}
        if not known:
            raise base.SourceError(f"{NAME}: no table of the live ownership file could be listed; refused rather "
                                   f"than served")
        return {t: int(con.execute(f'SELECT count(*) FROM nport_live."{t}"').fetchone()[0])
                for t in SCHEMAS if t in known}
    finally:
        con.execute("DETACH nport_live")


def _refuse_shrink(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, counts: dict[str, int]) -> None:
    """``SourceError`` when this build would serve far fewer rows than the live ownership file holds.

    ``allow_shrink`` on a ``sec/nport`` request relaxes **both** of this dataset's tables, because
    ``base.shrink_scope`` is ``tables`` plus ``feeds`` and :class:`Nport` declares ``tables = (TABLE, HISTORY)``.
    A relaxed table skips ``serving._verify_against_live``'s ``before > 0 and after == 0`` **and** its
    ``MAX_SHRINK`` check -- that is ``swap``'s own contract, a relaxed table "may shrink or empty", and
    ``test_pr220_review_gaps`` holds it, so the shared guard is not the place to fix this. With the flag nothing
    else stands between this build and the 14,014,752 history rows the live file held on 25 Nov 2026.

    Two refusals, both read from the live file rather than from a predicate, because four paths reach 0 -- no typed
    N-PORT quarter, no live spine ETF, no CUSIP map, and a CUSIP map that joins nothing:

    * **any table at 0** while the live file holds rows for it;
    * **the history table past** :data:`serving.MAX_SHRINK` of its live rows. Only the history table: it is
      cumulative over quarters and has no reason to fall, while ``etf_holdings_nport`` legitimately shrinks when a
      long-equity rule or a spine ETF set moves (ownership serving 6 lost about 1.2% of it that way).

    A request that **names** a table in ``allow_shrink_tables`` means that table, so it is left alone; the broad
    ``allow_shrink: true`` is not a request to empty either of these (#1544).
    """
    live, named = _live_rows(con), set(getattr(ctx, "shrink_tables", ()) or ())
    refused = []
    for table, built in sorted(counts.items()):
        held = live.get(table)
        if not held or table in named:
            continue
        if not built:
            refused.append(f"{table}: 0 built, {held:,} live")
        elif table == HISTORY and built < held * (1 - serving.MAX_SHRINK):
            refused.append(f"{table}: {built:,} built, {held:,} live, past the "
                           f"{serving.MAX_SHRINK:.0%} the swap allows")
    if refused:
        raise base.SourceError(f"{NAME}: refused rather than served -- {'; '.join(refused)}. A shrink that is "
                               f"meant names its table in allow_shrink_tables.")


class Nport:
    name = NAME
    kind = KIND
    providers = (sec.PROVIDER,)
    tables = (TABLE, HISTORY, SWAPS, PRIVATE, MF, MF_TICKER, DEBT)
    feeds: tuple[str, ...] = ()       # it serves its own table; no 13F table is built from its rows
    cadence = "monthly"
    backfill_needs_from = False
    parquet_reads = ("sec/ncen",)     # #1891: N-CEN's class list says which series are mixed (dirty.read_dirs)
    starts_by_hand = True             # the first run is a 440 MB request: avo's written word first (#354 C3)
    heavy = True

    def rules_state(self) -> str:
        """The company-key rules ``fund_private_holding`` is summed by (#3023)."""
        return private_names.rules_state()

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        sec13f_sets._clear_scratch(ctx, SUB, LABEL)
        pacer = sec.Pacer(ctx)
        sets = sec13f_sets.listed(ctx, pacer, index_url(), SUFFIX, LABEL)
        name = max(sets, key=lambda n: (sets[n][1], n))
        path = sec13f_sets.raw_path(name, SUB)
        if path.exists():
            ctx.notes.append(f"{LABEL} data set {name}: held" + ("" if typed(name) else ", typed now"))
            return [] if typed(name) else [path]
        ctx.pending.setdefault(NAME, []).append(name)
        return [_download(ctx, pacer, name, sets[name][2])]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Without a first day: the daily rule, the newest quarter only (decision G). With one (``--from``, C7):
        every listed quarter whose filing window reaches ``start``, oldest first, at most
        :data:`MAX_SETS_PER_RUN` a run and only while the raw disk keeps :data:`MIN_FREE_SETS` free. A set already
        held and typed is skipped, so a stopped run resumes; a set held raw is typed without being asked again."""
        if start is None:
            self.to_parquet_all(ctx, self.fetch(ctx, end))
            return
        sec13f_sets._clear_scratch(ctx, SUB, LABEL)
        pacer = sec.Pacer(ctx)
        sets = sec13f_sets.listed(ctx, pacer, index_url(), SUFFIX, LABEL)
        wanted = sorted((n for n, (first, last, _) in sets.items() if last >= start and first <= end),
                        key=lambda n: (sets[n][0], n))
        todo = [n for n in wanted if not typed(n)]
        ctx.notes.append(f"{LABEL} history: {len(wanted)} listed quarter(s) from {start} to {end}, "
                         f"{len(wanted) - len(todo)} already typed, {len(todo)} to go")
        for name in todo[:MAX_SETS_PER_RUN]:
            path = sec13f_sets.raw_path(name, SUB)
            if not path.exists():
                free = shutil.disk_usage(raw_dir_for_free()).free
                if free < MIN_FREE_SETS:
                    ctx.notes.append(f"{LABEL} history: stopped before {name}, "
                                     f"{free / 2**30:.1f} GiB free and a quarter needs "
                                     f"{MIN_FREE_SETS / 2**30:.0f} GiB")
                    ctx.issue("no_space", name, f"{free / 2**30:.1f} GiB free on the raw disk")
                    return
                ctx.pending.setdefault(NAME, []).append(name)
                path = _download(ctx, pacer, name, sets[name][2])
            self.to_parquet(ctx, path)
        left = len(todo) - min(len(todo), MAX_SETS_PER_RUN)
        if left:
            ctx.notes.append(f"{LABEL} history: {left} quarter(s) left, the next run takes them")

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        if base.raw_only():
            ctx.notes.append(f"{LABEL} data set {raw.name}: raw only, the zip is kept and not typed")
            return []
        quarter = quarter_of(raw.name)
        folder = parquet_dir() / f"quarter={quarter}"
        if (folder / "fund.parquet").exists() and (folder / "holdings.parquet").exists():
            return self._side_files(ctx, raw, folder)     # typed before #1448 or #1674: the missing side files only
        meta = sec13f_sets._meta(raw)
        info = base.read_raw_json(meta) if meta.exists() else {}
        with tempfile.TemporaryDirectory(dir=serving.scratch_dir(raw.parent.name, raw.parent),
                                         prefix=sec13f_sets.SCRATCH) as tmp:
            con = serving.connect_scratch_file(Path(tmp) / "set.duckdb", MEMORY_LIMIT)
            try:
                con.execute("SET threads = 2")
                sec13f_sets._load(con, raw, Path(tmp), raw.name, ctx.notes, MEMBERS + SWAP_MEMBERS,
                                  {**OPTIONAL, **SWAP_OPTIONAL,
                                   "FUND_REPORTED_HOLDING": OPTIONAL["FUND_REPORTED_HOLDING"]
                                   + PRIVATE_OPTIONAL["FUND_REPORTED_HOLDING"]}, LABEL)
                # The fund file last: it is the "typed" mark (``typed``), so a run killed between the two types again.
                out = [base.write_parquet(con, _holdings_sql(quarter), folder / "holdings.parquet")]
                out.append(base.write_parquet(con, _swaps_sql(quarter, out[0]), folder / "swaps.parquet"))
                out.append(base.write_parquet(con, _private_sql(quarter), folder / "private.parquet"))
                _load_debt(con, raw, Path(tmp), ctx.notes)
                out.append(base.write_parquet(con, _debt_sql(quarter, out[0]), folder / "debt.parquet"))
                out += [base.write_parquet(con, _fund_sql(quarter, info.get("fetched_at") or raw.stat().st_mtime,
                                                         info.get("run_id") or ctx.run_id), folder / "fund.parquet")]
                n_fund, n_hold, no_cusip = con.execute(
                    f"SELECT (SELECT count(*) FROM read_parquet({base.sql_path(out[-1])})), count(*), "
                    f"count(*) FILTER (WHERE cusip IS NULL) FROM read_parquet({base.sql_path(out[0])})").fetchone()
            finally:
                con.close()
        ctx.notes.append(f"{LABEL} data set {raw.name}: {n_fund} series filings, {n_hold} holdings "
                         f"({no_cusip} without a CUSIP)")
        return out

    @staticmethod
    def _side_files(ctx: base.RunContext, raw: Path, folder: Path) -> list[Path]:
        """The side files a quarter whose holdings are typed already lacks: ``swaps.parquet`` from the two swap
        members (#1448), ``private.parquet`` from the holdings member (#1674), ``debt.parquet`` from
        ``DEBT_SECURITY`` (#1925). ``holdings.parquet`` is not written again, and a side file already there is
        kept."""
        quarter = quarter_of(raw.name)
        want = [f for f in SIDE_FILES if not (folder / f).exists()]
        if not want:
            return []
        members = (SWAP_MEMBERS if "swaps.parquet" in want else ()) + \
            (("FUND_REPORTED_HOLDING",) if "private.parquet" in want else ())
        out = []
        with tempfile.TemporaryDirectory(dir=serving.scratch_dir(raw.parent.name, raw.parent),
                                         prefix=sec13f_sets.SCRATCH) as tmp:
            con = serving.connect_scratch_file(Path(tmp) / "side.duckdb", MEMORY_LIMIT)
            try:
                con.execute("SET threads = 2")
                if members:
                    sec13f_sets._load(con, raw, Path(tmp), raw.name, ctx.notes, members,
                                      {**SWAP_OPTIONAL, **PRIVATE_OPTIONAL}, LABEL)
                if "debt.parquet" in want:
                    _load_debt(con, raw, Path(tmp), ctx.notes)
                hold = folder / "holdings.parquet"
                sqls = {"swaps.parquet": (lambda: _swaps_sql(quarter, hold), "single-reference swaps"),
                        "private.parquet": (lambda: _private_sql(quarter), "level-3 or restricted holdings"),
                        "debt.parquet": (lambda: _debt_sql(quarter, hold), "debt securities")}
                for f in want:
                    sql, what = sqls[f]
                    out.append(base.write_parquet(con, sql(), folder / f))
                    n = con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(out[-1])})").fetchone()[0]
                    ctx.notes.append(f"{LABEL} data set {raw.name}: {n} {what}")
            finally:
                con.close()
        return out

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def dirty(self, ctx: base.RunContext):
        """Clean when none of its Parquet changed since the live file was built and every ``(etf_ticker, series_id)``
        the live tables serve is one the build would read (:func:`_history_series`, so an older series the history
        keeps is not stale on every run); else the tables are built whole (ticker plan PR 4: the spine
        renamed SPLG to SPYM and both stayed served)."""
        changed = getattr(ctx, "changed", None)
        # #1891: a new N-CEN class list can make a series mixed; parquet_reads puts its Parquet in ``changed``
        roots = (parquet_dir().resolve(), ncen.parquet_dir().resolve())
        if (changed is not None and not any(r in Path(p).resolve().parents for p in changed for r in roots)
                and not _stale_etfs()):
            return dirty.CLEAN
        return dirty.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        plan = getattr(ctx, "incremental", None)
        if (plan is not None and all(common.has_table(con, t) for t in SCHEMAS)
                and plan.dirty.get(NAME, dirty.ALL).clean):
            return {t: common.count(con, t) for t in SCHEMAS}
        for t in SCHEMAS:
            con.execute(f"DROP TABLE IF EXISTS {t}")
        held = sorted(f for f in parquet_dir().glob("quarter=*") if (f / "fund.parquet").exists()
                      and (f / "holdings.parquet").exists()) if parquet_dir().exists() else []
        spine = _spine_etfs()
        etfs = _with_old_series(spine)
        cusips = common.spine_cusips() or {}
        if not held or not etfs or not cusips:
            ctx.notes.append(f"{TABLE}: " + ("no typed N-PORT quarter" if not held else "no live spine ETFs or CUSIPs"))
            counts = {t: common.create_table(con, t, s) for t, s in SCHEMAS.items()}
            _refuse_shrink(ctx, con, counts)
            return counts
        # The newest quarter by its set's window (``2026q3`` sorts as its name; a dated name by its first day).
        newest = max(held, key=first_day)
        common.temp_rows(con, "_np_etf", [("etf_ticker", "TEXT"), ("series_id", "TEXT")],
                         [{"etf_ticker": t, "series_id": s} for t, s in etfs])
        # The history also reads the series a fund filed its earlier reports under (#1566); the served table stays
        # on the one pair, because it serves the newest quarter only.
        hist_etfs = _history_series(etfs)
        common.temp_rows(con, "_np_etf_hist", [("etf_ticker", "TEXT"), ("series_id", "TEXT"), ("prefer", "INTEGER")],
                         [{"etf_ticker": t, "series_id": s, "prefer": p} for t, s, p in hist_etfs])
        common.temp_rows(con, "_np_cusip", [("cusip", "TEXT"), ("ticker", "TEXT")],
                         [{"cusip": c, "ticker": t} for c, t in cusips.items()])
        # The history is read quarter by quarter, so its names are dated (#1559); with no spine history (an older
        # file) today's map stands in with an open period, which is what the history was built on until now.
        at = common.spine_cusip_history()
        if at is None:
            at = [{"cusip": c, "ticker": t, "valid_from": date(1900, 1, 1), "valid_to": None}
                  for c, t in cusips.items()]
        common.temp_rows(con, "_np_cusip_at", [("cusip", "TEXT"), ("ticker", "TEXT"), ("valid_from", "DATE"),
                                               ("valid_to", "DATE")], at)
        # A security the spine cannot give an ISIN -- a foreign issuer that trades in the US, whose CUSIP is a CINS
        # -- is named by Compustat's own dated ISIN item instead (#1564). Today's item names the newest quarter,
        # the dated ones name the history, as with the CUSIP above.
        isin_at = common.spine_isin_history() or []
        today = calendar.today_ny()
        isins = {r["isin"]: r["ticker"] for r in isin_at if r["valid_from"] <= today < r["valid_to"]}
        common.temp_rows(con, "_np_isin", [("isin", "TEXT"), ("ticker", "TEXT"), ("local", "BOOLEAN")],
                         [{"isin": i, "ticker": t, "local": False} for i, t in isins.items()])
        common.temp_rows(con, "_np_isin_at", [("isin", "TEXT"), ("ticker", "TEXT"), ("valid_from", "DATE"),
                                              ("valid_to", "DATE")], isin_at)
        # A local foreign listing the spine does not hold, named after the company's US line (#1981)
        local = _local_listings(con, newest / "holdings.parquet", common.spine_names())
        if local:
            con.executemany("INSERT INTO _np_isin VALUES (?, ?, true)", [(r["isin"], r["ticker"]) for r in local])
            con.executemany("INSERT INTO _np_isin_at VALUES (?, ?, DATE '1900-01-01', DATE '9999-12-31')",
                            [(r["isin"], r["ticker"]) for r in local])
        ctx.notes.append(f"{LABEL}: {len(local)} local listings named after their US line "
                         f"({len({r['ticker'] for r in local})} tickers)")
        # #1891: the ETF class's share of each report of a mixed series, every held quarter
        _class_shares(con, held, hist_etfs)
        _share_issues(ctx, con)
        fund, hold = (base.sql_path(newest / n) for n in ("fund.parquet", "holdings.parquet"))
        n = common.create_table(con, TABLE, SERVED, f"""
            WITH f AS (SELECT * FROM read_parquet({fund})
                       QUALIFY row_number() OVER (PARTITION BY series_id
                                                  ORDER BY report_date DESC NULLS LAST, filed DESC, accession DESC) = 1)
            , x AS (
                SELECT e.etf_ticker, f.series_id, f.report_date, f.filed, f.accession,
                       -- today's owner of the CUSIP, else its one owner at the report date: a CUSIP that changed
                       -- after the report (Exxon's 30231G102 -> 30233Q108) was dropped from this table (#1831)
                       coalesce(c.ticker,
                                (SELECT min(a.ticker) FROM _np_cusip_at a
                                 WHERE a.cusip = h.cusip AND a.valid_from <= f.report_date
                                   AND f.report_date < coalesce(a.valid_to, DATE '9999-12-31')
                                 HAVING count(DISTINCT a.ticker) = 1),
                                i.ticker) AS ticker,
                       h.cusip, h.issuer_name, h.balance * coalesce({_ETF_SHARE}, 1.0) AS balance, h.unit,
                       h.currency_value * coalesce({_ETF_SHARE}, 1.0) AS currency_value, h.pct_of_net_assets,
                       h.asset_cat, f.quarter, {_ETF_SHARE} AS etf_class_share, h.balance AS series_balance
                FROM f JOIN _np_etf e ON e.series_id = f.series_id
                JOIN read_parquet({hold}) h ON h.accession = f.accession
                LEFT JOIN _np_share s ON s.series_id = f.series_id AND s.accession = f.accession
                                     AND s.etf_ticker = e.etf_ticker
                LEFT JOIN _np_cusip c ON c.cusip = h.cusip
                -- the ISIN wherever the CUSIP names no spine ticker, not only where it is absent (#1560)
                -- equality-only join (#2448): the rule sits in the key, and a NULL key matches nothing; the rule
                -- in the ON made DuckDB loop over every pair (BLOCKWISE_NL_JOIN, #2447)
                LEFT JOIN _np_isin i ON i.isin = CASE WHEN c.ticker IS NULL THEN upper(trim(h.isin)) END
                WHERE {LONG_EQUITY})
            -- a report from before the ETF class was priced is the mutual funds' alone (share 0, #1891)
            SELECT * FROM x WHERE ticker IS NOT NULL AND coalesce(etf_class_share, 1.0) > 0
            ORDER BY etf_ticker, currency_value DESC NULLS LAST, ticker""")
        funds = con.execute(f"SELECT count(DISTINCT etf_ticker) FROM {TABLE}").fetchone()[0]
        ctx.notes.append(f"{TABLE}: {n} holdings of {funds} spine ETFs, quarter {newest.name[8:]}")
        old = dict(spine)
        moved = [f"{t} {old[t]}->{s}" for t, s in etfs if old[t] != s]
        if moved:
            ctx.notes.append(f"{TABLE}: {len(moved)} read on their old series until the new one reports "
                             f"({', '.join(moved)})")
        kept = [f"{t} {s}" for t, s, p in hist_etfs if p]
        if kept:
            ctx.notes.append(f"{HISTORY}: {len(kept)} older series read for their own quarters "
                             f"({', '.join(kept)})")
        hist = self._history(con, held)
        with_swaps = [f for f in held if (f / "swaps.parquet").exists()]
        swaps = self._swap_exposure(con, max(with_swaps, key=first_day)) if with_swaps else \
            common.create_table(con, SWAPS, SWAPS_SERVED)
        ctx.notes.append(f"{SWAPS}: {swaps} single-name swap lines of registered funds")
        with_private = [f for f in held if (f / "private.parquet").exists()]
        private = self._private_holding(con, max(with_private, key=first_day)) if with_private else \
            common.create_table(con, PRIVATE, PRIVATE_SERVED)
        ctx.notes.append(f"{PRIVATE}: {private} private companies two or more registered funds hold")
        mf, mf_tickers = self._mutual_funds(con, newest)
        ctx.notes.append(f"{MF}: {mf} holdings of mutual funds in {mf_tickers} tickers, quarter {newest.name[8:]}")
        _stocks(con)
        _lei_tickers(con, newest / "holdings.parquet")
        _parent_leis(con)
        debt = self._debt_holding(con, [f for f in held if (f / "debt.parquet").exists()])
        ctx.notes.append(f"{DEBT}: {debt} company-quarters of debt registered funds hold")
        parents, via = con.execute(f"SELECT (SELECT count(*) FROM _np_parent), sum(via_parent_usd) FROM {DEBT}"
                                   ).fetchone()
        ctx.notes.append(f"{DEBT}: {parents} GLEIF parent links (#1925), {via or 0:,.0f} USD named through a parent")
        con.execute("DROP TABLE _np_etf; DROP TABLE _np_etf_hist; DROP TABLE _np_cusip; DROP TABLE _np_cusip_at; "
                    "DROP TABLE _np_isin; DROP TABLE _np_isin_at; DROP TABLE _np_lei; DROP TABLE _np_parent; "
                    "DROP TABLE _np_stock; DROP TABLE _np_foreign; "
                    "DROP TABLE _np_mixed; DROP TABLE _np_share; DROP TABLE _np_rest")
        quarters, mapped = con.execute(f"SELECT count(DISTINCT quarter), count(ticker) FROM {HISTORY}").fetchone()
        ctx.notes.append(f"{HISTORY}: {hist} holdings over {quarters} quarters ({hist - mapped} without a spine ticker)")
        counts = {TABLE: n, HISTORY: hist, SWAPS: swaps, PRIVATE: private, MF: mf,
                  MF_TICKER: common.count(con, MF_TICKER), DEBT: debt}
        _refuse_shrink(ctx, con, counts)
        return counts

    @staticmethod
    def _history(con: duckdb.DuckDBPyConnection, held: list[Path]) -> int:
        """``etf_holdings_nport_history`` from every typed quarter: each spine ETF's newest report in each quarter,
        one per (quarter, ETF) over every series that ETF has filed under (``_np_etf_hist``, the served series first,
        #1566), its long equity summed per holding, and the spine ticker that held its identifier **at the
        report date**: its CUSIP (``_np_cusip_at``), else its ISIN (``_np_isin_at``, #1564, #1560), else none. A holding with no report date cannot be dated,
        so it gets no ticker.

        The ISIN leg is taken wherever the CUSIP names no spine ticker at the report date -- absent, or a CUSIP the
        spine does not hold (#1560: 811 rows, $8.5bn of 2026q3 with a spine ISIN) -- and on one ISIN per holding,
        the group's smallest (``holding_isin``), so a holding whose lines report two ISINs still makes one row.

        One quarter at a time: the whole history in one query (13.1M rows, 28 quarters) peaked at 3.83 GB against the
        4 GB scope on homesrv (measured 22 Nov 2026, PR #1445); a quarter alone is about 600K rows."""
        common.create_table(con, HISTORY, HISTORY_SERVED)
        names = ", ".join(f'"{c}"' for c, _ in HISTORY_SERVED)
        for q in held:
            con.execute(f"INSERT INTO {HISTORY} SELECT {names} FROM ({Nport._history_quarter(q)})")
        return common.count(con, HISTORY)

    @staticmethod
    def _swap_exposure(con: duckdb.DuckDBPyConnection, q: Path) -> int:
        """``fund_swap_exposure`` (#1448) from quarter ``q``: each fund's newest report (report date, filing date,
        accession; a fund may file twice in a set, and summing both would double it; a fund is its series, else its
        registrant, :data:`FUND_KEY`),
        its USD swaps whose one reference today's spine names by CUSIP, else by ISIN (the reference's own ticker
        field is not trusted). ``side`` is the sign of the notional (positive long, negative short: right on all 571
        rows of the 161 single-stock funds whose name states a direction, 4 Dec 2026); the legs say only what kind of
        swap it is. ``share_of_net_assets`` is the absolute notional over the series' net assets."""
        funds, swaps = base.sql_path(q / "fund.parquet"), base.sql_path(q / "swaps.parquet")
        return common.create_table(con, SWAPS, SWAPS_SERVED, f"""
            WITH f AS (SELECT * FROM read_parquet({funds}, union_by_name = true)
                       QUALIFY row_number() OVER (PARTITION BY {FUND_KEY}
                                                  ORDER BY report_date DESC NULLS LAST, filed DESC, accession DESC) = 1)
            SELECT s.quarter, f.report_date, f.series_id, f.series_name, f.net_assets, s.accession, s.holding_id,
                   s.ref_cusip AS cusip, s.ref_isin AS isin, coalesce(c.ticker, i.ticker) AS ticker,
                   s.notional AS notional_usd, {_swap_kind('s.leg_receipt', 's.leg_payment')} AS swap_kind,
                   CASE WHEN s.notional > 0 THEN 'long' WHEN s.notional < 0 THEN 'short' END AS side,
                   abs(s.notional) / nullif(f.net_assets, 0) AS share_of_net_assets
            FROM f JOIN read_parquet({swaps}) s ON s.accession = f.accession
            LEFT JOIN _np_cusip c ON c.cusip = s.ref_cusip
            LEFT JOIN _np_isin i ON i.isin = CASE WHEN c.ticker IS NULL THEN s.ref_isin END  -- key only (#2448)
            WHERE s.currency = 'USD' AND coalesce(c.ticker, i.ticker) IS NOT NULL
            ORDER BY ticker, abs(s.notional) DESC, f.series_id, s.holding_id""")

    @staticmethod
    def _debt_holding(con: duckdb.DuckDBPyConnection, held: list[Path]) -> int:
        """``fund_debt_holding`` (#1925) from every typed quarter with ``debt.parquet``, one quarter at a time: each
        fund's newest report of the quarter (:data:`FUND_KEY`: its series, else its registrant) among those that end no
        earlier than :data:`DEBT_LEAD_MONTHS` before the quarter's first day (or :data:`DEBT_LEAD_DAYS`, filed on time),
        and its long holdings with a debt row and a value other than 0, a mortgage-backed security left out
        (``ABS-MBS``: a claim on a pool of mortgages, not the company's borrowing) and a share too (``EC`` with no
        maturity: Empower's funds wrote a debt row for every stock they held, up to the 2024q1 set, #3104), summed per
        listed company under **one ticker, its stock's** (#3018): the stock of
        the holding's CUSIP-6 (:func:`_stock_of`: the issuer number's own stock, else its registrant's), else of its
        LEI (``_np_lei``), else of its issuer's GLEIF parent (``_np_parent`` #1925: the one ACTIVE ultimate parent that
        started on or before the report date, else the direct parent; a parent whose LEI one ticker carries comes before
        one that two carry, which named nothing before #3018, so no direct parent's name is lost to it). Only a
        line none of them gives a stock is named after a ticker that is none, in the same order: an issuer whose only
        listing is a note or a preferred. Two share classes are one row, under the first by ticker.
        ``via_parent_usd`` is the value of the lines named through a parent, 0 for the rest; ``funds`` counts fund
        keys; ``convertible_usd`` is what converts, mandatory or contingent; ``issuer_names`` keeps the funds' own
        filing names.

        This rule reproduces TickerInside's 2026q3 figures for Beignet Investor and CoreWeave from the same set
        (claude-coordinator ``store_ownership/notes/2026-12-11_1636_1925-nport-debt-vs-tickerinside.md``).
        shortcut: the funds' own category decides what is mortgage-backed. A mortgage REIT's own trusts go too (MFA,
        ADAM), and some mortgage pools stay under another ``ABS-*`` kind; upgrade if a board needs either name exact.
        shortcut: today's CUSIP-6 and LEI maps name every quarter, and the last GLEIF Relationship Record's ACTIVE
        rows of a child stand in for dated relationships (a child with two parents of one kind names none, and a relationship
        later marked INACTIVE stops naming older reports); the parent's LEI must be one ``_np_lei`` gives a ticker.
        Upgrade to dated periods if an inactive parent is seen to be needed by older quarters."""
        # the parent's name when the relationship had started by the report: ultimate, else direct (#1925)
        def pt(name: str) -> str:
            return (f"coalesce(CASE WHEN fw.report_date BETWEEN pu.start_date AND pu.until THEN lu.{name} END, "
                    f"CASE WHEN fw.report_date BETWEEN pd.start_date AND pd.until THEN ld.{name} END)")
        common.create_table(con, DEBT, DEBT_SERVED)
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE _np_c6 AS
            WITH k AS (SELECT left(cusip, 6) AS key, ticker FROM _np_cusip)
            SELECT t.key AS c6, t.ticker, s.stock FROM (SELECT key, min(ticker) AS ticker FROM k GROUP BY 1) t
            LEFT JOIN ({_stock_of("SELECT key, ticker FROM k")}) s USING (key)""")
        names = ", ".join(f'"{c}"' for c, _ in DEBT_SERVED)
        for q in held:
            funds, holds, debt = (base.sql_path(q / n) for n in ("fund.parquet", "holdings.parquet", "debt.parquet"))
            con.execute(f"""
                INSERT INTO {DEBT} SELECT {names} FROM (
                WITH fw AS (SELECT {FUND_KEY} AS fund_key, report_date, accession
                            FROM read_parquet({funds}, union_by_name = true)
                            -- the window first: a late amendment of the moved month hid the report filed on time
                            WHERE {FUND_KEY} IS NOT NULL
                              AND (report_date >= DATE '{first_day(q)}' - INTERVAL {DEBT_LEAD_MONTHS} MONTH
                                   OR (report_date >= DATE '{first_day(q)}' - INTERVAL {DEBT_LEAD_DAYS} DAY
                                       AND filed <= report_date + INTERVAL {DEBT_FILED_DAYS} DAY))
                            QUALIFY row_number() OVER (PARTITION BY {FUND_KEY}
                                                       ORDER BY report_date DESC NULLS LAST, filed DESC,
                                                                accession DESC) = 1),
                     x AS (SELECT fw.fund_key, fw.report_date, h.issuer_name, h.currency_value AS v, d.convertible,
                                  coalesce(c.stock, l.stock) AS own_stock,
                                  coalesce({pt("one_stock")}, {pt("stock")}) AS parent_stock,
                                  coalesce(c.ticker, l.ticker) AS own_other, {pt("ticker")} AS parent_other
                           FROM fw JOIN read_parquet({holds}) h ON h.accession = fw.accession
                           JOIN read_parquet({debt}) d ON d.accession = h.accession AND d.holding_id = h.holding_id
                           -- equality-only joins: a condition on another table's column in a LEFT JOIN's ON makes
                           -- DuckDB loop over every pair (the 17 Dec deploy build stalled on 2020q1); the order of
                           -- the names is the coalesce's
                           LEFT JOIN _np_c6 c ON c.c6 = left(h.cusip, 6)
                           LEFT JOIN _np_lei l ON l.lei = h.issuer_lei
                           LEFT JOIN _np_parent pu ON pu.lei = upper(h.issuer_lei) AND pu.kind = 'ultimate'
                           LEFT JOIN _np_lei lu ON lu.lei = pu.parent_lei
                           LEFT JOIN _np_parent pd ON pd.lei = upper(h.issuer_lei) AND pd.kind = 'direct'
                           LEFT JOIN _np_lei ld ON ld.lei = pd.parent_lei
                           WHERE h.payoff_profile = 'Long' AND h.currency_value <> 0
                             AND h.asset_cat IS DISTINCT FROM 'ABS-MBS'
                             AND (h.asset_cat IS DISTINCT FROM 'EC' OR d.maturity IS NOT NULL)),
                     n AS (SELECT *, coalesce(own_stock, parent_stock, own_other, parent_other) AS ticker,
                                  CASE WHEN own_stock IS NULL AND (parent_stock IS NOT NULL OR own_other IS NULL)
                                       THEN v ELSE 0 END AS via_parent FROM x)
                SELECT '{q.name[8:]}' AS quarter, ticker, CAST(count(DISTINCT fund_key) AS INTEGER) AS funds,
                       sum(v) AS value_usd, coalesce(sum(via_parent), 0) AS via_parent_usd,
                       coalesce(sum(v) FILTER (WHERE NOT convertible), 0) AS straight_usd,
                       coalesce(sum(v) FILTER (WHERE convertible), 0) AS convertible_usd,
                       min(report_date) AS period_from, max(report_date) AS period_to,
                       CAST(count(*) AS INTEGER) AS lines,
                       string_agg(DISTINCT issuer_name, ' | ' ORDER BY issuer_name) AS issuer_names
                FROM n WHERE ticker IS NOT NULL GROUP BY ticker)""")
        con.execute("DROP TABLE _np_c6")
        return common.count(con, DEBT)

    @staticmethod
    def _private_holding(con: duckdb.DuckDBPyConnection, q: Path) -> int:
        """``fund_private_holding`` (#1674) from quarter ``q``: each fund series' newest report (as
        ``_swap_exposure``), its holdings marked fair-value level 3 in ``private.parquet``, equity or other
        (``EC``, ``EP``, ``OTHER``: Anthropic's convertible preferred is filed under ``OTHER`` too), restricted or
        with "PP" in the name or title, summed per company key (``private_names.company_key``). A company two or more
        series hold (:data:`PRIVATE_MIN_FUNDS`) and that no holding of these reports names as a spine-listed share
        (by CUSIP) under the same key. ``company_name`` is the issuer name that carries the most value;
        ``issuer_names`` lists every spelling, so a wrong key can be seen."""
        funds, holds, marks = (base.sql_path(q / n) for n in ("fund.parquet", "holdings.parquet", "private.parquet"))
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE _np_newest AS
            SELECT {FUND_KEY} AS fund_key, report_date, filed, accession
            FROM read_parquet({funds}, union_by_name = true)
            WHERE {FUND_KEY} IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY {FUND_KEY}
                                       ORDER BY report_date DESC NULLS LAST, filed DESC, accession DESC) = 1""")
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE _np_private AS
            SELECT f.fund_key, f.report_date, f.filed, h.issuer_name, h.currency_value
            FROM _np_newest f JOIN read_parquet({holds}) h ON h.accession = f.accession
            JOIN read_parquet({marks}) m ON m.accession = h.accession AND m.holding_id = h.holding_id
            WHERE m.fair_value_level = '3' AND h.asset_cat IN ('EC', 'EP', 'OTHER')
              AND (m.is_restricted OR h.issuer_title ILIKE '% PP%' OR h.issuer_name ILIKE '% PP%')""")
        names = [r[0] for r in con.execute("SELECT DISTINCT issuer_name FROM _np_private "
                                           "WHERE issuer_name IS NOT NULL").fetchall()]
        listed = [r[0] for r in con.execute(f"""
            SELECT DISTINCT h.issuer_name FROM _np_newest f
            JOIN read_parquet({holds}) h ON h.accession = f.accession
            JOIN _np_cusip c ON c.cusip = h.cusip WHERE h.issuer_name IS NOT NULL""").fetchall()]
        listed_keys = {k for k in map(private_names.company_key, listed) if k}
        common.temp_rows(con, "_np_pkey", [("issuer_name", "TEXT"), ("company_key", "TEXT")],
                         [{"issuer_name": n, "company_key": k} for n in names
                          if (k := private_names.company_key(n)) and k not in listed_keys])
        n = common.create_table(con, PRIVATE, PRIVATE_SERVED, f"""
            WITH by_name AS (SELECT k.company_key, p.issuer_name, sum(p.currency_value) AS v
                             FROM _np_private p JOIN _np_pkey k USING (issuer_name) GROUP BY 1, 2)
            SELECT '{q.name[8:]}' AS quarter, k.company_key,
                   (SELECT arg_max(b.issuer_name, b.v) FROM by_name b WHERE b.company_key = k.company_key)
                       AS company_name,
                   CAST(count(DISTINCT p.fund_key) AS INTEGER) AS funds, sum(p.currency_value) AS value_usd,
                   min(p.report_date) AS period_from, max(p.report_date) AS period_to, max(p.filed) AS filed_last,
                   CAST(count(*) AS INTEGER) AS lines,
                   string_agg(DISTINCT p.issuer_name, ' | ' ORDER BY p.issuer_name) AS issuer_names
            FROM _np_private p JOIN _np_pkey k USING (issuer_name)
            GROUP BY k.company_key
            HAVING count(DISTINCT p.fund_key) >= {PRIVATE_MIN_FUNDS}
            ORDER BY value_usd DESC NULLS LAST, k.company_key""")
        con.execute("DROP TABLE _np_newest; DROP TABLE _np_private; DROP TABLE _np_pkey")
        return n

    @staticmethod
    def _mutual_funds(con: duckdb.DuckDBPyConnection, q: Path) -> tuple[int, int]:
        """``mf_holdings_nport`` and ``mf_ticker_ownership`` (#1679) from quarter ``q``: each series' newest report
        (as ``_swap_exposure``), not a spine ETF and not older than :data:`MF_STALE_MONTHS` before the quarter's
        newest report, whose newest N-CEN row is not an ETF, a money market fund or a fund of funds; ``kind`` is
        ``index`` or ``active`` by N-CEN's ``is_index``, ``unknown`` with no N-CEN row. Long equity a spine ticker
        holds (CUSIP, else ISIN: the ETF table's rule), one row per series and ticker (a fund reports one security on
        several lines). The second table sums it per ticker and kind. ``(holding rows, distinct tickers)``."""
        funds, holds = base.sql_path(q / "fund.parquet"), base.sql_path(q / "holdings.parquet")
        ncen_files = [f for _, f in partitions(ncen.parquet_dir(), "quarter")]
        flags = ("is_etf", "is_index", "is_money_market", "is_fund_of_fund")
        if ncen_files:
            src = f"read_parquet([{', '.join(base.sql_path(f) for f in ncen_files)}], union_by_name = true)"
            # a quarter typed before a flag was read lacks its column: NULL there, never a failed build
            have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
            cols = ", ".join(c if c in have else f"NULL::BOOLEAN AS {c}" for c in flags)
            ncen_sql = (f"SELECT series_id, {cols} FROM {src} WHERE series_id IS NOT NULL "
                        f"QUALIFY row_number() OVER (PARTITION BY series_id "
                        f"ORDER BY filing_date DESC NULLS LAST, accession DESC) = 1")
        else:
            ncen_sql = ("SELECT NULL::TEXT AS series_id, " + ", ".join(f"NULL::BOOLEAN AS {c}" for c in flags)
                        + " WHERE false")
        n = common.create_table(con, MF, MF_SERVED, f"""
            WITH f AS (SELECT * FROM read_parquet({funds}, union_by_name = true) WHERE series_id IS NOT NULL
                       QUALIFY row_number() OVER (PARTITION BY series_id
                                                  ORDER BY report_date DESC NULLS LAST, filed DESC, accession DESC) = 1),
                 n AS ({ncen_sql}),
                 k AS (SELECT f.*, CASE WHEN n.series_id IS NULL THEN 'unknown'
                                        WHEN n.is_index THEN 'index' ELSE 'active' END AS kind,
                              -- #1891: a mixed series' mutual-fund classes hold what its ETF class does not
                              -- (1 minus its ETF classes' shares; a series served whole as an ETF has none)
                              CASE WHEN r.series_id IS NULL THEN 1.0 ELSE r.rest END AS class_share
                       FROM f LEFT JOIN n USING (series_id)
                       LEFT JOIN _np_rest r ON r.series_id = f.series_id AND r.accession = f.accession
                       WHERE NOT coalesce(n.is_money_market OR n.is_fund_of_fund, false)
                         AND ((NOT coalesce(n.is_etf, false) AND f.series_id NOT IN (SELECT series_id FROM _np_etf))
                              OR (r.rest > 0 AND f.series_id IN (SELECT series_id FROM _np_etf)))
                         AND f.report_date >= (SELECT max(report_date) FROM f)
                                              - INTERVAL {MF_STALE_MONTHS} MONTH)
            SELECT k.quarter, k.series_id, k.series_name, k.cik, k.kind, k.report_date, k.accession,
                   coalesce(c.ticker, i.ticker) AS ticker, min(h.cusip) AS cusip, min(h.issuer_name) AS issuer_name,
                   -- a local line's shares are not the US line's (an ADR is N local shares, #1981)
                   sum(CASE WHEN i.local THEN NULL ELSE h.balance END) * k.class_share AS shares,
                   sum(h.currency_value) * k.class_share AS value_usd,
                   sum(h.pct_of_net_assets) AS pct_of_net_assets, CAST(count(*) AS INTEGER) AS lines, k.class_share
            FROM k JOIN read_parquet({holds}) h ON h.accession = k.accession
            LEFT JOIN _np_cusip c ON c.cusip = h.cusip
            LEFT JOIN _np_isin i ON i.isin = CASE WHEN c.ticker IS NULL THEN upper(trim(h.isin)) END  -- #2448
            WHERE {LONG_EQUITY} AND coalesce(c.ticker, i.ticker) IS NOT NULL
            GROUP BY k.quarter, k.series_id, k.series_name, k.cik, k.kind, k.report_date, k.accession,
                     coalesce(c.ticker, i.ticker), k.class_share
            ORDER BY ticker, value_usd DESC NULLS LAST, k.series_id""")
        common.create_table(con, MF_TICKER, MF_TICKER_SERVED, f"""
            SELECT quarter, ticker, kind, CAST(count(DISTINCT series_id) AS INTEGER) AS funds, sum(shares) AS shares,
                   sum(value_usd) AS value_usd, max(report_date) AS report_date
            FROM {MF} GROUP BY ALL ORDER BY ticker, kind""")
        return n, int(con.execute(f"SELECT count(DISTINCT ticker) FROM {MF}").fetchone()[0])

    @staticmethod
    def _history_quarter(q: Path) -> str:
        funds, holds = base.sql_path(q / "fund.parquet"), base.sql_path(q / "holdings.parquet")
        return f"""
            WITH f AS (SELECT p.*, e.etf_ticker,
                              -- #1891: the ETF class's share of a mixed series' report (1 for a pure ETF)
                              {_ETF_SHARE} AS etf_class_share
                       FROM read_parquet({funds}, union_by_name = true) p
                       JOIN _np_etf_hist e ON e.series_id = p.series_id
                       LEFT JOIN _np_share s ON s.series_id = p.series_id AND s.accession = p.accession
                                            AND s.etf_ticker = e.etf_ticker
                       QUALIFY row_number() OVER (PARTITION BY p.quarter, e.etf_ticker
                                                  ORDER BY e.prefer, p.report_date DESC NULLS LAST, p.filed DESC,
                                                           p.accession DESC) = 1),
                 r AS (SELECT f.etf_ticker, f.series_id, f.quarter, f.report_date, f.filed, f.accession,
                              f.etf_class_share,
                              coalesce(h.cusip, h.isin, upper(trim(h.issuer_name))) AS holding,
                              h.cusip, h.isin, h.issuer_name, h.country, h.balance, h.currency_value,
                              h.pct_of_net_assets,
                              min(upper(trim(h.isin))) OVER (PARTITION BY f.accession,
                                  coalesce(h.cusip, h.isin, upper(trim(h.issuer_name)))) AS holding_isin
                       FROM f JOIN read_parquet({holds}, union_by_name = true) h
                         ON h.accession = f.accession AND h.quarter = f.quarter
                       WHERE {LONG_EQUITY} AND coalesce(h.cusip, h.isin, h.issuer_name) IS NOT NULL
                         -- a report from before the ETF class was priced is the mutual funds' alone (#1891)
                         AND coalesce(f.etf_class_share, 1.0) > 0)
            SELECT r.etf_ticker, r.series_id, r.quarter, r.report_date, r.filed, r.accession,
                   coalesce(c.ticker, i.ticker) AS ticker,
                   min(r.cusip) AS cusip, min(r.isin) AS isin, min(r.issuer_name) AS issuer_name,
                   min(r.country) AS country, sum(r.balance) * coalesce(r.etf_class_share, 1.0) AS balance,
                   sum(r.currency_value) * coalesce(r.etf_class_share, 1.0) AS currency_value,
                   sum(r.pct_of_net_assets) AS pct_of_net_assets, CAST(count(*) AS INTEGER) AS lines,
                   r.etf_class_share, sum(r.balance) AS series_balance
            FROM r LEFT JOIN _np_cusip_at c ON c.cusip = r.cusip AND c.valid_from <= r.report_date
                 AND r.report_date < coalesce(c.valid_to, DATE '9999-12-31')
                 -- the rule in the key, not the ON (#2448): a NULL key matches nothing
                 LEFT JOIN _np_isin_at i ON i.isin = CASE WHEN c.ticker IS NULL THEN r.holding_isin END
                 AND i.valid_from <= r.report_date AND r.report_date < i.valid_to
            GROUP BY r.etf_ticker, r.series_id, r.quarter, r.report_date, r.filed, r.accession, r.holding,
                     c.ticker, i.ticker, r.etf_class_share
            ORDER BY r.etf_ticker, r.quarter, currency_value DESC NULLS LAST, issuer_name"""

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        # both served tables: a build that changes only the history must not read as unchanged
        diffs = [base.compare_with_live(con, KIND, TABLE, ["etf_ticker", "accession", "cusip"]),
                 base.compare_with_live(con, KIND, HISTORY, ["etf_ticker", "quarter", "accession", "cusip", "isin",
                                                             "issuer_name", "balance"]),
                 base.compare_with_live(con, KIND, SWAPS, ["accession", "holding_id", "ticker", "notional_usd"]),
                 base.compare_with_live(con, KIND, PRIVATE, ["company_key", "funds", "value_usd"]),
                 base.compare_with_live(con, KIND, MF, ["series_id", "accession", "ticker", "shares"]),
                 base.compare_with_live(con, KIND, MF_TICKER, ["ticker", "kind", "funds", "shares"]),
                 base.compare_with_live(con, KIND, DEBT, ["quarter", "ticker", "funds", "value_usd",
                                                          "via_parent_usd"])]
        added, removed = sum(d[0] for d in diffs), sum(d[1] for d in diffs)
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (ctx.as_of or self.default_as_of()).isoformat(),
                "rows": sum(common.count(con, t) for t in SCHEMAS), "added": added, "removed": removed}


DATASET = Nport()
