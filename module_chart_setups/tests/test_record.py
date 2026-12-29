"""The record of the companies Chart Setups listed (#3019): the matches of a session, once, and never of a short list."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.app import runners
from revenuechaser.core import board_record, calendar, ledger, rawstore
from revenuechaser.module_chart_setups import pipeline, record, setups
from revenuechaser.module_chart_setups.tests.test_build import board  # noqa: F401 - fixture
from revenuechaser.module_chart_setups.tests.test_pipeline import LAST, PIVOT, QUIET, _bars, _scan, market  # noqa: F401 - fixture
from revenuechaser.rcdata.tests import fund_store, prices_store


def _stored():
    return rawstore.query("SELECT * FROM chart_setups_record ORDER BY setup, ticker", db="forecast")


@pytest.fixture
def scan(rawstore_tmp_db, board, market, monkeypatch):  # noqa: F811
    """A complete scan of the session: GOOD is a pivot, CALM and HALT meet nothing."""
    prices_store.put_bars(_bars("SPY", QUIET) + _bars("GOOD", PIVOT) + _bars("HALT", QUIET) + _bars("CALM", QUIET))
    fund_store.put_companies([("GOOD", "0000000011")])
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 12, 23, 20, 0, tzinfo=ZoneInfo("America/New_York")))
    monkeypatch.setattr(board_record, "builds", lambda: {"prices": "p1"})
    monkeypatch.setattr(ledger, "spy_anchor_problem", lambda session: None)
    payload = _scan()
    monkeypatch.setattr(pipeline, "run_scan", lambda: payload)
    return payload


def test_a_scan_records_its_matches_once_a_session(scan, monkeypatch):
    runners.run_chart_setups()
    (row,) = _stored()
    assert (row["session_date"], row["setup"], row["ticker"], row["price"]) == (LAST, "episodic_pivot", "GOOD", 120.0)
    assert row["gap"] == pytest.approx(0.11) and row["le200"] is None and row["cik"] == "0000000011" and row["security_id"]
    assert row["rule_version"] == record.rule_version()
    scan["setups"]["squeeze"] = [{**scan["setups"]["episodic_pivot"][0], "price": 1.0}]
    runners.run_chart_setups()
    assert _stored() == [row], "the first scan of the session stands"


def test_the_builds_are_read_before_the_scan(scan, monkeypatch):
    order = []
    monkeypatch.setattr(board_record, "builds", lambda: order.append("builds") or {"prices": "p1"})
    monkeypatch.setattr(pipeline, "run_scan", lambda: order.append("scan") or scan)
    runners.run_chart_setups()
    assert order == ["builds", "scan", "builds"]


def test_a_company_in_two_lists_has_a_row_in_each(scan):
    scan["setups"]["squeeze"] = list(scan["setups"]["episodic_pivot"])
    runners.run_chart_setups()
    assert [(r["setup"], r["ticker"]) for r in _stored()] == [("episodic_pivot", "GOOD"), ("squeeze", "GOOD")]


def test_a_short_list_waits_for_a_whole_one(scan, monkeypatch):
    monkeypatch.setattr(pipeline, "run_scan", lambda: {**scan, "prices_outage": True, "stale": ["HALT"]})
    with pytest.raises(runners.JobMessage, match="the list is short"):
        runners.run_chart_setups()
    assert _stored() == []
    monkeypatch.setattr(pipeline, "run_scan", lambda: scan)
    runners.run_chart_setups()
    assert len(_stored()) == 1


def test_every_figure_of_the_rules_has_its_column():
    import pandas as pd
    figures = setups.columns(pd.DataFrame([QUIET] * 3)).columns
    assert set(figures) <= set(rawstore._columns_of(rawstore.MANIFEST["chart_setups_record"]))


def test_a_changed_rule_has_another_version(monkeypatch):
    before = record.rule_version()
    monkeypatch.setattr(setups, "TOUCH", 0.02)
    assert record.rule_version() != before
