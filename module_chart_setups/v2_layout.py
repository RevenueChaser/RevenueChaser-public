"""The Chart Setups board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``) and the words about each setup.

``data`` holds one list a setup, and each is a tab with its own columns. There is no tab over all of them: two setups do
not share a figure to compare them by.
"""
from __future__ import annotations

from revenuechaser.module_chart_setups import setups

LAYOUT_VERSION = 1
HEAD_PART = "chart-setups-head"
TITLE = "Chart Setups"

#: A condition of ``setups.SETUPS`` in words, so the sentence on the screen carries the rule's own numbers.
WORDS = {
    "gap": "opens at least {percent}% above the last close",
    "volume": "trades at least {times} times its average dollar volume of the 20 days before",
    "day": "closes at least {percent}% {side}",
    "held": "closes no lower than it opened",
    "squeeze": "is on the first day of a squeeze (two deviations of 20 closes are under 1.5 average true ranges)",
    "touch": f"falls to within {setups.TOUCH:.0%} of its 200-day exponential average or at most {setups.DEEPEST:.0%} under it, after a close above it",
    "traded": "trades at least ${millions}M a day (price times the average volume of 10 days)",
    "stack": "has its 8, 21, 50 and 200-day exponential averages in that order, the shortest on top",
}

#: The setups with a list, in tab order. One stands here once its count over a year gave 1 to 80 companies on the middle
#: day (plan section 5); ``counted`` is that count, of 25 Dec 2026 over 252 sessions.
SHOWN = {
    "episodic_pivot": {
        "title": "Episodic Pivot", "counted": "about 1 company a day, and none on one day in three",
        "example": {"ticker": "MRNA", "day": "2026-08-19", "from": "the shared post",
                    "link": "https://twitter.com/cevikfinance/status/2090447784079937979"},
        "about": "The post asks for a big gap on news, at 3 to 5 times the usual volume. Our own choices: 10% for the gap, dollars "
                 "over 20 days for the volume, and a close that is 10% up and not under the open: a gap that "
                 "fades is left out. The news itself is not checked, and neither is how long the stock had been forgotten: 60 days "
                 "before shows it.",
    },
    "squeeze": {
        "title": "Squeeze", "counted": "about 8 companies a day",
        "example": {"ticker": "NOW", "day": "2026-09-24", "from": "your own screenshot", "link": None},
        "about": "The screenshot shows a squeeze over 20 days with the four averages in order. Our own choices: the indicator's usual "
                 "2 deviations and 1.5 ranges, and the first day only. A squeeze that stops for a day and comes back is listed again.",
    },
    "ema200_touch": {
        "title": "EMA 200 touch", "counted": "about 59 companies a day",
        "example": {"ticker": "ARM", "day": "2026-10-14", "from": "one of 15 names in the shared post",
                    "link": "https://twitter.com/cevikfinance/status/2110463397636481172"},
        "about": "The post names stocks that fell to their 200-day exponential average. Our own choices: 1% as the distance, a low at "
                 "most 10% under it (the lowest of the 15 names was 7.3% under), and a close above the average the day before. Of the "
                 "15 names, 13 meet the rule on that day: HOOD stayed 1.35% above the average and KLIC traded under $100M a day. A "
                 "company can stand here several days in a row.",
    },
}


def rule(key: str) -> str:
    """The setup's rule as one sentence."""
    *first, last = (WORDS[c["kind"]].format(**c) for c in setups.SETUPS[key])
    return f"Listed when the stock {', and '.join([', '.join(first), last] if first else [last])}."


def _col(key, label, kind, **extra):
    return {"key": key, "label": label, "kind": kind, **extra}


# The day's own rise stands under the price as 1D, so it has no column of its own.
_TICKER = _col("ticker", "Ticker", "text", detailKey="name")
_PRICE = _col("price", "Price", "price", symbol="$", precision=2)
_CAP = _col("market_cap", "Mkt cap", "currency", symbol="$")
COLUMNS = {
    "episodic_pivot": [
        _TICKER, _PRICE,
        _col("gap", "Gap", "percent", precision=1),
        _col("volx", "Volume", "number", precision=1),
        _col("in_range", "Close in range", "percent", precision=0),
        _col("r60_before", "60 days before", "percent", precision=1),
        _CAP],
    "squeeze": [
        _TICKER, _PRICE,
        _col("over21", "Over EMA 21", "percent", precision=1),
        _col("over200", "Over EMA 200", "percent", precision=1),
        _col("atr14", "ATR 14", "percent", precision=1),
        _col("high252", "From 52-week high", "percent", precision=1),
        _CAP],
    "ema200_touch": [
        _TICKER, _PRICE,
        _col("le200", "Low over EMA 200", "percent", precision=1),
        _col("over200", "Over EMA 200", "percent", precision=1),
        _col("atr14", "ATR 14", "percent", precision=1),
        _col("high252", "From 52-week high", "percent", precision=1),
        _CAP],
}


def layout() -> dict:
    return {
        "layout_version": LAYOUT_VERSION, "title": TITLE,
        "scope": "US-listed companies whose daily bars met a written chart rule on the session",
        "source": "identity spine (names) · daily bars and market caps (prices store)",
        "head": HEAD_PART,
        "panels": [{"id": key, "title": s["title"], "description": rule(key),
                    "honestScope": "ADRs are in this list and not in the past test; nothing here is measured yet.",
                    "body": {"kind": "table", "columns": COLUMNS[key], "rows": [], "rowsFrom": key, "sort": None}}
                   for key, s in SHOWN.items()],
    }
