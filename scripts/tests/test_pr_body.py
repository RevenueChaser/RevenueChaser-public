"""scripts/pr_body.py: how the three gates read a pull request's body (#3342)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from revenuechaser.scripts import design_check_gate, dfss_gate, live_check_gate, pr_body, shrinks_gate

_REPO = Path(__file__).resolve().parents[2]
WHY = "n/a - a comment only"


@pytest.mark.parametrize("line", [
    "Live check: {}", "- **Live check**: {}", "**Live check:** {}", "`Live check: {}`", "> Live check: {}", "### Live check: {}",
    "- [x] Live check: {}", "* [X] **live check:** {}\r"])
def test_a_line_counts_whatever_markup_is_around_it(line):
    body = f"Text.\n\n{line.format(WHY)}\nmore"
    assert pr_body.lines("Live check", body) == [WHY]


@pytest.mark.parametrize("body", [
    f"- [ ] Live check: {WHY}", f"<!-- Live check: {WHY} -->", f"<!-- the form:\nLive check: {WHY}\n--> text", f"No Live check: {WHY}",
    "Live check", "", None])
def test_an_open_box_a_comment_and_a_line_in_a_sentence_do_not(body):
    assert pr_body.lines("Live check", body) == []


def test_a_comment_mark_that_is_never_closed_hides_nothing():
    assert pr_body.lines("DFSS", f"Reads `<!--` too.\nDFSS: {WHY}") == [WHY]
    assert pr_body.lines("DFSS", f"<!-- a <!-- b -->\nDFSS: {WHY}\n<!-- c") == [WHY]


@pytest.mark.parametrize("value, why", [
    (WHY, "a comment only"), ("N/A: moves nothing", "moves nothing"), ("na – <1% of rows move, >99% stay", "<1% of rows move, >99% stay"),
    ("n/a", None), ("n/a -", None), ("n/a - <reason>.", None), ("n/a - TBD", None), ("n/a - todo.", None), ("n/a - n/a", None),
    ("n/a - ?", None), ("n/a - **TBD**", None), ("n/a - (TBD)", None), ("n/a - `<reason>`", None), ("n/a - …", None),
    ("n/a - (docs only)", "(docs only)"), ("not applicable", None), ("", None)])
def test_the_escape_needs_a_reason(value, why):
    assert pr_body.reason(value) == why


def test_every_gate_refuses_a_placeholder_reason():
    same = {"unchanged_since": lambda commit: True}
    assert design_check_gate.verdict(["a"], "Design check: n/a - TBD")["design"] == "fail"
    assert live_check_gate.verdict(["a"], "Live check: n/a - TBD", **same)["live"] == "fail"
    assert dfss_gate.verdict(["schema: a"], "DFSS: n/a - TBD")["dfss"] == "fail"


@pytest.mark.parametrize("body", ["\n" * 60_000, " " * 60_000 + "x", "DFSS:" + " " * 60_000 + "x", "<!--" * 15_000, "n/a -" * 12_000])
def test_a_long_body_is_read_at_once(body):
    """60,000 blank lines took 104 s: every line start tried all the blank lines after it."""
    at = time.perf_counter()
    for value in pr_body.lines("DFSS", body):
        pr_body.reason(value)
    assert time.perf_counter() - at < 5


@pytest.mark.parametrize("gate, line", [
    (design_check_gate, "Design check"), (live_check_gate, "Live check"), (dfss_gate, "DFSS"),
    (shrinks_gate, "Shrinks")])
def test_the_log_holds_no_command_of_the_body(gate, line, monkeypatch, capsys):
    """The runner takes ``##[...]`` anywhere in a printed line for a command."""
    key = {"Design check": "design", "Live check": "live", "DFSS": "dfss", "Shrinks": "shrinks"}[line]
    monkeypatch.setattr(gate, "from_checkout", lambda *a: {key: "pass", "note": "n/a - ##[add-mask]x"})
    for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    assert gate.main(["base"]) == 0
    said = capsys.readouterr().out
    assert "##[" not in said and json.loads(said)[key] == "pass"


@pytest.mark.parametrize("gate", ["design_check_gate", "live_check_gate", "dfss_gate", "shrinks_gate"])
def test_each_gate_runs_as_the_script_that_ci_starts(gate):
    done = subprocess.run([sys.executable, f"scripts/{gate}.py"], cwd=_REPO, capture_output=True, text=True)
    assert done.returncode == 2 and "BASE_REF" in done.stdout, done.stderr
    assert (_REPO / "scripts" / "pr_body.py").is_file()


@pytest.mark.parametrize("missing", ["DFSS", "LIVE", "DESIGN", "SHRINKS"])
def test_a_verdict_that_was_never_written_holds_a_pull_request(missing):
    """bash cannot start with a body over 128 KB in its environment, so the step writes nothing, not even that it crashed."""
    gate = (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8").split("\n  merge-gate:\n", 1)[1]
    assert "          EVENT: ${{ github.event_name }}\n" in gate
    script = "\n".join(line[10:] for line in gate.split("run: |\n", 1)[1].splitlines() if line.startswith(" " * 10))

    def run(**said) -> subprocess.CompletedProcess:
        env = {**os.environ, "PLAN": "success", "MODE": "FULL", "UNIT": "success", "E2E": "success", "WEB": "skipped", "ANDROID": "skipped",
               "EDGARTOOLS": "success", "DFSS": "skipped", "LIVE": "skipped", "DESIGN": "skipped", "SHRINKS": "skipped",
               "EVENT": "pull_request", **said}
        return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
    done = run(**{missing: ""})
    assert done.returncode == 1 and "A gate gave no verdict" in done.stdout
    assert run().returncode == 0 and run(**{missing: ""}, EVENT="workflow_dispatch").returncode == 0
