"""A5/M35: the board's two option reads come from the evening IBKR chain (``options.spx_chain``) when it holds the day,
and from the two UW datasets, kept as the history of the days before it, when it does not (avo, 9 Dec 2026)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from revenuechaser.module_spx_gamma import store_reads
from revenuechaser.rcdata import read

from . import rcdata_fixture as fx

DAY = fx.LAST                                   # Mon 26 Oct 2026, also a UW day of the fixture store
NEXT = date(2026, 10, 27)


def chain_row(expiry: date, strike: float, dte: int, dte_days: int, call_gamma_oi: float, put_gamma_oi: float,
              call_gex: float = 1.0e6, put_gex: float = -2.0e6) -> dict:
    return {"session_date": DAY, "expiry": expiry, "strike": strike, "dte": dte, "dte_days": dte_days, "spot": 6800.0,
            "call_gamma_oi": call_gamma_oi, "put_gamma_oi": put_gamma_oi, "call_gex": call_gex, "put_gex": put_gex,
            "status": "changed", "source_as_of": DAY}


ROWS = [chain_row(DAY, 6800.0, 0, 0, 3.0e9, -1.0e9),
        chain_row(NEXT, 6800.0, 1, 1, 2.0e9, -0.5e9),
        chain_row(NEXT, 6850.0, 1, 1, 1.0e9, 0.0),
        # a far expiry: 18 sessions but 25 calendar days, so the bands must read ``dte_days``
        chain_row(DAY + timedelta(days=25), 7000.0, 18, 25, 4.0e9, -4.0e9, 5.0e6, -1.0e6)]


@pytest.fixture
def ibkr_chain(monkeypatch):
    """``read.spx_chain_expiry_strike`` answering ``ROWS`` for ``DAY`` and nothing for any other session."""
    asked: list[dict] = []

    def reader(session_date, min_dte=0, max_dte=3_650, *, days=False):
        asked.append({"session_date": session_date, "min_dte": min_dte, "max_dte": max_dte, "days": days})
        col = "dte_days" if days else "dte"
        return [dict(r) for r in ROWS if session_date == DAY and min_dte <= r[col] <= max_dte]
    monkeypatch.setattr(read, "spx_chain_expiry_strike", reader)
    return asked


def test_the_0_1_dte_slice_comes_from_the_ibkr_chain_when_it_holds_the_day(rcdata_market, ibkr_chain):
    out = store_reads.zero_one_dte_dollars(DAY)
    assert out["stored"] is True and out["source"] == store_reads.IBKR_SOURCE
    assert out["dataset"] == "ibkr/spx_chain"
    assert out["dollars"] == {6800.0: 3.0e9 - 1.0e9 + 2.0e9 - 0.5e9, 6850.0: 1.0e9}
    assert out["expiries"] == [DAY.isoformat(), NEXT.isoformat()]
    assert out["label"].startswith(f"0-1 DTE from the {DAY.isoformat()} evening (IBKR) snapshot")
    assert ibkr_chain[0] == {"session_date": DAY, "min_dte": 0, "max_dte": 1, "days": False}, "0-1 counts sessions"


def test_the_greek_grid_comes_from_the_ibkr_chain_in_calendar_days(rcdata_market, ibkr_chain):
    out = store_reads.greek_expiry_grid(DAY)
    assert out["stored"] is True and out["source"] == store_reads.IBKR_SOURCE
    assert ibkr_chain[0]["days"] is True
    far = next(r for r in out["rows"] if r["strike"] == 7000.0)
    assert far["dte"] == 25, "the bands are written in calendar days: dte is the chain's dte_days"
    assert len(out["rows"]) == len(ROWS)


def test_a_day_the_chain_does_not_hold_reads_the_uw_history(rcdata_market, ibkr_chain):
    """Fri 23 Oct is in the fixture's UW store and not in the chain: the board reads it as before."""
    zod = store_reads.zero_one_dte_dollars(fx.FRIDAY)
    assert zod["stored"] is True and zod["source"] == store_reads.SPX_SOURCE and zod["dataset"] == "uw/spot_expiry_strike"
    assert zod["snapshot_time"] == f"{fx.FRIDAY.isoformat()}{fx.SNAPSHOT_TIME}"
    grid = store_reads.greek_expiry_grid(fx.FRIDAY)
    assert grid["stored"] is True and grid["source"] == store_reads.GREEK_SOURCE


def test_a_failed_chain_read_falls_back_to_the_uw_history(rcdata_market, monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise RuntimeError("options.duckdb is locked")
    monkeypatch.setattr(read, "spx_chain_expiry_strike", boom)
    out = store_reads.zero_one_dte_dollars(DAY)
    grid = store_reads.greek_expiry_grid(DAY)
    assert len(calls) == 2, "both option reads ask the chain first"
    assert out["stored"] is True and out["source"] == store_reads.SPX_SOURCE and not out.get("failed")
    assert out["dataset"] == "uw/spot_expiry_strike"
    assert grid["stored"] is True and grid["source"] == store_reads.GREEK_SOURCE


def test_the_status_shown_is_the_status_of_the_dataset_the_answer_came_from(rcdata_market, ibkr_chain):
    from revenuechaser.rcdata import ops
    ops.record_check("ibkr/spx_chain", "unchanged")
    ops.record_check("uw/spot_expiry_strike", "skipped", note="UW kept as history")
    ibkr = store_reads.zero_one_dte_dollars(DAY)
    assert ibkr["status"] == "unchanged" and "UW kept as history" not in ibkr["label"]
    uw = store_reads.zero_one_dte_dollars(fx.FRIDAY)
    assert "last run skipped (UW kept as history)" in uw["label"]


def test_a_day_not_yet_closed_reads_the_previous_evenings_chain(rcdata_market, ibkr_chain, monkeypatch):
    """A3 with the chain: Tue 27 Oct before its close reads Monday's evening chain, its 27 Oct expiry on."""
    from datetime import datetime, timezone

    from revenuechaser.core import calendar
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 27, 15, 0, tzinfo=timezone.utc))
    out = store_reads.zero_one_dte_dollars(NEXT)
    assert out["stored"] is True and out["fallback"] is True and out["source"] == store_reads.IBKR_SOURCE
    assert out["expiries"] == [NEXT.isoformat()] and out["dollars"] == {6800.0: 1.5e9, 6850.0: 1.0e9}
