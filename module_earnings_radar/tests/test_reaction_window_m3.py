"""Review M3 (#197 follow-up): the reaction columns need a year of prices, not 60 sessions.

The year comes from the stored D01 bars only (E5e, #372; no provider since #1860); the other readers still see the
last 60 bars. A stored series that is not current leaves the name with no bars rather than a stale reaction.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.module_earnings_radar import stored_inputs
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.core.tests.d01_seed import write_d01


@pytest.fixture(autouse=True)
def _isolate(rawstore_tmp_db):
    return rawstore_tmp_db


def _sessions(n, end=date(2026, 10, 7)):
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return [{"date": x.isoformat(), "close": 100.0 + i * 0.1} for i, x in enumerate(reversed(days))]


def _prints():
    # four completed prints, one quarter (~63 sessions) apart, all before the 60-session window
    return [{"report_date": d, "actual_eps": 1.0, "street_mean_est": 0.9, "report_time": "premarket"}
            for d in ("2026-09-02", "2026-06-03", "2026-03-04", "2025-12-03")]


def _card(monkeypatch, now):
    from revenuechaser.core import calendar
    from revenuechaser.module_earnings_radar import stored_inputs
    write_d01([
        {"ticker": "AAPL", "session_date": date.fromisoformat(b["date"]), "open": b["close"], "high": b["close"],
         "low": b["close"], "close": b["close"], "volume": 1000.0, "source": "uw"} for b in _sessions(400)])
    monkeypatch.setattr(calendar, "_now", lambda: now)
    p = EarningsPipeline(["AAPL"], cal_meta={"AAPL": {
        "earnings_date": "2026-11-05", "full_name": "Aple", "sector": "Technology",
        "expected_move_perc": 0.05}})
    p._screener_cache = {"AAPL": {"close": "100", "call_volume": "0", "put_volume": "0",
                                  "total_open_interest": "0"}}
    p._earnings_tape = {"AAPL": [{"report_date": "2026-11-05"}, *_prints()]}
    p._dgs10_cache = {}
    p._ohlc_bars = stored_inputs.ohlc_bars(["AAPL"])
    return p, p._score("AAPL")


def test_the_stored_d01_series_serves_all_four_reaction_columns(monkeypatch):
    """When D01 holds the year and its last bar is the latest complete session, all four columns fill from it."""
    p, card = _card(monkeypatch, datetime(2026, 10, 7, 21, 0, tzinfo=timezone.utc))
    assert p.input_sources["ohlc"] == {"stored": 1, "missing": 0}
    assert card.earn_m1_pct and card.earn_m2_pct and card.earn_m3_pct and card.earn_m4_pct


def test_a_stale_stored_series_leaves_the_name_without_bars(monkeypatch):
    """#1860: no provider is asked for a missing session; the reactions are missing, never measured on a stale close."""
    p, card = _card(monkeypatch, datetime(2026, 10, 9, 21, 0, tzinfo=timezone.utc))   # store ends two sessions back
    assert p.input_sources["ohlc"] == {"stored": 0, "missing": 1}
    assert not (card.earn_m1_pct or card.earn_m2_pct or card.earn_m3_pct or card.earn_m4_pct)


@pytest.mark.parametrize("label, session", [
    ("premarket", "premarket"), ("pre-market", "premarket"), ("BMO", "premarket"), ("am", "premarket"),
    ("post-market", "afterhours"), ("amc", "afterhours"), ("pm", "afterhours"), ("dmh", None), (None, None)])
def test_the_calendar_reads_a_report_time_as_the_reaction_does(label, session):
    """#2241 xs2-28-I6: one rule for before the open / after the close, ``core.reaction_anchor.timing_kind``."""
    assert stored_inputs._calendar_session(label) == session
