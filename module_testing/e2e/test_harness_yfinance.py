"""The yfinance fake, observed end to end.

The fake counts calls in ``_CALLS``, but that list lives inside the dashboard **subprocess**: the test process can
never read it. It also writes each call to a log file (``$RC_E2E_YF_LOG``), which is what ``Dashboard.yf_calls`` reads.
Every "no call to Yahoo" assertion of this tier reads an empty log, so one test here makes a call and finds it there.

This file also pins the fake's ``fast_info`` contract: ``.shares`` / ``.last_price`` come from the fixture, and
``.market_cap`` raises, because real yfinance silently falls back to ``Ticker.info`` (a network call) for it.
"""
from __future__ import annotations

import pytest

from .harness import yfinance_fake
from .test_spx_gamma_rcdata import DAY, TAB, _board, _uw_routes, market_roots  # noqa: F401 - market_roots is a fixture

# Tue 2026-10-27 11:00 New York: the one read of Yahoo a board still makes is SPX Gamma's live spot in an open session.
SESSION_OPEN = "2026-10-27T15:00:00+00:00"


def test_a_call_to_yahoo_shows_in_the_dashboards_log(tmp_path, e2e_env, provider_routes, market_roots):  # noqa: F811
    _uw_routes(provider_routes)
    with _board(tmp_path, e2e_env, market_roots, stored=False, now=SESSION_OPEN) as dash:
        assert dash.view(TAB).status_code == 200 and dash.yf_calls() == []
        job = dash.run_job("/run/spxgamma", date=DAY)
        assert "history:^GSPC" in dash.yf_calls(), f"{job}\n{dash.logs()}"


class TestFastInfoContract:
    """The two values the fake answers, and the one attribute nobody may read."""

    def test_shares_and_last_price_come_from_the_fixture(self):
        fi = yfinance_fake.FakeTicker("MU").fast_info
        assert fi.shares == pytest.approx(1.12e9)
        assert fi.last_price == pytest.approx(110.0)

    def test_market_cap_raises_instead_of_falling_back_to_info(self):
        with pytest.raises(AssertionError):
            _ = yfinance_fake.FakeTicker("MU").fast_info.market_cap

    def test_a_ticker_without_fast_info_yields_no_numbers(self):
        fi = yfinance_fake.FakeTicker("NOCAP").fast_info
        assert fi.shares is None
        assert fi.last_price is None
