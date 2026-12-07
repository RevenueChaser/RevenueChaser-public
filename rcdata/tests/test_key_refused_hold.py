"""A refused provider key holds the provider for the New York day and does not turn the hourly pass red.

Measured 7 Dec 2026: the UW trial ended 6 Dec 18:46, and from 01:45 every hourly storage fetch exited 1 on
``uw/far_contracts: ... HTTP 401: the key was refused``, one call an hour, while every other dataset ran. The rule:
one refusal today holds every dataset of that provider until the next New York day (or a person's run that works),
and the hourly pass (no dataset named) keeps the red row but not the exit 1. A person's own run still exits 1.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata import build as build_pkg
from revenuechaser.rcdata.build import DATASETS, base, due
from revenuechaser.rcdata.build import __main__ as cli

UW = sorted(n for n, d in DATASETS.items() if "uw" in getattr(d, "providers", ()))
TODAY = "2026-11-19"
REFUSED = f"fetch failed: SourceError: UW /screener/option-contracts: HTTP 401: {base.KEY_REFUSED}"


@pytest.fixture
def midday_ny(monkeypatch):
    fixed = datetime(2026, 11, 19, 17, 0, tzinfo=timezone.utc)      # 12:00 New York, a Thursday
    monkeypatch.setattr(calendar, "_now", lambda: fixed)
    # Built once before (most UW datasets start by hand, and a never-built one waits for a person first).
    for name in UW:
        ops.record_check(name, "changed", source_as_of="2026-10-01", checked_on="2026-10-01")
    return fixed


def test_uw_client_words_are_the_marker():
    assert len(UW) >= 4
    src = (base.__file__.rsplit("/", 1)[0] + "/options/uw.py")
    assert "base.KEY_REFUSED" in open(src).read()


def test_one_refusal_today_holds_every_uw_dataset_but_no_other(midday_ny):
    other = next(n for n, d in DATASETS.items() if not set(getattr(d, "providers", ())) & due.KEY_PROVIDERS
                 and n.startswith("sec/") and not getattr(d, "attended", False))
    before = due.is_due(DATASETS[other])
    ops.record_check("uw/far_contracts", "failed", note=REFUSED, checked_on=TODAY)
    for name in UW:
        is_due, why = due.is_due(DATASETS[name])
        assert is_due is False and why.startswith("the uw key was refused today (uw/far_contracts)"), (name, why)
    assert due.is_due(DATASETS[other]) == before


def test_a_refusal_of_an_earlier_day_does_not_hold(midday_ny):
    ops.record_check("uw/far_contracts", "failed", note=REFUSED, checked_on="2026-11-18")
    assert "key was refused today" not in due.is_due(DATASETS["uw/far_contracts"])[1]


def test_a_later_check_that_works_clears_it(midday_ny):
    ops.record_check("uw/far_contracts", "failed", note=REFUSED, checked_on=TODAY)
    ops.record_check(UW[0], "changed", source_as_of="2026-11-18", checked_on=TODAY)
    assert "key was refused today" not in due.is_due(DATASETS["uw/far_contracts"])[1]


def test_another_failure_is_not_a_refusal(midday_ny):
    ops.record_check("uw/far_contracts", "failed", note="fetch failed: SourceError: UW: HTTP 500", checked_on=TODAY)
    assert due.is_due(DATASETS["uw/far_contracts"]) == (True, "the last check failed")


class Refused:
    providers = ("uw",)

    def __init__(self, name: str):
        self.name, self.kind, self.tables = name, "options", (f"t_{name.replace('/', '_')}",)

    def default_as_of(self) -> date:
        return date(2026, 11, 6)

    def fetch(self, ctx, as_of):
        raise base.SourceError(f"UW /x: HTTP 401: {base.KEY_REFUSED}")


@pytest.fixture
def refused(monkeypatch):
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(build_pkg, "DATASETS", {"o/uw": Refused("o/uw")})
    monkeypatch.setattr(due, "enqueue_due", lambda *a, **k: [])


def test_the_hourly_pass_keeps_the_red_row_but_exits_0(refused):
    ops.enqueue("o/uw", None, by="test")
    reasons: list[str] = []
    assert cli._run_queue(None, once=True, reasons=reasons) == 0
    assert reasons == []
    row = ops.latest_check("o/uw")
    assert row["result"] == "failed" and base.key_refused(row)


def test_a_persons_own_run_still_exits_1(refused):
    ops.enqueue("o/uw", None, by="test")
    assert cli._run_queue("o/uw", once=True) == 1
