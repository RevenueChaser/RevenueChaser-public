"""Invented runs for the Backtest board's answers (#2325): no real price, month or company stands behind a number here.
``python -m revenuechaser.module_backtest.tests.v2_rows`` writes the web's sample."""
from __future__ import annotations

import json
import random
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import numpy as np

from revenuechaser.module_backtest import engine, rules, run, store, v2, verdict

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "backtest" / "backtest.sample.json"
PANEL, OLD_PANEL = "0f1e2d3c4b5a", "a5b4c3d2e1f0"
NOW = 1956571200.0  # 1 Jan 2032
AVERAGE = {"kind": "average", "side": "above", "days": 200}
# (rule, gap a month before costs, costs a month, trades, tries by then, days after NOW, price file), newest first.
RUNS = (
    ({"buy": [AVERAGE, {"kind": "rank", "days": 120, "side": "top", "percent": 10}], "hold": 20}, .0075, .0021, 48210, 4, 3, PANEL),
    ({"buy": [{"kind": "return", "days": 5, "side": "at most", "percent": -20}], "hold": 5}, .0032, .0101, 31877, 3, 2, PANEL),
    ({"buy": [AVERAGE, {"kind": "volume", "times": 3}, {"kind": "day", "side": "up", "percent": 10}], "hold": 120},
     .001, .001, 212, 2, 1, PANEL),
    ({"buy": [{"kind": "high", "side": "at least", "percent": 50}], "hold": 60}, -.009, .004, 90344, 2, .5, PANEL),
    ({"buy": [{"kind": "averages", "side": "above"}], "hold": 60}, .0009, .0006, 70412, 1, 0, OLD_PANEL),
)


def months(gap: float, cost: float, seed: int, count: int = 228) -> dict:
    """Months of a list that moves by chance and a rule that beats it by ``gap`` before costs."""
    chance = random.Random(seed)
    other = np.array([chance.gauss(.008, .045) for _ in range(count)])
    noise = np.array([chance.gauss(0, .021) for _ in range(count)])
    gross = np.stack([other + noise - noise.mean() + gap] * 3)
    return {"month": [f"{1998 + i // 12}-{i % 12 + 1:02d}" for i in range(count)],
            "gross": gross, "net": gross - cost, "list": np.stack([other] * 3)}


def rows() -> list[dict]:
    """The stored rows, as ``store.newest`` gives them."""
    out = []
    for seed, (raw, gap, cost, trades, then, days, panel) in enumerate(RUNS):
        rule = rules.parse(raw)
        result = verdict.measure(months(gap, cost, seed), trades, min(trades, 3120))
        curve = result.pop("curve", None)
        result |= {"rounds": trades // 4, "small": trades // 5, "skipped": trades // 200, "left_out": 812, "ended": trades // 60,
                   "ended_unknown": trades // 900, "sentence": rules.sentence(rule)}
        out.append({"rule_key": rule.key, "rule": rule.as_dict(), "testable": result["testable"], "tries_then": then,
                    "panel": panel, "engine": engine.VERSION, "result": result, "curve": curve, "run_at": NOW + 86400 * days})
    return out


def sample() -> dict:
    """What the route answers for these rows: the board, a rule that held up and one with too few trades."""
    runs = rows()
    state = {"ready": True, "why": None, "checked": True, "panel": {"panel": PANEL},
             "check": {"rules": 1000, "over": .062, "mean": -.00004, "se": .00003, "ok": True}}
    with ExitStack() as swap:
        for where, name, fake in ((run, "state", lambda *_: state), (store, "newest", lambda *_: runs),
                                  (store, "tries", lambda *_: sum(r["testable"] for r in runs)),
                                  (store, "one", lambda key: next((r for r in runs if r["rule_key"] == key), None))):
            swap.enter_context(patch.object(where, name, fake))
        return {"board": v2.answer(), "held": v2.one(runs[0]["rule_key"]), "few": v2.one(runs[2]["rule_key"])}


if __name__ == "__main__":
    SAMPLE.write_text(json.dumps(sample(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
