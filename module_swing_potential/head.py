"""The Swing board's ``swing-head`` v2 part (RC-public #1834 N7): the run's market regime, as the board prints it.

The regime is the run payload's own word (``core/screen_common.spy_summary``: SPY's close against its 200-day
average), shown in the board header (``report._summary_html``). It lives in no store table, so the board writes it as
a small part beside its envelope, the way Fundamentals writes ``fund-head``. The Welcome board's tile reads it through
:func:`read`, so the part's file name and shape have one owner.

Light on purpose: the standard library and ``core/v2_parts`` only, so a reader imports no writer. A run with no rows
writes no envelope and no part (``reporting_common.write_board`` drops both when ``data is None``); the tile then
shows "—", and the board shows its empty message.
"""
from __future__ import annotations

import gzip
import json
import logging

from revenuechaser.core import v2_parts
from revenuechaser.module_swing_potential.config import SWING_LATEST

logger = logging.getLogger(__name__)

KEY = "swing-head"
#: The summary keys the part carries: the regime, its inputs and the two flags that qualify it.
SUMMARY_KEYS = ("regime", "spy_price", "spy_sma200", "spy_stale", "spy_missing")


def part(payload: dict | None) -> dict:
    """``{"swing-head": {...}}`` from the run payload: the regime and its SPY inputs, with the run's data day."""
    payload = payload or {}
    summary = payload.get("summary") or {}
    head = {k: summary.get(k) for k in SUMMARY_KEYS}
    head["regime"] = payload.get("regime", head["regime"])
    head["data_as_of"] = payload.get("data_as_of")
    return {KEY: head}


def read(html_path=SWING_LATEST) -> dict | None:
    """The stored ``swing-head`` data, or ``None`` when the board has written none (or it does not read)."""
    path = v2_parts.part_path(html_path, KEY)
    try:
        return json.loads(gzip.decompress(path.read_bytes()))["data"]
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("swing-head part at %s does not read; the Welcome tile shows no regime", path)
        return None
