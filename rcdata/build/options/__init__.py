"""The options data layer (build plan PR 18, group G8): SPX and the option watch list, the screener set of every
reporting name, and the earnings set of the evening, served from ``options.duckdb`` (serving kind ``options``).

Four datasets, all daily and started by hand the first time:

- ``uw/option_list`` (``uw_list.py``): the chain, the option stats and the last 50 prints of SPX and every name on
  the option watch list, once a session, in the observed window.
- ``uw/option_screener`` (``uw_screener.py``): the earnings calendar of the next 28 days, the screener row of every
  name on it (100 names a call), and the earnings set: once per name an evening, on each of the two evenings before its report, every name
  that passes the Earnings Radar gates and is not on the option list.
- ``uw/far_contracts`` (``uw_far_contracts.py``, #746): the market's far-dated contracts of a session (the contract
  screener) and, the next morning, each one's next-session open interest from its name's chain: what share of the
  day's volume became open interest. Not in ``uw_calls_a_session``: about 420 to 435 calls of its own a session.
- ``ibkr/far_contracts`` (``ibkr_far_contracts.py``, #746 step 6): an evening snapshot of every far-dated contract
  of the IBKR contract list (open interest and the day's volume); it builds ``option_far_contract`` since 6 Dec 2026.
- ``ibkr/earnings_straddle`` (``ibkr_earnings_straddle.py``, #1640 part 2): the at-the-money straddle of each name
  reporting in the next two sessions, read before the close, and its expected move; Parquet only until it is served.
- ``alpaca/option_chain`` (``alpaca_chain.py``, #1947, F34): every night after the close, the whole chain of every
  ``my_universe`` name from Alpaca's free indicative feed, with our own IV, delta and gamma; Parquet only.
- ``ibkr/spx_chain`` (``ibkr_spx_chain.py``, A5/M35): every evening after the close, the SPX and SPXW chain within
  +-10 % of the spot with IBKR's model greeks, and its per-expiry, per-strike exposure for the SPX Gamma board;
  Parquet only until options 5 serves it. ``ibkr/far_contracts`` reads after it on the same gateway.
- ``ibkr/iv_history`` (``ibkr_iv.py``): one year of IBKR's 30-day implied volatility, once per list name.
- ``thetadata/spx_chain`` (``thetadata_spx_chain.py``, ThetaData plan v3.2 step 1, F36): every evening the whole SPX
  and SPXW chain from ThetaData with the 16:15 quote, OI with its date and our greeks; it owns
  ``spx_chain_expiry_strike``.
- ``thetadata/vix_chain`` (``thetadata_vix_chain.py``, avo 18 Dec 2026): every evening the whole VIX and VIXW chain
  from ThetaData with OI and ThetaData's greeks, and its history from 2016;
  ``vix_chain_expiry_strike`` served (options 8).
- ``thetadata/far_contracts`` (``thetadata_far_contracts.py``, avo 10 Dec 2026): every evening the far-dated
  contracts of the whole market from ThetaData, typed as ``ibkr/far_contracts`` types its snapshot; first in
  ``option_far_contract``'s owner order.
- ``thetadata_leaps_history.py`` (#2016) is no dataset: it reads the stored year before that dataset's first evening
  (5 Dec 2025 to 4 Dec 2026) as the same rows, for the LEAPS test; none of it is served.
- ``thetadata/option_chain`` (``thetadata_option_chain.py``, plan v3.2 step 2, #2015, avo's "B" 10 Dec 2026): every
  evening the whole chain of every optionable root (cutoff quote, OI, the end-of-day row with ThetaData's greeks), our
  greeks; Parquet ``thetadata_option_chain``, the Option watch + earnings names projected into ``option_quote`` (first in its owner
  order, Alpaca after it) once the whole evening is in.

- ``thetadata/option_trades`` (``thetadata_option_trades.py``, plan v3.2 step 4b, #2018): every evening every trade of
  SPX and the served names with the quote at the trade: ``option_print`` (the last and the largest) and
  ``option_flow_daily`` (the day by side).
- ``thetadata/iv_history`` (``thetadata_iv_history.py``, #2019, avo 13 Dec 2026): the year of 30-day IV before the
  evening chain's first session, from ThetaData's end-of-day history, into ``iv_daily`` (source ``thetadata``).
- ``thetadata/report_option_days`` (``report_option_days.py``, #2963): the option days before each past earnings report,
  loaded once by hand from two finished files into ``report_option_day`` and ``report_option_cover`` (options 11).

The tables are in ``tables.py``, the reads in ``rcdata/read.py``.

**The UW call arithmetic** (the plan's: list names x (chain + stats + prints) + screener pages + earnings-set names, plus
the far-print pages),
per session. ``uw_calls_a_session`` is the planning figure; the real count is the builder's, per request, in
``provider_calls_daily``, and each name's own count is in the ``names`` Parquet (``tables.NAMES``). A list name takes
``LIST_CALLS`` + ``EXPIRY_CALLS`` per expiry, plus one call per extra page of a paged answer (500 rows a page); an
earnings-set name ``EARNINGS_CALLS``; the far prints at most ``FAR_CALLS``; the screener one call per 100 reporting names; the calendar one call per day
and report session (premarket, afterhours) plus one per extra 100 names. The planning numbers below are assumptions
until the first week of real runs replaces them (dataset_check notes and the ``names`` rows).

**Paging is part of the count, and SPX is where it shows.** A chain page holds 500 contracts, so an expiry with more
takes a second page, and one with more than 1,000 a third. The first real run (2026-10-28, the sample in PR 250)
matched the model to the call once the extra pages were counted: AAPL 23 expiries, 57 calls; NVDA 25 expiries, 61
calls; both with no extra page. SPX took 64 calls for 20 expiries: 51 without extra pages, plus 13, because its
expiries hold 446 to 1,016 contracts each. That is 207 UW calls for the run: 182 for the three list names and 25 for
the screener. So a name's count is ``list_name_calls(expiries, extra_pages)``, never ``11 + 2 x expiries`` alone,
and ``SPX_CALLS`` stays a planning ceiling. UW's ``SPX`` breakdown listed 20 expiries, the first 2026-11-20 (the
third Friday of November), so this chain holds no weekly or daily SPX expiry; the 0-1 DTE grid the SPX Gamma board
reads comes from ``uw/spot_expiry_strike``, not from this chain.
"""
from __future__ import annotations

import math

KIND = "options"

LIST_CALLS = 11       # expiry-breakdown, the nine stats parts and flow-recent: one call each (a paged one: page 0)
EXPIRY_CALLS = 2      # option-contracts (page 0) and greeks, per expiry
EARNINGS_CALLS = 6    # spot exposures by strike, GEX levels, term structure, options volume, flow-recent, the tape
# An earnings-set name's chain (avo's F2, 18 Nov 2026, for the Implied Probability board): expiry-breakdown, then
# option-contracts for the open-interest-heaviest expiries 1 to 365 days out (no greeks: the board fits prices).
EARNINGS_CHAIN_EXPIRIES = 12
EARNINGS_CHAIN_DAYS = (1, 365)
FAR_CALLS = 3         # the market's far prints (LEAPS scan): at most three pages a session
CALENDAR_DAYS = 20    # trading days in the 28 calendar days ahead (DAYS_AHEAD), each asked twice
PAGE_ROWS = 100       # the screener's ticker batch and the calendar's page

# Planning numbers (assumptions, see the module doc).
EXPIRIES_A_NAME = 25          # a listed name with weeklies, a year out
EXTRA_PAGES_A_NAME = 5        # chain pages past the first of the near expiries
SPX_CALLS = 400               # SPX: about 70 expiries and several chain pages each near the money
REPORTING_NAMES = 2_500       # names on the 28-day calendar at the height of a reporting season
EARNINGS_NAMES = 150          # names reporting the next session that pass the gates, at the height of a season


def list_name_calls(expiries: int, extra_pages: int = 0) -> int:
    return LIST_CALLS + EXPIRY_CALLS * expiries + extra_pages


def earnings_name_calls(expiries: int = EARNINGS_CHAIN_EXPIRIES, extra_pages: int = 0) -> int:
    return EARNINGS_CALLS + 1 + expiries + extra_pages


def uw_calls_a_session(list_names: int, *, expiries: int = EXPIRIES_A_NAME,
                       extra_pages: int = EXTRA_PAGES_A_NAME, spx_calls: int = SPX_CALLS,
                       reporting_names: int = REPORTING_NAMES, earnings_names: int = EARNINGS_NAMES) -> int:
    """UW calls of one session: ``list_names`` names on the option list besides SPX."""
    batches = math.ceil(reporting_names / PAGE_ROWS)
    return (list_names * list_name_calls(expiries, extra_pages) + spx_calls
            + batches                                    # the screener
            + 2 * CALENDAR_DAYS + batches                # the calendar: each day and session, and its extra pages
            + earnings_name_calls() * earnings_names
            + FAR_CALLS)
