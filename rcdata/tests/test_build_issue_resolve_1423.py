"""#1423 G-13: issues written through ``RunContext.issue`` close when a later finished run tried the key again.

Before this, ``issue`` only added rows, so a dataset that reports through it never resolved one
(``uw/spot_expiry_strike``: 338 open on 21 Nov 2026) and its counter only grew."""
from __future__ import annotations

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base

DS = "test/issue_resolve"


def _open() -> list[tuple[str, str]]:
    return sorted((r["kind"], r["key"]) for r in ops.rows("build_issues") if r["resolved_on"] is None)


def _ctx(run_id: str) -> base.RunContext:
    return base.RunContext(run_id=run_id, dataset=DS)


def test_a_tried_key_not_reported_again_is_resolved():
    first = _ctx("r1")
    first.tried("2026-11-20")
    first.issue("fetch_failed", "2026-11-20", "timeout")
    first.resolve_issues()
    assert _open() == [("fetch_failed", "2026-11-20")]

    second = _ctx("r2")
    second.tried("2026-11-20")
    assert second.resolve_issues() == (0, 1)
    assert _open() == []


def test_a_key_the_run_did_not_try_stays_open():
    first = _ctx("r1")
    first.issue("truncated", "2026-11-19", "page ceiling")
    second = _ctx("r2")
    second.tried("2026-11-20")
    second.resolve_issues()
    assert _open() == [("truncated", "2026-11-19")]


def test_a_key_reported_again_stays_open_as_one_problem():
    for run in ("r1", "r2"):
        ctx = _ctx(run)
        ctx.tried("EUR")
        ctx.issue("no_rows", "EUR", "empty")
        ctx.resolve_issues()
    assert _open() == [("no_rows", "EUR"), ("no_rows", "EUR")]     # one row per run, as before; none resolved


def test_a_row_key_under_a_tried_session_is_resolved_with_it():
    first = _ctx("r1")
    first.issue("wrong_session", "2026-11-20 2026-12-19 100", "row stamped 2026-11-19")
    second = _ctx("r2")
    second.tried("2026-11-20")
    second.resolve_issues()
    assert _open() == []


def test_a_run_that_tried_nothing_closes_nothing():
    _ctx("r1").issue("fetch_failed", "EUR", "x")
    assert _ctx("r2").resolve_issues() == (0, 0)
    assert _open() == [("fetch_failed", "EUR")]


def test_only_a_finished_run_resolves(monkeypatch):
    calls = []
    monkeypatch.setattr(base.RunContext, "resolve_issues", lambda self: calls.append(self.run_id) or (0, 0))
    monkeypatch.setattr(base, "measure", type("M", (), {"finish": staticmethod(lambda *a, **k: None)}))
    for status, run in (("failed", "f"), ("skipped", "s"), ("ok", "o")):
        ops.start_run(run, DS, "cli", {})
        base._finish(_ctx(run), {}, {"result": "skipped" if status != "ok" else "unchanged"}, status, None)
    assert calls == ["o"]
