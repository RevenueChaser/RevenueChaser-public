"""#3259: the Insiders tab of v2's 13F board, the insiders' trades of every name we keep. The list itself is held by
``core/tests/test_insider_trades_3259.py``; the rows here are invented."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import calendar, ownership

TODAY = date(2026, 12, 23)


def _row(ticker, filed="2026-12-18", value=1000.0, side="buy", notes=(), **kw):
    return {"ticker": ticker, "tickers": [ticker], "cik": "1", "day": "2026-12-16", "filed": filed, "name": "Ann Example",
            "others": 0, "role": "CFO", "trade": {"buy": "Buy", "sale": "Sale"}.get(side, "Grant"), "side": side,
            "shares": 100.0, "price": 10.0, "value": value, "notes": list(notes), **kw}


@pytest.fixture
def ask(monkeypatch):
    """The route on a data version of its own, and what the list was asked."""
    from revenuechaser.app import dashboard
    dashboard.app.config["TESTING"] = True
    for name in ("module_sec_13f_insiders", "module_sec_13f_insiders_all"):
        dashboard._RENDER_MEMO.pop(name, None)
    monkeypatch.setattr(calendar, "today_ny", lambda *a: TODAY)

    def make(rows, query=""):
        asked = []

        def filed(since, least, today, **kw):
            asked.append((since, least, kw))
            if isinstance(rows, Exception):
                raise rows
            return rows
        monkeypatch.setattr(ownership, "insider_trades_filed", filed)
        answer = dashboard.app.test_client().get(f"/api/sec_13f/insiders{query}")
        return answer.status_code, answer.get_json(), asked
    return make


def test_the_tab_has_the_newest_filing_first_and_the_largest_of_a_day_first(ask):
    status, body, asked = ask([_row("A", value=None), _row("B", filed="2026-12-21"), _row("C", value=5000.0)])
    assert (status, body["days"], [r["ticker"] for r in body["rows"]]) == (200, 30, ["B", "C", "A"])
    assert sorted(body["rows"][0]) == sorted(("ticker", "day", "filed", "name", "others", "role", "trade", "side", "shares",
                                              "price", "value", "notes"))
    assert asked == [(date(2026, 11, 23), 0, {"sided": True, "checked": False})]
    assert ask([_row("A")])[2] == []                                     # no data file changed: not read again
    _, body, asked = ask([_row("A", side=None)], "?trades=all")
    assert [r["trade"] for r in body["rows"]] == ["Grant"] and asked[0][2] == {"sided": False, "checked": False}


def test_all_trades_are_cut_to_the_newest_and_the_buys_and_sales_are_not(ask, monkeypatch):
    from revenuechaser.module_sec_13f import v2_split
    monkeypatch.setattr(v2_split, "INSIDER_MOST", 2)
    rows = [_row("A", filed="2026-12-01"), _row("B", side=None, filed="2026-12-21"), _row("C", side=None, filed="2026-12-22")]
    _, body, _ = ask(rows, "?trades=all")
    assert ([r["ticker"] for r in body["rows"]], body["total"]) == (["C", "B"], 3)
    _, body, _ = ask([_row(t) for t in "ABC"])
    assert (len(body["rows"]), body["total"]) == (3, 3)


def test_a_broken_store_is_not_an_empty_list_and_unread_prices_are_read_again(ask):
    status, body, _ = ask(OSError("no ownership store"))
    assert (status, body["ok"]) == (503, False)
    assert ask([_row("A", notes=[ownership.PRICE_UNCHECKED])])[0] == 200
    _, body, asked = ask([_row("A")])
    assert len(asked) == 1 and body["rows"][0]["notes"] == []
