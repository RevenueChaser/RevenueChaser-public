"""The ownership store (build plan PR 16): who is short a name, who fails to deliver it, who holds it at quarter end
and who trades it from inside, served from ``ownership.duckdb``.

Each source dataset fetches raw files, types them to Parquet and builds its own served table from that Parquet:

- ``finra/short_interest``: FINRA's consolidated short interest, twice a month, one settlement date at a time;
- ``finra/short_volume``: FINRA's daily short sale volume per symbol, one file a session (#3448);
- ``regsho/threshold``: the Reg SHO threshold lists of Nasdaq and the NYSE markets, one file per market and day;
- ``ibkr/shortable``: IBKR's public short-stock file (borrow fee, rebate, shares available), once a session;
- ``sec/ftd``: the SEC's fails-to-deliver data, one file per half month;
- ``sec/13f``, ``sec/form4``, ``sec/13dg``: Form 13F, Form 4 and Schedules 13D and 13G as they arrive, walked
  through the EDGAR daily index (``edgar.Feed``), each request paced for the SEC (``sec.Pacer``);
- ``house/ptr``: the trades members of the House report on their Periodic Transaction Reports (G1 of #1435);
- ``senate/ptr``: the same for senators, from the Senate's eFD search through the VPN proxy;
- ``lda/lobbying``: the quarterly lobbying reports of LDA.gov, each client named a ticker by its company name (#1864);
- ``gleif/lei``: GLEIF's ISIN-to-LEI map and each LEI's Level 1 legal name, weekly (#1596);
- ``sec/adv``: the SEC's monthly Form ADV adviser files and each 13F filer's CRD, for our own institution labels
  (#1653);
- ``tickerinside/ownership``: TickerInside's ETF ownership ledger, each stock's lower-bound percent held by US ETFs
  (#1678).

``ownership/serve`` is built last: the 13F totals per ticker and quarter, each CUSIP named through the spine, and
the views under the old table names (``sec13f_totals``, ``short_interest``). It also serves UW's institution map as
its last snapshots left it (frozen Parquet, ``uw_frozen``; the ``uw/institutions`` fetch is gone since F31, avo
5 Dec 2026).

A symbol a source writes is named by the spine (``common.symbol_tickers``): the ticker itself when the live
``security`` table holds it, else the one ticker that squashes to it (``BFA`` -> ``BF-A``), else none; an issuer by
its CIK or CUSIP (``common.issuer_tickers``, ``common.cusip_issuer_map``). The spine is read, never written.
"""
from __future__ import annotations

KIND = "ownership"

#: The tables ``ownership/serve`` builds from the 13F filings (``serve.TABLES``). Named here so a source can
#: declare which of them its rows feed (``feeds``, #326) without importing the dataset built after it;
#: ``rcdata/tests/test_shrink_scope.py`` keeps it in step with ``serve.TABLES``.
SERVED_13F = ("sec13f_cusip_map", "sec13f_filer_period", "sec13f_ticker_period", "sec13f_periods",
              "sec13f_filer_breaks", "sec13f_type_holdings", "sec13f_type_sector", "sec13f_type_flow",
              "sec13f_filer_style", "sec13f_filer_holdings", "sec13f_option_exposure", "sec13f_filer_options",
              "sec13f_prn_par", "sec13f_reported_by", "sec13f_late_reveals",
              "sec13f_option_holders", "sec13f_prn_holders", "sec13f_filer_type", "sec13f_corrected")

