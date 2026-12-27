"""The nightly chain rule of the automations registry (#129 slice E).

A chained entry (``after=<registry name>``) is still its own scheduled task with its own
not-before time. When it starts, ``run_task`` first waits for the predecessor's run of this night
(the run that started at or after the predecessor's last scheduled time) to exit 0; a failed,
missing or overdue predecessor run makes the step exit ``CHAIN_BLOCKED`` without running its
command. Nothing here touches a real scheduler or sleeps.
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import automations as A

AMS = ZoneInfo("Europe/Amsterdam")


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setattr(A.config, "OUTPUT_DIR", tmp_path)
    A.set_scheduler(None)
    yield
    A.set_scheduler(None)


PRED = A.AutomationEntry(name="RC-Pred", label="pred", args=("-c", "pass"), time="22:35", description="d")
SUCC = A.AutomationEntry(name="RC-Succ", label="succ", args=("-c", "print('step ran')"), time="23:00",
                         description="d", after="RC-Pred", chain_wait_minutes=30)


@pytest.fixture
def chain(monkeypatch):
    monkeypatch.setattr(A, "_BY_NAME", {PRED.name: PRED, SUCC.name: SUCC})
    PRED.log_path.parent.mkdir(parents=True, exist_ok=True)
    return PRED, SUCC


def _ams(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=AMS)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _pred_log(*runs):
    """``runs``: (start, end or None, rc or None) in Amsterdam time."""
    lines = []
    for start, end, rc in runs:
        lines.append(f"=== {_iso(start)} start RC-Pred\nsome output\n")
        if end is not None:
            lines.append(f"=== {_iso(end)} exit {rc}\n")
    PRED.log_path.write_text("".join(lines), encoding="utf-8")


class Clock:
    """A fake clock; ``sleep`` advances it and runs an optional hook (the other process)."""

    def __init__(self, start, hook=None, max_sleeps=1000):
        self.now, self.hook, self.sleeps, self.max = start, hook, 0, max_sleeps

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps += 1
        if self.sleeps > self.max:
            raise AssertionError("the chain wait never gave up")
        self.now += timedelta(seconds=seconds)
        if self.hook:
            self.hook(self)


# --- registry ---------------------------------------------------------------

def test_a_chained_schedule_names_its_predecessor():
    assert SUCC.schedule == "daily 23:00 (local), after RC-Pred"
    assert A.static_row(SUCC)["after"] == "RC-Pred"




def test_the_shipped_registry_passes_the_chain_check():
    A.check_chain(A.REGISTRY)


def test_the_chain_check_runs_on_import():
    src = Path(A.__file__).read_text(encoding="utf-8")
    assert re.search(r"^check_chain\(REGISTRY\)$", src, re.M)


@pytest.mark.parametrize("step", ["22:35", "23:00", "00:30", "10:34"])
def test_a_step_due_up_to_12_hours_after_its_predecessor_is_accepted(step):
    A.check_chain((PRED, A.AutomationEntry(name="RC-Ok", label="o", args=(), time=step, description="d",
                                           after="RC-Pred")))


def test_a_step_chained_on_a_weekly_task_is_rejected():
    # #129 A1: chain_cutoff reads the predecessor's time as daily, so a step after a Saturday-only task
    # would find no run of "tonight" six days a week and exit CHAIN_BLOCKED by design.
    weekly = A.AutomationEntry(name="RC-Weekly", label="w", args=(), time="10:00", description="d",
                               days=("Saturday",))
    step = A.AutomationEntry(name="RC-After", label="a", args=(), time="10:30", description="d", after="RC-Weekly")
    with pytest.raises(ValueError, match="weekly"):
        A.check_chain((weekly, step))


def test_a_weekday_step_may_follow_a_daily_task():
    A.check_chain((PRED, A.AutomationEntry(name="RC-Wd", label="w", args=(), time="23:00", description="d",
                                           after="RC-Pred", days=("Monday", "Friday"))))


def test_the_default_wait_is_the_one_the_doc_states():
    default = A.AutomationEntry.__dataclass_fields__["chain_wait_minutes"].default
    assert default == 120
    doc = (Path(A.__file__).resolve().parents[1] / "docs" / "data_health.md").read_text(encoding="utf-8")
    assert f"`chain_wait_minutes` (default {default})" in doc


@pytest.mark.parametrize("bad,why", [
    ((SUCC,), "unknown"),
    ((SUCC, PRED), "earlier"),
    ((PRED, A.AutomationEntry(name="RC-Self", label="s", args=(), time="23:00", description="d",
                              after="RC-Self")), "itself"),
    ((PRED, A.AutomationEntry(name="RC-Long", label="l", args=(), time="23:00", description="d",
                              after="RC-Pred", chain_wait_minutes=240)), "time limit"),
    ((PRED, A.AutomationEntry(name="RC-Zero", label="z", args=(), time="23:00", description="d",
                              after="RC-Pred", chain_wait_minutes=0)), "positive"),
    # Clock order: a step due before its predecessor in the night would be released by last night's run.
    ((PRED, A.AutomationEntry(name="RC-Early", label="e", args=(), time="22:00", description="d",
                              after="RC-Pred")), "clock"),
    ((PRED, A.AutomationEntry(name="RC-Noon", label="n", args=(), time="10:35", description="d",
                              after="RC-Pred")), "clock"),
])
def test_a_broken_chain_is_rejected(bad, why):
    with pytest.raises(ValueError, match=why):
        A.check_chain(bad)


# --- the cutoff: the predecessor's last scheduled time ---------------------------------

@pytest.mark.parametrize("now,expected", [
    (_ams(2026, 10, 9, 23, 0), _ams(2026, 10, 9, 22, 35)),    # the step's own 23:00 start
    (_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 35)),   # exactly at the predecessor's time
    (_ams(2026, 10, 10, 7, 0), _ams(2026, 10, 9, 22, 35)),    # catch-up after a sleeping night
    (_ams(2026, 10, 9, 20, 0), _ams(2026, 10, 8, 22, 35)),    # a manual run before tonight's bars
    (_ams(2026, 10, 25, 23, 0), _ams(2026, 10, 25, 22, 35)),  # CET again after the DST change
])
def test_cutoff_is_the_last_local_scheduled_time(now, expected):
    got = A.chain_cutoff("22:35", now.astimezone(timezone.utc), tz=AMS)
    assert got == expected
    assert got.utcoffset() == expected.utcoffset()


def test_cutoff_uses_local_time_not_utc():
    # 22:35 Amsterdam in summer is 20:35 UTC; a UTC reading of "22:35" would be two hours late.
    got = A.chain_cutoff("22:35", datetime(2026, 10, 9, 21, 0, tzinfo=timezone.utc), tz=AMS)
    assert got.astimezone(timezone.utc) == datetime(2026, 10, 9, 20, 35, tzinfo=timezone.utc)


# --- reading the predecessor's log -------------------------------------------------------

def test_last_run_reads_running_finished_and_missing(chain):
    assert A.last_run(PRED.log_path) is None
    _pred_log((_ams(2026, 10, 8, 22, 35), _ams(2026, 10, 8, 23, 0), 0), (_ams(2026, 10, 9, 22, 35), None, None))
    r = A.last_run(PRED.log_path)
    assert r.start == _ams(2026, 10, 9, 22, 35) and r.end is None and r.rc is None
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 23, 5), 1))
    r = A.last_run(PRED.log_path)
    assert r.end == _ams(2026, 10, 9, 23, 5) and r.rc == 1


def test_the_last_footer_of_a_run_decides_it(chain):
    # A child line shaped like a footer must not decide the run: run_task writes the real footer last.
    PRED.log_path.write_text(
        f"=== {_iso(_ams(2026, 10, 9, 22, 35))} start RC-Pred\n"
        f"=== {_iso(_ams(2026, 10, 9, 22, 36))} exit 0\n"
        f"=== {_iso(_ams(2026, 10, 9, 22, 50))} exit 1\n", encoding="utf-8")
    r = A.last_run(PRED.log_path)
    assert r.rc == 1 and r.end == _ams(2026, 10, 9, 22, 50)


# --- the wait ---------------------------------------------------------------------------

def test_tonights_success_lets_the_step_run_at_once(chain):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 58), 0))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    ok, line = A.wait_for_chain(SUCC, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and c.sleeps == 0 and "RC-Pred exit 0" in line


def test_last_nights_success_does_not_count_and_the_wait_gives_up(chain):
    _pred_log((_ams(2026, 10, 8, 22, 35), _ams(2026, 10, 8, 22, 58), 0))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    ok, line = A.wait_for_chain(SUCC, clock=c, sleep=c.sleep, tz=AMS)
    assert not ok and "has not succeeded since" in line and "waited 30 min" in line
    assert c.now - _ams(2026, 10, 9, 23, 0) >= timedelta(minutes=30)


@pytest.mark.parametrize("rc", [1, A.CHAIN_BLOCKED])
def test_a_failed_or_blocked_predecessor_blocks_at_once(chain, rc):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 40), rc))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    ok, line = A.wait_for_chain(SUCC, clock=c, sleep=c.sleep, tz=AMS)
    assert not ok and c.sleeps == 0 and f"RC-Pred exit {rc}" in line


def test_a_running_predecessor_is_waited_for(chain):
    start = _ams(2026, 10, 9, 22, 35)
    _pred_log((start, None, None))

    def finish_after_ten_minutes(c):
        if c.now >= _ams(2026, 10, 9, 23, 10) and A.last_run(PRED.log_path).rc is None:
            _pred_log((start, c.now, 0))

    c = Clock(_ams(2026, 10, 9, 23, 0), hook=finish_after_ten_minutes)
    ok, line = A.wait_for_chain(SUCC, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and c.sleeps >= 10 and "RC-Pred exit 0" in line


def test_a_predecessor_that_has_not_started_yet_is_waited_for(chain):
    # Both tasks catch up when a sleeping PC wakes; the step may start a moment before the predecessor.
    _pred_log((_ams(2026, 10, 8, 22, 35), _ams(2026, 10, 8, 22, 58), 0))
    t0 = _ams(2026, 10, 10, 7, 0)

    def predecessor_catches_up(c):
        if c.now >= t0 + timedelta(minutes=2):
            _pred_log((_ams(2026, 10, 8, 22, 35), _ams(2026, 10, 8, 22, 58), 0),
                      (t0 + timedelta(minutes=1), c.now, 0))

    c = Clock(t0, hook=predecessor_catches_up)
    ok, _ = A.wait_for_chain(SUCC, clock=c, sleep=c.sleep, tz=AMS)
    assert ok


# --- order only (the night builds, avo 5 Dec 2026) -------------------------------------------

ORDER = A.AutomationEntry(name="RC-Order", label="order", args=("-c", "print('step ran')"), time="23:00",
                          description="d", after="RC-Pred", chain_wait_minutes=30, chain_order_only=True)


@pytest.fixture
def order(monkeypatch):
    monkeypatch.setattr(A, "_BY_NAME", {PRED.name: PRED, ORDER.name: ORDER})
    PRED.log_path.parent.mkdir(parents=True, exist_ok=True)
    return PRED, ORDER


@pytest.mark.parametrize("rc", [0, 1, 3, A.CHAIN_BLOCKED])
def test_order_only_any_exit_of_tonights_run_releases_at_once(order, rc):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 40), rc))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and c.sleeps == 0 and f"RC-Pred exit {rc}" in line and "order only" in line


def test_order_only_a_running_predecessor_is_waited_for_until_it_ends(order):
    start = _ams(2026, 10, 9, 22, 35)
    _pred_log((start, None, None))

    def fail_after_twenty_minutes(c):
        if c.now >= _ams(2026, 10, 9, 23, 20) and A.last_run(PRED.log_path).rc is None:
            _pred_log((start, c.now, 1))

    c = Clock(_ams(2026, 10, 9, 23, 0), hook=fail_after_twenty_minutes)
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and c.now >= _ams(2026, 10, 9, 23, 20) and "RC-Pred exit 1" in line


def test_order_only_no_run_tonight_goes_on_after_the_short_grace(order):
    _pred_log((_ams(2026, 10, 8, 22, 35), _ams(2026, 10, 8, 22, 58), 0))   # last night's only
    t0 = _ams(2026, 10, 9, 23, 0)
    c = Clock(t0)
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and "has not run since" in line
    assert timedelta(minutes=A.ORDER_ONLY_START_GRACE_MIN) <= c.now - t0 < timedelta(minutes=ORDER.chain_wait_minutes)


def test_order_only_a_predecessor_still_running_at_the_deadline_releases(order):
    _pred_log((_ams(2026, 10, 9, 22, 35), None, None))
    t0 = _ams(2026, 10, 9, 23, 0)
    c = Clock(t0)
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and "still running after 30 min" in line and c.now - t0 >= timedelta(minutes=30)


def test_an_order_only_step_runs_its_command_after_a_failed_predecessor(order):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 40), 1))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    assert A.run_task(ORDER.name, clock=c, sleep=c.sleep, tz=AMS) == 0
    text = ORDER.log_path.read_text(encoding="utf-8")
    assert "chain: RC-Pred exit 1" in text and "step ran" in text and "blocked" not in text


# --- run_task -------------------------------------------------------------------------------

def test_a_blocked_step_does_not_run_its_command(chain, monkeypatch):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 40), 1))
    ran = []
    monkeypatch.setattr(A.subprocess, "run", lambda *a, **k: ran.append(a))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    assert A.run_task(SUCC.name, clock=c, sleep=c.sleep, tz=AMS) == A.CHAIN_BLOCKED
    assert ran == []
    text = SUCC.log_path.read_text(encoding="utf-8")
    assert "chain: blocked: RC-Pred exit 1" in text
    assert re.search(rf"=== \S+ exit {A.CHAIN_BLOCKED}\s*$", text)
    assert A.map_result(A.CHAIN_BLOCKED)[0] == "red"


def test_a_released_step_runs_its_command(chain):
    _pred_log((_ams(2026, 10, 9, 22, 35), _ams(2026, 10, 9, 22, 58), 0))
    c = Clock(_ams(2026, 10, 9, 23, 0))
    assert A.run_task(SUCC.name, clock=c, sleep=c.sleep, tz=AMS) == 0
    text = SUCC.log_path.read_text(encoding="utf-8")
    assert "chain: RC-Pred exit 0" in text and "step ran" in text
    assert text.index("chain:") < text.index("step ran")


@pytest.fixture
def prices(monkeypatch):
    """The prices build of Wed 23 Dec 2026, whose store ends on Monday: ``held`` is what the store and the staged pull
    hold, ``builds`` when each build ran, and a build serves what is staged."""
    from revenuechaser.core import ledger
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import base, secd
    held = {"store": date(2026, 12, 21), "staged": date(2026, 12, 21), "check": base.NO_DUCKDB_NOTE, "rc": 0}
    builds = []
    c = Clock(_ams(2026, 12, 23, 12, 26))

    def build(*_a, **_k):
        builds.append(c.now)
        c.now += timedelta(minutes=14)
        held["store"] = held["staged"]
        return A.subprocess.CompletedProcess([], held["rc"])
    monkeypatch.setattr(A.subprocess, "run", build)
    monkeypatch.setattr(ledger, "d01_has_session", lambda session, ticker: ticker == "SPY" and held["store"] >= session)
    monkeypatch.setattr(secd, "last_session", lambda as_of=None, years=2: held["staged"])
    monkeypatch.setattr(ops, "read_latest_check",
                        lambda dataset: {"dataset": dataset, "result": "skipped", "note": held["check"]})
    return held, builds, c


def test_a_prices_build_without_the_session_builds_again_once_the_late_pull_is_staged(prices):
    """#3072: on 23 Dec the build ended at 12:40 without the 22 Dec bars, staged at about 13:00. The board Fetches wait
    for this task's end, so they must not be let go before the second build."""
    held, builds, c = prices

    def staged_at_one(clock):
        if clock.now >= _ams(2026, 12, 23, 13, 0):
            held["staged"] = date(2026, 12, 22)
    c.hook = staged_at_one
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 2 and _ams(2026, 12, 23, 13, 0) <= builds[1] <= _ams(2026, 12, 23, 13, 6)
    text = A.entry(A.FETCH_AFTER_PRICES).log_path.read_text(encoding="utf-8")
    assert "2026-12-22 was staged after the build began; building again" in text and "2026-12-22 is in" in text
    assert len(re.findall(r"^=== \S+ exit ", text, re.M)) == 1, "one end, after the second build: it frees the Fetches"


def test_a_pull_that_is_still_being_staged_is_not_built(prices):
    """The price file is written first and the check row last; a build between the two takes nothing."""
    held, builds, c = prices
    held["check"] = None

    def staged(clock):
        if clock.now >= _ams(2026, 12, 23, 13, 0):
            held["staged"] = date(2026, 12, 22)
        if clock.now >= _ams(2026, 12, 23, 13, 20):
            from revenuechaser.rcdata.build import base
            held["check"] = base.NO_DUCKDB_NOTE
    c.hook = staged
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 2 and builds[1] >= _ams(2026, 12, 23, 13, 20)


def test_one_failed_look_does_not_end_the_wait(prices, monkeypatch):
    held, builds, c = prices
    from revenuechaser.rcdata import ops
    read, looks = ops.read_latest_check, []

    def flaky(dataset):
        looks.append(c.now)
        if len(looks) == 1:
            raise OSError("the ops store did not answer")
        return read(dataset)
    monkeypatch.setattr(ops, "read_latest_check", flaky)

    def staged_at_one(clock):
        if clock.now >= _ams(2026, 12, 23, 13, 0):
            held["staged"] = date(2026, 12, 22)
    c.hook = staged_at_one
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 2 and builds[1] >= _ams(2026, 12, 23, 13, 0)


def test_a_session_built_by_hand_meanwhile_ends_the_wait(prices):
    held, builds, c = prices
    held["check"] = None                    # a build that served the pull leaves no staged check row

    def by_hand(clock):
        if clock.now >= _ams(2026, 12, 23, 13, 0):
            held["store"] = date(2026, 12, 22)
    c.hook = by_hand
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 1 and c.now <= _ams(2026, 12, 23, 13, 6)


def test_a_prices_build_with_the_session_ends_at_once(prices):
    held, builds, c = prices
    held["staged"] = date(2026, 12, 22)
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 1 and c.sleeps == 0


def test_a_pull_that_never_comes_ends_the_wait_inside_the_tasks_own_limit(prices):
    _held, builds, c = prices
    t0 = c.now
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 1
    waited = c.now - t0
    assert timedelta(minutes=A.PRICES_LATE_MIN) <= waited <= timedelta(minutes=A.PRICES_LATE_MIN + 5)
    # the last build that may start still has its lock wait and half an hour before the unit's limit
    limit = A.entry(A.FETCH_AFTER_PRICES).settings.time_limit_minutes
    assert A.PRICES_LATE_MIN + A.BUILD_LOCK_WAIT_S // 60 + 30 <= limit


def test_a_session_the_build_cannot_serve_is_not_built_for_ever(prices, monkeypatch):
    held, builds, c = prices
    held["staged"] = date(2026, 12, 22)
    from revenuechaser.core import ledger
    monkeypatch.setattr(ledger, "d01_has_session", lambda *_a: False)
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 0
    assert len(builds) == 1 + A.PRICES_LATE_BUILDS


def test_a_failed_prices_build_looks_for_nothing(prices):
    held, builds, c = prices
    held["rc"] = 1
    assert A.run_task(A.FETCH_AFTER_PRICES, clock=c, sleep=c.sleep) == 1
    assert len(builds) == 1 and c.sleeps == 0


def test_an_unchained_task_never_reads_another_log(chain, monkeypatch):
    monkeypatch.setattr(A, "last_run", lambda *a, **k: pytest.fail("read a predecessor log"))
    assert A.run_task(PRED.name) == 0


@pytest.mark.skipif(not hasattr(__import__("time"), "tzset"), reason="needs time.tzset")
def test_without_a_zone_the_cutoff_follows_the_machine_clock(monkeypatch):
    # What a real task uses (tz=None): the machine's own zone, DST included.
    import time
    old = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "Europe/Amsterdam")
    time.tzset()
    try:
        got = A.chain_cutoff("22:35", datetime(2026, 10, 25, 22, 0, tzinfo=timezone.utc))  # 23:00 CET
        assert got.astimezone(timezone.utc) == datetime(2026, 10, 25, 21, 35, tzinfo=timezone.utc)
        got = A.chain_cutoff("22:35", datetime(2026, 10, 9, 21, 0, tzinfo=timezone.utc))   # 23:00 CEST
        assert got.astimezone(timezone.utc) == datetime(2026, 10, 9, 20, 35, tzinfo=timezone.utc)
        # A catch-up the morning after the change: last night's 22:35 was still CEST.
        got = A.chain_cutoff("22:35", datetime(2026, 10, 25, 6, 0, tzinfo=timezone.utc))   # 07:00 CET
        assert got.astimezone(timezone.utc) == datetime(2026, 10, 24, 20, 35, tzinfo=timezone.utc)
        # After local midnight the UTC date is still yesterday's; a 00:30 step is today's.
        got = A.chain_cutoff("00:30", datetime(2026, 10, 9, 23, 0, tzinfo=timezone.utc))   # 01:00 CEST
        assert got.astimezone(timezone.utc) == datetime(2026, 10, 9, 22, 30, tzinfo=timezone.utc)
    finally:
        if old is None:
            monkeypatch.delenv("TZ", raising=False)
        else:
            monkeypatch.setenv("TZ", old)
        time.tzset()
