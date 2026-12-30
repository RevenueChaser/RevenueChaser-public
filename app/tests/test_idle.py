"""PR 2 step 1 (F8 A): ``jobs.idle()`` and ``GET /api/idle``, the deploy gate's one question.

Not idle while a dashboard job is queued or running, while any ``core/job_lock`` name is held (by another process:
a systemd writer the dashboard's job list never sees), or while a live ``.rc-proc-<pid>`` marker of another process
sits in either store dir (``.store`` beside ``raw.duckdb``, and the market dir); idle otherwise.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from revenuechaser.app import jobs
from revenuechaser.core import config, procs, rawstore

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _roots(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path / "market")
    (tmp_path / "market").mkdir()
    with jobs._LOCK:
        saved = dict(jobs._JOBS)
        jobs._JOBS.clear()
    yield
    with jobs._LOCK:
        jobs._JOBS.clear()
        jobs._JOBS.update(saved)


@pytest.fixture
def sleeper():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield p
    p.kill()
    p.wait()


def _marker(directory: Path, pid: int) -> Path:
    f = directory / f".rc-proc-{pid}"
    f.write_text(f"{pid} {procs.process_start_time(pid) or ''}".strip(), encoding="ascii")
    return f


def test_idle_when_nothing_runs():
    assert jobs.idle() == (True, [])


def test_not_idle_while_an_in_memory_job_is_queued_or_running():
    with jobs._LOCK:
        jobs._JOBS["j1"] = {"id": "j1", "module": "earnings", "status": "running", "queued_at": "x"}
    ok, reasons = jobs.idle()
    assert not ok and reasons == ["job earnings running (j1)"]
    with jobs._LOCK:
        jobs._JOBS["j1"]["status"] = "done"
    assert jobs.idle() == (True, [])


def test_not_idle_while_a_job_lock_is_held(monkeypatch):
    from revenuechaser.core import job_lock
    monkeypatch.setattr(job_lock, "holders", lambda: [("market_build", 4242)])
    assert jobs.idle() == (False, ["job lock market_build held by pid 4242"])


def test_a_running_sec_reader_is_named_but_leaves_the_stores_idle(monkeypatch, sleeper):
    """It writes no store and reads for days, so it holds up no Fetch; a deploy sees it in ``beside`` and pauses it."""
    from revenuechaser.core import job_lock
    boards = Path(rawstore.STORE_DIR) / "boards"
    boards.mkdir(parents=True, exist_ok=True)
    _marker(boards, sleeper.pid)
    reader = [(name, sleeper.pid) for name in ("evren_turn", "rcdata_fetch_sec_reads", "sec_reads_ask")]
    monkeypatch.setattr(job_lock, "holders", lambda: reader)
    assert jobs.idle() == (True, []) and len(jobs.beside()) == 4
    monkeypatch.setattr(job_lock, "holders", lambda: [*reader, ("rcdata_build", sleeper.pid)])       # a round inside a build
    assert jobs.idle() == (False, [f"job lock rcdata_build held by pid {sleeper.pid}", f"process pid {sleeper.pid} uses {boards}"])
    monkeypatch.setattr(job_lock, "holders", lambda: [("rcdata_fetch_sec_companyfacts", sleeper.pid)])
    assert not jobs.idle()[0] and jobs.beside() == []
    monkeypatch.setattr(job_lock, "holders", lambda: [("evren_turn", sleeper.pid)])                  # a News job's turn: no reader
    assert not jobs.idle()[0] and jobs.beside() == []
    news = os.getpid()                                                                               # that turn beside a reader
    monkeypatch.setattr(job_lock, "holders", lambda: [("evren_turn", news), ("sec_reads_ask", sleeper.pid)])
    assert jobs.idle() == (False, [f"job lock evren_turn held by pid {news}"])
    assert jobs.beside() == [f"job lock sec_reads_ask held by pid {sleeper.pid}", f"process pid {sleeper.pid} uses {boards}"]


def test_not_idle_while_a_live_process_marks_the_board_files(sleeper):
    boards = Path(rawstore.STORE_DIR) / "boards"
    boards.mkdir(parents=True, exist_ok=True)
    _marker(boards, sleeper.pid)
    ok, reasons = jobs.idle()
    assert not ok and reasons == [f"process pid {sleeper.pid} uses {boards}"]


def test_api_idle_names_a_running_reader_beside(monkeypatch):
    from revenuechaser.app.dashboard import app
    from revenuechaser.core import job_lock
    monkeypatch.setattr(job_lock, "holders", lambda: [("sec_reads_ask", 4242)])
    assert app.test_client().get("/api/idle").get_json() == {
        "idle": True, "reasons": [], "beside": ["job lock sec_reads_ask held by pid 4242"]}


def test_api_idle_mirrors_idle_and_needs_no_header(sleeper):
    from revenuechaser.app.dashboard import app
    client = app.test_client()                         # a plain client: GET needs no panel header
    r = client.get("/api/idle")
    assert r.status_code == 200 and r.get_json() == {"idle": True, "reasons": [], "beside": []}
    _marker(Path(config.MARKET_DIR), sleeper.pid)
    body = client.get("/api/idle").get_json()
    assert body["idle"] is False and len(body["reasons"]) == 1
