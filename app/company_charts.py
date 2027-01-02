"""Two parts of v2's ticker page that read a longer history than the rest: the analysts' price targets of the last 12
months (#3542) and the company's return in each calendar month (#3547). Both are cut from what is stored; nothing is
fetched or written, and neither is a signal: the page says so beside each.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import fmean, median

from revenuechaser.core import calendar
from revenuechaser.rcdata import read

TARGET_DAYS = 365
#: What Yahoo's codes mean for the grade; "main" and "reit" keep it.
MOVES = {"up": "up", "down": "down", "init": "new"}


def _last_split(ticker: str, start: date) -> date | None:
    """The newest day since ``start`` on which the shares were split, and the split is in our prices."""
    security = read.security_ids([ticker]).get(ticker)
    days = [read._day(a["ex_date"]) for a in (read.actions([security], start=start) if security else ())
            if a["action"] == "split" and a["applied"]]
    return max(days, default=None)


def targets(ticker: str) -> dict:
    """Every analyst action of the last 12 months, newest first, and the mean, highest and lowest of each firm's newest price
    target. A target from before the last share split is of other shares than today's close, so it is marked ``old`` and
    counted nowhere."""
    start = calendar.today_ny() - timedelta(days=TARGET_DAYS)
    found = read.analyst_actions([ticker], start=start)
    if not found:
        return {"state": "absent", "words": "No analyst action stored for the last 12 months."}
    split = _last_split(ticker, start)
    rows, newest = [], {}
    for r in found:                                     # by moment, so the last one seen of a firm is its newest
        day = read._day(r["graded_on"])
        target = r["target"] if r["target"] and r["target"] > 0 else None
        old = target is not None and split is not None and day < split
        rows.append({"day": day.isoformat(), "firm": r["firm"], "grade": r["to_grade"] or None, "before": r["from_grade"] or None,
                     "move": MOVES.get(r["action"]), "target": target, "prior": r["prior_target"] or None, "old": old})
        if target is not None and not old:
            newest[r["firm"]] = target
    held = list(newest.values())
    return {"state": "data", "words": None, "as_of": rows[-1]["day"], "split": split and split.isoformat(), "rows": rows[::-1],
            "firms": len(held), "average": round(fmean(held), 2) if held else None, "high": max(held, default=None),
            "low": min(held, default=None), "source": "Yahoo Finance, analyst actions"}


def months(ticker: str) -> dict:
    """The price return of every calendar month in the stored daily bars, splits taken out and dividends not. A month counts
    from the last close of the month before, so the first stored month has none, and neither has one after a gap. The month
    that still runs stands in its year and in no average."""
    frame = read.ticker_bars([ticker], basis="split")
    closes: dict[tuple[int, int], float] = {}
    last = None
    for stamp, close in zip(frame["session_date"], frame["close"]):
        last = stamp.date()
        closes[last.year, last.month] = float(close)
    if last is None:
        return {"state": "absent", "words": f"No daily bars stored for {ticker}, so no return by month."}
    after = calendar.next_trading_day(last)
    running = (last.year, last.month) if (after.year, after.month) == (last.year, last.month) else None

    def change(now: tuple, before: tuple) -> float | None:
        was = closes.get(before)
        return round(100 * (closes[now] / was - 1), 2) if now in closes and was else None

    first = min(closes)[0]
    years = []
    for year in range(last.year, first - 1, -1):
        end = (year, 12) if year < last.year else (last.year, last.month)
        cells = [change((year, m), (year, m - 1) if m > 1 else (year - 1, 12)) for m in range(1, 13)]
        years.append({"year": year, "months": cells, "total": change(end, (year - 1, 12))})
    while years and not any(v is not None for v in years[-1]["months"]):
        years.pop()                                     # a stock listed in December has no month in its first year
    if not years:
        return {"state": "absent", "words": f"{ticker} has traded for too short a time for a return by month."}
    kinds = []
    for m in range(12):
        held = [y["months"][m] for y in years if y["months"][m] is not None and (y["year"], m + 1) != running]
        kinds.append({"n": len(held), "up": sum(v > 0 for v in held), "average": round(fmean(held), 2) if held else None,
                      "median": round(median(held), 2) if held else None})
    return {"state": "data", "words": None, "as_of": last.isoformat(), "running": running and running[1], "years": years,
            "by_month": kinds, "source": "Stored daily bars, on today's share basis"}
