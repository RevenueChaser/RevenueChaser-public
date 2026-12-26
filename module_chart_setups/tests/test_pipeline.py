"""One Chart Setups scan over a served prices store (#68): the right day, the right names, nothing after the session."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import calendar
from revenuechaser.core import universe as core_universe
from revenuechaser.module_chart_setups import pipeline
from revenuechaser.rcdata.tests import fund_store, prices_store

LAST = date(2026, 12, 23)
DAYS = [d for d in (LAST - timedelta(days=k) for k in range(60, -1, -1)) if calendar.is_trading_day(d)]
QUIET = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1e6}
PIVOT = {"open": 111.0, "high": 125.0, "low": 110.0, "close": 120.0, "volume": 3e6}


def _bars(ticker, last=PIVOT, days=DAYS):
    return [{"ticker": ticker, "session_date": d, **(last if d == days[-1] else QUIET)} for d in days]


def _scan():
    return pipeline.run_scan(datetime(2026, 12, 23, 20, 0, tzinfo=ZoneInfo("America/New_York")))


@pytest.fixture
def market(monkeypatch):
    names = ["GOOD", "HALT", "FUND", "CALM"]
    monkeypatch.setattr(core_universe, "universe_with_stats", lambda *a, **k: (
        [{"ticker": t, "name": f"{t} Inc", "sector": "Technology", "market_cap": 5e8} for t in names], {}))
    monkeypatch.setattr(core_universe, "excluded_tickers", lambda: {"FUND"})


def test_the_days_pivot_is_listed_and_nothing_else(market, monkeypatch):
    monkeypatch.setattr(pipeline, "CHUNK", 1)
    prices_store.put_bars(_bars("SPY", QUIET) + _bars("GOOD") + _bars("HALT", days=DAYS[:-1]) + _bars("FUND") + _bars("CALM", QUIET))
    got = _scan()
    assert (got["data_as_of"], got["checked"]) == ("2026-12-23", 3)
    assert got["stale"] == ["HALT"] and got["prices_outage"]
    (row,) = got["setups"]["episodic_pivot"]
    assert row["ticker"] == "GOOD" and row["gap"] == pytest.approx(0.11) and row["volx"] == pytest.approx(3.6)
    assert row["le200"] is None, "a figure without its history is empty, not a number"
    assert (row["price"], row["name"], row["sector"], row["market_cap"], row["index"]) == (120.0, "GOOD Inc", "Technology", 5e8, [])
    assert got["newest"] == "2026-12-23" and not got["no_data"]
    assert got["setups"]["squeeze"] == [] and got["setups"]["ema200_touch"] == []


def test_a_company_in_a_merger_stays_in_the_list_with_the_day_of_its_filing(market):
    prices_store.put_bars(_bars("SPY", QUIET) + _bars("GOOD") + _bars("CALM"))
    fund_store.put_companies([("GOOD", "11"), ("CALM", "12")])
    fund_store.put_filings([{"cik": "11", "accession": "a", "form": "DEFM14A", "filing_date": date(2026, 11, 16)}])
    assert {r["ticker"]: r["merger_filed"] for r in _scan()["setups"]["episodic_pivot"]} == {"GOOD": "2026-11-16", "CALM": None}


def test_a_session_that_is_not_complete_yet_is_not_the_boards_day(market):
    after = [{"ticker": t, "session_date": date(2026, 12, 24), **PIVOT} for t in ("SPY", "CALM")]
    prices_store.put_bars(_bars("SPY", QUIET) + _bars("CALM", QUIET) + after)
    got = _scan()
    assert got["data_as_of"] == "2026-12-23" and got["setups"]["episodic_pivot"] == []


def test_without_stored_prices_the_scan_has_no_day(market):
    got = _scan()
    assert got["data_as_of"] is None and got["checked"] == 0 and not any(got["setups"].values())
    assert got["no_data"] and got["no_data_message"].startswith("No stored daily prices") and not got["prices_outage"]


def test_prices_that_are_late_show_the_day_they_are_of(market):
    prices_store.put_bars(_bars("SPY", QUIET, DAYS[:-1]) + _bars("CALM", QUIET, DAYS[:-1]))
    got = _scan()
    assert (got["data_as_of"], got["newest"]) == ("2026-12-22", "2026-12-23") and got["stale"] == ["GOOD", "HALT"]
