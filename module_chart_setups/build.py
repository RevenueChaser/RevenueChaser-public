"""Build and write the v2 Chart Setups board (#68) from the store, with no provider call.

The v2 door draws the board from the envelope and its head part; the HTML only says where to open it, as Lifecycle's
does. A scan without data writes the board with its reason, but never over a day that is already there.
"""
from __future__ import annotations

import gzip
import json
from itertools import islice
from pathlib import Path

from revenuechaser.app import runners
from revenuechaser.core import reporting_common, universe, v2_envelope
from revenuechaser.module_chart_setups import pipeline, v2_layout
from revenuechaser.module_lifecycle.build import view_rows

PLACEHOLDER_SENTENCE = "Chart Setups is a v2 board: open it on the v2 door."


def placeholder_html() -> str:
    """The page the v1 dashboard serves: a signpost to the v2 door, with no data in it."""
    return (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{v2_layout.TITLE}</title>\n</head>\n'
            f"<body>\n<p>{PLACEHOLDER_SENTENCE}</p>\n</body>\n</html>\n")


def head_part(payload: dict) -> dict:
    """``{"chart-setups-head": ...}``: what the screen shows outside the rows."""
    head = {k: v for k, v in payload.items() if k not in ("setups", "stale")}
    head.update(
        universe_total=payload["checked"], missing=len(payload["stale"]),
        setups={key: {**about, "rule": v2_layout.rule(key)} for key, about in v2_layout.SHOWN.items()},
        filters=reporting_common.filters_meta("chart_setups", earnings_mode="filter", themes=universe.theme_catalog()))
    if (spine := universe.spine_provenance()) is not None:
        head["universe_spine"] = {**spine, "market_caps": universe.has_market_caps()}
    return {v2_layout.HEAD_PART: head}


def _holds_a_day() -> bool:
    """Whether the board on disk is of a session; one without a match that day counts."""
    try:
        return bool(json.loads(gzip.decompress(v2_envelope.envelope_path(runners.CHART_SETUPS_LATEST).read_bytes()))["data_asof"])
    except (OSError, ValueError, KeyError, TypeError):    # no board yet, or one nobody can read
        return False


def run() -> tuple[Path, dict]:
    """Scan, write the board, and return ``(the page's path, the scan's payload)``."""
    payload = pipeline.run_scan()
    if payload["no_data"] and _holds_a_day():
        return runners.CHART_SETUPS_LATEST, {**payload, "no_data_message": f"{payload['no_data_message']} The last list stays."}
    found = payload["setups"]
    rows = iter(view_rows([r for key in found for r in found[key]]))        # one call: each reads the whole spine
    path = reporting_common.write_board(
        runners.CHART_SETUPS_LATEST, placeholder_html(), {key: list(islice(rows, len(found[key]))) for key in found},
        board="module_chart_setups", layout=v2_layout.layout(), asof=payload["data_as_of"], extras=head_part(payload))
    return path, payload
