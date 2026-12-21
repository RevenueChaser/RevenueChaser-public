"""#2334 NC2-D8: a Value Chain sync from a stopped SEC form fetch says so.

The nightly sync ran on 12 Dec 2026 from business sections whose newest filing was 4 Dec, and ``last_sync`` read as
a fresh one. The sync now asks the needs API how new its input is (``sec.business``, judged on the whole table since
#2377) and its job message names a stale input.
"""
from __future__ import annotations

import pytest

from revenuechaser.app import runners
from revenuechaser.app.jobs import JobMessage
from revenuechaser.module_value_chain import engine, report
from revenuechaser.rcdata.needs import serve


def _summary(state, newest, lag, bound=14):
    return {"state": state, "freshness": {"as_of_session": newest, "lag_sessions": lag, "max_lag": bound}}


def test_the_input_state_is_the_needs_apis_judgement(monkeypatch):
    asked = []
    monkeypatch.setattr(serve, "summary", lambda need, **kw: asked.append(need) or _summary("stale", "2026-12-04", 17))
    assert engine._input_state() == {"need": "sec.business", "state": "stale", "newest": "2026-12-04",
                                     "lag_days": 17, "max_lag_days": 14}
    assert asked == ["sec.business"]


def test_an_unreadable_summary_never_fails_the_sync(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no serving file")

    monkeypatch.setattr(serve, "summary", boom)
    assert engine._input_state() is None


@pytest.mark.parametrize("state, tail", [
    ("stale", " The SEC business sections it read are stale: newest filing 2026-12-04, 17 days old (bound 14)."),
    ("fresh", ""),
])
def test_the_job_message_names_a_stale_input(monkeypatch, tmp_path, state, tail):
    payload = {"fetch": {"fetched": 0, "cached": 4812, "corpus": "layer"}, "edges": [{}] * 9,
               "input": {"need": "sec.business", "state": state, "newest": "2026-12-04", "lag_days": 17,
                         "max_lag_days": 14}}
    monkeypatch.setattr(engine, "run", lambda no_fetch=False, **kw: payload)
    monkeypatch.setattr(report, "render_value_chain_dashboard", lambda p: "<html></html>")
    monkeypatch.setattr(runners, "_write_output", lambda *a, **k: tmp_path / "x")
    with pytest.raises(JobMessage) as exc:
        runners.run_value_chain(None, no_fetch=False)
    assert exc.value.message == ("Read 4,812 filings from the SEC layer; 9 supplier / customer links on the board."
                                 + tail)
