"""Does a pull request that changes a screen say it was read against the design skills?

The skills were there and nothing checked that they were used: v2's screens came out with 87 % of their text at 11 to 12.5 px
and nothing that leads (claude-coordinator ``repos/claude-coordinator/notes/2026-12-28_2119_ux-skills-research.md``; avo 28 Dec
2026 23:45 Amsterdam, "Zorunlu olsun, Earnings Radar'la başla").

In scope: a non-test file that draws a v2 screen, on the web (``.tsx``, ``.css``) or on the phone (``PHONE_SCREENS``), is
added, changed or removed (``draws``). Such a pull request passes when its body has one of these lines:

  Design check: impeccable + refactoring-ui + financial-ui, <N> found, <N> fixed
        the changed screen was read against the three skills before avo saw it. What was found and left stands in the body.
  Design check: n/a - <reason>
        the counted escape, for a change nobody can see on the screen.

shortcut: it reads that the line is there and names all three, not that the reading was good; and it leaves out v1's pages,
whose HTML stands in the same files as their numbers. Widen it if a v1 page is ever redesigned.

Usage:
  python scripts/design_check_gate.py BASE_REF    the checked-out pull request against its merge-base with BASE_REF. The body
                                                  comes from PR_BODY. Prints one JSON line and, under GitHub Actions, writes
                                                  the outputs ``design`` (pass | fail | skipped) and ``design_note``. Always
                                                  exits 0: job ``merge-gate`` reads the output.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

if __package__:
    from . import pr_body
else:                   # run as a script: this folder is on the path
    import pr_body

SKILLS = ("impeccable", "refactoring-ui", "financial-ui")
PHONE = "v2/android/app/src/main/java/com/revenuechaser/v2/"
PHONE_SCREENS = (f"{PHONE}ui/", f"{PHONE}MainActivity.kt", f"{PHONE}update/UpdateBanner.kt")

READ = re.compile(r",\s*\d+\s+found\s*,\s*\d+\s+fixed\b", re.I)


def draws(path: str) -> bool:
    """Whether this file decides how a v2 screen looks."""
    if path.startswith("v2/web/src/"):
        return path.endswith((".tsx", ".css")) and not path.endswith(".test.tsx")
    return path.startswith(PHONE_SCREENS) and path.endswith(".kt")


def verdict(files: list[str], body: str) -> dict:
    if not files:
        return {"design": "skipped", "note": "no screen changed"}
    values = pr_body.lines("Design check", body)
    for value in values:
        if pr_body.reason(value) or (READ.search(value) and all(skill in value.lower() for skill in SKILLS)):
            return {"design": "pass", "note": value}
    problem = "the 'Design check:' line is not in the form asked for" if values else "no 'Design check:' line in the PR body"
    named = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    return {"design": "fail", "note": (
        f"a screen changed ({named}): {problem}. Read the screen against the three skills, then add "
        f"'Design check: {' + '.join(SKILLS)}, <N> found, <N> fixed', or 'Design check: n/a - <reason>'.")}


def from_checkout(base_ref: str, body: str) -> dict:
    # --no-renames: a moved screen file shows under its old and its new name. quotePath: without it git writes é.css in quotes.
    diff = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", f"{base_ref}...HEAD"],
                          capture_output=True, text=True, check=True)
    return verdict([path for path in diff.stdout.splitlines() if draws(path)], body)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        result = from_checkout(argv[0], os.environ.get("PR_BODY", ""))
    except Exception as error:  # the gate must never hide the test results of the same run
        result = {"design": "fail", "note": f"design_check_gate.py could not read the diff: {error}"}
    pr_body.say(json.dumps(result))
    note = " ".join(result["note"].split())
    for name, text in (("GITHUB_OUTPUT", f"design={result['design']}\ndesign_note={note}\n"),
                       ("GITHUB_STEP_SUMMARY", f"\n**Design check: {result['design']}** - {note}\n")):
        if os.environ.get(name):
            with open(os.environ[name], "a", encoding="utf-8") as handle:
                handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
