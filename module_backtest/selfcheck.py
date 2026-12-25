"""The engine tried on rules that cannot be any good (#2325): companies drawn blind, before any rule of a person is run.

An engine without a tilt gives them no gap on average, and calls few of them special. By hand, once a price file or a
change of the engine: ``python -m revenuechaser.module_backtest.selfcheck --panel DIR``; it leaves ``selfcheck.json``
beside the prices, and the board runs no rule on a price file whose check is missing, of another engine, or failed.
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
PER_DAY = 20
OVER, MOST_OVER = 1.96, 0.08
WITHIN = 2.0                      # standard errors of the mean gap
FILE = "selfcheck.json"


def judge(gaps: np.ndarray, ts: np.ndarray) -> dict:
    """``gaps`` a month before costs and their ``ts``, one a blind rule."""
    mean, se = float(gaps.mean()), float(gaps.std(ddof=1) / np.sqrt(len(gaps)))
    over = float((np.abs(ts) > OVER).mean())
    return {"rules": len(gaps), "over": over, "mean": mean, "se": se,
            "ok": bool(over <= MOST_OVER and abs(mean) <= WITHIN * se)}


def check(panel: engine.Panel, show=print) -> dict:
    gaps, ts = [], []
    free = lambda cap, early: np.zeros(len(cap))  # noqa: E731
    for hold in rules.HOLDS:
        began = time.time()
        books = engine.run(panel, [engine.random_picker(PER_DAY, 1000 * hold + i) for i in range(A_HOLD)], hold, (), free)
        months = [engine.monthly(b, panel.days) for b in books]
        mean, se = verdict.newey_west(np.array([m["gross"][engine.MAIN] - m["list"][engine.MAIN] for m in months]))
        gaps.append(mean)
        ts.append(mean / se)
        show(f"hold {hold}: {json.dumps(judge(gaps[-1], ts[-1]))}, {time.time() - began:.0f} s")
    return {"panel": panel.facts["panel"], "engine": engine.VERSION, **judge(np.concatenate(gaps), np.concatenate(ts))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="module_backtest.selfcheck")
    ap.add_argument("--panel", type=Path, required=True)
    a = ap.parse_args(argv)
    out = check(engine.Panel(a.panel))
    part = a.panel / f"{FILE}.part"
    part.write_text(json.dumps(out, indent=1), encoding="utf-8")
    os.replace(part, a.panel / FILE)
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
