"""Daily candles of one ticker, as the live chart draws them (``GET /api/live/v2/daily``, #1684): the prices store's bars,
split-adjusted and without dividends, with the indicators of ``core/chart_indicators.py``.

It reads the store and fetches nothing. So the newest candle is the store's newest session of that ticker; ``newest``
is the store's own, and a client says so when the ticker stands still before it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from revenuechaser.core import chart_indicators
from revenuechaser.rcdata import read

#: Calculated over five years, of which the newest ``chart_indicators.SENT`` candles go out: EMA 200 is settled in most.
DAYS_READ = 5 * 365


class StoreMissing(Exception):
    """The prices store has no file yet, which says nothing about a ticker."""


def _start(day: date) -> int:
    """A daily candle's ``t``: midnight UTC of its session, so it reads as the same date in Amsterdam."""
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def answer(ticker: str, chosen: list[chart_indicators.Choice]) -> dict:
    """The door's bar document for daily candles (the store writes BRK.B as BRK-B). A ticker the store does not hold has empty columns and
    ``error``; without the store's file it raises ``StoreMissing``."""
    if why := read.missing("prices"):
        raise StoreMissing(why)
    # By ticker, so of two securities that ended under one symbol only the one trading now is drawn.
    frame = read.ticker_bars([ticker.replace(".", "-")], start=date.today() - timedelta(days=DAYS_READ), basis="split")
    # A session without a trade is flat (most have no open), and a source can leave out the range; both count all the same.
    frame["open"] = frame["open"].mask(frame["volume"] == 0).fillna(frame["close"])
    frame["high"] = frame["high"].fillna(frame[["open", "close"]].max(axis=1))
    frame["low"] = frame["low"].fillna(frame[["open", "close"]].min(axis=1))
    days = [d.date() if isinstance(d, datetime) else d for d in frame["session_date"]]
    numbers = {k: frame[name].astype(float) for k, name in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"))}
    doc = {"t": [_start(d) for d in days], **{k: [round(x, 6) for x in column] for k, column in numbers.items()},
           "v": frame["volume"].astype(float).fillna(0.0).tolist()}
    out = chart_indicators.daily(doc, chosen)
    newest = read.newest_session()
    out |= {"ts": out["t"][-1] + 86_400 if out["t"] else 0, "newest": _start(newest) if newest else None}
    return out if out["t"] else out | {"error": f"the prices store holds no daily bars of {ticker}"}
