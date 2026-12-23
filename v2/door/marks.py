"""The company marks of the symbol tiles, as files (#1858, contract §9.1): which we hold, and their bytes.

``finnhub/logo`` (``rcdata/build/finnhub_logo.py``) writes both; the door only reads, and a name with no mark is
absent from the index, so the screen draws its monogram without asking.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,14}")


def marks_dir() -> Path:
    """Imported inside for the reason ``boards.artifacts_dir`` gives."""
    from revenuechaser.core import config
    return Path(config.V2_MARKS_DIR)


@lru_cache(maxsize=1)
def _read(path: Path, _mtime_ns: int) -> dict[str, str]:
    return {t: e["v"] for t, e in json.loads(path.read_bytes()).items() if e["v"]}


def index() -> dict[str, str]:
    """``{ticker: version}`` of the marks held; empty before the first run or when the file cannot be read. Parsed once
    per file version, because a board asks for hundreds of marks."""
    path = marks_dir() / "index.json"
    try:
        return _read(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def stored_bytes(ticker: str) -> bytes | None:
    if not _TICKER.fullmatch(ticker):
        return None
    try:
        return (marks_dir() / f"{ticker}.png").read_bytes()
    except OSError:
        return None
