"""The 13F board's snapshot inputs (#375 F2, 13F-B): read from the shared stores, never from a provider.

Per 13F ticker (``load_inputs``), in the shape ``report.board_entries`` reads:

- ``shares_outstanding``, ``shares_source``, ``shares_as_of``, ``shares_note``: the shared reader
  (``core.ownership.shares_outstanding``, #646): the newest SEC cover count, else market cap ÷ price for one-class
  common (``estimate``), else none with the reason in ``shares_note``. The board's ``% Out`` divides by it.

- ``price``: ``{quarter_end: close}`` from D01 (``price_bars_daily``), nominal (splits applied by
  ``prices.apply_events``, as ``prices.daily_bars`` applies them): the last close on or before each quarter end, at
  most ``prices.PRICE_LOOKBACK_DAYS`` calendar days earlier, read in short bounded windows
  (``prices.quarter_end_closes`` says why not the open-ended K8a window). The board's Price Δ is the change
  between the first and the last of these closes.

- ``split_factor``: ``{quarter_end: factor}`` from the prices store (``core.ownership.split_factors_13f``, #732):
  the factor that puts a share count of that quarter end on today's basis. The board divides every quarter's shares
  and flows by it, so a split is not read as buying or selling; ``price`` is on today's basis already (#2988). A
  quarter with no factor stays as filed.

- ``breaks``: ``[{period, kind, shares, cik, filer_name}]`` from the board's own file (``store.read_breaks``, #732): the
  filers that started or stopped reporting the ticker in a settled quarter, which the flows leave out. The board
  marks the ticker and lists them, newest first.

- ``short_pct``, ``short_pct_as_of``: FINRA's newest settlement short interest (``core.ownership.finra_short``, the
  Earnings board's reader too; #576, decision A) over ``shares_outstanding``, in %, both on one split
  basis (``core.ownership.short_pct``), and its settlement day. A settlement older than the
  ``ownership.short_interest`` need allows is not read.

- ``etf_13f``: an ETF's newest settled holders and $ held with their quarter change (``core.ownership.etf_13f``,
  #1436); an ETF gets no ``shares_outstanding``, so no % Out, Short% or flow %, because its units change every day.

- ``insider_buys``: ``{usd, buys, buyers, cluster, newest}`` of the open-market insider purchases of the last
  ``ownership.INSIDER_BUY_DAYS`` (``core.ownership.insider_buys``, Form 4 code P; avo 2 Dec 2026, the first of the
  four unread ownership tables to reach a board). A ticker with no buy has no key.

- ``corrected``: the ticker's ``sec13f_corrected`` rows (``core.ownership.sec13f_corrected``, #3167): per quarter and
  filer the lines the build corrected, as used and as filed. v2 marks a total that stands on them; v1 is frozen.

Insider % is not shown (owner, 12 Nov 2026, #732; it comes back with its new reader, #646). A ticker with no
value for a field has no key for it, so the board shows "—", never 0.

The Fetch (after its shares step), the store-only Refresh and the ``/api/sec_13f/<t>`` chart all read these inputs
here, so every number comes out of the same path.

"""
from __future__ import annotations

import logging
from datetime import date

from revenuechaser.core import ownership
from revenuechaser.core.prices import quarter_end_closes

logger = logging.getLogger(__name__)


def _short_interest(tickers) -> dict[str, dict]:
    """FINRA's newest settlement of each ticker inside the ``ownership.short_interest`` age; ``{}`` and a warning
    when the store cannot be read, never a failed board."""
    try:
        return ownership.finra_short_recent(tickers)
    except Exception as exc:  # noqa: BLE001 - no FINRA rows is "no Short%", never a failed board
        logger.warning("13F short interest unread, Short%% stays empty: %s: %s", type(exc).__name__, exc)
        return {}


def _insider_buys(tickers, closes: dict[str, dict[str, float]]) -> dict[str, dict]:
    """``core.ownership.insider_buys_checked`` (the Earnings Radar's reader too, #1867); ``{}`` and a warning when the
    store cannot be read, never a failed board."""
    try:
        return ownership.insider_buys_checked(tickers, closes)
    except Exception as exc:  # noqa: BLE001 - no Form 4 rows is "no insider buys", never a failed board
        logger.warning("13F insider buys unread, the cell stays empty: %s: %s", type(exc).__name__, exc)
        return {}


def _corrected(tickers) -> dict[str, list[dict]]:
    """``core.ownership.sec13f_corrected`` since ``START_QUARTER``; ``{}`` and a warning when the store cannot be read,
    never a failed board."""
    from revenuechaser.module_sec_13f import engine
    try:
        return ownership.sec13f_corrected(tickers, engine.START_QUARTER)
    except Exception as exc:  # noqa: BLE001 - no rows is "nothing marked", never a failed board
        logger.warning("13F corrected lines unread, no number is marked: %s: %s", type(exc).__name__, exc)
        return {}


def _etf_13f(tickers) -> dict[str, dict]:
    """The ETFs among ``tickers`` with their 13F holders and $ held (``core.ownership.etf_13f``, #1436); ``{}`` and a
    warning when the spine cannot be read, never a failed board."""
    try:
        return ownership.etf_13f(tickers)
    except Exception as exc:  # noqa: BLE001 - no spine is "no ETF rows", never a failed board
        logger.warning("13F ETF rows unread, ETFs read as stocks: %s: %s", type(exc).__name__, exc)
        return {}


def load_inputs(totals: dict, breaks: dict | None = None) -> dict[str, dict]:
    """The board's snapshot inputs of every ticker in ``totals`` (``{ticker: {period: cell}}``): see the module
    docstring. Store reads only, zero network. ``breaks`` are the filer breaks the caller has read already (None: read
    here), so one draw reads nothing twice (#2694). Every quarter from ``START_QUARTER`` is priced: v2's charts show them
    all."""
    from revenuechaser.module_sec_13f import engine
    tickers = [t for t in totals if t]
    quarters = sorted({q for periods in totals.values() for q in periods if q >= engine.START_QUARTER})
    misdated = ownership.misdated_splits_of(tickers)
    out: dict[str, dict] = {}
    # An ETF gets no shares outstanding, so no % Out, Short% or flow % (avo S5, 2 Dec 2026: its units change daily).
    etfs = _etf_13f(tickers)
    for ticker, row in etfs.items():
        out[ticker] = {"etf_13f": row}
    for ticker, so in ownership.shares_outstanding([t for t in tickers if t not in etfs], misdated=misdated).items():
        out[ticker] = {"shares_outstanding": so["shares"], "shares_source": so["source"],
                       "shares_as_of": so["as_of"], "shares_note": so["note"]}
    shorts = {t: r for t, r in _short_interest(tickers).items()
              if r.get("current_short") is not None and out.get(t, {}).get("shares_outstanding")}
    # The count is on today's share basis whatever its day (``shares_outstanding``, #2399), so its basis day is today.
    for ticker, pct in ownership.short_pct({t: (r["current_short"], r["settlement_date"], out[t]["shares_outstanding"],
                                                date.today()) for t, r in shorts.items()}, misdated).items():
        out[ticker].update(short_pct=pct, short_pct_as_of=shorts[ticker]["settlement_date"].isoformat())
    closes = quarter_end_closes(tickers, quarters)
    for ticker, px in closes.items():
        out.setdefault(ticker, {})["price"] = px
    for ticker, row in _insider_buys(tickers, closes).items():
        out.setdefault(ticker, {})["insider_buys"] = row
    for ticker, rows in _corrected(tickers).items():
        out.setdefault(ticker, {})["corrected"] = rows
    wanted = {t: [q for q in periods if q >= engine.START_QUARTER] for t, periods in totals.items() if t}
    for ticker, factors in ownership.split_factors_13f(wanted, misdated).items():
        out.setdefault(ticker, {})["split_factor"] = factors
    if breaks is None:
        from revenuechaser.module_sec_13f import store
        breaks = store.read_breaks(tickers)
    for ticker in tickers:
        if ticker in breaks:
            out.setdefault(ticker, {})["breaks"] = breaks[ticker]
    return out
