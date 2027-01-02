"""#1640 part 3: Earnings Radar's IV30 and IV rank from the stored ``iv_daily``, not UW's screener fields."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.module_earnings_radar import pipeline


def _rows(source, values, start=date(2026, 1, 2)):
    return [{"session_date": start + timedelta(days=i), "volatility": v, "source": source, "days": 30}
            for i, v in enumerate(values)]


def _summary(rows):
    """Read on the day of the newest row."""
    return pipeline.iv_summary(rows, max((r["session_date"] for r in rows if r.get("session_date")), default=None))


def test_a_volatility_older_than_a_trading_week_is_none_of_today():
    """#3527: names a source that ended priced last kept its rank for good. 2 Jan 2026 is a Friday."""
    rows = _rows("uw", [0.2, 0.4], start=date(2026, 1, 1))
    assert pipeline.iv_summary(rows, date(2026, 1, 9))["iv30"] == 0.4              # five sessions later
    assert pipeline.iv_summary(rows, date(2026, 1, 12)) == pipeline.iv_summary(rows, date(2026, 12, 31)) == {}
    fresh = _rows("thetadata", [0.3, 0.5], start=date(2026, 1, 11))
    assert pipeline.iv_summary(rows + fresh, date(2026, 1, 13))["iv_source"] == "thetadata"


def test_iv_rank_is_where_today_sits_between_the_years_low_and_high():
    got = _summary(_rows("uw", [0.20, 0.40, 0.30]))
    assert got == {"iv30": 0.30, "iv_rank": pytest.approx(50.0), "iv_source": "uw"}


def test_the_source_with_the_newest_session_wins_and_a_tie_goes_to_uw():
    uw = _rows("uw", [0.2, 0.3])                                    # newest 3 Jan
    ibkr = _rows("ibkr", [0.5, 0.6, 0.4])                           # newest 4 Jan
    assert _summary(uw + ibkr)["iv_source"] == "ibkr"
    assert _summary(uw + _rows("ibkr", [0.5, 0.6]))["iv_source"] == "uw"


def test_only_the_last_year_of_sessions_counts_and_a_flat_range_has_no_rank():
    old_high = _rows("uw", [0.9] + [0.3] * pipeline.IV_RANK_SESSIONS)
    assert _summary(old_high)["iv_rank"] is None, "the 0.9 is older than the window; the rest is flat"
    assert _summary([]) == {} and _summary([{"volatility": None}]) == {}


def test_iv_from_store_reads_every_name_once(monkeypatch):
    seen = []

    def iv_history(names, start=None, end=None, days=30, source=None):
        seen.append((tuple(names), days))
        return [{"ticker": "AAA", **r} for r in _rows("uw", [0.2, 0.4])]
    monkeypatch.setattr(pipeline.read, "iv_history", iv_history)
    monkeypatch.setattr(pipeline, "today_ny", lambda: date(2026, 1, 5))
    got = pipeline.iv_from_store(["aaa", "BBB", "AAA"])
    assert seen == [(("AAA", "BBB"), 30)]
    assert got == {"AAA": {"iv30": 0.4, "iv_rank": 100.0, "iv_source": "uw"}}
