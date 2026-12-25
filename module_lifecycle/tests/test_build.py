"""What the Lifecycle board writes for v2 (#65): the rows, the head part with its warning, the layout, and the signpost."""
from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.core import earnings_dates, universe, v2_envelope, v2_parts
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_lifecycle import build, engine, freeze, pipeline, v2_layout
from revenuechaser.module_lifecycle.tests.test_pipeline import _scan, market  # noqa: F401 - fixture
from revenuechaser.v2 import validate

SCHEMA = Path(__file__).resolve().parents[2] / "v2" / "schemas" / "module_lifecycle.schema.json"


def _read(path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def _written() -> tuple[dict, dict]:
    html = runners.LIFECYCLE_LATEST
    return _read(v2_envelope.envelope_path(html)), _read(v2_parts.part_path(html, v2_layout.HEAD_PART))["data"]


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(runners, "LIFECYCLE_LATEST", tmp_path / "lifecycle_latest.html")
    monkeypatch.setattr(earnings_dates, "calendar_next_dates", lambda *a: {"GOOD": date(2027, 2, 3)})
    monkeypatch.setattr(earnings_dates, "stored_next_dates", lambda *a: {})


@pytest.fixture
def scanned(board, market, monkeypatch):  # noqa: F811
    payload = _scan()
    monkeypatch.setattr(pipeline, "run_scan", lambda: payload)
    runners.run_lifecycle()
    return payload


def test_the_envelope_holds_every_row_with_the_filter_fields(scanned):
    envelope, _ = _written()
    assert validate.errors(envelope, json.loads(SCHEMA.read_text(encoding="utf-8"))) == []
    assert envelope["data_asof"] == "2026-12-23" and envelope["renderer"] == v2_envelope.GENERIC
    (row,) = envelope["data"]["rows"]
    assert (row["ticker"], row["column"], row["x_trough"]) == ("GOOD", "aligned", 1.75)
    assert row["earnings_date"] == earnings_dates.epoch(date(2027, 2, 3)) and row["gics"] and row["theme_ids"] == []
    assert "gics" not in scanned["rows"][0], "the scan's own rows are not changed"


def test_every_column_of_the_layout_is_a_field_of_the_row(scanned):
    envelope, _ = _written()
    (row,) = envelope["data"]["rows"]
    panels = envelope["layout"]["panels"]
    for column in panels[0]["body"]["columns"]:
        assert {column["key"], column.get("detailKey", "name")} <= set(row), column
    assert [p["body"]["rowsFrom"] for p in panels] == ["rows", *engine.COLUMNS]


def test_the_head_says_what_is_not_proven_and_claims_no_return(scanned):
    _, head = _written()
    assert head["notice"] == "A screen, not a tested buy signal."
    said = " ".join(head["unproven"])
    assert "not measured yet" in said.lower() and "only companies still listed" in said
    assert "#1840) has no result yet" in said and "spin-off is flagged only where" in said
    assert "rows" not in head and head["counts"] == {"aligned": 1, "turning": 0, "desert": 0}
    assert head["universe_total"] == 11 and head["scan_line"].endswith("1 shown of 11 scanned · 4 left out for a data gap")
    assert head["filters"]["earnings_mode"] == "filter"
    words = json.dumps([head[k] for k in ("notice", "unproven", "groups")] + [v2_layout.layout()]).lower()
    assert not [w for w in ("hit rate", "on average", "returned", "outperform", "win rate") if w in words]


def test_a_press_hands_the_scan_to_the_freeze_after_the_board_is_written(board, market, monkeypatch):  # noqa: F811
    payload, seen = _scan(), []
    monkeypatch.setattr(pipeline, "run_scan", lambda: payload)
    monkeypatch.setattr(freeze, "freeze_payload", lambda p, **kw: seen.append((p, kw["run_id"], runners.LIFECYCLE_LATEST.exists())))
    runners.run_lifecycle()
    ((got, run_id, written),) = seen
    assert got is payload and run_id and written


def test_a_scan_without_data_writes_its_reason_and_ends_the_job_with_it(board, monkeypatch):
    monkeypatch.setattr(universe, "universe_with_stats", lambda *a, **k: ([], {}))
    with pytest.raises(runners.JobMessage):
        runners.run_lifecycle()
    envelope, head = _written()
    assert envelope["data"]["rows"] == [] and head["no_data"] and head["no_data_message"]


def test_a_scan_without_data_never_replaces_a_stored_list(scanned, monkeypatch):
    before = _written()
    monkeypatch.setattr(pipeline, "run_scan", lambda: {**scanned, "rows": [], "no_data": True, "no_data_message": "No prices."})
    with pytest.raises(runners.JobMessage, match="No prices. The last list stays."):
        runners.run_lifecycle()
    assert _written() == before


def test_a_day_with_many_missing_prices_is_written_and_the_job_says_so(scanned, monkeypatch):
    monkeypatch.setattr(pipeline, "run_scan", lambda: {**scanned, "prices_outage": True})
    with pytest.raises(runners.JobMessage, match="the list is short"):
        runners.run_lifecycle()
    envelope, head = _written()
    assert head["prices_outage"] and len(envelope["data"]["rows"]) == 1


def test_the_v1_page_is_a_signpost_without_data(scanned):
    html = runners.LIFECYCLE_LATEST.read_text(encoding="utf-8")
    assert build.PLACEHOLDER_SENTENCE in html and "GOOD" not in html and "<script" not in html


def test_a_second_press_names_the_job_already_queued(monkeypatch):
    for name, value in (("_ensure_long_worker", lambda: None), ("_JOBS", {}), ("_SEQ", {})):
        monkeypatch.setattr(jobs, name, value)
    client = panel_test_client(dashboard.app)
    first, second = client.post("/run/module_lifecycle"), client.post("/run/module_lifecycle")
    assert (first.status_code, second.status_code) == (202, 409)
    assert first.get_json()["job_id"] == second.get_json()["job_id"]


def test_a_press_in_v2_stands_back_while_something_else_runs(monkeypatch):
    monkeypatch.setattr(jobs, "idle", lambda: (False, ["prices build"]))
    answer = panel_test_client(dashboard.app).post("/run/module_lifecycle", headers={"X-RC-Panel": "v2"})
    assert answer.status_code == 409 and "Press Refresh again" in answer.get_json()["error"]
