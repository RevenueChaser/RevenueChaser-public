"""The company marks of the symbol tiles, as files (#1858, contract §9.1): which we hold, and their bytes.

``finnhub/logo`` (``rcdata/build/finnhub_logo.py``) writes both; the door only reads, and a name with no mark is
absent from the index, so the screen draws its monogram without asking.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,14}")


def marks_dir() -> Path:
    """Imported inside for the reason ``boards.artifacts_dir`` gives."""
    from revenuechaser.core import config
    return Path(config.V2_MARKS_DIR)


def index() -> dict[str, str]:
    """``{ticker: version}`` of the marks held; empty before the first run or when the file cannot be read."""
    try:
        held = json.loads((marks_dir() / "index.json").read_bytes())
        return {t: e["v"] for t, e in held.items() if e["v"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def stored_bytes(ticker: str) -> bytes | None:
    if not _TICKER.fullmatch(ticker):
        return None
    try:
        return (marks_dir() / f"{ticker}.png").read_bytes()
    except OSError:
        return None
