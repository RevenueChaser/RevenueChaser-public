"""B28: a run's own check row (#2183), and the hourly build pass leaving the night chain's kinds to their timers
(#2267 NC2-F2, NC1-M2)."""
from __future__ import annotations

from types import SimpleNamespace

from revenuechaser.core import automations
from revenuechaser.rcdata.build import base, due


def test_the_hourly_build_pass_leaves_the_night_chain_kinds_to_their_timers(monkeypatch):
    monkeypatch.setattr(due.base, "held_by_switch", lambda name: None)
    monkeypatch.setattr(due.ops, "dataset_mode", lambda name, kind: "off")
    monkeypatch.setattr(due.ops, "latest_check", lambda name: None)
    datasets = {"x/fund": SimpleNamespace(name="x/fund", kind="fundamentals"),
                "x/reads": SimpleNamespace(name="x/reads", kind="sec_reads")}
    rows = {name: (why, rid) for name, why, rid, _ in due.enqueue_due(datasets, stage="build")}
    assert rows["x/fund"][1] is None and "has its own timer" in rows["x/fund"][0]
    assert "has its own timer" not in rows["x/reads"][0]                 # not a chained kind: the ordinary rules
    # A kind's own timer (``--kind``) still takes its kind.
    own = {name: why for name, why, _, _ in due.enqueue_due(datasets, stage="build", kinds=("fundamentals",))}
    assert "has its own timer" not in own["x/fund"]
    assert set(due.CHAINED_KINDS) == {*automations.NIGHT_BUILD_CHAIN, "options"}  # options: own timer (#2333)


class _Ctx:
    dataset, run_id, as_of, next_check_due, spill_peak_bytes = "x/fund", "run-41", None, None, None
    notes: list[str] = []

    def close(self):
        pass

    def flush_counts(self):
        pass

    def total_calls(self):
        return 0

    def step_times(self):
        return {}


def test_finish_returns_its_own_check_even_when_another_run_wrote_after_it(monkeypatch):
    monkeypatch.setattr(base.ops, "record_check", lambda *a, **k: 41)
    monkeypatch.setattr(base.ops, "latest_check",
                        lambda dataset: {"id": 42, "dataset": dataset, "result": "failed", "run_id": "other"})
    monkeypatch.setattr(base.ops, "_today", lambda: "2026-12-18")
    monkeypatch.setattr(base.ops, "finish_run", lambda *a, **k: None)
    monkeypatch.setattr(base.ops, "finish_request", lambda *a, **k: None)
    monkeypatch.setattr(base.measure, "finish", lambda *a, **k: None)
    monkeypatch.setattr(base, "_served_bytes", lambda dataset: None)
    out = base._finish(_Ctx(), {"id": None}, {"result": "changed", "rows": 5, "added": 1, "removed": 0}, "ok", None)
    assert out["id"] == 41 and out["result"] == "changed" and out["run_id"] == "run-41"
    assert out["checked_on"] == "2026-12-18" and out["rows"] == 5
