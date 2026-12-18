"""Fundamentals: a board row carries the extract version of the EDGAR row behind it (#278 G1). Offline.

The result history this file was written for (``core/history.record_run``, the ``*_history`` tables of
``history.duckdb``) went with #860; the file was named ``test_fundamentals_history_278.py`` until #1593. What it holds today:
``pipeline._compute_row`` puts ``edgar_extract_version`` on the row from the meta ``sec_edgar.get_fundamentals``
answers with: the current version, an older one, or None when the meta has none.
"""
from __future__ import annotations

import pandas as pd
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.module_fundamentals import pipeline

CUR = sec_edgar.EXTRACT_VERSION


# ── _compute_row carries the version of the EDGAR row behind the metrics ─────

@pytest.mark.parametrize("meta, want", [({"extract_version": CUR}, CUR), ({"extract_version": 1}, 1), ({}, None)])
def test_compute_row_carries_the_extract_version_of_the_edgar_row(monkeypatch, meta, want):
    monkeypatch.setattr(pipeline.sec_edgar, "get_fundamentals", lambda t, no_fetch=False: ([{"x": 1}], [], meta))
    frame = pd.DataFrame({"Close": [1.0]})
    monkeypatch.setattr(pipeline.screen_common, "load_bars", lambda *a, **k: (frame, frame))     # D01 (C12)
    monkeypatch.setattr(pipeline, "ohlc_drop_reason", lambda df: None)
    monkeypatch.setattr(pipeline, "compute_indicators", lambda df, spy, **k: {"price": 10.0, "sma200": 5.0,
                                                                              "within_52w_high_pct": 0.9})
    monkeypatch.setattr(pipeline, "_ttm_metrics", lambda q, a: {k: None for k in (
        "rev_growth_ttm", "fcf_margin", "ro40", "ro40_basis", "ttm_revenue", "ttm_net_income")})
    monkeypatch.setattr(pipeline, "_quality_metrics", lambda a, q=None, **_: {k: None for k in (
        "gross_margin", "roic", "net_debt_ebitda", "total_equity")})
    row = pipeline._compute_row({"ticker": "AAA", "market_cap": 1e9}, None, spine={})
    assert row["edgar_extract_version"] == want
