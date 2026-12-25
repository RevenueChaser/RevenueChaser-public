"""What the Chart Setups board writes for v2 (#68): a list a setup, the head part with each rule's words, and the signpost."""
from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.core import earnings_dates, universe, v2_envelope, v2_parts
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_chart_setups import build, pipeline, setups, v2_layout
from revenuechaser.module_chart_setups.tests.test_pipeline import PIVOT, QUIET, _bars, _scan, market  # noqa: F401 - fixture
from revenuechaser.rcdata.tests import prices_store
from revenuechaser.v2 import validate

SCHEMA = Path(__file__).resolve().parents[2] / "v2" / "schemas" / "module_chart_setups.schema.json"


def _read(path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def _written() -> tuple[dict, dict]:
    html = runners.CHART_SETUPS_LATEST
    return _read(v2_envelope.envelope_path(html)), _read(v2_parts.part_path(html, v2_layout.HEAD_PART))["data"]


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(runners, "CHART_SETUPS_LATEST", tmp_path / "chart_setups_latest.html")
    monkeypatch.setattr(earnings_dates, "calendar_next_dates", lambda *a: {"GOOD": date(2027, 2, 3)})
    monkeypatch.setattr(earnings_dates, "stored_next_dates", lambda *a: {})


@pytest.fixture
def scanned(board, market, monkeypatch):  # noqa: F811
    prices_store.put_bars(_bars("SPY", QUIET) + _bars("GOOD", PIVOT) + _bars("HALT", QUIET) + _bars("CALM", QUIET))
    payload = _scan()
    monkeypatch.setattr(pipeline, "run_scan", lambda: payload)
    runners.run_chart_setups()
    return payload


def test_the_envelope_holds_a_list_a_setup_with_the_filter_fields(scanned):
    envelope, _ = _written()
    assert validate.errors(envelope, json.loads(SCHEMA.read_text(encoding="utf-8"))) == []
    assert envelope["data_asof"] == "2026-12-23" and envelope["renderer"] == v2_envelope.GENERIC
    assert sorted(envelope["data"]) == sorted(v2_layout.SHOWN) and envelope["data"]["squeeze"] == []
    (row,) = envelope["data"]["episodic_pivot"]
    assert (row["ticker"], row["price"], row["gap"], row["r1"]) == ("GOOD", 120.0, 0.11, 0.2)
    assert row["earnings_date"] == earnings_dates.epoch(date(2027, 2, 3)) and row["theme_ids"] == [] and row["gics"]


def test_every_column_of_the_layout_is_a_field_of_the_row(scanned):
    envelope, _ = _written()
    (row,) = envelope["data"]["episodic_pivot"]
    for panel in envelope["layout"]["panels"]:
        assert {key for c in panel["body"]["columns"] for key in (c["key"], c.get("detailKey", "name"))} <= set(row)


def test_the_head_says_each_rule_with_its_own_numbers_and_claims_no_return(scanned):
    _, head = _written()
    assert list(head["setups"]) == ["episodic_pivot", "squeeze", "ema200_touch"]
    assert all("at least $100M a day" in s["rule"] for s in head["setups"].values()), "one floor for every list"
    assert "opens at least 10% above" in head["setups"]["episodic_pivot"]["rule"]
    assert "at least 3 times" in head["setups"]["episodic_pivot"]["rule"]
    assert (head["checked"], head["universe_total"], head["missing"]) == (3, 3, 0)
    assert "stale" not in head and head["filters"]["earnings_mode"] == "filter"
    words = json.dumps([head["setups"], v2_layout.layout()]).lower()
    assert not [w for w in ("hit rate", "on average", "returned", "outperform", "win rate", "works") if w in words]


def test_the_words_of_a_rule_follow_the_rule(monkeypatch):
    monkeypatch.setitem(setups.SETUPS, "episodic_pivot", ({"kind": "gap", "percent": 5},))
    assert v2_layout.rule("episodic_pivot") == "Listed when the stock opens at least 5% above the last close."


def test_a_scan_without_data_writes_its_reason_and_ends_the_job_with_it(board, monkeypatch):
    monkeypatch.setattr(universe, "universe_with_stats", lambda *a, **k: ([], {}))
    with pytest.raises(runners.JobMessage, match="No stored list of companies"):
        runners.run_chart_setups()
    envelope, head = _written()
    assert envelope["data"] == {"episodic_pivot": [], "squeeze": [], "ema200_touch": []} and head["no_data"] and head["no_data_message"]


def test_a_scan_without_data_never_replaces_a_stored_day(scanned, monkeypatch):
    before = _written()
    monkeypatch.setattr(pipeline, "run_scan", lambda: {**scanned, "no_data": True, "no_data_message": "No prices."})
    with pytest.raises(runners.JobMessage, match="No prices. The last list stays."):
        runners.run_chart_setups()
    assert _written() == before


def test_a_day_with_many_missing_prices_is_written_and_the_job_says_so(scanned, monkeypatch):
    monkeypatch.setattr(pipeline, "run_scan", lambda: {**scanned, "prices_outage": True, "stale": ["HALT"]})
    with pytest.raises(runners.JobMessage, match="the list is short"):
        runners.run_chart_setups()
    envelope, head = _written()
    assert head["prices_outage"] and head["missing"] == 1 and len(envelope["data"]["episodic_pivot"]) == 1


def test_the_v1_page_is_a_signpost_without_data(scanned):
    html = runners.CHART_SETUPS_LATEST.read_text(encoding="utf-8")
    assert build.PLACEHOLDER_SENTENCE in html and "GOOD" not in html and "<script" not in html


def test_a_second_press_names_the_job_already_queued(monkeypatch):
    for name, value in (("_ensure_long_worker", lambda: None), ("_JOBS", {}), ("_SEQ", {})):
        monkeypatch.setattr(jobs, name, value)
    client = panel_test_client(dashboard.app)
    first, second = client.post("/run/module_chart_setups"), client.post("/run/module_chart_setups")
    assert (first.status_code, second.status_code) == (202, 409)
    assert first.get_json()["job_id"] == second.get_json()["job_id"]


def test_a_press_in_v2_stands_back_while_something_else_runs(monkeypatch):
    monkeypatch.setattr(jobs, "idle", lambda: (False, ["prices build"]))
    answer = panel_test_client(dashboard.app).post("/run/module_chart_setups", headers={"X-RC-Panel": "v2"})
    assert answer.status_code == 409 and "Press Refresh again" in answer.get_json()["error"]
