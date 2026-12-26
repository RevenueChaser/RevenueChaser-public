"""#1836: the News board's Fetch gets a timer of its own.

Before it, ``news_events`` was only as fresh as the last Fetch by hand, and on 6 Dec 2026 the Welcome macro
calendar (which reads ``news_events`` for the next 7 days) stayed empty until a News Fetch was run by hand. The
task posts the board's Fetch to the dashboard (the one writer) hourly at :15, waits for no session bar, and gives up
inside its own hour when the store stays busy.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.app import activity
from revenuechaser.app.jobs import GAPS
from revenuechaser.core import automations, datasets
from revenuechaser.scripts import board_fetch as cli


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code, self._payload = status_code, payload

    def json(self):
        return self._payload


@pytest.fixture
def seams(monkeypatch):
    """The dashboard at the HTTP boundary; the prices store has no SPY bar, which the News Fetch must not care about."""
    seen: dict = {"posts": [], "idle": [{"idle": True, "reasons": []}], "job": {"status": "done", "notes": []}}
    monkeypatch.setattr(cli, "_POLL_S", 0)
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)

    def fake_post(url, data=None, headers=None, timeout=None):
        seen["posts"].append((url, headers))
        seen["form"] = data
        return _Resp(202, {"ok": True, "job_id": "j1"})

    def fake_get(url, timeout=None):
        if url.endswith("/api/idle"):
            return _Resp(200, seen["idle"].pop(0) if len(seen["idle"]) > 1 else seen["idle"][0])
        assert url.endswith("/api/job/j1")
        return _Resp(200, {"ok": True, "job": seen["job"]})

    monkeypatch.setattr(cli.httpx, "post", fake_post)
    monkeypatch.setattr(cli.httpx, "get", fake_get)
    return seen


def _line(capsys) -> dict:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _entry() -> automations.AutomationEntry:
    return automations.entry("RC-News-Fetch-Hourly")


def test_the_news_fetch_posts_the_board_s_own_route_without_waiting_for_a_session(seams, capsys):
    assert cli.main(["news"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/module_news", {"X-RC-Panel": "cli"})]
    assert seams["form"] == {"mode": "fetch"}
    assert _line(capsys)["status"] == "done"
    assert "news" not in cli.NEEDS_SESSION


def test_a_fetch_that_is_done_with_gaps_is_not_a_clean_run(seams, capsys):
    """Audit of 27 Dec 2026: 138 of 315 finished runs had read no or not all headlines, and every one ended green."""
    seams["job"] = {"status": "done", "notes": [], "message": f"{GAPS}: 2 of 9 Interactive Brokers reads failed"}
    assert cli.main(["news"]) == cli.EXIT_GAPS
    assert _line(capsys)["status"] == "done"
    assert cli.main(["rotation"]) == cli.EXIT_NOT_READY         # no session bar in this fixture: as before
    seams["job"] = {"status": "done", "notes": [], "message": None}
    assert cli.main(["news"]) == 0


def test_a_store_busy_past_its_window_skips_the_hour_with_exit_3(seams, monkeypatch, capsys):
    """The next tick comes an hour later: a busy store must end this run before then, as "nothing written"."""
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news", -1)
    seams["idle"] = [{"idle": False, "reasons": ["job lock rcdata_build held by pid 7"]}]
    assert cli.main(["news"]) == cli.EXIT_NOT_READY
    assert seams["posts"] == [] and "rcdata_build" in _line(capsys)["reason"]


def test_its_wait_ends_inside_the_hour_and_inside_the_unit_limit():
    limit = _entry().settings.limit_minutes
    assert cli._BOARD_WAIT_S["news"] < limit * 60 < 60 * 60


def test_one_hourly_registry_row_at_quarter_past_on_its_own_unit():
    e = _entry()
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", "news")
    assert e.hourly and e.time.endswith(":15") and e.schedule == "hourly at :15 (local)"
    assert e.after is None and not e.days
    assert automations.system_unit(e) == "life-rc-fetch-news"
    assert "/run/module_news" in e.description
    assert not e.settings.start_when_available       # a missed hour is not caught up: the next one comes anyway


def test_quarter_past_is_clear_of_the_other_hourly_rows_and_before_welcome():
    """The builder (:05), the News reading (:20) and the store fetch (:45) keep their minutes; Welcome rebuilds at :35
    (home-server life-rc-welcome.timer), so the News Fetch must come before it."""
    minutes = {e.name: int(e.time[-2:]) for e in automations.REGISTRY if e.hourly}
    mine = minutes.pop("RC-News-Fetch-Hourly")
    assert mine not in minutes.values(), minutes
    assert minutes["RC-Build"] < mine < minutes["RC-News-Reading-Hourly"] < 35


def test_the_calendar_dataset_names_the_hourly_writer():
    """The Settings board's dataset row shows who writes news_events (rules.md section 7: every fetch in Settings)."""
    (spec,) = [s for s in datasets.REGISTRY if s.key == "news_calendar"]
    assert spec.writer == "RC-News-Fetch-Hourly"


def test_the_job_stands_under_the_news_board():
    got = activity.job_boards()
    assert got["jobs"]["RC-News-Fetch-Hourly"]["boards"] == ["module_news"]
