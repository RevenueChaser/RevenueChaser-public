"""The Turnaround tab of the Fundamentals board (#67): the page and its payload file. Offline."""
from __future__ import annotations

from revenuechaser.module_fundamentals import report

SEL = {"ticker": "AAA", "market_cap": 1e9, "sector": "Energy", "commodity": True, "fcf_turn": True,
       "margin_up3": True, "ro40_up10": False, "signals": 2, "ebit_margin_fy0": -0.1, "ro40_change": 12.0, "fy0": 2025}
POOL = {**SEL, "ticker": "BBB", "reasons": ["event", "ebit_floor"]}


def _payload(**kw):
    return {"no_data": False, "selection_version": "14", "candidates": [], "universe_total": 0, **kw}


def test_the_tab_counts_the_selected_names_and_the_payload_carries_both_lists():
    html, data = report.render_fundamental_board(_payload(turnaround=[SEL], turnaround_pool=[POOL]))
    assert 'id="tab-turn"' in html and 'Turnaround <span class="cnt">1</span>' in html
    assert data == {"rows": [], "turnaround": [SEL], "turnaround_pool": [POOL]}


def test_a_payload_from_before_the_mode_renders_an_empty_tab_and_no_payload_file():
    html, data = report.render_fundamental_board(_payload())
    assert 'Turnaround <span class="cnt">0</span>' in html and data is None
