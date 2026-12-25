"""The engine tried on rules that cannot be any good (#2325): companies drawn blind, before any rule of a person is run.

An engine without a tilt gives them no gap on average, and calls few of them special. By hand, once a price file or a
change of the engine: ``python -m revenuechaser.module_backtest.selfcheck --panel DIR``; it leaves ``selfcheck.json``
beside the prices, and the board runs no rule on a price file whose check is missing, of another engine, or failed.

A sound engine still fails about one time in twenty. Fixed before the first run: a fail gets one second draw of other
companies (``--draw 2``), and if that fails too, the engine is looked at and no third is drawn.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np

from . import engine, rules, verdict

#: 1,000 and not 200: a sound engine is at 6 to 7 %, and with 200 draws luck alone would put it over the 8 one time in six.
A_HOLD = 250
#: Few purchases a day and some. Not hundreds: with a long hold nearly every company would then be in a running round,
#: and the draw would fall on the new ones, which is no longer blind.
PER_DAY = (5, 20)
OVER, MOST_OVER = 1.96, 0.08
WITHIN = 2.0                      # standard errors of the mean gap
WITHIN_EACH = 3.0                 # the same for each number a day and each hold alone: more looks, so a wider limit
FILE = "selfcheck.json"


def judge(gaps: np.ndarray, ts: np.ndarray) -> dict:
    """``gaps`` a month before costs and their ``ts``, one a blind rule."""
    mean, se = float(gaps.mean()), float(gaps.std(ddof=1) / np.sqrt(len(gaps)))
    over = float((np.abs(ts) > OVER).mean())
    return {"rules": len(gaps), "over": over, "mean": mean, "se": se,
            "ok": bool(over <= MOST_OVER and abs(mean) <= WITHIN * se)}


def each_ok(gaps: np.ndarray) -> bool:
    """No tilt that shows only at one number of purchases a day, or at one hold; ``gaps`` has a row for each of them."""
    se = gaps.std(axis=1, ddof=1) / np.sqrt(gaps.shape[1])
    return bool((np.abs(gaps.mean(axis=1)) <= WITHIN_EACH * se).all())


def check(panel: engine.Panel, draw: int = 1, show=print) -> dict:
    gaps, ts = [], []
    free = lambda cap, early: np.zeros(len(cap))  # noqa: E731
    for hold in rules.HOLDS:
        began = time.time()
        books = engine.run(panel, [engine.random_picker(PER_DAY[i % len(PER_DAY)], (draw - 1) * 10 ** 6 + 1000 * hold + i) for i in range(A_HOLD)], hold, (), free)
        months = [engine.monthly(b, panel.days) for b in books]
        mean, se = verdict.newey_west(np.array([m["gross"][engine.MAIN] - m["list"][engine.MAIN] for m in months]))
        gaps.append(mean)
        ts.append(mean / se)
        show(f"hold {hold}: {json.dumps(judge(gaps[-1], ts[-1]))}, {time.time() - began:.0f} s")
    out = judge(np.concatenate(gaps), np.concatenate(ts))
    each = np.stack([np.concatenate([g[k::len(PER_DAY)] for g in gaps]) for k in range(len(PER_DAY))])
    out["ok"] = out["ok"] and each_ok(each) and each_ok(np.stack(gaps))
    return {"panel": panel.facts["panel"], "engine": engine.VERSION, "draw": draw, **out, "means": dict(zip(map(str, PER_DAY), each.mean(axis=1).tolist()))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="module_backtest.selfcheck")
    ap.add_argument("--panel", type=Path, required=True)
    ap.add_argument("--draw", type=int, default=1, choices=(1, 2))
    a = ap.parse_args(argv)
    out = check(engine.Panel(a.panel), a.draw)
    part = a.panel / f"{FILE}.part"
    part.write_text(json.dumps(out, indent=1), encoding="utf-8")
    os.replace(part, a.panel / FILE)
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
