"""The Lifecycle board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``): what to draw, never how.

``data`` holds one list, ``rows``; each row names its group in ``column``. The first tab reads that list. The other three
name a group in ``rowsFrom``: the clients take its rows out of ``rows``, so no row is sent twice.
"""
from __future__ import annotations

from revenuechaser.module_lifecycle import engine

LAYOUT_VERSION = 1
HEAD_PART = "lifecycle-head"
TITLE = "Lifecycle"

GROUPS = {
    engine.ALIGNED: "The chart has broken out and the last fiscal year was in profit.",
    engine.TURNING: "The price is off its low and the chart is turning; a breakout or a profit is still missing.",
    engine.DESERT: "Far below the peak with no new low for a year, and no turn in the chart yet.",
}


def _col(key, label, kind, **extra):
    return {"key": key, "label": label, "kind": kind, **extra}


# Left to right at 1187 px: 1D and 1W stand under the price, as on every v2 board.
COLUMNS = [
    _col("ticker", "Ticker", "text", detailKey="name"),
    _col("price", "Price", "price", symbol="$", precision=2),
    _col("column", "State", "text"),
    _col("stage", "Business", "text"),
    _col("fall_now", "From peak", "percent", precision=1),
    _col("fall_trough", "At the low", "percent", precision=1),
    _col("base_months", "Months since low", "number", precision=0),
    _col("x_trough", "From low", "number", precision=2),
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("net_income", "Net income", "currency", symbol="$"),
    _col("share_change", "Shares 1Y", "percent", precision=1),
]


def _panel(key: str, title: str, description: str) -> dict:
    return {"id": key, "title": title, "description": description,
            "honestScope": "Companies still listed only; a screen, not a tested signal.",
            "body": {"kind": "table", "columns": COLUMNS, "rows": [], "rowsFrom": key, "sort": None}}


def layout() -> dict:
    return {
        "layout_version": LAYOUT_VERSION, "title": TITLE,
        "scope": "US-listed companies at least 60% below their peak, no new low for a year",
        "source": "identity spine (names) · daily bars and market caps (prices store) · SEC annual reports",
        "head": HEAD_PART,
        "panels": [_panel("rows", "All", "Every listed company, the furthest turned first."),
                   *(_panel(key, key.capitalize(), text) for key, text in GROUPS.items())],
    }
