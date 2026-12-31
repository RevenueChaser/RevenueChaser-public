"""scripts/live_check_gate.py: a pull request that changes a board's calculation names its read on the live data."""
from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path

import pytest

from revenuechaser.scripts import live_check_gate as mod

_REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path, counts", [
    ("core/ownership.py", True),                        # PR 2620, PR 2631
    ("module_earnings_radar/store_reads.py", True),     # PR 2612
    ("module_earnings_radar/rules/rule5_positioning.py", True),
    ("module_welcome/brand_new.py", True),              # a new file counts until it is named as no calculation
    ("module_sec_13f/report.py", True),                 # its "% Out" is computed there
    ("module_earnings_radar/v2_split.py", True),        # the EPS beat rate and the revenue growth (#3072)
    ("module_spx_gamma/run.py", True),                  # the gamma record
    ("module_backtest/run.py", True),                   # puts the engine's numbers together
    ("module_backtest/store.py", True),                 # how many rules were tried before
    ("module_comovement/v2_split.py", True),            # a stored whole number back to a correlation
    ("module_sec_13f/v2_split.py", True),               # how many managers have no holdings
    ("module_sector_rotation/store.py", True),          # its backfill works the past snapshots out
    ("core/chart_indicators.py", True),
    ("module_brand_new/store.py", True),                # left out only by its own path, once it is read
    ("core/prices.py", True),
    ("core/fiscal_year.py", True),
    ("core/fundamentals_layer.py", True),
    ("core/earnings_dates.py", True),
    ("module_welcome/rules_v1.yaml", True),             # a threshold moves a shown number as code does
    ("module_financials/config/sector_defaults.json", True),
    ("module_value_chain/fixtures/labeled_80.json", False),
    ("module_welcome/tests/rules.yaml", False),
    ("module_settings/anything.json", False),
    ("fly.json", False),
    ("module_sec_13f/store.py", True),                  # which quarters of a renamed company count (#2998)
    ("module_watchlists/store.py", False),
    ("module_sec_13f/tests/test_enrich.py", False),
    ("module_testing/e2e/harness/seed.py", False),
    ("module_sec_13f/README.md", False),
    ("core/procs.py", False),
    ("rcdata/build/sec_forms/forms.py", False),
])
def test_which_files_compute_a_shown_number(path, counts):
    assert mod.calculates(path) is counts


def test_every_named_core_file_exists():
    assert [path for path in sorted(mod.CORE | mod.MOVES_ONLY) if not (_REPO / path).is_file()] == []


@pytest.mark.parametrize("path, counts", [
    ("core/providers/sec_edgar.py", True),
    ("rcdata/build/fundamentals/facts.py", True),       # PR 3102, PR 3129
    ("rcdata/build/fundamentals/co_filer.py", True),    # PR 2744
    ("rcdata/build/fundamentals/brand_new.py", True),   # a new file counts until it is named as not counted
    ("rcdata/build/fundamentals/yf_earnings.py", False),
    ("rcdata/build/fundamentals/tables.py", False),
    ("rcdata/build/fundamentals/README.md", False),
    ("rcdata/build/fundamentals/tests/test_facts.py", False),
    ("core/providers/yfinance.py", False),
])
def test_which_files_sec_figures_are_read_with(path, counts):
    assert mod.reads_sec(path) is counts


def test_no_file_left_out_of_the_count_is_imported_by_what_it_counts():
    assert [path for path in sorted(mod.NOT_COUNTED | {mod.SEC_PROVIDER}) if not (_REPO / path).is_file()] == []
    seen, todo = set(), ["companyfacts"]
    while todo:
        name = todo.pop()
        if name in seen or not (_REPO / mod.SEC_FOLDER / f"{name}.py").is_file():
            continue
        seen.add(name)
        for node in ast.walk(ast.parse((_REPO / mod.SEC_FOLDER / f"{name}.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                todo += [node.module] if node.module else [alias.name for alias in node.names]
    assert {"facts", "own_xbrl", "co_filer", "filings"} <= seen
    assert {f"{mod.SEC_FOLDER}{name}.py" for name in seen} & mod.NOT_COUNTED == set()


@pytest.fixture
def pr(tmp_path, monkeypatch):
    """A repository whose HEAD changes a calculation on top of ``base``; returns a runner for git."""
    monkeypatch.chdir(tmp_path)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)

    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(path, text):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", path)
        return git("rev-parse", "HEAD")
    git("init", "-q")
    commit("core/ownership.py", "x = 1\n")
    git("branch", "base")
    commit("core/ownership.py", "x = 2\n")
    return commit


def _live(body: str) -> dict:
    return mod.from_checkout("base", body, "HEAD")


def test_a_changed_calculation_without_the_line_fails_and_names_the_file(pr):
    result = _live("Fixes Short%.")
    assert result["live"] == "fail" and "core/ownership.py" in result["note"] and "no 'Live check:' line" in result["note"]


def test_a_read_on_the_head_passes_and_stays_good_after_a_docs_commit(pr):
    read = pr("core/ownership.py", "x = 3\n")
    body = f"Text.\n\nLive check: `{read}`, 1,021 names changed, 0 above the limit\n"
    assert _live(body)["live"] == "pass"
    pr("docs/a.md", "text\n")
    assert _live(body)["live"] == "pass"


def test_a_read_before_the_last_calculation_change_fails(pr):
    read = pr("core/ownership.py", "x = 3\n")
    pr("core/ownership.py", "x = 4\n")
    result = _live(f"Live check: {read}, 3 names changed, 0 above the limit")
    assert result["live"] == "fail" and read in result["note"]


def test_an_unknown_commit_fails(pr):
    assert _live(f"Live check: {'a' * 40}, 3 names changed, 0 above the limit")["live"] == "fail"


@pytest.mark.parametrize("body, live", [
    ("Live check: n/a - a comment only", "pass"),
    ("- **Live check**: n/a - a comment only", "pass"),
    ("**Live check:** n/a - a comment only", "pass"),
    ("Live check: n/a", "fail"),
    ("Live check: n/a - <reason>", "fail"),
    ("Live check: n/a -  <reason>.", "fail"),
    ("Live check: n/a - <1% of rows move", "pass"),
    ("Live check: n/a - <1% of rows move, >99% stay", "pass"),
    ("Live check: done", "fail"),
    ("", "fail"),
])
def test_the_escape_needs_a_reason(pr, body, live):
    assert _live(body)["live"] == live


FACTS = "rcdata/build/fundamentals/facts.py"


def _count(commit: str) -> str:
    return (f"Live check: {commit}, 5356 companies counted, 1,352 changed, 23 lost, 151 marked "
            "(against 834e7828e, equal to the live store at 5189 of them)")


@pytest.fixture
def sec_pr(pr):
    """As ``pr``, but HEAD changes only a file that SEC figures are read with."""
    pr("rcdata/build/fundamentals/own_xbrl.py", "o = 1\n")
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    pr(FACTS, "f = 1\n")
    return pr


@pytest.mark.parametrize("body", [
    "", "Live check: n/a - adds missing values only", "Live check: HEAD, 3 names changed, 0 above the limit",
    "Live check: HEAD, 5356 companies counted",
    "Live check: HEAD, 0 companies counted, 0 changed, 0 lost, 0 marked"])
def test_only_a_count_passes_for_an_sec_reading_file(sec_pr, body):
    head = sec_pr("docs/a.md", "text\n")
    result = _live(body.replace("HEAD", head))
    assert result["live"] == "fail" and FACTS in result["note"] and "scripts/sec_count.py" in result["note"]


def test_a_count_stays_good_until_any_sec_reading_file_changes(sec_pr):
    count = _count(sec_pr(FACTS, "f = 2\n"))
    sec_pr("docs/a.md", "text\n")
    assert _live(count)["live"] == "pass"
    assert _live(f"> {count}")["live"] == "pass" and _live(f"<!-- {count} -->")["live"] == "fail"      # read as the others are
    # Main changes another one and the pull request takes it in: its own diff is still facts.py, as it was counted.
    sec_pr("rcdata/build/fundamentals/own_xbrl.py", "o = 2\n")
    sec_pr(FACTS, "f = 1\n")
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    sec_pr(FACTS, "f = 2\n")
    result = _live(count)
    assert result["live"] == "fail" and "own_xbrl.py" not in result["note"] and "the count ran on" in result["note"]


def test_a_count_fails_until_the_change_main_got_meanwhile_is_taken_in(sec_pr):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)
    count = _count(sec_pr(FACTS, "f = 2\n"))
    git("checkout", "-qb", "work")
    git("checkout", "-q", "base")
    sec_pr("rcdata/build/fundamentals/own_xbrl.py", "o = 2\n")
    git("checkout", "-q", "work")
    result = _live(count)
    assert result["live"] == "fail" and "own_xbrl.py" in result["note"] and "Merge the base in" in result["note"]
    git("merge", "-q", "--no-edit", "base")
    assert "the count ran on" in _live(count)["note"]
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    assert _live(f"{count}\n{_count(head)}")["live"] == "pass"         # the older line may stay


def test_a_count_on_an_unknown_commit_fails(sec_pr):
    assert _live(_count("a" * 40))["live"] == "fail"


def test_an_exact_way_back_to_an_earlier_main_needs_no_count(sec_pr):
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                              capture_output=True, text=True).stdout.strip()
    good = git("rev-parse", "base")
    inside = git("rev-parse", "HEAD")                   # f = 1, only ever inside the branch that main takes in now
    sec_pr(FACTS, "f = 2\n")
    git("checkout", "-qb", "work")
    git("checkout", "-q", "base")
    git("merge", "-q", "--no-ff", "--no-edit", "work")
    git("checkout", "-qb", "back")
    git("rm", "-q", FACTS)                              # it was not there at ``good``
    sec_pr("docs/why.md", "taken back\n")
    assert _live(f"Live check: take-back to {good}")["live"] == "pass"
    assert _live(f"Live check: take-back to {'a' * 40}")["live"] == "fail"
    assert _live("Live check: n/a - takes it back")["live"] == "fail"
    sec_pr("rcdata/build/cik_history.py", "new = 1\n")   # no SEC-reading file, but code that comes along
    assert "is not as it was there" in _live(f"Live check: take-back to {good}")["note"]
    git("rm", "-q", "rcdata/build/cik_history.py")
    sec_pr("rcdata/build/fundamentals/own_xbrl.py", "o = 9\n")
    assert "is not as it was there" in _live(f"Live check: take-back to {good}")["note"]
    git("checkout", "-q", inside, "--", "rcdata")
    sec_pr("docs/why.md", "to a state that was never main\n")
    assert _live(f"Live check: take-back to {inside}")["live"] == "fail"


@pytest.fixture
def way_back(sec_pr):
    """HEAD takes facts.py and cik_history.py back to ``main`` as it was at ``way_back.good``."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                              capture_output=True, text=True).stdout.strip()
    sec_pr("core/zed.py", "z = 1\n")
    good = sec_pr("rcdata/build/cik_history.py", "a = 1\n\n\n\n\n\n\n\nb = 1\n")
    sec_pr(FACTS, "f = 2\n")
    sec_pr("rcdata/build/cik_history.py", "a = 2\n\n\n\n\n\n\n\nb = 1\n")
    git("branch", "-f", "base")
    git("checkout", "-qb", "back")
    git("checkout", "-q", good, "--", "rcdata")
    git("commit", "-qm", "back")
    sec_pr.git, sec_pr.line = git, f"Live check: take-back to {good}"
    return sec_pr


@pytest.mark.parametrize("name", [
    ":!core/zed.py", ":x.py", "core/\u00e9.py", 'core/a"b.py', "rcdata/build/fundamentals/\u00e9.py"])
def test_a_file_name_does_not_hide_new_code_beside_a_way_back(way_back, name):
    assert _live(way_back.line)["live"] == "pass"
    way_back("core/zed.py", "z = 2\n")
    way_back(name, "n = 1\n")
    assert _live(way_back.line)["live"] == "fail"
    way_back("core/zed.py", "z = 1\n")                 # the oddly named file alone
    assert _live(way_back.line)["live"] == "fail"


def test_an_oddly_named_sec_reading_file_is_seen(pr):
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    pr("rcdata/build/fundamentals/\u00e9.py", "e = 1\n")
    assert _live("")["live"] == "fail"


def test_a_way_back_waits_when_main_changed_one_of_its_files_since(way_back):
    way_back.git("checkout", "-q", "base")
    way_back("rcdata/build/cik_history.py", "a = 2\n\n\n\n\n\n\n\nb = 2\n")
    way_back.git("checkout", "-q", "back")
    assert "main changed one since" in _live(way_back.line)["note"]


def _trial(commit: str) -> str:
    return (f"Live check: {commit}, trial build of 5356 companies, 1,352 changed, 0 lost, 12 marked, 3 tables differ, "
            "0 views redefined (against 834e7828e)")


@pytest.mark.parametrize("name", ["tables", "segment_split"])
def test_a_file_that_makes_the_served_tables_needs_a_trial_build(pr, name):
    """#3297: the count ends before such a file, so it says "0 changed" whatever the change does."""
    path = f"rcdata/build/fundamentals/{name}.py"
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    head = pr(path, "t = 1\n")
    for body in ("", "Live check: n/a - a comment only", _count(head), _trial(head).replace("5356", "0")):
        result = _live(body)
        assert result["live"] == "fail" and path in result["note"] and "scripts/trial_build.py" in result["note"]
    pr("docs/a.md", "text\n")
    assert _live(_trial(head))["live"] == "pass"
    pr(FACTS, "f = 1\n")                                 # the count's own file: the trial build says nothing of it
    assert _live(_trial(head))["live"] == "fail" and "scripts/sec_count.py" in _live(_trial(head))["note"]
    pr(path, "t = 2\n")
    assert "the trial build ran on" in _live(_trial(head))["note"]


def test_the_trial_build_prints_the_line_the_gate_reads():
    """The two forms stand in two files: the line is put together here from the command's own text."""
    source = (_REPO / "scripts" / "trial_build.py").read_text(encoding="utf-8")
    printed = [ast.unparse(node) for node in ast.walk(ast.parse(source)) if isinstance(node, ast.JoinedStr)
               and "Live check: " in ast.unparse(node)]
    line = re.sub(r"\{[^{}]*\}", "1234567", printed[0][2:-1]).replace("\\n", "")
    assert len(printed) == 1 and mod.TRIAL.match(line.removeprefix("Live check: ")), line


def test_a_change_of_both_kinds_needs_both_lines(pr):
    count = _count(pr(FACTS, "f = 1\n"))
    escape = "Live check: n/a - a comment only"
    assert _live(count)["live"] == "fail" and "core/ownership.py" in _live(count)["note"]
    assert _live(escape)["live"] == "fail" and FACTS in _live(escape)["note"]
    assert _live(f"{escape}\n{count}")["live"] == "pass"


def test_a_pull_request_with_no_calculation_is_skipped(pr):
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    pr("module_watchlists/store.py", "y = 1\n")
    assert _live("")["live"] == "skipped"


def test_a_removed_or_moved_calculation_counts(pr):
    subprocess.run(["git", "branch", "-f", "base"], check=True)
    Path("core/ownership.py").rename("core/elsewhere.py")
    pr("docs/a.md", "text\n")
    assert "core/ownership.py" in _live("")["note"]


def test_main_writes_the_verdict_and_fails_closed(pr, tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("PR_HEAD", raising=False)
    monkeypatch.setenv("PR_BODY", "Live check: n/a - a comment only")
    assert mod.main(["base"]) == 0
    assert out.read_text(encoding="utf-8").splitlines() == ["live=pass", "live_note=n/a - a comment only"]
    out.unlink()
    assert mod.main(["no-such-ref"]) == 0
    assert out.read_text(encoding="utf-8").startswith("live=fail\n")


# ---- the gate in .github/workflows/tests.yml ---------------------------------------------------------------------

def _workflow() -> str:
    return (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def test_job_plan_runs_the_gate_and_hands_its_verdict_on():
    plan = _workflow().split("\n  plan:\n", 1)[1].split("\n  unit:\n", 1)[0]
    step = plan.split("\n      - id: live\n", 1)[1]
    assert "          PR_BODY: ${{ github.event.pull_request.body }}\n" in step
    assert "          PR_HEAD: ${{ github.event.pull_request.head.sha }}\n" in step
    assert 'python scripts/live_check_gate.py "$BASE" || { echo "live=fail"; ' in step
    assert "      live: ${{ steps.live.outputs.live }}\n" in plan
    assert "      live_note: ${{ steps.live.outputs.live_note }}\n" in plan


@pytest.mark.parametrize("live, code", [("fail", 1), ("pass", 0), ("skipped", 0), ("", 0)])
def test_only_a_fail_verdict_holds_the_merge_gate(live, code):
    gate = _workflow().split("\n  merge-gate:\n", 1)[1]
    assert "          LIVE: ${{ needs.plan.outputs.live }}\n" in gate
    script = "\n".join(line[10:] for line in gate.split("run: |\n", 1)[1].splitlines() if line.startswith(" " * 10))
    env = {**os.environ, "PLAN": "success", "MODE": "FULL", "UNIT": "success", "E2E": "success", "WEB": "skipped",
           "ANDROID": "skipped", "EDGARTOOLS": "success", "DFSS": "", "LIVE": live, "LIVE_NOTE": "the note"}
    done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
    assert done.returncode == code, done.stdout
    assert ("::error::Live check: the note" in done.stdout) is (code == 1)
