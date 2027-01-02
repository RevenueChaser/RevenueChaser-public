"""The Settings / Data screen's own lists, kept beside the need catalog.

The screen shows one card per **dataset** — what it is called in plain words, how often it is meant to run, what
share of the names it should cover, which column dates its newest write — and the catalog records one row per
**need**. Those are two grains, so the screen's facts live here, in the catalog's own package, rather than in the
screen: a need added to the catalog and a dataset added to the screen are then one edit in one place, and
``module_settings/newdata.py`` reads these maps instead of keeping a copy (a write to its copy is refused).

Two columns, not one: ``Need.day_column`` is the day a board asks about (a quarter's ``period_end``, an earnings
``report_date``), while ``WRITTEN_COLUMN`` is the column that says how recently the dataset was written
(``filed``, ``source_as_of``) — which is what a freshness card shows. Seven tables differ, and
``test_the_rows_day_and_the_written_column_are_allowed_to_differ`` holds that difference open on purpose.
"""
from __future__ import annotations

from dataclasses import dataclass

from revenuechaser.core import sec_throttle
from revenuechaser.core.providers import evren


@dataclass(frozen=True)
class DatasetCard:
    """One dataset as the screen shows it. ``coverage_target`` of None means the dataset has no share to hit.

    ``step`` is its line in the build plan (1-7 the spine, 8 prices, 9 fundamentals, 10 ownership, 11 options and the
    market series), and ``role`` what it is to the data it writes: the ``first`` source, the ``only source``, one
    that ``fills`` what the first leaves open, a ``cross-check`` that is compared and not served, or the ``build``
    that writes the served tables from the others' Parquet. The control board's journey table shows both.
    """

    label: str
    cadence: str = "daily"
    coverage_target: float | None = None
    step: int = 0
    role: str = "first"
    #: The need whose ``max_lag`` says how old this dataset's newest row may be, for a dataset that is **checked**
    #: every session while its source **publishes** less often: FINRA's short interest and the SEC's fails-to-deliver
    #: are two releases a month, and Yahoo's estimates have days without a round (#2636), so a card counted in sessions
    #: read ``stale`` on a run that had nothing new to find
    #: and did its job (the data audit of 21 Nov 2026, section 12). None: one session, as every other daily card.
    lag_need: str | None = None
    #: A daily dataset whose newest row is the day of the newest filing or ledger, and whose source has days without one:
    #: its card counts the sessions since the last good **check**, not since that day (#3152). The number is the longest
    #: silence, in days, that still reads as quiet: past it a source that answers and brings nothing is late, then stale (one
    #: that does not answer is a failed check, #3195). Set above the longest gap since 2020 in the stored rows: House 9 days,
    #: Senate 19, TickerInside 4 (12 days held, Dec 2026).
    quiet_days: int | None = None
    #: One line of what the dataset fetches, for the Grafana Jobs board's rows (avo, 23 Nov 2026: the spine mock's
    #: sentences). No row count in it: that is a number the API serves beside it. None: the board shows ``label``.
    about: str | None = None
    #: The row's name on the Grafana Jobs board (the spine mock's job names). None: the board shows ``label``.
    short: str | None = None


#: The roles a card may name (``DatasetCard.role``).
ROLES = ("first", "only source", "fills", "cross-check", "build")


#: The screen's card per dataset. A dataset the store knows and this map does not raises in CI.
DATASETS: dict[str, DatasetCard] = {
    'alpaca/bars': DatasetCard('Daily bars (Alpaca, the tester: compared, never served)', coverage_target=0.99, step=8,
                                role='cross-check', about='Daily bars of the universe, compared with the served ones.',
                                short='Alpaca bars'),
    'alpaca/corporate_actions': DatasetCard('Corporate actions (Alpaca)', step=8, role='first',
                                             about='Splits, dividends and symbol changes.', short='Alpaca actions'),
    'alphavantage/listing_status': DatasetCard('Every US listing, the ETF list (Alpha Vantage)', step=1, role='first',
                                               about='Active and delisted US names.',
                                               short='Alpha Vantage listing'),
    'alphavantage/earnings_calendar': DatasetCard('Earnings calendar (Alpha Vantage)', step=9, role='fills'),
    'finnhub/earnings_calendar': DatasetCard('Earnings calendar with the hour (Finnhub)', step=9, role='first'),
    'nasdaq/earnings_calendar': DatasetCard('Earnings calendar snapshots (Nasdaq)', step=9, role='cross-check'),
    'finnhub/recommendation': DatasetCard('Analyst rating counts by month (Finnhub)', step=9, role='first'),
    'alphavantage/earnings': DatasetCard('Reported EPS of new quarters (Alpha Vantage)', step=9, role='first'),
    'alphavantage/earnings_transcripts': DatasetCard('Earnings call transcripts (Alpha Vantage)', step=9,
                                                     role='first'),
    'finra/short_interest': DatasetCard('Short interest (FINRA, two releases a month)', step=10, role='first',
                                       lag_need='ownership.short_interest'),
    'finra/short_volume': DatasetCard('Daily short sale volume (FINRA, off-exchange trades)', step=10, role='first',
                                      about='Short and total volume reported to FINRA, per symbol and day.',
                                      short='FINRA short volume'),
    'fundamentals/tables': DatasetCard('Fundamentals (served tables, peers, build issues)', step=9, role='build'),
    'funds/index_holdings': DatasetCard('Index membership (ETF holdings files)', step=6, role='first',
                                        about='Membership of the indexes the fund files carry (S&P, Russell, Dow).',
                                        short='Index fund files'),
    'funds/etf_holdings': DatasetCard('ETF holdings, whole: 59 funds daily (SPDR, iShares, Unusual Whales), every other ETF '
                                      'every 30 days (Unusual Whales)', step=6,
                                      role='only source',
                                      about='What each ETF holds, read daily.',
                                      short='ETF holdings'),
    'ibkr/iv_history': DatasetCard('One year of 30-day implied volatility per list name (IBKR)', coverage_target=None, step=11, role='first'),
    'uw/iv_history': DatasetCard('UW interpolated IV (1-365 days) of every session since 4 Jan 2024, per name (back-fill)', coverage_target=None, step=11, role='first'),
    'ibkr/shortable': DatasetCard('Borrow fee and shares available (IBKR file)', step=10, role='first'),
    'market_series': DatasetCard('Market series', coverage_target=None, step=11, role='first'),
    'openfigi/map': DatasetCard('OpenFIGI map of the CUSIPs', step=4, role='only source',
                                about='CUSIP to FIGI and security type (stock, ETF, preferred).',
                                short='OpenFIGI map'),
    'ownership/serve': DatasetCard('13F totals per ticker and quarter', step=10, role='build'),
    'prices/serving': DatasetCard('Prices store (bars, actions, factors, shares, market cap)', step=8, role='build',
                                   about='Bars, actions, factors, shares and market cap into prices.duckdb.',
                                   short='Prices build'),
    # #1219: the delisted history, its own file beside prices (survivorship). Attended, with the monthly WRDS run.
    'delisted/serving': DatasetCard('Delisted history: dead names\' bars, actions and delistings (CRSP)',
                                    cadence='monthly', coverage_target=None, step=8, role='build'),
    'regsho/threshold': DatasetCard('Reg SHO threshold lists', step=10, role='first'),
    'tickerinside/ownership': DatasetCard('Passive ownership: percent held by US ETFs (TickerInside)', step=10,
                                          role='only source', quiet_days=7),
    'sec/13dg': DatasetCard('5% owners (Schedules 13D and 13G)', step=10, role='first'),
    'sec/13f': DatasetCard('13F holdings (SEC data sets, then forms)', step=10, role='first'),
    'sec/13f_sets_listed': DatasetCard('13F data sets the SEC has published (closes a quarter)', coverage_target=None,
                                       step=10, role='first'),
    'sec/13f_list': DatasetCard('Official List of Section 13(f) Securities, per quarter (SEC)', cadence='weekly',
                                coverage_target=None, step=10, role='first'),
    'sec/nport': DatasetCard('Fund holdings from the Form N-PORT data sets, newest quarter (SEC)', cadence='monthly',
                             coverage_target=None, step=10, role='first'),
    'sec/company_tickers_exchange': DatasetCard('SEC ticker and exchange file', step=1, role='first',
                                                about='Every listed name: ticker, exchange, CIK.',
                                                short='SEC tickers + exchange'),
    'sec/company_tickers_mf': DatasetCard('SEC fund file (the ETF universe)', step=1, role='first',
                                          about='Every fund and share class; the ETF candidates.',
                                          short='SEC fund file'),
    'sec/ncen': DatasetCard('Form N-CEN data sets: fund type, index, assets (SEC)', step=1, role='fills',
                            about="Funds' annual reports: ETF facts.",
                            short='SEC N-CEN'),
    'sec/companyfacts': DatasetCard('SEC company facts (re-read on the filing day)', step=9, role='first'),
    'sec/cover_shares': DatasetCard('Shares per class (SEC filing covers)', step=8, role='first',
                                     about='Shares outstanding per class, from 10-K and 10-Q covers.',
                                     short='SEC cover shares'),
    'sec/filings': DatasetCard('SEC filing lists, 8-K items and report texts', step=9, role='first'),
    'sec/earnings_releases': DatasetCard('Day and hour of every earnings release (SEC)', step=9, role='first',
                                         short='SEC earnings releases'),
    'sec/form4': DatasetCard('Insider transactions (Form 4)', step=10, role='first'),
    'sec/fsds': DatasetCard('SEC Financial Statement Data Sets (the check)', step=9, role='fills'),
    'sec/forms': DatasetCard('Filing sections and note blocks, cut from the stored documents (no request)',
                             coverage_target=None, step=9, role='build'),
    'sec/reads': DatasetCard("A model's answers to the boards' questions about a filing (EVREN, DeepSeek)",
                             coverage_target=None, step=9, role='only source'),
    'house/ptr': DatasetCard('Congress trades: House members\' transaction reports (House Clerk)', step=10,
                             role='only source', quiet_days=14),
    'senate/ptr': DatasetCard('Congress trades: senators\' transaction reports (Senate eFD, through the VPN)',
                              step=10, role='only source', quiet_days=28),
    'lda/lobbying': DatasetCard('Lobbying reports per company and quarter (Senate Office of Public Records, LDA.gov)',
                                coverage_target=None, step=10, role='only source'),
    'gleif/lei': DatasetCard('Legal entity (LEI) behind each ISIN (GLEIF, weekly)', step=10, role='only source'),
    'sec/adv': DatasetCard('Investment advisers and their private funds (SEC Form ADV, monthly files)', cadence='quarterly',
                           coverage_target=None, step=10, role='only source'),
    'sec/ftd': DatasetCard('Fails to deliver (SEC, two releases a month)', step=10, role='first',
                           lag_need='ownership.ftd'),
    'spine/security': DatasetCard('Identity spine (security, tiers, history)', coverage_target=0.98, step=7, role='build',
                                  about='Link, type, tier, index vote, ETF identity, my_universe.',
                                  short='Spine build'),
    'uw/option_list': DatasetCard('Options of SPX and the option list (Unusual Whales)', coverage_target=0.95, step=11, role='first'),
    'uw/far_contracts': DatasetCard('Far-dated contracts and their next-day open interest (Unusual Whales)', coverage_target=0.95, step=11, role='first'),
    'ibkr/far_contracts': DatasetCard('Far-dated contracts: evening open interest and volume (IBKR)', coverage_target=0.95, step=11, role='first'),
    'ibkr/earnings_straddle': DatasetCard('Earnings straddle: expected move of the coming reporters (IBKR)', coverage_target=0.95, step=11, role='first'),
    'ibkr/spx_chain': DatasetCard('SPX and SPXW evening chain, +-10 % of spot, IBKR model greeks (IBKR)', coverage_target=0.95, step=11, role='first'),
    'thetadata/option_chain': DatasetCard('Whole-market evening chain, cutoff quote, OI, our greeks (ThetaData)', coverage_target=0.95, step=11, role='first'),
    'thetadata/option_trades': DatasetCard('Every option trade of SPX and the served names, by side (ThetaData)', coverage_target=0.95, step=11, role='first',
                                             lag_need='options.flow'),
    'thetadata/far_contracts': DatasetCard('Far-dated contracts of the whole market: evening OI and volume (ThetaData)', coverage_target=0.95, step=11, role='first'),
    'thetadata/report_option_days': DatasetCard('Option days before past earnings reports, loaded once by hand (ThetaData)', cadence='quarterly', step=11, role='only source'),
    'thetadata/iv_history': DatasetCard('A year of 30-day IV before the evening chain, served names (ThetaData)', coverage_target=0.95, step=11, role='first'),
    'thetadata/spx_chain': DatasetCard('SPX and SPXW evening chain, whole, 16:15 quote, our greeks (ThetaData)', coverage_target=0.95, step=11, role='first'),
    'thetadata/vix_chain': DatasetCard('VIX and VIXW evening chain, whole, ThetaData greeks, from 2016 (ThetaData)', coverage_target=0.95, step=11, role='first'),
    'alpaca/option_chain': DatasetCard('Nightly option chain of my_universe, our IV and greeks (Alpaca)', coverage_target=0.95, step=11, role='first'),
    'uw/option_screener': DatasetCard('Earnings options: calendar, screener and earnings set (Unusual Whales)', coverage_target=0.95, step=11, role='first'),
    'uw/spot_expiry_strike': DatasetCard('SPX expiry-strike (Unusual Whales)', coverage_target=0.95, step=11, role='first'),
    # shortcut: the hourly dataset's card (#643) says daily, so the screen reads it late after a day without a run,
    # not an hour; an "hourly" card cadence needs newdata's CYCLE_DAYS to learn it first.
    'public/economic_calendar': DatasetCard('Economic calendar: US releases (TradingView) and Fed speeches, FOMC and '
                                            'the Beige Book (Fed)', step=11, role='first'),
    'public/fda_calendar': DatasetCard("FDA calendar: PDUFA dates from the companies' 8-Ks (SEC) and advisory "
                                       'committee meetings (Federal Register)', step=11, role='first'),
    'tickerinside/ai_debt': DatasetCard('AI infrastructure debt held by US funds: each data set, kind and borrower '
                                        '(TickerInside, from SEC N-PORT)', step=11, role='first'),
    'finnhub/ipo_calendar': DatasetCard('IPO calendar: listings of the last four months and the next four, by day '
                                        '(Finnhub)', step=11, role='first'),
    'finnhub/market_news': DatasetCard('Market news: general and merger stories of the last week (Finnhub)',
                                       step=11, role='first'),
    'finnhub/company_news': DatasetCard("Company news: the watch-list names' stories of the last week, read by the "
                                        'list a click on a name opens (Finnhub)', step=11, role='first'),
    'kalshi/macro_odds': DatasetCard('Market odds for Fed decisions and inflation (Kalshi; stays on this machine)',
                                     step=11, role='only source'),
    'finnhub/logo': DatasetCard('Company logos of the v2 symbol tiles (Finnhub; files, not served as a table)',
                                step=11, role='only source'),
    'tickerinside/archive': DatasetCard('TickerInside fund holdings and flows, each night\'s changed files kept '
                                        '(internal archive, not served)', step=11, role='only source'),
    'uw/greek_expiry_strike': DatasetCard('SPX greek exposure by expiry and strike, whole chain (Unusual Whales)', coverage_target=0.95, step=11, role='first'),
    'wrds/audit': DatasetCard('Restatements, late filings and officer changes (WRDS: Audit Analytics)', step=9,
                               role='only source'),
    'wrds/co_hgic': DatasetCard('Compustat GICS history (WRDS)', step=5, role='fills',
                                about='GICS sector, company CIK, country.',
                                short='Compustat companies'),
    'wrds/funda': DatasetCard('Compustat annual fundamentals (WRDS, the revision check)', step=9, role='cross-check'),
    'wrds/exrt': DatasetCard('Daily exchange rates for non-USD filers (WRDS: Compustat)', step=9, role='first'),
    'wrds/fundq': DatasetCard('Compustat quarterly fundamentals (WRDS, the revision check)', step=9, role='cross-check'),
    'wrds/idxcst_his': DatasetCard('Compustat index constituents (WRDS, the membership check)', step=6, role='cross-check',
                                   about='S&P 500 / 400 / 600 membership over time.',
                                   short='S&P constituents history'),
    'wrds/prices': DatasetCard('Price history and actions (WRDS: Compustat, CRSP)', step=8, role='first',
                                 about='Daily prices, splits and dividends since 1983; the served history.',
                                 short='Compustat prices'),
    'wrds/sec_idhist': DatasetCard('Compustat securities and identifier history (WRDS)', step=3, role='fills',
                                   about='gvkey, CUSIP, active or delisted, delisting date.',
                                   short='Compustat securities'),
    'wrds/segments': DatasetCard('Compustat segments and customers (WRDS)', step=9, role='fills'),
    'yfinance/estimates': DatasetCard('Analyst estimates (yfinance)', step=9, role='fills',
                                      lag_need='fundamentals.estimates'),
    'yfinance/earnings': DatasetCard('Reported EPS history (yfinance)', step=9, role='first'),
    'yfinance/upgrades': DatasetCard('Dated analyst rating and price target changes (yfinance)', step=9, role='first',
                                     short='Yahoo analyst actions'),
    'yfinance/fx': DatasetCard('Daily exchange rates for non-USD filers (Yahoo)', step=9, role='fills'),
    'tradingview/float': DatasetCard('Float (TradingView)', step=8, role='first',
                                       about='Free float per name, the served float.', short='TradingView float'),
    'yfinance/float': DatasetCard('Float check (Yahoo)', step=8, role='cross-check',
                                    about="The old check of TradingView's float, not read since 28 Dec 2026; its rows stay.",
                                    short='Yahoo float'),
    'yfinance/bars': DatasetCard('Daily bars where Compustat has none (Yahoo)', step=8, role='fills',
                                   about="Bars, splits and dividends of the names Compustat does not price.",
                                   short='Yahoo bars'),
}

#: The column whose newest value dates a serving table's last write. Never ``Need.day_column``; see the note above.
WRITTEN_COLUMN: dict[str, str] = {
    'adj_factor': 'valid_to',
    'beneficial_ownership': 'filed',
    'audit_flag': 'source_as_of',
    'corporate_action': 'ex_date',
    'delisted_corporate_action': 'ex_date',
    'delisted_price_bar_daily': 'session_date',
    'delisted_security': 'delisting_date',
    'delisted_security_symbol': 'valid_to',
    'customer_share': 'document_date',
    'earnings_event': 'source_as_of',
    'earnings_report_history': 'source_as_of',
    'earnings_reported': 'source_as_of',
    'earnings_transcript': 'source_as_of',
    'fiscal_calendar': 'source_as_of',
    'earnings_tape': 'session_date',
    'economic_event': 'snapshot_date',
    'fda_event': 'snapshot_date',
    'ai_debt': 'source_as_of',
    'ipo_event': 'snapshot_date',
    'market_news': 'source_as_of',
    'company_news': 'source_as_of',
    'prediction_market': 'snapshot_date',
    'er_options': 'session_date',
    'estimate_latest': 'source_as_of',
    'recommendation_trend': 'source_as_of',
    'analyst_action': 'source_as_of',
    'earnings_release': 'filing_date',
    'etf': 'source_as_of',
    'etf_class': 'as_of',
    'etf_class_changes': 'as_of',
    'etf_holdings': 'as_of',
    'etf_theme': 'as_of',
    'filing_item': 'filing_date',
    'filing_note': 'filing_date',
    'filing_section': 'filing_date',
    'read_answer': 'filing_date',
    'finra_short_interest': 'settlement_date',
    'finra_short_volume': 'session_date',
    'fund': 'source_as_of',
    'fundamental_company': 'facts_as_of',
    'fundamental_fact': 'filed',
    'fundamental_revision': 'new_as_of',
    'source_difference': 'period_end',
    'gics_history': 'valid_from',
    'ibkr_shortable': 'session_date',
    'index_membership': 'valid_from',
    'insider_transactions': 'filed',
    'iv_daily': 'session_date',
    'market_cap_daily': 'session_date',
    'market_series': 'obs_date',
    'my_universe': 'source_as_of',
    'my_universe_changes': 'as_of',
    'option_daily': 'session_date',
    'option_eod': 'session_date',
    'option_expiry': 'session_date',
    'option_expiry_liquidity': 'session_date',
    'option_quote': 'session_date',
    'spx_chain_expiry_strike': 'session_date',
    'vix_chain_expiry_strike': 'session_date',
    'option_far_contract': 'session_date',
    'option_far_print': 'session_date',
    'option_print': 'session_date',
    'option_flow_daily': 'session_date',
    'report_option_day': 'session_date',
    'report_option_cover': 'session_date',
    'option_screener_daily': 'session_date',
    'option_strike': 'session_date',
    'price_bar_daily': 'session_date',
    'price_revision': 'session_date',
    'regsho_threshold': 'list_date',
    'etf_holdings_nport': 'report_date',
    'etf_holdings_nport_history': 'report_date',
    'sec13f_corrected': 'period',
    'sec13f_cusip_map': 'period',
    # The day the SEC's data-set page first listed the set, which is when this row was written; ``last_day`` is the
    # end of the set's own filing window, not a write.
    'sec13f_data_sets': 'first_seen',
    'sec13f_filer_breaks': 'period',
    'sec13f_filer_holdings': 'period',
    'sec13f_filer_options': 'period',
    'sec13f_filer_period': 'period',
    'sec13f_filer_style': 'period',
    'sec13f_filer_type': 'as_of',
    'fund_swap_exposure': 'report_date',
    'fund_private_holding': 'period_to',
    'fund_debt_holding': 'period_to',
    'mf_holdings_nport': 'report_date',
    'mf_ticker_ownership': 'report_date',
    'etf_passive_ownership': 'as_of',
    'sec13f_filings': 'filed',
    'sec13f_late_reveals': 'period',
    'sec13f_option_exposure': 'period',
    'sec13f_option_holders': 'period',
    'sec13f_periods': 'period',
    'sec13f_prn_holders': 'period',
    'sec13f_prn_par': 'period',
    'sec13f_reported_by': 'period',
    'sec13f_ticker_period': 'period',
    'sec13f_type_flow': 'period',
    'sec13f_type_holdings': 'period',
    'sec13f_type_sector': 'period',
    'sec_ftd': 'settlement_date',
    'house_ptr': 'filing_date',
    'senate_ptr': 'filing_date',
    'lobbying_filing': 'posted',
    'gleif_isin_lei': 'date',
    'security': 'source_as_of',
    'security_history': 'valid_from',
    'security_symbol': 'valid_from',
    'segment_revenue': 'document_date',
    'shares_class': 'as_of',
    'spx_gamma_expiry_strike': 'session_date',
    'spx_greek_expiry_strike': 'session_date',
    'uw_institution': 'snapshot_date',
    'uw_institution_succession': 'snapshot_date',
    'wrds_price_diff': 'as_of',
}

#: Old ``.store`` tables a new dataset replaces, and the table that replaces each. Their reads in ``read_log`` are
#: the retirement count, read for ``RETIREMENT_DAYS`` days before the old table goes.
RETIRING: dict[str, str] = {
    'cftc_cot': 'market_series',
    'economic_calendar': 'economic_event',
    'estimate_snapshots': 'estimate_latest',
    'macro_series': 'market_series',
    'vol_index_daily': 'market_series',
}
RETIREMENT_DAYS = 14
#: How many days a weekly or a monthly dataset may go without a run before its card says "late".
CYCLE_DAYS = {"weekly": 8, "monthly": 35, "quarterly": 100}
#: Worst first, so a sort on this puts what needs attention at the top of the screen.
STATUS_ORDER = ("stale", "never", "late", "unchanged", "fresh")


def labels() -> dict[str, str]:
    return {name: card.label for name, card in DATASETS.items()}


def cadences() -> dict[str, str]:
    return {name: card.cadence for name, card in DATASETS.items()}


def lag_needs() -> dict[str, str]:
    """Only the datasets whose freshness is judged by a need's ``max_lag`` (``DatasetCard.lag_need``)."""
    return {name: card.lag_need for name, card in DATASETS.items() if card.lag_need}


def coverage_targets() -> dict[str, float | None]:
    """Every dataset, with its share or None — a card with no target is in the map, not missing from it."""
    return {name: card.coverage_target for name, card in DATASETS.items()}


def written_columns() -> dict[str, str]:
    return dict(WRITTEN_COLUMN)


# ── The control board (design v28, avo 30 Oct 2026) ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FileCard:
    """One serving file as the control board groups it: its steps in the build plan, and the one sentence that
    says which names it runs on (the universe above, or none, because it is not keyed by a name)."""

    steps: str
    words: str
    runs_on_universe: bool


#: The serving files in build order, the order the board's Fetch and Data sections list them in.
FILES: dict[str, FileCard] = {
    "spine": FileCard("Steps 1–7 · the spine", "sets the universe above: the tier sets come from this file", False),
    "prices": FileCard("Step 8 · prices and corporate actions", "runs on the universe at the top of this section",
                       True),
    "delisted": FileCard("Step 8 · the delisted history (survivorship)",
                         "not tied to the universe: every delisted PERMNO CRSP has, keyed on permno", False),
    "fundamentals": FileCard("Step 9 · fundamentals and earnings", "runs on the universe at the top of this section",
                             True),
    "sec_forms": FileCard("Step 9 · filing sections and notes",
                          "runs on the universe at the top of this section", True),
    "sec_reads": FileCard("Step 9 · a model's answers about filings",
                          "runs on each question's own companies, not the universe", False),
    "ownership": FileCard("Step 10 · the short side and ownership",
                          "not tied to a tier: every filing is read, its CUSIP or symbol is matched to the spine",
                          False),
    "options": FileCard("Step 11 · options", "the option list (SPX and the watch list), not a tier set", False),
    "market": FileCard("Step 11 · market-wide series",
                       "not tied to the spine: series are keyed by series_id, not by name", False),
}

#: Why a dataset has no "Fill by tier set" row: a dataset fills by tier only when its fetch asks the names a
#: request's scope names (``rcdata.build.base.honours_scope``). The kind's words, then a dataset's own.
NO_TIER_WORDS: dict[str, str] = {
    "spine": "the spine is the list the tier sets come from.",
    "prices": "this dataset reads its own list of names, so a request's tiers are noted on its check, not used.",
    "delisted": "the delisted history is every dead PERMNO CRSP has, keyed on permno, so tiers mean nothing to it.",
    "fundamentals": "this dataset reads its own list of names, so a request's tiers are noted on its check, not used.",
    "ownership": "whole-market files (13F sets, FINRA, Reg SHO, fails to deliver, Form 4): every name at once.",
    "options": "the option list (SPX and the watch list), not a tier set.",
    "market": "series, not names.",
    "sec_forms": "this dataset reads the documents already on disk, so a request's tiers are noted on its check, "
                 "not used.",
    "sec_reads": "each registered question names its own companies, so a request's tiers are not used.",
}
NO_TIER_DATASET_WORDS: dict[str, str] = {
    "alphavantage/earnings_calendar": "one call brings the whole calendar, every name at once.",
    "finnhub/earnings_calendar": "one call brings the next four weeks of the calendar, every name at once.",
    "nasdaq/earnings_calendar": "one call a day brings that day's whole calendar, every name at once.",
    "sec/fsds": "one file a quarter holds every filer at once.",
    "public/economic_calendar": "two calls bring both calendars, no names.",
    "public/fda_calendar": "one full-text search brings every 8-K that names a PDUFA date, no names asked.",
    "sec/ncen": "one file a quarter holds every fund at once.",
    "tickerinside/ai_debt": "two files hold every borrower and data set at once, no names asked.",
    "finnhub/ipo_calendar": "one call brings the whole calendar window, no names asked.",
    "finnhub/market_news": "one call a category brings every new story, no names asked.",
    "kalshi/macro_odds": "three calls bring every open Fed and inflation contract, no names asked.",
    "finnhub/logo": "each company is asked by its own newest answer, watch-list names first, so tiers are not used.",
    "tickerinside/archive": "the night's file list says which fund files changed; every changed one is kept, no names asked.",
}
#: A hand-run (attended) dataset is never filled by tier.
NO_TIER_ATTENDED = "a check source run by hand, not filled by tier."


@dataclass(frozen=True)
class UniverseSet:
    """One segment of the universe bar: a tier, or a part of one. ``offered`` False is drawn, hatched, never picked."""

    key: str
    label: str
    tier: str
    words: str
    offered: bool = True


#: The universe's sets (avo, 30 Oct 2026: the universe is Tier A + B; C and D are shown, not offered). Tier B is two
#: sets: the listed funds (``etp`` and ``cef``) and the rest of B (SPACs, preferreds, warrants, units).
UNIVERSE_SETS: tuple[UniverseSet, ...] = (
    UniverseSet("A", "A · operating", "A", "listed and an operating company (or not typed yet)"),
    UniverseSet("E", "B · ETF + CEF", "B", "listed funds: ETFs and closed-end funds"),
    UniverseSet("R", "B · the rest", "B", "listed, other excluded types: SPAC, preferred, warrant, unit"),
    UniverseSet("C", "C · over the counter", "C", "not offered: an over-the-counter name", offered=False),
    UniverseSet("D", "D · no exchange", "D", "not offered: no exchange listing", offered=False),
)
#: The security types of the "B · ETF + CEF" set (``core.identity.types``).
FUND_TYPES = ("etp", "cef")
#: The named groups a narrowed request asks for besides its tiers and names (``rcdata.build.base.SCOPE_GROUPS``,
#: avo's Karar 82), as the universe control words them.
INCLUDE_WORDS = {"anchors": "the benchmarks and the rotation ETFs", "watchlist": "the stock watch list",
                 "cover_classes": "the other listed classes of a Tier A issuer"}

#: The switch that turns the Fill buttons on. Off unless set: no fill starts until avo's word ("başla"), and a test
#: or a fresh install never fetches from a press it did not mean (avo's standing rule of 29 Oct 2026).
FILL_ENV = "RC_FILL_ENABLED"
FILL_OFF_WHY = "off until your word: no fill starts before it (RC_FILL_ENABLED is not set on this server)"


def fill_enabled() -> bool:
    """True only when ``RC_FILL_ENABLED`` is ``1``, ``true``, ``yes`` or ``on``."""
    import os
    return os.environ.get(FILL_ENV, "").strip().lower() in ("1", "true", "yes", "on")


#: The build plan's steps as the flow diagram's middle column names them (``DatasetCard.step``). Step 2 has no dataset
#: of its own: the tiers are worked out by ``spine/security`` from what steps 1 and 3-6 brought.
STEPS: dict[int, str] = {
    1: "Security", 2: "Tiers", 3: "CIK ↔ CUSIP", 4: "FIGI", 5: "Sector classification", 6: "Index membership",
    7: "Build and health check", 8: "Prices and corporate actions", 9: "Fundamentals and earnings",
    10: "Short side and ownership", 11: "Options and market-wide series",
}


@dataclass(frozen=True)
class ProviderWords:
    """One provider as the control board names it: its name, what it brings, our own pace and the provider's rule.
    The day cap is not here: it is ``rcdata.caps.DAY_CAPS``, read where it is shown."""

    name: str
    what: str
    pace: str = "none"
    rule: str = "none quoted in the code"
    #: a subscription we pay for; the Grafana RC Fetch board rings its badge red (avo, 10 Nov 2026)
    paid: bool = False


#: Every provider a dataset names (``Dataset.providers``). A provider a dataset names and this map does not raises in
#: CI, so the screen never shows a bare id.
PROVIDERS: dict[str, ProviderWords] = {
    "sec": ProviderWords("SEC", "the ticker file, company facts, filings, 13F, Form 4, 13D/G, fails to deliver, N-CEN",
                         f"one shared bucket, {sec_throttle.RATE} a second, for every SEC caller · 10 split between the SEC processes when it falls back",
                         "10 a second per User-Agent (fair access)"),
    "uw": ProviderWords("Unusual Whales", "options, SPX, financials", "a budget a run · each endpoint's own page size",
                        "no day cap (owner-removed avo 2026-11-10)", paid=True),
    "alpaca": ProviderWords("Alpaca", "bars, corporate actions", "200 a minute",
                            "200 historical calls a minute (Basic plan) · no SIP data of the last 15 minutes"),
    "yfinance": ProviderWords("yfinance", "float, estimates, MOVE", "not paced (avo 2026-11-23) · a 401 or 429 stops the run",
                              "none published"),
    # One key: a second "tradingview" further down replaced this entry and the float feed went unnamed (#2145).
    "tradingview": ProviderWords("TradingView", "the float and next EPS estimate of every US listing, the US economic calendar",
                                 "two requests a float run, one a calendar run",
                                 "no key, no quota published (the public stock scanner and a public page's endpoint)"),
    "alphavantage": ProviderWords("Alpha Vantage", "the earnings calendar, the EPS estimates, the listing status (ETF list)",
                                  "one request a run (calendar) · two (listing status)", "25 a day (free tier)"),
    "finnhub": ProviderWords("Finnhub", "the earnings calendar with the hour (the served day, #1860) and the IPO calendar (#1855)",
                             "one request a run · one shared pacer, 1 a second", "60 a minute (free plan, personal use)"),
    "kalshi": ProviderWords("Kalshi", "market odds for Fed decisions and inflation (#1819)",
                            "one connection · at most one run an hour · a 429 stops the run",
                            "none published without a key · personal, non-commercial, kept on this machine"),
    "thetadata": ProviderWords("ThetaData", "options: chains, OI, end of day, trades with the NBBO (plan step 0)",
                               "4 calls in flight for every process together (shared slot files)",
                               "4 concurrent requests (Options Standard), no rate limit", paid=True),
    "openfigi": ProviderWords("OpenFIGI", "the FIGI of each CUSIP", "250 a minute per key, shared with the dashboard · up to 100 CUSIPs a request",
                              "keyed: mapping 250 a minute, search 20 a minute"),
    "fred": ProviderWords("FRED", "DGS10 and the macro series", "110 a minute (politeness)", "none published"),
    "finra": ProviderWords("FINRA", "short interest, daily short volume", "1,200 a minute · 5,000 rows a page · the daily files 60 a minute",
                          "1,200 a minute per IP (synchronous) · 20 a minute per dataset (asynchronous)"),
    "house": ProviderWords("House Clerk", "Congress trades (House PTRs)", "30 a minute (politeness)",
                           "none published"),
    "senate": ProviderWords("Senate eFD", "Congress trades (Senate PTRs)", "30 a minute (politeness), through the VPN proxy",
                            "none published"),
    "lda": ProviderWords("LDA.gov", "lobbying reports (LD-2)", "14 a minute, 25 filings a request",
                         "15 a minute without a key, 120 with one"),
    "gleif": ProviderWords("GLEIF", "legal entity names and LEIs of ISINs", "two bulk files a week",
                           "none published"),
    "nasdaqtrader": ProviderWords("Nasdaq Trader", "Reg SHO threshold list", "60 a minute (politeness)", "none published"),
    "nyse": ProviderWords("NYSE", "Reg SHO threshold list", "60 a minute (politeness)", "none published"),
    "ibkr": ProviderWords("IBKR", "shortable file, IV year", "IV: 6 a minute (politeness), one at a time",
                          "gateway: 60 in 10 minutes for bars of 30 s or less · no identical request within 15 s · "
                          "6 a contract within 2 s · 50 open; short-stock file: none published"),
    "ishares": ProviderWords("iShares", "index fund holdings", "one request a file and run"),
    "ssga": ProviderWords("SSGA", "index fund holdings", "one request a file and run"),
    "nasdaq": ProviderWords("Nasdaq", "the Nasdaq-100 list, the stock screener (Nasdaq Composite)",
                            "one request a file and run"),
    "proshares": ProviderWords("ProShares", "dividend index fund holdings", "one request a file and run"),
    "invesco": ProviderWords("Invesco", "index fund holdings", "one request a file and run"),
    "ark": ProviderWords("ARK", "ARKQ holdings when TickerInside has none", "one request a file and run"),
    "tickerinside": ProviderWords("TickerInside", "the holdings of the ETFs whose issuer publishes no keyless file, and the AI "
                                  "infrastructure debt funds hold",
                                  "one request a fund and run, two a second out of politeness",
                                  "no key, no account and no quota published (CC BY 4.0, attribution required)"),
    "wrds": ProviderWords("WRDS", "Compustat and CRSP", "run by hand: a login and Duo each time"),
    "dol": ProviderWords("Department of Labor", "the largest companies' H-1B applications",
                         "one page a week, one workbook a quarter", "none published"),
    "treasury": ProviderWords("Treasury", "yields and auctions"),
    "cboe": ProviderWords("Cboe", "VIX and the index series"),
    "cftc": ProviderWords("CFTC", "futures positioning"),
    "evren": ProviderWords("EVREN", "the SEC reader tool's answers (no fee)",
                           f"{evren.MAX_WORKERS} request at a time"),
    "deepseek": ProviderWords("DeepSeek API", "the SEC reader tool's answers (Flash only, off-peak)",
                              "8 requests at a time", paid=True),
    "fed": ProviderWords("Fed", "policy rates, the FOMC dates and the Board's calendar"),
    "federalregister": ProviderWords("Federal Register", "FDA advisory committee meeting notices",
                                     "one request a run", "none published"),
    "bls": ProviderWords("BLS", "CPI and jobs"),
}

#: The first day each Backfill calendar offers: the provider's own first day, where the code has no constant of its
#: own for it. Alpaca's daily bars start in 2016 (its market-data docs); the SPX expiry-strike set starts at
#: ``uw_spot_expiry_strike.FIRST_SESSION`` and is read from there.
CALENDAR_FIRST: dict[str, str] = {"alpaca/bars": "2016-01-04"}
