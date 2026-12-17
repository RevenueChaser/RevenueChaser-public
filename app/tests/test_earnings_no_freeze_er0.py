"""The Earnings Fetch no longer writes the forecast ledger (RC-ER0, retiring the #580 freeze hook).

``run_earnings_range`` renders the board and stops: it never calls ``ledger.freeze_board``, so a Radar Fetch leaves
``forecast_ledger`` and the four retired Radar tables untouched.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.core import ledger

DAY = date(2026, 10, 16)
CARDS = [type("C", (), {"ticker": "AAA"})()]


class FakePipeline:
    input_sources: dict = {}

    def __init__(self, *a, **k):
        self._filter_stats = {"total": 1, "filtered": 0, "passed": 1, "bypassed": 0, "by_reason": {}}
        self.input_sources = {}

    def run(self, *a, **k):
        return list(CARDS)


@pytest.fixture
def order(monkeypatch):
    """Stub the calendar read, the pipeline and the renderer; record the order of every step."""
    calls: list[str] = []
    from revenuechaser.module_earnings_radar import report as er_report

    monkeypatch.setattr(runners, "_fetch_calendar_range",
                        lambda start, end: (calls.append("calendar"), ([{"ticker": "AAA"}], {}))[1])
    monkeypatch.setattr(runners, "EarningsPipeline", FakePipeline)
    monkeypatch.setattr(runners, "_compute_nrc_results", lambda cards: {})
    monkeypatch.setattr(er_report, "export_html", lambda *a, **k: calls.append("render"))
    ledger.take_notes()
    return calls


def test_a_fetch_renders_and_never_freezes(order, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the Earnings Fetch wrote the forecast ledger")

    monkeypatch.setattr(ledger, "freeze_board", boom)
    runners.run_earnings_range(None, DAY, DAY)
    assert order == ["calendar", "render"]
