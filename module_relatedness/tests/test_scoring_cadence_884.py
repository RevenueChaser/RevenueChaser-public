"""#884: the scoring step (``--score``) rescores only when the SEC reads brought something new.

It had a timer of its own, Saturday 07:30, until 27 Dec 2026 (avo, "sil"): the weekly Sunday run
(``RC-Relatedness-OffPeak``, 22:15) scores every pair and saves the same tables. The step stays as a command.

What that needs of ``engine.score`` (``--score``), on top of what ``test_weekly_scoring_884.py`` already pins:

- its gate reads the service's ``company.profile`` answers where they are, the whole board, inside the job lock
  (#894 step 3b: it copied them into the board's tables until then, and #1520 retired those). Each answer carries
  the time the service asked, so a new answer is seen the day it lands;
- reading them is free: no model call and no SEC request, so when the service read nothing there is nothing to do,
  and nothing is written.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from revenuechaser.core import automations as A
from revenuechaser.core import job_lock, rawstore
from revenuechaser.module_relatedness import config, engine, report

NOW = datetime(2026, 11, 20, 4, 20, 9, tzinfo=timezone.utc)
PEERS = {"AAA": [{"peer": "BBB", "score": 0.42}], "BBB": [{"peer": "AAA", "score": 0.42}]}
PAYLOAD = {"as_of": NOW.isoformat(), "n": 2, "companies": [{"ticker": "AAA"}, {"ticker": "BBB"}],
           "peers": PEERS, "n_pairs": 1, "n_scored": 1, "similarity": "embedding",
           "score_rule": config.SCORE_RULE}
BOARD = ["AAA", "BBB"]


@pytest.fixture
def saved_payload(tmp_path, monkeypatch):
    path = tmp_path / "relatedness_latest.json"
    path.write_text(json.dumps(PAYLOAD), encoding="utf-8")
    monkeypatch.setattr(engine.config, "RELATEDNESS_JSON", path)
    monkeypatch.setattr(engine, "select_pilot", lambda: list(BOARD))
    monkeypatch.setattr("revenuechaser.module_relatedness.store.save_scores", lambda p: None)
    return PAYLOAD


def _answers(monkeypatch, seen: list, fetched_at):
    """The service's answers, as ``engine.service_rows`` reads them: the two companies the payload serves, with a tag
    each (the reuse gate compares the served set too, #2365), asked at ``fetched_at``."""
    rows = [{"ticker": t, "fetched_at": fetched_at, "attributes": {"products": ["x"]}} for t in BOARD]
    monkeypatch.setattr(engine, "service_rows", lambda tickers=None: seen.append(tickers) or rows)
    monkeypatch.setattr(rawstore, "get_all", lambda *a, **k: pytest.fail("a board table was read for a profile"))


def _fake_run(monkeypatch, calls: list):
    def run(no_fetch, tickers, limit, provider="deepseek", model=None, write=None):
        calls.append({"no_fetch": no_fetch, "write": write})
        return dict(PAYLOAD)
    monkeypatch.setattr(engine, "_run", run)


# ── the service's answers, read where they are ──────────────────────────────

def test_a_new_answer_from_the_service_is_scored(saved_payload, monkeypatch):
    """The gate reads the whole board's answers from the service; one newer than the payload is work."""
    seen, calls = [], []
    _answers(monkeypatch, seen, (NOW + timedelta(minutes=5)).timestamp())
    _fake_run(monkeypatch, calls)
    payload = engine.score()
    assert seen == [None]                       # every name, never a slice
    assert "skipped" not in payload and len(calls) == 1
    assert calls[0]["no_fetch"] is True and calls[0]["write"] is True   # no call, and the vectors are cached


def test_a_week_the_service_answered_nothing_is_skipped(saved_payload, monkeypatch):
    seen = []
    _answers(monkeypatch, seen, (NOW - timedelta(days=1)).timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: pytest.fail("nothing to rescore"))
    monkeypatch.setattr("revenuechaser.module_relatedness.store.save_scores",
                        lambda p: pytest.fail("nothing to persist"))
    out = engine.score()
    assert seen == [None]
    assert out["skipped"] and out["as_of"] == PAYLOAD["as_of"]


def test_force_scores_even_when_the_service_answered_nothing(saved_payload, monkeypatch):
    seen, calls = [], []
    _answers(monkeypatch, seen, (NOW - timedelta(days=1)).timestamp())
    _fake_run(monkeypatch, calls)
    assert "skipped" not in engine.score(only_if_new=False)
    assert seen == [] and len(calls) == 1      # --force does not even look


def test_the_gate_waits_for_the_lock(saved_payload, monkeypatch):
    """A Fetch holds the board: the scoring step reads nothing and writes nothing."""
    seen = []
    _answers(monkeypatch, seen, (NOW + timedelta(minutes=5)).timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: pytest.fail("the lock was not honoured"))
    with job_lock.acquire("relatedness", wait=0) as got:
        assert got
        with pytest.raises(engine.AlreadyRunning):
            engine.score()
    assert seen == []


# ── the rows the server installs ─────────────────────────────────────────────

def test_no_timer_runs_the_scoring_step():
    """avo, 27 Dec 2026 ("sil"): the Sunday Fetch scores every pair and saves the same tables, so ``--score`` is a
    command a person runs, and the board's own text names no Saturday step."""
    assert not [e.name for e in A.REGISTRY if "--score" in e.args]
    assert "Saturday" not in report.help_body(PAYLOAD) and "weekly Sunday run" in report.help_body(PAYLOAD)


def test_the_profiling_row_is_still_its_own_job_and_weekly_too():
    """Weekly since avo's word of 20 Nov 2026 -- the schedule the installed homesrv timer has had since 16 Nov."""
    e = A.entry("RC-Relatedness-OffPeak")
    # Since #1255 that run asks the dashboard for the board's whole-board Fetch instead of writing itself.
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", "relatedness")
    assert e.schedule == "weekly Sunday 22:15 (local)"
    assert not e.fortnightly
