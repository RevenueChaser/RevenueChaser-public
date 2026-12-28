"""Value Chain board, end to end: with no stored filings the board renders its empty state.

The job, the extraction and the render over stored filings are tested in ``module_value_chain/tests``.
"""
from __future__ import annotations


class TestEmptyStore:
    def test_a_board_with_no_data_renders_an_empty_state(self, dashboard):
        r = dashboard.view("module_value_chain")
        assert r.status_code == 200
        assert "No companies with supplier / customer links yet" in r.text
