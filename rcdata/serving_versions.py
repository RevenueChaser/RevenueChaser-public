"""The serving schema version of each kind, in a module the builder's rules fingerprint does not hash (#649).

``build/dirty.py``'s ``rules_fingerprint`` hashes ``serving.py`` for every kind, so a number kept there made one
kind's bump a whole build of all six files. Kept here, a bump makes only its own kind whole, through the version
compare in ``dirty.full_rebuild_reason`` and ``serving._copy_live``. ``serving.SERVING_SCHEMA_VERSION`` is this dict.
"""
from __future__ import annotations

from typing import NamedTuple

# The serving schema of each kind. A change to a kind's tables bumps its number in its own PR (box rule).
SERVING_SCHEMA_VERSION = {"market": 10, "spine": 13, "ownership": 14}
# market 3: ``economic_event``, UW's economic calendar by snapshot day (``build/uw_economic_calendar.py``), and
#           ``news_headline``, IBKR's Dow Jones headlines (``build/ibkr_news.py``); #643, avo's D4 of 10 Nov 2026.
# market 4: ``news_headline`` leaves; headlines live only in the News board's ``boards/news.duckdb`` (avo's option A,
#           10 Nov 2026), and the builder's ``ibkr/news`` is gone. ``build/__init__.py`` retires the table.
# market 5: ``fda_event``, UW's FDA calendar by snapshot day (``build/uw_fda_calendar.py``); #807, slice N2 of the
#           News chain (#783), avo 12 Nov 2026 "FDA kesin eklensin". A day is that day's newest fetch, so the table
#           shrinks by the source's choice like ``economic_event`` and is in ``SHRINKS_BY_CHOICE`` with it.
# market 6: ``economic_event``'s key gains ``source``: TradingView's and the Fed's calendars
#           (``build/econ_calendar_sources.py``) stand beside UW's before UW ends on 6 Dec 2026 (#1433 lane F,
#           #1417 G-4). A primary key cannot be altered in place, so the file is built whole once.
# market 7: ``ai_debt``, TickerInside's AI infrastructure debt held by US registered funds, one partition a data set
#           (``build/tickerinside_ai_debt.py``); #1753, avo 7 Dec 2026 "Builder fetches, board only reads". The
#           history file restates old data sets, so the table is in ``SHRINKS_BY_CHOICE``.
# market 8: ``ipo_event``, Finnhub's IPO calendar by snapshot day (``build/finnhub_ipo_calendar.py``); #1855, the
#           first dataset on the Finnhub client of #1854. A day is that day's newest fetch and the source
#           withdraws listings, so the table is in ``SHRINKS_BY_CHOICE`` like ``fda_event``.
# market 9: ``market_news`` and ``company_news``, Finnhub's market and company stories (``build/finnhub_news.py``);
#           #1857. Each holds the stories published in the last 7 days (every Parquet day stays), so both are in
#           ``SHRINKS_BY_CHOICE``.
# market 10: ``prediction_market``, Kalshi's odds for Fed decisions and inflation by snapshot day
#            (``build/kalshi_macro_odds.py``); #1819. A day is that day's newest fetch and a contract closes between two
#            fetches, so the table is in ``SHRINKS_BY_CHOICE``. Its data never leaves the machine: the kind is not
#            rebuilt on GitHub any more.
# ownership 2: ``sec13f_ticker_period`` gains ``started_filers``, ``started_shares`` and ``stopped_shares``, its flows
#              and new/exited holders count only the filers that reported both quarters, and ``sec13f_filer_breaks``
#              lists the filers that started or stopped reporting; ``sec13f_data_sets`` (the SEC's 13F data sets
#              as listed, ``sec/13f_sets_listed``) and ``closed`` on ``sec13f_periods`` and ``sec13f_ticker_period``:
#              a quarter closes when the set holding its deadline is published (#732, owner's decisions of 12 Nov 2026).
# ownership 3: ``uw_institution``, Unusual Whales' map of every 13F institution per snapshot day (CIK, tags,
#              ``is_hedge_fund``, the report and filing dates, total and share value), and
#              ``uw_institution_succession``, the predecessor and successor pairs of that map
#              (``build/ownership/uw_institutions.py``, #775, owner's decisions A and B of 12 Nov 2026).
# ownership 4: ``sec13f_type_holdings``, per investor type (UW's institution tags) and quarter the type's largest
#              tickers and their share of its portfolio (``build/ownership/serve.py``, #760).
# ownership 5: the buy and sell flows of ``sec13f_ticker_period`` take the quarter before on the quarter's share basis
#              (the prices store's split factors, #253), and ``sec13f_type_sector`` and ``sec13f_type_flow``, each
#              investor type's value per sector and its dollars bought and sold per quarter (#788 A2); one bump for
#              all three, one whole ownership build (owner's decision E of 16 Nov 2026). Before it went live the
#              same bump took ``sec13f_filer_style`` (each filer's turnover, top-ten share and names held, #779) and
#              ``etf_holdings_nport``, the spine ETFs' holdings from Form N-PORT (#354 C2): one build for all (avo,
#              16 Nov 2026, Q2 and Q11 of the 13F plan), and ``sec13f_filer_holdings``, each filer's largest names
#              per quarter (#928, Q16).
# ownership 6: ``etf_holdings_nport_history``, every typed N-PORT quarter's spine-ETF long equity, one row per holding,
#              unmapped holdings kept by ISIN or name (#1441, avo 22 Nov 2026); ``etf_holdings_nport`` serves long
#              equity only (~3,950 short and non-equity rows leave, so its first build asks ``allow_shrink``).
# ownership 7: ``sec13f_option_exposure``, ``sec13f_option_holders`` and ``sec13f_filer_options`` (13F put/call
#              exposure, #1447), ``sec13f_prn_par``, ``sec13f_prn_holders`` and ``sec13f_late_reveals`` (#1450) and
#              ``sec13f_reported_by`` (#1449); one bump for all seven (13F plan decision E), built in
#              ``build/ownership/sec13f_extras.py``.
# ownership 8: ``sec13f_filer_type``, each 13F filer's types with their origin: UW's frozen tags and our own labels
#              from Form ADV, the 13F book, the spine and Schedule 13D (#1653); the type tables take both. The same
#              bump takes ``fund_swap_exposure``, registered funds' single-name swaps from N-PORT C.11 (#1448).
# ownership 9: ``fund_private_holding``, the private companies two or more registered funds hold in the newest N-PORT
#              quarter, per company key, from the fair-value level and restricted mark of ``private.parquet`` (#1674,
#              avo's option B of 6 Dec 2026, the Value Chain board's private-company chip).
#              The same bump takes ``mf_holdings_nport`` and ``mf_ticker_ownership``, the mutual funds' long equity by
#              kind, index or active (#1679, avo 6 Dec 2026 "1678 ve 1679 başlasın"; one whole v9 build with #1674).
# ownership 10: ``etf_passive_ownership``, TickerInside's ETF ownership ledger, each stock's lower-bound percent held
#              by the covered US ETFs (#1678; ``build/ownership/ti_ownership.py``). Its own PR, merged in the common
#              whole-build window (it registers a dataset in ``build/__init__.py``).
# ownership 11: ``fund_debt_holding``, the debt registered funds hold per listed company and N-PORT quarter, from the
#              ``DEBT_SECURITY`` member typed into ``debt.parquet`` (#1925, avo's option A of 11 Dec 2026).
# ownership 12: a mixed N-PORT series (a Vanguard ETF class beside mutual-fund classes, by N-CEN's
#              ``class.parquet``) is split by the ETF class's dated share: ``etf_class_share`` and ``series_balance``
#              in ``etf_holdings_nport`` and ``etf_holdings_nport_history``, ``class_share`` in ``mf_holdings_nport``
#              (#1891, avo 11 Dec 2026 option A, every quarter). Its own PR, with an ownership backup.
# ownership 13: ``fund_debt_holding.via_parent_usd``, debt named through a GLEIF parent (#1925); the same build takes
#           the 13F map and split fixes of #2273 (items 1, 11, 18, 23) and the mixed-series fixes of #2095.
# ownership 14: ``sec13f_corrected``, the 13F lines the build corrected, as used and as filed, per ticker, quarter and
#           filer (``build/ownership/serve.py``, #3167, avo 29 Dec 2026). Its own PR, with an ownership backup.
# spine 2: ``fund``, the SEC fund file's share classes and the ETF rule (``build/spine/sec_tickers_mf.py``).
# spine 3: ``etf_holdings``, the rotation board's ETFs read whole (``build/spine/etf_holdings.py``).
# spine 4: ``etf``, the ETF universe from Alpha Vantage and N-CEN (``build/spine/etf.py``, #346).
# spine 5: ``my_universe`` and ``my_universe_changes``, the names we keep and who entered or left
#          (``build/spine/my_universe.py``, avo's rules of 4 Nov 2026).
# spine 6: ``security.sic``, Compustat's company SIC, for the relatedness profile (#400, avo 10 Nov 2026).
# spine 7: ``etf_class`` and ``etf_class_changes``, what each ETF of ``my_universe`` is, from its N-PORT holdings
#          (``build/spine/etf_class.py``, #1031, avo's decisions of 17 Nov 2026).
# spine 8: ``etf_theme``, the map's theme funds that sit in no one GICS branch, each with the issuer's name for it
#          (``etf_class.themes``, avo's G of 18 Nov 2026); ``etf.sector_name`` leaves, a hand label nothing read.
# spine 9: ``etf.aum_source``; ``etf.aum`` is the fund's own shares x close where Compustat has it, else N-CEN's
#          series figure (#357; avo, 18 Nov 2026: funds enter and leave ``my_universe`` on the new figure).

# spine 10: ``security.country`` and ``security.country_source``, where the company's business is (ISO alpha-2):
#           Compustat's ``comp.company.loc`` where the row links to a company, else the SEC submissions header's
#           business address (avo, 21 Nov 2026: "Wrds de ulke bilgisini de al"). Asymmetric Growth's non-US test
#           reads it and keeps the SEC address as the fallback; every other table is built as before.
# spine 11: ``etf.gvkey``, ``iid``, ``cusip``, ``figi``, ``composite_figi`` and ``identity_source`` (the spine owns ETF
#           identity, #1334 K-A, avo's SP1 of 22 Nov 2026), ``etf.expense_ratio`` and ``asset_class`` filled from
#           TickerInside (SP7), and ``etf_holdings.holdings_as_of`` / ``source_layer`` (plan v4 B2). One bump for all:
#           the identity and the holdings columns cannot be reverted apart. Prices still keys ETFs its own way.
# spine 12: ``etf.asset_class_source``, which of the four writers set ``asset_class`` (the trust rule by TickerInside's
#           category or by name, the carbon name rule, TickerInside's category, N-PORT's mix or contracts), so a
#           TickerInside re-categorisation is seen (review M3 of 24 Nov 2026, avo's 5A). Its own PR (box rule).
# spine 13: ``my_universe.stock_filter_pass``, ``stock_cap``, ``stock_adv_usd_20d`` and ``stock_filter_as_of``, the UV02
#           stock filter flag read from the live prices file (``build/spine/my_universe.py``, RC-public #2191, avo's
#           "B" of 13 Dec 2026). A flag, not a membership rule: the list keeps every name. Its own PR (box rule).

# PR 7 (G2): ``prices.duckdb``, the daily bars, corporate actions, shares and market cap (``build/prices/``).
SERVING_SCHEMA_VERSION["prices"] = 1
# PR 12 (G5): ``fundamentals.duckdb``, the facts, filings, earnings, estimates and checks (``build/fundamentals/``).
SERVING_SCHEMA_VERSION["fundamentals"] = 13
# fundamentals 2: ``earnings_reported``, the EPS a company reported as UW serves it, in a table of its own
#                 (``build/fundamentals/uw_earnings.py``, avo's decision of 5 Nov 2026). Bumped before the kind's
#                 first build, so no live file had to be checkpointed for it.
# fundamentals 3: the freeze of #645 (avo 10 Nov 2026, one bump for the file): ``fundamental_company`` gains the SEC
#                 header (``sic``, ``sic_description``, state of incorporation, ``business_state``,
#                 ``business_country``) and ``fundamental_fact`` the first-reported value (#277 A2); the three SEC
#                 fields (tax, pre-tax income, interest) are rows, not columns.
# fundamentals 4: ``segment_revenue`` gains ``report_tables``, the tables (role ids) of the annual report's
#                 definition linkbase in which the row's member stands on its axis (``build/fundamentals/linkbase.py``,
#                 #1048); NULL for Compustat's rows and a filing with no linkbase. Every other column is built as before.
# fundamentals 5: ``earnings_report_history``, the day each past quarter was reported: Compustat's ``rdq``
#                 (``wrds/fundq``) where it has one, UW's report day where it has none (#1181, step A of the WRDS
#                 plan; avo, 20 Nov 2026). Every other table is built as before.
# fundamentals 6: ``audit_flag``, one row per restatement, late-filing notice and director or officer change Audit
#                 Analytics recorded for a company of ours (``wrds/audit``, #1181 step C). A history about two
#                 months behind; every other table is built as before.
# fundamentals 7: ``earnings_transcript``, the turns of each company's last reported earnings call
#                 (``alphavantage/earnings_transcripts``, #1214), and ``earnings_report_history`` gains
#                 ``fiscal_year`` and ``fiscal_quarter`` -- Compustat's ``fyearq`` and ``fqtr``, NULL on a UW row.
#                 The label is the one Alpha Vantage asks a transcript by (measured 21 Nov 2026: its ``quarter``
#                 is the company's fiscal quarter), and no date arithmetic produces it for an off-calendar fiscal
#                 year. One bump for both, one whole fundamentals build. Every other table is built as before.
# fundamentals 8: ``recommendation_trend``, the analyst rating counts per company and month
#                 (``finnhub/recommendation``, #1856): five counts a month, the newest valid answer of each month,
#                 so the months accumulate past the four the source serves. Every other table is built as before.
# fundamentals 9: ``fundamental_fact`` takes ``period_type`` ``ytd``, the filer's own year to date where a quarter of it
#                 is missing (avo 11 Dec 2026, CRMD, rule C13); the CHECK of a live table cannot be altered, so the
#                 file is built whole once. Its own PR, with a fundamentals backup.
# fundamentals 10: ``segment_revenue`` gains ``revenue_split``: which rows of an annual report's product axis add up to
#                 the company's revenue, which are the same money again, and where nothing adds up
#                 (``build/fundamentals/segment_split.py``, #2208, avo 22 Dec 2026). No row is dropped and every other
#                 column is built as before. Its own PR, with a fundamentals backup.
# fundamentals 11: ``source_difference``: every value of Compustat, and every reported EPS of a feed, that is not the
#                 SEC's, with the reason the stored numbers prove or none (``build/fundamentals/differences.py``,
#                 #2207, avo 22 Dec 2026). Every other table is built as before. Its own PR, with a fundamentals backup.
# fundamentals 12: ``filing_item`` gains ``accepted_at``, when EDGAR accepted the filing, in UTC (#2825, avo 25 Dec 2026):
#                 the time of an 8-K with results says on which session a report was first traded. Filled by a
#                 ``sec/filings`` backfill from the stored lists, no request for a list we hold. Every other column is
#                 built as before. Its own PR, with a fundamentals backup.
# fundamentals 13: ``fundamental_fact`` takes ``period_type`` ``annual_old_standard`` and ``quarterly_old_standard``, the
#                 periods a company reported before it changed between US GAAP and IFRS (#3141, avo 27 Dec 2026). The
#                 CHECK of a live table cannot be altered, so the file is built whole once. Its own PR, with a
#                 fundamentals backup.
# PR 18 (G8): ``options.duckdb``, the option chains, exposures, prints and IV (``build/options/``).
SERVING_SCHEMA_VERSION["options"] = 2
# options 2: the calendar item's fields on ``option_screener_daily`` (and the screener's ``realized_volatility``,
#            ``stock_volume``), ``option_far_print`` (the LEAPS market scan) and ``earnings_tape`` (``/earnings/{t}``
#            of the earnings set); group 3's one structure PR (#644, avo's D2 of 10 Nov 2026).
# options 3: ``option_far_contract``, the market's far-dated contracts of a session and the next session's open
#            interest of each (``build/options/uw_far_contracts.py``, #746, avo's "A: Tum piyasa" of 12 Nov 2026).
SERVING_SCHEMA_VERSION["options"] = 3
# options 4: ``option_expiry_liquidity``, per name, session and expiry of the nightly Alpaca chain: call and put
#            volume, open interest and premium, and the at-the-money call and put mid; the Earnings Radar liquidity
#            gate and expected move without UW (UW off since 7 Dec 2026). Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 4
# options 5: ``spx_chain_expiry_strike``, per session, expiry and strike of the evening SPX and SPXW chain from IBKR
#            (``build/options/ibkr_spx_chain.py``, A5/M35, avo 9 Dec 2026): open interest, volume, IV and the gamma,
#            delta, charm and vanna exposures; the SPX Gamma board without UW. Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 5
# options 6: ``option_quote``, per session and contract of the Option watch + earnings names (option watch list and names reporting
#            within 28 days, minus SPX; ``build/options/alpaca_chain.py``, #2001): quotes, spot, close cutoff, open
#            interest with its date, and our IV, delta and gamma; the Implied Probability board without UW. Every
#            other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 6
# options 7: ``spx_chain_expiry_strike.oi_date``, the session whose close its open interest is (ThetaData plan v3.2
#            step 1: ThetaData's OI of D is D-1's close, M47; without the column the board cannot say so). NULL on the
#            rows already written. Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 7
# options 8: ``vix_chain_expiry_strike``, per session, expiry and strike of the evening VIX and VIXW chain from
#            ThetaData (``build/options/thetadata_vix_chain.py``, avo 18 Dec 2026): ``spx_chain_expiry_strike``'s
#            columns, for the v2 VIX board. Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 8
# options 9: ``spx_chain_expiry_strike.call_pm_iv`` and ``put_pm_iv``, SPXW's own IV beside the one weighted over both
#            classes (#3015): on a third Friday SPX settles at the open and SPXW at the close. NULL on the rows already
#            written and on ``vix_chain_expiry_strike``, which shares the columns. Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 9
# options 10: ``option_flow_daily``, the day's option trades of one name summed by side, from ThetaData
#            (``build/options/thetadata_option_trades.py``, #2018); ``option_print`` gains its rows and the set ``big``.
#            Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 10
# options 11: ``report_option_day`` and ``report_option_cover``, the option buying and selling of the ten sessions before
#            each past earnings report (``build/options/report_option_days.py``, #2963). Both stay empty until the load
#            is started by hand. Every other table is built as before.
SERVING_SCHEMA_VERSION["options"] = 11
# PR (#757): ``sec_forms.duckdb``, the sections and note blocks of the stored filings (``build/sec_forms/``). Its
# first number, not a bump: there is no live file to checkpoint.
SERVING_SCHEMA_VERSION["sec_forms"] = 1
# The SEC reader tool (plan 2026-11-15_1119, step 1): ``sec_reads.duckdb``, the answers ``build/sec_reads/`` stores.
# Its first number, not a bump: there is no live file to checkpoint.
SERVING_SCHEMA_VERSION["sec_reads"] = 1
# sec_reads 2 (plan 2026-11-15_1722, step 1): ``read_answer`` gains ``form``, ``input_kind``, ``calls``,
#             ``tokens_in``, ``tokens_out`` and ``error``. No live rows to checkpoint: no question was registered.
SERVING_SCHEMA_VERSION["sec_reads"] = 2
# sec_reads 3 (avo, 16 Nov 2026): ``read_answer`` gains ``report_date``, the period the filing reports on, so a
#             board can say which fiscal year an answer is about. No live rows to checkpoint: no question is registered.
SERVING_SCHEMA_VERSION["sec_reads"] = 3

# #1219 (avo, 20 Nov 2026: "Delistedler icin ayri katman."): ``delisted.duckdb``, the delisted history from the CRSP
# Parquet already on disk (``build/delisted/``). Its first number, not a bump: there is no live file to checkpoint.
# Nothing of it is in ``SHRINKS_BY_CHOICE``: the history only grows, so any shrink is a partial build.
SERVING_SCHEMA_VERSION["delisted"] = 1
# #1293 (avo, 2 Dec 2026, "önerdiğin gibi"): ``delisted_security`` gains ``delisting_code`` (CRSP's raw code) and
# ``delisting_reason`` (a label derived from it). The live file is checkpointed before the first build of 2.
SERVING_SCHEMA_VERSION["delisted"] = 2

# A table whose row count is a **chosen** list and not an accumulation, so a smaller count is the intended outcome
# of the choice changing and not a sign of a partial build; it must not need a request-wide ``allow_shrink`` (which
# would relax every other table of the kind with it). The "empties" guard still applies to all of them.
#   ``my_universe``: avo's rules plus his manual removes, so a shorter list is what he asked for.
#   ``economic_event``: UW's economic calendar is a forward-looking window ("this week and next"), fetched hourly,
#     and a snapshot day's partition is replaced whole by that day's newest fetch
#     (``build/uw_economic_calendar.py``). So an event that has rolled out of the window, or that UW dropped, is
#     gone from the day it was fetched on: the newest fetch of a day holds fewer rows than the first one, by the
#     source's choice, not ours. Read from ``RC-Build.log`` on homesrv, 14 Nov 2026: a build served 114 rows
#     against 126 live (-9.5 %), and that one refused swap failed the whole ``market`` build every hour from
#     00:05 UTC on (one serving file per kind, one swap: ``build/base.py`` ``build_kind_many``).
#   ``fda_event``: UW's FDA calendar, fetched hourly and kept the same way (``build/uw_fda_calendar.py``): a
#     snapshot day's partition is replaced whole by that day's newest fetch, so a catalyst UW dropped or that has
#     passed out of its answer is gone from the day it was fetched on. Same reason as ``economic_event``, listed
#     with it when the table was added (#807).
#   ``ai_debt``: every data set is replaced by TickerInside's newest history file, which restates old sets: a
#     borrower it moves out of the list is gone from every set it was in, by the source's choice (#1753).
#   ``market_news``, ``company_news``: the stories published in the last 7 days (``build/finnhub_news.py``,
#     #1857); a quiet week holds fewer than a busy one.
#   ``prediction_market``: a snapshot day is its newest fetch, and a contract that closed since the first one is gone
#     from it (``build/kalshi_macro_odds.py``, #1819).
#   ``source_difference``: one row per difference from the SEC, so it shrinks when a difference is fixed (#2207).
#   ``gleif_isin_lei``: GLEIF's newest ISIN list, which loses ISINs by the source's choice: 9,584,352 rows to 9,312,043
#     on 31 Dec 2026, most of those gone German, and the refused swap held back all of ``ownership``. A list under
#     90 % of the last stored one is refused before it is stored (``build/ownership/gleif.py``, ``MIN_SHARE``).
#   ``sec13f_corrected``: one row per filer's corrected 13F lines, so it shrinks when a filer amends or a rule gets
#     better (#3167).
#   ``etf_class``: one row per ETF of ``my_universe`` (``build/spine/etf_class.py``, #1031), so it shrinks with it.
#   ``report_option_day``, ``report_option_cover``: a corrected pair of finished files replaces every row, by hand only
#     (``build/options/report_option_days.py``, #2963).
# Kept here and not in ``serving.py`` since #1031: that file is in every kind's rules fingerprint, so a table added
# to this list there was a whole build of all six kinds (the second reviewer's finding, 17 Nov 2026).
SHRINKS_BY_CHOICE = ("my_universe", "economic_event", "fda_event", "ai_debt", "ipo_event", "market_news",
                     "company_news", "etf_class", "source_difference", "prediction_market", "sec13f_corrected",
                     "gleif_isin_lei", "report_option_day", "report_option_cover")
# The tables of ``SHRINKS_BY_CHOICE`` that may also **empty**: a window of the last days of one feed, so a feed
# stopped for the whole window leaves it with no row, and that one table must not hold back the rest of its kind.
# From 19 to 21 Dec 2026 a stopped Finnhub fetch emptied the 7-day news windows and the refused swap kept every
# ``market`` table at 18 Dec (#2569). avo, 21 Dec 2026 18:26 Amsterdam, #2600 option C ("ikisi birden"): they may
# empty, and home-server's alert "RC news window running dry" (``rc_news_window_newest_timestamp_seconds``) fires
# before they do.
EMPTIES_BY_CHOICE = ("market_news", "company_news")


class PlannedShrink(NamedTuple):
    """One drop pull request ``pr`` means: ``table`` of the store ``kind`` comes down to between ``low`` and ``high`` rows."""
    kind: str
    table: str
    version: int
    low: int
    high: int
    pr: int


# The drops a pull request means (#3510; avo, 1 Jan 2027 23:45 Amsterdam, "Kabul etsin"): the swap accepts each of them
# **once**, and only inside its range; every other table, and every later build, keeps the 1 % guard. On 1 Jan 2027 the
# ownership build was refused because ``fund_debt_holding`` went from 55,619 to 42,531 rows, as #3166 meant it to, and the
# store stood on old data for eight hours. Its entry would have been
#   PlannedShrink("ownership", "fund_debt_holding", 14, 42_000, 43_000, 3166)
# ``version`` is the kind's ``SERVING_SCHEMA_VERSION`` the pull request ships with, bumped or not: a live file of a later
# version has passed the entry, so look at the number again when another bump went in first. The live count must stand above
# ``high``, and the range is at most 5 % wide. ``pr`` is the entry's name: a new range leaves a landed entry used up, and a second
# drop of the same table is another pull request's entry.
# Known limit: a count cannot tell the meant drop from a loss that falls inside the range before it. Such a loss goes live and
# uses the entry up, so the meant drop is refused when the source is whole again and is let in by hand (``allow_shrink_tables``).
# A build with ``allow_shrink`` closes early too, and the next drop is refused: a table it let fall by over 1 % uses up every
# entry of that table, also a lower one, and sessions of an option table that only left the window count as such a fall.
# ``scripts/shrinks_gate.py`` asks for the entry. Take it out again with the next pull request here once it has landed.
# It opens the swap's guard only: ``etf_holdings_nport_history`` (``build/ownership/nport.py``) and ``price_bar_daily``
# (``build/prices/serving.py``) have a guard of their own before it, which still asks.
PLANNED_SHRINKS: tuple[PlannedShrink, ...] = ()
