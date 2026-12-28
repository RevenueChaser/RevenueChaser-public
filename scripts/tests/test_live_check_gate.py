"""scripts/live_check_gate.py: a pull request that changes a board's calculation names its read on the live data."""
from __future__ import annotations

import os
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
