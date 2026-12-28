"""#1867 (avo, 23 Dec 2026, option A): the Radar shows the SEC 13F board's "Insider buys 90d" next to the company, from
the same reader, and no score uses it. Offline, at the ``rcdata.read`` boundary."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.core import ownership, prices
from revenuechaser.module_earnings_radar import report, store_reads
from revenuechaser.module_earnings_radar.models import TradeCard
from revenuechaser.module_sec_13f import enrich
from revenuechaser.module_sec_13f import report as sec13f_report
from revenuechaser.rcdata import read

ROW = {"usd": 2_500_000.0, "buys": 3, "buyers": 2, "cluster": True, "newest": "2026-11-20", "dropped": 0}


def _tx(ticker, owner, days_ago, price):
    return {"ticker": ticker, "owner_cik": owner, "transaction_date": date.today() - timedelta(days=days_ago),
            "code": "P", "shares": 100.0, "price": price, "tx_table": "non_derivative", "is_officer": True,
            "is_director": False, "is_ten_pct": False}


def test_the_radar_and_the_13f_board_give_one_number(monkeypatch):
    """The newest quarter counts although no Radar name has a 13F row in it: the 13F board already uses its close."""
    closes = {"AAA": {"2026-06-30": 900.0, "2026-09-30": 10.0}}
    monkeypatch.setattr(read, "missing", lambda kind, dataset=None: None)
    monkeypatch.setattr(read, "periods_13f", lambda: [{"period": date(2026, 6, 30)}, {"period": date(2026, 9, 30)}])
    monkeypatch.setattr(ownership, "sec13f_totals", lambda tickers=None: {"AAA": {"2026-06-30": {}}})
    monkeypatch.setattr(prices, "quarter_end_closes", lambda tickers, quarters: {
        t: {q: c for q, c in px.items() if q in quarters} for t, px in closes.items()})
    monkeypatch.setattr(prices, "_read", lambda sql, params, layer=False: [])
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("AAA", "1", 20, 10.0), _tx("AAA", "2", 10, 12.0), _tx("AAA", "3", 5, 2_272_653.0)])   # the last: a typo
    got = store_reads.insider_buys(["aaa", "BBB"])
    assert got == enrich._insider_buys(["AAA", "BBB"], closes)
    assert set(got) == {"AAA"}                                      # no buy: no key
    assert got["AAA"]["usd"] == 2200.0 and got["AAA"]["buyers"] == 2 and got["AAA"]["dropped"] == 1


def test_an_unreadable_store_is_none_not_no_buy(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no store")
    monkeypatch.setattr(read, "periods_13f", lambda: [])
    monkeypatch.setattr(read, "insider_transactions", broken)
    monkeypatch.setattr(read, "missing", lambda kind, dataset=None: None)
    assert store_reads.insider_buys(["AAA"]) is None


def test_a_missing_ownership_file_is_none_not_no_buy(monkeypatch):
    """A read of a missing file returns no rows, so it must not look like "nobody bought"."""
    monkeypatch.setattr(read, "missing", lambda kind, dataset=None: f"no {kind}.duckdb yet")
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [])
    assert store_reads.insider_buys(["AAA"]) is None


def test_the_cell_tells_a_buy_from_no_buy_and_from_not_read():
    cell = report._insider_cell(TradeCard(ticker="AAA", insider_buys=ROW))
    assert "$2.50M" in cell and "2 buyers ✱" in cell and "newest 2026-11-20" in cell
    none, unread = (report._insider_cell(TradeCard(ticker="AAA", insider_buys=v)) for v in ({}, None))
    assert ">—<" in none and "No open-market insider buy" in none
    assert ">N/A<" in unread and "could not be read" in unread
    dropped = report._insider_cell(TradeCard(ticker="AAA", insider_buys={
        "usd": None, "buys": 0, "buyers": 0, "cluster": False, "newest": None, "dropped": 2}))
    assert ">—<" in dropped and "2 line(s) left out" in dropped


@pytest.mark.parametrize("usd", [950.0, 1_000.0, 84_300.0, 2_500_000.0, 3_100_000_000.0, 1.2e12])
def test_the_dollars_are_written_as_on_the_13f_board(usd):
    assert report._usd(usd) == sec13f_report._fmt_money(usd)


def test_the_column_stands_right_of_the_company():
    for view in ("scan", "earnings", "full"):
        cols = report._VIEWS[view]
        assert cols[cols.index("name") + 1] == "insiderBuys"


def test_the_new_column_leaves_the_scan_view_room_at_1187_px():
    """The first cut squeezed Bias and Ticker: a view's columns share the pane by these widths. 1160 px is the pane
    of avo's 1187 px window less the scroll bar; past it the table scrolls sideways."""
    width = dict(zip(report._COL_IDS, report._compute_col_widths([])))
    for view in ("scan", "earnings"):
        assert sum(width[c] for c in report._VIEWS[view]) <= 1160, view
    assert width["ticker"] >= 77 and width["bias"] >= 90, "a five-letter ticker with its icon, a NEUTRAL pill"
