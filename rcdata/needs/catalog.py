"""The need catalog: one record per piece of data a dashboard can ask for.

A need is a name and nothing more clever: which ``rcdata.read`` function answers it, which table that function reads
(so the dataset that owns the write and the serving kind come from ``read``'s own maps, not from a second list here),
which column carries the row's day, which column names the thing asked for, and how old the newest day may be before
the answer counts as stale.

``max_lag`` is the **only** place a freshness constant lives, and the catalog is its single owner (avo, 29 Oct
2026): a board that needs the number reads it from here, and whatever hashes a board's model version reads it from
here too, so the two cannot drift apart.

Each need carries **one number and its unit** (avo, same day): ``sessions`` for anything built per trading day, and
``days`` for a build with no session of its own — the analyst estimates are 14 calendar days old by their own
reckoning, and converting that to sessions would make the number mean something else. The numbers below are the
defaults chosen with this PR except where a board already measured one; they are written here so that changing one
is a one-line change in one file.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Callable

from .. import read

TICKER = "ticker"
IDENTIFIER = "id"
SESSIONS = "sessions"
DAYS = "days"
UNITS = (SESSIONS, DAYS)


@dataclass(frozen=True)
class Need:
    """One need. ``reader`` is resolved from ``reader_name`` so the catalog cannot point at a function of its own."""

    name: str
    reader_name: str
    table: str
    #: The column a row's day comes from, or None for a table with no date of its own (a peer group, a symbol
    #: mapping): such a need can be present or absent, never stale.
    day_column: str | None
    key_column: str
    max_lag: int
    max_lag_unit: str = SESSIONS
    #: The table's own key column, when the reader renames it on the way out (``latest_market`` returns ``ticker``
    #: for a table keyed ``security_id``). A summary counts this one; a row's key stays ``key_column``.
    table_key_column: str | None = None
    ask_param: str | None = None
    #: False when ``ask_param`` is a single value rather than a list (``cik``, ``ticker``): the HTTP route then
    #: passes the query string's value as it stands instead of splitting it on commas.
    ask_list: bool = True
    #: The row column that carries what was asked for, when that is not ``key_column``: ``fundamentals.companies`` is
    #: asked by ticker and keyed by company, so every ticker read as missing (#3071).
    ask_column: str | None = None
    #: True when the reader answers **nothing** unless something is named, and the need names no rows of its own:
    #: ``read.market_series`` with no series is no rows by design, so ``ask("market.series")`` read as
    #: ``state: missing`` on a full table (the live verification's finding 2, 30 Oct 2026). ``ask`` refuses such a
    #: call in words instead; ``summary`` still answers, because it counts the table rather than asking the reader.
    ask_required: bool = False
    #: The rows this need is about inside a table several needs share. Four needs read ``market_series``; without a
    #: key of their own each one counted the whole table, so a series that had stopped updating read ``fresh`` as
    #: long as any other series in the table was current (the review's C2). ``filter_values`` names the keys,
    #: ``filter_prefix`` names them by their common start where the list is built elsewhere (the CFTC report's
    #: fields). Both are filters on ``summary_key``, and ``ask`` asks the reader for exactly them.
    filter_values: tuple[str, ...] = ()
    filter_prefix: str | None = None
    #: The rows this need is about when what tells them apart is **not** the key column: the three
    #: ``filing_section`` needs are one ``section`` each, keyed by ``cik`` like each other. A SQL fragment this
    #: file owns, never a caller's input, passed to ``read.table_summary``; without it ``summary("sec.proxy")``
    #: would read its state off every section's rows.
    where: str | None = None
    normalize: str = IDENTIFIER
    providers: tuple[str, ...] = ()
    fallbacks: tuple[str, ...] = ()
    legacy: bool = False
    extra: dict = field(default_factory=dict)
    #: How old the newest row of the **whole table** may be (``summary``), in ``max_lag_unit``, when that is not
    #: ``max_lag``: one company's annual report may be 400 days old, but a table whose newest filing is weeks old
    #: means the nightly fetch stopped (#2377). None: the summary judges by ``max_lag`` too.
    table_max_lag: int | None = None
    #: True when the provider's permission keeps the rows to one board on this machine (Kalshi, #1819): ``GET /needs/<need>``
    #: refuses it, ``summary`` carries no example row and Settings shows the table's columns only.
    board_only: bool = False

    @property
    def summary_key(self) -> str:
        return self.table_key_column or self.key_column

    def __post_init__(self):
        if self.max_lag_unit not in UNITS:
            raise ValueError(f"{self.name}: max_lag_unit must be one of {', '.join(UNITS)}")

    @property
    def reader(self) -> Callable:
        return getattr(read, self.reader_name)

    @property
    def dataset(self) -> str | None:
        """The dataset that owns writing this need's table (``rcdata.read``'s own map).

        None for a table several datasets write: there the status is each row's own source's, as ``read`` returns
        it, and a dataset-level status would have to pick one of them.
        """
        return read.DATASET_OF_TABLE[self.table]

    @property
    def kind(self) -> str:
        """The serving file the need is read from (``rcdata.read``'s own map)."""
        return read.KIND_OF_TABLE[self.table]


#: The whole-table bound of the five sec form needs (#2377), in days. Measured 17 Dec 2026 on the live file
#: (read-only, filing days since 1 Dec 2025): the largest gap between filing days was 6 days for whole, business,
#: proxy and note, and 28 for release (99th percentile 18), so release gets its own bound.
TABLE_MAX_LAG_DAYS = 14
RELEASE_TABLE_MAX_LAG_DAYS = 35

_NEEDS = (
    # ── The identity spine (serving kind ``spine``; weekly sources) ──────────────────────────────────────────────
    Need("identity.universe", "universe", "security", "source_as_of", "ticker", 5, providers=("sec",)),
    Need("identity.security", "identity", "security", "source_as_of", "ticker", 5,
         ask_param="tickers", normalize=TICKER, providers=("sec",)),
    # The list we keep (avo, 4 Nov 2026). Its own need beside ``identity.universe``: that one is still the spine's
    # Tier A names, which the boards read today, and it is retired with them when they move over.
    Need("identity.my_universe", "my_universe", "my_universe", "source_as_of", "ticker", 5, providers=("sec",)),
    # The funds by name (the Watch lists add box and its fund refusal, plan v6 step 5b); no exchange column.
    Need("identity.etf", "etf_names", "etf", "source_as_of", "ticker", 5,
         ask_param="tickers", normalize=TICKER, providers=("sec", "alphavantage")),
    # Each fund's newest day of lines, ticker/name/weight (#642 F9); the funds publish daily, so 5 sessions as above.
    # UW left this need on 22 Nov 2026 (#1365): TickerInside serves funds with no keyless issuer file, ARK backs ARKQ.
    Need("identity.etf_holdings", "etf_holdings", "etf_holdings", "as_of", "etf", 5,
         ask_param="etfs", normalize=TICKER, providers=("ssga", "ishares", "tickerinside", "ark")),
    Need("identity.membership", "membership", "index_membership", "source_as_of", "ticker", 5,
         providers=("ssga", "ishares", "nasdaq", "invesco", "proshares")),
    # ── The prices store (serving kind ``prices``; daily bars, share counts from filings) ────────────────────────
    Need("prices.bars", "bars", "price_bar_daily", "session_date", "security_id", 1,
         ask_param="security_ids", providers=("alpaca",)),
    Need("prices.market_cap", "market_cap", "market_cap_daily", "session_date", "security_id", 1,
         ask_param="security_ids", providers=("alpaca",)),
    Need("prices.shares", "shares", "shares_class", "as_of", "security_id", 65,
         ask_param="security_ids", providers=("sec",)),
    # ── The analyst estimates: their build has no session of its own, so their age is calendar days
    # (PR 285 measured 14). Earnings rule R1 reads this number from here, not from its own reader.
    Need("fundamentals.estimates", "estimates", "estimate_latest", "source_as_of", "ticker", 14,
         max_lag_unit=DAYS, ask_param="tickers", normalize=TICKER, providers=("alphavantage", "yfinance")),
    # ── The analyst rating counts (#1856): a company is asked every 30 days and a whole sweep takes about five
    # daily runs, so the newest row of a company may be 45 calendar days old before it is late.
    Need("fundamentals.recommendation_trend", "recommendation_trend", "recommendation_trend", "source_as_of",
         "ticker", 45, max_lag_unit=DAYS, ask_param="tickers", normalize=TICKER, providers=("finnhub",)),
    # ── The dated analyst actions (#3449). The day is the action's own, and a small company may have none for a year.
    Need("fundamentals.analyst_actions", "analyst_actions", "analyst_action", "graded_on", "ticker", 365,
         max_lag_unit=DAYS, ask_param="tickers", normalize=TICKER, providers=("yfinance",)),
    # ── When each results 8-K was public (#3449), by CIK, because a company that left has no ticker of ours. A company
    # reports every quarter: 120 days, as the transcripts.
    Need("fundamentals.earnings_releases", "earnings_releases", "earnings_release", "filing_date", "cik", 120,
         max_lag_unit=DAYS, ask_param="ciks", providers=("sec",)),
    # ── Our companies' bonds and their daily prices (WRDS TRACE, #3456). Pulled once a month: 45 days, as the other
    # monthly pulls. TRACE's summary is two months behind the day it is pulled (17 September on 20 November 2026), so the
    # newest trading day may be three months old, and a week of grace: 100 days.
    Need("fundamentals.bonds", "bonds", "bond", "source_as_of", "ticker", 45, max_lag_unit=DAYS,
         ask_param="tickers", normalize=TICKER, providers=("wrds",)),
    Need("fundamentals.bond_days", "bond_days", "bond_day", "trade_date", "ticker", 100, max_lag_unit=DAYS,
         ask_param="tickers", normalize=TICKER, providers=("wrds",)),
    # ── The macro series the boards read (three needs over one table: each has its own age) ──────────────────────
    # The numbers are the Earnings board's own, measured there: FRED posts the yield a day late, so a normal night
    # reads 1 or 2 sessions and 3 covers one missed night; the volatility indices are daily too; the CFTC published
    # on a Friday the positions held the Tuesday before, so a current night read a ~6-session-old row (since 16 Dec 2026
    # twice a week, two days after the positions, #3020).
    # Five needs over one table, so each names the series it is about (the review's C2). Without that filter every
    # one of them counted the whole table and a series that had stopped updating still read ``fresh``. The ids are
    # the ones the boards ask for: ``core.rotation_reference.MACRO_SERIES["US10Y"]`` for the yield,
    # ``module_spx_gamma/store_reads.VIX_SERIES`` for the volatility indices, and the E-mini S&P 500 contract of the
    # CFTC's TFF report for the positions - a prefix there, because the fields are built from the provider's row.
    # 4, not 3: measured on the live store 30 Oct 2026, the newest observation was 27 Oct against the reference
    # session of the 29th, a lag of 2. FRED publishes DGS10 one business day late and the builder runs in the
    # morning, so an ordinary day sits at 2 or 3 and one missed run would read ``stale`` with nothing wrong.
    Need("macro.dgs10", "market_series", "market_series", "obs_date", "series_id", 4,
         ask_param="series_ids", filter_values=("DGS10",), providers=("fred",)),
    Need("market.vix", "market_series", "market_series", "obs_date", "series_id", 3, ask_param="series_ids",
         filter_values=("VIX", "VIX9D", "VIX3M", "VIX6M", "VIX1Y", "VVIX"), providers=("cboe",)),
    Need("market.cot", "market_series", "market_series", "obs_date", "series_id", 10, ask_param="series_ids",
         filter_prefix="cftc:tff:13874A:", providers=("cftc",)),
    # #64: the cross-asset stress block on Welcome. Leveraged money in the TFF report's 2-year, 5-year, 10-year, Ultra
    # 10-year, bond and Ultra bond futures (the rates leg) and managed money in the Disaggregated report's WTI, natural
    # gas and RBOB (the energy leg), long and short only: the contracts of ``module_welcome/rules_v2.yaml``. Named one
    # by one, because they share no prefix; the same 10 sessions as ``market.cot``.
    Need("market.cot_stress", "market_series", "market_series", "obs_date", "series_id", 10, ask_param="series_ids",
         filter_values=(*(f"cftc:tff:{c}:lev_money_positions_{s}"
                          for c in ("042601", "044601", "043602", "043607", "020601", "020604")
                          for s in ("long", "short")),
                        *(f"cftc:disagg:{c}:m_money_positions_{s}_all" for c in ("067651", "023651", "111659")
                          for s in ("long", "short"))),
         providers=("cftc",)),
    # #1820 step 6: the risk score's inputs. This age is the newest row of all six; ``module_welcome/risk.py`` holds
    # the same 4 sessions against the one day every input has (FRED posts the spread a day late, as ``macro.dgs10``).
    Need("market.risk_score", "market_series", "market_series", "obs_date", "series_id", 4, ask_param="series_ids",
         filter_values=("SPX", "VIX", "BAMLH0A0HYM2", "AUDJPY", "COPPERF", "GOLDF"),
         providers=("cboe", "fred", "yfinance")),
    # CFTC's release schedule (#227): days from each COT report to its release, keyed on the report. The page lists
    # the whole year at once, so its newest row is a report weeks ahead and the lag reads 0 until the stored year runs
    # out: the 14 days catch that, not a missed weekly fetch (the builder's own check row reports that one).
    Need("market.cot_release", "market_series", "market_series", "obs_date", "series_id", 14, max_lag_unit=DAYS,
         ask_param="series_ids", filter_values=("CFTC_COT_RELEASE_LAG",), providers=("cftc",)),
    # #1866: the largest companies' H-1B applications, a value a quarter on its last day. The Department of Labor
    # publishes a quarter some weeks after it ends, so the newest one is up to about five months old just before the
    # next: 200 days is late.
    Need("market.hiring", "market_series", "market_series", "obs_date", "series_id", 200, max_lag_unit=DAYS,
         ask_param="series_ids", filter_prefix="LCA_H1B.", providers=("dol",)),
    # Cboe's SPX closes, SPX Gamma's 8-week candle window (#330): the need names the series so the board never
    # does. Daily like the VIX family, so the same 3 sessions.
    Need("market.spx_close", "market_series", "market_series", "obs_date", "series_id", 3, ask_param="series_ids",
         filter_values=("SPX",), providers=("cboe",)),
    # The one need without a filter: the caller names the series it wants, and must (``ask_required``), because
    # the reader answers nothing otherwise and the envelope would call a full table missing. Its window is the
    # generic 3, so the same observation can read ``stale`` here and ``fresh`` through ``macro.dgs10`` (4): a need
    # over 236 series cannot carry one series' publication rhythm, and a card that cares asks the named need.
    Need("market.series", "market_series", "market_series", "obs_date", "series_id", 3,
         ask_param="series_ids", ask_required=True, providers=("fred", "yfinance")),
    Need("market.spx_expiry_strike", "spx_expiry_strike", "spx_gamma_expiry_strike", "session_date", "expiry", 1,
         providers=("uw",)),
    # The whole expiry chain's greek grid, the measure the board's DTE bands are written in. Same one-session
    # window as its sibling: both are one UW snapshot of a closed session.
    Need("market.spx_greek_expiry_strike", "spx_greek_expiry_strike", "spx_greek_expiry_strike", "session_date",
         "expiry", 1, providers=("uw",)),
    # #643: the economic calendar, fetched hourly; a day is its newest snapshot. A day old is late. Market 6 (#1433):
    # TradingView and the Fed; UW's calendar was removed 5 Dec 2026 and its stored days are served as they were.
    Need("market.economic_calendar", "economic_calendar", "economic_event", "snapshot_date", "event", 1,
         max_lag_unit=DAYS, providers=("tradingview", "fed")),
    # #807: the FDA calendar, fetched hourly beside the economic one; a day is its newest snapshot. A day old is late.
    # The SEC's 8-Ks and the Federal Register since market 6; UW's was removed 5 Dec 2026, its stored days kept.
    Need("market.fda_calendar", "fda_calendar", "fda_event", "snapshot_date", "ticker", 1,
         max_lag_unit=DAYS, providers=("sec", "federalregister")),
    # #1753: AI infrastructure debt held by US registered funds, TickerInside's quarterly data sets. No day column:
    # a data set comes once a quarter on a day nobody announces, so the need is present or absent, never stale.
    Need("market.ai_debt", "ai_debt", "ai_debt", None, "row_key", 0, providers=("tickerinside",)),
    # #1855: Finnhub's IPO calendar, fetched daily; a day is its newest snapshot. Two days old is late.
    Need("market.ipo_calendar", "ipo_calendar", "ipo_event", "snapshot_date", "name", 2,
         max_lag_unit=DAYS, providers=("finnhub",)),
    # #1857: Finnhub's market stories (hourly) and the watch-list names' stories (daily), a week of each served.
    Need("market.market_news", "market_news", "market_news", "source_as_of", "news_id", 1,
         max_lag_unit=DAYS, providers=("finnhub",)),
    Need("market.company_news", "company_news", "company_news", "source_as_of", "ticker", 2,
         max_lag_unit=DAYS, providers=("finnhub",)),
    # #1819: Kalshi's odds for Fed decisions and inflation, read twice a day; a day old is late. Implied Probability only.
    Need("market.prediction_odds", "prediction_odds", "prediction_market", "snapshot_date", "market_ticker", 1,
         max_lag_unit=DAYS, providers=("kalshi",), board_only=True),
    # ── The delisted history (serving kind ``delisted``, #1219) ─────────────────────────────────────────────────
    # Served through the needs layer so its readers are visible in the registry and on Settings (avo's shape of
    # 20 Nov 2026). **No live board reads them**: the measuring paths only (forecast-ledger hit rate, AG-score
    # validation, a later backtest) and a survivorship note on a historical statistic.
    # ``day_column`` is None on purpose, for both. This layer is a **history**, and deliberately behind: the CRSP
    # subscription ends at ``wrds_history.CRSP_LAST_YEAR`` and the build runs monthly, so the newest row is a year
    # or more old by design and any ``max_lag`` in sessions or days would read ``stale`` with nothing wrong. A need
    # with no day of its own is present or absent, never stale — which is the true question here.
    # No ``ask_required``, like ``prices.bars``: ``read.delisted_bars`` takes ``security_ids`` with **no default**,
    # so there is no "asked for nothing" case to declare. ``market.delisted_security``'s reader defaults it to
    # ``None``, which in ``rcdata.read`` means every row, so it has none either.
    Need("market.delisted_price_bar", "delisted_bars", "delisted_price_bar_daily", None, "security_id", 0,
         ask_param="security_ids", providers=("wrds",)),
    Need("market.delisted_security", "delisted_securities", "delisted_security", None, "security_id", 0,
         ask_param="security_ids", providers=("wrds",)),
    # ── Ownership ───────────────────────────────────────────────────────────────────────────────────────────────
    # FINRA settles twice a month (mid-month and month end) and publishes about a week later, so the newest settlement
    # is routinely 10 to 27 calendar days old. 35 lets a holiday-late release through and reads "not stored" once a
    # whole release is missed (#287, owner's B, 9 Nov 2026). Default chosen in #287; change it if avo prefers.
    Need("ownership.short_interest", "finra_short_interest", "finra_short_interest", "settlement_date", "ticker", 35,
         max_lag_unit=DAYS, ask_param="tickers", normalize=TICKER, providers=("finra",)),
    # ── The earnings calendar a screener card shows (step B) ────────────────────────────────────────────────────
    # The options layer's screener calendar; ``core.earnings_dates`` joins it with ``fundamentals.earnings_event``.
    # avo, 29 Oct 2026: the calendar's freshness is **one session**. It settles the contradiction the boards carried
    # (``earnings_dates.MAX_AGE_DAYS`` said 4 calendar days, ``stored_inputs.MAX_LAG`` said 1 session for the same
    # calendar); the stricter of the two wins, so a calendar older than the last session is not read at all.
    Need("earnings.next", "option_screener", "option_screener_daily", "session_date", "ticker", 1,
         providers=("uw",)),
    # ── The fundamentals layer ──────────────────────────────────────────────────────────────────────────────────
    # The filings-driven needs are as old as the newest filing, so their window is wide: a company that has not
    # filed in a month is not stale data, it is a company that has not filed.
    Need("fundamentals.statements", "statements", "fundamental_fact", "period_end", "cik", 65,
         ask_param="cik", ask_list=False, providers=("sec",)),
    # A company's facts are read when it files, so one company's day is as old as its last report (95 sessions, as
    # ``earnings_reported``); the whole table is read into every day (#3071).
    Need("fundamentals.companies", "fundamental_companies", "fundamental_company", "facts_as_of", "cik", 95,
         table_max_lag=5, ask_param="tickers", ask_column="ticker", normalize=TICKER, providers=("sec",)),
    # Finnhub's and Alpha Vantage's calendars and the 8-K item 2.02 fill it (fundamentals/tables.py `_earnings`);
    # no UW row. Finnhub's is the served day since #1860 (avo, 9 Dec 2026), Alpha Vantage's the fallback.
    Need("fundamentals.earnings_event", "earnings_events", "earnings_event", "report_date", "cik", 1,
         providers=("sec", "finnhub", "alphavantage")),
    # Alpha Vantage's new quarters, Yahoo's history (#1643); UW's rows up to 30 Nov 2026 stay frozen, never fetched
    # again (avo 5 Dec 2026), so UW is no provider of this need.
    Need("fundamentals.earnings_reported", "earnings_reported", "earnings_reported", "period_end", "cik", 95,
         providers=("alphavantage", "yfinance")),
    # The day each past quarter was reported: Compustat's ``rdq`` first, then the 8-K item 2.02 and Alpha Vantage's
    # day, the frozen UW day last (#1181, #1649; no UW fetch since 5 Dec 2026).
    # 95 days like ``earnings_reported``: the newest row is a quarter end, so it is up to a quarter old by design.
    Need("fundamentals.report_history", "earnings_report_history", "earnings_report_history", "period_end", "cik",
         95, providers=("wrds", "sec", "alphavantage")),
    # Audit Analytics' restatements, late filings, officer changes and auditor opinions (#1181 step C, #3457). WRDS renews them
    # once a quarter, so the newest row can be more than three months old by design: 95 sessions, as the two above.
    Need("fundamentals.audit_flags", "audit_flags", "audit_flag", "file_date", "cik", 95, providers=("wrds",)),
    # The words spoken on the last reported earnings call (#1214). The table carries no call date -- the provider
    # sends a fiscal quarter label and no date -- so the day is the fetch day, and the bound is a quarter and a
    # month: a company reports every quarter, so nothing fetched for one in 120 days means the stored call is no
    # longer its latest. ``ask_required`` because the text is tens of KB a call.
    Need("earnings.transcript", "earnings_transcript", "earnings_transcript", "source_as_of", "ticker", 120,
         max_lag_unit=DAYS, ask_param="tickers", ask_required=True, normalize=TICKER,
         providers=("alphavantage",)),
    # Alpha Vantage's own fiscal calendar per company (#1870): the year end month and the newest reported quarter's
    # label, which the transcript fetch and R8's quarter check read. Refreshed when a company reports, so a quarter
    # and a month, as the transcripts.
    Need("earnings.fiscal_calendar", "fiscal_calendar", "fiscal_calendar", "source_as_of", "ticker", 120,
         max_lag_unit=DAYS, ask_param="tickers", ask_required=True, normalize=TICKER,
         providers=("alphavantage",)),
    Need("fundamentals.filings", "filing_items", "filing_item", "filing_date", "cik", 1,
         ask_param="ciks", providers=("sec",)),
    Need("fundamentals.segments", "segments", "segment_revenue", "period_end", "cik", 65,
         ask_param="cik", ask_list=False, providers=("sec",)),
    Need("fundamentals.customers", "customers", "customer_share", "period_end", "cik", 65,
         ask_param="cik", ask_list=False, providers=("sec",)),
    # A peer group carries no date of its own: it is present or absent, never stale.
    Need("fundamentals.peers", "peers", "peer_group", None, "cik", 65,
         ask_param="cik", ask_list=False, providers=("sec",)),
    Need("fundamentals.revision", "revisions", "fundamental_revision", "datadate", "cik", 65, providers=("wrds",)),
    # ── The SEC form reader (#757, serving kind ``sec_forms``) ───────────────────────────────────────────────────
    # An annual report is up to fifteen months old by design -- a 10-K filed in February covers the year before --
    # so these four are counted in calendar days and not in sessions, and 400 days is the same bound the
    # fundamentals layer already uses for an annual-only filer (``annual_statement_older_than_400_days``).
    # Each has a reader of its own and a ``where``: a need filters on its key column, and four of them share one
    # table keyed by ``cik``, so without it ``sec.proxy`` would read fresh off a ``whole`` row. ``ask_required``
    # because the text is gigabytes: nothing is answered unless a company is named.
    # The whole table is judged by its newest filing day (#2377, avo 17 Dec 2026 01:22 "123 tavsiyeyi kabul"): SEC
    # filings come every business day and the sections are fetched nightly, so 14 days of nothing new is a stopped
    # fetch, not a quiet market. 14, not the issue's 7, for the Christmas weeks; release has its own bound
    # (the measured gaps are at ``TABLE_MAX_LAG_DAYS``).
    Need("sec.whole", "form_whole", "filing_section", "filing_date", "cik", 400, max_lag_unit=DAYS,
         table_max_lag=TABLE_MAX_LAG_DAYS,
         ask_param="ciks", ask_required=True, where="section = 'whole'", providers=("sec",)),
    Need("sec.business", "form_business", "filing_section", "filing_date", "cik", 400, max_lag_unit=DAYS,
         table_max_lag=TABLE_MAX_LAG_DAYS,
         ask_param="ciks", ask_required=True, where="section = 'business'", providers=("sec",)),
    Need("sec.proxy", "form_proxy", "filing_section", "filing_date", "cik", 400, max_lag_unit=DAYS,
         table_max_lag=TABLE_MAX_LAG_DAYS,
         ask_param="ciks", ask_required=True, where="section = 'proxy'", providers=("sec",)),
    # The earnings press release (#1214) is the one section of this table that is not an annual report's or a
    # proxy's: a company files one every quarter, so 200 days is the bound a reported quarter can age by before
    # the words are no longer about the quarter being scored (``store_reads.RELEASE_MAX_AGE_DAYS``).
    Need("sec.release", "form_release", "filing_section", "filing_date", "cik", 200, max_lag_unit=DAYS,
         table_max_lag=RELEASE_TABLE_MAX_LAG_DAYS,
         ask_param="ciks", ask_required=True, where="section = 'release'", providers=("sec",)),
    Need("sec.note", "form_notes", "filing_note", "filing_date", "cik", 400, max_lag_unit=DAYS,
         table_max_lag=TABLE_MAX_LAG_DAYS,
         ask_param="ciks", ask_required=True, providers=("sec",)),
    # ── The SEC reader tool (serving kind ``sec_reads``): a model's answers, asked by question and company. The
    # age is the filing's, as for the text the answer is about (above).
    Need("sec.read", "sec_reads", "read_answer", "filing_date", "cik", 400, max_lag_unit=DAYS,
         ask_param="ciks", ask_required=True, providers=("evren", "deepseek")),
    # ── Ownership ───────────────────────────────────────────────────────────────────────────────────────────────
    # The 13F period tables are quarterly by construction: a filing deadline 45 days after a quarter end means the
    # newest period is routinely a quarter old, which is the data, not staleness.
    Need("ownership.holders_13f", "holders_13f", "sec13f_ticker_period", "period", "ticker", 65,
         ask_param="tickers", normalize=TICKER, providers=("sec",)),
    Need("ownership.periods_13f", "periods_13f", "sec13f_periods", "filed_through", "period", 65,
         providers=("sec",)),
    # Where a ticker's 13F flow breaks: the filers that started or stopped reporting it in a settled quarter (#732).
    Need("ownership.filer_breaks_13f", "filer_breaks_13f", "sec13f_filer_breaks", "period", "ticker", 65,
         ask_param="tickers", normalize=TICKER, providers=("sec",)),
    # What each investor type (UW's institution tags) holds most, per quarter (#760).
    Need("ownership.type_holdings_13f", "type_holdings_13f", "sec13f_type_holdings", "period", "tag", 65,
         providers=("sec", "uw")),
    # Each investor type's value per sector and its dollars bought and sold, per quarter (#788).
    Need("ownership.type_sector_13f", "type_sector_13f", "sec13f_type_sector", "period", "tag", 65,
         providers=("sec", "uw")),
    Need("ownership.type_flow_13f", "type_flow_13f", "sec13f_type_flow", "period", "tag", 65,
         providers=("sec", "uw")),
    Need("ownership.shortable", "shortable", "ibkr_shortable", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("ibkr",)),
    Need("ownership.threshold", "threshold_list", "regsho_threshold", "list_date", "ticker", 1,
         providers=("nasdaqtrader", "nyse")),
    # The SEC publishes fails to deliver in half-month files about 15 days after each half: the 1st-15th half at the
    # month's end, the rest about the 15th of the next month (measured 21 Dec 2026, Last-Modified of cnsfails
    # 2026-06a to 2026-11b), so the newest settlement is routinely up to 33 calendar days old just before a release
    # (15 Jul to 17 Aug 2026). In sessions (10 until #2334 NC2-D6) the store read stale with nothing missed; 40 days
    # lets a release a week late through, and one missed release (about 48 days) still reads late.
    Need("ownership.ftd", "fails_to_deliver", "sec_ftd", "settlement_date", "ticker", 40,
         max_lag_unit=DAYS, ask_param="tickers", normalize=TICKER, providers=("sec",)),
    Need("ownership.insider", "insider_transactions", "insider_transactions", "filed", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("sec",)),
    # The private companies registered funds hold (#1674, Value Chain's chip). N-PORT is quarterly and public about
    # 60 days after the quarter, and the table keeps the newest quarter only, so its newest report is routinely 90 to
    # 150 days old; 150 days reads "stale" once a whole quarter is missed.
    Need("ownership.fund_private_marks", "fund_private_marks", "fund_private_holding", "period_to", "company_key", 150,
         max_lag_unit=DAYS, ask_param="keys", providers=("sec",)),
    # The debt registered funds hold per listed company and N-PORT quarter (#1925), read by the Credit Report's
    # own-count section (#1753); quarterly like fund_private_marks, so 150 days.
    Need("ownership.fund_debt", "fund_debt", "fund_debt_holding", "period_to", "ticker", 150, max_lag_unit=DAYS,
         ask_param="tickers", ask_required=True, normalize=TICKER, providers=("sec",)),
    Need("ownership.beneficial", "beneficial_ownership", "beneficial_ownership", "filed", "ticker", 5,
         ask_param="tickers", normalize=TICKER, providers=("sec",)),
    # ── Options ─────────────────────────────────────────────────────────────────────────────────────────────────
    # chain, strikes, expiries, daily and earnings.options: the ThetaData chain since #2017/#2019; UW's rows end
    # 2026-12-04 and stay as history.
    Need("options.chain", "option_chain", "option_eod", "session_date", "ticker", 1,
         ask_param="ticker", ask_list=False, normalize=TICKER, providers=("thetadata", "uw")),
    Need("options.strikes", "option_strikes", "option_strike", "session_date", "ticker", 1,
         ask_param="ticker", ask_list=False, normalize=TICKER, providers=("thetadata", "uw")),
    Need("options.expiries", "option_expiries", "option_expiry", "session_date", "ticker", 1,
         ask_param="ticker", ask_list=False, normalize=TICKER, providers=("thetadata", "uw")),
    Need("options.daily", "option_daily", "option_daily", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("thetadata", "uw")),
    # 2: a session's trades are asked the next morning and served by the build after it (#2018)
    Need("options.prints", "option_prints", "option_print", "session_date", "ticker", 2,
         ask_param="ticker", ask_list=False, normalize=TICKER, providers=("thetadata", "uw")),
    Need("options.flow", "option_flow", "option_flow_daily", "session_date", "ticker", 2,
         ask_param="tickers", normalize=TICKER, providers=("thetadata",)),
    # A finished history (#2963): present or absent, never stale, as ``market.delisted_security``.
    Need("options.report_days", "report_option_days", "report_option_cover", None, "security_id", 0,
         ask_param="security_ids", providers=("thetadata",)),
    Need("options.iv", "iv_history", "iv_daily", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("uw", "ibkr", "thetadata")),
    Need("options.screener", "option_screener", "option_screener_daily", "session_date", "ticker", 1,
         providers=("uw",)),
    # #746: the market's far-dated contracts and their next-session open interest; the LEAPS board's one read.
    Need("options.far_contracts", "far_contracts", "option_far_contract", "session_date", "ticker", 1,
         providers=("thetadata", "ibkr", "uw")),
    # The SPX Gamma board without UW (options 5): the evening SPX/SPXW chain, by expiry and strike; from ThetaData
    # since plan v3.2 step 1 (F36), IBKR's rows kept for the sessions it wrote.
    Need("options.spx_chain", "spx_chain_expiry_strike", "spx_chain_expiry_strike", "session_date", "expiry", 1,
         providers=("thetadata", "ibkr")),
    # The Earnings Radar liquidity gate and expected move without UW (options 4): the ThetaData chain's sums since 12 Dec
    # 2026 (owner thetadata), the nightly Alpaca chain's before.
    Need("options.liquidity", "expiry_liquidity", "option_expiry_liquidity", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("thetadata", "alpaca")),
    # The Implied Probability board without UW (options 6, #2001): the Option watch + earnings names' chain, from ThetaData since
    # plan v3.2 step 2 (#2015), Alpaca's for the sessions ThetaData has none of.
    Need("options.quotes", "option_quotes", "option_quote", "session_date", "ticker", 1,
         ask_param="ticker", ask_list=False, normalize=TICKER, providers=("thetadata", "alpaca")),
    Need("earnings.options", "earnings_options", "er_options", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("thetadata", "uw")),
    # #644: the ``/earnings/{ticker}`` tape the earnings set's evening fetch stores — the print history and the
    # upcoming event the Earnings Radar board scored from a live request per name until now. Its day column is
    # ``session_date``, the evening it was fetched, and the lag is one session like the rest of the set: a name is
    # only in the set on the two evenings before its report, so a name whose newest row is older than that is one
    # the board asks live.
    Need("earnings.tape", "earnings_tape", "earnings_tape", "session_date", "ticker", 1,
         ask_param="tickers", normalize=TICKER, providers=("uw",)),
    # ── The prices store's remaining reads ──────────────────────────────────────────────────────────────────────
    Need("prices.actions", "actions", "corporate_action", "ex_date", "security_id", 1,
         ask_param="security_ids", providers=("alpaca",)),
    # ``latest_market`` returns a row keyed ``ticker``; the table itself is keyed ``security_id``.
    Need("prices.latest", "latest_market", "market_cap_daily", "session_date", "ticker", 1,
         table_key_column="security_id", ask_param="tickers", normalize=TICKER, providers=("alpaca",)),
    # The screener prefilter's pair (#642 F9): newest close and average daily volume, keyed like ``prices.latest``.
    Need("prices.volume", "latest_volume", "price_bar_daily", "session_date", "ticker", 1,
         table_key_column="security_id", ask_param="tickers", normalize=TICKER, providers=("alpaca",)),
    # The two second-source reports (Karar 32-B): the WRDS comparison is a monthly attended run, so its freshness
    # is counted in calendar days - a month-old report is not stale, and in sessions the number would mean
    # something else. The revision log is written by every serving build, so it is counted in sessions like the
    # bars it revises.
    # ``ask_list=False``: ``price_source_diff`` takes one comparison name, not a list. With the default a caller's
    # ``?comparison=crsp_vs_alpaca`` arrived as a list, stringified to "['crsp_vs_alpaca']" and matched no row -
    # an empty answer where the row exists, with no error (the delta review).
    Need("prices.wrds_diff", "price_source_diff", "wrds_price_diff", "as_of", "comparison", 35, DAYS,
         ask_param="comparison", ask_list=False, providers=("wrds",)),
    Need("prices.revision", "price_revisions", "price_revision", "session_date", "security_id", 1,
         ask_param="security_ids"),
    Need("prices.security_ids", "security_ids", "security_symbol", "valid_from", "symbol", 5,
         ask_param="tickers", normalize=TICKER, providers=("alpaca",)),
)

NEEDS: dict[str, Need] = {n.name: n for n in _NEEDS}


class FromCatalog(Mapping):
    """A board's ``{input: limit}`` map that answers from the catalog rather than from the copy it was built with.

    The catalog is the single owner of a freshness number (avo, 29 Oct 2026), and a board that still wants its
    limits as a mapping (Earnings Radar's ``MAX_LAG``, SPX Gamma's) wraps a function that reads them from ``NEEDS``.
    A ``Mapping`` and not a ``dict`` subclass (the review's m3): seeding a dict subclass at import made ``.copy()``
    and ``json.dumps`` answer with the import-time snapshot while ``[]`` answered with the live number - two
    answers from one map, which is the drift this whole arrangement exists to prevent.
    """

    def __init__(self, source: Callable[[], dict]):
        self._source = source

    def __getitem__(self, key):
        return self._source()[key]

    def get(self, key, default=None):
        return self._source().get(key, default)

    def __iter__(self):
        return iter(self._source())

    def __len__(self):
        return len(self._source())

    def copy(self) -> dict:
        return dict(self._source())

    def __repr__(self):
        return repr(self._source())

    def __eq__(self, other):
        return self._source() == other

    __hash__ = None

    def __setitem__(self, key, value):
        raise TypeError(f"{key!r} belongs to the need catalog (avo, 29 Oct 2026): set it there, not here")
