"""#1888: the News reading (hourly) and News earnings (weekly) timers get units on the Dell.

Both rows had no unit, so neither ran. Their units carry the registry's 30-minute limit, while ``board_fetch`` waited
for an idle store up to its 100-minute default: a store busy past half an hour would have had systemd kill the task
(a failed row on the Jobs board) instead of the task ending with exit 3 ("nothing written", neutral). Each wait now
ends inside its unit's limit, and the hourly reading's inside its own hour.
"""
from __future__ import annotations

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


@pytest.mark.parametrize("board,name", sorted(ROWS.items()))
def test_the_row_runs_its_board_through_board_fetch_on_its_own_unit(board, name):
    e = automations.entry(name)
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", board)
    assert e.unit_name == f"life-rc-fetch-{board}"
    assert board not in cli.NEEDS_SESSION
