"""#2943: the scans' reference session and stale names come from the newest stored session with a close, without the
split-adjusted view, and SPY's own session is asked of that view for its one day."""
from __future__ import annotations

from datetime import date

from revenuechaser.core import ledger, prices, screen_common
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests import prices_store

DAY, NEXT, LAST = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


def _spy(day, close, **kw):
    return {"ticker": "SPY", "session_date": day, "close": close, **kw}


def test_a_spy_row_without_a_close_is_not_the_reference():
    carried = _spy(LAST, 500.0, open=None, volume=None)
    prices_store.put_bars([_spy(DAY, 500.0), _spy(NEXT, None, open=501.0), carried])
    assert screen_common.bars_reference_session() == DAY


def test_the_reference_does_not_read_the_view(monkeypatch):
    prices_store.put_bars([_spy(DAY, 500.0), _spy(NEXT, 501.0)])

    def view(*a, **k):
        raise AssertionError("the price_bars_daily view was read for one date")
    monkeypatch.setattr(ledger, "d01_last_bars", view)
    assert screen_common.bars_reference_session() == NEXT


def test_the_stale_names_do_not_read_the_view(monkeypatch):
    names = [f"N{i:02d}" for i in range(20)]
    prices_store.put_bars([{**_spy(NEXT, 10.0), "ticker": t} for t in names] + [{**_spy(DAY, 10.0), "ticker": "LATE"}])

    def view(*a, **k):
        raise AssertionError("the price_bars_daily view was read for the names' newest day")
    monkeypatch.setattr(ledger, "d01_last_bars", view)
    assert screen_common.stale_names([*names, "late", "NONE"], NEXT) == {"LATE"}


def test_the_session_check_reads_only_the_session_of_the_view(monkeypatch):
    prices_store.put_bars([_spy(DAY, 500.0), _spy(NEXT, 501.0)])
    asked, read_view = [], prices._read
    monkeypatch.setattr(prices, "_read", lambda sql, params=None, layer=True: asked.append(params) or read_view(sql, params, layer))
    assert ledger.d01_has_session(NEXT, "SPY") is True and ledger.d01_has_session(LAST, "SPY") is False
    assert asked == [[["SPY"], NEXT, NEXT], [["SPY"], LAST, LAST]]


def test_no_store_and_a_failed_read_are_no_reference(monkeypatch):
    assert screen_common.bars_reference_session() is None

    def locked(_tickers):
        raise OSError("the file is being swapped")
    monkeypatch.setattr(read, "last_sessions", locked)
    assert screen_common.bars_reference_session() is None
