"""The three chart rules as pure functions (#68; plan section 2): no store, no clock.

A setup is the ``buy`` list of a Backtest rule (``module_backtest.rules``), so the list of the day and a later try on
the past are one rule. The columns carry the Backtest panel's names and formulas; every value of a day is made of that
day's bar and the bars before it, and is NaN where a bar or the history is missing, which meets no condition.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from revenuechaser.module_backtest import rules

#: One floor for every list, from the screener on a card avo approved (ulkser, 3 Jun 2026): price x 10-day volume over $100M.
FLOOR = {"kind": "traded", "millions": 100}

#: Fixed before their count was run. A change is a new dated note and a new try on the past, never a tuning.
SETUPS: dict[str, tuple[dict, ...]] = {
    "episodic_pivot": ({"kind": "gap", "percent": 10}, {"kind": "volume", "times": 3}, {"kind": "day", "side": "up", "percent": 10},
                       {"kind": "held"}, FLOOR),
    "squeeze": ({"kind": "squeeze"}, {"kind": "stack"}, FLOOR),
    "ema200_touch": ({"kind": "touch"}, FLOOR),
}
HOLD = 20                            # trading days a try on the past holds

EMAS = (8, 21, 50, 200)
SETTLED_ROW = 460                    # from here on the first close weighs under 1 % in the 200-day average
TOUCH = 0.01                         # the low is at most this far above the 200-day average
DEEPEST = 0.10                       # and at most this far under it: a fall through the average is no touch

# shortcut: conditions the Backtest catalogue does not have yet; the change that adds them to rules.py deletes them here
_OWN = {
    "gap": lambda row, percent: row["gap"] >= percent / 100,
    "held": lambda row: row["r1"] >= row["gap"],         # the close is not under the open: both are over the last close
    "squeeze": lambda row: row["sqz"] == 1,
    "stack": lambda row: row["stack"] == 1,
    "touch": lambda row: (row["le200"] <= TOUCH) & (row["le200"] >= -DEEPEST) & (row["e200p"] > 0),
    "traded": lambda row, millions: row["traded"] >= millions * 1e6,
}


def columns(bars: pd.DataFrame) -> pd.DataFrame:
    """The rules' columns and the screen's figures for one company, a row a bar. ``bars`` is oldest first, with
    ``open`` / ``high`` / ``low`` / ``close`` on one total-return basis and ``volume`` in shares. A price of zero is a
    missing one."""
    o, h, l, c = (bars[k].astype(float).where(lambda x: x > 0) for k in ("open", "high", "low", "close"))
    before = c.shift()
    # shortcut: dollars at the dividend-adjusted price, off by the dividend for the 20 days after a large special one
    dollars = c * bars["volume"].astype(float).fillna(0)
    usual = dollars.shift().rolling(20).mean()
    true_range = pd.concat([h - l, (h - before).abs(), (l - before).abs()], axis=1).max(axis=1, skipna=False)
    ema = {n: c.ewm(span=n, adjust=False).mean() for n in EMAS}
    settled = np.arange(1, len(bars) + 1) >= SETTLED_ROW
    over200 = (c / ema[200] - 1).where(settled)
    in_order = (ema[8] > ema[21]) & (ema[21] > ema[50]) & (ema[50] > ema[200])
    return pd.DataFrame({
        "r1": c / before - 1,
        "r5": c / c.shift(5) - 1,
        "gap": o / before - 1,
        "volx": dollars / usual.where(usual > 0),
        "traded": c * bars["volume"].astype(float).rolling(10).mean(),
        "sqz": _squeeze_days(c, true_range),
        "stack": in_order.astype(float).where(settled),
        "le200": (l / ema[200] - 1).where(settled),
        "e200p": over200.shift(),
        "over200": over200,
        "over21": (c / ema[21] - 1).where(settled),
        "in_range": (c - l) / (h - l).where(h > l),
        "r60_before": before / before.shift(60) - 1,
        "atr14": true_range.rolling(14).mean() / c,
        "high252": c / c.rolling(252).max() - 1,
    })


def _squeeze_days(close: pd.Series, true_range: pd.Series) -> pd.Series:
    """Sessions in a row, today included, on which two deviations of 20 closes are less than 1.5 mean true ranges; 0
    when they are not. A run whose first day cannot be known (a missing bar value before it) has no count, so it never
    reads as day 1."""
    deviation, usual = close.rolling(20).std(ddof=0), true_range.rolling(20).mean()
    on = 2 * deviation < 1.5 * usual
    run = (~on).cumsum()             # every day without a squeeze starts a run, and stands first in it
    known = (deviation.notna() & usual.notna()).groupby(run).transform("first")
    return on.astype(float).groupby(run).cumsum().where(known)


def meets(setup: str, frame: pd.DataFrame) -> np.ndarray:
    """Which rows of ``columns`` meet ``setup``."""
    row = {name: frame[name].to_numpy() for name in frame}
    ok = np.ones(len(frame), dtype=bool)
    shared = []
    for condition in SETUPS[setup]:
        fields = dict(condition)
        test = _OWN.get(fields.pop("kind"))
        if test is None:
            shared.append(condition)
        else:
            ok &= test(row, **fields)
    if shared:
        ok &= rules.mask(rules.parse({"buy": shared, "hold": HOLD}), row, np.ones(len(frame), dtype=bool))
    return ok
