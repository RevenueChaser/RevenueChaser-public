"""A source asked one name at a time asks a part of its names each run, and says when a name fell out of the round.

On 28 Dec 2026 ``yfinance/estimates`` asked 3,864 names in one pass (33 minutes, beside Yahoo's float, since ended),
and the 07:45 slot of the market file went by (#3182). Each run now asks its ``share``, the longest waiting names
first, so every name has its turn in one round. A name that waited longer than ``LATE_DAYS`` missed a whole round:
``report`` counts those in one open ``build_issues`` row and in the run's note, so none is left behind unseen.

Outside ``rcdata/build`` for the reason ``retried_issues`` is: a change here restates no table.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Set
from datetime import date

from . import ops

ISSUE = "names_waiting"
#: Two weeks: twice the longest round (the estimates' week), so a holiday or one stopped run does not ring.
LATE_DAYS = 14


def share(names: int, runs: int, asked: int = 0) -> int:
    """How many names this run asks so that ``names`` are asked in ``runs`` runs; ``asked`` were asked today."""
    return max(0, math.ceil(names / runs) - asked)


def report(ctx, dataset: str, as_of: date, last: Mapping[str, date | None], asked: Set[str]) -> int:
    """Note and record the names that had waited over ``LATE_DAYS`` when this run began, and the never asked ones this
    run leaves too (``asked`` holds its names); the row closes at the first run that finds none."""
    late = sorted(n for n, day in last.items()
                  if (n not in asked if day is None else (as_of - day).days > LATE_DAYS))
    found = []
    if late:                    # an open row keeps its first text; the run's note has today's count
        text = f"{len(late)} names waited over {LATE_DAYS} days or were never asked (first {', '.join(late[:5])})"
        ctx.notes.append(text)
        found = [(ISSUE, "round", text)]
    ops.sync_issues(dataset, [ISSUE], found, run_id=ctx.run_id)
    return len(late)
