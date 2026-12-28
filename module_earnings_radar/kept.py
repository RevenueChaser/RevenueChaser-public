"""The pages a Fetch replaced (#2873; avo, 25 Dec 2026): the last seven, so the board can go back to one.

A Fetch writes one file and replaces the page every reader sees, so the page that stands is copied to
``earnings_radar/kept/`` beside it first. A copy's name is the moment it was kept, its bytes and its file time are the
page's own. A page that shows no company is not kept: seven days without a report would push the last full page out.

Keeping a page and putting one back are jobs of the queue's short lane, which runs one job at a time. A job that stops
half-way leaves a copy equal to the page that stands; such a copy is never offered and goes with the next one kept. Unlike
the rest of the cache a kept page cannot be made again.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from revenuechaser.core.reporting_common import _write_atomic

KEEP = 7
#: A kept page's name. The door lets this and nothing else through, so a request can never name another file.
NAME = re.compile(r"\d{8}T\d{12}Z\Z", re.ASCII)
_STAMP = "%Y%m%dT%H%M%S%fZ"
_NAMES = re.compile(r'<div class="sub">(\d+) events')
_SYNC = re.compile(r'<div class="sync"[^>]*>Last sync: ([^<]*)<')
_EMPTY = '<main class="empty"'


def folder(page: Path) -> Path:
    return Path(page).parent / "earnings_radar" / "kept"


def said(page: Path) -> dict:
    """``{names, last_sync}`` as the written page says them. ``names`` is 0 with no page and on the "no events" page, and
    None on a page whose head this reader does not know."""
    try:
        html = Path(page).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"names": 0, "last_sync": ""}
    names, sync = _NAMES.search(html), _SYNC.search(html)
    return {"names": int(names[1]) if names else 0 if _EMPTY in html else None, "last_sync": sync[1] if sync else ""}


def _copies(page: Path) -> list[Path]:
    """The kept pages, the last one kept first. Any other file in the folder is left alone."""
    try:
        return sorted((p for p in folder(page).iterdir() if p.suffix == ".html" and NAME.match(p.stem)), reverse=True)
    except FileNotFoundError:
        return []


def _last(page: Path) -> Path | None:
    """The last kept page that is not the one that stands."""
    try:
        stands = Path(page).read_bytes()
    except FileNotFoundError:
        stands = None
    for copy in _copies(page):
        try:
            if copy.read_bytes() != stands:
                return copy
        except FileNotFoundError:       # a job removed it since the folder was listed: the window's read runs beside the queue
            continue
    return None


def newest(page: Path) -> dict | None:
    """The page that would come back: ``{id, names, last_sync}``, or None."""
    last = _last(page)
    return {"id": last.stem, **said(last)} if last else None


def _write(data: bytes, written_ns: int, to: Path) -> None:
    _write_atomic(to, data)
    os.utime(to, ns=(written_ns, written_ns))


def _add(page: Path) -> bool:
    """A copy of the standing page, newer by name than every other also when the clock went back; False for a page that shows
    no company. An older copy of the same page goes."""
    if said(page)["names"] == 0:
        return False
    data, copies = page.read_bytes(), _copies(page)
    at = datetime.now(timezone.utc).replace(tzinfo=None)
    if copies:
        at = max(at, datetime.strptime(copies[0].stem, _STAMP) + timedelta(microseconds=1))
    _write(data, page.stat().st_mtime_ns, folder(page) / f"{at:{_STAMP}}.html")
    for old in copies:
        if old.read_bytes() == data:
            old.unlink()
    return True


def _trim(page: Path) -> None:
    for old in _copies(page)[KEEP:]:
        old.unlink()


def keep(page: Path) -> bool:
    """Copies the standing page before it is replaced, and says whether there was one to keep. An ``OSError`` is the
    caller's: a page that cannot be kept must not be replaced."""
    page = Path(page)
    added = _add(page)
    _trim(page)
    return added


def put_back(page: Path, wanted: str) -> dict | None:
    """The last kept page stands again, byte for byte, and the page it replaces is kept in its place, so a second press
    undoes the first. None when ``wanted`` is no longer the last one: the caller saw an older list."""
    page = Path(page)
    last = _last(page)
    if last is None or last.stem != wanted:
        return None
    back = said(last)
    added = _add(page)
    _write(last.read_bytes(), last.stat().st_mtime_ns, page)
    last.unlink()
    _trim(page)
    return {**back, "kept": added}
