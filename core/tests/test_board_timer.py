"""The last run of the timer that Fetches a board (#2827): a run that found no data is neither a failure nor ok."""
from __future__ import annotations

import pytest

from revenuechaser.core import automations as A

NO_BAR = '{"status": "not_ready", "reason": "the prices store has no complete SPY bar for 2026-12-22"}'
BUSY = '{"board": "comovement", "status": "not_ready", "reason": "store busy: ' + "process pid 4 uses /x; " * 20 + '"}'
NAME = "RC-Fetch-Co-movement"


@pytest.fixture
def ran(monkeypatch):
    """``ran(code, line)``: the scheduler says the task ended with ``code``; ``line`` stands in its log."""
    def put(code: int, line: str | None = None, name: str = NAME, state: str = "ready"):
        status = A.TaskStatus(state=state, last_run="2026-12-23T11:33:00+00:00", next_run=None, last_result=code)
        monkeypatch.setattr(A, "_scheduler", A.FakeScheduler(tasks={name: status}))
        log = A.entry(name).log_path
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("" if line is None else f"=== 2026-12-23T11:33:00+00:00 start\n{line}\n=== 2026-12-23T11:33:01+00:00 exit {code}\n")
    yield put
    for name in (NAME, "RC-Build"):
        A.entry(name).log_path.unlink(missing_ok=True)


@pytest.mark.parametrize("line, text", [
    (NO_BAR, "did not run: the prices store has no complete SPY bar for 2026-12-22"),
    (BUSY, "did not run: store busy: process pid 4 uses /x"),
    (None, "did not run")])
def test_a_board_fetch_that_found_no_data_did_not_run(ran, line, text):
    ran(3, line)
    timer = A.board_timer({"module_comovement"})
    assert timer["kind"] == "neutral" and timer["text"].startswith(text)
    assert timer["last_run"] == "2026-12-23T11:33:00+00:00" and timer["on"] is True


def test_a_run_that_worked_or_failed_reads_as_before(ran):
    ran(0, NO_BAR)
    assert A.board_timer({"module_comovement"})["text"] == "ok"
    ran(1, NO_BAR)
    assert A.board_timer({"module_comovement"})["kind"] == "red"
    ran(3, NO_BAR, name="RC-Build")
    row = {r["name"]: r for r in A.live_state(A.get_scheduler())["rows"]}["RC-Build"]
    assert (row["result_kind"], row["result_text"]) == ("red", "failed (0x3)"), "only a board Fetch says why it waited"


def test_a_board_no_timer_fetches_has_none(ran):
    ran(0)
    assert A.board_timer({"module_leaps"}) is None and A.board_timer(set()) is None


def test_the_data_date_route_sends_the_timer_only_when_asked(ran):
    from revenuechaser.app import dashboard

    ran(3, NO_BAR)
    client = dashboard.app.test_client()
    assert "timer" not in client.get("/api/data_asof/module_comovement").get_json()
    assert client.get("/api/data_asof/module_comovement?timer=1").get_json()["timer"]["text"].startswith("did not run: the prices")
