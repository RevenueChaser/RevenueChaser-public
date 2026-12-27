"""The Fundamentals v2 parts and default view (claude-coordinator plan
``repos/revenuechaser/board_fundamentals/plans/2026-12-09_2351_claude-b_v2-fundamentals-board-plan.md``, steps 1 and 2b).

``fund-head`` carries the run payload's keys the v1 page reads outside the rows plus the filter meta; the envelope's
``data`` leaves each row's ``countries`` to the ``fund-countries`` part, while the v1 payload file keeps them.
"""
from __future__ import annotations

import copy

from revenuechaser.app import runners
from revenuechaser.core import funnel, reporting_common, v2_envelope
from revenuechaser.module_fundamentals import config, pipeline, report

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
    assert head["scorer_version"] == config.SELECTION_VERSION


def test_the_head_carries_what_v1_writes_its_provenance_line_from(monkeypatch):
    monkeypatch.setattr(report, "_theme_catalog", lambda: {})
    spine = {"built_at": "2026-12-23 04:10 UTC", "source_as_of": "2026-12-22"}
    monkeypatch.setattr(report._universe, "spine_provenance", lambda: spine)
    monkeypatch.setattr(report._universe, "has_market_caps", lambda: True)
    assert report.v2_head_part(PAYLOAD)["fund-head"]["universe_spine"] == {**spine, "market_caps": True}
    monkeypatch.setattr(report._universe, "spine_provenance", lambda: None)
    assert "universe_spine" not in report.v2_head_part(PAYLOAD)["fund-head"]      # the old store


def test_the_head_carries_the_scan_line_from_the_stored_day_and_funnel(monkeypatch):
    """NorthStar N3 (#1834): every figure is the stored funnel's own; a run without a funnel has no line."""
    monkeypatch.setattr(report, "_theme_catalog", lambda: {})
    step = funnel.step
    payload = {**PAYLOAD, "data_as_of": "2025-12-04", "funnel_steps": [
        step("universe", "Universe", 5120, "start"),
        step("sector_excluded", "Financial Services / Real Estate", 4000, "drop", by_design=True),
        step("edgar_fetch_failed", "EDGAR read failed", 20, "drop", by_design=False),
        step("shown", "Shown", 1100, "result")]}
    assert report.v2_head_part(payload)["fund-head"]["scan_line"] == (
        "Data: close of 4 Dec 2025 · 1,100 shown of 5,120 scanned · 20 left out for a data gap")
    assert report.v2_head_part({**payload, "funnel_steps": None})["fund-head"]["scan_line"] == ""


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


# ── step 2: the layout (avo D1: a table, detail on a row click) ──

def test_the_layout_names_three_tables_that_read_the_data_lists_and_carry_no_rows():
    from revenuechaser.module_fundamentals import v2_layout
    lay = v2_layout.layout()
    assert lay["layout_version"] == 1 and lay["head"] == "fund-head"
    tables = {p["id"]: p["body"] for p in lay["panels"]}
    assert set(tables) == {"quality-growth", "turnaround", "long-term"}
    assert tables["quality-growth"]["rowsFrom"] == "rows" and tables["turnaround"]["rowsFrom"] == "turnaround"
    assert all(body["kind"] == "table" and body["rows"] == [] for body in tables.values())
    assert tables["quality-growth"]["detail"] == {"part": "fund-countries"}
    assert [c["key"] for c in tables["quality-growth"]["columns"]] == [
        "ticker", "period", "rev_growth_ttm", "fcf_margin", "price", "market_cap", "roic", "ro40",
        "quality_score", "momentum_score"]
    assert len(tables["turnaround"]["columns"]) == 10
    assert tables["long-term"]["rowsFrom"] == "long_term" and tables["long-term"]["columns"][0]["key"] == "ticker"
    assert all(p["description"] and p["honestScope"] for p in lay["panels"])


def test_the_runner_puts_the_layout_in_the_envelope(monkeypatch):
    seen = {}
    monkeypatch.setattr(pipeline, "run_scan", lambda *a, **k: PAYLOAD)
    monkeypatch.setattr(pipeline, "save_payload", lambda *a, **k: None)
    monkeypatch.setattr(report, "render_fundamental_board", lambda payload: ("<html/>", DATA))
    monkeypatch.setattr(report, "_theme_catalog", lambda: {})
    monkeypatch.setattr(runners, "_end_empty_fetch", lambda *a, **k: None)
    monkeypatch.setattr(reporting_common, "write_board", lambda path, html, payload, **kw: seen.update(kw))
    runners.run_fundamentals(None, no_fetch=True)
    assert seen["layout"]["title"] == "Fundamentals"
