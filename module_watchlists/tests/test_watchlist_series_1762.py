"""Price-history parts (#1762): each watch-list ticker's daily closes as ``{t, c}``, written beside the Swing envelope.

The closes are AAPL's real split-basis closes of 2-4 Dec 2026, read from the 6 Dec weekly copy of the prices store.
The prices read is stubbed: what is under test is which tickers are asked for, the column shape, and that the parts
land as files next to the board's envelope.
"""
from __future__ import annotations

import gzip
import json

import pytest

from revenuechaser.app import runners
from revenuechaser.core import reporting_common, v2_parts
from revenuechaser.module_watchlists import series, store

pytestmark = pytest.mark.rawstore_schema_from_scratch

# 2, 3 and 4 Dec 2026, midnight UTC, in epoch seconds.
DEC2, DEC3, DEC4 = 1796169600, 1796256000, 1796342400


def _bars(rows):
    """A ``ticker_bars``-shaped frame from ``(ticker, day, close)``."""
    import pandas as pd
    return pd.DataFrame([{"ticker": t, "session_date": pd.Timestamp(d), "close": c} for t, d, c in rows])


@pytest.fixture
def lists():
    own = store.create_list("Growth")
    store.add_symbol(own, "NASDAQ:AAPL")
    store.add_symbol(own, "NYSE:BRK.B")
    job = store.create_list("Option chains", feeds="option")
    store.add_symbol(job, "NYSE:XOM")
    return own


@pytest.fixture
def aapl(monkeypatch):
    asked = {}

    def ticker_bars(names, **kw):
        asked.update(names=list(names), **kw)
        # Out of order and with a close-less bar, as a read may hand them over.
        return _bars([("AAPL", "2026-12-04", 345.87), ("AAPL", "2026-12-02", 350.95),
                      ("AAPL", "2026-12-03", float("nan")), ("AAPL", "2026-12-03", 346.85)])

    monkeypatch.setattr(series.read, "ticker_bars", ticker_bars)
    return asked


def test_a_part_key_is_the_ticker_in_lower_case_with_a_dot_as_a_dash():
    assert series.part_key("AAPL") == "close-aapl"
    assert series.part_key("BRK.B") == "close-brk-b"
    assert all(v2_parts.KEY.fullmatch(series.part_key(t)) for t in ("AAPL", "BRK.B", "BF/B"))


def test_only_avo_s_own_lists_are_read_not_the_job_lists(lists):
    # A stored BRK.B is asked for as the prices store's BRK-B (#2344 D14); its part key stays close-brk-b.
    assert series.tickers() == ["AAPL", "BRK-B"]


def test_the_columns_are_oldest_first_with_the_close_less_bar_left_out():
    out = series.columns(_bars([("AAPL", "2026-12-04", 345.87), ("AAPL", "2026-12-02", 350.95),
                                ("AAPL", "2026-12-03", None), ("AAPL", "2026-12-03", 346.85)]))
    assert out == {"AAPL": {"ticker": "AAPL", "t": [DEC2, DEC3, DEC4], "c": [350.95, 346.85, 345.87]}}


def test_a_close_keeps_six_significant_figures():
    out = series.columns(_bars([("X", "2026-12-02", 0.00123456789), ("X", "2026-12-03", 123456.789)]))
    assert out["X"]["c"] == [0.00123457, 123457.0]


def test_the_parts_are_one_split_basis_read_of_every_list_ticker(lists, aapl):
    parts = series.parts()
    assert aapl == {"names": ["AAPL", "BRK-B"], "basis": "split"}
    assert parts == {"close-aapl": {"ticker": "AAPL", "t": [DEC2, DEC3, DEC4], "c": [350.95, 346.85, 345.87]}}


def test_no_list_means_no_read_and_no_part(monkeypatch):
    monkeypatch.setattr(series.read, "ticker_bars", lambda *a, **k: pytest.fail("no list, no prices read"))
    assert series.parts() == {}


def test_the_parts_land_next_to_the_swing_envelope_with_its_run(tmp_path, lists, aapl):
    html = tmp_path / "swing_potential_latest.html"
    reporting_common.write_board(html, "<p>swing</p>", {"rows": []}, run_id="run-1762", extras=series.parts())
    part = json.loads(gzip.decompress(v2_parts.part_path(html, "close-aapl").read_bytes()))
    assert part["board"] == "module_swing_potential" and part["run_id"] == "run-1762"
    assert part["part"] == "close-aapl"
    assert part["data"]["t"] == [DEC2, DEC3, DEC4] and part["data"]["c"] == [350.95, 346.85, 345.87]


def test_a_failing_parts_build_costs_the_charts_not_the_board(monkeypatch):
    def broken():
        raise RuntimeError("prices store away")

    monkeypatch.setattr(series, "parts", broken)
    assert runners._price_parts() == {}
