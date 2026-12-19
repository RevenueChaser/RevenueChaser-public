"""``python -m revenuechaser.rcdata.build.sec_reads --plan [--reread [question ...]]``: how many companies each
registered question would ask now, as JSON. ``--reread`` alone is the word for every question, ``--reread debt.note``
for that one only. No call is made and nothing is written; run it before a paid run.

``--recheck <question> [--apply]`` re-runs a question's check over its stored answers offline and prints what changed;
``--apply`` writes the changed rows back (no call, no DuckDB write)."""
from __future__ import annotations

import json
import sys

from .. import DATASETS  # noqa: F401  (importing the builder registers the questions)
from . import reads

if __name__ == "__main__":
    args = sys.argv[1:]
    if "--recheck" in args:
        i = args.index("--recheck")
        if i + 1 >= len(args) or args[i + 1].startswith("--"):
            raise SystemExit(__doc__)
        print(json.dumps(reads.recheck(args[i + 1], "--apply" in args), indent=1, default=str))
    elif "--plan" in args:
        named = tuple(a for a in args[args.index("--reread") + 1:] if not a.startswith("--")) if "--reread" in args else ()
        print(json.dumps(reads.plan_counts(reread=named or "--reread" in args), indent=1))
    else:
        raise SystemExit(__doc__)
