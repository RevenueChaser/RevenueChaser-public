"""#198 E-3: runner behaviour — preselect applied (500 cap), bounded scoring pool (E14), zero cards say so (E23).

Offline: a probe on the per-ticker tape read counts what is scored; ``rawstore_tmp_db`` keeps reads off the real
store. No provider client since #1860.
"""
import threading
import time
from datetime import date

import pytest

from revenuechaser.module_earnings_radar import pipeline as pl
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline


@pytest.fixture(autouse=True)
def _isolate(rawstore_tmp_db):
    return rawstore_tmp_db


class _Probe:
    """Stands in for the per-ticker tape read, the first step of ``_score``: records which names were scored and
    how many ran at once."""

    def __init__(self, delay=0.0, boom=()):
        self.rows_calls = []
        self.delay = delay
        self.boom = set(boom)
        self._lock = threading.Lock()
        self.active = 0
        self.peak = 0

    def __call__(self, ticker):
        with self._lock:
            self.rows_calls.append(ticker)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            if ticker in self.boom:
                raise RuntimeError("scoring blew up")
            return {}, []
        finally:
            with self._lock:
                self.active -= 1


def _strong():
    return {"close": "50", "call_volume": "5000", "put_volume": "5000", "total_open_interest": "50000",
            "call_premium": "400000", "put_premium": "300000"}


def _weak():
    return {"close": "50", "call_volume": "5000", "put_volume": "5000", "total_open_interest": "10",
            "call_premium": "400000", "put_premium": "300000"}


def _run(tickers, screener, probe=None, watchlist=None, em=0.05):
    probe = probe or _Probe()
    cal = {t: {"earnings_date": "2026-08-14", "full_name": t, "sector": "Technology",
               "expected_move_perc": em} for t in tickers}
    p = EarningsPipeline(tickers, cal_meta=cal)
    p._screener_cache = screener
    p._earnings_rows = probe
    cards = p.run(use_preselect=True, watchlist=watchlist or set())
    return p, probe, cards


def _tickers(n):
    return [f"T{i:02d}" for i in range(n)]


class TestPreselectApplied:
    def test_failing_names_are_not_scored_and_not_fetched(self):
        ts = _tickers(25)
        scr = {t: (_weak() if i % 5 == 0 else _strong()) for i, t in enumerate(ts)}   # 5 weak
        p, probe, cards = _run(ts, scr)
        weak = {t for i, t in enumerate(ts) if i % 5 == 0}
        assert {c.ticker for c in cards} == set(ts) - weak
        assert not weak & set(probe.rows_calls)             # an excluded name is not scored
        assert {e["ticker"] for e in p._filter_stats["excluded"]} == weak
        assert all(p._filter_outcome[t][0] == "excluded" for t in weak)

    def test_the_500_cap_is_applied_and_the_rest_are_recorded(self, monkeypatch):
        monkeypatch.setattr(pl, "MAX_DEEP_CHECKS_PER_DAY", 6)
        ts = _tickers(25)
        scr = {t: _strong() for t in ts}
        p, probe, cards = _run(ts, scr)
        assert len(cards) == 6
        assert len(set(probe.rows_calls)) == 6
        capped = [e for e in p._filter_stats["excluded"] if e["reasons"] == ["cap"]]
        assert len(capped) == 19
        assert p._filter_stats["passed"] == 6
        assert p._filter_stats["by_reason"]["cap"] == 19
        assert p._filter_stats["total"] == 25
        assert all(p._filter_outcome[e["ticker"]] == ("excluded", ["cap"]) for e in capped)
        assert {c.filter_status for c in cards} == {"passed"}
        assert p._filter_stats["filtered"] == 19

    def test_watchlist_names_bypass_the_gates_and_come_first_under_the_cap(self, monkeypatch):
        monkeypatch.setattr(pl, "MAX_DEEP_CHECKS_PER_DAY", 3)
        ts = _tickers(25)
        scr = {t: _strong() for t in ts}
        scr["T24"] = _weak()
        p, probe, cards = _run(ts, scr, watchlist={"T24"})
        assert "T24" in {c.ticker for c in cards}
        assert p._filter_outcome["T24"][0] == "bypassed"

    def test_a_small_run_is_not_filtered(self):
        ts = _tickers(5)
        scr = {t: _weak() for t in ts}
        p, probe, cards = _run(ts, scr)
        assert len(cards) == 5


class TestBoundedScoringPool:
    def test_scoring_runs_concurrently_but_never_beyond_the_bound(self, monkeypatch):
        monkeypatch.setattr(pl, "SCORE_WORKERS", 3)
        ts = _tickers(24)
        p, probe, cards = _run(ts, {t: _strong() for t in ts}, _Probe(delay=0.02))
        assert len(cards) == 24
        assert 1 < probe.peak <= 3

    def test_one_workers_is_serial(self, monkeypatch):
        monkeypatch.setattr(pl, "SCORE_WORKERS", 1)
        ts = _tickers(22)
        p, probe, cards = _run(ts, {t: _strong() for t in ts}, _Probe(delay=0.005))
        assert len(cards) == 22 and probe.peak == 1

    def test_a_failing_ticker_does_not_drop_the_others(self):
        ts = _tickers(22)
        p, probe, cards = _run(ts, {t: _strong() for t in ts}, _Probe(boom={"T03"}))
        assert {c.ticker for c in cards} == set(ts) - {"T03"}

    def test_a_failing_ticker_is_counted_in_the_run_record(self):
        """08.1-F4: a name whose scoring raised is counted in ``input_sources``, not only logged."""
        ts = _tickers(22)
        p, probe, cards = _run(ts, {t: _strong() for t in ts}, _Probe(boom={"T03", "T07"}))
        assert p.input_sources["scoring"] == {"attempted": 22, "failed": 2, "failed_tickers": ["T03", "T07"]}

    def test_the_transcripts_are_read_once_before_the_workers_start(self, monkeypatch):
        """08.1-F3: ``run`` warms R8's transcripts itself, so the scoring workers never each read the store."""
        from revenuechaser.module_earnings_radar import store_reads
        calls = []
        monkeypatch.setattr(store_reads, "transcript_halves",
                            lambda tickers: calls.append(threading.current_thread().name) or ({}, {}))
        monkeypatch.setattr(pl, "SCORE_WORKERS", 4)
        ts = _tickers(22)
        _run(ts, {t: _strong() for t in ts}, _Probe(delay=0.003))
        assert calls == [threading.current_thread().name]

    def test_card_order_does_not_depend_on_completion_order(self):
        ts = _tickers(22)
        _, _, cards = _run(ts, {t: _strong() for t in ts}, _Probe(delay=0.003))
        keys = [(-(c.confidence_score + c.pre_score), -c.expected_move_pct) for c in cards]
        assert keys == sorted(keys)


class TestProviderEarningsRows:
    def test_one_request_serves_the_event_and_the_history(self):
        from revenuechaser.core.providers.result import ProviderResult
        from revenuechaser.core.providers.unusual_whales import UWClient
        calls = []
        uw = UWClient.__new__(UWClient)
        uw.get_result = lambda ep, params=None: calls.append(ep) or ProviderResult(
            "ok", {"data": [{"a": 1}, {"a": 2}]}, None, ep)
        assert uw.earnings_rows("AAPL") == [{"a": 1}, {"a": 2}]
        assert uw.earnings_data("AAPL") == {"a": 1}
        assert uw.earnings_history("AAPL") == [{"a": 1}, {"a": 2}]
        assert calls == ["/earnings/AAPL"] * 3
