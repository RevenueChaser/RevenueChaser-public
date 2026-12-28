"""A dataset whose provider stops answering is not due for ever after (#1432, UW migration lane E).

Written for ``uw/institutions`` when avo's Unusual Whales plan was to end on 6 December 2026: a dataset whose
source has ended must simply stop being asked for, instead of failing on every pass and reading "stale" on the
Settings board for ever. That dataset is gone since F31 (its last snapshots are frozen Parquet, ``uw_frozen``), so
the gate is shown on another quarterly ownership dataset. No provider call: every test stops at ``is_due`` or
``status_of``.

Dormant gate (#2248 xs3-43-I3): ``due.SOURCE_ENDS`` is empty and nothing writes it, so the dated tests below guard
branches no live dataset reaches today. They stay because a provider end can come back; delete the gate and these
tests together if avo decides it will not.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import DATASETS, due
from revenuechaser.module_settings import newdata

pytestmark = pytest.mark.usefixtures("kinds_full")

NAME = "sec/13f_list"
#: 12:00 New York on the last day UW answers, and on the day after the plan ends.
LAST_DAY = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)
AFTER_END = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock(monkeypatch):
    """The gate with a dated end, as it stood until 4 Dec 2026; the live table is empty (see the test below)."""
    monkeypatch.setitem(due.SOURCE_ENDS, NAME, date(2026, 12, 6))

    def set_to(when: datetime) -> None:
        monkeypatch.setattr(calendar, "_now", lambda: when)
    set_to(LAST_DAY)
    return set_to


def test_no_uw_dataset_has_a_fixed_end():
    """The key ended on 6 Dec 2026 and the UW datasets are paused: the pause keeps them off the hourly
    pass, not an end date here, so a dataset that is started again is due like any other. (``uw/screener_analysts`` is gone, 5 Dec 2026;
    ``uw/institutions`` since F31.)"""
    assert not [n for n in due.SOURCE_ENDS if "uw" in getattr(DATASETS.get(n), "providers", ())]
    assert "uw/institutions" not in DATASETS


def _built_then_failed() -> None:
    """The real shape after the plan lapses: the dataset has built before (so it is past ``starts_by_hand``) and
    its newest check is the failure the dead endpoint gives."""
    ops.record_check(NAME, "changed", source_as_of="2026-09-05", checked_on="2026-09-05")
    ops.record_check(NAME, "failed", checked_on="2026-12-04")


def test_the_gate_is_dated_not_permanent(clock):
    """The same failed check: due again while the plan runs, never due once it has ended. One test, because a
    test that only asserts the first half passes on the base and proves nothing about this change."""
    _built_then_failed()
    assert due.is_due(DATASETS[NAME]) == (True, "the last check failed")
    clock(AFTER_END)
    due_now, why = due.is_due(DATASETS[NAME])
    assert due_now is False
    assert "2026-12-06" in why and "stand" in why


def test_past_the_plans_end_the_settings_row_is_not_stale(clock):
    failed = {"result": "failed", "checked_on": "2026-12-04"}
    changed = {"result": "changed", "checked_on": "2026-12-04", "source_as_of": "2026-12-04"}
    assert newdata.status_of(NAME, failed, changed, "quarterly", LAST_DAY)[0] == "stale"
    status, reason, _ = newdata.status_of(NAME, failed, changed, "quarterly", AFTER_END)
    assert status == "unchanged"
    assert "2026-12-06" in reason
