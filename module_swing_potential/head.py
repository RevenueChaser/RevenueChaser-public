"""The Swing board's ``swing-head`` v2 part (RC-public #1834 N7): the run's market regime, as the board prints it.

The regime is the run payload's own word (``core/screen_common.spy_summary``: SPY's close against its 200-day
average), shown in the board header (``report._summary_html``). It lives in no store table, so the board writes it as
a small part beside its envelope, the way Fundamentals writes ``fund-head``. The Welcome board's tile reads it through
:func:`read`. :func:`part` gives the tile's keys; :mod:`v2_split` writes the part, with these and what the v2 screen
shows outside the rows.

Light on purpose: the standard library, ``core/v2_parts`` and ``core/scan_quality`` only, so a reader imports no writer. A run with no rows
writes no envelope and no part (``reporting_common.write_board`` drops both when ``data is None``); the tile then
shows "—", and the board shows its empty message.
"""
from __future__ import annotations

import gzip
import json
import logging

from revenuechaser.core import v2_parts
from revenuechaser.core.scan_quality import regime_parts
from revenuechaser.module_swing_potential import config

logger = logging.getLogger(__name__)

KEY = "swing-head"
#: The summary keys the part carries: the regime, its inputs and the two flags that qualify it.
SUMMARY_KEYS = ("regime", "spy_price", "spy_sma200", "spy_stale", "spy_missing")


def part(payload: dict | None) -> dict:
    """``{"swing-head": {...}}`` from the run payload: the regime and its SPY inputs, with the run's data day."""
    payload = payload or {}
    summary = payload.get("summary") or {}
    head = {k: summary.get(k) for k in SUMMARY_KEYS}
    raw = head["regime"] if head["regime"] is not None else payload.get("regime")  # summary first, as report._render
    label = regime_parts(raw)[1]          # the header's own label, so tile and header never differ
    head["regime"] = None if label == "—" else label
    head["data_as_of"] = payload.get("data_as_of")
    return {KEY: head}


def read(html_path=None) -> dict | None:
    """The stored ``swing-head`` data, or ``None`` when the board has written none (or it does not read).

    The board's page path is looked up at call time, so a test's own output folder is the one read.
    """
    path = v2_parts.part_path(config.SWING_LATEST if html_path is None else html_path, KEY)
    try:
        data = json.loads(gzip.decompress(path.read_bytes()))["data"]
        if not isinstance(data, dict):
            raise TypeError(f"swing-head data is {type(data).__name__}, not an object")
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("swing-head part at %s does not read; the Welcome tile shows no regime", path)
        return None
