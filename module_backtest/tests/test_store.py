"""``module_backtest/store.py`` and ``v2.py``: tries are counted for good, and a word is worked out from today's count."""
from __future__ import annotations

import json

import numpy as np
import pytest

from revenuechaser.module_backtest import rules, run, store, v2, verdict
from revenuechaser.module_backtest.tests import v2_rows
from revenuechaser.module_backtest.tests.test_verdict import _months


def _rule(days=200, hold=20):
    return rules.parse({"buy": [{"kind": "average", "side": "above", "days": days}], "hold": hold})


def _out(gap=0.01, **more):
    out = verdict.measure(_months(gap=gap, cost=0.001), more.pop("trades", 5000), 900)
    return {**out, "rounds": 1200, "small": 600, "skipped": 7, "left_out": 3, "ended": 40, "ended_unknown": 2, "panel": "p1", "engine": 1,
            "seconds": 12.0, "peak_mb": 900, **more}


def test_the_same_rule_again_is_no_new_try(rawstore_tmp_db):
    assert store.tries() == 0 and store.newest() == [] and store.one("x") is None
    store.save(_rule(200), _out(), "a")
    store.save(_rule(50), _out(gap=0.0), "b")
    store.save(_rule(200), _out(engine=2), "c")
    assert store.tries() == 2
    assert [(r["run_id"], r["tries_then"]) for r in store.newest()] == [("c", 2), ("b", 2)]
    one = store.one(_rule(200).key)
    assert one["engine"] == 2 and rules.parse(one["rule"]) == _rule(200)
    assert len(one["curve"]["rule"]) == 228 and "curve" not in one["result"]


def test_a_rule_with_too_little_to_judge_is_no_try_and_shows_no_return(rawstore_tmp_db):
    store.save(_rule(), _out(trades=12), "a")
    assert store.tries() == 0
    shown = v2.one(_rule().key)
    assert (shown["word"], shown["gap"], shown["numbers"], shown["chart"]) == (verdict.NOT_TESTABLE, None, [], None)
    assert ["Purchases", "12", "1,200 more times kept for another round"] in shown["counts"]
    store.save(_rule(), _out(trades=1000), "b")
    assert ["Under 50 million dollars", "60 %", "of the purchases, by the company's value"] in v2.one(_rule().key)["counts"]


def test_a_rule_the_catalogue_no_longer_holds_keeps_its_result(rawstore_tmp_db, monkeypatch):
    store.save(_rule(200), _out(), "a")
    said = rules.sentence(_rule(200))
    monkeypatch.setitem(rules.CATALOGUE, "average", {"side": ("above", "below"), "days": (20, 50)})
    row, = v2.answer()["tries"]
    assert (row["rule"], row["sentence"], row["word"]) == (None, said, verdict.HELD)
    assert v2.one(row["key"])["sentence"] == said


def test_an_old_word_is_judged_again_when_more_rules_were_tried(rawstore_tmp_db, monkeypatch):
    noise = 0.0385                                       # t near 3.2: over the bar of one try, under that of fifty
    out = {**verdict.measure(_months(gap=0.009, noise=noise), 5000, 900), **{k: v for k, v in _out().items() if k in
           ("rounds", "small", "skipped", "left_out", "ended", "ended_unknown", "panel", "engine", "seconds", "peak_mb")}}
    out["t"] = out["t_gross"] = 3.2
    out["halves"] = [0.004, 0.005]
    store.save(_rule(), out, "a")
    row, = v2.answer()["tries"]
    assert (row["word"], row["was"]) == (verdict.HELD, None)
    monkeypatch.setattr(store, "tries", lambda: 50)
    row, = v2.answer()["tries"]
    assert (row["word"], row["was"]) == (verdict.NOT_SHOWN, "was “Held up in the practice years” at 1 try")


def test_the_result_says_its_numbers_the_bar_and_what_luck_gives(rawstore_tmp_db):
    store.save(_rule(), _out(), "a")
    shown = v2.one(_rule().key)
    assert shown["word"] == verdict.HELD and shown["why"] == verdict.AFTER_HELD
    assert shown["summary"].startswith("+0.90 % a month against the list after costs (")
    assert "the bar after 1 try is 3.0" in shown["summary"]
    told = {label: (value, note) for label, value, note in shown["numbers"]}
    assert told["Costs a month"] == ("0.10 %", "the gap is gone at 10.0 times these costs")
    assert told["Gap a month, before costs"][0] == "+1.00 %"
    assert len(shown["chart"]["months"]) == len(shown["chart"]["rule"]) == len(shown["chart"]["list"]) == 228


def test_the_screen_carries_the_catalogue_and_what_the_next_try_costs(rawstore_tmp_db, monkeypatch, tmp_path):
    monkeypatch.setattr(run.config, "BACKTEST_DIR", tmp_path)
    answer = v2.answer()
    assert {k["kind"]: [f["name"] for f in k["fields"]] for k in answer["kinds"]} == {k: list(f) for k, f in rules.CATALOGUE.items()}
    assert answer["next"] == "A new rule that shows a result will be try 1; its bar will be at least t 3.0."
    assert (answer["ready"], answer["why"], answer["check"]) == (False, "The price file is not built yet.", None)


@pytest.mark.parametrize("x,text", [(0.0123, "+1.23 %"), (-0.0123, "−1.23 %"), (0.000001, "0.00 %"), (-0.000001, "0.00 %"), (0.1, "+10.00 %")])
def test_a_percentage(x, text):
    assert v2._pct(np.float64(x)) == text


def _plain(value):
    """``value`` as JSON gives it, its numbers to nine places: the last digits of a sine or a root are the machine's."""
    return json.loads(json.dumps(value, ensure_ascii=False), parse_float=lambda text: round(float(text), 9))


def test_the_web_sample_is_what_the_route_answers():
    """Written by ``python -m revenuechaser.module_backtest.tests.v2_rows``."""
    assert _plain(json.loads(v2_rows.SAMPLE.read_text(encoding="utf-8"))) == _plain(v2_rows.sample())
