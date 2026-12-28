"""The record of Relatedness's runs (#3019): every company's peers, of each whole-board run that changed a score."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from revenuechaser.core import board_record, ledger, rawstore
from revenuechaser.module_relatedness import config, engine
from revenuechaser.rcdata.tests import fund_store, prices_store

FIRST = {"AAA": [{"peer": "BBB", "score": 0.42, "percentile": 99.0}], "BBB": [{"peer": "AAA", "score": 0.42}], "LONE": []}


@pytest.fixture(autouse=True)
def stores(rawstore_tmp_db, monkeypatch):
    clock = iter(range(1, 100))
    prices_store.put_bars([{"ticker": t, "session_date": "2026-12-23", "close": 1.0} for t in ("AAA", "BBB")])
    fund_store.put_companies([("AAA", "0000000001")])
    monkeypatch.setattr(board_record, "time", SimpleNamespace(time=lambda: float(next(clock))))     # one tick a record
    ledger.take_notes()


def _fetch(monkeypatch, peers, **kw):
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"n": len(peers), "peers": peers})
    engine.run(no_fetch=False, provider="evren", run_id="r", **kw)


def _rows():
    return [(r["recorded_at"], r["ticker"], json.loads(r["peers"])) for r in rawstore.query(
        "SELECT * FROM relatedness_record ORDER BY recorded_at, ticker", db="relatedness")]


def test_a_run_is_recorded_whole_and_only_when_it_changed_a_score(monkeypatch):
    _fetch(monkeypatch, FIRST)
    first = [(1.0, "AAA", [{"peer": "BBB", "score": 0.42}]), (1.0, "BBB", [{"peer": "AAA", "score": 0.42}]), (1.0, "LONE", [])]
    assert _rows() == first
    _fetch(monkeypatch, FIRST)
    assert _rows() == first, "the same scores are no new record"
    _fetch(monkeypatch, {**FIRST, "BBB": [{"peer": "AAA", "score": 0.4}]})
    assert _rows()[:3] == first and [(at, t) for at, t, _ in _rows()[3:]] == [(2.0, "AAA"), (2.0, "BBB"), (2.0, "LONE")]
    assert _rows()[4][2] == [{"peer": "AAA", "score": 0.4}]
    _fetch(monkeypatch, FIRST)
    assert len(_rows()) == 9, "a run is compared with the newest record, not with any"


def test_a_row_says_which_company_run_and_rule_it_came_from(monkeypatch):
    _fetch(monkeypatch, FIRST)
    a, _, lone = rawstore.query("SELECT * FROM relatedness_record ORDER BY ticker", db="relatedness")
    assert (a["security_id"], a["cik"], a["rule_version"], a["run_id"]) == ("sym:AAA", "0000000001", config.SCORE_RULE, "r")
    assert (lone["security_id"], lone["cik"]) == (None, None)
    assert ledger.take_notes() == ["Recorded the peers of 3 companies on Relatedness."]


def test_a_sliced_run_and_one_that_scored_nothing_are_not_recorded(monkeypatch):
    _fetch(monkeypatch, FIRST, tickers=["AAA"])
    _fetch(monkeypatch, FIRST, limit=1)
    _fetch(monkeypatch, {"AAA": [], "BBB": []})
    assert _rows() == []


def test_the_rescoring_by_hand_is_recorded_too(monkeypatch):
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"peers": FIRST})
    engine.score(only_if_new=False)
    assert len(_rows()) == 3
