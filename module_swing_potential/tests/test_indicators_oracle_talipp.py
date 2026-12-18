"""#2379 (Muse IN1-I1): talipp as an independent oracle for the Swing indicators, at periods read from config.

talipp is the oracle, never the implementation (skill avo-rc-indicators). The expected difference per indicator:

| Indicator | RC | talipp | Asserted |
|---|---|---|---|
| SMA | rolling mean | SMA | equal (1e-9) |
| EMA | ``ewm(adjust=False)``, seeded on the first close | EMA, seeded on the SMA of the first n | error shrinks with the bars, under 1e-6 at 300 |
| ATR | simple mean of the true range | Wilder smoothing | never compared with talipp: checked against a simple-mean TR |

talipp does not reject NaN, so every series here is clean. Each case sets a period other than the default through
config, so a reader that ignores config fails here (#2265 IN1-M1/M3).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from talipp.indicators import EMA, SMA

from revenuechaser.module_swing_potential import config, indicators


def _bars(n: int) -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=n)
    i = np.arange(n, dtype=float)
    close = pd.Series(50.0 + 0.05 * i + 3.0 * np.sin(i / 4.0), index=idx)
    return pd.DataFrame({"Open": close, "High": close + 1.0 + (i % 3) * 0.3, "Low": close - 1.0 - (i % 4) * 0.2,
                         "Close": close, "Volume": pd.Series(1e6, index=idx)})


def test_sma_equals_talipp_at_the_configured_periods(monkeypatch):
    monkeypatch.setattr(config, "SMA_SHORT", 30)
    monkeypatch.setattr(config, "SMA_MID", 120)
    monkeypatch.setattr(config, "SMA_LONG", 180)
    df = _bars(300)
    ind = indicators.compute_indicators(df)
    closes = df["Close"].tolist()
    for key, n in (("sma50", 30), ("sma150", 120), ("sma200", 180)):
        assert ind[key] == pytest.approx(SMA(n, input_values=closes)[-1], abs=1e-9), key


def test_ema_converges_to_talipp_at_the_configured_period(monkeypatch):
    monkeypatch.setattr(config, "EMA_FAST", 12)
    errors = []
    for n_bars in (60, 120, 300):
        df = _bars(n_bars)
        ind = indicators.compute_indicators(df)
        errors.append(abs(ind["ema10"] - EMA(12, input_values=df["Close"].tolist())[-1]))
    assert errors[0] > errors[1]
    assert errors[2] < 1e-6


def test_atr_is_the_simple_mean_of_the_true_range_at_the_configured_period(monkeypatch):
    monkeypatch.setattr(config, "ATR_PERIOD", 7)
    df = _bars(300)
    prev = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    assert indicators.compute_indicators(df)["atr14"] == pytest.approx(tr.tail(7).mean())

