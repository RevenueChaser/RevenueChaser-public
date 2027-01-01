"""#1888: the News reading (hourly) timer gets a unit on the Dell.

The row had no unit, so it never ran. Its unit carries the registry's 30-minute limit, while ``board_fetch`` waited
for an idle store up to its 100-minute default: a store busy past half an hour would have had systemd kill the task
(a failed row on the Jobs board) instead of the task ending with exit 3 ("nothing written", neutral). Each wait now
ends inside its unit's limit, and the hourly reading's inside its own hour.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from revenuechaser.core import automations
from revenuechaser.scripts import board_fetch as cli

ROWS = {"news-reading": "RC-News-Reading-Hourly"}


@pytest.mark.parametrize("board,name", sorted(ROWS.items()))
def test_the_idle_wait_ends_inside_the_unit_limit(board, name):
    limit = automations.entry(name).settings.limit_minutes
    assert limit is not None
    # leave time for the pass itself (one model call, or a store-only build) after the wait
    assert cli._BOARD_WAIT_S.get(board, cli._WAIT_S) <= (limit - 10) * 60


def test_the_hourly_reading_gives_up_inside_its_own_hour():
    assert automations.entry("RC-News-Reading-Hourly").hourly
    assert cli._BOARD_WAIT_S.get("news-reading", cli._WAIT_S) < 40 * 60


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code, self._payload = status_code, payload

    def json(self):
        return self._payload


@pytest.mark.parametrize("board", ["news", "news-reading", "news-sentiment"])
def test_a_job_that_starts_at_the_end_of_the_wait_still_gets_its_own_time(monkeypatch, board):
    """#3062: the job started when the wait was over, was still running at the next look and finished 47 seconds later;
    the run was reported as failed."""
    clock, looks = [0.0], iter([{"status": "running"}] * 10 + [{"status": "done", "notes": []}])
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=lambda: clock[0],
                                                     sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    wait = cli._BOARD_WAIT_S.get(board, cli._WAIT_S)

    def get(url, timeout=None):
        if url.endswith("/api/idle"):
            late = clock[0] >= wait - 2 * cli._POLL_S
            return _Resp(200, {"idle": late, "reasons": [] if late else ["busy"]})
        return _Resp(200, {"ok": True, "job": next(looks)})

    monkeypatch.setattr(cli.httpx, "get", get)
    monkeypatch.setattr(cli.httpx, "post", lambda *a, **k: _Resp(202, {"ok": True, "job_id": "j1"}))
    assert cli.main([board]) == 0


UNITS = [*sorted(ROWS.items()), ("news", "RC-News-Fetch-Hourly"), ("news-sentiment", "RC-News-Sentiment-Hourly"),
         *((b, next(e.name for e in automations.REGISTRY if e.args[-1:] == (b,))) for b in ("portfolio", "relatedness"))]


@pytest.mark.parametrize("board, name", UNITS)
def test_wait_and_job_together_end_inside_the_unit_limit(board, name):
    limit = automations.entry(name).settings.limit_minutes
    # The most a run adds: a pause of 20 s, a last look at the store and at the job of 30 s each, a pause between, and one
    # more look at the store with EVREN's turn in hand.
    slow = 100 + 30 * (board in cli.TAKES_A_TURN)
    assert cli._BOARD_WAIT_S[board] + cli._BOARD_JOB_S.get(board, cli._JOB_S) + slow < limit * 60


@pytest.mark.parametrize("board, name", UNITS)
def test_a_run_ends_inside_the_unit_limit_with_a_dashboard_that_answers_at_its_time_limits(monkeypatch, board, name):
    """#3150: idle only after the whole wait, the press answered after a minute, every look after half a minute."""
    clock = [0.0]

    def passes(seconds):
        clock[0] += seconds
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=passes))
    wait = cli._BOARD_WAIT_S[board]

    def get(url, timeout=None):
        if not url.endswith("/api/idle"):
            passes(timeout)
            return _Resp(200, {"ok": True, "job": {"status": "running"}})
        if clock[0] <= wait:
            return _Resp(200, {"idle": False, "reasons": ["busy"]})
        passes(timeout)
        return _Resp(200, {"idle": True})

    def post(*a, timeout=None, **k):
        passes(timeout)
        return _Resp(202, {"ok": True, "job_id": "j1"})
    monkeypatch.setattr(cli.httpx, "get", get)
    monkeypatch.setattr(cli.httpx, "post", post)
    assert cli.main([board]) == 1
    assert clock[0] < automations.entry(name).settings.limit_minutes * 60
