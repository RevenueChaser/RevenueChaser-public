"""The Loughran-McDonald Master Dictionary word lists, read from the official CSV on the box (#1868).

The lists that stood here until 7 Dec 2026 were not the Master Dictionary: POSITIVE held only words starting a-c,
NEGATIVE a-d, LITIGIOUS a-l, and words such as "continue", "customer", "just" and "demand" were counted as positive or
litigious (measured over 56 stored calls; #1868). R8's text half was a near-constant because of it.

The file is a Master Dictionary CSV in the authors' layout (https://sraf.nd.edu). It is **not** kept in this public
repository: the authors ask for a licence for commercial use, so the words stay on the box, at ``RC_LM_DICTIONARY``
or ``<RC_MARKET_RAW_DIR>/reference/loughran_mcdonald/master_dictionary.csv``, with a ``SOURCE.txt`` beside it naming
the edition and where it came from. Without the file the lists are ``None`` and R8's text metrics are unavailable --
never a guessed list.

Two editions are read (7 Dec 2026). The current one (1993-2025) has ``Strong_Modal`` and ``Weak_Modal`` columns; the
older one shipped in the ``pysentiment2`` package (LM edition with words dated up to 2014; avo's "Ok" of 7 Dec 2026
to take it while the authors' Google Drive answered "quota exceeded") has one ``Modal`` column, 1 = strong and
3 = weak. The five sentiment columns are required in both. A category column holds the year a word was added, and
a negative year when it was taken out again; only a positive year counts.
"""
from __future__ import annotations

import csv
import functools
import os
from pathlib import Path
from typing import Optional

from revenuechaser.core import config

ENV = "RC_LM_DICTIONARY"
#: The Master Dictionary's sentiment columns, by the name R8 uses; every edition has them.
CATEGORIES = {"negative": "Negative", "positive": "Positive", "uncertainty": "Uncertainty", "litigious": "Litigious",
              "constraining": "Constraining"}
#: The modal lists: their own columns in the current edition, else the older edition's ``Modal`` strength (1 / 3).
MODALS = {"strong_modal": ("Strong_Modal", "1"), "weak_modal": ("Weak_Modal", "3")}


def path() -> Path:
    default = Path(config.MARKET_RAW_DIR) / "reference" / "loughran_mcdonald" / "master_dictionary.csv"
    return Path(os.getenv(ENV) or default)


def lists() -> Optional[dict[str, frozenset[str]]]:
    """``{category: lower-case words}``, or None when the file is not on this box or carries no such column."""
    p = path()
    if not p.is_file():      # not cached: a file installed later is read without a restart (ER-R8-F10)
        return None
    st = p.stat()
    return _load(str(p), st.st_mtime_ns, st.st_size)   # a replaced file is read again


@functools.lru_cache(maxsize=4)
def _load(where: str, _mtime_ns: int = 0, _size: int = 0) -> Optional[dict[str, frozenset[str]]]:
    p = Path(where)
    if not p.is_file():
        return None
    with p.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or "Word" not in rows[0] or any(col not in rows[0] for col in CATEGORIES.values()):
        return None
    out = {name: frozenset(r["Word"].strip().lower() for r in rows if _added(r.get(col)))
           for name, col in CATEGORIES.items()}
    for name, (col, strength) in MODALS.items():
        if col in rows[0]:
            out[name] = frozenset(r["Word"].strip().lower() for r in rows if _added(r.get(col)))
        elif "Modal" in rows[0]:
            out[name] = frozenset(r["Word"].strip().lower() for r in rows
                                  if str(r.get("Modal") or "").strip() == strength)
    return out


def _added(cell) -> bool:
    try:
        return float(cell or 0) > 0
    except ValueError:
        return False
