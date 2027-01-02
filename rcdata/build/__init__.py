"""The builder: the one process that writes the market store (D1). Run it with ``python -m revenuechaser.rcdata.build``.

``DATASETS`` maps each dataset name to its module's ``DATASET``; ``base.run_request`` runs one queued request. A kind's
datasets are built in this order (``base.build_kind``): the spine's sources stage their Parquet before
``spine/security`` builds the served tables from them.

The ownership store's datasets (PR 16) are their own block, added after the spine's.

An edit here makes a kind whole only through what ``dirty.registry`` reads: its datasets in order and its
``serving.RETIRED_TABLES`` (#3111). A line that decides rows in any other way belongs in the kind's own module, or in
``dirty.registry`` too.
"""
from __future__ import annotations

from .. import serving
from . import econ_calendar_sources, fda_calendar_sources, finnhub_ipo_calendar, finnhub_logo, finnhub_news, market_series
from . import kalshi_macro_odds, tickerinside_ai_debt, tickerinside_archive, uw_greek_expiry_strike, uw_spot_expiry_strike
from .ownership import adv, finra, form4, ftd, gleif, house, ibkr, lobbying, nport, senate, regsho, sched13dg, sec13f, sec13f_list, sec13f_listing
from .ownership import ti_ownership
from .ownership import serve as ownership_serve
from .spine import av_listing, etf_holdings as spine_etf_holdings, funds, ncen, openfigi_map, sec_tickers, sec_tickers_mf, security, wrds

DATASETS = {d.name: d for d in (uw_spot_expiry_strike.DATASET, uw_greek_expiry_strike.DATASET,
                                market_series.DATASET, econ_calendar_sources.DATASET,
                                fda_calendar_sources.DATASET, tickerinside_ai_debt.DATASET,
                                finnhub_ipo_calendar.DATASET,
                                finnhub_news.MARKET_DATASET, finnhub_news.COMPANY_DATASET,
                                kalshi_macro_odds.DATASET, finnhub_logo.DATASET, tickerinside_archive.DATASET,
                                sec_tickers.DATASET,
                                sec_tickers_mf.DATASET, wrds.SEC_IDHIST, wrds.CO_HGIC, wrds.IDXCST_HIS, openfigi_map.DATASET, funds.DATASET,
                                spine_etf_holdings.DATASET, av_listing.DATASET, ncen.DATASET, security.DATASET)}
# The ownership store (PR 16): its sources, then ``ownership/serve``, which derives from their tables (last).
DATASETS.update({d.name: d for d in (finra.DATASET, regsho.DATASET, ibkr.DATASET, ftd.DATASET, sec13f.DATASET,
                                     sec13f_listing.DATASET, sec13f_list.DATASET, form4.DATASET, sched13dg.DATASET,
                                     nport.DATASET, house.DATASET, senate.DATASET, lobbying.DATASET,
                                     gleif.DATASET, adv.DATASET, ti_ownership.DATASET, ownership_serve.DATASET)})

# Market 4: the headlines live only in the News board's ``boards/news.duckdb`` (avo's option A, 10 Nov 2026), so the
# live market file's ``news_headline`` may leave the build. Kept here, not in ``serving.py``: an edit there would
# change every kind's rules fingerprint and rebuild all six files (#649).
serving.RETIRED_TABLES["market"] = ("news_headline",)

# PR 7 (G2): the prices store's sources (the WRDS history last), then ``prices/serving``, which builds the served
# tables from their staging.
from .prices import actions as prices_actions, bars as prices_bars, cover_shares as prices_cover  # noqa: E402
from .prices import floats as prices_floats, serving as prices_serving, wrds_history as prices_wrds  # noqa: E402
from .prices import yahoo_bars as prices_yahoo_bars  # noqa: E402

DATASETS.update({d.name: d for d in (prices_bars.DATASET, prices_actions.DATASET, prices_cover.DATASET,
                                     prices_floats.YAHOO_FLOAT, prices_floats.TV_FLOAT, prices_yahoo_bars.DATASET, prices_wrds.DATASET,
                                     prices_serving.DATASET)})
# #446 steps 3 and 4: ``prices`` builds on a copy of the live file (``prices/incremental.py``).
from .prices import incremental as prices_incremental  # noqa: E402

prices_incremental.enable([d for d in DATASETS.values() if d.kind == prices_bars.KIND])

# The delisted serving layer (#1219, serving kind ``delisted``): one dataset, built from ``wrds/prices``' Parquet.
from .delisted import serving as delisted_serving  # noqa: E402

DATASETS[delisted_serving.DATASET.name] = delisted_serving.DATASET

# ── Fundamentals (build plan PR 12): the sources stage their Parquet, ``fundamentals/tables`` builds the served
# file last (``base.build_kind`` builds a kind's datasets in this order).
from .fundamentals import companyfacts as fundamentals_companyfacts  # noqa: E402
from .fundamentals import earnings as fundamentals_earnings  # noqa: E402
from .fundamentals import estimates as fundamentals_estimates  # noqa: E402
from .fundamentals import filings as fundamentals_filings  # noqa: E402
from .fundamentals import fsds as fundamentals_fsds  # noqa: E402
from .fundamentals import tables as fundamentals_tables  # noqa: E402
from .fundamentals import transcripts as fundamentals_transcripts  # noqa: E402
from .fundamentals import av_earnings as fundamentals_av_earnings  # noqa: E402
from .fundamentals import yf_earnings as fundamentals_yf_earnings  # noqa: E402
from .fundamentals import wrds_fund as fundamentals_wrds  # noqa: E402
from .fundamentals import fx_rates as fundamentals_fx  # noqa: E402
from .fundamentals import finnhub_earnings as fundamentals_finnhub_earnings  # noqa: E402
from .fundamentals import nasdaq_earnings as fundamentals_nasdaq_earnings  # noqa: E402
from .fundamentals import recommendation as fundamentals_recommendation  # noqa: E402
from .fundamentals import yf_upgrades as fundamentals_yf_upgrades  # noqa: E402
from .fundamentals import sec_releases as fundamentals_sec_releases  # noqa: E402
from .fundamentals import wrds_bonds as fundamentals_wrds_bonds  # noqa: E402

DATASETS.update({d.name: d for d in (fundamentals_companyfacts.DATASET, fundamentals_filings.DATASET,
                                     fundamentals_earnings.DATASET, fundamentals_finnhub_earnings.DATASET, fundamentals_nasdaq_earnings.DATASET,
                                     fundamentals_estimates.DATASET, fundamentals_fx.DATASET, fundamentals_fsds.DATASET,
                                     fundamentals_transcripts.DATASET, fundamentals_recommendation.DATASET,
                                     fundamentals_av_earnings.DATASET, fundamentals_yf_earnings.DATASET,
                                     fundamentals_yf_upgrades.DATASET, fundamentals_sec_releases.DATASET,
                                     *fundamentals_wrds.DATASETS, fundamentals_wrds_bonds.DATASET,
                                     fundamentals_tables.DATASET)})

# The options data (G8, serving kind ``options``), in a block of its own.
from .options import ibkr_iv as _options_ibkr_iv, uw_list as _options_uw_list  # noqa: E402
from .options import uw_iv_history as _options_uw_iv_history  # noqa: E402
from .options import uw_far_contracts as _options_uw_far_contracts  # noqa: E402
from .options import ibkr_far_contracts as _options_ibkr_far_contracts  # noqa: E402
from .options import ibkr_earnings_straddle as _options_ibkr_earnings_straddle  # noqa: E402
from .options import alpaca_chain as _options_alpaca_chain  # noqa: E402
from .options import ibkr_spx_chain as _options_ibkr_spx_chain  # noqa: E402
from .options import thetadata_spx_chain as _options_thetadata_spx_chain  # noqa: E402
from .options import thetadata_vix_chain as _options_thetadata_vix_chain  # noqa: E402
from .options import thetadata_far_contracts as _options_thetadata_far_contracts  # noqa: E402
from .options import thetadata_option_chain as _options_thetadata_option_chain  # noqa: E402
from .options import thetadata_option_trades as _options_thetadata_option_trades  # noqa: E402
from .options import thetadata_iv_history as _options_thetadata_iv_history  # noqa: E402
from .options import report_option_days as _options_report_option_days  # noqa: E402
from .options import uw_screener as _options_uw_screener  # noqa: E402

DATASETS.update({d.name: d for d in (_options_uw_list.DATASET, _options_uw_screener.DATASET,
                                     _options_uw_far_contracts.DATASET, _options_ibkr_iv.DATASET,
                                     _options_uw_iv_history.DATASET, _options_ibkr_spx_chain.DATASET,
                                     _options_ibkr_far_contracts.DATASET,
                                     _options_ibkr_earnings_straddle.DATASET,
                                     _options_alpaca_chain.DATASET, _options_thetadata_spx_chain.DATASET,
                                     _options_thetadata_far_contracts.DATASET,
                                     _options_thetadata_option_chain.DATASET,
                                     _options_thetadata_option_trades.DATASET,
                                     _options_thetadata_iv_history.DATASET,
                                     _options_report_option_days.DATASET,
                                     _options_thetadata_vix_chain.DATASET)})

# The SEC form reader (#757, serving kind ``sec_forms``): one dataset, cutting what ``sec/filings`` already stored.
from .sec_forms import forms as sec_forms_forms  # noqa: E402

DATASETS.update({sec_forms_forms.DATASET.name: sec_forms_forms.DATASET})

# The SEC reader tool (serving kind ``sec_reads``): a model's answers to the registered questions about a filing.
from .sec_reads import reads as sec_reads_reads  # noqa: E402

DATASETS.update({sec_reads_reads.DATASET.name: sec_reads_reads.DATASET})

# The service's two questions, registered where the dataset is: the builder is the only thing that asks (#894).
from .sec_reads import company_profile as _sec_questions  # noqa: E402

_sec_questions.register_all()
# ``company.customers`` (#2928): the customers' shares of revenue, asked apart from the profile's text; after its questions,
# because it reads the locator's answers too.
from .sec_reads import customers as _customers  # noqa: E402

_customers.register_all()
# #737: the Fundamentals board's question, last: registration order is run order.
from .sec_reads import debt_note as _debt_note  # noqa: E402

_debt_note.register_all()

# ``earnings.call`` (#1915): an earnings call read into fixed fields with their sentences, after ``debt.note``.
from .sec_reads import earnings_call as _earnings_call  # noqa: E402

_earnings_call.register_all()
# ``earnings.against`` (#1932): the evidence against the same quarter, read from the same call, right after it.
from .sec_reads import earnings_against as _earnings_against  # noqa: E402

_earnings_against.register_all()
# ``earnings.hard.*`` (#2889): the analysts' hard questions, two reads of their turns and a third of what both kept.
from .sec_reads import earnings_hard as _earnings_hard  # noqa: E402

_earnings_hard.register_all()
