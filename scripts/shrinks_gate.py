"""Does a pull request that changes a store build say which tables it makes smaller?

The swap refuses a table that lost over 1 % of its rows (``rcdata/serving.py``, ``MAX_SHRINK``). On 1 January 2027 it refused the
ownership build for a drop #3166 meant and had named in its text only: 55,619 to 42,531 rows of ``fund_debt_holding``. The store
stood on old data for eight hours and avo was asked at night (#3510; avo 1 Jan 2027 23:45 Amsterdam, "Kabul etsin").

In scope: a file under ``rcdata/build/`` is added, changed or removed (``builds``). Such a pull request passes when its body has one
of these, the first once for each table:

  Shrinks: <table> <before> -> <after>
        and ``PLANNED_SHRINKS`` in ``rcdata/serving_versions.py`` has the entry that lets this drop through: the table, the store's
        serving version of today, a range that holds <after> and not <before>, and the number of this pull request (an older one's
        entry may be used up). That the table is the store's own is a unit test's (``test_serving.py``). A drop the swap lets go by
        itself needs none: up to 1 %, or a table of ``SHRINKS_BY_CHOICE``, unless it empties.
  Shrinks: none - <how it was counted>

shortcut: it reads that the line is there, not that the count is right. A wrong ``none`` is still stopped by the swap.

Usage:
  python scripts/shrinks_gate.py BASE_REF    the checked-out pull request against its merge-base with BASE_REF. The body comes from
                                             PR_BODY, its number from PR_NUMBER. Prints one JSON line and, under GitHub Actions, writes the outputs ``shrinks``
                                             (pass | fail | skipped) and ``shrinks_note``. Always exits 0: job ``merge-gate``
                                             reads the output.
"""
from __future__ import annotations

import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import pr_body
else:                   # run as a script: this folder is on the path
    import pr_body

VERSIONS = Path(__file__).resolve().parents[1] / "rcdata" / "serving_versions.py"
MAX_SHRINK = 0.01       # ``rcdata/serving.py``'s, which cannot be imported here
# One drop a line and nothing behind it but its percentage: a second table there would go unread.
DROP = re.compile(r"(\w+):?\s+(\d[\d,]*)(?:\s+rows)?\s*(?:->|→)\s*(\d[\d,]*)(?:\s+rows)?(?:\s*\([-−–]?[\d.,]+\s?%\))?\s*\.?")
TO_A_COUNT = re.compile(r"(?:->|→)\s*~?\d")


def builds(path: str) -> bool:
    """Whether this file decides what a store build writes."""
    return path.startswith("rcdata/build/") and not path.endswith(".md")


def in_code() -> dict:
    """The names of ``serving_versions.py``, run by itself: job ``plan`` has none of the packages installed."""
    return runpy.run_path(str(VERSIONS))


def problem(value: str, code: dict, pr: int) -> str | None:
    """What is wrong with one ``Shrinks:`` value of pull request ``pr``; None when it holds."""
    value = re.sub(r"[`*]", "", value).strip()
    if value[:4].lower() == "none":
        if TO_A_COUNT.search(value):
            return "an arrow to a count stands behind 'none'; a drop has a line of its own"
        return None if pr_body.reason("n/a" + value[4:]) else "'none' does not say how it was counted"
    drop = DROP.fullmatch(value)
    if not drop:
        return "the 'Shrinks:' line is not in the form asked for, one table and nothing behind its counts"
    table, before, after = drop[1], *(int(n.replace(",", "")) for n in drop.groups()[1:])
    if after >= before:
        return f"{table} does not get smaller from {before} to {after}"
    if not after and table not in code["EMPTIES_BY_CHOICE"]:
        return f"{table} empties, which the swap refuses"
    if table in code["SHRINKS_BY_CHOICE"] or after >= before * (1 - MAX_SHRINK):
        return None
    for kind, name, version, low, high, by in code["PLANNED_SHRINKS"]:
        if (name, version, by) == (table, code["SERVING_SCHEMA_VERSION"][kind], pr) and low <= after <= high < before:
            return None
    return (f"{table} has no entry in PLANNED_SHRINKS (rcdata/serving_versions.py) of today's serving version and pull request "
            f"{pr} whose range holds {after} and not {before}")


def verdict(files: list[str], body: str, code: dict, pr: int) -> dict:
    if not files:
        return {"shrinks": "skipped", "note": "no store build changed"}
    values = pr_body.lines("Shrinks", body)
    problems = [p for p in (problem(value, code, pr) for value in values) if p] if values else ["no 'Shrinks:' line in the PR body"]
    if not problems:
        return {"shrinks": "pass", "note": "; ".join(values)}
    named = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    return {"shrinks": "fail", "note": (
        f"a store build changed ({named}): {'; '.join(problems)}. Count the tables with the old and the new code, then add "
        "'Shrinks: <table> <before> -> <after>' for each one that gets smaller, or 'Shrinks: none - <how it was counted>'.")}


def from_checkout(base_ref: str, body: str, pr: int) -> dict:
    # --no-renames: a moved file shows under its old and its new name. quotePath: without it git writes é.py in quotes.
    diff = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", f"{base_ref}...HEAD"],
                          capture_output=True, text=True, check=True)
    return verdict([path for path in diff.stdout.splitlines() if builds(path)], body, in_code(), pr)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        result = from_checkout(argv[0], os.environ.get("PR_BODY", ""), int(os.environ.get("PR_NUMBER") or 0))
    except Exception as error:  # the gate must never hide the test results of the same run
        result = {"shrinks": "fail", "note": f"shrinks_gate.py could not read the diff: {error}"}
    pr_body.say(json.dumps(result))
    note = " ".join(result["note"].split())
    for name, text in (("GITHUB_OUTPUT", f"shrinks={result['shrinks']}\nshrinks_note={note}\n"),
                       ("GITHUB_STEP_SUMMARY", f"\n**Shrinks: {result['shrinks']}** - {note}\n")):
        if os.environ.get(name):
            with open(os.environ[name], "a", encoding="utf-8") as handle:
                handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
