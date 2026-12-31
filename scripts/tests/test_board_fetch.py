"""avo 17 Nov 2026 (choice a): each board Fetches by itself after the nightly prices build, timer switched on per board.

The task asks nothing until the prices store holds SPY's complete bar of the latest complete session (the freeze's own
anchor), then queues the board's Fetch on the dashboard, the one writer, and waits.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from revenuechaser.core import automations
from revenuechaser.scripts import board_fetch as cli


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code, self._payload = status_code, payload

    def json(self):
        return self._payload


@pytest.fixture
def seams(monkeypatch):
    """The dashboard at the HTTP boundary, and a prices store that is ready unless a test says otherwise."""
    seen: dict = {"posts": [], "idle": [{"idle": True, "reasons": []}], "job": {"status": "done", "notes": ["Froze 3 Swing rows for 2026-11-16."]}}
    monkeypatch.setattr(cli, "_POLL_S", 0)
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: ticker == "SPY")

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


def test_a_ready_store_queues_the_board_fetch_and_reports_the_freeze(seams, capsys):
    assert cli.main(["swing"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/swing", {"X-RC-Panel": "cli"})]
    line = _line(capsys)
    assert (line["status"], line["board"], line["notes"]) == ("done", "swing", ["Froze 3 Swing rows for 2026-11-16."])


def test_without_the_session_s_spy_bar_the_task_asks_for_nothing(seams, monkeypatch, capsys):
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)
    assert cli.main(["ag"]) == cli.EXIT_NOT_READY
    assert seams["posts"] == [] and _line(capsys)["status"] == "not_ready"


def test_a_failed_job_exits_1(seams, capsys):
    seams["job"] = {"status": "error", "error": "boom"}
    assert cli.main(["fundamentals"]) == 1 and _line(capsys)["message"] == "boom"


def test_one_registry_row_and_unit_per_board_each_running_its_own_route():
    """One row per board, each naming the dashboard route it posts. Since 5 Dec 2026 the nightly board Fetches
    are chained on the prices build (``test_board_fetches_chain_on_the_prices_build_not_a_clock``); the rest are not."""
    for board, route in cli.ROUTES.items():
        (e,) = [e for e in automations.REGISTRY if e.args == ("-m", "revenuechaser.scripts.board_fetch", board)]
        assert f"/run/{route}" in e.description
        assert bool(e.after) == (board in ("ag", "swing", "fundamentals", "comovement", "rotation", "earnings",
                                          "lifecycle", "chart-setups", "earnings-record")), board
        # Relatedness profiling kept the unit its installed timer already had (#1255); the rest are life-rc-fetch-*.
        assert automations.system_unit(e) == ("life-rc-relatedness" if board == "relatedness"
                                             else f"life-rc-fetch-{board}")


def test_the_fetch_waits_while_the_builder_holds_its_lock(seams, capsys):
    """17 Nov 2026: the builder runs hourly, so the task waits on ``/api/idle`` before it asks for anything."""
    seams["idle"] = [{"idle": False, "reasons": ["job lock rcdata_build held by pid 7"]}, {"idle": True, "reasons": []}]
    assert cli.main(["comovement"]) == 0
    assert len(seams["posts"]) == 1 and seams["idle"] == [{"idle": True, "reasons": []}]


def test_a_store_still_busy_at_the_deadline_asks_for_nothing(seams, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_WAIT_S", -1)
    seams["idle"] = [{"idle": False, "reasons": ["job lock rcdata_build held by pid 7"]}]
    assert cli.main(["comovement"]) == cli.EXIT_NOT_READY
    line = _line(capsys)
    assert seams["posts"] == [] and line["status"] == "not_ready" and "rcdata_build" in line["reason"]


STORE = "/srv/life/data/apps/revenuechaser"


@pytest.mark.parametrize("board, held, waits", [
    ("swing", ["job lock sec_reads_ask held by pid 7"], False),
    ("portfolio", ["job lock rcdata_fetch_sec_reads held by pid 7", "job lock sec_reads_ask held by pid 7",
                   f"process pid 7 uses {STORE}/store/boards"], False),            # as on 26 Dec 2026, 15:15
    ("news-reading", ["job lock rcdata_fetch_yfinance_bars held by pid 7"], False),
    ("news-reading", ["job lock sec_reads_ask held by pid 7"], False),             # it takes a turn at EVREN instead
    ("news-sentiment", ["job lock sec_reads_ask held by pid 7"], False),
    ("relatedness", ["job lock sec_reads_ask held by pid 7"], True),
    ("earnings-record", ["job lock sec_reads_ask held by pid 7"], True),           # its route refuses beside any lock of ``reasons``
    ("earnings-record", ["job lock rcdata_fetch_sec_companyfacts held by pid 7"], True),
    ("swing", ["job lock sec_reads_ask held by pid 7", "job lock rcdata_build held by pid 7"], True),
    ("swing", ["job lock rcdata_kind_prices held by pid 7"], True),
    ("swing", ["job lock a_new_writer held by pid 7"], True),
    ("swing", ["job lock sec_reads_ask held by pid 7", f"process pid 8 uses {STORE}/store/boards"], True),
    ("swing", ["job lock sec_reads_ask held by pid 7", f"process pid 7 uses {STORE}/market"], True),
    ("swing", [f"process pid 7 uses {STORE}/store/boards"], True),
    ("swing", ["job lock sec_reads_ask held by pid 7", "job news_headlines running (4e)"], True),
    ("relatedness", ["job lock rcdata_fetch_sec_reads held by pid 7"], True)])     # a round that has not begun to ask
def test_a_lock_that_writes_no_store_does_not_cost_a_board_its_run(seams, monkeypatch, capsys, board, held, waits):
    """#3138: from 25 to 28 Dec 2026 an SEC reads round or a fetch-only run alone cost 20 hourly runs, ten of them
    of boards that need not wait for it."""
    monkeypatch.setattr(cli, "_WAIT_S", -1)
    monkeypatch.setitem(cli._BOARD_WAIT_S, board, -1)
    seams["idle"] = [{"idle": False, "reasons": held}]
    assert cli.main([board]) == (cli.EXIT_NOT_READY if waits else 0)
    assert len(seams["posts"]) == (0 if waits else 1)


def test_a_new_llm_job_is_checked_against_the_boards_that_wait_for_the_sec_reads():
    """EVREN refuses a second request, so a job that a scheduled Fetch starts belongs in ``TAKES_A_TURN`` or ``WAIT_FOR``."""
    from revenuechaser.core import llm_jobs
    known = {"relatedness.profiles", "relatedness.naming", "news.reading", "news.sentiment", "credit_report.reading"}
    assert {job for job in llm_jobs.JOBS if not job.startswith("sec_reads.")} == known, "does a scheduled Fetch start the new job?"
    assert {board for board, locks in cli.WAIT_FOR.items() if "sec_reads_ask" in locks} == {"relatedness"}
    assert cli.TAKES_A_TURN == {"news-reading", "news-sentiment"}


def test_a_reader_beside_an_idle_store_is_waited_for_by_the_profiles_only(seams, monkeypatch):
    """A read of days must not cost the Earnings Radar its daily record."""
    monkeypatch.setattr(cli, "_WAIT_S", -1)
    monkeypatch.setattr(cli.calendar, "in_us_session_window", lambda: False)
    for board in ("relatedness", "news-reading"):
        monkeypatch.setitem(cli._BOARD_WAIT_S, board, -1)
    for lock in ("sec_reads_ask", "rcdata_fetch_sec_reads"):
        seams["idle"], seams["posts"] = [{"idle": True, "reasons": [], "beside": [f"job lock {lock} held by pid 7"]}], []
        assert [cli.main([board]) for board in ("relatedness", "swing", "news-reading", "earnings-record")] == [cli.EXIT_NOT_READY, 0, 0, 0]
        assert len(seams["posts"]) == 3


def test_a_build_that_started_while_news_waited_for_its_turn_is_waited_for_without_it(seams, monkeypatch):
    from revenuechaser.core import job_lock
    held, real = [], cli.httpx.get
    monkeypatch.setattr(cli.httpx, "get", lambda url, timeout=None: held.append((url[-4:], bool(job_lock.holders()))) or real(url, timeout=timeout))
    ready, building = {"idle": True, "reasons": []}, {"idle": False, "reasons": ["job lock rcdata_build held by pid 7"]}
    seams["idle"] = [ready, building, ready]
    asleep = []
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: asleep.append(job_lock.holders())))
    assert cli.main(["news-reading"]) == 0 and len(seams["posts"]) == 1
    assert asleep == [[]]                                  # the build may hold a reader that needs the turn
    assert held == [("idle", False), ("idle", True), ("idle", True), ("b/j1", True)]


def test_a_dashboard_that_is_away_is_waited_for_without_the_turn(seams, monkeypatch, capsys):
    """A deploy restarts it for minutes, and the SEC reader stood still beside it (#3390)."""
    from revenuechaser.core import job_lock
    real, lost, asleep = cli.httpx.get, [2], []

    def get(url, timeout=None):
        if job_lock.holders() and lost[0]:
            lost[0] -= 1
            raise httpx.ConnectError("refused")
        return real(url, timeout=timeout)
    monkeypatch.setattr(cli.httpx, "get", get)
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: asleep.append(job_lock.holders())))
    assert cli.main(["news-reading"]) == 0 and len(seams["posts"]) == 1 and asleep == [[], []]
    lost[0] = 10**9
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news-reading", 0.2)
    capsys.readouterr()
    assert cli.main(["news-reading"]) != 0 and _line(capsys)["status"] == "dashboard_down" and len(seams["posts"]) == 1
    # the reader takes the turn during the wait, so the last look finds no turn: the reason is still the dashboard
    reader = job_lock.acquire("evren_turn")
    lost[0], taken = 10**9, []

    def sleep(seconds):
        if not taken:
            taken.append(reader.__enter__())
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=time.monotonic, sleep=sleep))
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news-reading", 2)
    assert cli.main(["news-reading"]) != 0 and taken == [True] and _line(capsys)["status"] == "dashboard_down"
    reader.__exit__(None, None, None)
    # back after one failed look, and the reader asks to the end: EVREN stood in the way, not the dashboard
    reader, lost[0], taken[:] = job_lock.acquire("evren_turn"), 1, []
    assert cli.main(["news-reading"]) == cli.EXIT_NOT_READY and taken == [True] and _line(capsys)["status"] == "not_ready"
    reader.__exit__(None, None, None)


def test_a_news_job_whose_writers_are_both_elsewhere_takes_no_turn(seams, monkeypatch):
    from revenuechaser.core import job_lock, llm_jobs
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("deepseek", "m"))
    monkeypatch.setattr(llm_jobs, "backup", lambda job: None)
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news-reading", 0.5)
    with job_lock.acquire("evren_turn") as got:
        assert got and cli.main(["news-reading"]) == 0
    assert seams["form"] == {"mode": "fetch"}


def test_a_news_job_holds_evrens_turn_while_it_runs_and_waits_for_it(seams, monkeypatch, capsys):
    """28 Dec 2026: the SEC reader held EVREN for an hour, so the 20:50 and 21:50 labels and the 21:20 reading were skipped."""
    from revenuechaser.core import job_lock
    held = []
    ask = cli._ask
    monkeypatch.setattr(cli, "_ask", lambda *a: held.append([n for n, _ in job_lock.holders()]) or ask(*a))
    assert cli.main(["news-sentiment"]) == 0 and cli.main(["swing"]) == 0
    assert held == [["evren_turn"], []]
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news-sentiment", 0)
    with job_lock.acquire("evren_turn") as got:
        assert got and cli.main(["news-sentiment"]) == cli.EXIT_NOT_READY
    assert _line(capsys)["status"] == "not_ready" and len(held) == 2


@pytest.mark.parametrize("ready, form", [(True, {"mode": "fetch", "evren_busy": "1"}), (False, None)])
def test_a_news_job_with_a_ready_backup_does_not_wait_for_evrens_turn(seams, monkeypatch, capsys, ready, form):
    """avo, 28 Dec 2026 23:14: while EVREN is busy, News may be read by the DeepSeek API."""
    from revenuechaser.core import job_lock
    asked = []
    monkeypatch.setattr(cli.llm_backup, "instead_of_evren", lambda job: asked.append(job) or ready)
    monkeypatch.setattr(cli, "BACKUP_WAIT_S", 0.0)
    monkeypatch.setitem(cli._BOARD_WAIT_S, "news-reading", 0.5)
    with job_lock.acquire("evren_turn") as got:
        assert got and cli.main(["news-reading"]) == (0 if ready else cli.EXIT_NOT_READY)
    assert seams.get("form") == form and asked == ["news.reading"]
    assert cli.main(["news-reading"]) == 0 and seams["form"] == {"mode": "fetch"}      # a free turn: the main writer


def test_the_news_routes_hand_the_busy_word_to_the_job(monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    sent = []
    monkeypatch.setattr(dashboard, "_submit", lambda module, params: sent.append((module, params)) or ("", 202))
    monkeypatch.setattr(dashboard, "_busy", lambda *a: None)
    client = panel_test_client(dashboard.app)
    for route in ("news_reading", "news_sentiment"):
        client.post(f"/run/{route}", data={"mode": "fetch", "evren_busy": "1"})
        client.post(f"/run/{route}", data={"mode": "fetch"})
    assert [(m, p["evren_busy"]) for m, p in sent] == [
        ("news_reading", True), ("news_reading", False), ("news_sentiment", True), ("news_sentiment", False)]


@pytest.mark.parametrize("board", ["rotation", "earnings"])
def test_sector_rotation_and_earnings_radar_fetch_on_their_own_routes(seams, capsys, board):
    """avo 18 Nov 2026: the two boards that only had a button get the same nightly task, on the dashboard's routes."""
    assert cli.main([board]) == 0
    assert seams["posts"] == [(f"http://127.0.0.1:8000/run/{board}", {"X-RC-Panel": "cli"})]


def test_lifecycle_scans_its_own_route_after_the_session_s_bar(seams, monkeypatch, capsys):
    """avo 25 Dec 2026 (#65): the scan freezes the day's list, so it waits for that day's bar like the other boards."""
    assert cli.main(["lifecycle"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/module_lifecycle", {"X-RC-Panel": "cli"})]
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)
    assert cli.main(["lifecycle"]) == cli.EXIT_NOT_READY and len(seams["posts"]) == 1


def test_chart_setups_scans_its_own_route_after_the_session_s_bar(seams, monkeypatch, capsys):
    """#68: a list of yesterday's session would stand as today's, so it waits for the day's bar like the other boards."""
    assert cli.main(["chart-setups"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/module_chart_setups", {"X-RC-Panel": "cli"})]
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)
    assert cli.main(["chart-setups"]) == cli.EXIT_NOT_READY and len(seams["posts"]) == 1


def _at(monkeypatch, hour: int, minute: int) -> None:
    """Monday 28 December 2026 at that UTC time, an hour behind Amsterdam."""
    monkeypatch.setattr(cli.calendar, "_now", lambda: datetime(2026, 12, 28, hour, minute, tzinfo=timezone.utc))


def test_the_daily_record_looks_for_the_bar_again_and_a_boards_fetch_once(seams, monkeypatch, capsys):
    """#3125: the store can be idle before the session's prices are in, and a session without a record stays empty."""
    looks: list[bool] = []
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: looks.append(True) or len(looks) > 3)
    _at(monkeypatch, 13, 5)
    assert cli.main(["earnings-record"]) == 0 and len(looks) == 4 and len(seams["posts"]) == 1
    looks.clear()
    assert cli.main(["earnings"]) == cli.EXIT_NOT_READY and len(looks) == 1 and len(seams["posts"]) == 1


def test_the_daily_record_asks_again_after_a_refused_or_failed_job_and_a_boards_fetch_does_not(seams, monkeypatch, capsys):
    """#3125: the 14:00 call does not start while the first one runs, so nothing else would bring the day back."""
    answers = [_Resp(409, {"error": "busy"}), _Resp(202, {"job_id": "j1"}), _Resp(202, {"job_id": "j1"})]
    jobs = iter([{"status": "error", "error": "boom"}, {"status": "done"}])
    posts: list[str] = []
    monkeypatch.setattr(cli.httpx, "post", lambda url, **kw: posts.append(url) or answers[len(posts) - 1])
    monkeypatch.setattr(cli.httpx, "get", lambda url, **kw: _Resp(200, {"idle": True} if url.endswith("/api/idle")
                                                                  else {"job": next(jobs)}))
    _at(monkeypatch, 13, 10)
    assert cli.main(["earnings-record"]) == 0 and len(posts) == 3
    posts.clear()
    assert cli.main(["earnings"]) == 1 and len(posts) == 1


def test_a_daily_record_that_failed_until_new_yorks_open_is_a_failure(seams, monkeypatch, capsys):
    seams["job"] = {"status": "error", "error": "boom"}
    _at(monkeypatch, 14, 20)
    monkeypatch.setattr(cli.time, "sleep", lambda s: _at(monkeypatch, 14, 31))
    assert cli.main(["earnings-record"]) == 1 and len(seams["posts"]) == 1


def test_a_daily_record_stopped_by_hand_is_not_asked_for_again(seams, monkeypatch, capsys):
    seams["job"] = {"status": "cancelled"}
    _at(monkeypatch, 13, 10)
    assert cli.main(["earnings-record"]) == 1 and len(seams["posts"]) == 1


def test_the_daily_record_stops_asking_at_new_yorks_open_or_its_deadline(seams, monkeypatch, capsys):
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)
    _at(monkeypatch, 14, 31)
    assert cli.main(["earnings-record"]) == cli.EXIT_NOT_READY and "session is open" in _line(capsys)["reason"]
    _at(monkeypatch, 14, 29)
    monkeypatch.setitem(cli._BOARD_WAIT_S, "earnings-record", -1)
    assert cli.main(["earnings-record"]) == cli.EXIT_NOT_READY and "no complete SPY bar" in _line(capsys)["reason"]
    assert seams["posts"] == []


def test_the_earnings_radars_daily_record_has_its_own_job_beside_the_boards_fetch(seams, monkeypatch, capsys):
    """#3125: the record writes no page, so it is no Fetch of the board, whose own timer stays avo's."""
    _at(monkeypatch, 11, 38)
    assert cli.main(["earnings-record"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/earnings_record", {"X-RC-Panel": "cli"})]
    by = {e.name: e for e in automations.REGISTRY}
    record, fetch = by["RC-Record-EarningsRadar"], by["RC-Fetch-EarningsRadar"]
    assert record.after == "RC-Fetch-SectorRotation" and record.chain_order_only and record.days == automations._WEEKDAYS and record.unit != fetch.unit
    hour, minute = (int(x) for x in record.time.split(":"))
    asks = cli._BOARD_WAIT_S["earnings-record"] // 60
    assert hour * 60 + minute + asks >= 15 * 60 + 25, "no second call starts while this one runs, so it asks to New York's open"
    assert record.chain_wait_minutes + asks + 30 < record.settings.time_limit_minutes, "the unit's limit must not kill it"
    assert hour * 60 + minute + record.chain_wait_minutes < 14 * 60, "a Fetch that hangs must not take the whole time"
    assert record.tables_written == ("earnings_rule_record",) and record.time > by["RC-Fetch-ChartSetups"].time


def test_earnings_radar_runs_on_weekdays_only_after_sector_rotation():
    by = {e.name: e for e in automations.REGISTRY}
    rot, er = by["RC-Fetch-SectorRotation"], by["RC-Fetch-EarningsRadar"]
    assert er.days == automations._WEEKDAYS and not rot.days and rot.time < er.time


# ── #1255: the weekly Relatedness profiling run ──────────────────────────────

def test_the_relatedness_run_waits_for_the_store_rather_than_opening_it(seams, capsys):
    """The run that died on StoreLockedError now waits on /api/idle and then asks the dashboard, the one writer."""
    seams["idle"] = [{"idle": False, "reasons": ["another store process: pid 834460"]}, {"idle": True, "reasons": []}]
    assert cli.main(["relatedness"]) == 0
    assert seams["posts"] == [("http://127.0.0.1:8000/run/module_relatedness", {"X-RC-Panel": "cli"})]


def test_it_sends_the_cap_its_registry_row_used_to_pass_on_the_command_line(seams):
    """avo's 10 USD (2 Nov 2026), which counts only when the board's writer is DeepSeek."""
    assert cli.main(["relatedness"]) == 0
    assert seams["form"] == {"mode": "fetch", "usd_cap": "10"}


@pytest.mark.parametrize("board", ["swing", "relatedness", "portfolio"])
def test_each_board_posts_exactly_the_form_fields_its_route_takes(seams, board):
    """The cap belongs to the one row that had it, and only Portfolio's task says that nobody pressed (#1818); every
    other route takes its arguments from the board."""
    assert cli.main([board]) == 0
    assert seams["form"] == {"mode": "fetch", **cli.FORM.get(board, {})}
    assert cli.FORM["portfolio"] == {"scheduled": "1"}
    assert set(cli.FORM) == {"relatedness", "portfolio"}, "another board with a field needs its own words here"


def test_a_portfolio_without_its_key_is_not_a_failed_run(seams, monkeypatch, capsys):
    """#1818: the hourly task must not fail 24 times a day until the owner's key is set; another refusal still does."""
    refused = {"code": 400}
    monkeypatch.setattr(cli.httpx, "post", lambda *_a, **_k: _Resp(refused["code"], {"ok": False, "error": "no key"}))
    assert cli.main(["portfolio"]) == cli.EXIT_NOT_READY and _line(capsys)["error"] == "no key"
    assert cli.main(["swing"]) == 1
    refused["code"] = 409
    assert cli.main(["portfolio"]) == 1


def test_it_waits_for_no_session_bar(seams, monkeypatch):
    """Profiles are scored against each other, so there is no SPY bar to wait for -- and Sunday 22:15 has none."""
    monkeypatch.setattr(cli.ledger, "d01_has_session", lambda session, ticker: False)
    assert cli.main(["relatedness"]) == 0 and len(seams["posts"]) == 1


def test_a_store_busy_all_window_postpones_the_run_instead_of_failing_it(seams, monkeypatch, capsys):
    """Exit 3 is "nothing was written", which the Jobs board reads as neutral; exit 1 was a red weekly row."""
    monkeypatch.setitem(cli._BOARD_WAIT_S, "relatedness", -1)
    seams["idle"] = [{"idle": False, "reasons": ["another store process: pid 834460"]}]
    assert cli.main(["relatedness"]) == cli.EXIT_NOT_READY
    assert seams["posts"] == [] and "834460" in _line(capsys)["reason"]


def test_its_window_fits_inside_the_unit_s_four_hour_limit(seams):
    """life-rc-relatedness.service has TimeoutStartSec=4h: a longer wait would be killed mid-poll."""
    assert cli._WAIT_S < cli._BOARD_WAIT_S["relatedness"] < 4 * 3600


# ── 5 Dec 2026: the board Fetches wait for the day's prices build ────────────

def test_board_fetches_chain_on_the_prices_build_not_a_clock():
    """avo, 5 Dec 2026 (card "A: Prices 11:50, Fetch ardindan"): WRDS has a session only from 05:00 New York, so the
    prices build runs at 11:50 and each board Fetch waits for its run and goes only on exit 0 (Earnings Radar after
    the Sector Rotation Fetch). The wait covers the build's whole limit, so a slow build still goes first."""
    by = {e.name: e for e in automations.REGISTRY}
    prices = by["RC-Build-Prices"]
    fetches = [e for e in automations.REGISTRY if e.unit.startswith("life-rc-fetch-")
               and e.name.startswith("RC-Fetch-") and not e.hourly]     # Portfolio's report has no bar to wait for
    assert len(fetches) == 8
    for e in fetches:
        want = "RC-Fetch-SectorRotation" if e.name == "RC-Fetch-EarningsRadar" else "RC-Build-Prices"
        assert e.after == want, e.name
        assert not e.chain_order_only, e.name           # a Fetch needs the new bar: a failed build blocks it
        assert e.time > prices.time, e.name             # its timer is only the earliest start, after the build's
        assert e.chain_wait_minutes >= prices.settings.time_limit_minutes, e.name
    assert prices.time >= "11:00"                       # not before WRDS's 05:00 New York (due.EARLIEST_NY_HOUR)


class _Html(_Resp):
    def json(self):
        raise json.JSONDecodeError("Expecting value", "<!doctype html>", 0)


@pytest.mark.parametrize("where", ["idle", "job"])
def test_an_html_answer_is_one_outcome_line_not_a_traceback(seams, monkeypatch, capsys, where):
    """#2127: a 404 or 500 page where JSON was asked ends in the JSON outcome line and exit 1."""
    real = cli.httpx.get

    def get(url, timeout=None):
        if url.endswith("/api/idle" if where == "idle" else "/api/job/j1"):
            return _Html(500, None)
        return real(url, timeout=timeout)
    monkeypatch.setattr(cli.httpx, "get", get)
    monkeypatch.setattr(cli, "_WAIT_S", -1)             # before the deadline the page is waited out (#2655)
    monkeypatch.setattr(cli, "_JOB_S", 0.05)
    assert cli.main(["swing"]) == 1
    assert _line(capsys)["status"] == "dashboard_down"


# ── 22 Dec 2026: a dashboard restart during the wait does not cost the day's Fetch ──

def _away(monkeypatch, path: str, times: int) -> list[str]:
    """The dashboard refuses the first ``times`` questions to ``path``; returns the questions it refused."""
    real, refused = cli.httpx.get, []

    def get(url, timeout=None):
        if url.endswith(path) and len(refused) < times:
            refused.append(url)
            raise cli.httpx.ConnectError("[Errno 111] Connection refused")
        return real(url, timeout=timeout)
    monkeypatch.setattr(cli.httpx, "get", get)
    return refused


def test_a_restart_while_the_fetch_waits_is_waited_out(seams, monkeypatch, capsys):
    refused = _away(monkeypatch, "/api/idle", 2)
    assert cli.main(["rotation"]) == 0
    assert len(refused) == 2 and len(seams["posts"]) == 1 and _line(capsys)["status"] == "done"


def test_a_page_that_is_not_json_while_the_fetch_waits_is_waited_out(seams, monkeypatch, capsys):
    real, pages = cli.httpx.get, [_Html(502, None)]
    monkeypatch.setattr(cli.httpx, "get", lambda url, timeout=None: (
        pages.pop() if pages and url.endswith("/api/idle") else real(url, timeout=timeout)))
    assert cli.main(["rotation"]) == 0
    assert pages == [] and len(seams["posts"]) == 1 and _line(capsys)["status"] == "done"


def test_a_dashboard_still_away_at_the_deadline_is_down(seams, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_WAIT_S", -1)
    _away(monkeypatch, "/api/idle", 99)
    assert cli.main(["rotation"]) == 1
    assert seams["posts"] == [] and _line(capsys)["status"] == "dashboard_down"


def test_a_connection_lost_after_the_post_is_looked_at_again_and_never_posts_twice(seams, monkeypatch, capsys):
    refused = _away(monkeypatch, "/api/job/j1", 2)
    assert cli.main(["rotation"]) == 0
    assert len(refused) == 2 and len(seams["posts"]) == 1 and _line(capsys)["status"] == "done"
    monkeypatch.setattr(cli, "_WAIT_S", -1)
    monkeypatch.setattr(cli, "_JOB_S", 0.05)
    _away(monkeypatch, "/api/job/j1", 10**9)
    assert cli.main(["rotation"]) == 1
    assert len(seams["posts"]) == 2 and _line(capsys)["status"] == "dashboard_down"


def test_a_job_the_dashboard_no_longer_knows_ends_the_wait(seams, monkeypatch, capsys):
    """A restart loses its jobs: the run says so at once and does not hold EVREN's turn for the rest of its time."""
    real = cli.httpx.get
    monkeypatch.setattr(cli.httpx, "get", lambda url, timeout=None: (
        _Resp(404, {"ok": False, "error": "unknown job"}) if "/api/job/" in url else real(url, timeout=timeout)))
    monkeypatch.setattr(cli, "_WAIT_S", 0.2)
    monkeypatch.setattr(cli, "_JOB_S", 0.2)
    assert cli.main(["rotation"]) == 1 and _line(capsys)["status"] == "lost"


def test_a_restart_while_news_holds_its_turn_is_waited_out(seams, monkeypatch, capsys):
    """The second look at the store ended the run when a deploy restarted the dashboard just then."""
    real, looks = cli.httpx.get, []

    def get(url, timeout=None):
        if url.endswith("/api/idle"):
            looks.append(url)
            if len(looks) in (2, 3):                       # the first look is before the turn
                raise cli.httpx.ConnectError("[Errno 111] Connection refused")
        return real(url, timeout=timeout)
    monkeypatch.setattr(cli.httpx, "get", get)
    assert cli.main(["news-sentiment"]) == 0
    assert len(looks) == 4 and _line(capsys)["status"] == "done"
