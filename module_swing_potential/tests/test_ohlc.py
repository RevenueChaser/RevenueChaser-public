"""Swing scan provenance: the payload's data date (``load_ohlc`` and its cache tests went with the loader)."""
from __future__ import annotations

import pandas as pd


def _df(periods=300) -> pd.DataFrame:
    """300 business days of rising bars; other test files import it."""
    idx = pd.bdate_range("2024-01-01", periods=periods)
    close = pd.Series(100 + pd.Series(range(periods), index=idx) * 0.1, index=idx)
    return pd.DataFrame({
        "Open": close.shift(1).fillna(close.iloc[0]),
        "High": close * 1.01,
        "Low": close * 0.99,
        "Close": close,
        "Volume": 1_000_000,
    })


def test_a_stale_bar_frame_is_counted(rawstore_tmp_db, monkeypatch):
    from revenuechaser.module_swing_potential import pipeline
    frame = _df()
    frame.attrs["stale"] = True
    monkeypatch.setattr(pipeline.screen_common, "load_bars", lambda *a, **k: (frame, frame))
    monkeypatch.setattr(pipeline, "compute_indicators", lambda df, spy, **k: {"price": 100.0, "atr14": 2.0})
    assert pipeline._compute_row({"ticker": "AAPL"}, None)["ohlc_stale"] is True


class TestScanProvenance:
    """``generated_at`` is when the scan RAN; the data date lives in
    core/provenance.py and is asserted in core/tests/test_provenance.py."""

    def test_payload_carries_the_data_date(self):
        from revenuechaser.module_swing_potential.pipeline import build_payload
        p = build_payload([], run_stats={"data_as_of": "2026-08-31"})
        assert p["data_as_of"] == "2026-08-31"
        assert p["generated_at"][:10] != "2026-08-31"

    def test_data_as_of_delegates_to_provenance(self, rawstore_tmp_db):
        from revenuechaser.core import rawstore
        from revenuechaser.module_swing_potential import pipeline
        from revenuechaser.core.tests.d01_seed import seed_d01
        assert pipeline.data_as_of() is None
        seed_d01("AAPL", ["2026-08-31"], 1.0)                 # the D01 date of a scored name (K7, #383 R3)
        rawstore.replace_all("swing_scores", [{"ticker": "AAPL"}])
        assert pipeline.data_as_of() == "2026-08-31"
