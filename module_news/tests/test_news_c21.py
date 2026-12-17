"""C21 of the News board: the ticker box names a fund the spine holds only as an ETF (#2430), the page help says
how the Earnings tab really refreshes (#2336), and the next release's countdown names its day when it is not
today (#2383)."""
from __future__ import annotations

from datetime import datetime

from revenuechaser.core import rawstore
from revenuechaser.module_news import calendar as cal, report
from revenuechaser.rcdata import ops, read

NOW = datetime(2026, 11, 20, 13, 48, tzinfo=cal.AMS).timestamp()      # Fri 20 Nov 13:48 Amsterdam


def test_a_fund_with_no_security_row_is_named_from_the_fund_table_then_my_universe(monkeypatch):
    """#2430: VOO is in the spine's fund table only, ZZZ only in My Universe; neither may show a blank name."""
    monkeypatch.setattr(read, "my_universe_tickers", lambda: {"AAPL", "VOO", "ZZZ", "NONE"})
    monkeypatch.setattr(ops, "stock_filter_on", lambda board: False)
    monkeypatch.setattr(read, "identity", lambda names: [{"ticker": "AAPL", "name": "Apple Inc."}])
    monkeypatch.setattr(read, "etf_names", lambda names: [{"ticker": "VOO", "name": "Vanguard S&P 500 ETF"}])
    monkeypatch.setattr(read, "my_universe", lambda kinds=(): [{"ticker": "ZZZ", "name": "Zed Trust"},
                                                               {"ticker": "AAPL", "name": "ignored"}])
    assert report._picker() == [{"ticker": "AAPL", "name": "Apple Inc."}, {"ticker": "NONE", "name": ""},
                                {"ticker": "VOO", "name": "Vanguard S&P 500 ETF"}, {"ticker": "ZZZ", "name": "Zed Trust"}]


def test_a_failed_fund_name_read_leaves_the_name_blank_not_the_box_empty(monkeypatch):
    monkeypatch.setattr(read, "my_universe_tickers", lambda: {"VOO"})
    monkeypatch.setattr(ops, "stock_filter_on", lambda board: False)
    monkeypatch.setattr(read, "identity", lambda names: [])

    def boom(names):
        raise RuntimeError("spine locked")
    monkeypatch.setattr(read, "etf_names", boom)
    assert report._picker() == [{"ticker": "VOO", "name": ""}]


def test_the_help_says_the_earnings_tab_is_this_week_and_refreshed_with_every_fetch():
    """#2336: the tab shows the running week on weekdays and every hourly News Fetch rebuilds it."""
    assert "once a week, Sunday 09:00" not in report.HELP and "Earnings</b> is next week" not in report.HELP
    assert "with every News Fetch" in report.HELP and "this week, Monday to Friday" in report.HELP


def _econ(ts, event):
    return {"event_ts": ts, "event": event, "type": "report", "importance": 2, "forecast": None, "prev": None,
            "reported_period": None, "first_seen": 1.0, "last_seen": 1.0, "retired_at": None, "run_id": "t",
            "run_at": NOW}


def test_the_countdown_names_the_day_of_a_release_that_is_not_today():
    """#2383: a release tomorrow says which day; one today keeps the bare time."""
    sat = datetime(2026, 11, 21, 10, 0, tzinfo=cal.AMS).timestamp()
    rawstore.write_rows("news_events", [_econ(sat, "Baker Hughes rig count")])
    page = report.render_html(now=NOW)
    assert "Baker Hughes rig count</span> Saturday 21 November 10:00" in page
    rawstore.write_rows("news_events", [_econ(datetime(2026, 11, 20, 16, 0, tzinfo=cal.AMS).timestamp(), "Late CPI")])
    page = report.render_html(now=NOW)
    assert "Late CPI</span> 16:00" in page
