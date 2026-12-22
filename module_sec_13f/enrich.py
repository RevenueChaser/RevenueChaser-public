"""The 13F board's snapshot inputs (#375 F2, 13F-B): read from the shared stores, never from a provider.

Per 13F ticker (``load_inputs``), in the shape ``report.board_entries`` reads:

- ``shares_outstanding``, ``shares_source``, ``shares_as_of``, ``shares_note``: the shared reader
  (``core.ownership.shares_outstanding``, #646): the newest SEC cover count, else market cap ÷ price for one-class
  common (``estimate``), else none with the reason in ``shares_note``. The board's ``% Out`` divides by it.

- ``price``: ``{quarter_end: close}`` from D01 (``price_bars_daily``), nominal (splits applied by
  ``prices.apply_events``, as ``prices.daily_bars`` applies them): the last close on or before each quarter end, at
  most ``PRICE_LOOKBACK_DAYS`` calendar days earlier, read in short bounded windows (``quarter_end_closes`` says
  why not the open-ended K8a window). The board's Price Δ is the change between the first and the last of these
  closes.

- ``split_factor``: ``{quarter_end: factor}`` from the prices store (``core.ownership.split_factors_13f``, #732):
  the factor that puts a share count of that quarter end on today's basis. The board divides every quarter's shares
  and flows by it and multiplies the close by it, so a split is not read as buying or selling. A quarter with no
  factor stays as filed.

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

Insider % is not shown (owner, 12 Nov 2026, #732; it comes back with its new reader, #646). A ticker with no
value for a field has no key for it, so the board shows "—", never 0.

The Fetch (after its shares step), the store-only Refresh and the ``/api/sec_13f/<t>`` chart all read these inputs
here, so every number comes out of the same path.

"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from revenuechaser.core import ownership

logger = logging.getLogger(__name__)

PRICE_LOOKBACK_DAYS = 10     # a quarter end on a weekend or a holiday still finds the session before it


def quarter_end_closes(tickers, quarters) -> dict[str, dict[str, float]]:
    """``{ticker: {quarter_end: close}}``: the last D01 nominal close on or before each quarter end, within
    ``PRICE_LOOKBACK_DAYS``.

    The K8a window (``prices.daily_bars(start=)``) has no upper bound (an adjusted bar needs the closes after it),
    so one window per quarter end would read every bar from 2025 to today for the whole 13F universe: about 53 s on
    a 2,222-ticker store, against a 3 s Refresh. This read is bounded on both sides instead: only the bars inside
    the quarter-end windows, plus the splits after the first window. The nominal series is ``prices.apply_events``
    (the rule ``daily_bars`` applies: a split divides the bars fetched before it), so a close is the one
    ``daily_bars(basis="nominal")`` returns for that session. Dividends do not change a nominal close.
    """
    from revenuechaser.core import prices
    names = sorted({str(t).strip().upper() for t in tickers if t})
    qs = sorted(set(quarters))
    out: dict[str, dict[str, float]] = {}
    if not names or not qs:
        return out
    windows = [(date.fromisoformat(q) - timedelta(days=PRICE_LOOKBACK_DAYS), date.fromisoformat(q)) for q in qs]
    marks = ", ".join("?" * len(names))
    ranges = " OR ".join("session_date BETWEEN ? AND ?" for _ in windows)
    bars: dict[str, list[dict]] = {}
    for r in prices._read(f"SELECT * FROM price_bars_daily WHERE ticker IN ({marks}) AND ({ranges})",
                          [*names, *(d for w in windows for d in w)], layer=True):
        bars.setdefault(r["ticker"], []).append(r)
    splits: dict[str, list[dict]] = {}
    for r in prices._read(f"SELECT * FROM price_actions WHERE action = 'split' AND ticker IN ({marks}) "
                          f"AND ex_date > ?", [*names, windows[0][0]], layer=True):
        splits.setdefault(r["ticker"], []).append(r)
    for ticker, rows in bars.items():
        series = [b for b in prices.apply_events(rows, splits.get(ticker, []), "nominal") if b.get("close") is not None]
        for (start, end), q in zip(windows, qs):
            inside = [b for b in series if start <= b["session_date"] <= end]
            if inside:
                out.setdefault(ticker, {})[q] = float(inside[-1]["close"])
    return out


def _short_interest(tickers) -> dict[str, dict]:
    """FINRA's newest settlement of each ticker inside the ``ownership.short_interest`` age; ``{}`` and a warning
    when the store cannot be read, never a failed board."""
    try:
        return ownership.finra_short_recent(tickers)
    except Exception as exc:  # noqa: BLE001 - no FINRA rows is "no Short%", never a failed board
        logger.warning("13F short interest unread, Short%% stays empty: %s: %s", type(exc).__name__, exc)
        return {}


def _insider_buys(tickers, closes: dict[str, dict[str, float]]) -> dict[str, dict]:
    """The open-market insider buys of ``tickers``, each line checked against the newest quarter-end close
    (``closes``), a line's price first put on today's basis by the splits of the window (#2251 M2); ``{}`` and a
    warning when the store cannot be read, never a failed board. Unread splits check every line as filed."""
    from revenuechaser.core import prices
    ref = {t: px[max(px)] for t, px in closes.items() if px}
    names = sorted({str(t).strip().upper() for t in tickers if t})
    splits: dict[str, list] = {}
    try:
        start = date.today() - timedelta(days=ownership.INSIDER_BUY_DAYS)
        for r in (prices._read(f"SELECT * FROM price_actions WHERE action = 'split' AND ticker IN "
                               f"({', '.join('?' * len(names))}) AND ex_date > ?", [*names, start], layer=True)
                  if names else []):
            splits.setdefault(r["ticker"], []).append((r["ex_date"], r["value"]))
    except Exception as exc:  # noqa: BLE001 - no split rows is "prices as filed", never a lost cell
        logger.warning("13F insider splits unread, prices checked as filed: %s: %s", type(exc).__name__, exc)
    try:
        return ownership.insider_buys(tickers, ref_price=ref, splits=splits)
    except Exception as exc:  # noqa: BLE001 - no Form 4 rows is "no insider buys", never a failed board
        logger.warning("13F insider buys unread, the cell stays empty: %s: %s", type(exc).__name__, exc)
        return {}


def _etf_13f(tickers) -> dict[str, dict]:
    """The ETFs among ``tickers`` with their 13F holders and $ held (``core.ownership.etf_13f``, #1436); ``{}`` and a
    warning when the spine cannot be read, never a failed board."""
    try:
        return ownership.etf_13f(tickers)
    except Exception as exc:  # noqa: BLE001 - no spine is "no ETF rows", never a failed board
        logger.warning("13F ETF rows unread, ETFs read as stocks: %s: %s", type(exc).__name__, exc)
        return {}


def load_inputs(totals: dict) -> dict[str, dict]:
    """The board's snapshot inputs of every ticker in ``totals`` (``{ticker: {period: cell}}``): see the module
    docstring. Store reads only, zero network."""
    from revenuechaser.module_sec_13f import engine
    tickers = [t for t in totals if t]
    quarters = sorted({q for periods in totals.values() for q in periods if q >= engine.START_QUARTER})
    out: dict[str, dict] = {}
    # An ETF gets no shares outstanding, so no % Out, Short% or flow % (avo S5, 2 Dec 2026: its units change daily).
    etfs = _etf_13f(tickers)
    for ticker, row in etfs.items():
        out[ticker] = {"etf_13f": row}
    for ticker, so in ownership.shares_outstanding([t for t in tickers if t not in etfs]).items():
        out[ticker] = {"shares_outstanding": so["shares"], "shares_source": so["source"],
                       "shares_as_of": so["as_of"], "shares_note": so["note"]}
    shorts = {t: r for t, r in _short_interest(tickers).items()
              if r.get("current_short") is not None and out.get(t, {}).get("shares_outstanding")}
    # The count is on today's share basis whatever its day (``shares_outstanding``, #2399), so its basis day is today.
    for ticker, pct in ownership.short_pct({t: (r["current_short"], r["settlement_date"], out[t]["shares_outstanding"],
                                                date.today()) for t, r in shorts.items()}).items():
        out[ticker].update(short_pct=pct, short_pct_as_of=shorts[ticker]["settlement_date"].isoformat())
    closes = quarter_end_closes(tickers, quarters)
    for ticker, px in closes.items():
        out.setdefault(ticker, {})["price"] = px
    for ticker, row in _insider_buys(tickers, closes).items():
        out.setdefault(ticker, {})["insider_buys"] = row
    wanted = {t: [q for q in periods if q >= engine.START_QUARTER] for t, periods in totals.items() if t}
    for ticker, factors in ownership.split_factors_13f(wanted).items():
        out.setdefault(ticker, {})["split_factor"] = factors
    from revenuechaser.module_sec_13f import store
    for ticker, breaks in store.read_breaks(tickers).items():
        out.setdefault(ticker, {})["breaks"] = breaks
    return out
