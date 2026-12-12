"""#1640 part 3: Earnings Radar's IV30 and IV rank from the stored ``iv_daily``, not UW's screener fields."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.module_earnings_radar import pipeline


def _rows(source, values, start=date(2026, 1, 2)):
    return [{"session_date": start + timedelta(days=i), "volatility": v, "source": source, "days": 30}
            for i, v in enumerate(values)]


def test_iv_rank_is_where_today_sits_between_the_years_low_and_high():
    got = pipeline.iv_summary(_rows("uw", [0.20, 0.40, 0.30]))
    assert got == {"iv30": 0.30, "iv_rank": pytest.approx(50.0), "iv_source": "uw", "iv_rank_sources": ["uw"]}


def test_the_source_with_the_newest_session_wins_and_a_tie_goes_to_uw():
    uw = _rows("uw", [0.2, 0.3])                                    # newest 3 Jan
    ibkr = _rows("ibkr", [0.5, 0.6, 0.4])                           # newest 4 Jan
    assert pipeline.iv_summary(uw + ibkr)["iv_source"] == "ibkr"
    assert pipeline.iv_summary(uw + _rows("ibkr", [0.5, 0.6]))["iv_source"] == "uw"


def test_thetadata_newest_wins_and_its_rank_reads_the_ibkr_year_before_it():
    """#2019: the chain starts on 11 Dec 2026, so one ThetaData day ranks against the IBKR days before it."""
    ibkr = _rows("ibkr", [0.20, 0.60, 0.40])                       # 2-4 Jan
    td = _rows("thetadata", [0.30, 0.50], start=date(2026, 1, 4))   # 4-5 Jan: 4 Jan is ThetaData's, not IBKR's
    got = pipeline.iv_summary(ibkr + td)
    assert got["iv_source"] == "thetadata" and got["iv30"] == 0.50
    assert got["iv_rank"] == pytest.approx(75.0), "range 0.20-0.60 from IBKR's 2-3 Jan and ThetaData's 4-5 Jan"
    assert got["iv_rank_sources"] == ["ibkr", "thetadata"]


def test_only_the_last_year_of_sessions_counts_and_a_flat_range_has_no_rank():
    old_high = _rows("uw", [0.9] + [0.3] * pipeline.IV_RANK_SESSIONS)
    assert pipeline.iv_summary(old_high)["iv_rank"] is None, "the 0.9 is older than the window; the rest is flat"
    assert pipeline.iv_summary([]) == {} and pipeline.iv_summary([{"volatility": None}]) == {}


def test_iv_from_store_reads_every_name_once(monkeypatch):
    seen = []

    def iv_history(names, start=None, end=None, days=30, source=None):
        seen.append((tuple(names), days))
        return [{"ticker": "AAA", **r} for r in _rows("uw", [0.2, 0.4])]
    monkeypatch.setattr(pipeline.read, "iv_history", iv_history)
    got = pipeline.iv_from_store(["aaa", "BBB", "AAA"])
    assert seen == [(("AAA", "BBB"), 30)]
    assert got == {"AAA": {"iv30": 0.4, "iv_rank": 100.0, "iv_source": "uw"}}
