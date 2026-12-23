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
    def _serve(rows, tickers=("ZZA",), records=None):
        monkeypatch.setattr(own_debt, "_tickers", lambda today: list(tickers))
        monkeypatch.setattr(own_debt, "_rows", lambda today, ts: rows)
        monkeypatch.setattr(own_debt, "_records", lambda ts: records or {})
    return _serve


def _row(html, ticker):
    cut = html[html.index(f"<b>{ticker}</b>"):]
    return cut[:cut.index("</tr>")]


def test_largest_first_capped_with_a_more_line(serve):
    tickers = ["ZZA", "ZZB"] + [f"Z{i:03d}" for i in range(100)]
    rows = [_r(ticker=t, value=(200 - i) * 1.0e9) for i, t in enumerate(tickers)]
    serve(rows, tickers)
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None and len(p["rows"]) == own_debt.ROWS and p["more"] == 2
    html = own_debt.render(p)
    assert "and 2 more companies of the list with fund-held debt" in html
    assert html.index("<b>ZZA</b>") < html.index("<b>ZZB</b>")
    # the 26th row and on are behind a click, the 25th is not
    fold = html.index("Show 75 more")
    assert html.index(f"<b>{tickers[24]}</b>") < fold < html.index(f"<b>{tickers[25]}</b>")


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


def _year(end="2030-12-31", total=None, **fields):
    return {"fiscal_year": end[:4], "period_ends": {"total_assets": end}, "total_assets": 9.0e10,
            **({} if total is None else {"total_debt": total}), **fields}


NOTE = {"status": "stated", "balance_date": "2030-12-31", "total_usd": 3.0e9}


def _shown(serve, record, **row):
    serve([_r(ticker="ZZA", value=1.0e9, **row)], ("ZZA",), {"ZZA": record} if record else {})
    p = own_debt.payload(date(2031, 9, 1))
    assert p is not None
    return _row(own_debt.render(p), "ZZA")


def test_total_debt_is_the_balance_sheet_nearest_to_the_holdings(serve):
    # holdings to 31 Jul 2031: 30 Jun is nearer than the year end and than 30 Sep
    quarters = [{"period": "2031-06-30", "total_debt": 4.0e9}, {"period": "2031-09-30", "total_debt": 8.0e9}]
    row = _shown(serve, ([_year(total=2.0e9)], quarters, {}))
    assert "$4.00B" in row and "2031-06-30" in row and "25%" in row
    assert "apart" not in row and "note" not in row


def test_a_share_across_far_dates_is_marked(serve):
    row = _shown(serve, ([_year(total=2.0e9)], [], {}))
    assert "$2.00B" in row and "2030-12-31" in row and "50%" in row and "212 days apart" in row


def test_the_debt_note_stands_in_only_where_the_filing_gives_no_total(serve):
    row = _shown(serve, ([_year()], [], {"debt_note": NOTE}))
    assert "$3.00B" in row and "2030-12-31 · note" in row
    row = _shown(serve, ([_year(total=2.0e9)], [], {"debt_note": NOTE}))
    assert "$2.00B" in row and "· note" not in row
    # the note's guards are the Fundamentals board's: a balance date of another year is not used
    row = _shown(serve, ([_year()], [], {"debt_note": {**NOTE, "balance_date": "2029-12-31"}}))
    assert "$3.00B" not in row and "no total in its filings or its debt note" in row


def test_a_missing_total_is_a_dash_and_a_filed_zero_is_zero(serve):
    for record in (None, ([_year()], [{"period": "2031-06-30"}], {})):
        row = _shown(serve, record)
        assert "no total in its filings or its debt note" in row and "$0" not in row and "%</" not in row
    row = _shown(serve, ([], [{"period": "2031-06-30", "total_debt": 0.0}], {}))
    assert "$0" in row and "%</" not in row


def test_a_total_below_zero_is_a_dash(serve):
    row = _shown(serve, ([], [{"period": "2031-06-30", "total_debt": -1.0e9}], {}))
    assert "no total in its filings or its debt note" in row and "%</" not in row


def test_a_preliminary_total_is_not_used(serve):
    row = _shown(serve, ([], [{"period": "2031-06-30", "total_debt": 5.0e9, "preliminary": ["total_debt"]}], {}))
    assert "$5.00B" not in row


@pytest.mark.parametrize("line", own_debt.LARGER_LINES)
def test_a_total_below_another_debt_line_of_its_sheet_is_not_shown(serve, line):
    part = {"period": "2031-06-30", "total_debt": 0.5e9, line: 9.0e9}
    row = _shown(serve, ([], [part], {}))
    assert "2031-06-30 · only a part" in row and "$500M" not in row and "$9.00B" not in row and "%</" not in row
    # a whole total of an older sheet is taken instead, with its own date
    row = _shown(serve, ([_year(total=8.5e9)], [part], {}))
    assert "$8.50B" in row and "2030-12-31" in row and "only a part" not in row
    # but not one the larger line shows to be as short: that filing may just not tag the line
    row = _shown(serve, ([_year(total=0.5e9)], [part], {}))
    assert "2031-06-30 · only a part" in row and "$500M" not in row and "%</" not in row
    # a line of another balance date, and one the notes' discount explains, say nothing
    year = _year(total=2.0e9, unsecured_debt=5.0e9)
    year["period_ends"]["unsecured_debt"] = "2030-09-30"
    assert "$2.00B" in _shown(serve, ([year], [], {}))
    assert "$500M" in _shown(serve, ([], [{**part, line: 0.54e9}], {}))


def test_a_partial_sheet_farther_away_does_not_refuse_a_nearer_whole_one_2688(serve):
    old = _year(total=0.5e9, debt_combined_total=9.0e9)
    old["period_ends"]["debt_combined_total"] = "2030-12-31"
    row = _shown(serve, ([old], [{"period": "2031-06-30", "total_debt": 4.0e9}], {}))          # debt was paid down
    assert "$4.00B" in row and "2031-06-30" in row and "only a part" not in row
    # the nearer sheet still reads the same part: its filing just does not tag the larger line
    row = _shown(serve, ([old], [{"period": "2031-06-30", "total_debt": 0.6e9}], {}))
    assert "2030-12-31 · only a part" in row and "$600M" not in row


def test_a_sheet_with_a_debt_line_and_no_total_refuses_an_older_smaller_total_2688(serve):
    line = {"period": "2031-06-30", "debt_combined_total": 9.0e9}
    row = _shown(serve, ([_year(total=0.5e9)], [line], {}))
    assert "2031-06-30 · only a part" in row and "$500M" not in row
    assert "$8.50B" in _shown(serve, ([_year(total=8.5e9)], [line], {}))
    assert "$500M" in _shown(serve, ([_year(total=0.5e9)], [{**line, "preliminary": ["debt_combined_total"]}], {}))
    # and without any total the company has no figure, not a part of one
    assert "no total in its filings or its debt note" in _shown(serve, ([], [line], {}))


@pytest.mark.parametrize("held, text", [(1.004e9, "&gt;100%"), (1.2e9, "120%"), (1.0e9, "100%"), (-1.0e6, "&lt;1%"),
                                        (5.0e6, "&lt;1%")])
def test_the_share_at_its_edges_2688(held, text):
    r = {**_r(), "value_usd": held}
    cells = own_debt._debt_cells(r, {"value": 1.0e9, "date": date(2031, 7, 31), "basis": "filed"}, True)
    assert f">{text}</" in cells and ("above the total" in cells) == (held > 1.0e9)


def test_a_balance_sheet_over_a_year_away_is_no_figure(serve):
    row = _shown(serve, ([_year("2029-12-31", total=2.0e9)], [], {}))
    assert "$2.00B" not in row and "no total in its filings or its debt note" in row


def test_more_held_than_owed_is_marked(serve):
    row = _shown(serve, ([], [{"period": "2031-06-30", "total_debt": 0.5e9}], {}))
    assert "200%" in row and "above the total" in row


def test_unreadable_statements_cost_the_columns_not_the_section(serve, monkeypatch):
    serve([_r(ticker="ZZA", value=1.0e9)])

    def boom(tickers):
        raise RuntimeError("fundamentals store unreadable")

    monkeypatch.setattr(own_debt, "_records", boom)
    html = own_debt.render(own_debt.payload(date(2031, 9, 1)))
    assert "Total debt could not be read" in html and "$1.00B" in _row(html, "ZZA")
    assert "the statements could not be read" in _row(html, "ZZA") and "no total in its filings" not in html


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
