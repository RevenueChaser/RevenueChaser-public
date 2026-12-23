"""The Swing board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``): what to draw, never how.

Step 2 of the v2 Swing plan (see :mod:`v2_split`), row W8. The rows are not copied into the layout: the table names the
``data`` list it reads (``rowsFrom``). ``levels`` is no row key: each client builds that cell from the row's ``stop``,
``entry`` and ``target``, and the three gate cells from ``gates``. ``detail`` names the stem of the rule parts, no part
itself: a row's own part is in its ``gates_part``.
"""
from __future__ import annotations

from revenuechaser.module_swing_potential.head import KEY as HEAD_PART
from revenuechaser.module_swing_potential.v2_split import GATES_PART, RECLAIMS

LAYOUT_VERSION = 1


def _col(key, label, kind, **extra):
    return {"key": key, "label": label, "kind": kind, **extra}


# Left to right at 1187 px: 1D and 1W stand under the price as on every v2 board, 1M in its own column.
COLUMNS = [
    _col("ticker", "Ticker", "text", detailKey="name"),
    _col("quality", "Quality", "number", precision=0),
    _col("price", "Price", "price", symbol="$", precision=2),
    _col("change_1m", "1M", "percent", precision=1),
    _col("market_cap", "Mkt cap", "currency", symbol="$"),
    _col("rs_rating", "RS", "number", precision=0),
    _col("levels", "Stop · Entry · Target", "text", sortable=False),
    _col("rr", "R:R", "number", precision=1),
    _col("minervini", "M", "number", precision=0),
    _col("weinstein", "W", "number", precision=0),
    _col("qullamaggie", "Q", "number", precision=0),
]


_BY_KEY = {c["key"]: c for c in COLUMNS}
RECLAIM_COLUMNS = [
    _BY_KEY["ticker"], _BY_KEY["price"],
    _col("sma50", "50-day avg", "number", precision=2),
    _col("above_sma50", "Above", "percent", precision=1),
    _col("below_sessions", "Days below", "number", precision=0),
    *(_BY_KEY[k] for k in ("change_1m", "market_cap", "rs_rating", "minervini", "weinstein", "qullamaggie")),
]
RECLAIM_PANEL = {
    "id": "reclaim", "title": "Reclaim",
    "description": "Names back above their 50-day average on the last session, after at least 10 sessions below it.",
    "honestScope": "Every name of the last scan that crossed on that session, whatever else it passes.",
    "body": {"kind": "table", "columns": RECLAIM_COLUMNS, "rows": [], "rowsFrom": RECLAIMS,
             "detail": {"part": GATES_PART}, "sort": None},
}


def layout(reclaims: bool = False) -> dict:
    """The layout dict for the envelope: every figure comes from ``data`` and the ``swing-head`` part. ``reclaims``:
    the run carries the Reclaim list, empty or not; a Fetch from before it does not, and then no tab is drawn."""
    return {
        "layout_version": LAYOUT_VERSION,
        "title": "Swing Potential",
        "scope": "US-listed · all caps",
        "source": "identity spine (names) · daily bars and market caps (prices store)",
        "head": HEAD_PART,
        "panels": [{
            "id": "setups", "title": "Setups",
            "description": "Long setups that pass at least one of Minervini, Weinstein and Qullamaggie, and the "
                           "direction rule.",
            "honestScope": "Every candidate of the last scan; filters narrow it in the browser.",
            "body": {"kind": "table", "columns": COLUMNS, "rows": [], "rowsFrom": "rows",
                     "detail": {"part": GATES_PART}, "sort": None},
        }, *([RECLAIM_PANEL] if reclaims else [])],
    }
