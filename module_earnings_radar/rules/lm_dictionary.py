"""The Loughran-McDonald Master Dictionary word lists, read from the official CSV on the box (#1868).

The lists that stood here until 7 Dec 2026 were not the Master Dictionary: POSITIVE held only words starting a-c,
NEGATIVE a-d, LITIGIOUS a-l, and words such as "continue", "customer", "just" and "demand" were counted as positive or
litigious (measured over 56 stored calls; #1868). R8's text half was a near-constant because of it.

The file is the authors' own ``Loughran-McDonald_MasterDictionary_1993-2025.csv`` (https://sraf.nd.edu, "Master
Dictionary"). It is **not** kept in this public repository: the authors ask for a licence for commercial use, so the
words stay on the box, at ``RC_LM_DICTIONARY`` or ``<RC_MARKET_DIR>/reference/loughran_mcdonald/master_dictionary.csv``.
Without the file the lists are ``None`` and R8's text metrics are unavailable -- never a guessed list.

A category column holds the year a word was added, and a negative year when it was taken out again; only a positive
year counts.
"""
from __future__ import annotations

import csv
import functools
import os
from pathlib import Path
from typing import Optional

from revenuechaser.core import config

ENV = "RC_LM_DICTIONARY"
#: The Master Dictionary's sentiment columns, by the name R8 uses.
CATEGORIES = {"negative": "Negative", "positive": "Positive", "uncertainty": "Uncertainty", "litigious": "Litigious",
              "constraining": "Constraining", "weak_modal": "Weak_Modal", "strong_modal": "Strong_Modal"}


def path() -> Path:
    return Path(os.getenv(ENV) or Path(config.MARKET_DIR) / "reference" / "loughran_mcdonald" / "master_dictionary.csv")


def lists() -> Optional[dict[str, frozenset[str]]]:
    """``{category: lower-case words}``, or None when the file is not on this box or carries no such column."""
    return _load(str(path()))


@functools.lru_cache(maxsize=4)
def _load(where: str) -> Optional[dict[str, frozenset[str]]]:
    p = Path(where)
    if not p.is_file():
        return None
    with p.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or "Word" not in rows[0] or any(col not in rows[0] for col in CATEGORIES.values()):
        return None
    return {name: frozenset(r["Word"].strip().lower() for r in rows if _added(r.get(col)))
            for name, col in CATEGORIES.items()}


def _added(cell) -> bool:
    try:
        return float(cell or 0) > 0
    except ValueError:
        return False
