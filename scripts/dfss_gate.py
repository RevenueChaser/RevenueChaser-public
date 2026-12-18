"""Does a pull request that starts a new design carry its DFSS acceptance table?

A new design is read from the diff, never from a title or a label (claude-coordinator
``repos/claude-coordinator/plans/2026-12-08_0045_method-compliance-8d-dfss-triz-plan.md``, step 1; avo 8 Dec 2026
01:41 Amsterdam, "hepsi A"). A pull request is **in scope** when its diff shows one of these facts:

  schema    the value of a ``*SCHEMA_VERSION*`` name differs between base and head in a non-test Python file
            (a string, an int, a one-line dict, or a ``NAME["key"] = n`` line; a new key counts);
  dataset   a non-test Python file is added under ``rcdata/build/`` and defines a dataset: a top-level ``DATASET``,
            ``NAME``, ``SOURCE`` or ``PROVIDER`` assignment, or a ``register(...)`` call (a helper file does not);
  provider  a non-test Python file is added under ``core/providers/`` or ``rcdata/build/sources/``;
  board     ``v2/schemas/module_<board>.schema.json`` is added, or a file is added in a top-level ``module_*``
            folder the base does not have.

An in-scope pull request passes when its body has one of:

  - an acceptance table: a Markdown table whose header names criterion, today, target and measured (any case,
    any order), with at least one data row and no Target or How-measured cell that is only a placeholder
    (TBD, TODO, n/a, -, ?, empty). Today may say n/a: a new thing has no value yet;
  - a line ``DFSS: <path to the plan>.md`` (the plan holds the table; the merge guard reads it at merge time);
  - a line ``DFSS: n/a - <reason>`` (the counted escape; it is listed to avo each night).

Usage:
  python scripts/dfss_gate.py BASE_REF            the checked-out head against the merge-base with BASE_REF; the body
                                                  is read from the environment variable PR_BODY. Prints one JSON
                                                  line and, under GitHub Actions, writes the outputs ``dfss``
                                                  (pass | fail | skipped) and ``dfss_note``. Always exits 0: the
                                                  ``merge-gate`` job reads the output.
  python scripts/dfss_gate.py --replay SINCE [--repo OWNER/NAME]
                                                  every pull request merged on or after SINCE (YYYY-MM-DD), read
                                                  with ``gh api``; one tab-separated line each. A measurement,
                                                  not a test.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

VERSION_LINE = re.compile(r"^([A-Z_]*SCHEMA_VERSION[A-Z_]*(?:\[[^\]]+\])?)\s*(?::[^=]+)?=\s*(.+?)\s*(?:#.*)?$")
PLACEHOLDER = re.compile(r"^(tbd|todo|n/?a|-+|\?+|)[.:;!]*$", re.I)  # "TBD." is still a placeholder
HEADER_WORDS = ("criterion", "today", "target", "measured")
DFSS_LINE = re.compile(r"^\s*(?:[-*]\s*)?\**DFSS\**\s*:\s*(.+?)\s*$", re.I | re.M)
NA = re.compile(r"^n/?a\s*[-:–—]\s*(\S.*)$", re.I)
RULE_ROW = re.compile(r"^\|?[\s|:-]+\|?$")
DATASET_MARK = re.compile(r"^(?:DATASET|NAME|SOURCE|PROVIDER)\s*(?::[^=]+)?=|^\s*register\(", re.M)


def defines_dataset(text: str | None) -> bool:
    """Whether a file under rcdata/build/ is a dataset of its own, not a helper other datasets import."""
    return bool(DATASET_MARK.search(text or ""))


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return "tests" in parts or "module_testing" in parts or parts[-1].startswith(("test_", "conftest"))


def versions(text: str | None) -> dict[str, str]:
    """The ``*SCHEMA_VERSION*`` names a file defines at the top level and the value each ends with."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        found = VERSION_LINE.match(line)
        if found:
            out[found.group(1).replace("'", '"')] = found.group(2)
    return out


def version_changes(before: str | None, after: str | None) -> list[str]:
    """Names whose value differs, or that are new, between two versions of one file. A removed name is not a bump."""
    old, new = versions(before), versions(after)
    return sorted(name for name, value in new.items() if old.get(name) != value)


def scope(added: list[str], base_top_dirs: set[str], changed_versions: dict[str, list[str]],
          datasets: set[str] | None = None) -> list[str]:
    """Why a diff is a new design: a list of ``kind: detail`` lines, empty when it is not one.

    ``added`` are the paths the diff adds (not renames), ``base_top_dirs`` the top-level folder names of the base,
    ``changed_versions`` maps a non-test Python path to the version names whose value changed in it, ``datasets``
    are the added paths under ``rcdata/build/`` whose text ``defines_dataset``.
    """
    datasets = datasets or set()
    why = []
    for path, names in sorted(changed_versions.items()):
        if names and not is_test_path(path):
            why.append(f"schema: {path} {', '.join(names)}")
    for path in sorted(added):
        if is_test_path(path):
            continue
        parts = path.split("/")
        python = path.endswith(".py") and parts[-1] != "__init__.py"
        if python and (path.startswith("core/providers/") or path.startswith("rcdata/build/sources/")):
            why.append(f"provider: {path}")
        elif python and path.startswith("rcdata/build/"):
            if path in datasets:
                why.append(f"dataset: {path}")
        elif re.fullmatch(r"v2/schemas/module_[a-z0-9_]+\.schema\.json", path):
            why.append(f"board: {path}")
        elif len(parts) > 1 and parts[0].startswith("module_") and parts[0] != "module_testing" \
                and parts[0] not in base_top_dirs:
            line = f"board: {parts[0]}/ (new folder)"
            if line not in why:
                why.append(line)
    return why


def _cells(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def table_problem(body: str) -> str | None:
    """None when the text holds a filled acceptance table; else what is wrong with it ('no table' when none)."""
    lines = (body or "").splitlines()
    worst = "no table"
    for at, line in enumerate(lines):
        low = line.lower()
        if "|" not in line or not all(word in low for word in HEADER_WORDS):
            continue
        rows = []
        for row in lines[at + 1:]:
            if "|" not in row:
                break
            if not RULE_ROW.match(row.strip()):
                rows.append(_cells(row))
        if not rows:
            worst = "the acceptance table has no data row"
            continue
        header = [cell.lower() for cell in _cells(line)]
        must = [at_ for at_, cell in enumerate(header) if "target" in cell or "measured" in cell]
        empty = [row for row in rows for at_ in must if at_ >= len(row) or PLACEHOLDER.match(row[at_].strip("*` "))]
        if empty:
            worst = "the acceptance table has a placeholder Target or How-measured cell (TBD, TODO, n/a, - or empty)"
            continue
        return None
    return worst


def body_state(body: str) -> tuple[str, str]:
    """('table' | 'plan' | 'n/a' | 'missing', detail) for a pull request body."""
    problem = table_problem(body)
    if problem is None:
        return "table", "acceptance table in the body"
    for found in DFSS_LINE.finditer(body or ""):
        value = found.group(1).strip().strip("`")
        escape = NA.match(value)
        if escape:
            return "n/a", escape.group(1).strip()
        path = value.split()[0].strip("`<>()") if value else ""
        if path.endswith(".md") and "/" in path:
            return "plan", path
    return "missing", problem


def verdict(why: list[str], body: str) -> dict:
    if not why:
        return {"dfss": "skipped", "scope": [], "table": "", "note": "not a new design (nothing in the diff says so)"}
    state, detail = body_state(body)
    if state == "missing":
        note = (f"new design ({'; '.join(why)}) with no DFSS acceptance table: {detail}. Add the table "
                "(Criterion | Today | Target | How it is measured) to the PR body, or a line 'DFSS: <plan path>.md', "
                "or 'DFSS: n/a - <reason>'. Edit the body, then push: a body edit alone starts no run.")
        return {"dfss": "fail", "scope": why, "table": state, "note": note}
    return {"dfss": "pass", "scope": why, "table": state, "note": f"new design ({'; '.join(why)}); {state}: {detail}"}


# ---- the checked-out pull request ------------------------------------------------------------------------------

def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def _show(rev: str, path: str) -> str | None:
    done = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


def from_checkout(base_ref: str, body: str) -> dict:
    base = _git("merge-base", base_ref, "HEAD").strip()
    added, changed, datasets = [], {}, set()
    for line in _git("diff", "--name-status", "-M", base, "HEAD").splitlines():
        status, *paths = line.split("\t")
        path = paths[-1]
        if status == "A":
            added.append(path)
            if path.startswith("rcdata/build/") and path.endswith(".py") and defines_dataset(_show("HEAD", path)):
                datasets.add(path)
        if status[0] in "AM" and path.endswith(".py") and not is_test_path(path):
            names = version_changes(_show(base, path), _show("HEAD", path))
            if names:
                changed[path] = names
    top = {line.split("/")[0] for line in _git("ls-tree", "-d", "--name-only", base).splitlines()}
    return verdict(scope(added, top, changed, datasets), body)


# ---- replay over merged pull requests (a measurement) ----------------------------------------------------------

def _gh(path: str):
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"gh api {path}: {done.stderr.strip()[:200]}")
    return json.loads(done.stdout)


def _raw(repo: str, path: str, ref: str) -> str | None:
    done = subprocess.run(["gh", "api", f"repos/{repo}/contents/{path}?ref={ref}",
                           "-H", "Accept: application/vnd.github.raw"], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


def replay(repo: str, since: str) -> int:
    page, pulls = 1, []
    while True:
        batch = _gh(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}")
        pulls += [p for p in batch if p.get("merged_at") and p["merged_at"][:10] >= since]
        if len(batch) < 100 or all((p.get("updated_at") or "")[:10] < since for p in batch):
            break
        page += 1
    counts: dict[str, int] = {}
    for pull in sorted(pulls, key=lambda p: p["number"]):
        number, base, head = pull["number"], pull["base"]["sha"], pull["head"]["sha"]
        files, at = [], 1
        while True:
            batch = _gh(f"repos/{repo}/pulls/{number}/files?per_page=100&page={at}")
            files += batch
            if len(batch) < 100:
                break
            at += 1
        added = [f["filename"] for f in files if f["status"] == "added"]
        changed = {}
        for f in files:
            path = f["filename"]
            if f["status"] in ("added", "modified") and path.endswith(".py") and not is_test_path(path) \
                    and "SCHEMA_VERSION" in (f.get("patch") or ""):
                names = version_changes(_raw(repo, path, base), _raw(repo, path, head))
                if names:
                    changed[path] = names
        datasets = {a for a in added if a.startswith("rcdata/build/") and a.endswith(".py")
                    and not is_test_path(a) and defines_dataset(_raw(repo, a, head))}
        new_dirs = {a.split("/")[0] for a in added if a.startswith("module_") and "/" in a}
        top = {d for d in new_dirs if _raw(repo, d, base) is not None}
        result = verdict(scope(added, top, changed, datasets), pull.get("body") or "")
        counts[result["dfss"]] = counts.get(result["dfss"], 0) + 1
        if result["dfss"] != "skipped":
            print("\t".join([str(number), result["dfss"], result["table"], "; ".join(result["scope"]),
                             pull["title"][:70]]))
    print(f"# {len(pulls)} merged since {since}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--replay":
        repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "RevenueChaser/RevenueChaser-public"
        return replay(repo, argv[1])
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        result = from_checkout(argv[0], os.environ.get("PR_BODY", ""))
    except Exception as error:  # the gate must never hide the test results of the same run
        result = {"dfss": "fail", "scope": [], "table": "", "note": f"dfss_gate.py could not read the diff: {error}"}
    print(json.dumps(result))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write(f"dfss={result['dfss']}\n")
            handle.write("dfss_note=" + result["note"].replace("\n", " ") + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"\n**DFSS: {result['dfss']}** - {result['note']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
