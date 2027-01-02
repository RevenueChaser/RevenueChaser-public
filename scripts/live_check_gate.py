"""Does a pull request that changes a board's calculation say it was read on the live data?

Green CI proves the code path on invented rows, not the numbers a board shows: on 22 Dec 2026 PR #2620 and PR #2631 passed
CI and put wrong Short% values on the live 13F page (claude-coordinator
``vault-memory/inbox/claude-b/2026-12-22-proposals.md`` P1; avo 23 Dec 2026 00:03 Amsterdam, "A (önerim): Zorunlu olsun").

In scope: a non-test file that a board's numbers are computed in, or a rule file (YAML, JSON) of a board, is added, changed
or removed (``calculates``). Such a pull request passes when its body has one of these lines:

  Live check: <commit>, <N> names changed, <N> above the limit
        the commit the live read ran on. It is the head, or an older commit after which none of these files changed.
  Live check: n/a - <reason>
        the counted escape, for a change that moves no shown number.

A file that SEC figures are read with (``reads_sec``) has its own line, and ``n/a`` does not do: on 28 Dec 2026 a change to
one, passed with ``n/a``, doubled Calumet's quarters on the live site (#3279; avo, 28 Dec 2026 23:59 Amsterdam).

  Live check: <commit>, <N> companies counted, <N> changed, <N> lost, <N> marked
        printed by ``scripts/sec_count.py``. No SEC-reading file differs between the commit and the head, one that came in
        with a merge of main included, and main holds no change to one that the pull request has not taken in.

  Live check: take-back to <commit>
        for a pull request that puts every SEC-reading file, and every other file it changes but tests and notes, back exactly
        as ``main`` had it at that commit: a bad change goes out without the count, which stops while the store is half typed
        (avo, 29 Dec 2026 12:30 Amsterdam, "A"). Not seen: whether that state was a good one, and a file the bad change
        touched that stays as it is and is no SEC-reading one (``tables.py``, ``cik_history.py``). Put those back too.

A pull request that changes both kinds of file needs both lines.

One that changes either kind, or a file of ``rcdata/build/``, also says which check of the daily number check
(``app/number_check/checks.py``) would see its fault come back (#3026; avo, 26 Dec 2026 23:47 Amsterdam, "A (önerim): Her gece
kontrol"). Asked from pull request ``TRUTH_FROM`` on; the older ones were written before the rule.

  Truth: <key>
        a key of ``TRUTHS`` at the head. The repair of a wrong number that no check sees adds its check.
  Truth: n/a - <reason>
        no wrong number is repaired, or no second stored number can show the fault.

shortcut: it reads that the line is there and names the code, not that the read was done; and of the builders under
``rcdata/build/`` it covers only the SEC figures' own, up to what the count can see. ``rcdata/build/base.py`` and
``core/config.py`` (``to_float``) can move the count and are not named, since most changes to them do not. It is read when CI
runs, not when main moves. Widen it if another file puts a wrong number live.

Usage:
  python scripts/live_check_gate.py BASE_REF      the checked-out pull request against its merge-base with BASE_REF. Body and
                                                  head commit come from the environment (PR_BODY, PR_HEAD, PR_NUMBER). Prints one JSON
                                                  line and, under GitHub Actions, writes the outputs ``live`` (pass |
                                                  fail | skipped) and ``live_note``. Always exits 0: job ``merge-gate``
                                                  reads the output.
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

# Shared calculations in core/ whose result a board shows.
CORE = {f"core/{name}.py" for name in (
    "chart_indicators", "earnings_dates", "fiscal_year", "fundamentals_layer", "gex", "gex_profile", "liquidity", "option_prints", "options",
    "ownership", "price_hygiene", "prices", "reaction_anchor", "risk_free", "screen_common", "trailing_year",
    "vol_metrics")}
# Board folders that compute no company number, and files of the other boards that only store, lay out or start things. Every
# other file of a board counts, so a new calculation file is in scope from its first day. ``report`` and ``render`` count: they
# compute too (``module_sec_13f/report.py`` "% Out"). So do ``run``, ``store`` and ``v2_split``: some of them calculate (the
# Earnings Radar's beat rate, SPX Gamma's gamma record), so only the ones read and found to move, pack or write numbers
# worked out elsewhere are left out, each by its path (#3072; avo, 27 Dec 2026).
NO_NUMBERS = {"module_testing", "module_settings", "module_news"}
NOT_A_CALCULATION = {"__init__", "__main__", "cli", "freeze", "graph_layout", "head", "importer", "layout",
                     "settings", "v2_layout"}
MOVES_ONLY = {f"module_{name}.py" for name in (
    "oipd/v2_split", "portfolio/store", "relatedness/store", "relatedness/v2_split", "spx_gamma/store",
    "swing_potential/v2_split", "watchlists/store", "welcome/v2_split")}

CHECKS = "app/number_check/checks.py"
TRUTH_FROM = 3600       # every pull request open on 2 Jan 2027 has a lower number

# What the SEC figures are read with: these, and every file of the folder but the ones left out by name, which read another
# source or come after what ``scripts/sec_count.py`` counts. A new file counts until it is named here.
SEC_PROVIDER, SEC_FOLDER = "core/providers/sec_edgar.py", "rcdata/build/fundamentals/"
NOT_COUNTED = {f"{SEC_FOLDER}{name}.py" for name in (
    "av_earnings", "av_estimates", "av_keys", "differences", "earnings", "estimates", "finnhub_earnings", "fsds",
    "nasdaq_earnings", "recommendation", "regions", "sec_releases", "segment_split", "tables", "transcripts", "uw_frozen", "wrds_fund",
    "yf_earnings", "yf_upgrades")}

# A board keeps thresholds in these too (``module_welcome/rules_v2.yaml``, ``module_financials/config/sector_defaults.json``).
RULES = (".yaml", ".yml", ".json")

READ = re.compile(r"^`?([0-9a-f]{7,40})`?\s*,\s*\d[\d,.]*\s+names? changed\s*,\s*\d[\d,.]*\s+above\b", re.I)
COUNT = re.compile(r"^`?([0-9a-f]{7,40})`?\s*,\s*[1-9][\d,.]*\s+companies counted\s*,\s*\d[\d,.]*\s+changed\s*,"
                   r"\s*\d[\d,.]*\s+lost\s*,\s*\d[\d,.]*\s+marked\b", re.I)
BACK = re.compile(r"^take-back to `?([0-9a-f]{7,40})\b", re.I)


def calculates(path: str) -> bool:
    """Whether a board's shown numbers are computed in this file, or with the rules in it."""
    parts = path.split("/")
    stem = parts[-1].removesuffix(".py")
    if "tests" in parts or stem.startswith(("test_", "conftest")):
        return False
    if path.endswith(RULES):
        return parts[0].startswith("module_") and parts[0] not in NO_NUMBERS and "fixtures" not in parts
    if not path.endswith(".py"):
        return False
    return path in CORE or (parts[0].startswith("module_") and parts[0] not in NO_NUMBERS
                            and stem not in NOT_A_CALCULATION and path not in MOVES_ONLY)


def reads_sec(path: str) -> bool:
    """Whether a company's SEC figures are read with this file, so that ``scripts/sec_count.py`` can show what it moves."""
    return path == SEC_PROVIDER or (path.startswith(SEC_FOLDER) and "/tests/" not in path and not path.endswith(".md")
                                    and path not in NOT_COUNTED)


def verdict(files: list[str], body: str, unchanged_since) -> dict:
    """``unchanged_since(commit)`` says whether the head still computes with the code of ``commit``."""
    if not files:
        return {"live": "skipped", "note": "no board calculation changed"}
    values = pr_body.lines("Live check", body)
    problem = "no 'Live check:' line in the PR body" if not values else "the 'Live check:' line is not in the form asked for"
    for value in values:
        if pr_body.reason(value):
            return {"live": "pass", "note": value}
        read = READ.match(value)
        if read and unchanged_since(read[1]):
            return {"live": "pass", "note": value}
        if read:
            problem = f"the live read ran on {read[1]}, and a calculation file differs between that commit and the head"
    return {"live": "fail", "note": (
        f"a board calculation changed ({', '.join(files)}): {problem}. Run the new code over the live data, then add "
        "'Live check: <commit>, <N> names changed, <N> above the limit', or 'Live check: n/a - <reason>'.")}


def sec_verdict(files: list[str], body: str, unchanged_since, goes_back_to, not_taken_in: list[str]) -> dict:
    """As ``verdict``, for the files SEC figures are read with: only a count of the companies passes, or an exact way
    back to a state of main (``goes_back_to(commit)``)."""
    if not files:
        return {"live": "skipped", "note": "no SEC-reading file changed"}
    problem = "no line with a count of the companies in the PR body ('n/a' does not do here)"
    if not_taken_in:
        return {"live": "fail", "note": (f"the base holds a change to {', '.join(not_taken_in)} that this pull request, which changes "
                                         "SEC-reading files too, has not taken in. Merge the base in and count again.")}
    for value in pr_body.lines("Live check", body):
        count = COUNT.match(value)
        if count and unchanged_since(count[1]):
            return {"live": "pass", "note": value}
        if count:
            problem = f"the count ran on {count[1]}, and an SEC-reading file differs between that commit and the head"
        back = BACK.match(value)
        if back and goes_back_to(back[1]):
            return {"live": "pass", "note": value}
        if back:
            problem = f"{back[1]} was never main's own state, or a file of the head is not as it was there, or main changed one since"
    return {"live": "fail", "note": (
        f"a file that SEC figures are read with changed ({', '.join(files)}): {problem}. Run scripts/sec_count.py and add its last "
        "line, 'Live check: <commit>, <N> companies counted, <N> changed, <N> lost, <N> marked'; or 'Live check: take-back to <commit>' for an exact way back to an earlier main.")}


def truth_keys(checks: str) -> set[str]:
    """The keys of ``TRUTHS`` in the text of ``CHECKS``: job ``plan`` has nothing installed to import it with."""
    return set(re.findall(r'^    Truth\("(\w+)"', checks, re.M))


def truth_verdict(files: list[str], body: str, keys: set[str]) -> dict:
    if not files:
        return {"live": "skipped", "note": "no calculation and no store builder changed"}
    for value in pr_body.lines("Truth", body):
        if pr_body.reason(value) or set(re.split(r"[,\s]+", value)) <= keys:
            return {"live": "pass", "note": f"Truth: {value}"}
    return {"live": "fail", "note": (
        f"a calculation or a store builder changed ({', '.join(files[:3])}{' and more' if len(files) > 3 else ''}): the PR body needs "
        f"'Truth: <key>', the check in {CHECKS} that sees this fault ({', '.join(sorted(keys))}, or a new one), or 'Truth: n/a - <reason>'.")}


def _git(*args: str) -> subprocess.CompletedProcess:
    # A path is a name, not a pattern: a file called ":!core/x.py" would hide the changes of core/x.py.
    return subprocess.run(["git", "--literal-pathspecs", *args], capture_output=True, text=True)


def _changed(*between: str) -> list[str] | None:
    """The files that differ, None when git cannot tell. ``-z``: without it git writes ``é.py`` in quotes."""
    # --no-renames: a moved calculation file shows under its old and its new name.
    diff = _git("diff", "--name-only", "--no-renames", "-z", *between)
    return None if diff.returncode else [path for path in diff.stdout.split("\0") if path]


def from_checkout(base_ref: str, body: str, head: str, number: int = 0) -> dict:
    changed, meanwhile = _changed(f"{base_ref}...{head}"), _changed(f"{head}...{base_ref}")
    if changed is None or meanwhile is None:
        raise RuntimeError(f"git diff between {base_ref} and {head} failed")
    files = [path for path in changed if calculates(path)]

    def same_sec_code(commit: str) -> bool:
        since = _changed(commit, head)
        return since is not None and not any(map(reads_sec, since))

    def goes_back_to(commit: str) -> bool:
        # --first-parent: a commit inside a merged branch was never what main held.
        full = _git("rev-parse", "--verify", f"{commit}^{{commit}}").stdout.strip()
        mine = [path for path in changed if not path.endswith(".md") and "tests" not in path.split("/")]
        # A file of these that main changed meanwhile would be merged into something that never was main's.
        return (bool(full) and full in _git("rev-list", "--first-parent", base_ref).stdout.split() and same_sec_code(full)
                and not set(mine) & set(meanwhile)
                and _git("diff", "--quiet", full, head, "--", *mine).returncode == 0)
    # An unknown commit (a typo, a force-push) makes git exit 128, which is not "unchanged".
    board = verdict(files, body, lambda commit: _git("diff", "--quiet", commit, head, "--", *files).returncode == 0)
    sec = sec_verdict([path for path in changed if reads_sec(path)], body, same_sec_code, goes_back_to,
                      [path for path in meanwhile if reads_sec(path)])
    builds = [path for path in changed if calculates(path) or reads_sec(path)
              or path.startswith("rcdata/build/") and path.endswith(".py") and "tests" not in path.split("/")]
    truth = truth_verdict(builds if number >= TRUTH_FROM else [], body, truth_keys(_git("show", f"{head}:{CHECKS}").stdout))
    asked = [result for result in (board, sec, truth) if result["live"] != "skipped"]
    if not asked:
        return board
    return {"live": "fail" if any(result["live"] == "fail" for result in asked) else "pass",
            "note": " | ".join(result["note"] for result in asked)}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        result = from_checkout(argv[0], os.environ.get("PR_BODY", ""), os.environ.get("PR_HEAD") or "HEAD",
                               int(os.environ.get("PR_NUMBER") or 0))
    except Exception as error:  # the gate must never hide the test results of the same run
        result = {"live": "fail", "note": f"live_check_gate.py could not read the diff: {error}"}
    pr_body.say(json.dumps(result))
    note = " ".join(result["note"].split())
    for name, text in (("GITHUB_OUTPUT", f"live={result['live']}\nlive_note={note}\n"),
                       ("GITHUB_STEP_SUMMARY", f"\n**Live check: {result['live']}** - {note}\n")):
        if os.environ.get(name):
            with open(os.environ[name], "a", encoding="utf-8") as handle:
                handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
