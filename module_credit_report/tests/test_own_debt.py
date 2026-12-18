"""#1753: the Credit Report's own count of fund-held debt, from the ownership store's N-PORT table.

Every ticker, number, quarter and date here is invented; the tests patch the two needs readers so no store is read.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_credit_report import READS, ai_debt, board, own_debt


def _r(q="2031q2", ticker="ZZA", value=1.0e9, conv=0.0, via=0.0, funds=1):
    return {"quarter": q, "ticker": ticker, "funds": funds, "value_usd": value, "via_parent_usd": via,
            "straight_usd": value - conv, "convertible_usd": conv, "period_from": date(2031, 5, 31),
            "period_to": date(2031, 7, 31), "lines": 1, "issuer_names": "Invented Issuer"}


@pytest.fixture
def serve(monkeypatch):
    def _serve(rows, tickers=("ZZA",)):
        monkeypatch.setattr(own_debt, "_tickers", lambda today: list(tickers))
        monkeypatch.setattr(own_debt, "_rows", lambda today, ts: rows)
    return _serve


def _row(html, ticker):
    cut = html[html.index(f"<b>{ticker}</b>"):]
    return cut[:cut.index("</tr>")]


def test_largest_first_capped_with_a_more_line(serve):
    tickers = ["ZZ" + chr(65 + i) for i in range(26)] + ["ZZAA"]
    rows = [_r(ticker=t, value=(30 - i) * 1.0e9) for i, t in enumerate(tickers)]
    serve(rows, tickers)
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None and len(p["rows"]) == own_debt.TOP and p["more"] == 2
    html = own_debt.render(p)
    assert "and 2 more companies of the list with fund-held debt" in html
    assert html.index("<b>ZZA</b>") < html.index("<b>ZZB</b>")


def test_q_q_against_the_previous_quarter_and_a_missing_quarter_is_a_dash(serve):
    rows = [_r("2031q2", "ZZA", 2.0e9), _r("2031q1", "ZZA", 1.0e9), _r("2031q2", "ZZB", 1.0e9)]
    serve(rows, ("ZZA", "ZZB"))
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None
    html = own_debt.render(p)
    assert "+100%" in _row(html, "ZZA")
    assert ">new</span>" in _row(html, "ZZB")
    serve([_r("2031q2", "ZZA", 2.0e9)], ("ZZA",))
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None
    html = own_debt.render(p)
    assert ">—</span>" in _row(html, "ZZA")


def test_via_parent_and_convertible_are_shown(serve):
    serve([_r(ticker="ZZA", value=2.0e9, conv=0.25e9, via=0.5e9)], ("ZZA",))
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None
    row = _row(own_debt.render(p), "ZZA")
    assert "$500M" in row and "$250M" in row


def test_the_tickers_asked_are_the_lists(monkeypatch):
    from revenuechaser.rcdata import needs
    calls = []
    universe = [{"ticker": " zzc "}, {"ticker": "ZZA"}, {"ticker": "zzc"}, {"ticker": ""}, {"ticker": None}]

    class Ans:
        def __init__(self, rows):
            self.rows = rows

    def ask(need, **kw):
        calls.append((need, kw))
        if need == "identity.my_universe":
            return Ans(universe)
        return Ans([_r(ticker="ZZA", value=1.0e9)])

    monkeypatch.setattr(needs, "ask", ask)
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None
    fd = [kw for need, kw in calls if need == "ownership.fund_debt"]
    assert len(fd) == 1 and fd[0]["tickers"] == ["ZZA", "ZZC"]
    assert fd[0]["as_of"] == date(2031, 9, 1)
    calls.clear()
    universe[:] = []
    assert own_debt.payload(date(2031, 9, 1)) is None
    assert not [kw for need, kw in calls if need == "ownership.fund_debt"]


def test_nothing_served_is_the_empty_state(monkeypatch, rawstore_tmp_db):
    assert "Not built yet" in own_debt.render(None)
    monkeypatch.setattr(ai_debt, "_rows", lambda today: [])
    monkeypatch.setattr(own_debt, "_tickers", lambda today: ["ZZA"])
    monkeypatch.setattr(own_debt, "_rows", lambda today, tickers: [])
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "Not built yet" in page and "no fund_debt_holding row for the list" in page


def test_a_read_that_fails_costs_the_section_not_the_page(monkeypatch, rawstore_tmp_db):
    monkeypatch.setattr(ai_debt, "_rows", lambda today: [])
    monkeypatch.setattr(own_debt, "_tickers", lambda today: ["ZZA"])

    def boom(today, tickers):
        raise RuntimeError("ownership store unreadable")

    monkeypatch.setattr(own_debt, "_rows", boom)
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "could not be drawn" in page and "No report has been read yet." in page


def test_the_board_declares_what_it_reads():
    from revenuechaser.rcdata.needs import boards
    assert boards.undeclared_uses("module_credit_report") == ()
    assert "ownership.fund_debt" in READS
