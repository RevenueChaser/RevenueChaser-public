"""Asymmetric Growth board, end to end (#202): the screener that goes through Fetch and Refresh on the real server.

Two names with EDGAR annual data and daily bars are seeded in the served files, as the builder leaves them. A Fetch
scores and stores them, and a Refresh shows the stored cards after the cache was emptied, with no provider call. On
an empty store a Refresh says so.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_asymmetric_growth.report import payload_cards
from revenuechaser.rcdata.tests import fund_store, universe_store

from .harness.screener_seed import bars_to, seed_d01
from .harness.shared import clear_cache_dir, store_of

_ANNUAL = [
    {"fiscal_year": "2023", "revenue": 800.0, "gross_profit": 400.0, "operating_cash_flow": 120.0,
     "capex": 20.0, "total_debt": 50.0, "cash": 200.0, "total_assets": 1000.0,
     "rd_expense": 100.0, "diluted_shares": 100.0},
    {"fiscal_year": "2024", "revenue": 850.0, "gross_profit": 500.0, "operating_cash_flow": 150.0,
     "capex": 25.0, "total_debt": 50.0, "cash": 250.0, "total_assets": 1050.0,
     "rd_expense": 130.0, "diluted_shares": 101.0},
    {"fiscal_year": "2025", "revenue": 1080.0, "gross_profit": 700.0, "operating_cash_flow": 250.0,
     "capex": 40.0, "total_debt": 60.0, "cash": 400.0, "total_assets": 1200.0,
     "rd_expense": 200.0, "diluted_shares": 102.0},
]


def _seed(tickers) -> float:
    """``tickers`` in the spine with annual figures and bars up to the last complete session, SPY's bars beside them.
    Returns the last close."""
    bars = bars_to(calendar.latest_complete_session())
    universe_store.replace([{"ticker": t, "name": f"{t} Inc", "sector": "Technology", "industry": "Semiconductors"}
                            for t in tickers])
    fund_store.put_edgar([{"ticker": t, "annual": _ANNUAL, "quarterly": [],
                           "meta": {"entity_name": f"{t} Corp", "is_us": True}} for t in tickers])
    for t in [*tickers, "SPY"]:
        seed_d01(t, bars)
    return float(bars["Close"].iloc[-1])


def _cards(dashboard) -> dict[str, tuple]:
    """``{ticker: (price, points)}`` of the cards the page loads after its HTML."""
    r = dashboard.get("/view/module_asymmetric_growth/payload.json")
    assert r.status_code == 200, r.text
    return {c["ticker"]: (c["price"], c["total_points"]) for c in payload_cards(r.json())}


def test_a_fetch_scores_the_stored_names_and_a_refresh_shows_them_from_the_store(dashboard, provider_routes):
    with store_of(dashboard):
        close = _seed(["AAA", "BBB"])
    job = dashboard.run_job("/run/module_asymmetric_growth", mode="fetch")
    dashboard.wait_until_idle()
    assert job.ok, f"{job}\n{dashboard.logs()}"
    fetched = _cards(dashboard)
    assert set(fetched) == {"AAA", "BBB"} and dashboard.table_count("ticker_scores") == 2
    assert all(price == pytest.approx(close) and points > 0 for price, points in fetched.values()), fetched

    clear_cache_dir(dashboard.cache_dir)
    before = provider_routes.request_count
    assert dashboard.view("module_asymmetric_growth", refresh=True).status_code == 200
    assert _cards(dashboard) == fetched
    assert provider_routes.request_count == before and dashboard.yf_calls() == [], "a Refresh asked a provider"


def test_refresh_with_no_stored_universe_says_so_and_calls_nothing(dashboard, provider_routes):
    before = provider_routes.request_count
    r = dashboard.view("module_asymmetric_growth", refresh=True)
    assert r.status_code == 200
    assert "No stored universe yet" in r.text and "The identity build writes it" in r.text
    assert "Click Refresh to retry" not in r.text
    assert dashboard.yf_calls() == [], "a Refresh reached the Yahoo screener"
    assert provider_routes.request_count == before
