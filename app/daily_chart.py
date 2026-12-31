"""Daily candles of one ticker, as the live chart draws them (``GET /api/live/v2/daily``, #1684): the prices store's bars,
split-adjusted and without dividends, with the indicators of ``core/chart_indicators.py``.

It reads the store and nothing else: no line at IBKR, no fetch. So the newest candle is the store's newest session of that
ticker; ``newest`` is the store's own, and a client says so when the ticker stands still before it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from revenuechaser.core import calendar, chart_indicators, prices
from revenuechaser.rcdata import read

#: Calculated over five years, of which the newest ``chart_indicators.SENT`` candles go out: EMA 200 is settled in most.
DAYS_READ = 5 * 365


def _start(day: date) -> int:
    """A daily candle's ``t``: midnight UTC of its session, so it reads as the same date in Amsterdam."""
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def answer(ticker: str, chosen: list[chart_indicators.Choice]) -> dict:
    """The door's bar document for daily candles (the store writes BRK.B as BRK-B). A ticker the store does not hold has empty columns and ``error``."""
    frame = prices.daily_bars([ticker.replace(".", "-")], "nominal", start=date.today() - timedelta(days=DAYS_READ))
    days = [d.date() if isinstance(d, datetime) else d for d in frame["session_date"]]
    numbers = {k: frame[name].astype(float) for k, name in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"))}
    doc = {"t": [_start(d) for d in days], **{k: [round(x, 6) for x in column] for k, column in numbers.items()},
           "v": frame["volume"].astype(float).fillna(0.0).tolist()}
    out = chart_indicators.daily(doc, chosen)
    newest = read.newest_session()
    last = datetime.fromtimestamp(out["t"][-1], timezone.utc).date() if out["t"] else None
    out |= {"ts": calendar.session_close(last).timestamp() if last else 0.0, "newest": _start(newest) if newest else None}
    return out if last else out | {"error": f"the prices store holds no daily bars of {ticker}"}
