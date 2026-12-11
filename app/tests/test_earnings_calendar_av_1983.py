"""#1983 / #1860: the Earnings Fetch reads its calendar only from the served calendar of ``fundamentals.earnings_event``
(Finnhub first, then Alpha Vantage). Since #1860 there is no UW calendar, stored or live: a pair the served calendar
does not cover is counted missing.

Offline: the board reader is patched in the runner tests; the reader's own cases patch its one store call.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.module_earnings_radar import stored_inputs

DAY = date(2026, 12, 9)          # Wednesday
AS_OF = date(2026, 12, 6)        # the Sunday the weekly AV fetch ran
AV = "alphavantage/earnings_calendar"


@pytest.fixture
def readers(monkeypatch):
    def make(av_pairs, av_as_of=AS_OF):
        monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda days, today=None: (dict(av_pairs), av_as_of))
    return make


def test_an_av_pair_builds_the_event(readers):
    readers({(DAY, "premarket"): [{"symbol": "AAA", "street_mean_est": 1.1, "report_time": "pre-market"}],
             (DAY, "afterhours"): []})

    events, raw_cal = runners._fetch_calendar_days([DAY])

    assert [(e["ticker"], e["earnings_time"], e["source"]) for e in events] == [("AAA", "BMO", "AV")]
    assert raw_cal["AAA"]["street_mean_est"] == 1.1
    assert runners._CALENDAR_SOURCES == {"av": 2, "missing": 0, "av_as_of": AS_OF.isoformat()}


def test_a_pair_the_served_calendar_lacks_is_missing(readers):
    later = date(2026, 12, 10)
    readers({(DAY, "premarket"): [{"symbol": "AAA"}], (DAY, "afterhours"): []})

    events, _ = runners._fetch_calendar_days([DAY, later])

    assert [e["ticker"] for e in events] == ["AAA"]
    assert runners._CALENDAR_SOURCES == {"av": 2, "missing": 2, "av_as_of": AS_OF.isoformat()}


def test_an_av_report_with_no_time_is_an_other_event(readers):
    readers({(DAY, "premarket"): [], (DAY, "afterhours"): [{"symbol": "BBB", "report_time": "",
                                                           "earnings_time": "Other"}]})

    events, _ = runners._fetch_calendar_days([DAY])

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


def test_a_day_past_the_snapshot_is_not_covered(monkeypatch):
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", _rows(_av("AAA", DAY)))
    later = date(2026, 12, 10)

    got, _ = stored_inputs.av_calendar_items([DAY, later], today=DAY)

    assert (later, "premarket") not in got and (DAY, "afterhours") in got
    # #1860: no UW calendar takes the uncovered day; the Fetch counts its two pairs missing.
    monkeypatch.setattr(stored_inputs.calendar, "today_ny", lambda: DAY)
    events, _ = runners._fetch_calendar_days([DAY, later])
    assert [e["ticker"] for e in events] == ["AAA"]
    assert runners._CALENDAR_SOURCES["missing"] == 2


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
    monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda days, today=None: (got, as_of))
    events, _ = runners._fetch_calendar_days([DAY])
    assert sorted((e["ticker"], e["source"]) for e in events) == [("AAA", "Finnhub"), ("BBB", "AV")]
