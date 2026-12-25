"""Build and write the v2 Lifecycle board (#65) from the store, with no provider call and nothing frozen.

The v2 door and the Android app draw the board from the envelope and its head part; the HTML only says where to open it,
as VIX's does. A scan without data writes the board with its reason, but never over a list that is already there.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

from revenuechaser.app import runners
from revenuechaser.core import earnings_dates, funnel, reporting_common, universe, v2_envelope
from revenuechaser.module_lifecycle import config, pipeline, v2_layout

PLACEHOLDER_SENTENCE = "Lifecycle is a v2 board: open it on the v2 door."

#: Both stand on every client; no hit rate or past return does (plan section 3).
NOTICE = "A screen, not a tested buy signal."
UNPROVEN = (
    "Not measured yet: whether Aligned names later do better than Desert names, with companies that left the exchange counted.",
    "The list holds only companies still listed. Those that fell this far and went bankrupt are missing, so it makes such falls look "
    "safer than they are.",
    "The turn-to-profit measurement (#1840) has no result yet. It asks one thing only: whether a company's turn to profit says "
    "anything about its stock. It does not test this list.",
    "A spin-off is flagged only where the store has it. An older one can be missing, and then the fall looks deeper than it was.",
    "A depositary receipt (ADR) is not listed: its market cap cannot be computed yet.",
)


def placeholder_html() -> str:
    """The page the v1 dashboard serves: a signpost to the v2 door, with no data in it."""
    return (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{v2_layout.TITLE}</title>\n</head>\n'
            f"<body>\n<p>{PLACEHOLDER_SENTENCE}</p>\n</body>\n</html>\n")


def _short(value):
    """Six digits of a figure: a cent on a $1,000 share, and a third of the envelope's text less."""
    return float(f"{value:.6g}") if isinstance(value, float) else value


def view_rows(rows: list[dict]) -> list[dict]:
    """The rows with what the shared filter bar reads (``gics``, ``theme_ids``, ``earnings_date``); the scan's stay as they are."""
    tickers = [r["ticker"] for r in rows]
    fields = universe.filter_fields(tickers) if rows else {}
    dates = {**earnings_dates.calendar_next_dates(), **earnings_dates.stored_next_dates()} if rows else {}
    out = []
    for r in rows:
        f = fields[r["ticker"]]          # every name asked for has an entry, on the spine or not
        day = dates.get(r["ticker"])
        out.append({**{k: _short(v) for k, v in r.items()}, "gics": f["gics"], "theme_ids": f["theme_ids"],
                    "earnings_date": earnings_dates.epoch(day) if day else None})
    return out


def head_part(payload: dict) -> dict:
    """``{"lifecycle-head": ...}``: what the screen shows outside the rows."""
    steps = funnel.from_dict(payload["funnel_steps"])
    head = {k: v for k, v in payload.items() if k != "rows"}
    head.update(
        notice=NOTICE, unproven=list(UNPROVEN), groups=v2_layout.GROUPS,
        universe_total=steps[0]["count"] if steps else None,
        scan_line=funnel.scan_line(steps, payload["data_as_of"]),
        filters=reporting_common.filters_meta("lifecycle", earnings_mode="filter", themes=_themes(),
                                              floor_mc=config.MIN_MARKET_CAP))
    if (spine := universe.spine_provenance()) is not None:
        head["universe_spine"] = {**spine, "market_caps": universe.has_market_caps()}
    return {v2_layout.HEAD_PART: head}


def _themes() -> dict:
    try:
        return universe.theme_catalog()
    except Exception:  # noqa: BLE001 - a missing catalog leaves the Theme filter empty, never the board
        return {}


def _lists_names() -> bool:
    """Whether the board on disk has rows."""
    try:
        return bool(json.loads(gzip.decompress(v2_envelope.envelope_path(runners.LIFECYCLE_LATEST).read_bytes()))["data"]["rows"])
    except (OSError, ValueError, KeyError, TypeError):    # no board yet, or one nobody can read
        return False


def run() -> tuple[Path, dict]:
    """Scan, write the board, and return ``(the page's path, the scan's payload)``.

    A scan without data does not replace a stored list: a price read that fails while the nightly build swaps the file reads
    as "no prices" (``ledger.d01_last_bars``). The payload's message then says that the list stayed.
    """
    payload = pipeline.run_scan()
    if payload["no_data"] and _lists_names():
        return runners.LIFECYCLE_LATEST, {**payload, "no_data_message": f"{payload['no_data_message']} The last list stays."}
    path = reporting_common.write_board(
        runners.LIFECYCLE_LATEST, placeholder_html(), {"rows": view_rows(payload["rows"])}, board="module_lifecycle",
        layout=v2_layout.layout(), asof=payload["data_as_of"], extras=head_part(payload))
    return path, payload
