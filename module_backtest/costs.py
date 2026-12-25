"""What one trade costs, as a share of the stake, by company value and half of the years (#2325).

``TABLE`` is estimated once from the days' highs and lows (``panel counts``, Corwin and Schultz 2012), set beside a
published table of spreads by size, rounded up, and frozen here before any rule is run. While it is ``None`` the board
runs nothing.
"""
from __future__ import annotations

import numpy as np

#: Company values in dollars; a company without one pays what the smallest pay.
EDGES = (50e6, 300e6, 2e9)
#: (first half, second half), each from the smallest companies to the largest.
TABLE: tuple[tuple[float, ...], tuple[float, ...]] | None = None


def one_trade(cap: np.ndarray, first_half: bool) -> np.ndarray:
    if TABLE is None:
        raise RuntimeError("the cost table is not set")
    group = np.searchsorted(EDGES, np.nan_to_num(cap, nan=0.0), side="right")
    return np.array(TABLE[0 if first_half else 1])[group]
