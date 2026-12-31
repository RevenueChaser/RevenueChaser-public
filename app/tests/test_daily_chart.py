"""What v2's live chart draws at one day a candle (``/api/live/v2/daily``, #1684): the prices store's bars, no fetch."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.app import daily_chart, dashboard
from revenuechaser.core import calendar
from revenuechaser.rcdata.tests import prices_store

TODAY = date(2026, 12, 30)
DAYS = [d for d in (TODAY - timedelta(days=n) for n in range(60, -1, -1)) if calendar.is_trading_day(d)]


def _bar(ticker: str, day: date, close: float, **more) -> dict:
    return {"ticker": ticker, "session_date": day, "open": close - 1, "high": close + 2, "low": close - 2, "close": close,
            "volume": 500.0, **more}


class _Clock(date):
    @classmethod
    def today(cls):
        return TODAY


@pytest.fixture
def stored(monkeypatch):
    """Two stocks to the store's newest session, one that stopped three sessions before it. Answers what was calculated."""
    prices_store.put_bars([_bar(t, d, 100.0 + i) for t in ("NORD", "BRK-B") for i, d in enumerate(DAYS)]
                          + [_bar("GONE", d, 5.0) for d in DAYS[:-3]])
    made, real = [], daily_chart.answer
    monkeypatch.setattr(daily_chart, "answer", lambda t, chosen: made.append(t) or real(t, chosen))
    monkeypatch.setattr(daily_chart, "date", _Clock)            # five years back from TODAY, whenever this runs
    dashboard._DAILY_MEMO.clear()
    yield made
    dashboard._DAILY_MEMO.clear()


def _get(query: str, status: int = 200, **headers) -> dict:
    r = dashboard.app.test_client().get("/api/live/v2/daily?" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _midnight(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def test_the_stored_sessions_are_the_candles(stored):
    got = _get("ticker=nord&ind=sma:3,vwap")
    assert got["t"] == [_midnight(d) for d in DAYS] and got["tf"] == 1440 and got["end"] is None
    assert [got[k][-1] for k in "ohlcv"] == [100.0 + len(DAYS) + n for n in (-2, 1, -3, -1)] + [500.0]
    sma, vwap = got["ind"]
    assert sma["series"][0]["v"][-1] == got["c"][-2] and vwap["note"] and set(vwap["series"][0]["v"]) == {None}
    assert got["ts"] == got["t"][-1] + 86_400 and got["newest"] == got["t"][-1]
    assert "error" not in got


def test_a_split_divides_the_candles_before_it_and_a_dividend_changes_none(stored):
    before = _get("ticker=NORD")
    prices_store.put_action("NORD", DAYS[-2], "split", 2.0)
    prices_store.put_action("NORD", DAYS[-1], "dividend", 1.0)
    got = _get("ticker=NORD")                       # the store changed, so the kept answer is not used
    assert got["c"] == [c / 2 for c in before["c"][:-2]] + before["c"][-2:]


def test_a_ticker_that_stands_still_carries_the_stores_newest_day(stored):
    got = _get("ticker=GONE")
    assert got["t"][-1] == _midnight(DAYS[-4]) and got["newest"] == _midnight(DAYS[-1])


def test_a_session_without_a_trade_counts_and_is_flat(stored):
    """Compustat gives it a close, volume 0 and no open; its high and low are quotes nobody paid (#3009)."""
    prices_store.put_bars([_bar("THIN", DAYS[-3], 7.0, volume=None), _bar("THIN", DAYS[-2], 9.0),
                           _bar("THIN", DAYS[-1], 8.0, open=None, volume=0.0),
                           *(_bar("QUIET", d, 8.0, volume=0.0) for d in DAYS[-2:])])
    got = _get("ticker=THIN&ind=sma:3")
    assert got["c"] == [7.0, 9.0, 8.0] and got["v"] == [0.0, 500.0, 0.0] and got["t"][-1] == got["newest"]
    assert [got[k][-1] for k in "ohl"] == [8.0] * 3 and got["ind"][0]["series"][0]["v"] == [None, None, 8.0]
    quiet = _get("ticker=QUIET")                    # one that does carry an open: nobody paid it either
    assert [quiet[k] for k in "ohlc"] == [[8.0, 8.0]] * 4


def test_a_session_without_a_range_counts_too(stored):
    prices_store.put_bars([_bar("BARE", d, 7.0 + i, high=None, low=None) for i, d in enumerate(DAYS[-3:])])
    got = _get("ticker=BARE")
    assert [got[k] for k in "ohlc"] == [[6.0, 7.0, 8.0], [7.0, 8.0, 9.0], [6.0, 7.0, 8.0], [7.0, 8.0, 9.0]]


def test_of_two_securities_under_one_symbol_only_the_one_trading_now_is_drawn(stored):
    """A company that left the exchange keeps its last symbol, and another takes it: their sessions must not mix."""
    prices_store.put_bars([_bar("DUP", d, 10.0, security_id="cik:1") for d in DAYS[:20]]
                          + [_bar("DUP", d, 200.0, security_id="cik:2") for d in DAYS[15:]])
    got = _get("ticker=DUP")
    assert got["t"] == [_midnight(d) for d in DAYS[15:]] and set(got["c"]) == {200.0}


def test_the_means_are_whole_over_the_sessions_sent(stored):
    """Five years are read for the 800 sent, so a mean of 200 has its number on the first of them."""
    long = [d for d in (TODAY - timedelta(days=n) for n in range(6 * 365, -1, -1)) if calendar.is_trading_day(d)]
    prices_store.put_bars([_bar("LONG", d, 100.0 + i) for i, d in enumerate(long)])
    got = _get("ticker=LONG&ind=sma:200,ema:200")
    assert got["t"] == [_midnight(d) for d in long[-800:]]
    sma, ema = got["ind"]
    assert sma["series"][0]["v"][0] == got["c"][0] - 99.5 and ema["from"] < 400


def test_a_bar_on_a_day_without_a_session_is_no_fault(stored):
    prices_store.put_bars([_bar("ODD", date(2026, 12, 25), 7.0)])
    assert _get("ticker=ODD")["c"] == [7.0]


def test_the_dotted_class_is_the_stores_dashed_one(stored):
    assert _get("ticker=BRK.B")["c"] == _get("ticker=BRK-B")["c"] != []


def test_a_ticker_that_is_not_stored_says_so(stored):
    got = _get("ticker=NOPE&ind=ema:9")
    assert got["t"] == [] and got["error"] == "the prices store holds no daily bars of NOPE" and got["ind"][0]["series"][0]["v"] == []


def test_without_the_stores_file_the_read_failed_and_the_ticker_is_not_blamed(stored, monkeypatch):
    monkeypatch.setattr(daily_chart.read, "missing", lambda kind, dataset=None: f"no {kind}.duckdb yet")
    assert _get("ticker=NORD", 503)["error"] == "the stored prices could not be read: no prices.duckdb yet"
    assert not dashboard._DAILY_MEMO


def test_a_bad_ask_is_refused_in_words(stored):
    assert _get("ticker=$$", 400)["error"] == "bad ticker"
    assert _get("ticker=NORD&ind=ema:1", 400)["error"].startswith("ema:1: length is 2 to 400")
    _get("ticker=NORD", 403, **{"Sec-Fetch-Site": "cross-site"})
    assert stored == []


def test_an_answer_is_used_again_while_the_store_is_the_same(stored):
    assert _get("ticker=NORD&ind=sma:3") == _get("ticker=NORD&ind=sma:3") and stored == ["NORD"]
