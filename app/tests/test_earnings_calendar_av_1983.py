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


# ── #2830: the report is out and the calendar still waits for it ─────────────

LATER = date(2026, 12, 18)       # Friday: the calendar's day; the filings below are of 9 December or near it


def _filings(monkeypatch, *filed):
    """``filed``: ``(form, filing day, period end)`` of the one company, as ``read.filing_items`` answers them."""
    def items(ciks, form, since=None):
        return [{"cik": "1", "accession": "x", "form": f, "filing_date": day, "report_date": period, "item": None}
                for f, day, period in filed if f == form and "1" in ciks and (since is None or day >= since)]
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", items)
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", lambda start=None, **_: [
        r for r in [_av("AAA", LATER, "pre-market"), {**_av("BBB", LATER, "pre-market"), "cik": "2"}] if r["report_date"] >= start])


def _where(days, today=date(2026, 12, 16)) -> dict[str, date]:
    got, _ = stored_inputs.av_calendar_items(days, today=today)
    return {i["symbol"]: i.get("report_day", day) for (day, _session), items in got.items() for i in items}


def test_a_report_whose_filing_is_out_shows_the_filing_day_on_either_days_page(monkeypatch):
    _filings(monkeypatch, ("10-K", DAY, date(2026, 9, 30)))
    assert _where([DAY, LATER]) == {"AAA": DAY, "BBB": LATER}
    assert _where([LATER]) == {"AAA": DAY, "BBB": LATER}, "a run of the calendar's day alone lost a company whose report is out"
    assert _where([DAY]) == {"AAA": DAY}
    monkeypatch.setattr(stored_inputs.calendar, "today_ny", lambda: date(2026, 12, 16))
    for asked in ([LATER], [DAY, LATER]):
        events, raw = runners._fetch_calendar_days(asked)
        assert [e["ticker"] for e in events].count("AAA") == 1
        assert (raw["AAA"]["earnings_date"], raw["AAA"]["earnings_time"], raw["AAA"]["report_time"]) == (DAY, "Other", "")
        assert (raw["AAA"]["calendar_date"], raw["AAA"]["filed_form"], raw["BBB"]["calendar_date"]) == ("2026-12-18", "10-K", "")


def _awaited(monkeypatch, day, period, filed, results=()):
    """The one company, with the period its calendar row awaits, its filings and the days of its 8-Ks with results."""
    _filings(monkeypatch, filed)
    rows = [{**_av("AAA", day, "pre-market"), "fiscal_period_end": period},
            *({**_av(None, d, None, source="sec/filings"), "confirmed": True} for d in results)]
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", lambda start=None, end=None, **_: [
        r for r in rows if r["report_date"] >= start and (end is None or r["report_date"] <= end)])


def test_the_awaited_period_s_filing_moves_the_day_at_any_distance(monkeypatch):
    """#2890: Alpha Vantage named the period, and its 10-Q was filed weeks before the calendar's day."""
    quarter, filed, run_day = date(2026, 9, 30), date(2026, 11, 5), date(2026, 12, 16)
    _awaited(monkeypatch, LATER, quarter, ("10-Q", filed, quarter))
    assert _where([LATER], run_day) == {"AAA": filed} and _where([filed], run_day) == {"AAA": filed}
    coming = date(2026, 12, 28)       # more than ten days after the run: the filing is out all the same
    _awaited(monkeypatch, coming, quarter, ("10-Q", filed, quarter))
    assert _where([coming], run_day) == {"AAA": filed}
    for why, day, period in [("the filing is of the quarter before", LATER, date(2026, 6, 30)),
                             ("the day can be the next quarter's report under an old label", date(2027, 1, 12), quarter)]:
        _awaited(monkeypatch, day, quarter, ("10-Q", filed, period))
        assert _where([day], run_day) == {"AAA": day}, why


def test_an_8k_with_results_long_before_the_filing_is_said(monkeypatch):
    """#2890: it can be an early estimate, so the filing's day stands and the 8-K's day goes with it."""
    quarter, filed = date(2026, 10, 31), date(2026, 12, 8)
    monkeypatch.setattr(stored_inputs.calendar, "today_ny", lambda: date(2026, 12, 16))
    for results, said in [((date(2026, 11, 24),), "2026-11-24"), ((date(2026, 11, 10), date(2026, 11, 24)), "2026-11-24"),
                          ((date(2026, 11, 30),), ""), ((date(2026, 10, 20),), ""), ((), "")]:
        _awaited(monkeypatch, LATER, quarter, ("10-Q", filed, quarter), results)
        _, raw = runners._fetch_calendar_days([LATER])
        assert (raw["AAA"]["earnings_date"], raw["AAA"]["results_date"]) == (filed, said), results


def test_only_the_awaited_report_moves_the_day(monkeypatch):
    run_day = date(2026, 12, 16)
    _filings(monkeypatch, ("10-Q", date(2026, 12, 8), date(2026, 9, 30)))
    assert _where([date(2026, 12, 8), LATER])["AAA"] == date(2026, 12, 8), "ten days before the calendar's day still counts"
    for why, filed, today in [
            ("a late report of the quarter before", ("10-Q", DAY, date(2026, 6, 30)), run_day),
            ("filed eleven days before the calendar's day", ("10-Q", date(2026, 12, 7), date(2026, 9, 30)), run_day),
            ("filed on the calendar's own day", ("10-Q", LATER, date(2026, 9, 30)), LATER),
            ("a results 8-K alone", ("8-K", DAY, DAY), run_day),
            ("not filed yet on the day of the run", ("10-Q", DAY, date(2026, 9, 30)), date(2026, 12, 8))]:
        _filings(monkeypatch, filed)
        assert _where([filed[1], DAY, LATER], today)["AAA"] == LATER, why
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a: 1 / 0)
    assert _where([DAY, LATER]) == {"AAA": LATER, "BBB": LATER}, "an unreadable filing list moves nothing"


def test_a_period_the_calendar_names_decides(monkeypatch):
    _filings(monkeypatch, ("10-Q", DAY, date(2026, 9, 27)))
    for awaited, stands in [(date(2026, 9, 30), DAY), (date(2026, 12, 31), LATER)]:
        monkeypatch.setattr(stored_inputs.market_read, "earnings_events", lambda awaited=awaited, **_: [
            {**_av("AAA", LATER), "fiscal_period_end": awaited}])
        assert _where([DAY, LATER]) == {"AAA": stands}
