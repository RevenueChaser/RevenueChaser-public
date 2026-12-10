"""The Fundamentals v2 parts and default view (claude-coordinator plan
``repos/revenuechaser/board_fundamentals/plans/2026-12-09_2351_claude-b_v2-fundamentals-board-plan.md``, steps 1 and 2b).

``fund-head`` carries the run payload's keys the v1 page reads outside the rows plus the filter meta; the envelope's
``data`` leaves each row's ``countries`` to the ``fund-countries`` part, while the v1 payload file keeps them.
"""
from __future__ import annotations

import copy

from revenuechaser.app import runners
from revenuechaser.core import reporting_common, v2_envelope
from revenuechaser.module_fundamentals import pipeline, report

GEO = [{"country": "United States", "share": 0.7}, {"country": "China", "share": 0.3}]
DATA = {
    "rows": [{"ticker": "AAA", "ro40": 45.0, "countries": GEO}, {"ticker": "BBB", "ro40": 41.0}],
    "turnaround": [{"ticker": "CCC", "countries": GEO}],
    "turnaround_pool": [],
}
PAYLOAD = {
    "candidates": [{"ticker": "AAA"}], "turnaround": [{"ticker": "CCC"}], "turnaround_pool": [],
    "summary": {"top_n": 1}, "funnel_steps": [{"label": "Universe", "count": 9}], "data_as_of": "2026-12-08",
}


def test_the_view_leaves_countries_out_and_the_part_holds_them():
    before = copy.deepcopy(DATA)
    view, detail = report.v2_split(DATA)
    assert DATA == before, "the payload file's rows are never changed"
    assert view["rows"] == [{"ticker": "AAA", "ro40": 45.0}, {"ticker": "BBB", "ro40": 41.0}]
    assert view["turnaround"] == [{"ticker": "CCC"}]
    assert view["turnaround_pool"] == []
    assert detail == {"fund-countries": {"tickers": {"AAA": GEO, "CCC": GEO}}}


def test_no_payload_gives_no_view_and_no_part():
    assert report.v2_split(None) == (None, {})


def test_the_head_is_the_run_payload_without_its_row_lists_plus_the_filter_meta(monkeypatch):
    monkeypatch.setattr(report, "_theme_catalog", lambda: {"ai": "AI"})
    head = report.v2_head_part(PAYLOAD)["fund-head"]
    assert not {"candidates", "turnaround", "turnaround_pool"} & set(head)
    assert head["summary"] == {"top_n": 1}
    assert head["funnel_steps"] == PAYLOAD["funnel_steps"]
    assert head["data_as_of"] == "2026-12-08"
    assert head["filters"]["board"] == "fundamentals"
    assert head["filters"]["themes"] == {"ai": "AI"}


def test_fundamentals_is_a_default_view_board():
    assert "module_fundamentals" in v2_envelope.DEFAULT_VIEW_BOARDS


def test_the_runner_writes_the_payload_whole_and_the_envelope_as_the_view(monkeypatch):
    seen = {}
    monkeypatch.setattr(pipeline, "run_scan", lambda *a, **k: PAYLOAD)
    monkeypatch.setattr(pipeline, "save_payload", lambda *a, **k: None)
    monkeypatch.setattr(report, "render_fundamental_board", lambda payload: ("<html/>", DATA))
    monkeypatch.setattr(report, "_theme_catalog", lambda: {})
    monkeypatch.setattr(runners, "_end_empty_fetch", lambda *a, **k: None)
    monkeypatch.setattr(reporting_common, "write_board",
                        lambda path, html, payload, **kw: seen.update(payload=payload, **kw))
    runners.run_fundamentals(None, no_fetch=True)
    assert seen["payload"] is DATA
    assert seen["envelope_data"]["rows"][0] == {"ticker": "AAA", "ro40": 45.0}
    assert seen["extras"]["fund-countries"] == {"tickers": {"AAA": GEO, "CCC": GEO}}
    assert "summary" in seen["extras"]["fund-head"]
    assert "fund-top" in seen["extras"]
