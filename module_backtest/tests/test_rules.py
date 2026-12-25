"""``module_backtest/rules.py``: only what the catalogue offers is a rule, and each condition says what its words say."""
from __future__ import annotations

import string

import numpy as np
import pytest

from revenuechaser.module_backtest import rules

GOOD = {"buy": [{"kind": "average", "side": "above", "days": 200}, {"kind": "rank", "days": 120, "side": "top", "percent": 10}], "hold": 20}


def test_two_rules_that_mean_the_same_have_one_key():
    other = {"hold": 20.0, "buy": GOOD["buy"][::-1]}
    assert rules.parse(GOOD).key == rules.parse(other).key
    assert rules.parse(GOOD).key != rules.parse({**GOOD, "hold": 60}).key
    assert rules.parse(rules.parse(GOOD).as_dict()) == rules.parse(GOOD)


def test_the_sentence():
    assert rules.sentence(rules.parse(GOOD)) == (
        "Buy when the close is above its 200-day average and the 120-day return is in the top 10 % of the list. "
        "Sell after 20 trading days.")


def test_every_condition_has_words_with_a_place_for_each_field():
    assert set(rules.WORDS) == set(rules.NAMES) == set(rules.CATALOGUE)
    for kind, fields in rules.CATALOGUE.items():
        assert {f for _, f, *_ in string.Formatter().parse(rules.WORDS[kind]) if f} == set(fields), kind


@pytest.mark.parametrize("raw", [
    None, [], {}, {"buy": [], "hold": 20}, {**GOOD, "hold": 21}, {**GOOD, "hold": True}, {**GOOD, "note": "x"},
    {"buy": GOOD["buy"] * 2, "hold": 20}, {"buy": [GOOD["buy"][0]] * 2, "hold": 20},
    {"buy": [{"kind": "average", "side": "above", "days": 201}], "hold": 20},
    {"buy": [{"kind": "average", "side": "above"}], "hold": 20},
    {"buy": [{"kind": "average", "side": "above", "days": "200; DROP"}], "hold": 20},
    {"buy": [{"kind": ["average"], "side": "above", "days": 200}], "hold": 20},
    {"buy": [{"kind": "volume", "times": True}], "hold": 20},
    {"buy": [{"kind": "high", "side": "at least", "percent": 0}], "hold": 20},
])
def test_anything_else_is_refused(raw):
    with pytest.raises(rules.RuleError):
        rules.parse(raw)


def _meets(kind, column, values, **fields):
    rule = rules.parse({"buy": [{"kind": kind, **fields}], "hold": 5})
    row = {column: np.array(values, dtype=np.float32)}
    assert rules.columns(rule) == {column}
    return rules.mask(rule, row, np.ones(len(values), dtype=bool)).tolist()


def test_each_condition_and_a_missing_value_meets_none():
    nan = float("nan")
    assert _meets("average", "over50", [0.1, -0.1, nan], side="above", days=50) == [True, False, False]
    assert _meets("average", "over50", [0.1, -0.1, nan], side="below", days=50) == [False, True, False]
    assert _meets("return", "r20", [0.2, 0.05, nan], side="at least", days=20, percent=10) == [True, False, False]
    assert _meets("return", "r20", [-0.2, 0.05, nan], side="at most", days=20, percent=-10) == [True, False, False]
    assert _meets("high", "high252", [0.0, -0.04, -0.4, nan], side="at most", percent=5) == [True, True, False, False]
    assert _meets("high", "high252", [0.0, -0.04, -0.4, nan], side="at least", percent=30) == [False, False, True, False]
    assert _meets("volume", "volx", [2.5, 1.0, nan], times=2) == [True, False, False]
    assert _meets("day", "r1", [0.06, -0.06, nan], side="up", percent=5) == [True, False, False]
    assert _meets("day", "r1", [0.06, -0.06, nan], side="down", percent=5) == [False, True, False]


def test_the_two_averages_are_compared_with_each_other():
    close, short, long = 100.0, np.array([95.0, 90.0]), np.array([90.0, 95.0])
    rule = rules.parse({"buy": [{"kind": "averages", "side": "above"}], "hold": 5})
    row = {"over50": close / short - 1, "over200": close / long - 1}
    assert rules.mask(rule, row, np.ones(2, dtype=bool)).tolist() == [True, False]


def test_a_rank_counts_only_the_list_of_the_day():
    x = np.arange(200, dtype=np.float32)
    listed = x < 100
    rule = rules.parse({"buy": [{"kind": "rank", "days": 5, "side": "top", "percent": 10}], "hold": 5})
    got = np.flatnonzero(rules.mask(rule, {"r5": x}, listed))
    assert got.tolist() == list(range(90, 100))
