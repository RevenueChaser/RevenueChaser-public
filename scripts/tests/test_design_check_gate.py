"""scripts/design_check_gate.py: a pull request that changes a v2 screen names its read against the three design skills."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from revenuechaser.scripts import design_check_gate as mod

_REPO = Path(__file__).resolve().parents[2]
SCREEN = "v2/web/src/earnings/earnings.css"
GOOD = "Design check: impeccable + refactoring-ui + financial-ui, 5 found, 4 fixed"


@pytest.mark.parametrize("path, counts", [
    (SCREEN, True),
    ("v2/web/src/earnings/EarningsScreen.tsx", True),
    ("v2/web/src/components/components.css", True),
    (mod.PHONE + "ui/EarningsScreen.kt", True),
    (mod.PHONE + "MainActivity.kt", True),
    (mod.PHONE + "update/UpdateBanner.kt", True),
    ("v2/web/src/earnings/EarningsScreen.test.tsx", False),
    ("v2/web/src/earnings/data.ts", False),
    ("v2/web/src/earnings/earnings.sample.json", False),
    ("v2/android/app/src/main/java/com/revenuechaser/v2/repo/Door.kt", False),
    ("v2/android/app/src/test/java/com/revenuechaser/v2/ui/EarningsTest.kt", False),
    ("module_earnings_radar/report.py", False),
    ("docs/dashboard_ui.md", False),
])
def test_which_files_draw_a_screen(path, counts):
    assert mod.draws(path) is counts


def test_every_file_that_draws_on_the_phone_is_judged():
    drawing = [path.relative_to(_REPO).as_posix() for path in (_REPO / "v2/android/app/src/main").rglob("*.kt")
               if "@Composable" in path.read_text(encoding="utf-8")]
    assert drawing and [path for path in drawing if not mod.draws(path)] == []


@pytest.mark.parametrize("body, says", [
    (GOOD, "pass"),
    (f"text\n\n- **{GOOD.replace(':', ':**', 1)}\r\nmore", "pass"),
    ("Design check: n/a - renames a prop, nothing moves on the screen", "pass"),
    ("Design check: n/a - <reason>", "fail"),
    ("Design check: n/a", "fail"),
    ("Design check: impeccable + refactoring-ui, 5 found, 5 fixed", "fail"),
    ("Design check: impeccable + refactoring-ui + financial-ui, <N> found, <N> fixed", "fail"),
    ("Design check: impeccable + refactoring-ui + financial-ui", "fail"),
    ("", "fail"),
])
def test_what_the_body_must_say(body, says):
    assert mod.verdict([SCREEN], body)["design"] == says


def test_no_screen_is_skipped_and_a_long_list_is_cut():
    assert mod.verdict([], "")["design"] == "skipped"
    assert "a, b, c and 2 more" in mod.verdict(list("abcde"), "")["note"]


def test_main_reads_the_diff_and_fails_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run([*git, "branch", "base"], check=True)
    Path(SCREEN).parent.mkdir(parents=True)
    Path(SCREEN).write_text(".a {}\n", encoding="utf-8")
    subprocess.run([*git, "add", SCREEN], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "screen"], check=True)

    def said(base: str, body: str) -> str:
        out.unlink(missing_ok=True)
        monkeypatch.setenv("PR_BODY", body)
        assert mod.main([base]) == 0
        return out.read_text(encoding="utf-8")

    assert said("base", GOOD).splitlines() == ["design=pass", f"design_note={GOOD.split(': ', 1)[1]}"]
    assert said("base", "").startswith("design=fail\n")
    subprocess.run([*git, "branch", "-f", "base"], check=True)
    Path("v2/web/src/caf\u00e9.css").write_text(".b {}\n", encoding="utf-8")       # git puts such a name in quotes
    subprocess.run([*git, "add", "-A", "v2"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "another"], check=True)
    assert said("base", "").startswith("design=fail\n")
    assert said("no-such-ref", GOOD).startswith("design=fail\n")


# ---- the gate in .github/workflows/tests.yml ---------------------------------------------------------------------

def _workflow() -> str:
    return (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def test_job_plan_runs_the_gate_and_hands_its_verdict_on():
    plan = _workflow().split("\n  plan:\n", 1)[1].split("\n  unit:\n", 1)[0]
    step = plan.split("\n      - id: design\n", 1)[1]
    assert "          PR_BODY: ${{ github.event.pull_request.body }}\n" in step
    assert 'python scripts/design_check_gate.py "$BASE" || { echo "design=fail"; ' in step
    assert "      design: ${{ steps.design.outputs.design }}\n" in plan
    assert "      design_note: ${{ steps.design.outputs.design_note }}\n" in plan


@pytest.mark.parametrize("design, code", [("fail", 1), ("pass", 0), ("skipped", 0), ("", 0)])
def test_only_a_fail_verdict_holds_the_merge_gate(design, code):
    gate = _workflow().split("\n  merge-gate:\n", 1)[1]
    assert "          DESIGN: ${{ needs.plan.outputs.design }}\n" in gate
    script = "\n".join(line[10:] for line in gate.split("run: |\n", 1)[1].splitlines() if line.startswith(" " * 10))
    env = {**os.environ, "PLAN": "success", "MODE": "FULL", "UNIT": "success", "E2E": "success", "WEB": "skipped",
           "ANDROID": "skipped", "EDGARTOOLS": "success", "DFSS": "", "LIVE": "", "DESIGN": design, "DESIGN_NOTE": "the note"}
    done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
    assert done.returncode == code, done.stdout
    assert ("::error::Design check: the note" in done.stdout) is (code == 1)
