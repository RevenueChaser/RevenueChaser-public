"""The Reclaim rule of the Swing board's second v2 list (#1834 N2; claude-coordinator
``repos/revenuechaser/board_swing_potential/plans/2026-12-06_2344_reclaim-rule.md``, fixed before any count was run).

A name is listed on the one session its close is strictly above its own 50-day average after at least
``SESSIONS_BELOW`` sessions in a row strictly below the average of their own day. A close equal to the average is
neither, so it ends a run. Closes are split-adjusted, not dividend-adjusted: the bars the board's averages come from.
"""
from __future__ import annotations

import pandas as pd

from revenuechaser.module_swing_potential import config
from revenuechaser.module_swing_potential.indicators import normalize_ohlcv

#: Not a setting: the count that let this list be built (7 Dec 2026, a median of 32 names a day) ran on this number.
SESSIONS_BELOW = 10
#: The rule's stocks, as that count took them (``rcdata/build/prices/universe.py`` ``STOCK_TYPES``).
STOCK_TYPES = ("adr", "common", "mlp", "reit")


def reclaim(df: pd.DataFrame) -> dict | None:
    """``{"sma50", "above_sma50", "below_sessions"}`` when the last bar is a Reclaim, else None. ``above_sma50`` is the
    fraction the close stands above the average; ``below_sessions`` is the run's length, as far as the bars reach."""
    bars = normalize_ohlcv(df)
    if len(bars) < config.SMA_SHORT + SESSIONS_BELOW:     # the oldest of those sessions needs an average of its own
        return None
    close = bars["Close"]
    sma = close.rolling(config.SMA_SHORT).mean()
    last, average = float(close.iloc[-1]), float(sma.iloc[-1])
    if not last > average:
        return None
    below = 0
    for under in (close < sma).iloc[-2::-1]:               # a session without an average is not below it
        if not under:
            break
        below += 1
    if below < SESSIONS_BELOW:
        return None
    return {"sma50": average, "above_sma50": last / average - 1.0, "below_sessions": below}
