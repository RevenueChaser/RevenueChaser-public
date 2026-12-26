"""From months to a word (#2325). The word depends on how many rules were tried, so it is worked out when it is read,
from the stored numbers and today's count; nothing here says a rule "works"."""
from __future__ import annotations

import numpy as np
from scipy import stats

from .panel import FIRST_RULE_YEAR, HALF_YEAR, LAST_YEAR

LAGS = 6
FLOOR = 3.0                         # Harvey, Liu and Zhu (2016), for rules drawn from a known literature
LEVEL = 0.05
POWER = 0.84                        # seen 8 times in 10
MONTHS, TRADES, COMPANIES = 120, 300, 100

NOT_TESTABLE, WORSE, NOT_SHOWN, HELD = "Not testable", "Worse than the list", "Not shown", "Held up in the practice years"
AFTER_HELD = (f"Not proven. Tried on {FIRST_RULE_YEAR} to {LAST_YEAR} only; it needs years nobody has looked at, and a forward record.")


def newey_west(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean and its error for each row of ``x`` (rules x months), :data:`LAGS` lags."""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    n, e = x.shape[1], x - x.mean(axis=1, keepdims=True)
    var = (e * e).sum(axis=1)
    for k in range(1, min(LAGS, n - 1) + 1):
        var += 2 * (1 - k / (LAGS + 1)) * (e[:, k:] * e[:, :-k]).sum(axis=1)
    return x.mean(axis=1), np.sqrt(np.maximum(var, 0)) / n


def bar(tries: int, months: int) -> float:
    """The t a rule must reach after ``tries`` rules: Šidák at 5 % on Student's t with months / 4 degrees of freedom,
    because an error made from 6 lags of this few months is itself uncertain; never under :data:`FLOOR`."""
    p = 1 - (1 - LEVEL) ** (1 / max(tries, 1))
    return max(FLOOR, float(stats.t.ppf(1 - p / 2, months / 4)))


def luck(tries: int, months: int) -> float:
    """The t the best of ``tries`` useless rules reaches in half of all cases, on the same curve as :func:`bar`."""
    return float(stats.t.ppf(0.5 ** (1 / max(tries, 1)), months / 4))


def _worst_fall(level: np.ndarray) -> float:
    return float((level / np.maximum.accumulate(np.concatenate([[1.0], level]))[1:] - 1).min())


def measure(months: dict, trades: int, companies: int) -> dict:
    """The stored numbers of one run. Too little to judge: the counts alone, no return."""
    n = len(months["month"])
    out = {"months": n, "trades": trades, "companies": companies}
    if n < MONTHS or trades < TRADES or companies < COMPANIES:
        return {**out, "testable": False}
    if not all(np.isfinite(months[k]).all() for k in ("net", "gross", "list")):
        raise ValueError("a month without a number: the run is broken, not judged")
    gap, before = months["net"] - months["list"], months["gross"] - months["list"]
    (net, *checks), (se, *_) = newey_west(gap)
    (gross, *_), (gross_se, *_) = newey_west(before)
    if not (se > 0 and gross_se > 0):
        raise ValueError("the gap has no error: the run is broken, not judged")
    first = np.array([int(m[:4]) < HALF_YEAR for m in months["month"]])
    halves = [float(gap[0][at].mean()) if at.any() else None for at in (first, ~first)]
    mine, theirs = np.cumprod(1 + months["net"][0]), np.cumprod(1 + months["list"][0])
    return {**out, "testable": True, "gap": float(net), "se": float(se), "t": float(net / se), "gap_gross": float(gross),
            "t_gross": float(gross / gross_se), "halves": halves, "gap_raw": float(checks[0]), "gap_harsh": float(checks[1]),
            "costs": float(gross - net), "fall": _worst_fall(mine), "list_fall": _worst_fall(theirs),
            "curve": {"month": months["month"], "rule": [round(float(v), 4) for v in mine], "list": [round(float(v), 4) for v in theirs]}}


def word(m: dict, tries: int) -> dict:
    """The word for one run after ``tries`` distinct rules, and what it rests on."""
    if not m["testable"]:
        lacks = [f"{m[k]} of {need} {k}" for k, need in (("months", MONTHS), ("trades", TRADES), ("companies", COMPANIES)) if m[k] < need]
        return {"word": NOT_TESTABLE, "why": f"Too little to judge: {', '.join(lacks)}.", "bar": None, "smallest": None}
    need = bar(tries, m["months"])
    out = {"bar": round(need, 2), "smallest": (need + POWER) * m["se"], "luck": round(luck(tries, m["months"]), 2)}
    if m["t_gross"] <= -need:
        return {**out, "word": WORSE, "why": "Behind the list even before costs."}
    if m["t"] < need:
        behind = m["gap"] < 0 <= m["gap_gross"]
        return {**out, "word": NOT_SHOWN, "why": "About the list before costs, behind it after." if behind else "The gap is within what luck gives."}
    failed = [text for bad, text in (
        (any(h is None or h <= 0 for h in m["halves"]), "one half of the years does not show it"),
        (m["gap_raw"] <= 0, "it is gone when the doubtful price steps are left in"),
        (m["gap_harsh"] <= 0, "it is gone when companies with an unknown ending lose 30 %")) if bad]
    if failed:
        return {**out, "word": NOT_SHOWN, "why": f"Over the bar, but {' and '.join(failed)}."}
    return {**out, "word": HELD, "why": AFTER_HELD}
