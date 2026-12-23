"""The Asymmetric Growth board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``): what to draw, never how.

``growth``, ``survival`` and ``momentum`` are no card keys: each client builds the three chips from the card's
``signals``, and counts ``total_points`` again with the reader's thresholds, as v1's page does. The cards are packed
(:mod:`v2_split`), so ``rowsFrom`` names the ``data`` list the board's own kit unpacks. ``detail`` names the stem of the
rail's parts: a card's own part is in its ``detail_part``.
"""
from __future__ import annotations

from revenuechaser.module_asymmetric_growth.v2_split import DETAIL_PART, HEAD_PART

LAYOUT_VERSION = 1


def _col(key, label, kind, **extra):
    return {"key": key, "label": label, "kind": kind, **extra}


# Left to right at 1187 px.
COLUMNS = [
    _col("ticker", "Ticker", "text", detailKey="name"),
    _col("total_points", "Pts", "number", precision=0),
    _col("tier", "Tier", "number", precision=0),
    _col("price", "Price", "number", symbol="$", precision=2),        # no 1D / 1W: v1 shows no change either
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("rev_growth", "Rev. growth", "percent", precision=1),
    _col("gross_margin", "Gross margin", "percent", precision=1),
    _col("fcf", "FCF", "currency", symbol="$"),
    _col("runway_years", "Runway", "number", precision=1),
    _col("growth", "G", "number", precision=0),
    _col("survival", "S", "number", precision=0),
    _col("momentum", "M", "number", precision=0),
]


def layout() -> dict:
    """The layout dict for the envelope. Static: every figure comes from ``data`` and the ``ag-head`` part."""
    return {
        "layout_version": LAYOUT_VERSION,
        "title": "Asymmetric Growth",
        "scope": "US-listed · all caps",
        "source": "SEC EDGAR filings · daily bars and market caps (prices store) · SEC Form 13F",
        "head": HEAD_PART,
        "panels": [{
            "id": "cards", "title": "Candidates",
            "description": "Companies scored on three signals: accelerated growth, survival and momentum.",
            "honestScope": "Every scored card of the last scan; tiers, points and filters narrow it in the browser.",
            "body": {"kind": "table", "columns": COLUMNS, "rows": [], "rowsFrom": "rows",
                     "detail": {"part": DETAIL_PART}, "sort": None},
        }],
    }
