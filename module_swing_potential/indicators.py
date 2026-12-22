"""Swing indicators — pure technical calculations over OHLCV history.

All functions are pure (no network, no I/O) so they are unit-testable with
synthetic data. ``compute_indicators`` produces the raw values consumed by the
screeners and the ranking engine; the screeners apply the thresholds.
"""
from __future__ import annotations

import logging

import pandas as pd

from revenuechaser.module_swing_potential import config

logger = logging.getLogger(__name__)

_REQUIRED = ("Open", "High", "Low", "Close", "Volume")


def normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Align/normalize OHLCV: required columns, datetime index, sorted, deduped."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    missing = [c for c in _REQUIRED if c not in out.columns]
    if missing:
        return pd.DataFrame()
    if not isinstance(out.index, pd.DatetimeIndex):
        idx = pd.to_datetime(out.index, errors="coerce", utc=True)
        out.index = idx.tz_localize(None) if idx.tz is not None else idx
    elif out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    out = out[list(_REQUIRED)].apply(pd.to_numeric, errors="coerce")
    out = out.dropna(subset=["Close"])
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def _to_float(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f else None  # NaN guard
    except (TypeError, ValueError):
        return None


def _ret(close: pd.Series, n: int, skip: int = 0) -> float | None:
    """The return from ``n`` bars ago to ``skip`` bars ago; None when either close is missing."""
    if len(close) < n + 1 or n <= 0:
        return None
    base = _to_float(close.iloc[-1 - n])
    last = _to_float(close.iloc[-1 - skip])
    if not base or not last:
        return None
    return last / base - 1.0


def return_measures(rclose: pd.Series, spy_close: pd.Series | None = None) -> dict:
    """``ret_3m``, ``mom_12_1``, ``rs_vs_spy_12m`` and ``rs_vs_spy_3m`` of one ticker's closes on the returns basis.

    With SPY the windows count SPY's sessions back from the newest session both have, so the ticker and SPY start on
    the same day; a ticker with no bar of a base day has no such return (#2381), never one over a longer window.
    Without a shared session the ticker's own bars are counted and RS is unknown."""
    year = config.YEAR_SESSIONS
    out = {"rs_vs_spy_12m": None, "rs_vs_spy_3m": None}
    spy_close = spy_close.dropna() if spy_close is not None else None
    shared = rclose.index.intersection(spy_close.index) if spy_close is not None else ()
    if len(shared):
        sessions = spy_close.loc[:shared.max()]
        rclose = rclose.reindex(sessions.index)          # a session the ticker has no bar of is NaN
        for key, n in (("rs_vs_spy_12m", year), ("rs_vs_spy_3m", 63)):
            own, spy = _ret(rclose, n), _ret(sessions, n)
            out[key] = own - spy if own is not None and spy is not None else None
    out["ret_3m"] = _ret(rclose, 63)
    # Jegadeesh-Titman 12-1: the return from 12 months ago to 1 month ago (skip the latest month).
    out["mom_12_1"] = _ret(rclose, year, 21)
    return out


def _strict_mean(series: pd.Series) -> float | None:
    """The window's mean, or None when any value in it is NaN (#2265 IN1-F7)."""
    if series.isna().any():
        return None
    return _to_float(series.mean())


def _sma(close: pd.Series, n: int) -> float | None:
    if len(close) < n:
        return None
    v = close.rolling(n).mean().iloc[-1]
    return _to_float(v)


def _ema(close: pd.Series, n: int) -> float | None:
    if len(close) < n:
        return None
    v = close.ewm(span=n, adjust=False).mean().iloc[-1]
    return _to_float(v)


def _atr(df: pd.DataFrame, n: int) -> float | None:
    if len(df) < n + 1:
        return None
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - prev_close).abs(), (df["Low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1, skipna=False)          # a missing High or Low is an unknown range, never a smaller one (#2265 IN1-F7)
    return _to_float(tr.rolling(n).mean().iloc[-1])


def _consistency(df: pd.DataFrame, lookback: int) -> float | None:
    """Share of the last ``lookback`` sessions closing above the short SMA (#2265 IN1-F2): None unless every
    comparison is valid (``lookback + SMA_SHORT - 1`` bars), so a short history is missing, never a lower share."""
    if len(df) < lookback + config.SMA_SHORT - 1:
        return None
    close = df["Close"].iloc[-lookback:]
    sma = df["Close"].rolling(config.SMA_SHORT).mean().iloc[-lookback:]
    if close.isna().any() or sma.isna().any():
        return None
    return _to_float((close > sma).mean())


def _max_move_1_3m(close: pd.Series) -> float | None:
    if len(close) < 64:
        return None
    last = _to_float(close.iloc[-1])
    if not last:
        return None
    best = -1.0
    for i in range(21, 64):  # 1..3 months back
        base = _to_float(close.iloc[-1 - i])
        if base:
            best = max(best, last / base - 1.0)
    return best if best > -1.0 else None


def _breakout_volume(vol: pd.Series, close: pd.Series | None = None) -> float | None:
    """Weinstein's volume confirmation (Swing review finding 3, PR 6): the best of the last ``VOL_WINDOW`` sessions'
    volume, each over the mean of the ``VOL_AVG_DAYS`` sessions before it (itself excluded, so a spike does not
    inflate its own average). None without enough bars, or when an up day exists but no session of the window has
    both numbers (#2265 IN1-F1). With ``close`` only an up day (close above the previous close) counts (Swing
    review D1, avo 17 Nov): heavy volume on a down day is selling, not a breakout, and down days are skipped. The
    window's average is missing when any of its ``VOL_AVG_DAYS`` values is NaN. With no up day in the window the
    ratio is 0.0."""
    vol = pd.to_numeric(vol, errors="coerce")
    if len(vol) < config.VOL_WINDOW + config.VOL_AVG_DAYS:
        return None
    ratios = []
    up_days = 0
    for i in range(len(vol) - config.VOL_WINDOW, len(vol)):
        if close is not None:
            today, prev = _to_float(close.iloc[i]), _to_float(close.iloc[i - 1])
            if today is None or prev is None or today <= prev:      # not a known up day: its volume never counts
                continue
        up_days += 1
        window_avg = vol.iloc[i - config.VOL_AVG_DAYS:i]
        if window_avg.isna().any():                                 # the average is missing: this day is not evaluable
            continue
        day = _to_float(vol.iloc[i])
        avg = _to_float(window_avg.mean())
        if day is not None and avg:
            ratios.append(day / avg)
    if up_days == 0:
        return 0.0
    return max(ratios) if ratios else None


def compute_indicators(df: pd.DataFrame, spy_df: pd.DataFrame | None = None,
                       returns_df: pd.DataFrame | None = None) -> dict:
    """Compute all raw indicator values for one ticker (plus optional SPY benchmark).

    ``df`` gives the levels (price, averages, the 52-week range, ADR, ATR, volume). ``returns_df``, when given, gives
    the returns (the 1-day, 1-week and 1-month changes, the 1-3 month move, 12-1 momentum and RS against SPY): D3
    (#383 R3 C12) reads D01's nominal bars for levels and its dividend-adjusted bars for returns. Without it ``df``
    gives both, as before.
    """
    ind: dict = {
        "price": None, "change_pct": None, "change_1w": None, "change_1m": None, "ret_3m": None,
        "ema10": None, "ema20": None, "ema20_prev": None,
        "ema10_prev": None, "sma50": None, "sma150": None, "sma200": None,
        "sma200_prev_1m": None, "sma150_prev_1m": None,
        "adr_pct": None, "low_52w": None, "high_52w": None,
        "above_52w_low_pct": None, "within_52w_high_pct": None,
        "vol_20d": None, "vol_ratio": None,
        "move_max_1_3m": None, "mom_12_1": None, "consistency_6m": None,
        "rs_vs_spy_12m": None, "rs_vs_spy_3m": None,
        "atr14": None, "range_recent": None, "range_before": None,
    }
    df = normalize_ohlcv(df)
    if df.empty:
        return ind

    close = df["Close"]
    rclose = close
    if returns_df is not None:
        r = normalize_ohlcv(returns_df)
        rclose = r["Close"] if not r.empty else close.iloc[:0]
    price = _to_float(close.iloc[-1])
    ind["price"] = price
    rlast = _to_float(rclose.iloc[-1]) if len(rclose) else None
    rprev = _to_float(rclose.iloc[-2]) if len(rclose) >= 2 else None
    ind["change_pct"] = (rlast / rprev - 1.0) if (rlast and rprev) else None
    ind["change_1w"] = _ret(rclose, 5)
    ind["change_1m"] = _ret(rclose, 21)

    ind["ema10"] = _ema(close, config.EMA_FAST)
    ind["ema20"] = _ema(close, config.EMA_SLOW)
    ind["ema10_prev"] = _ema(close.iloc[:-config.EMA_PREV_SESSIONS], config.EMA_FAST)
    ind["ema20_prev"] = _ema(close.iloc[:-config.EMA_PREV_SESSIONS], config.EMA_SLOW)
    ind["sma50"] = _sma(close, config.SMA_SHORT)
    ind["sma150"] = _sma(close, config.SMA_MID)
    ind["sma200"] = _sma(close, config.SMA_LONG)
    ind["sma200_prev_1m"] = _sma(close.iloc[:-config.MA_PREV_SESSIONS], config.SMA_LONG)
    ind["sma150_prev_1m"] = _sma(close.iloc[:-config.MA_PREV_SESSIONS], config.SMA_MID)

    rng = (df["High"] - df["Low"]) / close
    ind["adr_pct"] = _strict_mean(rng.tail(20))
    # Swing review B2: a consolidation proxy, the last sessions' mean range against the ones before them.
    n_recent, n_before = config.TIGHT_RECENT, config.TIGHT_BEFORE
    if len(rng) >= n_recent + n_before:
        ind["range_recent"] = _strict_mean(rng.tail(n_recent))
        ind["range_before"] = _strict_mean(rng.iloc[-(n_recent + n_before):-n_recent])

    if len(df) >= config.YEAR_SESSIONS:
        low_window = df["Low"].tail(config.YEAR_SESSIONS)
        high_window = df["High"].tail(config.YEAR_SESSIONS)
        low = _to_float(low_window.min()) if not low_window.isna().any() else None
        high = _to_float(high_window.max()) if not high_window.isna().any() else None
    else:
        low = None
        high = None
    ind["low_52w"] = low
    ind["high_52w"] = high
    ind["above_52w_low_pct"] = (price / low) if (price and low) else None
    ind["within_52w_high_pct"] = (price / high) if (price and high) else None

    vol = df["Volume"]
    # ``vol_20d`` is the plain 20-day mean, today included; ``vol_ratio`` is NOT today / vol_20d but the best of the
    # last VOL_WINDOW days, each against the VOL_AVG_DAYS before it (review 3). No card or row shows them side by
    # side (Opus review N4); do not divide one by the other.
    ind["vol_20d"] = _strict_mean(vol.tail(20))
    ind["vol_ratio"] = _breakout_volume(vol, close)

    ind["move_max_1_3m"] = _max_move_1_3m(rclose)
    spy = normalize_ohlcv(spy_df)
    ind.update(return_measures(rclose, spy["Close"] if not spy.empty else None))     # on the RETURNS series (D3)
    ind["consistency_6m"] = _consistency(df, config.CONSISTENCY_LOOKBACK)

    ind["atr14"] = _atr(df, config.ATR_PERIOD)
    return ind
