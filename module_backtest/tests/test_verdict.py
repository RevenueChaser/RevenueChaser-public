"""``module_backtest/verdict.py``: useless rules rarely reach the good word, a real effect does, and each word's own case."""
from __future__ import annotations

import numpy as np
import pytest

from revenuechaser.module_backtest import verdict


@pytest.mark.parametrize("months", [120, 228])
@pytest.mark.parametrize("tries", [1, 50])
def test_a_family_of_useless_rules_seldom_passes(months, tries):
    rng = np.random.default_rng(months + tries)
    families, passed, need = 2000, 0, verdict.bar(tries, months)
    for _ in range(10):
        x = rng.standard_normal((families // 10 * tries, months))
        mean, se = verdict.newey_west(x)
        passed += int((mean / se >= need).reshape(-1, tries).any(axis=1).sum())
    assert passed / families <= 0.05


@pytest.mark.parametrize("months", [120, 228])
def test_a_planted_gap_is_found(months):
    rng = np.random.default_rng(months)
    need = verdict.bar(50, months)
    size = 1.5 * (need + verdict.POWER) / np.sqrt(months)
    mean, se = verdict.newey_west(rng.standard_normal((2000, months)) + size)
    assert (mean / se >= need).mean() >= 0.80


def test_the_bar_rises_with_the_tries_and_never_falls_under_three():
    bars = [verdict.bar(n, 228) for n in (1, 10, 50, 100, 500)]
    assert bars[0] == 3.0
    assert bars == sorted(bars)
    assert bars[2] == pytest.approx(3.46, abs=0.01) and bars[3] == pytest.approx(3.68, abs=0.01)


def test_the_best_of_many_by_luck_is_on_the_curve_of_the_bar():
    draws = np.random.default_rng(8).standard_t(30, (20000, 13)).max(axis=1)
    assert verdict.luck(13, 120) == pytest.approx(np.median(draws), abs=0.02)
    assert verdict.luck(13, 120) > verdict.luck(13, 2000)


def test_the_error_is_newey_west_by_hand():
    x = np.array([1.0, 2.0, 4.0, 3.0, 5.0, 4.0, 6.0, 9.0])
    e, n = x - x.mean(), len(x)
    var = sum((1 if k == 0 else 2 * (1 - k / 7)) * (e[k:] * e[:n - k]).sum() for k in range(7))
    mean, se = verdict.newey_west(x)
    assert (mean[0], se[0]) == pytest.approx((x.mean(), np.sqrt(var) / n))


def _months(gap, *, cost=0.0, n=228, noise=0.01, raw=None, harsh=None, seed=3):
    names = [f"{1998 + i // 12}-{i % 12 + 1:02d}" for i in range(n)]
    other = np.random.default_rng(seed).normal(0.008, 0.04, n)
    noise = np.random.default_rng(seed + 1).normal(0, noise, n)
    noise -= noise.mean()
    gross = np.stack([other + noise + g for g in (gap, gap if raw is None else raw, gap if harsh is None else harsh)])
    return {"month": names, "gross": gross, "net": gross - cost, "list": np.stack([other] * 3)}


def _word(tries=1, trades=5000, companies=900, **more):
    return verdict.word(verdict.measure(_months(**more), trades, companies), tries)


def test_the_words():
    assert _word(gap=0.01)["word"] == verdict.HELD
    assert _word(gap=0.01)["why"].startswith("Not proven.")
    assert _word(gap=0.0)["word"] == verdict.NOT_SHOWN
    assert _word(gap=-0.01)["word"] == verdict.WORSE
    only_costs = _word(gap=0.0001, cost=0.01)
    assert only_costs["word"] == verdict.NOT_SHOWN and "before costs" in only_costs["why"]


def test_a_pass_needs_both_versions_and_both_halves():
    assert "price steps" in _word(gap=0.01, raw=-0.001)["why"]
    assert "unknown ending" in _word(gap=0.01, harsh=-0.001)["why"]
    m = _months(gap=0.0)
    late = np.array([int(x[:4]) >= 2007 for x in m["month"]])
    shift = np.where(late, 0.02, -0.001)
    m["net"], m["gross"] = m["net"] + shift, m["gross"] + shift
    got = verdict.word(verdict.measure(m, 5000, 900), 1)
    assert got["word"] == verdict.NOT_SHOWN and "one half" in got["why"]


def test_the_word_can_change_when_more_rules_are_tried():
    m = verdict.measure(_months(gap=0.003), 5000, 900)
    assert 3.0 < m["t"]
    many = next(n for n in (10 ** k for k in range(1, 12)) if verdict.bar(n, 228) > m["t"])
    assert verdict.word(m, 1)["word"] == verdict.HELD
    assert verdict.word(m, many)["why"] == "The gap is within what luck gives."


@pytest.mark.parametrize("short", [{"n": 119}, {"trades": 299}, {"companies": 99}])
def test_too_little_to_judge_shows_no_return(short):
    m = verdict.measure(_months(gap=0.01, n=short.get("n", 228)), short.get("trades", 5000), short.get("companies", 900))
    assert set(m) == {"months", "trades", "companies", "testable"}
    assert verdict.word(m, 1)["word"] == verdict.NOT_TESTABLE


def test_the_largest_fall():
    assert verdict._worst_fall(np.array([1.1, 0.55, 0.9])) == pytest.approx(-0.5)
    assert verdict._worst_fall(np.array([0.8, 0.9])) == pytest.approx(-0.2)


def test_a_month_without_a_number_is_an_error_and_never_a_word():
    m = _months(gap=0.01)
    m["net"][0, 5] = np.nan
    with pytest.raises(ValueError, match="broken"):
        verdict.measure(m, 5000, 900)
    with pytest.raises(ValueError, match="broken"):
        verdict.measure(_months(gap=0.0, noise=0.0), 5000, 900)
