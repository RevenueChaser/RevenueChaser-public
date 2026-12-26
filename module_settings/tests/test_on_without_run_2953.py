"""A dataset that is switched on and does no work is named, with its reason (#2953). ``finnhub/recommendation`` was on from
12 to 25 December 2026: its first run had failed, it starts by hand, so every pass skipped it and no screen said so."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from revenuechaser.core import calendar, config
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_settings import newdata
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import due

REC, GLEIF = "finnhub/recommendation", "gleif/lei"
ON = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)           # a Saturday
NOW = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)           # Thursday 17 Dec, 22:00 New York: four sessions later


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "market_raw")
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    modes = {}
    monkeypatch.setattr(ops, "dataset_mode_get", modes.get)
    return modes


def _on(modes, name=REC, mode="full", at=ON):
    modes[name] = {"dataset": name, "mode": mode, "set_at": at.timestamp()}


def _names(now=NOW):
    return [d["name"] for d in newdata.on_without_run(now)]


def test_on_and_held_back_after_a_failed_first_run_is_named_with_the_first_day(store):
    ops.record_check(REC, "failed", checked_on="2026-12-09")
    _on(store)
    (one,) = newdata.on_without_run(NOW)
    assert (one["name"], one["since"], one["why"]) == (REC, "2026-12-12", due.BY_HAND_WHY)
    assert _names(datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)) == []      # three sessions are not more than three


def test_a_last_try_that_failed_says_why(store):
    ops.record_check(REC, "changed", checked_on="2026-12-01")
    ops.record_check(REC, "failed", checked_on="2026-12-16", note="fetch failed: HTTP 500")
    _on(store)
    assert newdata.on_without_run(NOW)[0]["why"] == "the last check failed: fetch failed: HTTP 500"


def test_a_due_check_that_raises_is_the_reason_and_hides_no_name(store, monkeypatch):
    _on(store)
    monkeypatch.setattr(due, "is_due", lambda *a: 1 / 0)
    assert newdata.on_without_run(NOW)[0]["why"] == "due check failed: ZeroDivisionError: division by zero"


def test_a_good_run_counts_a_partial_modes_stage_too(store):
    _on(store)
    ops.record_check(REC, "unchanged", checked_on="2026-12-15")
    assert _names() == []
    _on(store, GLEIF, "raw", datetime(2026, 11, 1, tzinfo=timezone.utc))
    assert _names() == [GLEIF]                                                  # weekly: 46 days
    ops.record_check(GLEIF, "skipped", checked_on="2026-12-10", note=due.STAGE_DONE["raw"][0])
    assert _names() == []


def test_what_waits_on_purpose_is_not_named(store, monkeypatch):
    assert _names() == []                                                       # nothing is on
    _on(store, mode="off")
    assert _names() == []
    _on(store)
    assert _names() == [REC]
    ops.schedule_pause(REC, by="test")
    assert _names() == []
    ops.schedule_resume(REC)
    ops.schedule_set(REC, "daily", "2027-01-05")
    assert _names() == []
    ops.schedule_set(REC, "daily", "2026-12-16")                                # a hold that just ended starts the count
    assert _names() == []
    ops.schedule_set(REC, "daily", None)
    monkeypatch.setitem(due.SOURCE_ENDS, REC, datetime(2026, 12, 1).date())
    assert _names() == []
    monkeypatch.delitem(due.SOURCE_ENDS, REC)
    monkeypatch.setattr(newdata._datasets()[REC], "attended", True, raising=False)
    assert _names() == []


def test_the_route_answers_the_list_and_a_dead_store_is_no_500(store, monkeypatch):
    from revenuechaser.app.dashboard import app
    client = panel_test_client(app)
    _on(store)
    assert [d["name"] for d in client.get("/api/build/on-without-run").get_json()["datasets"]] == [REC]
    monkeypatch.setattr(newdata, "on_without_run", lambda: 1 / 0)
    answer = client.get("/api/build/on-without-run")
    assert (answer.status_code, answer.get_json()) == (200, {"ok": False, "error": "ZeroDivisionError"})
