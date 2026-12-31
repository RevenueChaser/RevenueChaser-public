"""#2943: the scans' reference session and stale names come from the newest stored session with a close, without the
split-adjusted view, and so do the ledger's (#3322): SPY's own session is asked for its one day."""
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


def _asked(monkeypatch) -> list[tuple[str, list]]:
    asked, read_store = [], prices._read
    monkeypatch.setattr(prices, "_read", lambda sql, params=None, layer=True: asked.append((sql, params)) or read_store(sql, params, layer))
    return asked


def test_the_session_check_reads_only_the_session(monkeypatch):
    prices_store.put_bars([_spy(DAY, 500.0), _spy(NEXT, 501.0)])
    asked = _asked(monkeypatch)
    assert ledger.d01_has_session(NEXT, "SPY") is True and ledger.d01_has_session(LAST, "SPY") is False
    assert [params for _, params in asked] == [["SPY", NEXT, NEXT], ["SPY", LAST, LAST]]


def test_the_ledgers_bars_are_the_views_without_reading_it(monkeypatch):
    """#3322: SPY's one day took 465 MB through ``price_bars_daily`` and got the board starters killed. The names stand in the
    query one by one: DuckDB does not take a list parameter down to the bars."""
    halted = {"ticker": "HALT", "session_date": NEXT, "close": 10.0, "open": None, "volume": None}
    no_trade = {"ticker": "QUIET", "session_date": NEXT, "close": 10.0, "open": None, "volume": 0.0}
    renamed = [{**_spy(day, 10.0), "ticker": t, "symbol": t, "security_id": "S1"} for day, t in ((DAY, "OLD"), (NEXT, "NEW"))]
    index = {**_spy(DAY, 5000.0), "ticker": "INDEX", "symbol": "INDEX", "security_id": "index:SPX"}
    prices_store.put_bars([_spy(DAY, 500.0), _spy(LAST, 501.0), {**_spy(DAY, 10.0), "ticker": "HALT"}, halted, no_trade, *renamed, index])
    names = ["HALT", "INDEX", "NEW", "NONE", "OLD", "QUIET", "SPY"]
    view = {r["ticker"]: (r["day"], r["fetched_at"]) for r in prices._read(
        "SELECT ticker, CAST(max(session_date) AS TEXT) AS day, max(fetched_at) AS fetched_at FROM price_bars_daily "
        "WHERE NOT (open IS NULL AND volume IS NULL) AND session_date <= ? GROUP BY ticker", [NEXT])}
    assert {t: day for t, (day, _) in view.items()} == {"HALT": "2026-12-21", "NEW": "2026-12-22", "QUIET": "2026-12-22",
                                                           "SPY": "2026-12-21"}
    asked = _asked(monkeypatch)
    assert ledger.d01_last_bars(names, upto=NEXT) == view
    assert ledger.d01_newest_day(names) == "2026-12-23" and ledger.d01_newest_day(["HALT", "NONE"]) == "2026-12-21"
    assert asked and not [sql for sql, _ in asked if "price_bars_daily" in sql or "unnest" in sql]


def test_no_store_and_a_failed_read_are_no_reference(monkeypatch):
    assert screen_common.bars_reference_session() is None

    def locked(_tickers):
        raise OSError("the file is being swapped")
    monkeypatch.setattr(read, "last_sessions", locked)
    assert screen_common.bars_reference_session() is None
