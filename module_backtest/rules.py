"""What a rule may be (#2325): one to three conditions and a number of days, all picked from short lists. A rule is data,
never code; two rules that mean the same have the same JSON and the same key."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np

from .panel import AVERAGES, RETURNS

HOLDS = (5, 20, 60, 120)
MOST_CONDITIONS = 3

#: kind -> its fields and their choices, in the order the screen shows them.
CATALOGUE: dict[str, dict[str, tuple]] = {
    "average": {"side": ("above", "below"), "days": AVERAGES},
    "averages": {"side": ("above", "below")},
    "return": {"days": RETURNS, "side": ("at least", "at most"), "percent": (-50, -30, -20, -10, 0, 10, 20, 30, 50, 100)},
    "rank": {"days": RETURNS, "side": ("top", "bottom"), "percent": (10, 20)},
    "high": {"side": ("at most", "at least"), "percent": (0, 5, 10, 20, 30, 50)},
    "volume": {"times": (1.5, 2, 3)},
    "day": {"side": ("up", "down"), "percent": (3, 5, 10)},
}

#: Each condition in words. The screen puts its pickers where the fields stand, so the pickers are the sentence.
WORDS = {
    "average": "the close is {side} its {days}-day average",
    "averages": "the 50-day average is {side} the 200-day average",
    "return": "the {days}-day return is {side} {percent} %",
    "rank": "the {days}-day return is in the {side} {percent} % of the list",
    "high": "the close is {side} {percent} % below its 252-day high",
    "volume": "dollar volume is at least {times} times its 20-day average",
    "day": "the close is {side} {percent} % or more on the day",
}

#: A condition's name where one is picked.
NAMES = {
    "average": "Price and an average", "averages": "50-day and 200-day average", "return": "Return", "rank": "Return against the list",
    "high": "Distance from the high", "volume": "Volume", "day": "Move of the day",
}


class RuleError(ValueError):
    """The rule is not one the board offers."""


@dataclass(frozen=True)
class Rule:
    buy: tuple[tuple, ...]        # ((kind, field value, ...), ...) sorted
    hold: int

    def as_dict(self) -> dict:
        return {"buy": [{"kind": k, **dict(zip(CATALOGUE[k], values))} for k, *values in self.buy], "hold": self.hold}

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()[:12]


def parse(raw) -> Rule:
    """The rule in ``raw`` (the JSON of a press), or :class:`RuleError` with the reason in plain words."""
    if not isinstance(raw, dict) or set(raw) != {"buy", "hold"} or not isinstance(raw["buy"], list):
        raise RuleError("a rule has 'buy', a list of conditions, and 'hold', a number of days")
    if isinstance(raw["hold"], bool) or raw["hold"] not in HOLDS:
        raise RuleError(f"hold must be one of {', '.join(map(str, HOLDS))}")
    if not 1 <= len(raw["buy"]) <= MOST_CONDITIONS:
        raise RuleError(f"a rule has 1 to {MOST_CONDITIONS} conditions")
    out = set()
    for one in raw["buy"]:
        kind = one.get("kind") if isinstance(one, dict) else None
        fields = CATALOGUE.get(kind) if isinstance(kind, str) else None
        if fields is None or set(one) != {"kind", *fields}:
            raise RuleError("a condition the board does not offer")
        values = []
        for field, choices in fields.items():
            at = next((c for c in choices if type(one[field]) in (int, float, str) and c == one[field]), None)
            if at is None:
                raise RuleError(f"{kind}: {field} must be one of {', '.join(map(str, choices))}")
            values.append(at)
        if (kind, *values) == ("high", "at least", 0):
            raise RuleError("at least 0 % below the high is true every day")
        out.add((kind, *values))
    if len(out) != len(raw["buy"]):
        raise RuleError("the same condition stands twice")
    return Rule(tuple(sorted(out, key=str)), int(raw["hold"]))


def _words(kind, *values) -> str:
    return WORDS[kind].format(**dict(zip(CATALOGUE[kind], values)))


def sentence(rule: Rule) -> str:
    return f"Buy when {' and '.join(_words(*c) for c in rule.buy)}. Sell after {rule.hold} trading days."


def columns(rule: Rule) -> set[str]:
    """The panel's columns this rule reads."""
    of = {"average": lambda v: {f"over{v[1]}"}, "averages": lambda v: {"over50", "over200"}, "return": lambda v: {f"r{v[0]}"},
          "rank": lambda v: {f"r{v[0]}"}, "high": lambda v: {"high252"}, "volume": lambda v: {"volx"}, "day": lambda v: {"r1"}}
    return set().union(*(of[kind](values) for kind, *values in rule.buy))


def _rank_mask(x: np.ndarray, listed: np.ndarray, side: str, percent: int) -> np.ndarray:
    """The ``percent`` of the day's list with the highest (lowest) value; companies without a value are not counted."""
    have = listed & np.isfinite(x)
    out = np.zeros(len(x), dtype=bool)
    if have.sum() < 100 / percent:
        return out
    edge = np.quantile(x[have], 1 - percent / 100 if side == "top" else percent / 100)
    out[have] = x[have] >= edge if side == "top" else x[have] <= edge
    return out


def mask(rule: Rule, row: dict[str, np.ndarray], listed: np.ndarray) -> np.ndarray:
    """Which companies meet the rule at one day's close. ``row`` holds that day's columns; a missing value (too little
    history) meets nothing, because every comparison with NaN is false."""
    ok = listed.copy()
    with np.errstate(invalid="ignore"):
        for kind, *v in rule.buy:
            if kind == "average":
                x = row[f"over{v[1]}"]
                ok &= x > 0 if v[0] == "above" else x < 0
            elif kind == "averages":          # over_n = close / average_n - 1, so the higher average has the lower value
                ok &= row["over200"] > row["over50"] if v[0] == "above" else row["over200"] < row["over50"]
            elif kind == "return":
                x = row[f"r{v[0]}"]
                ok &= x >= v[2] / 100 if v[1] == "at least" else x <= v[2] / 100
            elif kind == "rank":
                ok &= _rank_mask(row[f"r{v[0]}"], listed, v[1], v[2])
            elif kind == "high":
                ok &= row["high252"] >= -v[1] / 100 if v[0] == "at most" else row["high252"] <= -v[1] / 100
            elif kind == "volume":
                ok &= row["volx"] >= v[0]
            else:
                ok &= row["r1"] >= v[1] / 100 if v[0] == "up" else row["r1"] <= -v[1] / 100
    return ok
