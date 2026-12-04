"""#1423 G-13: ``uw/spot_expiry_strike``'s issues close when a later finished run tried the session again.

``ctx.issue`` only adds rows, so before this none of this dataset's issues ever closed (338 open on 21 Nov 2026)."""
from __future__ import annotations

import pytest

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build import uw_spot_expiry_strike as uw


@pytest.fixture(autouse=True)
def fresh_runs(monkeypatch):
    """``uw._RUNS`` is module state: a UW test run earlier in the same worker can leave rows in it (seen on #1698's
    CI when the shards moved), so each test here starts from an empty book."""
    monkeypatch.setattr(uw, "_RUNS", {})


def _open() -> list[tuple[str, str]]:
    return sorted((r["kind"], r["key"]) for r in ops.rows("build_issues")
                  if r["dataset"] == uw.NAME and r["resolved_on"] is None)


def _run_with(run_id: str, tried=(), issues=()) -> tuple[int, int]:
    ctx = base.RunContext(run_id=run_id, dataset=uw.NAME)
    for session in tried:
        uw._run(ctx)[0].add(session)
    for kind, key in issues:
        uw._issue(ctx, kind, key, "x")
    return uw._resolve(ctx)


def test_a_tried_session_not_reported_again_is_resolved():
    _run_with("r1", ["2026-11-20"], [("fetch_failed", "2026-11-20")])
    assert _open() == [("fetch_failed", "2026-11-20")]
    assert _run_with("r2", ["2026-11-20"]) == (0, 1)
    assert _open() == []


def test_a_session_the_run_did_not_try_stays_open():
    _run_with("r1", ["2026-11-19"], [("truncated", "2026-11-19")])
    _run_with("r2", ["2026-11-20"])
    assert _open() == [("truncated", "2026-11-19")]


def test_a_session_reported_again_stays_open():
    _run_with("r1", ["2026-11-19"], [("truncated", "2026-11-19")])
    _run_with("r2", ["2026-11-19"], [("truncated", "2026-11-19")])
    assert [k for k, _ in _open()] == ["truncated", "truncated"]      # one row a run, as before; none resolved


def test_a_row_key_under_a_tried_session_is_resolved_with_it():
    _run_with("r1", [], [("wrong_session", "2026-11-20 2026-12-19 6000")])
    _run_with("r2", ["2026-11-20"])
    assert _open() == []


def test_a_run_that_tried_nothing_closes_nothing_and_outside_calendar_is_left_alone():
    _run_with("r1", [], [("fetch_failed", "2026-11-20"), ("outside_calendar", uw.NAME)])
    assert _run_with("r2", []) == (0, 0)
    _run_with("r3", ["2026-11-20"])
    assert _open() == [("outside_calendar", uw.NAME)]
    assert uw._RUNS == {}                                              # no run left behind
