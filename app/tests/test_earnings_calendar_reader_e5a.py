"""E5a (#372): the Earnings Fetch builds its events from the served calendar, pair by pair.

Since #1860 the served calendar is the only source (``stored_inputs.av_calendar_items``: Finnhub, then Alpha Vantage;
``test_earnings_calendar_av_1983`` covers the reader). The ``option_screener_daily`` reader and the live UW calendar
this file used to compare were removed. Offline: the board's one reader is patched.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners

DAY = date(2026, 10, 16)              # Friday
SATURDAY = date(2026, 10, 17)


def _item(ticker, **over):
    return {"symbol": ticker, "street_mean_est": 1.25, "report_time": "premarket", "source": "Finnhub", **over}


@pytest.fixture
def stored(monkeypatch):
    """``stored({(day, session): [item, ...]})``: what the board's reader answers for this test."""
    from revenuechaser.module_earnings_radar import stored_inputs
    seen = []

    def make(pairs: dict):
        def read(days, today=None):
            seen.append(list(days))
            return dict(pairs), date(2026, 10, 12)
        monkeypatch.setattr(stored_inputs, "av_calendar_items", read)
        return seen

    return make


def test_premarket_still_wins_in_raw_cal_when_both_pairs_are_served(stored):
    stored({(DAY, "premarket"): [_item("AAA", full_name="AAA premarket")],
            (DAY, "afterhours"): [_item("AAA", full_name="AAA afterhours")]})

    _, raw_cal = runners._fetch_calendar_days([DAY])

    assert raw_cal["AAA"]["full_name"] == "AAA premarket"


def test_a_failing_reader_does_not_fail_the_fetch(monkeypatch):
    from revenuechaser.module_earnings_radar import stored_inputs

    def boom(days, today=None):
        raise RuntimeError("serving file locked")

    monkeypatch.setattr(stored_inputs, "av_calendar_items", boom)

    events, raw_cal = runners._fetch_calendar_days([DAY])

    assert events == [] and raw_cal == {}
    assert runners._CALENDAR_SOURCES == {"av": 0, "missing": 2, "av_as_of": None}


def test_weekends_are_skipped(stored):
    stored({(DAY, "premarket"): [_item("AAA")], (DAY, "afterhours"): [],
            (SATURDAY, "premarket"): [_item("ZZZ")]})

    events, _ = runners._fetch_calendar_days([SATURDAY, DAY])

    assert [e["earnings_date"] for e in events] == [DAY]
    assert runners._CALENDAR_SOURCES["av"] == 2
