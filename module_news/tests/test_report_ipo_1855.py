"""The News calendar's IPO tab and the Welcome card's IPO line (#1855, mock approved by avo 9 Dec 2026: "Onay").

Both read the newest IPO calendar the market store serves (``read.ipo_calendar``) when the page is drawn and copy
nothing into a board file. The tab is not filtered by the week strip: it shows the expected listings and the last
30 days of priced and filed ones. Every listing here is invented.
"""
from __future__ import annotations

from datetime import date, datetime

from revenuechaser.core import rawstore
from revenuechaser.module_news import calendar as cal, report
from revenuechaser.module_welcome import report as welcome
from revenuechaser.rcdata import read

NOW = datetime(2027, 3, 10, 13, 0, tzinfo=cal.AMS).timestamp()        # Wed 10 Mar 2027 13:00 Amsterdam
SNAP = date(2027, 3, 10)


def _ipo(day, name, status, symbol="", exchange=None, price=None, value=None):
    return {"snapshot_date": SNAP, "ipo_date": day, "name": name, "calendar_symbol": symbol, "exchange": exchange,
            "ipo_status": status, "price_text": price, "price_low": None, "price_high": None, "shares": None,
            "total_value": value, "source": "finnhub", "source_as_of": SNAP, "fetched_at": 1.0, "run_id": "t",
            "status": "changed"}


ROWS = [
    _ipo(date(2027, 3, 12), "Example Robotics Corp", "expected", "EXRB", "NASDAQ Global", "14.00-16.00", 150e6),
    _ipo(date(2027, 3, 2), "Late <b>Listing</b> Ltd", "expected", "LATE", "NYSE", "9.00", 45e6),
    _ipo(date(2027, 3, 10), "Sample Biotech Inc", "priced", "SMPB", "NASDAQ Capital", "17.00", 81.34e9),
    _ipo(date(2027, 3, 5), "Placeholder Mining Corp", "priced", "PLCM", "NYSE", "4.25", 40e6),
    _ipo(date(2027, 1, 5), "Old Priced Holdings", "priced", "OLDP", "NYSE", "10.00", 80e6),
    _ipo(date(2027, 3, 1), "Invented Software Inc", "filed", "", None, None, 172.5e6),
    _ipo(date(2027, 2, 20), "Gone Away Corp", "withdrawn"),
]


def _served(monkeypatch, rows=ROWS):
    monkeypatch.setattr(read, "ipo_calendar", lambda *a, **k: list(rows))


def _tab(page: str) -> str:
    return page.split('id="cal-ipo"', 1)[1].split('id="pg-heads"', 1)[0]


def test_the_ipo_tab_shows_expected_priced_and_filed_of_the_last_30_days(monkeypatch):
    _served(monkeypatch)
    page = report.render_html(now=NOW)
    assert 'aria-controls="cal-ipo" onclick="newsTab(this)">IPO <span class="n">4</span>' in page, \
        "the tab counts expected and priced; no data-n, so the week strip leaves the count alone"
    tab = _tab(page)
    assert "Expected · 2" in tab and "Priced, last 30 days · 2" in tab and "Filed, last 30 days · 1" in tab
    assert "Example Robotics Corp" in tab and "EXRB · NASDAQ Global" in tab and "14.00-16.00" in tab
    assert "$150M" in tab and "$81.3B" in tab and "$172.5M" in tab
    assert "Old Priced Holdings" not in tab, "priced more than 30 days ago"
    assert "Gone Away Corp" not in tab and "1 withdrawn not shown · as of 10 Mar" in tab
    assert "data-day-list" not in tab and "data-day=" not in tab, "the week strip must not filter this tab"


def test_an_expected_listing_whose_day_passed_says_so_and_provider_text_is_escaped(monkeypatch):
    _served(monkeypatch)
    tab = _tab(report.render_html(now=NOW))
    assert "LATE · NYSE · date passed, not priced yet" in tab
    assert "Late &lt;b&gt;Listing&lt;/b&gt; Ltd" in tab and "<b>Listing</b>" not in tab


def test_no_served_calendar_leaves_the_tab_standing_and_the_page_whole(monkeypatch):
    _served(monkeypatch, [])
    page = report.render_html(now=NOW)
    assert 'IPO <span class="n">0</span>' in page and "No IPO calendar yet." in _tab(page)

    def broken(*a, **k):
        raise RuntimeError("the market file cannot be read")
    monkeypatch.setattr(read, "ipo_calendar", broken)
    assert "No IPO calendar yet." in _tab(report.render_html(now=NOW))


def test_both_boards_declare_the_need():
    from revenuechaser import module_news, module_welcome
    assert "market.ipo_calendar" in module_news.READS and "market.ipo_calendar" in module_welcome.READS


def test_the_welcome_card_carries_one_ipo_line(monkeypatch):
    _served(monkeypatch)
    rawstore.write_rows("news_events", [
        {"event_ts": NOW + 3600, "event": "Invented release", "type": "report", "importance": 1, "forecast": None,
         "prev": None, "reported_period": None, "first_seen": 1.0, "last_seen": 1.0, "retired_at": None,
         "run_id": "t", "run_at": NOW}])
    page = welcome.render_html(now=NOW, watchlist=set())
    assert "IPOs · 1 today · 2 priced in the last 7 days · 2 expected" in page
    _served(monkeypatch, [])
    assert "IPOs ·" not in welcome.render_html(now=NOW, watchlist=set()), "no calendar, no line"


def test_expected_reads_soonest_first_and_a_long_group_folds_after_eight(monkeypatch):
    rows = [_ipo(date(2027, 3, 11 + i), f"Invented Listing {i:02d} Corp", "expected") for i in range(10)]
    _served(monkeypatch, rows)
    tab = _tab(report.render_html(now=NOW))
    shown, folded = tab.split("<details", 1)
    assert "Expected · 10" in shown and "+ 2 more" in folded
    assert [f"Listing {i:02d}" in shown for i in range(10)] == [True] * 8 + [False] * 2, "the far ones fold"
    assert shown.index("Listing 00") < shown.index("Listing 07"), "soonest first"


def test_the_windows_have_their_edges_and_welcome_counts_by_the_new_york_day(monkeypatch):
    rows = [_ipo(date(2027, 2, 8), "Edge Inside Corp", "priced"),
            _ipo(date(2027, 2, 7), "Edge Outside Corp", "priced"),
            _ipo(date(2027, 3, 9), "Yesterday Priced Corp", "priced"),
            _ipo(date(2027, 3, 3), "Week Out Corp", "priced")]
    _served(monkeypatch, rows)
    tab = _tab(report.render_html(now=NOW))
    assert "Edge Inside Corp" in tab and "Edge Outside Corp" not in tab, "30 days back, the 31st is out"
    night = datetime(2027, 3, 10, 2, 0, tzinfo=cal.AMS).timestamp()      # 02:00 Amsterdam is still 9 March in New York
    rawstore.write_rows("news_events", [
        {"event_ts": night + 3600, "event": "Invented release", "type": "report", "importance": 1, "forecast": None,
         "prev": None, "reported_period": None, "first_seen": 1.0, "last_seen": 1.0, "retired_at": None,
         "run_id": "t", "run_at": night}])
    page = welcome.render_html(now=night, watchlist=set())
    assert "IPOs · 1 today · 2 priced in the last 7 days" in page, "9 March is today there, 3 March is inside the week"
