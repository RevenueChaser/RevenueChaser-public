"""Fundamentals board, end to end: a Refresh on an empty store says so and asks no provider.

It never shows the demo fixture (#205) and never calls the Yahoo screener (#145). A scan with stored rows is not run
here: the Fetch and Refresh of a screener on the real server are tested on Asymmetric Growth
(``test_board_asymmetric_growth.py``), the scoring in ``module_fundamentals/tests``.
"""
from __future__ import annotations


def _refresh(dashboard):
    return dashboard.view("module_fundamentals", refresh=True)


class TestRefreshIsStoreOnly:
    """#145: a Refresh never calls the screener."""


    def test_refresh_with_no_stored_universe_says_so_and_calls_nothing(self, dashboard, provider_routes):
        before = provider_routes.request_count
        r = _refresh(dashboard)
        assert r.status_code == 200
        assert "No stored universe yet" in r.text and "The identity build writes it" in r.text
        assert "[DEMO/FIXTURE]" not in r.text
        assert dashboard.yf_calls() == [], "a Refresh reached the Yahoo screener"
        assert provider_routes.request_count == before
