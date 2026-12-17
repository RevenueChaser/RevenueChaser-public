"""The News board's B9 fixes (#2256, Muse night check of 15 Dec 2026, rows verified 16 Dec): the calendar strip and
its undated FDA group (F1, F4), the call card's amount (F9), the X-lane and lane-cut SQL (M2-w, M3-w), and the
earnings tab that keeps its week when the watch lists or the store cannot be read (F3)."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_news import calendar as cal, call_card, earnings, report, store_reads
from revenuechaser.module_news.tests.test_earnings_886 import NOW as EARN_NOW, lists, served  # noqa: F401
from revenuechaser.rcdata import read

WED = datetime(2026, 12, 30, 12, 0, tzinfo=cal.AMS).timestamp()     # Wed 30 Dec 2026, the week of 1 Jan 2027


def _fda(day, event, precision="day", text=None):
    return {"event_ts": cal.day_start(day), "event": event, "type": cal.FDA_TYPE, "importance": 3,
            "forecast": None, "prev": None, "reported_period": None, "first_seen": 1.0, "last_seen": 1.0,
            "retired_at": None, "run_id": "t", "run_at": WED, "ticker": event.split()[0], "drug": None,
            "catalyst": None, "target_text": text or day.isoformat(), "target_precision": precision,
            "indication": "x", "status": "NDA", "outcome": None, "url": None}


def test_an_undated_catalyst_whose_window_starts_this_week_stands_only_under_later():
    """F1: a "Q1 2027" catalyst sits at 1 Jan 2027 only as its window's first day; the strip, the FDA day list and
    the day counts must not read it as a catalyst on Friday 1 January."""
    rawstore.write_rows("news_events", [_fda(date(2027, 1, 1), "ABCD Drug: FDA Decision", "quarter", "2027-Q1")])
    events, undated, *_ = report._load(WED)
    assert [e["event"] for e in undated] == ["ABCD Drug: FDA Decision"]
    assert events == []
    page = report.render_html(now=WED)
    assert 'aria-label="Friday 1 January: 0 releases, 0 FDA catalysts"' in page


def test_expired_windows_do_not_crowd_the_open_ones_out_of_the_later_group():
    """F4: 41 expired undated rows read first in time order; the one open window must still reach the group."""
    old = [_fda(date(2026, 1, 1), f"OLD{i} Drug: FDA Decision", "quarter", "2026-Q1") for i in range(41)]
    rawstore.write_rows("news_events", old + [_fda(date(2027, 4, 1), "OPEN Drug: FDA Decision", "quarter", "2027-Q2")])
    _events, undated, *_ = report._load(WED)
    assert [e["event"] for e in undated] == ["OPEN Drug: FDA Decision"]


def test_an_amount_with_only_its_high_end_still_shows():
    """F9: a KPI or analyst item with ``value`` null and ``value_high`` set shows the high end, as a guide does."""
    assert call_card._amount(None, "USD", 5) == "5 USD"
    assert call_card._amount(5, "USD", 7) == "5–7 USD"
    assert call_card._amount(None, "USD") == ""


def _x(hid, kind=None, tickers="[]", provider="x-follow"):
    return {"headline_id": hid, "provider": provider, "published_at": WED, "headline": hid, "source": None,
            "tickers": tickers, "url": None, "fetched_at": WED, "run_id": "t", "run_at": WED, "kind": kind,
            "option": None, "x_check": None}


def test_an_x_post_with_no_kind_is_still_walked_by_the_option_check(monkeypatch):
    """M2-w: the page treats a null kind as not ``other``; the option check's read must too."""
    monkeypatch.setattr(store_reads, "_x_providers", lambda: ("x-follow",))
    rawstore.write_rows("news_headlines", [_x("x:1"), _x("x:2", kind="other"), _x("x:3", kind="news")])
    assert sorted(r["headline_id"] for r in store_reads.x_headlines_since(WED - 60)) == ["x:1", "x:3"]


@pytest.mark.parametrize("tickers, lane", [("[]", "market"), ("[ ]", "market"), (None, "market"), ("", "market"),
                                           ("null", "market"), ('["AAPL"]', "stocks")])
def test_the_sql_lane_cut_agrees_with_the_page_s_lane(tickers, lane):
    """M3-w: any empty-list spelling is the Market lane in SQL, as ``report.lane`` reads it in Python."""
    row = _x("ibkr:1", tickers=tickers, provider="ibkr")
    assert report.lane(row) == lane
    rawstore.write_rows("news_headlines", [row])
    got = {name for name, at in store_reads.lane_freshness().items() if at is not None}
    assert got == {lane}
    assert [r["headline_id"] for r in store_reads.headlines_by_lane(WED - 60, 10)] == ["ibkr:1"]
    assert report.lane(store_reads.headlines_by_lane(WED - 60, 10)[0]) == lane


def _stored_week():
    return rawstore.query("SELECT ticker FROM news_earnings ORDER BY ticker", db="news")


def test_unreadable_watch_lists_keep_the_stored_week_and_its_mark(lists, served, monkeypatch):  # noqa: F811
    """F3: every list failing to read is not an empty watch list; the tab keeps its week and its refresh time."""
    earnings.build(now=EARN_NOW)
    before, mark = _stored_week(), store_reads.meta_value(earnings.MARK_KEY)
    assert len(before) == 3

    def refused(feeds):
        raise read.JobListUnreadable("locked")
    monkeypatch.setattr(read, "job_list", refused)
    out = earnings.build(now=EARN_NOW + 3600)
    assert out["names"] == 0 and out.get("kept") is True
    assert _stored_week() == before and store_reads.meta_value(earnings.MARK_KEY) == mark


def test_names_with_no_company_row_keep_the_stored_week(lists, served, monkeypatch):  # noqa: F811
    """F3: the names read but the market store answers no company: the store, not the week, is empty."""
    earnings.build(now=EARN_NOW)
    before = _stored_week()
    monkeypatch.setattr(read, "fundamental_companies", lambda names: [])
    assert earnings.build(now=EARN_NOW + 3600).get("kept") is True
    assert _stored_week() == before

