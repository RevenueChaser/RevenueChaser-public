"""The Fundamentals board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``): what to draw, never how.

Step 2 of the v2 Fundamentals board plan (claude-coordinator
``repos/revenuechaser/board_fundamentals/plans/2026-12-09_2351_claude-b_v2-fundamentals-board-plan.md``, rows W5, W8,
W16; avo D1, 10 Dec 2026: a table with a detail rail on a row click). The rows are not copied into the layout: each
table names the ``data`` list it reads (``rowsFrom``), so the envelope carries every row once.
"""
from __future__ import annotations

from .report import V2_COUNTRIES_PART, V2_HEAD_PART

LAYOUT_VERSION = 1


def _col(key, label, kind, **extra):
    return {"key": key, "label": label, "kind": kind, **extra}


# W8, left to right at 1187 px. Price stacks 1D and 1W under it (avo D2); Ro40, Q and M are the gate chips (W10).
MAIN_COLUMNS = [
    _col("ticker", "Ticker", "text", detailKey="name"),
    _col("period", "Period", "text", sortable=False),
    _col("rev_growth_ttm", "Growth", "percent", precision=1),
    _col("fcf_margin", "FCF margin", "percent", precision=1),
    _col("price", "Price", "price", symbol="$", precision=2),
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("roic", "ROIC", "percent", precision=1),
    _col("ro40", "Ro40", "number", precision=0),
    _col("quality_score", "Q", "number", precision=0),
    _col("momentum_score", "M", "number", precision=0),
]

# W16: v1's ten Turnaround columns in v1's order (``report.py`` turnaround table head).
TURN_COLUMNS = [
    _col("ticker", "Ticker", "text"),
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("sector", "Sector", "text"),
    _col("fcf_turn", "FCF turns +", "text"),
    _col("margin_up3", "Margin +3 pts", "text"),
    _col("ro40_up10", "Ro40 +10", "text"),
    _col("ebit_margin_fy0", "FY0 EBIT margin", "percent", precision=1),
    _col("ro40_change", "Ro40 change", "number", precision=1),
    _col("fy0", "FY0", "text"),
    _col("status", "Status", "text", sortable=False),
]


# #61. The ticker stands first, as on every table: its cell carries the bookmark, and the phone's card is named by it.
LT_COLUMNS = [
    _col("ticker", "Ticker", "text", detailKey="name"),
    _col("rank", "Rank", "number", precision=0),
    _col("score", "Score", "number", precision=0, detailKey="parts"),
    _col("f", "Fundamentals", "number", precision=0, detailKey="f_parts"),
    _col("m", "Momentum", "number", precision=0),
    _col("l", "LEAPS", "number", precision=0),
    _col("price", "Price", "price", symbol="$", precision=2),
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("sector", "Sector", "text"),
]


def _table(panel_id, title, rows_from, columns, description, honest_scope, sort):
    return {
        "id": panel_id, "title": title, "description": description, "honestScope": honest_scope,
        "body": {"kind": "table", "columns": columns, "rows": [], "rowsFrom": rows_from,
                 "detail": {"part": V2_COUNTRIES_PART} if rows_from == "rows" else None, "sort": sort},
    }


def layout() -> dict:
    """The layout dict for the envelope. Static: every figure comes from ``data`` and the ``fund-head`` part."""
    return {
        "layout_version": LAYOUT_VERSION,
        "title": "Fundamentals",
        "scope": "US-listed · all caps",
        "source": "SEC EDGAR filings · the prices layer (daily bars)",
        "head": V2_HEAD_PART,
        "panels": [
            _table("quality-growth", "Quality-growth", "rows", MAIN_COLUMNS,
                   "Names that pass the Rule of 40 or Quality; Momentum confirms and never lists a name alone.",
                   "Every candidate of the last scan; filters narrow it in the browser.", None),
            _table("turnaround", "Turnaround", "turnaround", TURN_COLUMNS,
                   "Names whose cash flow, margin or Rule of 40 turned up over the last fiscal year.",
                   "The turnaround list of the last Fetch; the pool is shown on request.", None),
            _table("long-term", "Long-term", "long_term", LT_COLUMNS,
                   "Every scanned name ranked on fundamentals, momentum and LEAPS, each 0 to 100.",
                   "Untested: no test has shown that the score says anything about returns. The best 200 are shown.", None),
        ],
    }
