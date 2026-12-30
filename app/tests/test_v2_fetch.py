"""A Fetch pressed in v2 (``X-RC-Panel: v2``) for SPX Gamma or Earnings Radar: never beside another job, a store build or
the day's prices build, and never twice. v1's own button and the timers are not held back."""
from __future__ import annotations

import threading

import pytest

import revenuechaser.app.dashboard as d

ROUTES = {"/run/spxgamma": {"date": "2026-10-26"}, "/run/earnings": {"dates": "2026-10-26,2026-10-27"}}
BOTH = pytest.mark.parametrize("route", sorted(ROUTES))


@pytest.fixture
def queue(monkeypatch):
    """The jobs the routes submit, on an idle box at 10:00. A submitted job counts as active, as in the real queue."""
    jobs: list[str] = []
    monkeypatch.setattr(d, "_submit", lambda module, params: jobs.append(module) or (d.jsonify({"ok": True, "job_id": "j1"}), 202))
    monkeypatch.setattr(d.jobs, "active_id", lambda modules: "j1" if set(modules) & set(jobs) else None)
    monkeypatch.setattr(d.jobs, "idle", lambda: (not jobs, [f"job {m} queued (j1)" for m in jobs]))
    monkeypatch.setattr(d, "_minutes_now", lambda: 10 * 60)
    return jobs


def _press(route: str, panel: str = "v2"):
    d.app.config["TESTING"] = True
    return d.app.test_client().post(route, data=ROUTES[route], headers={"X-RC-Panel": panel})


@BOTH
def test_a_press_on_an_idle_box_starts_the_boards_own_job(queue, route):
    assert _press(route).status_code == 202
    assert queue == [route.rsplit("/", 1)[1]]


@BOTH
def test_the_second_press_is_refused_and_names_the_first_ones_job(queue, route):
    assert _press(route).status_code == 202
    second = _press(route)
    assert second.status_code == 409 and second.get_json()["job_id"] == "j1"
    assert "already queued or running" in second.get_json()["error"] and len(queue) == 1


def test_two_presses_at_the_same_moment_start_one_job(queue, monkeypatch):
    """The first press is held inside its idle check until the second one stands at the lock; that one finds its job."""
    inside, waits, go = threading.Event(), threading.Event(), threading.Event()
    idle, lock = d.jobs.idle, threading.Lock()

    class Lock:
        def __enter__(self):
            if inside.is_set():
                waits.set()
            lock.acquire()

        def __exit__(self, *_):
            lock.release()
    monkeypatch.setattr(d, "_V2_FETCH_LOCK", Lock())

    def slow():
        inside.set()
        assert go.wait(10)
        return idle()
    monkeypatch.setattr(d.jobs, "idle", slow)
    codes: list[int] = []
    presses = [threading.Thread(target=lambda: codes.append(_press("/run/earnings").status_code)) for _ in range(2)]
    presses[0].start()
    assert inside.wait(10)
    presses[1].start()
    at_the_lock = waits.wait(10)
    go.set()
    for press in presses:
        press.join(10)
    assert at_the_lock and sorted(codes) == [202, 409] and queue == ["earnings"]


@BOTH
@pytest.mark.parametrize("why", ["job module_news running (j9)", "job lock rcdata_build held by pid 4", "process pid 4 uses /x/market",
                                 "process pid 4 uses /x/store/boards"])
def test_nothing_starts_while_anything_else_runs(queue, monkeypatch, route, why):
    monkeypatch.setattr(d.jobs, "idle", lambda: (False, [why]))
    r = _press(route)
    assert r.status_code == 409 and "is running" in r.get_json()["error"]
    assert why not in r.get_json()["error"], "a pid or a path is for the log, not for the page"
    assert queue == []


@BOTH
def test_a_run_that_writes_no_store_does_not_shut_the_button(queue, monkeypatch, route):
    """28 Dec 2026: every v2 Fetch answered 409 for as long as the SEC reader or a fetch-only run went on."""
    monkeypatch.setattr(d.jobs, "idle", lambda: (False, ["job lock rcdata_fetch_sec_companyfacts held by pid 4",
                                                         "process pid 4 uses /x/store/boards"]))
    assert _press(route).status_code == 202


@BOTH
@pytest.mark.parametrize("clock, code", [("12:09", 202), ("12:10", 409), ("12:25", 409), ("12:26", 202)])
def test_nothing_starts_just_before_the_prices_build(queue, monkeypatch, route, clock, code):
    hours, minutes = clock.split(":")
    monkeypatch.setattr(d, "_minutes_now", lambda: int(hours) * 60 + int(minutes))
    r = _press(route)
    assert r.status_code == code
    if code == 409:
        assert r.get_json()["error"].startswith("The prices build starts at 12:25.") and queue == []


@BOTH
def test_a_refusal_still_says_fetch_word_for_word(queue, monkeypatch, route):
    """These two boards do not name their button (``press`` is Lifecycle's), so their sentences stay as they were."""
    monkeypatch.setattr(d, "_minutes_now", lambda: 12 * 60 + 20)
    said = [_press(route).get_json()["error"]]
    monkeypatch.setattr(d.jobs, "idle", lambda: (False, ["job module_news running (j9)"]))
    said.append(_press(route).get_json()["error"])
    monkeypatch.setattr(d.jobs, "active_id", lambda modules: "j1")
    said.append(_press(route).get_json()["error"])
    assert said == ["The prices build starts at 12:25. Press Fetch again when it has ended.",
                    "Another job or a store build is running. Press Fetch again when it has ended.",
                    "This board's Fetch is already queued or running."]
    assert queue == []


@BOTH
def test_v1s_button_and_the_timers_still_queue_behind_a_running_job(queue, monkeypatch, route):
    monkeypatch.setattr(d.jobs, "idle", lambda: (False, ["job module_news running (j9)"]))
    monkeypatch.setattr(d, "_minutes_now", lambda: 12 * 60 + 20)
    for panel in ("dashboard", "cli"):
        assert _press(route, panel).status_code == 202
    assert len(queue) == 2


@BOTH
def test_a_bad_day_is_refused_before_anything_is_asked(queue, route):
    d.app.config["TESTING"] = True
    field = next(iter(ROUTES[route]))
    r = d.app.test_client().post(route, data={field: "2026-13-01"}, headers={"X-RC-Panel": "v2"})
    assert r.status_code == 400 and queue == []
