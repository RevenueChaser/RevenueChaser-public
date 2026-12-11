"""Where a board's saved setting overrides come from (#404; live-funnel plan PR 3).

The store is the ops store's append-only ``board_setting_change`` table (``rcdata/ops.py``, both backends): a key's
newest row is its override, and a NULL value means "back to the default". Only the boards in ``SAVEABLE`` read it;
every other board runs on its config defaults, as it did since the old ``board_settings`` table went (#860).

It is its own module so that the readers of a saved value do not all have to import :mod:`core.board_settings`, which
reaches every board module to collect its specs. ``core.llm_jobs`` is such a reader — every LLM job calls it — and the
import would have put every board on the path of the root conftest's own imports, which makes CI run the whole suite
for any board change (``scripts/select_tests.py``).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: The boards whose settings can be saved (avo, 11 Dec 2026: Fundamentals' thresholds and its own filters).
SAVEABLE = frozenset({"module_fundamentals"})


def changes(board: str) -> list[dict]:
    """Every saved change of ``board``, oldest first (``id, change_id, key, value, at, by``); [] for another board."""
    if board not in SAVEABLE:
        return []
    from revenuechaser.rcdata import ops
    return ops.setting_changes(board)


def fold(rows: list[dict]) -> dict[str, float]:
    """The overrides ``rows`` (oldest first) leave: each key's newest value, a NULL dropping the key."""
    out: dict[str, float] = {}
    for r in rows:
        if r["value"] is None:
            out.pop(r["key"], None)
        else:
            out[r["key"]] = r["value"]
    return out


def overrides(board: str) -> dict[str, float]:
    """The values saved for ``board``, by setting key. An unreadable store is no overrides: the board runs on its
    defaults rather than failing (``module_fundamentals/settings.py``)."""
    try:
        return fold(changes(board))
    except Exception as exc:                      # the store down must never stop a scan or a page
        logger.warning("saved settings of %s unreadable, using the defaults: %s", board, exc)
        return {}
