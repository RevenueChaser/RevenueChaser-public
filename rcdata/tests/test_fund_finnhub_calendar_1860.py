"""#1860: ``finnhub/earnings_calendar``, the served report day and hour while UW is off (avo, 9 Dec 2026), and the one
rule both board readers use: Finnhub's rows first, Alpha Vantage's for a name Finnhub does not list.

Every response body here is invented (Finnhub terms N1: no Finnhub data in this repository).
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.core import earnings_dates
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.fundamentals import finnhub_earnings

from . import fund_fixture as fx

KEY = "test-finnhub-sentinel-1860-000000"
NAME = finnhub_earnings.NAME


def _body(*rows) -> str:
    return json.dumps({"earningsCalendar": [dict(r) for r in rows]})


def _row(symbol, day, hour="", year=2026, quarter=4, est=1.0):
    return {"symbol": symbol, "date": day, "hour": hour, "year": year, "quarter": quarter, "epsEstimate": est,
            "epsActual": None, "revenueEstimate": None, "revenueActual": None}


@pytest.fixture
def fh(market_roots, monkeypatch, http_mock):
    monkeypatch.setenv("RC_FINNHUB_BASE", "https://finnhub.test/api/v1")
    monkeypatch.setenv("FINNHUB_API_KEY", KEY)
    fx.spine()
    return http_mock


def _raw_bytes() -> bytes:
    return b"".join(p.read_bytes() for p in base.raw_root().rglob("*") if p.is_file())


def test_one_daily_call_of_four_weeks_through_the_key_header():
    ds = DATASETS[NAME]
    assert ds.cadence == "daily" and ds.providers == ("finnhub",) and ds.starts_by_hand


def test_the_calendar_serves_tier_a_days_with_their_hour_and_never_keeps_the_key(fh):
    fh.add("finnhub.test/api/v1/calendar/earnings", _body(
        _row("MSFT", "2026-12-15", "amc", est=3.9), _row("ORCL", "2026-12-16", "bmo"),
        _row("HEI", "2026-12-17", "dmh"), _row("ZZZZ", "2026-12-18", "bmo")))
    check = fx.run(NAME, "2026-12-10")
    assert check["result"] == "changed", check["note"]
    (req,) = fh.requests
    assert req.url.params["from"] == "2026-12-10" and req.url.params["to"] == "2027-01-07"
    assert req.headers["X-Finnhub-Token"] == KEY and "token" not in req.url.params
    assert KEY.encode() not in _raw_bytes() and KEY not in (check["note"] or "")
    rows = fx.q("SELECT ticker, report_date, report_time, eps_estimate, confirmed FROM earnings_event "
                "WHERE source = ? ORDER BY report_date", NAME)
    assert rows == [("MSFT", date(2026, 12, 15), "post-market", 3.9, False),
                    ("ORCL", date(2026, 12, 16), "pre-market", 1.0, False),
                    ("HEI", date(2026, 12, 17), "during-market", 1.0, False)]           # ZZZZ is not Tier A
    assert "3 Tier A companies have a coming report day, 3 of them with an hour" in check["note"]


def test_a_moved_day_replaces_the_old_one_and_every_snapshot_is_kept(fh):
    fh.add("calendar/earnings", _body(_row("MSFT", "2026-12-15", "amc")))
    fx.run(NAME, "2026-12-10")
    fh.routes.clear()
    fh.add("calendar/earnings", _body(_row("MSFT", "2026-12-17", "bmo")))
    fx.run(NAME, "2026-12-11")
    assert fx.q("SELECT report_date, report_time, source_as_of FROM earnings_event WHERE source = ?", NAME) == [
        (date(2026, 12, 17), "pre-market", date(2026, 12, 11))]
    snaps = sorted(p.parent.name for p in base.parquet_root().rglob("part-0.parquet") if "finnhub" in str(p))
    assert snaps == ["date=2026-12-10", "date=2026-12-11"]                  # the measurement reads both


@pytest.mark.parametrize("body", ["not json", '{"error": "bad"}', "[]"])
def test_an_answer_without_the_calendar_is_a_failed_run_that_keeps_nothing(fh, body):
    fh.add("calendar/earnings", body)
    check = fx.run(NAME, "2026-12-10")
    assert check["result"] == "failed" and "finnhub earnings calendar" in check["note"]
    assert not list(base.raw_root().rglob("*.json.gz"))


def test_a_429_stops_the_run_without_keeping_anything(fh):
    fh.add("calendar/earnings", b"{}", status=429)
    check = fx.run(NAME, "2026-12-10")
    assert check["result"] != "changed" and not list(base.raw_root().rglob("*.json.gz"))
    assert KEY not in (check["note"] or "")


def test_no_key_asks_nothing(fh, monkeypatch):
    monkeypatch.delenv("FINNHUB_API_KEY")
    fx.run(NAME, "2026-12-10")
    assert not fh.requests
    assert ops.latest_check(NAME)["result"] in ("failed", "skipped")


# ── the one rule both readers use ─────────────────────────────────────────────────────────────────────────────

TODAY = date(2026, 12, 10)
FH, AV = earnings_dates.FINNHUB_CALENDAR_SOURCE, earnings_dates.AV_CALENDAR_SOURCE


def _ev(ticker, day, source, as_of, time="post-market"):
    return {"cik": "1", "ticker": ticker, "report_date": day, "report_time": time, "source": source,
            "source_as_of": as_of, "confirmed": False}


def test_finnhub_wins_a_name_both_list_and_av_fills_the_rest():
    rows = [_ev("AAA", date(2026, 12, 15), FH, TODAY), _ev("AAA", date(2026, 12, 16), AV, date(2026, 12, 6)),
            _ev("BBB", date(2026, 12, 17), AV, date(2026, 12, 6)),
            _ev("CCC", date(2026, 12, 15), "sec/filings", TODAY)]
    used, as_of = earnings_dates.calendar_rows(rows, TODAY)
    assert sorted((r["ticker"], r["report_date"].day, label) for r, label in used) == [
        ("AAA", 15, "Finnhub"), ("BBB", 17, "AV")]
    assert as_of == TODAY


def test_a_stale_finnhub_snapshot_leaves_every_name_to_av():
    rows = [_ev("AAA", date(2026, 12, 15), FH, date(2026, 12, 1)), _ev("AAA", date(2026, 12, 16), AV, TODAY)]
    used, as_of = earnings_dates.calendar_rows(rows, TODAY)
    assert [(r["report_date"].day, label) for r, label in used] == [(16, "AV")] and as_of == TODAY


def test_no_fresh_calendar_is_nothing():
    assert earnings_dates.calendar_rows([_ev("AAA", TODAY, AV, date(2026, 11, 1))], TODAY) == ([], None)


def test_a_row_a_later_snapshot_no_longer_lists_is_left_out():
    """#2830: the store keeps the row of the last snapshot that listed it. One that covers its day and lacks it wins; a past day is
    judged by the last snapshot before it."""
    first, day = date(2026, 12, 6), date(2026, 12, 15)
    rows = [_ev("GONE", day, AV, first), _ev("MOVE", day, AV, first), _ev("MOVE", date(2026, 12, 18), AV, TODAY),
            _ev("PAST", date(2026, 12, 8), AV, first), _ev("HERE", day, AV, TODAY), _ev("BOTH", day, FH, date(2026, 12, 9)),
            _ev("BOTH", date(2026, 12, 17), AV, TODAY), _ev("HERE", day, FH, TODAY)]
    used, as_of = earnings_dates.calendar_rows(rows, TODAY)
    assert sorted((r["ticker"], r["report_date"].day, label) for r, label in used) == [
        ("BOTH", 17, "AV"), ("HERE", 15, "Finnhub"), ("MOVE", 18, "AV"), ("PAST", 8, "AV")] and as_of == TODAY
    assert sorted((r["ticker"], label) for r, label in earnings_dates.superseded_rows(rows, TODAY)) == [
        ("BOTH", "Finnhub"), ("GONE", "AV"), ("MOVE", "AV")]
    assert earnings_dates.superseded_rows([_ev("OLD", TODAY, AV, date(2026, 11, 1))], TODAY) == [], "no fresh calendar says so"
    cut = [_ev("GONE", day, AV, first), _ev("HERE", date(2026, 12, 16), AV, TODAY), _ev("HERE", date(2026, 12, 18), AV, TODAY)]
    assert earnings_dates.superseded_rows(cut, TODAY) == [], "an answer that begins after the day says nothing about it"
