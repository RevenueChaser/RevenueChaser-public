"""The v2 envelope: what a board hands the v2 door, around the payload the old page already reads.

Run plan row 3 (claude-coordinator ``plans/2026-11-21_0230_revenuechaser_v2-run-plan.md``, #1241, epic #1238).
``reporting_common.write_board`` writes it as a second file next to the HTML and the K10 payload::

    {schema_version, board, run_id, data_asof, built_at, private, renderer, layout, data}

``data`` is the payload, unchanged and serialised exactly as the payload file serialises it, so the two files
always agree: ``sha256(data_bytes(envelope)) == sha256(gzip.decompress(payload_file))`` is the step's proof of
done and a test in ``core/tests/test_v2_envelope.py``.
The exception is a board in ``DEFAULT_VIEW_BOARDS`` (SEC 13F first, #1814): its envelope carries a smaller default view
and its detail parts, while the payload file keeps every row for the v1 page.

Why each key:

- ``schema_version`` — the envelope's own version. Not the store's ``_SCHEMA_VERSION``: this file is a regenerable
  artifact under ``.cache/``, so a bump here needs no store checkpoint.
- ``board`` — the dashboard's module key (``module_relatedness``), the name ``app/dashboard.TABS`` and the payload
  route already use, so the door asks for a board by the one name the system has for it.
- ``run_id`` — ``rawstore.writer_run_id()``: the dashboard job that wrote it, so the envelope joins to its
  ``job_runs`` row and the door can refuse an envelope whose build is not the served one (the "payload drift" risk
  of the v2 review; the run plan keys on ``run_id`` where the design plan said ``source_build``).
- ``data_asof`` — the payload's own as-of value, by the ordered key probe below; ``None`` where a board carries
  none (SEC 13F's payload is ``{cols, rows, fields}``).
- ``built_at`` — when this file was written, UTC. A freshness line on a screen reads ``data_asof``, never this.
- ``private`` — ``True`` marks data that never reaches the AI chat, a mock, a fixture or a log (the portfolio of
  run plan row 16 is the first one). Every board today is ``False``.
- ``renderer`` — ``generic`` for a board the v2 renderers draw from ``layout``; ``bespoke`` for one with its own
  code, which Android reaches as a web view and ``parity.json`` does not claim.
- ``layout`` — the panel/table/chart description the generic renderers read. ``None`` until they exist (run plan
  row 8); the key is in the contract from the start so the schemas keep their shape.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ENVELOPE_SCHEMA_VERSION = 1

# Next to the HTML, like the payload (``reporting_common.PAYLOAD_SUFFIX``), and gzip for the same reason: the door
# serves it as stored.
ENVELOPE_SUFFIX = ".v2.json.gz"

GENERIC, BESPOKE = "generic", "bespoke"
RENDERERS = (GENERIC, BESPOKE)

# The boards that write a K10 payload: the dashboard's module key -> its artifact file stem
# (``app/runners.py`` constants, served by ``app/dashboard._module_file``). One schema per entry lives in
# ``v2/schemas/<board>.schema.json``; ``v2/tests/test_v2_schemas.py`` fails an entry without one, and
# ``core/tests/test_v2_envelope.py`` fails a stem the dashboard does not serve.
BOARDS: dict[str, str] = {
    "module_asymmetric_growth": "asymmetric_growth_latest",
    "module_comovement": "comovement_latest",
    "module_fundamentals": "fundamentals_latest",
    "module_relatedness": "relatedness_latest",
    "module_sec_13f": "sec_13f_latest",
    "module_swing_potential": "swing_potential_latest",
    "module_value_chain": "value_chain_latest",         # #1796: company list; each graph is a board part (#1769)
    # Welcome (#1820): its envelope is a small index; the macro and market widgets read its parts.
    "module_welcome": "welcome_latest",
    # VIX (#options 8): the v2 VIX board; its v1 HTML is only a signpost to the v2 door.
    "module_vix": "vix_latest",
    # Lifecycle (#65): v2 only as well, its v1 HTML the same kind of signpost.
    "module_lifecycle": "lifecycle_latest",
    "module_chart_setups": "chart_setups_latest",     # the same (#68)
}
_BY_STEM = {stem: board for board, stem in BOARDS.items()}

# ── The size budget of an envelope (#1758, plan acceptance A4) ──
# A board's default view should be at most 300 kB gzip and 1.5 MB as JSON text (the browser parses it on the main
# thread); above 2 MB gzip it fails (#584's cap). Decimal units, as the plan writes them.
WARN_GZIP_BYTES = 300_000
WARN_TEXT_BYTES = 1_500_000
FAIL_GZIP_BYTES = 2_000_000
# A board over the fail line that only warns until it is split into a default and detail envelopes. avo, 6 Dec 2026
# 11:44 Amsterdam (card on #1758, "A: Uyarı, 13F bölünene kadar"): 13F's envelope was 3.52 MB gzip (P0, #1756); it
# left this set when #1814 split it (272 kB gzip default view on the 6 Dec live rows). Empty now.
WARN_ONLY_UNTIL_SPLIT: frozenset = frozenset()
# Boards whose envelope ``data`` is a default view, not the payload file the v1 page reads (#1814,
# ``write_board(..., envelope_data=...)``): for these the "data hash equals payload hash" proof does not hold.
# Fundamentals joined on 10 Dec 2026: its default view leaves each row's ``countries`` to the ``fund-countries`` part
# (claude-coordinator plan 2026-12-09_2351 step 2b; 1.64 MB text on 8 Dec, over the 1.5 MB line).
# Swing joined on 23 Dec 2026: its view leaves the gate rules to the ``swing-gates-<nnn>`` parts (1.40 MB text on
# 10 Dec).
# Asymmetric Growth joined on 23 Dec 2026: its view is packed by column with shorter figures and leaves the rail's
# fields to the ``ag-detail-<nnn>`` parts (1.88 MB text and 627 kB gzip that day).
# Co-movement joined on 23 Dec 2026: its envelope adds ``head``, what v1's page shows outside the group rows.
DEFAULT_VIEW_BOARDS = frozenset({"module_asymmetric_growth", "module_comovement", "module_sec_13f",
                                 "module_fundamentals", "module_swing_potential"})
OK, WARN, FAIL = "ok", "warn", "fail"
BUDGET_LEVELS = (OK, WARN, FAIL)


def size_verdict(board: str, gzip_bytes: int, text_bytes: int) -> str:
    """``ok``, ``warn`` or ``fail`` for one envelope's two sizes; a board in ``WARN_ONLY_UNTIL_SPLIT`` never fails."""
    if gzip_bytes > FAIL_GZIP_BYTES and board not in WARN_ONLY_UNTIL_SPLIT:
        return FAIL
    if gzip_bytes > WARN_GZIP_BYTES or text_bytes > WARN_TEXT_BYTES:
        return WARN
    return OK


# Board parts (#1788, side envelopes beside the main one): a widget part warns over 50 kB gzip; a price-series part
# (column form ``{t, c}``, key ``close-<ticker>``, #1762) warns over 100 kB and fails over 300 kB gzip (Brain via the
# coordinator, 6 Dec 2026 19:01 Amsterdam; the largest series part was 62 kB that day). A widget part fails on the
# envelope's own 2 MB line.
WARN_PART_GZIP_BYTES = 50_000
WARN_SERIES_PART_GZIP_BYTES = 100_000
FAIL_SERIES_PART_GZIP_BYTES = 300_000
SERIES_PART_PREFIXES = ("close-",)
# A part that is a whole view of its board at another setting (Co-movement's ``co-v-…``), or a stretch of its table (SEC
# 13F's ``ix-…``), has the envelope's own lines.
VIEW_PART_PREFIXES = ("co-v-", "ix-")


def part_verdict(key: str, gzip_bytes: int) -> str:
    """``ok``, ``warn`` or ``fail`` for one board part, by its key: a series part has its own two lines, a part that
    is a whole view the envelope's."""
    if key.startswith(VIEW_PART_PREFIXES):
        warn, fail = WARN_GZIP_BYTES, FAIL_GZIP_BYTES
    elif key.startswith(SERIES_PART_PREFIXES):
        warn, fail = WARN_SERIES_PART_GZIP_BYTES, FAIL_SERIES_PART_GZIP_BYTES
    else:
        warn, fail = WARN_PART_GZIP_BYTES, FAIL_GZIP_BYTES
    return FAIL if gzip_bytes > fail else WARN if gzip_bytes > warn else OK


class EnvelopeTooLarge(ValueError):
    """An envelope over its fail line, refused where the budget is enforced (the e2e tier, ``RC_E2E=1``)."""


def enforce_budget(board: str, gzip_bytes: int, text_bytes: int) -> str:
    """The verdict, raised as :class:`EnvelopeTooLarge` for ``fail`` in CI's e2e tier, else warned on stderr.

    CI is the only place a ``fail`` stops a write (#1758, avo 6 Dec 2026 11:44): every board the e2e tier builds goes
    through ``write_board``, so one over its line turns the run red. On the box a board job never loses its envelope
    for its size; the door's ``/metrics`` (``rc_door_envelope_budget``) carries the verdict of the real ones.
    """
    level = size_verdict(board, gzip_bytes, text_bytes)
    return _enforce(level, f"v2 envelope {board}: {level}, {gzip_bytes:,} B gzip (warn {WARN_GZIP_BYTES:,}, fail "
                           f"{FAIL_GZIP_BYTES:,}), {text_bytes:,} B JSON text (warn {WARN_TEXT_BYTES:,})")


def enforce_part_budget(board: str, key: str, gzip_bytes: int) -> str:
    """:func:`enforce_budget` for one board part; the parts writer (``core/v2_parts``, #1788) calls it per part."""
    level = part_verdict(key, gzip_bytes)
    return _enforce(level, f"v2 part {board}/{key}: {level}, {gzip_bytes:,} B gzip")


def _enforce(level: str, line: str) -> str:
    if level == OK:
        return level
    if level == FAIL and os.environ.get("RC_E2E") == "1":
        raise EnvelopeTooLarge(line)
    print(line, file=sys.stderr)
    return level

# In this order, first non-empty wins. ``data_as_of`` is the data's own date where a board has one (Swing,
# Fundamentals); ``prices_through`` is the session Co-movement's prices end at, whose ``as_of`` is the clock time of the
# run (its store key), days newer on a weekend or a holiday (#3024); ``generated_at`` is the fallback for a payload that
# only knows when it was built. Relatedness's and Value Chain's ``as_of`` is a run time too; their ``data_as_of`` is the
# newest filing they read (#3033).
ASOF_KEYS = ("data_as_of", "data_asof", "prices_through", "as_of", "asof", "generated_at")

# One spelling of the payload's JSON form, used for the payload file and for ``data`` inside the envelope. Equal
# options are what makes the two hashes equal.
JSON_ARGS = {"ensure_ascii": False, "default": str, "separators": (",", ":")}


def envelope_path(html_path) -> Path:
    """The board's envelope file: next to its HTML, ``<stem>.v2.json.gz``."""
    p = Path(html_path)
    return p.with_name(p.stem + ENVELOPE_SUFFIX)


def board_of(html_path) -> str:
    """The board key for an artifact path: its registered module key, else the file stem without ``_latest``."""
    stem = Path(html_path).stem
    if stem in _BY_STEM:
        return _BY_STEM[stem]
    return stem[: -len("_latest")] if stem.endswith("_latest") else stem


def data_asof(payload) -> str | None:
    """The payload's own as-of value by ``ASOF_KEYS``, as a string; ``None`` when it carries none."""
    if not isinstance(payload, dict):
        return None
    for key in ASOF_KEYS:
        value = payload.get(key)
        if value not in (None, ""):
            return value if isinstance(value, str) else str(value)
    return None


def build(board: str, payload, *, run_id: str, renderer: str = GENERIC, private: bool = False,
          layout=None, built_at: str | None = None, asof: str | None = None) -> dict:
    """The envelope dict for one board's payload, keys in contract order.

    ``asof`` overrides the key probe for a board whose payload hides its date deeper (none today).
    """
    if renderer not in RENDERERS:
        raise ValueError(f"renderer must be one of {RENDERERS}: {renderer!r}")
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "board": board,
        "run_id": run_id,
        "data_asof": (str(asof) if not isinstance(asof, str) else asof) if asof is not None
                     else data_asof(payload),
        "built_at": built_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "private": bool(private),
        "renderer": renderer,
        "layout": layout,
        "data": payload,
    }


def data_bytes(envelope: dict) -> bytes:
    """``envelope["data"]`` as the payload file stores it, for the hash that ties the two files together."""
    return json.dumps(envelope["data"], **JSON_ARGS).encode("utf-8")
