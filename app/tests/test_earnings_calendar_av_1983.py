"""#1983: with UW off (7 Dec 2026), the Earnings Fetch reads its calendar from the served Alpha Vantage calendar
(``fundamentals.earnings_event``) for every pair the stored UW calendar does not cover, before any live UW call.

Offline: the two board readers are patched in the runner tests; the AV reader's own cases patch its one store call.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.module_earnings_radar import stored_inputs

DAY = date(2026, 12, 9)          # Wednesday
AS_OF = date(2026, 12, 6)        # the Sunday the weekly AV fetch ran
AV = "alphavantage/earnings_calendar"


class _UW:
    def __init__(self):
        self.calls = []

    def calendar_day_raw(self, d, session):
        self.calls.append((d, session))
        return []


@pytest.fixture
def readers(monkeypatch):
    def make(av_pairs, av_as_of=AS_OF):
        monkeypatch.setattr(stored_inputs, "calendar_items", lambda days, today=None: ({}, None))
        monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda days, today=None: (dict(av_pairs), av_as_of))
    return make


def test_an_av_pair_is_not_asked_of_uw(readers):
    readers({(DAY, "premarket"): [{"symbol": "AAA", "street_mean_est": 1.1, "report_time": "pre-market"}],
             (DAY, "afterhours"): []})
    fake = _UW()

    events, raw_cal = runners._fetch_calendar_days(fake, [DAY])

    assert fake.calls == [], "UW was asked for a pair the AV calendar answered"
    assert [(e["ticker"], e["earnings_time"], e["source"]) for e in events] == [("AAA", "BMO", "AV")]
    assert raw_cal["AAA"]["street_mean_est"] == 1.1
    assert runners._CALENDAR_SOURCES["av"] == 2 and runners._CALENDAR_SOURCES["live"] == 0


def test_an_av_report_with_no_time_is_an_other_event(readers):
    readers({(DAY, "premarket"): [], (DAY, "afterhours"): [{"symbol": "BBB", "report_time": "",
                                                           "earnings_time": "Other"}]})

    events, _ = runners._fetch_calendar_days(_UW(), [DAY])

    assert [(e["ticker"], e["earnings_time"]) for e in events] == [("BBB", "Other")]


def _rows(*rows):
    return lambda start=None, end=None, cik=None: list(rows)


def _av(ticker, day, time="post-market", as_of=AS_OF, source=AV, est=0.5):
    return {"cik": "1", "ticker": ticker, "report_date": day, "report_time": time, "eps_estimate": est,
            "confirmed": False, "source": source, "source_as_of": as_of}


def test_the_av_reader_groups_rows_by_day_and_session(monkeypatch):
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", _rows(
        _av("AAA", DAY, "pre-market"), _av("BBB", DAY, "post-market"), _av("CCC", DAY, ""),
        _av("DDD", DAY, None, source="sec/filings"), _av("EEE", date(2026, 12, 31))))

    got, as_of = stored_inputs.av_calendar_items([DAY], today=DAY)

    assert as_of == AS_OF
    assert [i["symbol"] for i in got[(DAY, "premarket")]] == ["AAA"]
    assert [i["symbol"] for i in got[(DAY, "afterhours")]] == ["BBB", "CCC"], "an 8-K row is not a calendar row"
    assert got[(DAY, "afterhours")][1]["earnings_time"] == "Other"
    assert got[(DAY, "premarket")][0]["street_mean_est"] == 0.5


def test_a_stale_av_snapshot_answers_nothing(monkeypatch):
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", _rows(
        _av("AAA", DAY, as_of=date(2026, 11, 1))))

    assert stored_inputs.av_calendar_items([DAY], today=DAY) == ({}, None)


def test_a_day_past_the_snapshot_is_left_to_uw(monkeypatch):
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", _rows(_av("AAA", DAY)))
    later = date(2026, 12, 10)

    got, _ = stored_inputs.av_calendar_items([DAY, later], today=DAY)

    assert (later, "premarket") not in got and (DAY, "afterhours") in got


def test_an_unreadable_store_answers_nothing(monkeypatch):
    def boom(**_):
        raise RuntimeError("file locked")
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", boom)

    assert stored_inputs.av_calendar_items([DAY], today=DAY) == ({}, None)


def test_finnhub_answers_first_and_the_event_says_so(monkeypatch):
    """#1860 (avo, 9 Dec 2026): Finnhub's calendar is the served day; Alpha Vantage answers only the names it lacks."""
    fh = stored_inputs.FINNHUB_CALENDAR_SOURCE
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", _rows(
        _av("AAA", DAY, "pre-market", as_of=DAY, source=fh), _av("AAA", DAY, "post-market"),
        _av("BBB", DAY, "post-market")))

    got, as_of = stored_inputs.av_calendar_items([DAY], today=DAY)

    assert as_of == DAY
    assert [(i["symbol"], i["source"]) for i in got[(DAY, "premarket")]] == [("AAA", "Finnhub")]
    assert [(i["symbol"], i["source"]) for i in got[(DAY, "afterhours")]] == [("BBB", "AV")]
    monkeypatch.setattr(stored_inputs, "calendar_items", lambda days, today=None: ({}, None))
    monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda days, today=None: (got, as_of))
    events, _ = runners._fetch_calendar_days(_UW(), [DAY])
    assert sorted((e["ticker"], e["source"]) for e in events) == [("AAA", "Finnhub"), ("BBB", "AV")]
