"""The tables of ``options.duckdb`` (serving kind ``options``, version 6): their columns, keys, Parquet sources and
windows, the Parquet partitions the datasets write, and the one build of a table from them.

Every table is built from the Parquet partitions of its ``sources`` (``parquet/<source>/<table>/<part>/part-0.parquet``,
``<part>`` being ``date=<session>`` for the UW datasets and ``ticker=<ticker>`` for the IBKR year), deduplicated on its
key (the newest ``fetched_at`` wins), under a primary key. ``option_eod`` serves its last ``EOD_SESSIONS`` sessions
(the Parquet keeps every one) and says so in the build file (``serving.declare_window``), so a session leaving the
window is not taken for a shrink. A table whose Parquet never ran is built empty, never missing.

The long rows of the earnings set (per strike, per expiry, its prints) share the tables of the list names and are
told apart by ``set_name`` (``list`` or ``earnings``), which is part of their key: a name can be in both sets on one
evening (added to the list after its earnings-set fetch) without a key colliding.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb

from ....core.config import to_float
from ... import serving
from .. import base

LIST_SOURCE = "uw/option_list"
SCREENER_SOURCE = "uw/option_screener"
IBKR_SOURCE = "ibkr/iv_history"
UW_IV_SOURCE = "uw/iv_history"           # UW's interpolated IV of past sessions (uw_iv_history.py)
FAR_CONTRACT_SOURCE = "uw/far_contracts"
IBKR_FAR_CONTRACT_SOURCE = "ibkr/far_contracts"   # #746 step 6: the same table from the IBKR evening snapshot
ALPACA_CHAIN_SOURCE = "alpaca/option_chain"        # the nightly Alpaca chain (alpaca_chain.py, F34)
SPX_CHAIN_SOURCE = "ibkr/spx_chain"                # the evening SPX/SPXW chain (ibkr_spx_chain.py, A5/M35)
THETADATA_SPX_CHAIN_SOURCE = "thetadata/spx_chain"  # the same table from ThetaData (thetadata_spx_chain.py, F36)
THETADATA_VIX_CHAIN_SOURCE = "thetadata/vix_chain"  # the VIX/VIXW chain (thetadata_vix_chain.py, options 8)
THETADATA_FAR_CONTRACT_SOURCE = "thetadata/far_contracts"  # thetadata_far_contracts.py
THETADATA_OPTION_CHAIN_SOURCE = "thetadata/option_chain"  # thetadata_option_chain.py (plan v3.2 step 2)
THETADATA_OPTION_TRADES_SOURCE = "thetadata/option_trades"  # thetadata_option_trades.py (plan v3.2 step 4b, #2018)
REPORT_OPTION_DAYS_SOURCE = "thetadata/report_option_days"  # report_option_days.py: a finished backtest file (#2963)
THETADATA_IV_SOURCE = "thetadata/iv_history"          # thetadata_iv_history.py: the year before the chain (#2019)
# #2017/#2019: the frozen UW tables also take the typed ThetaData chain's derived rows (chain_derived.py), owner
# ThetaData where it has a session, before UW's history.
SET_LIST, SET_EARNINGS = "list", "earnings"
SET_BIG = "big"      # option_print only: the largest trades of the session, whichever set the name is in
# option_eod serves this many sessions (the plan's "last 30 sessions"); its Parquet keeps them all.
EOD_SESSIONS = 30
# option_expiry_liquidity serves this many sessions: the Earnings Radar gate reads only the newest one.
LIQUIDITY_SESSIONS = 5

PROVENANCE = [("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
              ("observed", "BOOLEAN")]

# ── The UW fields each table keeps, under UW's own names (docs/openapi.yaml) ──
# /stock/{t}/option-contracts: one row per contract. ``cross_volume`` is in the spec ("Option Contract Cross Volume")
# but UW sent no value on any of the 19,774 contracts of the first real run (2026-10-28); kept, NULL, until it does.
CONTRACT_DOUBLES = ("nbbo_bid", "nbbo_ask", "last_price", "high_price", "low_price", "avg_price", "total_premium",
                    "implied_volatility", "delta", "gamma", "theta", "vega", "rho")
CONTRACT_COUNTS = ("open_interest", "prev_oi", "volume", "ask_volume", "bid_volume", "mid_volume", "no_side_volume",
                   "sweep_volume", "multi_leg_volume", "stock_multi_leg_volume", "floor_volume", "cross_volume")
# /stock/{t}/spot-exposures/strike: the four greeks for calls and puts by open interest, volume, bid and ask.
SPOT_FIELDS = tuple(f"{side}_{greek}_{basis}" for greek in ("gamma", "delta", "charm", "vanna")
                    for side in ("call", "put") for basis in ("oi", "vol", "bid", "ask"))
# /stock/{t}/greek-exposure/strike and /expiry: the exposure of each greek, calls and puts.
EXPOSURE_FIELDS = tuple(f"{side}_{greek}" for greek in ("gex", "delta", "charm", "vanna") for side in ("call", "put"))
# /stock/{t}/flow-per-expiry: the day's flow per expiry.
FLOW_EXPIRY_DOUBLES = tuple(f"{side}_{f}" for side in ("call", "put")
                            for f in ("premium", "premium_ask_side", "premium_bid_side", "otm_premium"))
FLOW_EXPIRY_COUNTS = tuple(f"{side}_{f}" for side in ("call", "put")
                           for f in ("trades", "volume", "volume_ask_side", "volume_bid_side", "otm_trades",
                                     "otm_volume"))
# /stock/{t}/volatility/term-structure: one row per expiry.
TERM_FIELDS = ("volatility", "implied_move", "implied_move_perc")
# /stock/{t}/gex-levels: four strike levels.
GEX_LEVEL_FIELDS = ("call_wall", "gamma_flip", "gamma_magnet", "put_wall")
# /stock/{t}/options-volume: the day's option volume, premium and open interest.
VOLUME_DOUBLES = ("call_premium", "put_premium", "bullish_premium", "bearish_premium", "net_call_premium",
                  "net_put_premium", "avg_3_day_call_volume", "avg_3_day_put_volume", "avg_7_day_call_volume",
                  "avg_7_day_put_volume", "avg_30_day_call_volume", "avg_30_day_put_volume")
VOLUME_COUNTS = ("call_volume", "put_volume", "call_open_interest", "put_open_interest", "call_volume_ask_side",
                 "call_volume_bid_side", "put_volume_ask_side", "put_volume_bid_side")
# /stock/{t}/flow-recent: the prints (UW's "Option Trade").
PRINT_DOUBLES = ("price", "premium", "implied_volatility", "delta", "gamma", "theta", "vega", "rho", "theo",
                 "nbbo_bid", "nbbo_ask", "ewma_nbbo_bid", "ewma_nbbo_ask", "underlying_price")
PRINT_COUNTS = ("size", "volume", "open_interest", "multi_vol", "stock_multi_vol", "ask_vol", "bid_vol", "mid_vol",
                "no_side_vol")
# /screener/stocks: the screener row of a reporting name.
SCREENER_DOUBLES = ("call_volume", "put_volume", "call_open_interest", "put_open_interest", "total_open_interest",
                    "call_premium", "put_premium", "net_call_premium", "net_put_premium", "bullish_premium",
                    "bearish_premium", "call_volume_ask_side", "call_volume_bid_side", "put_volume_ask_side",
                    "put_volume_bid_side", "prev_call_oi", "prev_put_oi", "avg_3_day_call_volume",
                    "avg_3_day_put_volume", "avg_7_day_call_volume", "avg_7_day_put_volume",
                    "avg_30_day_call_volume", "avg_30_day_put_volume", "put_call_ratio", "relative_volume", "close",
                    "prev_close", "week_52_high", "week_52_low", "marketcap", "implied_move", "implied_move_perc",
                    "iv30d", "iv30d_1d", "iv30d_1w", "iv30d_1m", "iv_rank", "volatility",
                    "realized_volatility", "stock_volume")
SCREENER_TEXTS = ("er_time", "issue_type", "sector")
# /earnings/{premarket|afterhours}: the calendar item's fields the Earnings Radar event is made of (``app/runners.py``
# ``_calendar_event``), kept on the name's screener row (version 2, group 3 G3). ``marketcap`` shares the screener's
# column: the screener's value first, the calendar's when the screener has none.
CALENDAR_DOUBLES = ("expected_move_perc", "street_mean_est", "pre_earnings_close", "post_earnings_close")
CALENDAR_TEXTS = ("full_name", "report_time")
# /earnings/{ticker}: the earnings tape, one row per report (UW's "Historical Ticker Earnings").
TAPE_DOUBLES = ("actual_eps", "street_mean_est", "price", "expected_move", "expected_move_perc",
                "pre_earnings_move_1d", "pre_earnings_move_3d", "pre_earnings_move_1w", "pre_earnings_move_2w",
                "post_earnings_move_1d", "post_earnings_move_3d", "post_earnings_move_1w", "post_earnings_move_2w",
                "long_straddle_1d", "long_straddle_1w", "short_straddle_1d", "short_straddle_1w")
# The far prints (LEAPS market scan) a session serves; the Parquet keeps every session.
FAR_PRINT_SESSIONS = 5


def _doubles(names) -> list[tuple[str, str]]:
    return [(n, "DOUBLE") for n in names]


def _counts(names) -> list[tuple[str, str]]:
    return [(n, "BIGINT") for n in names]


@dataclass(frozen=True)
class Table:
    name: str
    schema: list[tuple[str, str]]
    key: tuple[str, ...]
    sources: tuple[str, ...]          # the Parquet folders (under parquet/) whose partitions it unions
    window: int | None = None         # sessions served (newest first); None serves every one
    #: The row ``source`` that owns a session: where a session holds a row of it, the other sources' rows of that
    #: session are not served, so two sources never mix in one session (#1778 review note 2). A tuple is an order:
    #: a session is served from the first of them it holds rows of.
    owner: str | tuple[str, ...] | None = None
    #: The rows served, as SQL; the Parquet keeps the source's answer whole.
    keep: str | None = None

    @property
    def columns(self) -> list[str]:
        return [c for c, _ in self.schema]


OPTION_EOD = Table(
    "option_eod",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("option_symbol", "TEXT"), ("expiry", "DATE"),
     ("strike", "DOUBLE"), ("option_type", "TEXT"), ("days_to_expiry", "INTEGER")]
    + _doubles(CONTRACT_DOUBLES) + _counts(CONTRACT_COUNTS)
    + [("oi_change", "BIGINT"), ("charm", "DOUBLE"), ("vanna", "DOUBLE"), ("greeks_iv", "DOUBLE"),
       ("last_tape_time", "TEXT")] + PROVENANCE,
    ("session_date", "option_symbol"), (LIST_SOURCE, SCREENER_SOURCE, THETADATA_OPTION_CHAIN_SOURCE), window=EOD_SESSIONS,
    owner=("thetadata", "uw"))

OPTION_STRIKE = Table(
    "option_strike",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("set_name", "TEXT"), ("strike", "DOUBLE"), ("price", "DOUBLE")]
    + _doubles(SPOT_FIELDS) + _doubles(EXPOSURE_FIELDS) + [("snapshot_time", "TEXT")] + PROVENANCE,
    ("session_date", "ticker", "set_name", "strike"), (LIST_SOURCE, SCREENER_SOURCE, THETADATA_OPTION_CHAIN_SOURCE),
    owner=("thetadata", "uw"))

OPTION_EXPIRY = Table(
    "option_expiry",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("set_name", "TEXT"), ("expiry", "DATE"),
     ("days_to_expiry", "INTEGER"), ("chains", "BIGINT"), ("open_interest", "BIGINT"), ("volume", "BIGINT")]
    + _doubles(EXPOSURE_FIELDS) + _doubles(FLOW_EXPIRY_DOUBLES) + _counts(FLOW_EXPIRY_COUNTS)
    + _doubles(TERM_FIELDS) + PROVENANCE,
    ("session_date", "ticker", "set_name", "expiry"), (LIST_SOURCE, SCREENER_SOURCE, THETADATA_OPTION_CHAIN_SOURCE),
    owner=("thetadata", "uw"))

OPTION_DAILY = Table(
    "option_daily",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("expiries", "INTEGER"), ("contracts", "INTEGER")]
    + _doubles(GEX_LEVEL_FIELDS) + _doubles(VOLUME_DOUBLES) + _counts(VOLUME_COUNTS)
    + [("iv_rank_1y", "DOUBLE"), ("iv_rank_volatility", "DOUBLE"), ("close", "DOUBLE")] + PROVENANCE,
    ("session_date", "ticker"), (LIST_SOURCE, THETADATA_OPTION_CHAIN_SOURCE, THETADATA_IV_SOURCE),
    owner=("thetadata", "uw"))

OPTION_PRINT = Table(
    "option_print",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("set_name", "TEXT"), ("print_id", "TEXT"),
     ("executed_at", "TEXT"), ("option_symbol", "TEXT"), ("expiry", "DATE"), ("strike", "DOUBLE"),
     ("option_type", "TEXT")]
    + _doubles(PRINT_DOUBLES) + _counts(PRINT_COUNTS)
    + [("exchange", "TEXT"), ("tags", "VARCHAR[]"), ("report_flags", "VARCHAR[]"),
       ("upstream_condition_detail", "TEXT"), ("canceled", "BOOLEAN"), ("side", "TEXT"), ("package", "BOOLEAN")]
    + PROVENANCE,
    ("session_date", "ticker", "set_name", "print_id"),
    (LIST_SOURCE, SCREENER_SOURCE, THETADATA_OPTION_TRADES_SOURCE), owner=("thetadata", "uw"))

# The day's trades of one name summed by side (options 10, #2018; ``thetadata_option_trades.flow_row``). Per option
# type the four sides and the packages add up to the volume and to the premium. Every session.
FLOW_PARTS = ("", "ask_", "bid_", "mid_", "no_side_", "package_")
OPTION_FLOW_DAILY = Table(
    "option_flow_daily",
    [("session_date", "DATE"), ("ticker", "TEXT")]
    + [c for side in ("call", "put") for c in (
        _counts(f"{side}_{p}volume" for p in FLOW_PARTS) + _doubles(f"{side}_{p}premium" for p in FLOW_PARTS)
        + [(f"{side}_small_premium", "DOUBLE"), (f"{side}_trades", "BIGINT")])]
    + PROVENANCE,
    ("session_date", "ticker"), (THETADATA_OPTION_TRADES_SOURCE,))

# One row per name, session, source and tenor: UW's interpolated IV (days 1 to 365, observed by the daily run) and
# IBKR's 30-day option implied volatility (the year a name gets when it joins the list: backfilled, never observed).
IV_DAILY = Table(
    "iv_daily",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("days", "INTEGER"), ("volatility", "DOUBLE"),
     ("implied_move_perc", "DOUBLE"), ("percentile", "DOUBLE")] + PROVENANCE,
    ("session_date", "ticker", "source", "days"), (LIST_SOURCE, IBKR_SOURCE, UW_IV_SOURCE, THETADATA_OPTION_CHAIN_SOURCE,
                                            THETADATA_IV_SOURCE),
    # UW sends zero and negative volatility (3,253 rows on 22 Dec 2026), which an IV rank would take as its low.
    keep="(volatility > 0 OR volatility IS NULL)")

OPTION_SCREENER_DAILY = Table(
    "option_screener_daily",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("report_date", "DATE"), ("report_session", "TEXT"),
     ("screened", "BOOLEAN"), ("passes_gates", "BOOLEAN"), ("option_volume", "BIGINT"),
     ("dollar_option_volume", "DOUBLE")]
    + _doubles(SCREENER_DOUBLES)
    + [(n, "TEXT") for n in SCREENER_TEXTS]
    + [("is_index", "BOOLEAN"), ("next_earnings_date", "DATE"), ("next_dividend_date", "DATE")]
    + _doubles(CALENDAR_DOUBLES) + [(n, "TEXT") for n in CALENDAR_TEXTS] + PROVENANCE,
    ("session_date", "ticker"), (SCREENER_SOURCE,))

ER_OPTIONS = Table(
    "er_options",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("report_date", "DATE"), ("report_session", "TEXT"),
     ("option_volume", "BIGINT"), ("total_open_interest", "BIGINT"), ("dollar_option_volume", "DOUBLE"),
     ("strikes", "INTEGER"), ("expiries", "INTEGER"), ("prints", "INTEGER")]
    + _doubles(GEX_LEVEL_FIELDS) + _doubles(VOLUME_DOUBLES) + _counts(VOLUME_COUNTS) + PROVENANCE,
    ("session_date", "ticker"), (SCREENER_SOURCE, THETADATA_OPTION_CHAIN_SOURCE), owner=("thetadata", "uw"))

# /option-trades with min_dte and min_premium: the market's far-dated prints, every underlying, keyed by UW's print
# id (G3 G5). The newest ones only: the feed is newest-first and a session's three pages hit the 3 x 500 ceiling, so
# the rows are the end of the session, not all of it (#730 item 4).
OPTION_FAR_PRINT = Table(
    "option_far_print",
    [("session_date", "DATE"), ("print_id", "TEXT"), ("ticker", "TEXT"), ("executed_at", "TEXT"),
     ("option_symbol", "TEXT"), ("expiry", "DATE"), ("strike", "DOUBLE"), ("option_type", "TEXT"),
     ("days_to_expiry", "INTEGER")]
    + _doubles(PRINT_DOUBLES) + _counts(PRINT_COUNTS)
    + [("next_earnings_date", "DATE"), ("exchange", "TEXT"), ("tags", "VARCHAR[]"), ("report_flags", "VARCHAR[]"),
       ("upstream_condition_detail", "TEXT"), ("canceled", "BOOLEAN"), ("side", "TEXT"), ("package", "BOOLEAN")]
    + PROVENANCE,
    ("session_date", "print_id"), (SCREENER_SOURCE,), window=FAR_PRINT_SESSIONS)

# /earnings/{ticker} of an earnings-set name, on its evening: one row per report UW lists (avo's D2, 10 Nov 2026).
# A name fetched again a quarter later lists the same reports again; a reader takes the newest session's row.
EARNINGS_TAPE = Table(
    "earnings_tape",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("report_date", "DATE"), ("report_time", "TEXT"),
     ("ending_fiscal_quarter", "DATE"), ("report_source", "TEXT")] + _doubles(TAPE_DOUBLES) + PROVENANCE,
    ("session_date", "ticker", "report_date"), (SCREENER_SOURCE,))

# /screener/option-contracts (min_dte 183, min_premium 50,000) of a session, and the next session's open interest of
# each contract from its chain: one row per far-dated contract and session (#746). The fields are UW's screener row
# under UW's names; the rest is ``uw_far_contracts.contract_rows``. Every session is served (about 2,200 rows each).
FAR_CONTRACT_DOUBLES = ("premium", "avg_price", "open", "high", "low", "close", "chain_prev_close", "stock_price")
FAR_CONTRACT_COUNTS = ("volume", "ask_side_volume", "bid_side_volume", "mid_volume", "no_side_volume",
                       "multileg_volume", "stock_multi_leg_volume", "sweep_volume", "floor_volume", "cross_volume",
                       "trades", "open_interest", "prev_oi")
OPTION_FAR_CONTRACT = Table(
    "option_far_contract",
    [("session_date", "DATE"), ("option_symbol", "TEXT"), ("ticker", "TEXT"), ("option_type", "TEXT"),
     ("expiry", "DATE"), ("strike", "DOUBLE"), ("days_to_expiry", "INTEGER"), ("issue_type", "TEXT"),
     ("sector", "TEXT")]
    + _doubles(FAR_CONTRACT_DOUBLES) + _counts(FAR_CONTRACT_COUNTS)
    + [("last_fill", "TEXT"), ("next_earnings_date", "DATE"), ("ask_share", "DOUBLE"), ("multileg_share", "DOUBLE"),
       ("oi_status", "TEXT"), ("oi_next", "BIGINT"), ("chain_prev_oi", "BIGINT"), ("oi_change", "BIGINT"),
       ("opened_share", "DOUBLE"), ("out_of_range", "BOOLEAN"), ("roll", "BOOLEAN"), ("roll_partner", "TEXT"),
       ("oi_fetched_at", "DOUBLE")]
    + PROVENANCE,
    ("session_date", "option_symbol"), (FAR_CONTRACT_SOURCE, IBKR_FAR_CONTRACT_SOURCE, THETADATA_FAR_CONTRACT_SOURCE),
    # #746 step 6: a session IBKR read is IBKR's whole; UW keeps only the sessions IBKR has none of. Since the move
    # to ThetaData (avo 10 Dec 2026) a session ThetaData read is ThetaData's whole, before IBKR's.
    owner=("thetadata", "ibkr"))

# The Earnings Radar liquidity gate without UW (options 4): one row per name, session and expiry of the nightly Alpaca
# chain, summed from its contracts, with the at-the-money pair the expected move is read from.
OPTION_EXPIRY_LIQUIDITY = Table(
    "option_expiry_liquidity",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("expiry", "DATE"), ("contracts", "INTEGER"),
     ("call_volume", "BIGINT"), ("put_volume", "BIGINT"), ("call_open_interest", "BIGINT"),
     ("put_open_interest", "BIGINT"), ("call_premium", "DOUBLE"), ("put_premium", "DOUBLE"), ("spot", "DOUBLE"),
     ("atm_strike", "DOUBLE"), ("atm_call_mid", "DOUBLE"), ("atm_put_mid", "DOUBLE")]
    + PROVENANCE,
    ("session_date", "ticker", "expiry"), (ALPACA_CHAIN_SOURCE, THETADATA_OPTION_CHAIN_SOURCE), window=LIQUIDITY_SESSIONS,
    owner=("thetadata", "alpaca"))     # thetadata/option_chain's sums since 12 Dec 2026; a session it holds is its alone

# The SPX Gamma board without UW (options 5): one row per session, expiry and strike of the evening SPX and SPXW chain
# (``ibkr_spx_chain.strike_rows``), both classes summed, with the exposures in UW's two conventions. Every session.
SPX_SIDE_FIELDS = ("oi", "volume", "iv", "gamma_oi", "gex", "delta", "charm", "vanna")
SPX_CHAIN_EXPIRY_STRIKE = Table(
    "spx_chain_expiry_strike",
    [("session_date", "DATE"), ("expiry", "DATE"), ("strike", "DOUBLE"), ("dte", "INTEGER"), ("dte_days", "INTEGER"),
     ("spot", "DOUBLE")]
    + [(f"{side}_{f}", "BIGINT" if f in ("oi", "volume") else "DOUBLE")
       for side in ("call", "put") for f in SPX_SIDE_FIELDS]
    + [("contracts", "INTEGER"), ("with_greeks", "INTEGER"),
       # options 7: the session whose close the open interest is (ThetaData stamps D's OI at D 06:30 New York: D-1's
       # close, M47); NULL on IBKR rows, which never wrote a session
       ("oi_date", "DATE"),
       # options 9: SPXW's own IV (settled at the close). ``*_iv`` weighs it with SPX's, settled at the open, on a shared
       # expiry (#3015). NULL where no SPXW is listed, on every VIX row and on the rows written before.
       ("call_pm_iv", "DOUBLE"), ("put_pm_iv", "DOUBLE")]
    + PROVENANCE,
    ("session_date", "expiry", "strike"), (SPX_CHAIN_SOURCE, THETADATA_SPX_CHAIN_SOURCE), owner="thetadata")

# The VIX board (options 8, avo 18 Dec 2026 "B"/"c"): ``spx_chain_expiry_strike``'s columns for the evening VIX and
# VIXW chain (``thetadata_vix_chain.py``), both classes summed. ThetaData's greeks on the index level: the exposures
# are indicative (a VIX option prices off its own future). Every session.
VIX_CHAIN_EXPIRY_STRIKE = Table("vix_chain_expiry_strike", SPX_CHAIN_EXPIRY_STRIKE.schema, SPX_CHAIN_EXPIRY_STRIKE.key,
                                (THETADATA_VIX_CHAIN_SOURCE,), owner="thetadata")

# The Implied Probability board without UW (options 6, #2001): one row per session and contract of the Option watch + earnings names
# (option watch list and names reporting within 28 days, minus SPX), projected from the nightly Alpaca chain and,
# since plan v3.2 step 2, from the evening ThetaData chain (thetadata_option_chain.py).
OPTION_QUOTE = Table(
    "option_quote",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("option_symbol", "TEXT"), ("expiry", "DATE"),
     ("strike", "DOUBLE"), ("option_type", "TEXT"), ("bid", "DOUBLE"), ("ask", "DOUBLE"),
     ("quote_at", "TEXT"), ("quote_stale", "BOOLEAN"), ("last_price", "DOUBLE"),
     ("volume", "BIGINT"), ("open_interest", "BIGINT"), ("oi_date", "DATE"),
     ("spot", "DOUBLE"), ("quote_cutoff", "TEXT"),
     ("iv", "DOUBLE"), ("delta", "DOUBLE"), ("gamma", "DOUBLE")]
    + PROVENANCE,
    ("session_date", "option_symbol"), (ALPACA_CHAIN_SOURCE, THETADATA_OPTION_CHAIN_SOURCE), window=EOD_SESSIONS,
    # Plan v3.2 step 2 (#2015): a session ThetaData typed whole (its completeness gate) is ThetaData's alone;
    # Alpaca serves the sessions ThetaData has none of.
    owner=("thetadata", "alpaca"))

# The option days before each past earnings report (options 11, #2963), from two finished files (report_option_days.py).
# ``report_option_cover`` holds every asked session, read or not and why; ``report_option_day`` a row only where a trade
# of 10 contracts and 10,000 dollars or more was made: bullish and bearish dollars, packages in and single prints alone.
# ``ledger``: the backtest ledger's row that allowed the load.
REPORT_OPTION_DAY = Table(
    "report_option_day",
    [("security_id", "TEXT"), ("report_day", "DATE"), ("grp", "TEXT"), ("session_date", "DATE"), ("up", "DOUBLE"),
     ("down", "DOUBLE"), ("s_up", "DOUBLE"), ("s_down", "DOUBLE"), ("ledger", "TEXT")] + PROVENANCE,
    ("security_id", "report_day", "grp", "session_date"), (REPORT_OPTION_DAYS_SOURCE,))
REPORT_OPTION_COVER = Table(
    "report_option_cover",
    [("security_id", "TEXT"), ("report_day", "DATE"), ("t0", "DATE"), ("session_date", "DATE"), ("read", "BOOLEAN"),
     ("reason", "TEXT"), ("ledger", "TEXT")] + PROVENANCE,
    ("security_id", "report_day", "session_date"), (REPORT_OPTION_DAYS_SOURCE,))

TABLES: dict[str, Table] = {t.name: t for t in (OPTION_EOD, OPTION_STRIKE, OPTION_EXPIRY, OPTION_DAILY, OPTION_PRINT,
                                                IV_DAILY, OPTION_SCREENER_DAILY, ER_OPTIONS, OPTION_FAR_PRINT,
                                                EARNINGS_TAPE, OPTION_FAR_CONTRACT, OPTION_EXPIRY_LIQUIDITY,
                                                SPX_CHAIN_EXPIRY_STRIKE, OPTION_QUOTE, VIX_CHAIN_EXPIRY_STRIKE,
                                                OPTION_FLOW_DAILY, REPORT_OPTION_DAY, REPORT_OPTION_COVER)}

# What makes a row "changed" in a check: its data, not when or by which run it was fetched.
NOT_COMPARED = ("fetched_at", "run_id", "source_as_of")

# Not served: the names a UW dataset has typed for a session, one row each, written after the name's table rows.
# It is the dataset's coverage (names done against names expected), the size of each name's raw file (the plan's
# F5 measure), and the marker of a raw file that is typed: a raw file without its row here (a run killed between
# its fetch and its typing) is typed by the next run.
NAMES = Table(
    "names",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("set_name", "TEXT"), ("raw_bytes", "BIGINT"), ("calls", "INTEGER"),
     ("errors", "TEXT"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")],
    ("session_date", "ticker", "set_name"), ())


# ── Parquet ────────────────────────────────────────────────────────────────────────────────────────────────────

def source_root(source: str) -> Path:
    return base.parquet_root() / source


def partition_path(source: str, table: str, session: date) -> Path:
    return source_root(source) / table / f"date={session.isoformat()}" / "part-0.parquet"


def ticker_partition_path(source: str, table: str, ticker: str) -> Path:
    return source_root(source) / table / f"ticker={ticker}" / "part-0.parquet"


def partitions(table: Table) -> list[Path]:
    return sorted(p for s in table.sources for p in (source_root(s) / table.name).glob("*/part-0.parquet"))


def upsert(source: str, table: Table, rows: list[dict]) -> list[Path]:
    """Merge ``rows`` into their session partitions of ``source`` (one write per session touched)."""
    by_day: dict[date, list[dict]] = {}
    for r in rows:
        by_day.setdefault(r["session_date"], []).append(r)
    return [base.upsert_partition(day_rows, table.schema, list(table.key), partition_path(source, table.name, d))
            for d, day_rows in sorted(by_day.items())]


def names_done(source: str, session: date) -> dict[str, dict]:
    """The ``NAMES`` rows of ``source`` for ``session``, by ticker."""
    part = partition_path(source, NAMES.name, session)
    if not part.exists():
        return {}
    con = base.scratch_con()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(part)})")
        cols = [d[0] for d in cur.description]
        return {r["ticker"]: r for r in (dict(zip(cols, row)) for row in cur.fetchall())}
    finally:
        con.close()


# ── Building the served tables ─────────────────────────────────────────────────────────────────────────────────

LOAD_SESSIONS = 50  # sessions one INSERT of a table's load reads (#2561)


def _windowed(table: Table, parts: list[Path]) -> tuple[list[Path], str | None]:
    """The partitions of the newest ``window`` sessions and the first session kept (None: no window, or no data)."""
    days = sorted({p.parent.name.removeprefix("date=") for p in parts if p.parent.name.startswith("date=")})
    if table.window is None or not days:
        return parts, None
    keep = set(days[-table.window:])
    return [p for p in parts if p.parent.name.removeprefix("date=") in keep], min(keep)


def build_tables(con: duckdb.DuckDBPyConnection, names, ctx=None) -> dict[str, int]:
    """Create each named table in the build file from its Parquet; ``{table: rows}``.

    On a build over a copy of the live file (``ctx.incremental``, #446) a table the copy holds is reloaded only for
    the sessions whose partitions changed (:func:`_reload`)."""
    plan = getattr(ctx, "incremental", None)
    counts = {}
    for name in names:
        t = TABLES[name]
        if plan is not None and _has(con, t.name):
            counts[t.name] = _reload(con, t, plan.changed or ())
            continue
        cols = ", ".join(f'"{c}" {typ}' for c, typ in t.schema)
        con.execute(f'CREATE TABLE "{t.name}" ({cols}, PRIMARY KEY ({", ".join(t.key)}))')
        parts, first = _windowed(t, partitions(t))
        if first is not None:
            serving.declare_window(con, t.name, "session_date", first)
        if parts:
            _load(con, t, parts)
        counts[t.name] = int(con.execute(f'SELECT count(*) FROM "{t.name}"').fetchone()[0])
    return counts


def _has(con: duckdb.DuckDBPyConnection, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM duckdb_tables() WHERE database_name = current_database() "
                            "AND table_name = ?", (table,)).fetchone()[0])


def _load(con: duckdb.DuckDBPyConnection, t: Table, parts: list[Path], sessions: list[str] | None = None) -> None:
    """Insert ``parts``' rows into ``t``, ``LOAD_SESSIONS`` sessions per statement (:func:`_insert`).

    The pick of a key's newest row and of a session's owner both hold the whole statement in memory; the SPX chain's
    ten years in one statement took the build to 12.9 GB (#2561). Both picks look inside one session only, so the
    batches give the same rows. A ``ticker=`` partition holds many sessions: a table with one is loaded whole."""
    by_day: dict[str | None, list[Path]] = {}
    for p in parts:
        by_day.setdefault(_day(p), []).append(p)
    if None in by_day:
        _insert(con, t, parts, sessions)
        return
    days = sorted(by_day)
    for i in range(0, len(days), LOAD_SESSIONS):
        _insert(con, t, [p for d in days[i:i + LOAD_SESSIONS] for p in by_day[d]], sessions)


def _insert(con: duckdb.DuckDBPyConnection, t: Table, parts: list[Path], sessions: list[str] | None) -> None:
    """One statement of :func:`_load`: ``parts``' rows, one per key (the newest ``fetched_at``); only ``sessions``
    when given. A table with an ``owner`` serves a session the owner holds rows of from the owner alone."""
    files = ", ".join(base.sql_path(p) for p in parts)
    names_sql = ", ".join(f'"{c}"' for c in t.columns)
    keys = ", ".join(f'"{k}"' for k in t.key)
    where = "WHERE session_date IN (SELECT unnest(?::DATE[])) " if sessions is not None else ""
    # After the pick of the newest row, so an older answer never stands in for one ``keep`` leaves out.
    keep = f" AND {t.keep}" if t.keep is not None else ""
    # A column no partition holds yet (added after the Parquet was written) is read as NULL.
    src = base.with_all(con, t.schema, f"read_parquet([{files}], union_by_name = true)")
    if t.owner is not None:
        owners = (t.owner,) if isinstance(t.owner, str) else t.owner
        rank = ("CASE source " + " ".join(f"WHEN '{o.replace(chr(39), chr(39) * 2)}' THEN {i}"
                                          for i, o in enumerate(owners)) + f" ELSE {len(owners)} END")
        src = (f"(SELECT * EXCLUDE (_rank, _best) FROM (SELECT *, {rank} AS _rank, "
               f"min({rank}) OVER (PARTITION BY session_date) AS _best FROM {src}) WHERE _rank = _best)")
    con.execute(f'INSERT INTO "{t.name}" SELECT {names_sql} FROM {src} '
                f"{where}QUALIFY row_number() OVER (PARTITION BY {keys} ORDER BY fetched_at DESC) = 1{keep}",
                (sessions,) if sessions is not None else None)


def _day(p: Path) -> str | None:
    return p.parent.name.removeprefix("date=") if p.parent.name.startswith("date=") else None


def _reload(con: duckdb.DuckDBPyConnection, t: Table, changed) -> int:
    """``t`` on the live copy: the rows of every session a changed ``date=`` partition holds are replaced by that
    session's rows of every source; a windowed table also drops the sessions that left its window and loads those
    that entered it. A changed ``ticker=`` partition (a name's IBKR year, many sessions) reloads the table whole.

    Every key of every table holds ``session_date``, so a session's rows are deduplicated within the session only,
    as the whole build does. A gone partition is in ``changed`` (the manifest's); a live file built before the
    manifest is built whole (:func:`full_rebuild_reason`), since its ``built_at`` cannot show one."""
    from .. import dirty
    folders = [source_root(s) / t.name for s in t.sources]
    if any(dirty.keys_of(changed, f, "ticker") for f in folders):
        con.execute(f'DELETE FROM "{t.name}"')
        parts, first = _windowed(t, partitions(t))
        if parts:
            _load(con, t, parts)
        _window(con, t, first)
        return int(con.execute(f'SELECT count(*) FROM "{t.name}"').fetchone()[0])
    dirty_days = set().union(*(dirty.keys_of(changed, f, "date") for f in folders))
    every = partitions(t)
    kept, first = _windowed(t, every)
    reload, drop = set(dirty_days), set(dirty_days)
    if t.window is not None:
        window = {d for p in kept if (d := _day(p))}
        served = {r[0] for r in con.execute(f'SELECT DISTINCT CAST(session_date AS TEXT) FROM "{t.name}"').fetchall()}
        reload = (reload & window) | (window - served)
        drop = reload | (served - window)
    if drop:
        con.execute(f'DELETE FROM "{t.name}" WHERE session_date IN (SELECT unnest(?::DATE[]))',
                    (sorted(drop),))
    parts = [p for p in kept if _day(p) is None or _day(p) in reload]
    if reload and parts:
        _load(con, t, parts, sorted(reload))
    _window(con, t, first)
    return int(con.execute(f'SELECT count(*) FROM "{t.name}"').fetchone()[0])


def _window(con: duckdb.DuckDBPyConnection, t: Table, first: str | None) -> None:
    """The build file's window of ``t`` as a whole build would declare it (a copy carries the live file's)."""
    if first is not None:
        serving.declare_window(con, t.name, "session_date", first)
    elif _has(con, serving.WINDOW_TABLE):
        con.execute(f"DELETE FROM {serving.WINDOW_TABLE} WHERE table_name = ?", (t.name,))


def full_rebuild_reason(ctx=None) -> str | None:
    """A live ``options`` file built before the manifest is built whole once: what it was built from is known only
    by its ``built_at``, which cannot show a gone partition."""
    from .. import dirty
    if serving.live_path("options").exists() and dirty.live_manifest("options") is None:
        return "the live options file has no build manifest yet"
    return None


def compare_by_day(con: duckdb.DuckDBPyConnection, table: Table, kind: str = "options") -> tuple[int, int]:
    """``(added, removed)`` rows of ``table`` against the live file, on its data columns. A windowed table is
    compared inside the build's window only, so the session that left it is not counted as removed."""
    cols = [c for c in table.columns if c not in NOT_COMPARED]
    first = con.execute(f'SELECT min(session_date) FROM "{table.name}"').fetchone()[0] if table.window else None
    if first is None:
        return base.compare_with_live(con, kind, table.name, cols)
    live = serving.live_path(kind)
    new_rows = con.execute(f'SELECT count(*) FROM "{table.name}"').fetchone()[0]
    if not live.exists():
        return int(new_rows), 0
    con.execute(f"ATTACH {base.sql_path(live)} AS live_cmp (READ_ONLY)")
    try:
        known = {r[0] for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'live_cmp'").fetchall()}
        if table.name not in known:
            return int(new_rows), 0
        names = ", ".join(f'"{c}"' for c in base.live_columns(con, table.name, cols))
        old = f'SELECT {names} FROM live_cmp."{table.name}" WHERE session_date >= ?'
        added = con.execute(f'SELECT count(*) FROM (SELECT {names} FROM "{table.name}" EXCEPT ALL {old})',
                            [first]).fetchone()[0]
        removed = con.execute(f'SELECT count(*) FROM ({old} EXCEPT ALL SELECT {names} FROM "{table.name}")',
                              [first]).fetchone()[0]
        return int(added), int(removed)
    finally:
        con.execute("DETACH live_cmp")


# ── Typing helpers ─────────────────────────────────────────────────────────────────────────────────────────────

def to_int(value) -> int | None:
    f = to_float(value)
    return int(f) if f is not None and math.isfinite(f) else None


def to_day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value not in (None, "") else None
    except ValueError:
        return None


def to_bool(value) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return True if text in ("true", "t", "1", "yes") else False if text in ("false", "f", "0", "no") else None


def numbers(item: dict, doubles=(), counts=()) -> dict:
    """The named fields of a UW row typed: DOUBLE ones through ``to_float``, BIGINT ones through ``to_int``."""
    out = {f: to_float(item.get(f)) for f in doubles}
    out.update({f: to_int(item.get(f)) for f in counts})
    return out
