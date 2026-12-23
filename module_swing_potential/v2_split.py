"""What the Swing board writes for v2 beside v1's page: the head part, and the envelope's default view with its gate
rules in parts (claude-coordinator ``repos/revenuechaser/board_swing_potential/plans/2026-12-10_2156_claude-b_v2-swing-
potential-board-plan.md``, steps 1 and 2b). The payload file v1 reads is not touched: only the envelope is split.
"""
from __future__ import annotations

import html as _html

from revenuechaser.core import funnel as funnel_mod
from revenuechaser.core import price_hygiene
from revenuechaser.core import universe as _universe
from revenuechaser.core.reporting_common import filters_meta
from revenuechaser.module_swing_potential import head as swing_head
from revenuechaser.module_swing_potential import report

#: The stem of the parts that hold the rows' gate rules: ``swing-gates-000``, ``swing-gates-001``, …
GATES_PART = "swing-gates"
#: Rows a part. 150 rows were at most 28.4 kB gzip on 10 Dec 2026; a part's warn line is 50 kB (``core/v2_envelope``).
ROWS_A_PART = 150
#: The payload's second list and the view's (:mod:`reclaim`). A payload of an older Fetch, or of a Fetch on bars that
#: were behind, has none.
RECLAIMS = "reclaims"


def head_part(payload: dict | None) -> dict:
    """``{"swing-head": ...}``: what v1's page shows outside the rows. The run payload without its rows, the regime as
    :mod:`head` resolves it (the Welcome tile reads that key), the filter meta, the scan line, the gate and price-flag
    texts, the methodology rows as plain text, and what v1's provenance line reads beside the payload."""
    payload = payload or {}
    run = report._run_settings(payload)
    head = {k: v for k, v in payload.items() if k not in ("candidates", RECLAIMS)}
    head.update(swing_head.part(payload)[swing_head.KEY])
    head["filters"] = filters_meta("swing", earnings_mode="filter", themes=report._theme_catalog())
    steps = funnel_mod.from_dict(payload.get("funnel_steps"))
    head["scan_line"] = funnel_mod.scan_line(steps, payload.get("data_as_of"))
    head["gate_spec"] = report._gate_spec(run)
    head["price_flags"] = price_hygiene.LABELS
    head["methodology"] = [dict(zip(("screener", "criteria", "scoring"), map(_html.unescape, row)))
                           for row in report.methodology(run)]
    if (spine := _universe.spine_provenance()) is not None:
        head["universe_spine"] = {**spine, "market_caps": _universe.has_market_caps()}
    return {swing_head.KEY: head}


def split(data: dict | None, reclaims: list[dict] | None = None) -> tuple[dict | None, dict]:
    """The envelope's default view of the K10 payload and its rule parts.

    In the view a row's gates keep ``passed`` and ``score``, and ``gates_part`` names the part with its rules:
    ``{"tickers": {TICKER: {gate: [rules]}}}``, fetched on the first click of a row in it. The rules were 63 % of the
    envelope's text (10 Dec 2026), which stood at 94 % of the 1.5 MB line.

    ``reclaims`` (the run payload's list, None when it has none) joins the view beside the rows, with the fields the
    page's rows get; its rules follow in the same parts, a name of both lists only once. No setup at all writes no
    envelope (``render_swing_board``), so no list either.
    """
    if data is None:
        return None, {}
    parts: dict[str, dict] = {}
    part_of: dict[str | None, str] = {}

    def seen(row: dict) -> dict:
        gates, ticker = row.get("gates") or {}, row.get("ticker")
        if ticker not in part_of:
            part_of[ticker] = key = f"{GATES_PART}-{len(part_of) // ROWS_A_PART:03d}"
            rules = {k: g.get("rules", []) for k, g in gates.items()}
            parts.setdefault(key, {"tickers": {}})["tickers"][ticker] = rules
        return {**row, "gates_part": part_of[ticker],
                "gates": {k: {n: v for n, v in g.items() if n != "rules"} for k, g in gates.items()}}

    view = {**data, "rows": [seen(row) for row in data["rows"]]}
    if reclaims is not None:
        view[RECLAIMS] = [seen(row) for row in report.filter_rows(reclaims)]
    return view, parts
