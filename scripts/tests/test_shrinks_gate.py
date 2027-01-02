"""scripts/shrinks_gate.py: a pull request that changes a store build names the tables it makes smaller (#3510)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from revenuechaser.rcdata import serving, serving_versions
from revenuechaser.scripts import shrinks_gate as mod

_REPO = Path(__file__).resolve().parents[2]
BUILD = "rcdata/build/ownership/nport.py"
GOOD = "Shrinks: fund_debt_holding 55,619 -> 42,531"
CODE = {"PLANNED_SHRINKS": (("ownership", "fund_debt_holding", 14, 42_000, 43_000, 7),),
        "SERVING_SCHEMA_VERSION": {"ownership": 14}, "SHRINKS_BY_CHOICE": ("my_universe", "market_news"),
        "EMPTIES_BY_CHOICE": ("market_news",)}


PR = 7


@pytest.mark.parametrize("path, counts", [
    (BUILD, True),
    ("rcdata/build/base.py", True),
    ("rcdata/build/spine/my_universe_manual.json", True),
    ("rcdata/build/README.md", False),
    ("rcdata/serving.py", False),
    ("rcdata/tests/test_serving.py", False),
    ("module_earnings_radar/report.py", False),
])
def test_which_files_build_a_store(path, counts):
    assert mod.builds(path) is counts


@pytest.mark.parametrize("body, says", [
    (GOOD, "pass"),
    ("text\n\n- **Shrinks:** `fund_debt_holding 55619 -> 42531`\r\nmore", "pass"),
    (f"{GOOD}\nShrinks: my_universe 900 -> 700", "pass"),
    (f"{GOOD}.", "pass"),
    (f"{GOOD} rows", "pass"),
    ("Shrinks: fund_debt_holding 55,619 rows -> 42,531 rows", "pass"),
    (f"{GOOD} (-24 %)", "pass"),
    ("Shrinks: fund_debt_holding: 55,619 -> 42,531 (\u201324 %)", "pass"),
    (f"{GOOD} (fund_holding 900 -> 700)", "fail"),
    ("Shrinks: none - counted; fund_holding 900 rows \u2192 700 rows", "fail"),
    ("Shrinks: none - counted; fund_holding 55k -> ~42k", "fail"),
    ("Shrinks: none - compared old -> new build over the same Parquet, all table counts equal", "pass"),
    ("Shrinks: `fund_debt_holding` 55,619 -> 42,531", "pass"),
    ("Shrinks: **fund_debt_holding** 55,619 -> **42,531**", "pass"),
    ("Shrinks: fund_debt_holding 42,531 -> 55,619", "fail"),        # the wrong way round
    ("Shrinks: fund_holding 10 -> 10", "fail"),
    ("Shrinks: my_universe 900 -> 0", "fail"),                      # the swap refuses a table that empties
    ("Shrinks: market_news 900 -> 0", "pass"),                      # but for these
    ("Shrinks: fund_holding 1,000 -> 990", "pass"),                 # the swap lets 1 % go without an entry
    ("Shrinks: fund_holding 1,000 -> 989", "fail"),
    (f"{GOOD}, fund_holding 900 -> 700", "fail"),                   # a second table on the line is not read
    ("Shrinks: my_universe 900 -> 700 and fund_holding 900 \u2192 700", "fail"),
    (f"{GOOD}, fund_holding 900 to 700", "fail"),
    ("Shrinks: none - counted; fund_holding 900 -> 700", "fail"),
    ("Shrinks: fund_debt_holding 55.6k -> 42.5k", "fail"),
    ("Shrinks: none - old and new code over the same Parquet, every table has the same count", "pass"),
    ("Shrinks: none", "fail"),
    ("Shrinks: none - TBD", "fail"),
    ("Shrinks: none - <how it was counted>", "fail"),
    ("Shrinks: <table> <before> -> <after>", "fail"),
    ("Shrinks: fund_debt_holding", "fail"),
    (f"{GOOD}\nShrinks: fund_holding 900 -> 700", "fail"),
    ("", "fail"),
])
def test_what_the_body_must_say(body, says):
    assert mod.verdict([BUILD], body, CODE, PR)["shrinks"] == says


@pytest.mark.parametrize("entry", [
    ("ownership", "fund_holding", 14, 42_000, 43_000, PR),            # another table
    ("ownership", "fund_debt_holding", 13, 42_000, 43_000, PR),       # a version the code has left
    ("ownership", "fund_debt_holding", 14, 42_600, 43_000, PR),       # the drop is outside the range
    ("ownership", "fund_debt_holding", 14, 42_000, 55_619, PR),       # today's count is inside: used up before the drop
    ("ownership", "fund_debt_holding", 14, 42_000, 43_000, 6),        # an older pull request's: it may have landed
])
def test_a_named_table_needs_an_entry_that_lets_this_drop_through(entry):
    said = mod.verdict([BUILD], GOOD, {**CODE, "PLANNED_SHRINKS": (entry,)}, PR)
    assert said["shrinks"] == "fail" and "PLANNED_SHRINKS" in said["note"] and "fund_debt_holding" in said["note"]


def test_the_drop_that_needs_no_entry_is_the_one_the_swap_lets_go():
    assert mod.MAX_SHRINK == serving.MAX_SHRINK


def test_no_build_file_is_skipped_and_a_long_list_is_cut():
    assert mod.verdict([], "", CODE, PR)["shrinks"] == "skipped"
    assert "a, b, c and 2 more" in mod.verdict(list("abcde"), "", CODE, PR)["note"]


def test_the_entries_are_read_from_the_code_without_its_packages():
    """Job plan has Python and nothing installed."""
    code = mod.in_code()
    assert code["SERVING_SCHEMA_VERSION"] == serving_versions.SERVING_SCHEMA_VERSION
    assert code["PLANNED_SHRINKS"] == serving_versions.PLANNED_SHRINKS


def test_main_reads_the_diff_and_fails_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("PR_NUMBER", str(PR))
    monkeypatch.setattr(mod, "in_code", lambda: CODE)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run([*git, "branch", "base"], check=True)
    Path(BUILD).parent.mkdir(parents=True)
    Path(BUILD).write_text("a = 1\n", encoding="utf-8")
    subprocess.run([*git, "add", BUILD], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "build"], check=True)

    def said(base: str, body: str) -> str:
        out.unlink(missing_ok=True)
        monkeypatch.setenv("PR_BODY", body)
        assert mod.main([base]) == 0
        return out.read_text(encoding="utf-8")

    assert said("base", GOOD).splitlines() == ["shrinks=pass", f"shrinks_note={GOOD.split(': ', 1)[1]}"]
    assert said("base", "").startswith("shrinks=fail\n")
    assert said("HEAD", "").startswith("shrinks=skipped\n")
    assert said("no-such-ref", GOOD).startswith("shrinks=fail\n")
    monkeypatch.delenv("PR_NUMBER")
    assert said("base", GOOD).startswith("shrinks=fail\n")         # no number matches no entry


# ---- the gate in .github/workflows/tests.yml ---------------------------------------------------------------------

def _workflow() -> str:
    return (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def test_job_plan_runs_the_gate_and_hands_its_verdict_on():
    plan = _workflow().split("\n  plan:\n", 1)[1].split("\n  unit:\n", 1)[0]
    step = plan.split("\n      - id: shrinks\n", 1)[1]
    assert "          PR_BODY: ${{ github.event.pull_request.body }}\n" in step
    assert "          PR_NUMBER: ${{ github.event.pull_request.number }}\n" in step
    assert 'python scripts/shrinks_gate.py "$BASE" || { echo "shrinks=fail"; ' in step
    assert "      shrinks: ${{ steps.shrinks.outputs.shrinks }}\n" in plan
    assert "      shrinks_note: ${{ steps.shrinks.outputs.shrinks_note }}\n" in plan


@pytest.mark.parametrize("shrinks, code", [("fail", 1), ("pass", 0), ("skipped", 0), ("", 0)])
def test_only_a_fail_verdict_holds_the_merge_gate(shrinks, code):
    gate = _workflow().split("\n  merge-gate:\n", 1)[1]
    assert "          SHRINKS: ${{ needs.plan.outputs.shrinks }}\n" in gate
    script = "\n".join(line[10:] for line in gate.split("run: |\n", 1)[1].splitlines() if line.startswith(" " * 10))
    env = {**os.environ, "PLAN": "success", "MODE": "FULL", "UNIT": "success", "E2E": "success", "WEB": "skipped",
           "ANDROID": "skipped", "EDGARTOOLS": "success", "DFSS": "", "LIVE": "", "DESIGN": "", "SHRINKS": shrinks,
           "SHRINKS_NOTE": "the note"}
    done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
    assert done.returncode == code, done.stdout
    assert ("::error::Shrinks: the note" in done.stdout) is (code == 1)
