"""The storage fetch / storage build split (avo, 24 Nov 2026): ``run --fetch-only`` never builds a serving DuckDB,
``run --build-only`` builds only what a fetch staged, and every dataset run leaves a measurement line."""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata.build import base, due
from revenuechaser.rcdata.tests.test_no_duckdb import stager  # noqa: F401 - the fixture


def test_a_fetch_pass_never_builds_whatever_the_request_asked(stager, monkeypatch):  # noqa: F811
    monkeypatch.setattr(base, "FETCH_ONLY_PASS", True)
    row = base.run_request({"dataset": stager.name, "params": {}})
    assert row["result"] == "skipped" and stager.built == []
    assert stager.steps == ["fetch", "to_parquet_all"]


def test_a_build_that_drained_a_waiting_fetch_builds_what_it_staged_3197(stager, monkeypatch):  # noqa: F811
    """28 Dec 2026: the 06:45 fetch of sec/forms still waited at 08:05, so its build found nothing staged, made the
    fetch itself and ended; the filings stayed a day old."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import DATASETS
    from revenuechaser.rcdata.build import __main__ as cli
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full" if name == stager.name else "off")
    monkeypatch.setattr(base, "backup_problem", lambda: None)
    assert DATASETS[stager.name] is stager
    ops.record_check(stager.name, "changed", source_as_of="2026-10-27")
    ops.enqueue(stager.name, {"no_duckdb": True}, by=due.REQUESTED_BY)
    assert cli.main(["run", "--once", "--build-only", "--kind", "market"]) == 0
    assert stager.steps == ["fetch", "to_parquet_all"]       # the build asks no provider again
    assert stager.built == [stager.name] and not ops.queue_view()["active"]


def test_a_build_of_what_the_drain_staged_that_fails_is_tried_once_3197(stager, monkeypatch):  # noqa: F811
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import __main__ as cli
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full" if name == stager.name else "off")
    monkeypatch.setattr(base, "backup_problem", lambda: None)
    ops.record_check(stager.name, "changed", source_as_of="2026-10-27")
    ops.enqueue(stager.name, {"no_duckdb": True}, by=due.REQUESTED_BY)
    tried = []

    def broken(ctx, d):
        tried.append(d.name)
        raise RuntimeError("the build broke")
    monkeypatch.setattr(base, "build_kind", broken)
    assert cli.main(["run", "--once", "--build-only", "--kind", "market"]) == 1 and tried == [stager.name]


@pytest.mark.parametrize("ran, again", [(None, True), ("test/no_duckdb", True), ("other/heavy", False)])
def test_the_second_drain_takes_only_what_the_first_one_staged_3197(stager, monkeypatch, ran, again):  # noqa: F811
    """After a heavy dataset only that one is built in the same process: another heavy one waits (#812)."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import __main__ as cli
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full" if name == stager.name else "off")
    monkeypatch.setattr(base, "backup_problem", lambda: None)
    ops.record_check(stager.name, "changed", source_as_of="2026-10-27")
    drains = []

    def drain(dataset, once, *, skip=(), only=None, **kw):
        if not drains:
            base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
            kw["ran_heavy"] += [ran] if ran else []
        drains.append((tuple(skip), only))
        return 0
    monkeypatch.setattr(cli, "_run_queue", drain)
    monkeypatch.setattr(base, "heavy_names", lambda: frozenset({stager.name, "other/heavy"}))
    assert cli.main(["run", "--once", "--build-only", "--kind", "market"]) == 0
    assert len(drains[0][1]) > 1 and drains[1:] == ([((), [stager.name])] if again else [])


def test_the_passes_pick_their_mode(stager, monkeypatch):  # noqa: F811
    # no ``kind_fetch_hours`` row for market: every hour, so no hour gate. The hours are their own test, below.
    assert due._pass_mode(stager, "full", "fetch") == ("parquet", None)
    assert due._pass_mode(stager, "raw", "fetch") == ("raw", None)
    assert due._pass_mode(stager, "full", None) == ("full", None)
    assert due._pass_mode(stager, "parquet", "build")[1]               # never built in full: not the build's
    assert due._pass_mode(stager, "full", "build")[1] == "no staged Parquet waiting for a build"
    base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
    assert due._pass_mode(stager, "full", "build") == ("full", None)   # staged: the build takes it
    assert due.is_due(stager, "parquet")[0] is False                    # and the fetch does not fetch it again


def test_every_run_writes_one_measurement_line(stager, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("RC_MEASURE_DIR", str(tmp_path))
    base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
    (log,) = tmp_path.glob("datasets-*.jsonl")
    (line,) = [json.loads(t) for t in log.read_text().splitlines()]
    assert line["dataset"] == stager.name and line["kind"] == "market" and line["status"] == "skipped"
    assert "fetch" in line["steps_s"] and line["parquet"]["files"] == 0


def test_a_by_hand_source_staged_once_by_a_person_is_due_for_the_fetch(stager, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(stager), "starts_by_hand", True, raising=False)
    assert due.is_due(stager, "parquet") == (False, due.BY_HAND_WHY)
    base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
    assert due.is_due(stager, "parquet")[1] != due.BY_HAND_WHY
    assert due.is_due(stager, "full")[1] == due.BY_HAND_WHY             # a build still waits for a person's build


def test_a_later_day_cap_skip_does_not_hide_the_first_stage(stager, monkeypatch):  # noqa: F811
    """#1323: ``alphavantage/earnings_transcripts`` was staged on 5 Dec 2026 10:46, then a Fetch at 12:30 met the
    Alpha Vantage day cap and wrote its own ``skipped`` row; the pass read only that newest row and held the source
    as "starts by hand" for good."""
    from revenuechaser.rcdata import ops
    monkeypatch.setattr(type(stager), "starts_by_hand", True, raising=False)
    base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
    ops.record_check(stager.name, "skipped", note="day cap reached: alphavantage 25/25")
    assert due.is_due(stager, "parquet")[1] != due.BY_HAND_WHY


def test_a_daily_source_is_due_for_the_fetch_after_the_nightly_build(stager, monkeypatch):  # noqa: F811
    """#1323, 7 Dec 2026: the 06:35 build wrote "next check tomorrow" and the 06:45 fetch skipped the day."""
    from revenuechaser.rcdata import ops
    ops.record_check(stager.name, "skipped", note=base.NO_DUCKDB_NOTE, source_as_of="2026-10-27",
                     next_check_due="2026-10-28")                                  # yesterday's fetch
    ops.record_check(stager.name, "changed", source_as_of="2026-10-28", next_check_due="2026-10-29")  # the build
    assert due.is_due(stager, "parquet") == (True, "next check 2026-10-28 reached")
    assert due.is_due(stager, "full") == (False, "next check 2026-10-29")          # a whole run: the build counts
    ops.record_check(stager.name, "skipped", note=base.NO_DUCKDB_NOTE, source_as_of="2026-10-28",
                     next_check_due="2026-10-29")                                  # today's fetch
    assert due.is_due(stager, "parquet") == (False, "next check 2026-10-29")


def test_an_hourly_source_is_due_for_the_fetch_after_a_build(stager, monkeypatch):  # noqa: F811
    """Review of #1483: the :05 build's check made the :45 fetch read "40 min ago" and skip every second hour."""
    from revenuechaser.rcdata import ops
    monkeypatch.setattr(type(stager), "cadence", "hourly")
    ops.record_check(stager.name, "unchanged", source_as_of="2026-10-28")
    assert due.is_due(stager, "parquet") == (True, "hourly: the newest check is a build, not a fetch")


def test_a_market_source_is_fetched_at_its_two_hours_and_retried_once(stager, monkeypatch):  # noqa: F811
    """avo, 24 Nov 2026: market at 07:45 and 22:45 (before its 09:25 / 00:25 build), not hourly. Since 25 Nov 2026
    those two hours are market's own ``kind_fetch_hours`` row, the one home for a kind's hours."""
    from datetime import datetime
    from revenuechaser.core import calendar
    from revenuechaser.rcdata import ops

    ops.fetch_hours_set("market", "7,22")

    def at(hour):
        monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 11, 24, hour, 45, tzinfo=due.AMS))
        return due._pass_mode(stager, "full", "fetch")[1]
    assert at(7) is None and at(22) is None
    assert at(12) == "market is fetched at 07:45 and 22:45 (kind_fetch_hours)" and at(8) is not None
    ops.record_check(stager.name, "failed", note="fetch failed")
    assert at(8) is None and at(9) is not None                 # one retry, the hour after
    assert due._pass_mode(stager, "full", "build")[1] is not None   # the build pass is not held by the hours


def test_a_build_only_request_builds_without_fetching(stager):  # noqa: F811
    """Review of #1494: the storage build's own request builds what was staged, with no second fetch."""
    row = base.run_request({"dataset": stager.name, "params": {"build_only": True}})
    assert stager.steps == [] and stager.built == [stager.name] and row["result"] == "changed"


def test_the_build_pass_queues_build_only_requests_the_fetch_never_takes(stager, monkeypatch):  # noqa: F811
    from revenuechaser.rcdata import ops
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full")
    base.run_request({"dataset": stager.name, "params": {"no_duckdb": True}})
    (got,) = [r for r in due.enqueue_due({stager.name: stager}, stage="build") if r[2]]
    req = ops.next_request(stager.name)
    assert ops.params_of(req["params"]) == {"build_only": True}
    ops.finish_request(req["id"], "failed", note="test")
    ops.enqueue(stager.name, {"build_only": True}, by=due.REQUESTED_BY)
    assert ops.next_request(fetch_only=True, or_by=due.REQUESTED_BY) is None


def _at(monkeypatch, hour):
    from datetime import datetime
    from revenuechaser.core import calendar
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 11, 24, hour, 45, tzinfo=due.AMS))


def test_a_kinds_fetch_hours_are_its_row_and_no_row_is_every_hour(stager, monkeypatch):  # noqa: F811
    """avo, 24 Nov 2026 ("fetch timer duckdb bazli olmali"): a DuckDB's fetch hours are the row set from Grafana, and
    that row is the only place they live. Dropping it is every hour, for market as for any other kind: the second,
    code-side table (``FETCH_HOURS``, market 07/22) went once market's row was seeded live on 25 Nov 2026, so a kind's
    hours can never be two different things at once."""
    from revenuechaser.rcdata import ops
    ops.fetch_hours_set("market", "9")
    _at(monkeypatch, 7)
    assert due._pass_mode(stager, "full", "fetch")[1] == "market is fetched at 09:45 (kind_fetch_hours)"
    _at(monkeypatch, 9)
    assert due._pass_mode(stager, "full", "fetch")[1] is None
    ops.fetch_hours_set("market", None)
    assert due.fetch_hours("market") == (None, "every hour")
    assert due._pass_mode(stager, "full", "fetch")[1] is None       # 09:45 with no row: every hour takes it
    _at(monkeypatch, 3)
    assert due._pass_mode(stager, "full", "fetch")[1] is None       # and so does 03:45
    assert due.fetch_hours("spine") == (None, "every hour")


def _live_rules(ds):
    """A live market file built by the rules ``ds`` has now."""
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build import dirty
    with serving.build("market") as b:
        b.con.execute(f"CREATE TABLE {dirty.RULES_TABLE} (dataset TEXT, fingerprint TEXT)")
        b.con.execute(f"INSERT INTO {dirty.RULES_TABLE} VALUES (?, ?)", [ds.name, dirty.dataset_fingerprint(ds)])
        b.swap({dirty.RULES_TABLE: 1})


def test_the_build_pass_takes_a_source_whose_outside_rules_changed(stager, monkeypatch):  # noqa: F811
    """#3093, 27 Dec 2026: a new predecessor pair stages no Parquet, so ``sec_forms`` said "no staged Parquet waiting
    for a build" and SYY's annual-report text stayed under its old CIK."""
    from revenuechaser.rcdata import ops

    def build_pass():
        ((_, why, rid, _),) = due.enqueue_due({stager.name: stager}, stage="build")
        return rid, why

    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full")
    monkeypatch.setattr(type(stager), "rules_state", lambda self: "pairs: A", raising=False)
    base.run_request({"dataset": stager.name, "params": {}})          # built today: not due by its cadence
    _live_rules(stager)
    rid, why = build_pass()
    assert rid is None and "no staged Parquet" in why

    monkeypatch.setattr(type(stager), "rules_state", lambda self: "pairs: A, B", raising=False)
    ops.schedule_pause(stager.name, by="test")
    assert build_pass()[0] is None, "a pause holds it"
    ops.schedule_resume(stager.name)
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "parquet")
    assert build_pass()[0] is None, "a partial automation leaves the build to a person"
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full")
    rid, why = build_pass()
    assert rid and "rules changed" in why, why
    assert ops.params_of(ops.next_request(stager.name)["params"]) == {"build_only": True}
    ops.finish_request(rid, "failed", note="test")

    # a source that names no rules from outside waits for its next stage: a deploy restates no whole store (#814)
    monkeypatch.delattr(type(stager), "rules_state")
    assert build_pass()[0] is None


def test_the_hour_is_read_on_the_amsterdam_clock(stager, monkeypatch):  # noqa: F811
    """06:45 UTC is 07:45 in Amsterdam in winter: market's hour, whatever zone the process runs in."""
    from datetime import datetime, timezone
    from revenuechaser.core import calendar
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 11, 24, 6, 45, tzinfo=timezone.utc))
    assert due._pass_mode(stager, "full", "fetch")[1] is None


def test_unreadable_fetch_hours_fail_the_due_check_and_never_fetch_hourly(stager, monkeypatch):  # noqa: F811
    from revenuechaser.rcdata import ops
    ops.fetch_hours_set("market", "seven")
    _at(monkeypatch, 12)
    ((name, why, rid, error),) = due.enqueue_due({stager.name: stager}, stage="fetch")
    assert rid is None and error and "ValueError" in why


def test_the_due_line_names_what_let_a_kind_through_its_hour(stager, monkeypatch):  # noqa: F811
    """A 07:45 tick says which hours let market in, so the live journal names the row the hours came from; with no
    row there is no gate to name."""
    from revenuechaser.rcdata import ops
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full")
    _at(monkeypatch, 7)
    ((_, why, rid, _),) = due.enqueue_due({stager.name: stager}, stage="fetch")
    assert rid and "hour gate" not in why
    ops.finish_request(rid, "failed", note="test")
    ops.fetch_hours_set("market", "7,22")
    ((_, why, _, _),) = due.enqueue_due({stager.name: stager}, stage="fetch")
    assert "hour gate kind_fetch_hours 07,22" in why


def test_the_next_fetch_is_the_next_45_in_the_kinds_hours(monkeypatch):
    from datetime import datetime
    from revenuechaser.rcdata import ops
    ops.fetch_hours_set("market", "7,22")
    _at(monkeypatch, 8)
    assert due.next_fetch("market") == datetime(2026, 11, 24, 22, 45, tzinfo=due.AMS)
    assert due.next_fetch("spine", datetime(2026, 11, 24, 8, 50, tzinfo=due.AMS)) == \
        datetime(2026, 11, 24, 9, 45, tzinfo=due.AMS)
    assert due.next_fetch("spine", datetime(2026, 11, 24, 8, 45, tzinfo=due.AMS)).hour == 8


def test_fetch_hours_parse_only_whole_hours_and_not_all_24():
    import pytest
    assert due.parse_hours("22,7") == (7, 22) and due.parse_hours([7, "22"]) == (7, 22)
    for bad in ("", "24", "-1", "7.5", [True], [], list(range(24)), "seven"):
        with pytest.raises(ValueError):
            due.parse_hours(bad)


def test_a_fetch_slot_is_one_of_three_forms_at_a_quarter_hour():
    """G1 (avo, 7 Dec 2026: "hourly, daily, weekly ... saatine ve dk sina secebilecek kadar"): a kind's row may name
    the frequency, the hour and the minute; the old hours form stays, at :45."""
    import pytest
    slot = due.parse_slot
    assert slot("hourly :15") == due.FetchSlot(15, None, None)
    assert slot("daily 07:30") == due.FetchSlot(30, (7,), None)
    assert slot("weekly Sun 22:00") == due.FetchSlot(0, (22,), 6)
    assert slot("7,22") == due.FetchSlot(45, (7, 22), None)
    for text in ("hourly :15", "daily 07:30", "weekly Sun 22:00", "7,22"):
        assert slot(text).words() == text
    for bad in ("daily 07:10", "hourly :60", "daily 24:00", "weekly sun 07:30", "weekly Sunday 07:30", "daily 7:30",
                "daily 07:30 ", "every", "daily 07:30\nx", ""):
        with pytest.raises(ValueError):
            slot(bad)


def test_a_slot_takes_only_its_own_quarter_hour_and_retries_once_an_hour_later(stager, monkeypatch):  # noqa: F811
    from datetime import datetime
    from revenuechaser.core import calendar
    from revenuechaser.rcdata import ops

    def at(day, hour, minute):
        monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 12, day, hour, minute, 20, tzinfo=due.AMS))
        return due._pass_mode(stager, "full", "fetch")[1]
    ops.fetch_hours_set("market", "weekly Mon 07:30")      # 7 Dec 2026 is a Monday
    assert at(7, 7, 30) is None and at(7, 7, 44) is None   # the 07:30 tick, however late in it the pass runs
    assert at(7, 7, 45) == "market is fetched weekly Mon 07:30 (kind_fetch_hours)"
    assert at(8, 7, 30) is not None                         # Tuesday
    ops.record_check(stager.name, "failed", note="fetch failed")
    assert at(7, 8, 30) is None and at(7, 8, 45) is not None
    ops.fetch_hours_set("market", "hourly :00")
    assert at(8, 3, 0) is None and at(8, 3, 15) is not None


def test_the_next_fetch_follows_the_slot(monkeypatch):
    from datetime import datetime
    from revenuechaser.rcdata import ops
    ops.fetch_hours_set("market", "weekly Mon 07:30")
    assert due.next_fetch("market", datetime(2026, 12, 7, 7, 31, tzinfo=due.AMS)) == \
        datetime(2026, 12, 14, 7, 30, tzinfo=due.AMS)
    ops.fetch_hours_set("market", "daily 22:15")
    assert due.next_fetch("market", datetime(2026, 12, 7, 22, 15, tzinfo=due.AMS)) == \
        datetime(2026, 12, 7, 22, 15, tzinfo=due.AMS)
    ops.fetch_hours_set("market", "hourly :00")
    assert due.next_fetch("market", datetime(2026, 12, 7, 22, 1, tzinfo=due.AMS)) == \
        datetime(2026, 12, 7, 23, 0, tzinfo=due.AMS)


def test_a_kind_with_no_row_takes_only_the_45_tick(stager, monkeypatch):  # noqa: F811
    """Brain, 7 Dec 2026: with the fetch timer at every quarter hour, a kind with no row was taken at each tick, four
    fetches an hour (uw/far_contracts, failing 401, four times as often). It keeps the old timer's :45."""
    from datetime import datetime
    from revenuechaser.core import calendar
    monkeypatch.setattr(due, "NO_ROW_MINUTE", due.FETCH_MINUTE)     # the live value; the conftest takes any tick

    def at(minute):
        monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 12, 7, 9, minute, 20, tzinfo=due.AMS))
        return due._pass_mode(stager, "full", "fetch")[1]
    for minute in (0, 15, 30):
        assert at(minute) == "market is fetched hourly :45 (every hour)", minute
    assert at(45) is None and at(59) is None
    assert due.fetch_hours("market") == (None, "every hour")
    assert due.next_fetch("market", datetime(2026, 12, 7, 9, 46, tzinfo=due.AMS)) == \
        datetime(2026, 12, 7, 10, 45, tzinfo=due.AMS)


def _pass(run_id, at):
    """A storage fetch pass that started at ``at``."""
    from revenuechaser.rcdata import ops
    ops.start_run(run_id, None, "schedule", job=due.FETCH_JOB)
    ops.put_rows("job_runs2", [{**next(r for r in ops.rows("job_runs2") if r["run_id"] == run_id),
                                "started_at": at.timestamp()}])


def test_a_slot_that_a_long_pass_ran_over_is_taken_once_by_the_next_pass_3182(stager, monkeypatch):  # noqa: F811
    """28 Dec 2026: the 06:45 pass ran until 08:15, no pass started at 07:45, and market waited for 22:45."""
    from datetime import datetime
    from revenuechaser.core import automations, calendar
    from revenuechaser.rcdata import ops
    automations.entry(due.FETCH_JOB)                         # raises when the job has another name
    monkeypatch.setattr(ops, "dataset_mode", lambda name, kind: "full")
    ops.fetch_hours_set("market", "7,22")

    def at(hour, minute, run_id=None):
        now = datetime(2026, 12, 28, hour, minute, 47, tzinfo=due.AMS)
        monkeypatch.setattr(calendar, "_now", lambda: now)
        if run_id:
            _pass(run_id, now)
            monkeypatch.setenv(ops.CHAIN_ID_ENV, run_id)
        return due._pass_mode(stager, "full", "fetch")[1]
    mine = {stager.name: stager}
    assert at(6, 45, "p1") == "market is fetched at 07:45 and 22:45 (kind_fetch_hours)"
    at(7, 45)
    assert due.missed_slots(mine) == []                      # the slot's own quarter hour is not over
    at(8, 0)
    assert due.missed_slots(mine) == [{"kind": "market", "slot": "2026-12-28T07:45:00+01:00"}]
    ops.switch_set("fetch", False, by="test")
    assert due.missed_slots(mine) == []                      # a fetch a person holds misses nothing
    ops.switch_set("fetch", True, by="test")
    assert at(8, 15, "p2") is None and due.missed_slots(mine) == []
    ((_, why, rid, _),) = due.enqueue_due(mine, stage="fetch")
    assert rid and "; its 07:45 slot had no pass, taken now)" in why
    assert at(8, 30, "p3") is not None                       # once
    assert at(22, 45, "p4") is None and at(23, 0, "p5") is not None
