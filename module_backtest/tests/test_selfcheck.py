"""``module_backtest/selfcheck.py``: a tilt, or too many special results, fails it."""
from __future__ import annotations

import json

import numpy as np

from revenuechaser.module_backtest import engine, rules, selfcheck
from revenuechaser.module_backtest.tests.test_engine import DAYS, _panel


def test_a_tilt_or_too_many_special_results_fails():
    rng = np.random.default_rng(1)
    gaps, ts = rng.normal(0, 0.001, 1000), rng.normal(0, 1, 1000)
    gaps -= gaps.mean()
    assert selfcheck.judge(gaps, ts)["ok"]
    assert not selfcheck.judge(gaps + 0.0002, ts)["ok"]
    assert not selfcheck.judge(gaps, ts * 1.3)["ok"]


def test_a_tilt_at_one_number_of_purchases_a_day_fails():
    gaps = np.random.default_rng(4).normal(0, 0.001, (2, 500))
    gaps -= gaps.mean(axis=1, keepdims=True)
    assert selfcheck.each_ok(gaps)
    assert not selfcheck.each_ok(gaps + np.array([[0.0002], [0.0]]))


def test_the_check_leaves_its_result_beside_the_prices(tmp_path, monkeypatch):
    rng = np.random.default_rng(2)
    _panel(tmp_path, np.exp(np.cumsum(rng.normal(0, 0.02, (len(DAYS), 60)), axis=0)))
    monkeypatch.setattr(selfcheck, "A_HOLD", 4)
    monkeypatch.setattr(selfcheck, "PER_DAY", (12, 20))
    code = selfcheck.main(["--panel", str(tmp_path)])
    said = json.loads((tmp_path / selfcheck.FILE).read_text())
    assert (said["panel"], said["engine"], said["rules"]) == ("test", engine.VERSION, 4 * len(rules.HOLDS))
    assert set(said["means"]) == {"12", "20"}
    assert code == (0 if said["ok"] else 1)
    assert not list(tmp_path.glob("*.part"))
    selfcheck.main(["--panel", str(tmp_path), "--draw", "2"])
    again = json.loads((tmp_path / selfcheck.FILE).read_text())
    assert (said["draw"], again["draw"]) == (1, 2) and said["mean"] != again["mean"]
