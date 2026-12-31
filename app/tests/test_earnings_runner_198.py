"""#198 E-3 (E23): a dashboard Fetch that scores 0 cards says so. Offline.

The watch-list augmentation (E15) this file also covered was removed with #1860: the served calendar already lists
names with no time of day.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.app.jobs import JobMessage


@pytest.fixture
def latest(monkeypatch):
    path = runners.OUTPUT_DIR / "t198" / "earnings_radar_latest.html"   # OUTPUT_DIR is the test redirect
    path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(runners, "EARNINGS_LATEST", path)
    return path


class _StubPipeline:
    last = None

    def __init__(self, tickers, raw_cal, etf_quadrant_map=None):
        _StubPipeline.last = self
        self.tickers, self.raw_cal = tickers, raw_cal
        self.input_sources = {"calendar": {"av": 0, "missing": 0, "av_as_of": None}}
        self._filter_stats = {"total": len(tickers), "passed": 0, "bypassed": 0, "filtered": len(tickers),
                              "by_reason": {"OI": len(tickers)}, "excluded": []}

    def run(self, use_preselect=True):
        return []


def _patch_calendar(monkeypatch, events, raw_cal):
    monkeypatch.setattr(runners, "_fetch_calendar_range", lambda s, e: (list(events), dict(raw_cal)))
    monkeypatch.setattr(runners, "EarningsPipeline", _StubPipeline)
    monkeypatch.setattr("revenuechaser.module_sector_rotation.engine.rotation_quadrant_map", lambda *a, **k: {})

    def fake_export(cards, events, nrc, filename=None, filter_stats=None, provider_health=None, notice=None,
                    run_at=None, data_day=None):
        runners.EARNINGS_LATEST.write_text("<html>board</html>", encoding="utf-8")

    monkeypatch.setattr("revenuechaser.module_earnings_radar.report.export_html", fake_export)


def _event(t):
    return {"ticker": t, "earnings_date": date(2026, 9, 8), "earnings_time": "BMO", "source": "Finnhub"}


class TestZeroCardsSayWhy:
    def test_all_filtered_run_raises_a_message_and_writes_the_board(self, latest, monkeypatch):
        _patch_calendar(monkeypatch, [_event("AAA"), _event("BBB")], {"AAA": _event("AAA"), "BBB": _event("BBB")})
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, date(2026, 9, 8), date(2026, 9, 8))
        assert "2" in exc.value.message and "filter" in exc.value.message.lower()
        assert "OI" in exc.value.message
        assert latest.exists()

    def test_scoring_failures_are_not_blamed_on_the_filters(self, latest, monkeypatch):
        class AllPassedNoneScored(_StubPipeline):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._filter_stats = {"total": 2, "passed": 2, "bypassed": 0, "filtered": 0,
                                      "by_reason": {}, "excluded": []}

        _patch_calendar(monkeypatch, [_event("AAA"), _event("BBB")], {"AAA": _event("AAA"), "BBB": _event("BBB")})
        monkeypatch.setattr(runners, "EarningsPipeline", AllPassedNoneScored)
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, date(2026, 9, 8), date(2026, 9, 8))
        assert "could not be scored" in exc.value.message
