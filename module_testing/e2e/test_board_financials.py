"""Financials board, end to end: with nothing stored the board renders its empty state.

The render from the store and the error board of a failed render are tested in ``module_financials/tests`` and
``app/tests``.
"""
from __future__ import annotations


class TestEmptyStore:
    def test_a_board_with_no_data_renders_an_empty_state(self, dashboard):
        r = dashboard.view("module_financials")
        assert r.status_code == 200
        assert "No Financials data yet" in r.text
