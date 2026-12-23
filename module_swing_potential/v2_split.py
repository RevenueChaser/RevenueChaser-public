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


def head_part(payload: dict | None) -> dict:
    """``{"swing-head": ...}``: what v1's page shows outside the rows. The run payload without its rows, the regime as
    :mod:`head` resolves it (the Welcome tile reads that key), the filter meta, the scan line, the gate and price-flag
    texts, the methodology rows as plain text, and what v1's provenance line reads beside the payload."""
    payload = payload or {}
    run = report._run_settings(payload)
    head = {k: v for k, v in payload.items() if k != "candidates"}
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


def split(data: dict | None) -> tuple[dict | None, dict]:
    """The envelope's default view of the K10 payload and its rule parts.

    In the view a row's gates keep ``passed`` and ``score``, and ``gates_part`` names the part with its rules:
    ``{"tickers": {TICKER: {gate: [rules]}}}``, fetched on the first click of a row in it. The rules were 63 % of the
    envelope's text (10 Dec 2026), which stood at 94 % of the 1.5 MB line.
    """
    if data is None:
        return None, {}
    rows, parts = [], {}
    for i, row in enumerate(data["rows"]):
        key = f"{GATES_PART}-{i // ROWS_A_PART:03d}"
        gates = row.get("gates") or {}
        rules = {k: g.get("rules", []) for k, g in gates.items()}
        parts.setdefault(key, {"tickers": {}})["tickers"][row.get("ticker")] = rules
        rows.append({**row, "gates_part": key,
                     "gates": {k: {n: v for n, v in g.items() if n != "rules"} for k, g in gates.items()}})
    return {**data, "rows": rows}, parts
