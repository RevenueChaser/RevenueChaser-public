"""Board parts: small side envelopes a board job writes next to its v2 envelope, served by the door on their own.

A part is one named slice of a board that a client may read without the whole board: a Dashboard widget's rows
(#1788), a detail envelope (#1760 Relatedness, #1761 Co-movement), preset graph positions (#1769), a ticker's
series (#1762). The board job hands them to ``reporting_common.write_board(..., extras={key: payload})``; the door
answers ``GET /api/v1/boards/{board}/part/{key}`` with the stored gzip bytes, an ETag and a 304, exactly as it does
for the board's own envelope.

Rules this module holds:

- **Same run as its board.** A part carries the board envelope's metadata (``board``, ``run_id``, ``data_asof``,
  ``built_at``, ``private``) plus ``part: <key>``, so a client can tell a part from a different run of its board.
- **Built in memory first** (#1757, A16): :func:`build_all` serialises every part before ``write_board`` writes a
  single file, so a part that cannot be serialised leaves the previous files of the board untouched.
- **Parts first, envelope last.** A board envelope on disk never names a run whose parts are not there yet.
- **No stale part.** A key the board no longer writes is removed after the new files are in place, so the door
  cannot serve a part of an older run as if it were current.
- **Dropped with the board's data on Refresh, kept at a restart** — the same as the envelope (#1772): the start-up
  cut (``scripts/drop_board_artifacts``) drops the page and its rows only.

The key is part of a file name and of a URL, so it is checked against :data:`KEY` before anything is written or read.
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from revenuechaser.core import v2_envelope

# ``<stem>.v2.part.<key>.json.gz``, next to ``<stem>.v2.json.gz``.
PART_INFIX = ".v2.part."
PART_SUFFIX = ".json.gz"

# Lower-case letters, digits, ``-`` and ``_``; starts with a letter or digit; at most 64 characters. No dot, no slash:
# a key never names another file.
KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

# The envelope keys a part repeats; ``layout`` and ``renderer`` describe the board's own screen, not a part.
CARRIED = ("schema_version", "board", "run_id", "data_asof", "built_at", "private")


class BadPartKey(ValueError):
    """A part key that is not :data:`KEY`: refused before any file is written or read."""


def check_key(key: str) -> str:
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise BadPartKey(f"a board part key is [a-z0-9][a-z0-9_-]{{0,63}}, not {key!r}")
    return key


def part_path(html_path, key: str) -> Path:
    """The part file of ``key`` for the board whose page is ``html_path``."""
    p = Path(html_path)
    return p.with_name(f"{p.stem}{PART_INFIX}{check_key(key)}{PART_SUFFIX}")


def existing(html_path) -> dict[str, Path]:
    """``{key: path}`` of every part file of this board now on disk."""
    p = Path(html_path)
    prefix = f"{p.stem}{PART_INFIX}"
    out = {}
    for f in p.parent.glob(f"{prefix}*{PART_SUFFIX}"):
        key = f.name[len(prefix):-len(PART_SUFFIX)]
        if KEY.fullmatch(key):
            out[key] = f
    return out


def build(envelope: dict, key: str, payload) -> dict:
    """One part: the board envelope's run metadata, its key, and its own ``data``."""
    part = {k: envelope.get(k) for k in CARRIED}
    part["part"] = check_key(key)
    part["data"] = payload
    return part


def build_all(html_path, envelope: dict, parts: dict) -> dict[Path, bytes]:
    """Every part serialised and compressed in memory: ``{path: gzip bytes}``. Raises before anything is written."""
    out = {}
    for key, payload in parts.items():
        text = json.dumps(build(envelope, key, payload), **v2_envelope.JSON_ARGS).encode("utf-8")
        gz = gzip.compress(text, compresslevel=6, mtime=0)
        v2_envelope.enforce_part_budget(envelope["board"], key, len(gz))   # #1758: refused before any write
        out[part_path(html_path, key)] = gz
    return out


def drop_stale(html_path, keep) -> list[Path]:
    """Remove the part files of keys not in ``keep``; returns what was removed."""
    gone = []
    for key, path in existing(html_path).items():
        if key not in keep:
            path.unlink(missing_ok=True)
            gone.append(path)
    return gone
