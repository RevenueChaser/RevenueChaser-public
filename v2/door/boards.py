"""The envelope files on disk, as the door sees them: which boards exist, their metadata, and their bytes.

No HTTP and no framework here, so the unit tier tests the door's reading rules directly. The board keys and their
artifact stems come from ``core/v2_envelope.BOARDS`` — the contract step 3 wrote — so the door asks for a board by
the one name the dashboard, ``app/dashboard.TABS`` and the JSON Schemas already use. The door never names a stem
of its own, which is what keeps a board added later from needing an edit here.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

from revenuechaser.core import v2_envelope, v2_parts

# The metadata keys of an envelope that the board list repeats. ``data`` is deliberately absent: the list is read
# on every screen load and a board's rows are tens of thousands of them.
LIST_KEYS = ("schema_version", "board", "run_id", "data_asof", "built_at", "private", "renderer")


class UnknownBoard(KeyError):
    """A board key that is not in the v2 contract — never a missing file."""


class NoEnvelope(FileNotFoundError):
    """A known board whose envelope has not been written yet, or was dropped by a Refresh."""


def board_keys() -> tuple[str, ...]:
    """Every board the door serves, in one order, so the list route and the version pointer agree."""
    return tuple(sorted(v2_envelope.BOARDS))


def artifacts_dir() -> Path:
    """Where the boards' artifacts live: ``core.config.OUTPUT_DIR`` (``RC_CACHE_DIR``), read on every call.

    Imported inside the function on purpose. ``core.config`` creates its roots at import time, so a module-level
    import here would make merely importing the door touch the filesystem — and in the e2e tier the roots are
    redirected per process.
    """
    from revenuechaser.core import config
    return Path(config.OUTPUT_DIR)


def envelope_path(board: str) -> Path:
    """The envelope file for ``board``: ``<artifacts>/<stem>.v2.json.gz``, the name ``write_board`` wrote."""
    try:
        stem = v2_envelope.BOARDS[board]
    except KeyError as exc:
        raise UnknownBoard(board) from exc
    return artifacts_dir() / f"{stem}{v2_envelope.ENVELOPE_SUFFIX}"


def stored_bytes(board: str) -> bytes:
    """The envelope exactly as it sits on disk (gzip), for serving it without recompressing per request."""
    path = envelope_path(board)
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise NoEnvelope(board) from exc


def part_path(board: str, key: str) -> Path:
    """The part file of ``key`` for ``board`` (``core/v2_parts``, #1788). Raises :class:`UnknownBoard` or
    ``v2_parts.BadPartKey`` before the filesystem is touched."""
    return v2_parts.part_path(envelope_path(board).with_name(f"{v2_envelope.BOARDS[board]}.html"), key)


def stored_part_bytes(board: str, key: str) -> bytes:
    """A part exactly as it sits on disk (gzip); :class:`NoEnvelope` when this board has no such part now."""
    path = part_path(board, key)
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise NoEnvelope(f"{board}/part/{key}") from exc


def etag(raw: bytes) -> str:
    """The ``ETag`` of an envelope: the hash of its stored bytes (#1757).

    Not the ``run_id``: a rebuild that writes the same bytes must still give a 304, and a rebuild that changes them
    must not, whatever run wrote them.
    """
    return '"' + hashlib.sha256(raw).hexdigest() + '"'


# ``{board: (mtime_ns, size, run_id)}``: the version pointer reads each envelope's ``run_id`` once per file
# version, not on every poll. ``summary`` gunzips every envelope and the list route takes 1.8 s on the Dell (P0,
# #1756); the pointer is polled every 15 s and must not inherit that.
_RUN_IDS: dict[str, tuple[int, int, str | None]] = {}


def run_ids() -> dict[str, str | None]:
    """``{board: run_id}`` for every board the door serves; ``None`` for a board with no envelope yet."""
    out = {}
    for board in board_keys():
        path = envelope_path(board)
        try:
            st = path.stat()
        except FileNotFoundError:
            _RUN_IDS.pop(board, None)
            out[board] = None
            continue
        cached = _RUN_IDS.get(board)
        if cached is None or cached[:2] != (st.st_mtime_ns, st.st_size):
            try:
                run_id = json.loads(gzip.decompress(path.read_bytes())).get("run_id")
            except FileNotFoundError:
                out[board] = None
                continue
            cached = (st.st_mtime_ns, st.st_size, run_id)
            _RUN_IDS[board] = cached
        out[board] = cached[2]
    return out


def read(board: str) -> dict:
    """The envelope as a dict. Raises :class:`UnknownBoard` or :class:`NoEnvelope`, never a gzip error silently."""
    return json.loads(gzip.decompress(stored_bytes(board)))


def data_sha256(board: str) -> str:
    """``sha256`` of the envelope's ``data`` as the payload file stores it — the deploy's six-equal-pairs proof.

    The same bytes ``core.v2_envelope.data_bytes`` builds, so the hash the door reports and the hash of the
    dashboard's decompressed payload file are comparable without either side re-serialising the other's JSON.
    Not for a board in ``v2_envelope.DEFAULT_VIEW_BOARDS`` (SEC 13F, #1814): its envelope holds a default view, so
    the deploy proof is an equal pair for every other board, plus these boards' envelopes with their parts.
    """
    return hashlib.sha256(v2_envelope.data_bytes(read(board))).hexdigest()


def summary(board: str) -> dict:
    """One row of the board list: the envelope's metadata plus where it is and how big, never its ``data``.

    A board with no envelope yet is a row with ``present: false``, not an error: the v2 screens ask the list what
    they may draw, and a board whose job has not run since the deploy is an ordinary state, not a fault.
    """
    if board not in v2_envelope.BOARDS:
        raise UnknownBoard(board)
    path = envelope_path(board)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {"board": board, "present": False}
    envelope = json.loads(gzip.decompress(raw))
    row = {key: envelope.get(key) for key in LIST_KEYS}
    row.update(board=board, present=True, stored_bytes=len(raw), data_bytes=len(v2_envelope.data_bytes(envelope)))
    return row


def board_list() -> list[dict]:
    """Every board's row, in :func:`board_keys` order."""
    return [summary(board) for board in board_keys()]
