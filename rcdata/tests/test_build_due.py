"""The builder queues what is due (``rcdata/build/due.py``): ``run`` without ``--dataset`` first enqueues every
dataset that ``dataset_schedule`` and its last check make due, at most one request per dataset (``ops.enqueue_once``),
and never a paused one. No provider call: every test stops at the queue or replaces ``base.run_request``."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import DATASETS, due
from revenuechaser.rcdata.build import __main__ as cli

pytestmark = pytest.mark.usefixtures("kinds_full")

MS, UW = "market_series", "uw/spot_expiry_strike"
# Tue 27 Oct 2026: 11:00 New York (the session open, Monday is the latest complete one) and 18:00 (Tuesday complete).
TUE_MORNING = datetime(2026, 10, 27, 15, 0, tzinfo=timezone.utc)
TUE_EVENING = datetime(2026, 10, 27, 22, 0, tzinfo=timezone.utc)
WED_MORNING = datetime(2026, 10, 28, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def market_only(monkeypatch):
    """These tests are about the two market datasets' due rule; the spine's datasets (PR 5) are left out."""
    from revenuechaser.rcdata import build
    only = {k: v for k, v in build.DATASETS.items() if k in (MS, UW)}
    monkeypatch.setattr(build, "DATASETS", only)
    monkeypatch.setitem(globals(), "DATASETS", only)


@pytest.fixture
def clock(monkeypatch):
    def set_to(when: datetime) -> None:
        monkeypatch.setattr(calendar, "_now", lambda: when)
    set_to(TUE_EVENING)
    return set_to


def _queue() -> list[dict]:
    return [{c: r[c] for c in ("dataset", "requested_by", "params", "status")} for r in ops.rows("build_requests")]


def _checked(dataset: str, result: str = "changed", *, as_of: str | None = None, checked_on: str | None = None):
    nxt = calendar.next_trading_day(date.fromisoformat(as_of)).isoformat() if as_of else None
    ops.record_check(dataset, result, source_as_of=as_of, next_check_due=nxt, checked_on=checked_on)


# ── The due rule ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_dataset_never_built_is_due_and_queued_by_the_schedule(clock):
    out = due.enqueue_due()
    assert {name for name, _, rid, _ in out if rid} == set(DATASETS)
    rows = _queue()
    assert sorted(r["dataset"] for r in rows) == sorted(DATASETS)
    assert all(r["requested_by"] == "schedule" and r["params"] is None and r["status"] == "queued" for r in rows)


def test_two_overlapping_passes_queue_each_due_dataset_once(clock):
    due.enqueue_due()
    second = due.enqueue_due()
    assert all(rid is None and not error for _, _, rid, error in second)
    assert len(_queue()) == len(DATASETS)


def test_a_paused_dataset_is_not_queued(clock):
    ops.schedule_pause(MS, by="settings")
    due.enqueue_due()
    assert [r["dataset"] for r in _queue()] == [UW]
    ops.schedule_resume(MS)
    due.enqueue_due()
    assert sorted(r["dataset"] for r in _queue()) == sorted([UW, MS])


def test_daily_is_due_once_the_datasets_own_as_of_reaches_the_next_check_day(clock):
    _checked(MS, as_of="2026-10-26")                       # Monday's session in: next check Tue
    _checked(UW, as_of="2026-10-26")
    clock(TUE_MORNING)                                     # Tuesday's session not complete yet
    assert due.is_due(DATASETS[MS])[0] is False
    assert due.is_due(DATASETS[UW])[0] is False
    clock(TUE_EVENING)                                     # Tuesday complete: both are due the same evening
    assert due.is_due(DATASETS[UW])[0] is True
    assert due.is_due(DATASETS[MS])[0] is True
    due.enqueue_due()
    assert sorted(r["dataset"] for r in _queue()) == sorted([MS, UW])


def test_the_series_take_fridays_close_on_friday_evening_not_monday(clock):
    # #643 F4: with "today in New York" as the as-of, Friday's close reached the series only on Monday.
    _checked(MS, as_of="2026-10-29")                       # Thursday's session in: next check Fri 30
    clock(datetime(2026, 10, 30, 22, 0, tzinfo=timezone.utc))
    assert DATASETS[MS].default_as_of() == date(2026, 10, 30)
    assert due.is_due(DATASETS[MS])[0] is True
    _checked(MS, as_of="2026-10-30")                       # Friday's run done: next check Mon 2 Nov
    clock(datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc))
    assert DATASETS[MS].default_as_of() == date(2026, 10, 30)   # Saturday still names Friday's close
    clock(datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc))
    assert due.is_due(DATASETS[MS])[0] is False            # Monday's session not complete: no morning refetch


def test_a_failed_or_skipped_last_check_is_due_again(clock):
    _checked(MS, "failed", as_of="2026-10-27")             # a failed run still carries a next check day
    assert due.is_due(DATASETS[MS]) == (True, "the last check failed")
    _checked(UW, "skipped")                                # a day cap or a pause: nothing was fetched
    assert due.is_due(DATASETS[UW]) == (True, "the last check was skipped")


def test_a_check_with_no_next_day_is_due_again_once_the_as_of_moves_on(clock):
    # base.next_due() is None past core/calendar.py's table (2028): the series must not then run every hour.
    ops.record_check(MS, "changed", source_as_of="2026-10-27", next_check_due=None)
    assert due.is_due(DATASETS[MS]) == (False, "no next session known; ran for 2026-10-27")
    clock(WED_MORNING)                                     # Wednesday not complete: still Tuesday's as-of
    assert due.is_due(DATASETS[MS]) == (False, "no next session known; ran for 2026-10-27")
    clock(datetime(2026, 10, 28, 22, 0, tzinfo=timezone.utc))
    assert due.is_due(DATASETS[MS]) == (True, "no next session known; as-of 2026-10-28 is newer")
    ops.record_check(UW, "changed", source_as_of=None, next_check_due=None)
    assert due.is_due(DATASETS[UW]) == (True, "the last check names no as-of")


@pytest.mark.parametrize("cadence, days, expect", [("weekly", 6, False), ("weekly", 7, True),
                                                   ("monthly", 29, False), ("monthly", 30, True)])
def test_weekly_and_monthly_count_days_since_the_last_check(clock, cadence, days, expect):
    ops.schedule_set(MS, cadence, None)
    on = date.fromordinal(calendar.today_ny().toordinal() - days).isoformat()
    _checked(MS, as_of=on, checked_on=on)
    assert due.is_due(DATASETS[MS])[0] is expect


def test_an_unknown_cadence_reads_as_daily(clock):
    ops.schedule_set(MS, "yearly", None)
    _checked(MS, as_of="2026-10-27")
    assert due.is_due(DATASETS[MS])[0] is False
    clock(datetime(2026, 10, 28, 22, 0, tzinfo=timezone.utc))      # Wednesday complete
    assert due.is_due(DATASETS[MS])[0] is True


@pytest.mark.parametrize("minutes, expect", [(54, False), (55, True), (180, True)])
def test_hourly_counts_minutes_since_the_last_run_started(clock, minutes, expect):
    # #643 F1: the start of the run behind the last check, not its finish, so a ten-minute run keeps every hour.
    ops.schedule_set(MS, "hourly", None)
    ops.start_run("r1", MS, "schedule")
    ops.record_check(MS, "changed", source_as_of="2026-10-27", run_id="r1")
    started = ops.run_started_at("r1")
    clock(datetime.fromtimestamp(started + minutes * 60, timezone.utc))
    assert due.is_due(DATASETS[MS]) == (expect, f"hourly: last run started {minutes} min ago")


def test_hourly_with_no_run_behind_the_check_is_due(clock):
    ops.schedule_set(MS, "hourly", None)
    _checked(MS, as_of="2026-10-27")
    assert due.is_due(DATASETS[MS]) == (True, "hourly: the last check names no run")


def test_the_schedule_next_due_holds_a_dataset_until_that_day(clock):
    ops.schedule_set(UW, "daily", "2026-10-28")
    assert due.is_due(DATASETS[UW]) == (False, "held until 2026-10-28")
    clock(WED_MORNING)
    assert due.is_due(DATASETS[UW])[0] is True             # never built, and the hold has passed


def test_one_dataset_whose_due_check_raises_does_not_stop_the_others(clock, monkeypatch):
    monkeypatch.setattr(DATASETS[UW], "default_as_of", lambda: (_ for _ in ()).throw(ValueError("past the table")))
    _checked(UW, as_of="2026-10-26")
    out = {name: (reason, rid, error) for name, reason, rid, error in due.enqueue_due()}
    assert out[UW][1] is None and "past the table" in out[UW][0] and out[UW][2] is True
    assert out[MS][2] is False
    assert [r["dataset"] for r in _queue()] == [MS]


def _busy_errors():
    import sqlite3

    import redis
    return [sqlite3.OperationalError, redis.ConnectionError, redis.TimeoutError]


@pytest.mark.parametrize("busy", _busy_errors())
def test_a_locked_ops_file_while_queueing_one_dataset_does_not_stop_the_others(busy, clock, monkeypatch):
    """A locked ops.sqlite, or a Redis that does not answer (Order 3), is the same: that dataset waits."""
    real = ops.enqueue_once

    def locked_for_uw(name, params=None, *, by):
        if name == UW:
            raise busy("database is locked")
        return real(name, params, by=by)
    monkeypatch.setattr(ops, "enqueue_once", locked_for_uw)
    out = {name: (reason, rid, error) for name, reason, rid, error in due.enqueue_due()}
    assert out[UW] == ("due (never built), not queued: ops store busy: database is locked", None, True)
    assert out[MS][1] is not None and out[MS][2] is False
    assert [r["dataset"] for r in _queue()] == [MS]


# ── The CLI ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def ran(monkeypatch):
    from revenuechaser.rcdata.build import base
    seen = []

    def fake(req, **kw):
        seen.append(req)
        ops.record_check(req["dataset"], "unchanged", source_as_of="2026-10-27", next_check_due="2026-10-28")
        ops.finish_request(req["id"], "done")
        return ops.latest_check(req["dataset"])
    monkeypatch.setattr(base, "run_request", fake)
    # No ``kind_fetch_hours`` row here: every hour takes every kind. The hours are test_store_split's.
    return seen


def test_run_once_queues_and_runs_what_is_due_and_skips_the_paused(clock, ran, capsys):
    ops.schedule_pause(UW, by="settings")
    assert cli.main(["run", "--once"]) == 0
    assert [(r["dataset"], r["requested_by"]) for r in ran] == [(MS, "schedule")]
    err = capsys.readouterr().err
    assert f"{MS}: due (never built), queued as request" in err and f"{UW}: not due (paused" in err
    assert cli.main(["run", "--once"]) == 0                # the run is in: nothing due an hour later
    assert len(ran) == 1


def test_run_once_with_a_dataset_queues_nothing_else(clock, ran):
    assert cli.main(["run", "--once", "--dataset", MS]) == 0
    assert [r["dataset"] for r in ran] == [MS] and [r["dataset"] for r in _queue()] == [MS]


def test_a_due_step_error_fails_the_pass_after_the_queue_is_drained(clock, ran, monkeypatch, capsys):
    monkeypatch.setattr(DATASETS[UW], "default_as_of", lambda: (_ for _ in ()).throw(ValueError("past the table")))
    _checked(UW, as_of="2026-10-26")
    assert cli.main(["run", "--once"]) == 1
    assert [r["dataset"] for r in ran] == [MS]             # the queue is still drained
    assert f"{UW}: due check failed: ValueError: past the table" in capsys.readouterr().err


class _Dated:
    name, kind = "sec/nport", "ownership"


@pytest.mark.parametrize("when, checked, expect", [
    (datetime(2026, 10, 16, 1, 0, tzinfo=timezone.utc), "2026-07-15", True),     # 21:00 New York, 15 Oct
    (datetime(2026, 10, 15, 15, 0, tzinfo=timezone.utc), "2026-07-15", False),   # the 15th, by day: waits
    (datetime(2026, 10, 16, 1, 0, tzinfo=timezone.utc), "2026-10-15", False),    # checked after the date
    (datetime(2026, 10, 14, 1, 0, tzinfo=timezone.utc), "2026-07-15", False),    # before the date
    (datetime(2027, 1, 3, 1, 0, tzinfo=timezone.utc), "2026-10-15", False),      # last year's Oct date, checked
    (datetime(2026, 11, 2, 1, 0, tzinfo=timezone.utc), None, True),              # never built, at night
])
def test_a_dataset_with_check_dates_runs_at_night_after_each_date_once(clock, when, checked, expect):
    clock(when)
    if checked:
        _checked(_Dated.name, checked_on=checked)
    assert due.is_due(_Dated())[0] is expect


def test_a_failed_check_date_run_waits_for_the_next_night(clock):
    clock(datetime(2026, 10, 16, 1, 0, tzinfo=timezone.utc))          # 21:00 New York, 15 Oct
    _checked(_Dated.name, "failed", checked_on="2026-10-15")
    assert due.is_due(_Dated()) == (False, "failed today: again the next night")
    clock(datetime(2026, 10, 17, 1, 0, tzinfo=timezone.utc))
    assert due.is_due(_Dated())[0] is True


def test_a_dataset_with_an_earliest_hour_is_not_due_before_it_in_new_york(clock, monkeypatch):
    # avo 19 Nov 2026: the prices pull at 00:05 New York spent the day's one run on a Compustat snapshot that was
    # still a session short, so every board Fetch found no complete SPY bar (#881).
    assert due.EARLIEST_NY_HOUR == {"wrds/prices": 5}
    monkeypatch.setitem(due.EARLIEST_NY_HOUR, MS, 5)
    why = "waits for 05:00 New York (the source publishes a session's bar in the morning)"
    clock(datetime(2026, 10, 28, 5, 0, tzinfo=timezone.utc))        # 01:00 New York
    assert due.is_due(DATASETS[MS]) == (False, why)                 # never built, and still held
    assert (MS, f"not due ({why})", None, False) in due.enqueue_due()
    assert [r["dataset"] for r in _queue()] == [UW]
    clock(datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc))       # 06:00 New York
    assert due.is_due(DATASETS[MS])[0] is True


def test_the_fetch_pass_stages_a_full_source_and_leaves_a_full_request_for_the_build(clock, ran):
    """avo, 24 Nov 2026: the storage fetch never builds; a person's full Fetch waits for the storage build."""
    from revenuechaser.rcdata.build import base
    ops.enqueue(UW, None, by="cli")
    assert cli.main(["run", "--once", "--fetch-only"]) == 0
    assert [(r["dataset"], (r.get("params") or {}).get("no_duckdb")) for r in ran] == [(MS, True)]
    assert [r["dataset"] for r in _queue() if r["status"] == "queued"] == [UW]
    assert base.FETCH_ONLY_PASS is False                   # the pass's guard does not outlive it
    assert cli.main(["run", "--once", "--build-only"]) == 0
    assert [r["dataset"] for r in ran] == [MS, UW]          # the build drains the person's request
    assert [r for r in _queue() if r["status"] == "queued"] == []


def test_the_fetch_pass_stages_the_schedule_s_own_full_request(clock, ran, monkeypatch):
    """avo, 24 Nov 2026 ("A"): a full request the hourly pass queued before the split is the fetch's to stage."""
    from revenuechaser.rcdata.build import base
    # the two market requests are claimed as one batch: each through the fixture's fake run
    monkeypatch.setattr(base, "run_batch", lambda reqs, **kw: [base.run_request(r) for r in reqs])
    ops.enqueue(UW, None, by=due.REQUESTED_BY)
    assert cli.main(["run", "--once", "--fetch-only"]) == 0
    assert UW in [r["dataset"] for r in ran]
    assert [r for r in _queue() if r["status"] == "queued"] == []


def test_a_kind_s_build_queues_and_drains_only_that_kind(clock, ran):
    """avo, 24 Nov 2026: market.duckdb builds on a timer of its own (RC-Build-Market, run --build-only --kind)."""
    ops.enqueue("sec/13f", None, by="cli")                   # another kind's request stays for its own build
    ops.enqueue(UW, None, by="cli")
    assert cli.main(["run", "--once", "--build-only", "--kind", "market"]) == 0
    assert [r["dataset"] for r in ran] == [UW]
    assert [r["dataset"] for r in _queue() if r["status"] == "queued"] == ["sec/13f"]
    with pytest.raises(SystemExit):
        cli.main(["run", "--once", "--fetch-only", "--kind", "market"])


def test_a_kind_s_own_build_runs_as_its_own_timer_not_as_the_hourly_pass(clock, monkeypatch):
    """#1413 P-A: ``--build-only --kind`` is a kind's own daily timer, so its batches run with ``own_timer`` (a
    whole build is not held for a person); the whole-store ``--build-only`` pass stays the hourly pass."""
    from revenuechaser.rcdata.build import base
    seen: list[bool] = []

    def fake(reqs, **kw):
        seen.append(kw.get("own_timer") is True)
        rows = []
        for r in reqs:
            ops.record_check(r["dataset"], "unchanged", source_as_of="2026-10-27", next_check_due="2026-10-28")
            ops.finish_request(r["id"], "done")
            rows.append(ops.latest_check(r["dataset"]))
        return rows
    monkeypatch.setattr(base, "run_batch", fake)
    ops.enqueue(UW, None, by=due.REQUESTED_BY)
    assert cli.main(["run", "--once", "--build-only", "--kind", "market"]) == 0
    assert seen and all(seen), seen
    seen.clear()
    ops.enqueue(UW, None, by=due.REQUESTED_BY)
    assert cli.main(["run", "--once", "--build-only"]) == 0
    assert seen and not any(seen), seen


# ── A start time (avo, 24 Nov 2026: "daily ise ne zaman başlayacağını, weekly ise gün ve saat olarak") ─────────────

def _ran(monkeypatch, starts: dict) -> None:
    monkeypatch.setattr(ops, "run_started_at", lambda run_id: starts.get(run_id))


def test_a_daily_start_time_holds_the_dataset_until_it_passes_and_once_a_day(clock, monkeypatch):
    clock(TUE_MORNING)                                     # 16:00 Amsterdam
    ops.slot_set(MS, "22:00", None)
    ops.record_check(MS, "changed", source_as_of="2026-10-26", next_check_due="2026-10-27", run_id="mon")
    _ran(monkeypatch, {"mon": TUE_MORNING.timestamp() - 3600,
                       "tue": datetime(2026, 10, 27, 21, 5, tzinfo=timezone.utc).timestamp()})
    clock(datetime(2026, 10, 27, 20, 30, tzinfo=timezone.utc))           # 21:30 Amsterdam: before its start
    assert due.is_due(DATASETS[MS]) == (False, "starts 22:00 Amsterdam: set after the last one")
    clock(TUE_EVENING)                                     # 23:00 Amsterdam: started, the session rule decides
    assert due.is_due(DATASETS[MS])[0] is True
    ops.record_check(MS, "changed", source_as_of="2026-10-27", next_check_due="2026-10-28", run_id="tue")
    assert due.is_due(DATASETS[MS]) == (False, "starts 22:00 Amsterdam: ran since the last one")


def test_a_weekly_start_is_due_on_its_day_and_time_and_not_for_one_that_passed_before_it_was_set(clock, monkeypatch):
    clock(TUE_MORNING)
    ops.schedule_set(MS, "weekly", None)
    ops.slot_set(MS, "10:00", 2)                           # Wednesday 10:00 Amsterdam
    ops.record_check(MS, "changed", source_as_of="2026-10-26", checked_on="2026-10-26", run_id="mon")
    _ran(monkeypatch, {"mon": datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc).timestamp()})
    clock(TUE_EVENING)                                     # last Wednesday's start passed before it was set
    assert due.is_due(DATASETS[MS]) == (False, "starts Wed 10:00 Amsterdam: set after the last one")
    clock(datetime(2026, 10, 28, 8, 30, tzinfo=timezone.utc))            # Wed 09:30 Amsterdam
    assert due.is_due(DATASETS[MS])[0] is False
    clock(datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc))            # Wed 10:30: two days after the last run
    assert due.is_due(DATASETS[MS]) == (True, "Wed 10:00 Amsterdam passed")
    ops.slot_set(MS, None, None)                           # any time again: seven days from the last check
    assert due.is_due(DATASETS[MS])[0] is False


def test_a_start_keeps_its_wall_clock_across_the_dst_change():
    slot = {"at": "22:00", "weekday": 6}
    summer = due.last_slot(slot, "weekly", datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc))
    winter = due.first_slot(slot, "weekly", datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc))
    assert (summer.astimezone(due.AMS).hour, winter.astimezone(due.AMS).hour) == (22, 22)
    assert winter.astimezone(timezone.utc).hour == 21 and summer.astimezone(timezone.utc).hour == 20
