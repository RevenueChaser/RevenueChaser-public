"""The Swing board's v2 ``layout`` (``v2/web/src/board/envelope.ts`` ``Layout``): what to draw, never how.

Step 2 of the v2 Swing plan (see :mod:`v2_split`), row W8. The rows are not copied into the layout: the table names the
``data`` list it reads (``rowsFrom``). ``levels`` is no row key: each client builds that cell from the row's ``stop``,
``entry`` and ``target``, and the three gate cells from ``gates``. ``detail`` names the stem of the rule parts, no part
itself: a row's own part is in its ``gates_part``.
"""
from __future__ import annotations

from revenuechaser.module_swing_potential.head import KEY as HEAD_PART
from revenuechaser.module_swing_potential.v2_split import GATES_PART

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


def layout() -> dict:
    """The layout dict for the envelope. Static: every figure comes from ``data`` and the ``swing-head`` part."""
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
        }],
    }
