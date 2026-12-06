"""SEC 13F v2 envelope split (#1814): a default view under the size line, the rest as detail parts.

The full payload (``report._payload``, ``{cols, rows, fields}``) was 21.4 MB of JSON and 3.52 MB gzip on 6 Dec 2026,
13,509 rows. Even the numbers alone of every row are 2.5 MB of text, so the default view holds fewer rows:

- :func:`default_view`: the ``TOP`` rows by value held, each cell ``[text, val]`` (tone added only where it is not
  ``zero``); no tooltips, filer-flow breaks or filter rows. ``row_count`` is the board's full count, ``parts`` says
  how to find any ticker's full row.
- :func:`detail_parts`: every row in full (the payload's own row, its filter row) in ``BUCKETS`` parts keyed
  ``rows-<xx>``, the bucket being 32-bit FNV-1a of the ticker's UTF-8 bytes modulo ``BUCKETS`` (#1760's rule).

The v1 page is not touched: it keeps reading the full payload file.
"""
from __future__ import annotations

TOP = 1000
BUCKETS = 256
PART_PREFIX = "rows-"
ZERO = "zero"


def fnv1a32(text: str) -> int:
    """32-bit FNV-1a of ``text``'s UTF-8 bytes (offset 2166136261, prime 16777619)."""
    h = 2166136261
    for byte in text.encode("utf-8"):
        h = ((h ^ byte) * 16777619) & 0xFFFFFFFF
    return h


def bucket_key(ticker: str) -> str:
    """The detail part that holds ``ticker``'s full row: ``rows-00`` .. ``rows-ff``."""
    return f"{PART_PREFIX}{fnv1a32(ticker) % BUCKETS:02x}"


def _value(row, at: int):
    v = row[3][at][1] if at >= 0 and at < len(row[3]) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _slim(cell):
    """``[text, val]``, plus the tone where it is not ``zero``; the tooltip is left to the detail part."""
    return [cell[0], cell[1]] if cell[2] == ZERO else [cell[0], cell[1], cell[2]]


def default_view(payload: dict, top: int = TOP) -> dict:
    """The v2 envelope's ``data`` for 13F: the ``top`` rows by value held (missing values last, ticker order)."""
    cols, rows = payload["cols"], payload["rows"]
    at = cols.index("value") if "value" in cols else -1
    ranked = sorted(rows, key=lambda r: (_value(r, at) is None, -(_value(r, at) or 0), r[0]))
    return {
        "cols": cols,
        "rows": [[r[0], r[1], r[2], [_slim(c) for c in r[3]], bool(r[5])] for r in ranked[:top]],
        "row_count": len(rows),
        "order": "value desc",
        "parts": {"prefix": PART_PREFIX, "buckets": BUCKETS, "hash": "fnv1a32(ticker utf-8) % buckets, 2 hex"},
    }


def detail_parts(payload: dict) -> dict:
    """``{rows-<xx>: {"rows": {ticker: row}, "fields": {ticker: filter row}}}`` for every ticker, full fidelity.

    Every bucket is written, empty ones too, so a client never meets a missing part for a valid key.
    """
    fields = payload.get("fields") or {}
    parts = {f"{PART_PREFIX}{b:02x}": {"rows": {}, "fields": {}} for b in range(BUCKETS)}
    for row in payload["rows"]:
        part = parts[bucket_key(row[0])]
        part["rows"][row[0]] = row
        if row[0] in fields:
            part["fields"][row[0]] = fields[row[0]]
    return parts
