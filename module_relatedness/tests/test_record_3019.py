"""The record of Relatedness's runs (#3019): every company's peers, of each Fetch that changed a score."""
from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from revenuechaser.app import runners
from revenuechaser.core import board_record, job_lock, ledger, rawstore
from revenuechaser.module_relatedness import config, engine, report, v2_split
from revenuechaser.rcdata.tests import fund_store, prices_store

FIRST = {"AAA": [{"peer": "BBB", "score": 0.42, "percentile": 99.0}], "BBB": [{"peer": "AAA", "score": 0.42}], "LONE": []}


@pytest.fixture(autouse=True)
def stores(rawstore_tmp_db, monkeypatch, tmp_path):
    clock = iter(range(1, 100))
    prices_store.put_bars([{"ticker": t, "session_date": "2026-12-23", "close": 1.0} for t in ("AAA", "BBB")])
    fund_store.put_companies([("AAA", "0000000001")])
    monkeypatch.setattr(board_record, "time", SimpleNamespace(time=lambda: float(next(clock))))     # one tick a record
    monkeypatch.setattr(runners, "RELATEDNESS_JSON", tmp_path / "relatedness.json")
    monkeypatch.setattr(runners, "RELATEDNESS_PEERS_DIR", tmp_path / "peers" / "peers")
    monkeypatch.setattr(runners, "_write_board", lambda *a, **k: a[0])
    monkeypatch.setattr(runners, "_freeze_run_id", lambda: "r")
    monkeypatch.setattr(report, "render_relatedness_board", lambda payload: ("<html></html>", None))
    monkeypatch.setattr(report, "detail_parts", lambda payload: {})
    monkeypatch.setattr(v2_split, "head_part", lambda payload: {})
    ledger.take_notes()


def _payload(peers, similarity="embedding", as_of=None):
    return {"as_of": as_of or datetime.now(timezone.utc).isoformat(), "n": len(peers), "companies": [], "peers": peers,
            "similarity": similarity, "score_rule": config.SCORE_RULE}


def _fetch(monkeypatch, peers, no_fetch=False, **kw):
    monkeypatch.setattr(engine, "run", lambda **k: _payload(peers, **kw))
    runners.run_relatedness(None, no_fetch=no_fetch)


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
    fewer = {t: p for t, p in FIRST.items() if t != "LONE"}
    _fetch(monkeypatch, fewer)
    _fetch(monkeypatch, fewer)
    assert len(_rows()) == 11, "a company that left is in no newer record"


def test_an_older_run_is_not_recorded_over_a_newer_one(monkeypatch):
    _fetch(monkeypatch, FIRST)
    ledger.take_notes()
    _fetch(monkeypatch, {"AAA": [{"peer": "BBB", "score": 0.1}]}, as_of="1970-01-01T00:00:01+00:00")
    assert len(_rows()) == 3 and ledger.take_notes() == [
        "Relatedness peers not recorded: the record already holds a newer run."]


def test_a_fetch_leaves_the_record_to_the_run_that_holds_the_board(monkeypatch):
    monkeypatch.setattr(job_lock, "acquire", lambda name, wait: nullcontext(False))
    _fetch(monkeypatch, FIRST)
    assert _rows() == [] and "another run holds the board" in ledger.take_notes()[0]


def test_a_row_says_which_company_run_and_rule_it_came_from(monkeypatch):
    _fetch(monkeypatch, FIRST)
    a, _, lone = rawstore.query("SELECT * FROM relatedness_record ORDER BY ticker", db="relatedness")
    assert (a["security_id"], a["cik"], a["rule_version"], a["run_id"]) == ("sym:AAA", "0000000001", config.SCORE_RULE, "r")
    assert (lone["security_id"], lone["cik"]) == (None, None)
    assert ledger.take_notes() == ["Recorded the peers of 3 companies on Relatedness."]


def test_scores_made_without_the_embedder_carry_a_rule_of_their_own(monkeypatch):
    _fetch(monkeypatch, FIRST, similarity="tags")
    assert {r["rule_version"] for r in rawstore.query("SELECT * FROM relatedness_record", db="relatedness")} == {
        config.SCORE_RULE + "/tags"}


def test_a_record_that_fails_comes_after_the_board(monkeypatch):
    done = []
    monkeypatch.setattr(runners, "_write_board", lambda *a, **k: done.append("board"))
    monkeypatch.setattr(board_record, "companies", lambda tickers: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        _fetch(monkeypatch, FIRST)
    assert done == ["board"]


def test_a_refresh_and_a_run_that_scored_nothing_are_not_recorded(monkeypatch):
    _fetch(monkeypatch, FIRST, no_fetch=True)
    _fetch(monkeypatch, {"AAA": [], "BBB": []})
    assert _rows() == []


def test_the_rescoring_by_hand_is_recorded_too(monkeypatch):
    monkeypatch.setattr(engine, "_run", lambda *a, **k: _payload(FIRST))
    engine.score(only_if_new=False)
    assert len(_rows()) == 3
