"""The Earnings Fetch keeps its ``input_sources`` in the job record (#1983 follow-up).

Before this, the calendar coverage (UW stored, AV, live, ``av_as_of``) lived only on the pipeline object and was lost
when the job ended, so nobody could tell afterwards which calendar a board was built from. Now every ending of the
Fetch (cards, no cards, no calendar) hands it to the job as ``counts``, which ``ops.job_runs2`` keeps.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import jobs, runners
from revenuechaser.core import ledger

DAY = date(2026, 12, 9)
CAL = {"stored": 0, "live": 0, "session": None, "av": 4, "av_as_of": "2026-12-05"}


class FakePipeline:
    cards: list = []

    def __init__(self, *a, **k):
        self.screener_result = None
        self._filter_stats = {"total": 2, "filtered": 2, "passed": 0, "bypassed": 0,
                              "by_reason": {"no screener row": 2}}
        self.input_sources = {"calendar": None, "options": {"stored": 0, "live": 0}}

    def run(self, *a, **k):
        return list(FakePipeline.cards)


@pytest.fixture
def recorded(monkeypatch):
    """Stub everything around the runner and record the counts the job hands to the run log."""
    from revenuechaser.module_earnings_radar import freeze as er_freeze
    from revenuechaser.module_earnings_radar import report as er_report

    def calendar(uw, start, end):
        runners._CALENDAR_SOURCES.update(CAL)
        return ([{"ticker": "AAA"}, {"ticker": "BBB"}], {})

    monkeypatch.setattr(runners, "_fetch_calendar_range", calendar)
    monkeypatch.setattr(runners, "_load_watchlist", lambda: set())
    monkeypatch.setattr(runners, "EarningsPipeline", FakePipeline)
    monkeypatch.setattr(runners, "_compute_nrc_results", lambda cards: {})
    monkeypatch.setattr(runners, "_uw_health", lambda uw: None)
    monkeypatch.setattr(runners, "_provider_gap_text", lambda uw: None)
    monkeypatch.setattr(er_report, "export_html", lambda *a, **k: None)
    monkeypatch.setattr(er_report, "screener_problem", lambda r: None)
    monkeypatch.setattr(er_freeze, "freeze_cards", lambda cards, **kw: None)
    monkeypatch.setattr(jobs, "_ensure_worker", lambda: None)
    monkeypatch.setattr(jobs, "_ensure_long_worker", lambda: None)
    seen: list = []
    monkeypatch.setattr(jobs, "_run_log", lambda job_id, fields, counts: seen.append(counts))
    jobs.register("t_earnings_input_sources", lambda uw, **p: runners.run_earnings_range(uw, DAY, DAY), [],
                  requires_uw=False)
    ledger.take_notes()
    FakePipeline.cards = []
    return seen


def _run(seen) -> dict:
    jid = jobs.submit("t_earnings_input_sources")
    jobs.execute(jid)
    assert jobs.get(jid)["status"] == "done"
    counts = [c for c in seen if c]
    assert counts, "the job handed no counts to the run log"
    return counts[-1]


def test_a_fetch_with_cards_records_its_calendar_sources(recorded):
    FakePipeline.cards = [type("C", (), {"ticker": "AAA"})()]
    counts = _run(recorded)
    assert counts["cards"] == 1
    assert counts["calendar_tickers"] == 2
    assert counts["input_sources"]["calendar"] == CAL


def test_a_fetch_with_no_cards_still_records_them(recorded):
    counts = _run(recorded)
    assert counts["cards"] == 0
    assert counts["input_sources"]["calendar"]["av"] == 4
    assert counts["input_sources"]["calendar"]["av_as_of"] == "2026-12-05"


def test_an_empty_calendar_records_the_calendar_read(recorded, monkeypatch):
    def empty(uw, start, end):
        runners._CALENDAR_SOURCES.update(CAL)
        return ([], {})

    monkeypatch.setattr(runners, "_fetch_calendar_range", empty)
    monkeypatch.setattr(runners, "_write_empty_board", lambda *a, **k: None)
    monkeypatch.setattr(runners, "_no_events_text", lambda s, e: ("No earnings.", ""))
    counts = _run(recorded)
    assert counts["calendar_tickers"] == 0
    assert counts["input_sources"]["calendar"] == CAL
