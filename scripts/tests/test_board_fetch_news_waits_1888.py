"""#1888: the News reading (hourly) and News earnings (weekly) timers get units on the Dell.

Both rows had no unit, so neither ran. Their units carry the registry's 30-minute limit, while ``board_fetch`` waited
for an idle store up to its 100-minute default: a store busy past half an hour would have had systemd kill the task
(a failed row on the Jobs board) instead of the task ending with exit 3 ("nothing written", neutral). Each wait now
ends inside its unit's limit, and the hourly reading's inside its own hour.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from revenuechaser.core import automations
from revenuechaser.scripts import board_fetch as cli

ROWS = {"news-reading": "RC-News-Reading-Hourly", "news-earnings": "RC-News-Earnings-Weekly"}


@pytest.mark.parametrize("board,name", sorted(ROWS.items()))
def test_the_idle_wait_ends_inside_the_unit_limit(board, name):
    limit = automations.entry(name).settings.limit_minutes
    assert limit is not None
    # leave time for the pass itself (one model call, or a store-only build) after the wait
    assert cli._BOARD_WAIT_S.get(board, cli._WAIT_S) <= (limit - 10) * 60


def test_the_hourly_reading_gives_up_inside_its_own_hour():
    assert automations.entry("RC-News-Reading-Hourly").hourly
    assert cli._BOARD_WAIT_S.get("news-reading", cli._WAIT_S) < 40 * 60


# ── #3062: a job posted late in the wait gets its own time ───────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status_code, payload):
        self.status_code, self._payload = status_code, payload

    def json(self):
        return self._payload


@pytest.mark.parametrize("job_s,status,code", [(5 * 60, "done", 0), (24 * 3600, "timeout", 1)])
def test_a_job_posted_at_the_end_of_the_wait_still_gets_its_own_time(monkeypatch, capsys, job_s, status, code):
    """The reading task of 26 Dec 18:20 ended with "timeout" 47 seconds before its job was done. Here the store is idle
    20 seconds before the wait ends."""
    clock = [0.0]
    monkeypatch.setattr(cli, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    idle_at = cli._BOARD_WAIT_S["news-reading"] - 20
    posted = []

    def get(url, timeout=None):
        if url.endswith("/api/idle"):
            return _Resp(200, {"idle": clock[0] >= idle_at, "reasons": ["job lock rcdata_build held by pid 7"]})
        done = clock[0] >= posted[0] + job_s
        return _Resp(200, {"job": {"status": "done" if done else "running"}})

    def post(url, data=None, headers=None, timeout=None):
        posted.append(clock[0])
        return _Resp(202, {"job_id": "j1"})
    monkeypatch.setattr(cli.httpx, "get", get)
    monkeypatch.setattr(cli.httpx, "post", post)
    assert cli.main(["news-reading"]) == code
    assert json.loads(capsys.readouterr().out)["status"] == status
    limit = automations.entry("RC-News-Reading-Hourly").settings.limit_minutes
    assert clock[0] < limit * 60, "the task ends by itself, not by systemd"


@pytest.mark.parametrize("board", sorted(cli.ROUTES))
def test_the_wait_and_the_job_together_end_inside_the_unit_limit(board):
    (e,) = [e for e in automations.REGISTRY if e.args == ("-m", "revenuechaser.scripts.board_fetch", board)]
    assert cli._BOARD_WAIT_S.get(board, cli._WAIT_S) + cli._JOB_S < (e.settings.limit_minutes - 0.5) * 60

