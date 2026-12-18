"""Price-history parts for the v2 chart (#1762): each watch-list ticker's daily closes, in column form.

The Swing board job writes them beside its envelope (``write_board(extras=...)``, ``core/v2_parts``, #1788), the door
serves ``GET /api/v1/boards/module_swing_potential/part/close-<ticker>``, and the web chart hands ``t`` and ``c`` to
uPlot as they are (``v2/web/src/components/series.ts``), so ten thousand closes are never split into pairs.

- **Which tickers:** the ``us_equity`` symbols of avo's own lists (``wl_list.feeds`` empty); not the job lists and
  not the universe (Brain, 6 Dec 2026 18:55). On the 6 Dec copies: 373 tickers with bars, 71 of them over 10,000.
- **What:** the prices store's split-basis close (``read.ticker_bars``, one read for every ticker), every session it
  holds, oldest first. ``t`` is the session's midnight UTC in epoch seconds (uPlot's time scale); ``c`` the close to
  six significant figures, which no chart can tell from the stored float and which keeps the largest part
  (AAPL, 10,818 closes) at 62 kB gzip.
- **Why the Swing job:** a part belongs to a board, and Swing is the board job that already reads the prices store's
  daily bars every night. Nothing here writes a store: the parts are cache files next to the Swing envelope.
"""
from __future__ import annotations

import re

from revenuechaser.core import v2_parts
from revenuechaser.module_watchlists import store, symbols
from revenuechaser.rcdata import read

PREFIX = "close-"
SIGNIFICANT = 6


def part_key(ticker: str) -> str | None:
    """``close-<ticker>``, lower case, a dot as ``-`` (``BRK.B`` → ``close-brk-b``); None when it cannot be a key."""
    key = PREFIX + re.sub(r"[^a-z0-9_-]", "-", str(ticker).lower())
    return key if v2_parts.KEY.fullmatch(key) else None


def tickers() -> list[str]:
    """The ``us_equity`` tickers of avo's own lists, each once, sorted."""
    out = set()
    for row in store.lists():
        if row.get("feeds"):
            continue                       # a job list, not one of avo's
        for item in store.items(row["list_id"]):
            # Read from the spelling, as the board does: a stored BRK.B is the prices store's BRK-B (#2344 D14), and a
            # row stored before the share-class fix still says "derived" for NYSE:BRK-B.
            parsed = symbols.parse(item.get("symbol") or "")
            if parsed.coverage == "us_equity" and parsed.ticker:
                out.add(symbols.ticker_key(parsed.ticker))
    return sorted(out)


def columns(frame) -> dict[str, dict]:
    """``{ticker: {"ticker", "t", "c"}}`` from a ``read.ticker_bars`` frame, oldest first; a close-less bar is left out."""
    out: dict[str, dict] = {}
    if not len(frame):
        return out
    # Column-wise, not a Python loop over two million pandas rows (measured: 8.4 s per row loop on the 6 Dec copy).
    frame = frame.loc[frame["close"].notna(), ["ticker", "session_date", "close"]].sort_values(["ticker", "session_date"])
    seconds = (frame["session_date"].astype("datetime64[s]").astype("int64")).tolist()   # a naive midnight is UTC
    closes = [float(f"{x:.{SIGNIFICANT}g}") for x in frame["close"].astype(float).tolist()]
    tickers = frame["ticker"].astype(str).tolist()
    start = 0
    for end in range(1, len(tickers) + 1):
        if end == len(tickers) or tickers[end] != tickers[start]:
            out[tickers[start]] = {"ticker": tickers[start], "t": seconds[start:end], "c": closes[start:end]}
            start = end
    return out


def parts() -> dict[str, dict]:
    """``{part key: {"ticker", "t", "c"}}`` for every watch-list ticker the prices store has a bar of."""
    names = tickers()
    if not names:
        return {}
    out = {}
    for ticker, body in columns(read.ticker_bars(names, basis="split")).items():
        key = part_key(ticker)
        if key is not None:
            out[key] = body
    return out
