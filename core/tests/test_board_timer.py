"""The last run of the timer that Fetches a board (#2827): a run that found no data is neither a failure nor ok."""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard, jobs
from revenuechaser.core import automations as A

NO_BAR = '{"status": "not_ready", "reason": "the prices store has no complete SPY bar for 2026-12-22"}'
BUSY = '{"board": "comovement", "status": "not_ready", "reason": "store busy: ' + "process pid 4 uses /x; " * 20 + '"}'
EARLIER = '{"status": "not_ready", "reason": "what the night before said"}'
NAME = "RC-Fetch-Co-movement"


@pytest.fixture
def ran(monkeypatch):
    """``ran(code, line)``: the scheduler says the task ended with ``code``; ``line`` stands in its log."""
    written = []

    def put(code: int, line: str | None = None, name: str = NAME, state: str = "ready",
            last_run: str = "2026-12-23T11:33:00+00:00", keep: bool = False):
        status = A.TaskStatus(state=state, last_run=last_run, next_run=None, last_result=code)
        tasks = {**(A.get_scheduler().tasks if keep else {}), name: status}
        monkeypatch.setattr(A, "_scheduler", A.FakeScheduler(tasks=tasks))
        log = A.entry(name).log_path
        log.parent.mkdir(parents=True, exist_ok=True)
        written.append(log)
        log.write_text(f"=== 2026-12-22T11:33:00+00:00 start {name}\n{EARLIER}\n=== 2026-12-22T11:33:01+00:00 exit 3\n"
                       f"=== 2026-12-23T11:33:00+00:00 start {name}\n{line or ''}\n=== 2026-12-23T11:33:01+00:00 exit {code}\n")
    yield put
    for log in written:
        log.unlink(missing_ok=True)


@pytest.mark.parametrize("line, text", [
    (NO_BAR, "did not run: the prices store has no complete SPY bar for 2026-12-22"),
    (BUSY, "did not run: store busy: process pid 4 uses /x"),
    (None, "did not run")])
def test_a_board_fetch_that_found_no_data_did_not_run(ran, line, text):
    ran(3, line)
    timer = A.board_timer({"module_comovement"})
    assert timer["kind"] == "neutral" and timer["text"].startswith(text)
    assert "the night before" not in timer["text"], "the reason of another run"
    assert timer["last_run"] == "2026-12-23T11:33:00+00:00" and timer["on"] is True


def test_a_run_that_worked_or_failed_reads_as_before(ran):
    ran(0, NO_BAR)
    assert A.board_timer({"module_comovement"})["text"] == "ok"
    ran(1, NO_BAR)
    assert A.board_timer({"module_comovement"})["kind"] == "red"
    ran(3, NO_BAR, name="RC-Build")
    row = {r["name"]: r for r in A.live_state(A.get_scheduler())["rows"]}["RC-Build"]
    assert (row["result_kind"], row["result_text"]) == ("red", "failed (0x3)"), "only a board Fetch says why it waited"


def test_a_fetch_that_finished_with_gaps_is_amber(ran):
    ran(4, name="RC-News-Fetch-Hourly")
    row = {r["name"]: r for r in A.live_state(A.get_scheduler())["rows"]}["RC-News-Fetch-Hourly"]
    assert (row["result_kind"], row["result_text"]) == ("warn", "finished with gaps")


def test_the_spx_gamma_night_says_it_too(ran):
    ran(3, '{"asof": "2026-12-22", "status": "not_ready", "reason": "no stored SPX close for 2026-12-22"}', name="RC-SPX-Gamma-Fetch")
    assert A.board_timer({"spxgamma"})["text"] == "did not run: no stored SPX close for 2026-12-22"


def test_the_newest_of_a_boards_timers_is_named(ran):
    # No board has two timers since 27 Dec 2026 (#3147), so two boards' jobs stand in for one board's.
    modules = jobs.modules_of("module_news") | jobs.modules_of("module_comovement")
    names = [e.name for e in A.REGISTRY if not modules.isdisjoint(A.dashboard_job_modules(e))]
    assert len(names) > 1, "one timer: name another board here"
    ran(0, name=names[0], last_run="2026-12-20T08:00:00+00:00")
    ran(0, name=names[1], keep=True)
    assert A.board_timer(modules)["name"] == names[1]


def test_a_row_is_asked_once_in_half_a_minute_and_a_broken_scheduler_is_no_error(ran, monkeypatch):
    ran(0)
    sched = A.get_scheduler()
    A.board_timer({"module_comovement"})
    asked = len(sched.calls)
    assert asked and A.board_timer({"module_comovement"}) and len(sched.calls) == asked
    ran(0)
    monkeypatch.setattr(A, "live_row", lambda *_: 1 / 0)
    assert A.board_timer({"module_comovement"}) is None


def test_a_board_no_timer_fetches_has_none(ran):
    ran(0)
    assert A.board_timer({"module_leaps"}) is None and A.board_timer(set()) is None


def test_the_data_date_route_sends_the_timer_only_when_asked(ran):
    ran(3, NO_BAR)
    client = dashboard.app.test_client()
    assert "timer" not in client.get("/api/data_asof/module_comovement").get_json()
    assert client.get("/api/data_asof/module_comovement?timer=1").get_json()["timer"]["text"].startswith("did not run: the prices")
