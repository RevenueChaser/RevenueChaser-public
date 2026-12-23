"""#2265: indicators read their periods from config, RS is date-aligned with SPY, and windows are strict/warmed up."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from revenuechaser.module_swing_potential import config, indicators


def _bars(n: int = 300) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n)
    rows = np.arange(n, dtype=float)
    close = pd.Series(100.0 + rows * 0.1 + 4.0 * np.sin(rows / 3.0), index=idx)
    high = close + 1.5 + (rows % 5) * 0.2
    low = close - 1.5 - (rows % 4) * 0.15
    open_ = close.shift(1).fillna(close.iloc[0])
    volume = pd.Series(1_000_000.0 + (rows % 10) * 1_000.0, index=idx)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume})


def test_periods_are_read_from_config(monkeypatch):
    monkeypatch.setattr(config, "ATR_PERIOD", 5)
    monkeypatch.setattr(config, "CONSISTENCY_LOOKBACK", 60)
    monkeypatch.setattr(config, "SMA_SHORT", 30)
    df = _bars(300)
    ind = indicators.compute_indicators(df)
    close = df["Close"]

    assert ind["sma50"] == pytest.approx(close.rolling(30).mean().iloc[-1])
    prev = close.shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(),
                    (df["Low"] - prev).abs()], axis=1).max(axis=1)
    assert ind["atr14"] == pytest.approx(tr.rolling(5).mean().iloc[-1])
    sma30 = close.rolling(30).mean()
    assert ind["consistency_6m"] == pytest.approx((close > sma30).tail(60).mean())


def test_rs_is_date_aligned_with_spy_when_the_ticker_misses_sessions():
    spy = _bars(280)
    ticker = spy.drop(index=spy.index[list(range(230, 240))])
    ind = indicators.compute_indicators(ticker, spy_df=spy)
    assert ind["rs_vs_spy_12m"] == pytest.approx(0.0, abs=1e-12)
    assert ind["rs_vs_spy_3m"] == pytest.approx(0.0, abs=1e-12)


def test_returns_count_spy_sessions_and_need_a_bar_on_the_base_day():
    """#2381: 10 missed sessions must not start the ticker's window 10 days before SPY's."""
    spy = _bars(280)
    full = indicators.compute_indicators(spy, spy_df=spy)
    gap = indicators.compute_indicators(spy.drop(index=spy.index[230:240]), spy_df=spy)
    for key in ("ret_3m", "mom_12_1"):
        assert gap[key] == pytest.approx(full[key]) and gap[key] is not None
    no_base = indicators.compute_indicators(spy.drop(index=spy.index[-64]), spy_df=spy)     # the 3-month base day
    assert no_base["ret_3m"] is None and no_base["rs_vs_spy_3m"] is None
    assert no_base["mom_12_1"] == pytest.approx(full["mom_12_1"])


def test_a_nan_high_in_the_window_makes_the_range_and_high_unknown():
    df = _bars(260)
    df.loc[df.index[-5], "High"] = np.nan
    ind = indicators.compute_indicators(df)
    assert ind["adr_pct"] is None
    assert ind["range_recent"] is None
    assert ind["high_52w"] is None
    assert ind["atr14"] is None
    assert ind["price"] == pytest.approx(float(df["Close"].iloc[-1]))

    # An Open-only gap (the store's no-trade bar) keeps every range defined.
    df = _bars(260)
    df.loc[df.index[-3], "Open"] = np.nan
    assert isinstance(indicators.compute_indicators(df)["adr_pct"], float)


def test_a_short_history_has_no_52_week_values():
    ind = indicators.compute_indicators(_bars(100))
    for key in ("low_52w", "high_52w", "above_52w_low_pct", "within_52w_high_pct"):
        assert ind[key] is None, key


def test_consistency_needs_the_sma_warm_up():
    short = pd.DataFrame({"Close": np.arange(1.0, 131.0)})
    assert indicators._consistency(short, config.CONSISTENCY_LOOKBACK) is None
    warm = pd.DataFrame({"Close": np.arange(1.0, 176.0)})
    assert indicators._consistency(warm, config.CONSISTENCY_LOOKBACK) == pytest.approx(1.0)


def test_breakout_volume_separates_no_up_day_from_no_evaluable_up_day():
    vol = pd.Series([1_000_000.0] * 25)
    close = pd.Series([100.0] * 25)
    close.iloc[20:] = [101.0, 100.0, 99.0, 98.0, 97.0]
    vol.iloc[20] = np.nan
    assert indicators._breakout_volume(vol, close) is None

    down_vol = pd.Series([1_000_000.0] * 25)
    down_close = pd.Series([100.0] * 20 + [99.0, 98.0, 97.0, 96.0, 95.0])
    assert indicators._breakout_volume(down_vol, down_close) == 0.0
