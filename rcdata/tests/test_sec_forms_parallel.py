"""``sec/forms`` cuts several companies at once under ``RC_SEC_FORMS_WORKERS`` (avo, 1 Dec 2026: ci-box's 4 vCPU).

``_cut_company`` is stubbed: what is pinned is the spreading -- every company once, the paths in company order, one
cutter per worker lent to one thread at a time, the note counts summed, a failure ending the run.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from revenuechaser.rcdata.build.sec_forms import forms


class Ctx:
    def __init__(self):
        self.notes: list[str] = []
        self.pauses = 0

    def check_pause(self, *, force=False):
        self.pauses += 1


def _run(monkeypatch, n, ciks, fail=None):
    monkeypatch.setenv(forms.WORKERS_ENV, str(n))
    seen, busy, lock = [], set(), threading.Lock()

    def cut_company(self, ctx, cik, counts, version, items, pause=True):
        with lock:
            assert id(items) not in busy, "one cutter lent to two threads at once"
            busy.add(id(items))
            seen.append((cik, id(items), pause))
        time.sleep(0.01)
        with lock:
            busy.discard(id(items))
        if cik == fail:
            raise RuntimeError("cutter gone")
        counts["read"] = counts.get("read", 0) + 1
        return [Path(f"cik={cik}/sections.parquet")]

    monkeypatch.setattr(forms.Forms, "_cut_company", cut_company)
    ctx = Ctx()
    out = forms.Forms().to_parquet_all(ctx, [Path(f"/docs/{c}/a.htm") for c in ciks])
    return ctx, out, seen


def test_workers_reads_the_variable(monkeypatch):
    for value, want in (("4", 4), ("0", 1), ("x", 1)):
        monkeypatch.setenv(forms.WORKERS_ENV, value)
        assert forms.workers() == want
    monkeypatch.delenv(forms.WORKERS_ENV)
    assert forms.workers() == 1


def test_four_workers_cut_every_company_once_in_order(monkeypatch):
    ciks = [str(c) for c in (320193, 789019, 1018724, 1652044, 1045810, 2488, 50863)]
    ctx, out, seen = _run(monkeypatch, 4, ciks)
    assert out == [Path(f"cik={c}/sections.parquet") for c in sorted(ciks, key=int)]
    assert sorted(c for c, _i, _p in seen) == sorted(ciks)
    assert len({i for _c, i, _p in seen}) <= 4
    assert all(p is False for _c, _i, p in seen), "the pause is read in the run's thread, not the workers'"
    assert ctx.pauses == len(ciks)
    assert "note reader: read 7" in ctx.notes


def test_one_worker_is_the_loop_as_before(monkeypatch):
    ctx, out, seen = _run(monkeypatch, 1, ["2", "1"])
    assert [c for c, _i, _p in seen] == ["1", "2"] and all(p is True for _c, _i, p in seen)
    assert len({i for _c, i, _p in seen}) == 1


def test_a_failure_in_a_worker_fails_the_run(monkeypatch):
    with pytest.raises(RuntimeError, match="cutter gone"):
        _run(monkeypatch, 3, [str(c) for c in range(1, 10)], fail="2")
