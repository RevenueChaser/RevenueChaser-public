"""The night chain's waits (B28: #2182, #2267 NC1-F2).

An order-only step waits for a predecessor run started by hand before its time while that run is still going and
younger than the predecessor's limit; the Earnings Radar Fetch waits for the Sector Rotation Fetch's whole limit.
Nothing here touches a real scheduler or sleeps.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import automations as A

AMS = ZoneInfo("Europe/Amsterdam")

PRED = A.AutomationEntry(name="RC-Pred", label="pred", args=("-c", "pass"), time="22:35", description="d",
                         settings=A.TaskSettings(time_limit_minutes=120))
ORDER = A.AutomationEntry(name="RC-Order", label="order", args=("-c", "print('step ran')"), time="23:00",
                          description="d", after="RC-Pred", chain_wait_minutes=60, chain_order_only=True)


@pytest.fixture(autouse=True)
def order(tmp_path, monkeypatch):
    monkeypatch.setattr(A.config, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(A, "_BY_NAME", {PRED.name: PRED, ORDER.name: ORDER})
    A.set_scheduler(None)
    PRED.log_path.parent.mkdir(parents=True, exist_ok=True)
    yield
    A.set_scheduler(None)


def _ams(h, mi):
    return datetime(2026, 10, 9, h, mi, tzinfo=AMS)


def _pred_log(start, end=None, rc=None):
    text = f"=== {start.astimezone(timezone.utc).isoformat(timespec='seconds')} start RC-Pred\nsome output\n"
    if end is not None:
        text += f"=== {end.astimezone(timezone.utc).isoformat(timespec='seconds')} exit {rc}\n"
    PRED.log_path.write_text(text, encoding="utf-8")


class Clock:
    """A fake clock; ``sleep`` advances it and runs an optional hook (the other process)."""

    def __init__(self, start, hook=None):
        self.now, self.hook, self.sleeps = start, hook, 0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps += 1
        assert self.sleeps < 1000, "the chain wait never gave up"
        self.now += timedelta(seconds=seconds)
        if self.hook:
            self.hook(self)


def test_an_order_only_step_waits_for_a_hand_started_predecessor_still_running():
    start = _ams(21, 50)                       # pressed by hand before the 22:35 time, no footer yet
    _pred_log(start)

    def ends_at_twenty_past(c):
        if c.now >= _ams(23, 20) and A.last_run(PRED.log_path).rc is None:
            _pred_log(start, c.now, 0)

    c = Clock(_ams(23, 0), hook=ends_at_twenty_past)
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and c.now >= _ams(23, 20), line
    assert "has not run since" not in line


def test_a_hand_started_run_past_the_predecessor_limit_does_not_hold_the_step():
    _pred_log(_ams(20, 0))                     # no footer, 180 min before the step: past the 120 min limit, dead
    t0 = _ams(23, 0)
    c = Clock(t0)
    ok, line = A.wait_for_chain(ORDER, clock=c, sleep=c.sleep, tz=AMS)
    assert ok and "has not run since" in line
    assert c.now - t0 < timedelta(minutes=10)


def test_the_earnings_wait_covers_the_rotation_fetch_limit():
    rotation = next(e for e in A.REGISTRY if e.name == "RC-Fetch-SectorRotation")
    earnings = next(e for e in A.REGISTRY if e.after == rotation.name)
    assert A.EARNINGS_CHAIN_WAIT_MIN >= A.FETCH_LIMIT_MIN == rotation.settings.limit_minutes
    assert earnings.chain_wait_minutes == A.EARNINGS_CHAIN_WAIT_MIN
