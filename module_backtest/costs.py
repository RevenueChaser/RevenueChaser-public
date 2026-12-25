"""What one trade costs, as a share of the stake, by company value and half of the years (#2325).

Half the spread between bid and ask, rounded up and frozen on 25 Dec 2026, before any rule was run. It was estimated
once from the days' highs and lows (``panel counts``, Corwin and Schultz 2012) and set beside published spreads:

- 2007 to 2016: the estimate as it is under 300 million dollars. Above, where it is several times the published spreads,
  as this estimator is for shares that trade well, the highest published one of the group, rounded up (SEC, small-cap
  liquidity study, 2013, Table 4). The mean over our list is then 1.0 %, above the 0.82 % of 2003 to 2015 (Abdi and
  Ranaldo 2017, Table 3).
- 1998 to 2006: the estimate was too low for the smaller companies, because days with a single price say nothing and
  those have the widest spreads. The first three were raised until the mean spread over our list is the published 2.9 %
  (Goyenko, Holden and Trzcinka 2009, Table 1, 1993 to 2005), most for the smallest.

While ``TABLE`` is ``None`` the board runs nothing.
"""
from __future__ import annotations

import numpy as np

#: Company values in dollars; a company without one pays what the smallest pay.
EDGES = (50e6, 300e6, 2e9)
#: (first half, second half), each from the smallest companies to the largest.
TABLE: tuple[tuple[float, ...], tuple[float, ...]] | None = ((0.035, 0.017, 0.006, 0.004), (0.012, 0.008, 0.003, 0.002))


def one_trade(cap: np.ndarray, first_half: bool) -> np.ndarray:
    if TABLE is None:
        raise RuntimeError("the cost table is not set")
    group = np.searchsorted(EDGES, np.nan_to_num(cap, nan=0.0), side="right")
    return np.array(TABLE[0 if first_half else 1])[group]
