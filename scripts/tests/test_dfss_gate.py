"""scripts/dfss_gate.py: a pull request that starts a new design carries its DFSS acceptance table.

Scope is read from the diff (a version value, an added dataset or provider file, an added v2 board), never from a
title or a label; the body passes with a filled table, a plan link or the counted escape.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from revenuechaser.scripts import dfss_gate as mod

_REPO = Path(__file__).resolve().parents[2]

TABLE = """## DFSS acceptance

| Criterion | Today | Target | How it is measured |
|---|---|---|---|
| contracts stored per night | 0 | 600,000 | `SELECT count(*)` on the served file |
"""


# ---- scope: version values ---------------------------------------------------------------------------------------

def test_a_string_version_that_changes_is_a_bump():
    assert mod.version_changes('_SCHEMA_VERSION = "12"\n', '_SCHEMA_VERSION = "13"\n') == ["_SCHEMA_VERSION"]


def test_an_int_version_that_changes_is_a_bump():
    assert mod.version_changes("OPS_SCHEMA_VERSION = 2\n", "OPS_SCHEMA_VERSION = 3  # ops rows\n") == ["OPS_SCHEMA_VERSION"]


def test_a_one_line_dict_whose_value_changes_is_a_bump():
    before = 'SERVING_SCHEMA_VERSION = {"market": 6, "spine": 12, "ownership": 9}\n'
    after = 'SERVING_SCHEMA_VERSION = {"market": 7, "spine": 12, "ownership": 9}\n'
    assert mod.version_changes(before, after) == ["SERVING_SCHEMA_VERSION"]


def test_a_new_key_line_is_a_bump_and_the_last_line_wins():
    before = 'SERVING_SCHEMA_VERSION["delisted"] = 1\n'
    after = 'SERVING_SCHEMA_VERSION["delisted"] = 1\nSERVING_SCHEMA_VERSION["delisted"] = 2\n'
    assert mod.version_changes(before, after) == ['SERVING_SCHEMA_VERSION["delisted"]']
    assert mod.version_changes("", 'SERVING_SCHEMA_VERSION["options"] = 1\n') == ['SERVING_SCHEMA_VERSION["options"]']


def test_a_line_that_only_names_the_version_is_not_a_bump():
    before = '_SCHEMA_VERSION = "13"\nif stored != _SCHEMA_VERSION:\n    pass\n'
    after = '_SCHEMA_VERSION = "13"  # v13: see the docs\nif str(stored) != _SCHEMA_VERSION:\n    raise SystemExit\n'
    assert mod.version_changes(before, after) == []


def test_a_version_in_a_test_file_is_out_of_scope():
    assert mod.scope([], set(), {"core/tests/test_rawstore.py": ["_SCHEMA_VERSION"]}) == []
    assert mod.scope([], set(), {"core/rawstore.py": ["_SCHEMA_VERSION"]}) == ["schema: core/rawstore.py _SCHEMA_VERSION"]


# ---- scope: added files ------------------------------------------------------------------------------------------

def test_an_added_build_dataset_is_in_scope():
    path = "rcdata/build/options/alpaca_chain.py"
    assert mod.scope([path], set(), {}, {path}) == ["dataset: rcdata/build/options/alpaca_chain.py"]


def test_an_added_helper_under_build_is_out_of_scope():
    assert mod.scope(["rcdata/build/fundamentals/av_keys.py"], set(), {}, set()) == []


def test_a_dataset_file_is_known_by_what_it_defines():
    assert mod.defines_dataset('NAME = "alpaca/option_chain"\nPROVIDER = "alpaca"\n')
    assert mod.defines_dataset("class X:\n    pass\n\nDATASET = X()\n")
    assert mod.defines_dataset('SOURCE = "uw/institutions"\n')
    assert mod.defines_dataset("def register_all() -> None:\n    register(EARNINGS_AGAINST)\n")
    assert not mod.defines_dataset("class Key:\n    name: str\n\ndef keys():\n    return []\n")


def test_an_added_provider_is_in_scope():
    assert mod.scope(["core/providers/finnhub.py"], set(), {}) == ["provider: core/providers/finnhub.py"]
    assert mod.scope(["rcdata/build/sources/nasdaq.py"], set(), {}) == ["provider: rcdata/build/sources/nasdaq.py"]


def test_added_tests_and_package_markers_are_out_of_scope():
    added = ["rcdata/build/options/tests/test_alpaca_chain.py", "rcdata/build/options/__init__.py",
             "core/providers/tests/test_finnhub.py", "docs/new.md"]
    assert mod.scope(added, set(), {}) == []


def test_a_new_v2_board_schema_is_in_scope():
    assert mod.scope(["v2/schemas/module_welcome.schema.json"], set(), {}) == ["board: v2/schemas/module_welcome.schema.json"]
    assert mod.scope(["v2/schemas/envelope.schema.json", "v2/web/src/Settings.tsx"], set(), {}) == []


def test_a_file_in_a_new_board_folder_is_in_scope_once():
    added = ["module_credit_report/__init__.py", "module_credit_report/report.py"]
    assert mod.scope(added, {"module_welcome", "core"}, {}) == ["board: module_credit_report/ (new folder)"]


def test_a_file_added_to_an_existing_board_folder_is_out_of_scope():
    assert mod.scope(["module_welcome/stress.py"], {"module_welcome"}, {}) == []
    assert mod.scope(["module_testing/e2e/test_x.py"], set(), {}) == []


# ---- the body ----------------------------------------------------------------------------------------------------

def test_a_filled_table_passes():
    assert mod.body_state(TABLE)[0] == "table"
    assert mod.body_state(f"<!-- the form:\n{TABLE}-->")[0] == "missing"            # nobody reads a table in a comment


def test_the_header_is_matched_by_its_words_in_any_case_and_order():
    body = "| # | How measured | TARGET | Today's value | criterion |\n|---|---|---|---|---|\n| A1 | a query | 5 | 2 | bumps |\n"
    assert mod.body_state(body)[0] == "table"


def test_a_table_with_a_placeholder_target_or_measure_does_not_pass():
    for cell in ("TBD", "todo", "n/a", "-", "?", "", "TBD.", "n/a:"):
        for row in (f"| rows | 0 | {cell} | a query |", f"| rows | 0 | 5 | {cell} |"):
            body = f"| Criterion | Today | Target | How it is measured |\n|---|---|---|---|\n{row}\n"
            state, detail = mod.body_state(body)
            assert state == "missing" and "placeholder" in detail, row


def test_today_may_say_na_for_a_new_thing():
    body = "| Criterion | Today | Target | How measured |\n|---|---|---|---|\n| no request for an unchanged file | n/a | 0 requests | the run's request log |\n"
    assert mod.body_state(body)[0] == "table"


def test_a_table_with_no_data_row_does_not_pass():
    state, detail = mod.body_state("| Criterion | Today | Target | How it is measured |\n|---|---|---|---|\n\ntext\n")
    assert state == "missing" and "no data row" in detail


def test_a_plan_link_passes_and_names_the_path():
    body = "Adds the chain.\n\nDFSS: repos/revenuechaser/store_options/plans/2026-12-07_1200_alpaca-chain.md\n"
    assert mod.body_state(body) == ("plan", "repos/revenuechaser/store_options/plans/2026-12-07_1200_alpaca-chain.md")
    assert mod.body_state("- **DFSS**: `repos/x/plans/p.md` (section 1)")[0] == "plan"


def test_the_counted_escape_passes_with_its_reason():
    assert mod.body_state("DFSS: n/a - a helper file, no new dataset") == ("n/a", "a helper file, no new dataset")


def test_an_escape_without_a_reason_or_a_link_that_is_no_plan_does_not_pass():
    assert mod.body_state("DFSS: n/a")[0] == "missing"
    assert mod.body_state("DFSS: see the issue")[0] == "missing"
    assert mod.body_state("no word about it")[0] == "missing"


# ---- the verdict -------------------------------------------------------------------------------------------------

def test_a_change_that_is_no_new_design_is_skipped_whatever_the_body_says():
    assert mod.verdict([], "")["dfss"] == "skipped"


def test_a_new_design_without_a_table_fails_and_says_how_to_fix_it():
    result = mod.verdict(["dataset: rcdata/build/options/alpaca_chain.py"], "Adds the chain.")
    assert result["dfss"] == "fail"
    assert "DFSS: <plan path>.md" in result["note"] and "then push" in result["note"]


def test_a_new_design_with_a_table_passes():
    assert mod.verdict(["dataset: rcdata/build/options/alpaca_chain.py"], TABLE)["dfss"] == "pass"


@pytest.mark.parametrize("verdict", ["fail", "pass"])
def test_main_writes_the_verdict_from_checkout_to_github_output(verdict, tmp_path, monkeypatch):
    """main() is the step that hands the verdict to merge-gate; an empty or wrong dfss= lets a new design through."""
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(mod, "from_checkout", lambda base, body: {
        "dfss": verdict, "scope": ["dataset: x"], "table": "", "note": "a\nb"})
    assert mod.main(["origin/main"]) == 0
    assert out.read_text(encoding="utf-8").splitlines() == [f"dfss={verdict}", "dfss_note=a b"]


def test_main_fails_closed_when_the_diff_cannot_be_read(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def _boom(base, body):
        raise RuntimeError("no git")
    monkeypatch.setattr(mod, "from_checkout", _boom)
    assert mod.main(["origin/main"]) == 0
    assert out.read_text(encoding="utf-8").splitlines()[0] == "dfss=fail"


# ---- the gate in .github/workflows/tests.yml (#1957, step 3) ------------------------------------------------------

def _workflow() -> str:
    return (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def _gate_script() -> str:
    gate = _workflow().split("\n  merge-gate:\n", 1)[1]
    return "\n".join(line[10:] for line in gate.split("run: |\n", 1)[1].splitlines() if line.startswith(" " * 10))


def test_job_plan_runs_the_gate_on_a_pull_request_without_failing_the_job():
    plan = _workflow().split("\n  plan:\n", 1)[1].split("\n  unit:\n", 1)[0]
    step = plan.split("\n      - id: dfss\n", 1)[1]
    assert "        if: github.event_name == 'pull_request'\n" in step
    assert "        continue-on-error: true\n" in step
    # The body reaches the script through the environment, never pasted into the shell line.
    assert "          PR_BODY: ${{ github.event.pull_request.body }}\n" in step
    # A gate that dies before its verdict is a fail with a note, never "not judged" (Muse 04.1-F5, xs3-09-I4).
    assert ('        run: python scripts/dfss_gate.py "$BASE" || { echo "dfss=fail"; '
            'echo "dfss_note=dfss_gate.py crashed before its verdict"; } >> "$GITHUB_OUTPUT"\n') in step
    assert "      dfss: ${{ steps.dfss.outputs.dfss }}\n" in plan
    assert "      dfss_note: ${{ steps.dfss.outputs.dfss_note }}\n" in plan


def test_the_merge_gate_reads_the_verdict_before_any_mode_lets_the_run_through():
    gate = _workflow().split("\n  merge-gate:\n", 1)[1]
    assert "          DFSS: ${{ needs.plan.outputs.dfss }}\n" in gate
    script = _gate_script()
    at = script.index('"$DFSS" = fail')
    assert script.index('"$PLAN" != success') < at < script.index('"$MODE" = SKIP') < script.index('"$MODE" = DOCS')


def _run_gate(mode: str, dfss: str) -> subprocess.CompletedProcess:
    full = mode in ("FULL", "SELECTIVE")
    env = {**os.environ, "PLAN": "success", "MODE": mode, "UNIT": "success" if full else "skipped",
           "E2E": "success" if full else "skipped", "WEB": "skipped", "ANDROID": "skipped",
           "EDGARTOOLS": "success" if full else "skipped", "DFSS": dfss,
           "DFSS_NOTE": "new design (dataset: rcdata/build/x.py) with no DFSS acceptance table."}
    return subprocess.run(["bash", "-e", "-c", _gate_script()], env=env, capture_output=True, text=True)


@pytest.mark.parametrize("mode", ["FULL", "DOCS", "SKIP"])
def test_a_new_design_without_its_table_holds_the_merge_gate_in_every_mode(mode):
    done = _run_gate(mode, "fail")
    assert done.returncode == 1, done.stdout
    assert "::error::DFSS: new design" in done.stdout
    assert "Edit the PR body, then push or add the label full-ci." in done.stdout


def test_only_a_fail_verdict_holds_the_gate():
    """One test, so it is red on the base with the cases above: the rows below alone pass without the gate line."""
    assert _run_gate("FULL", "fail").returncode == 1
    for mode, dfss, code in (("FULL", "pass", 0), ("FULL", "skipped", 0),
                             ("FULL", "", 0), ("DOCS", "", 0),      # empty: the step did not run, not judged
                             ("SELECTIVE", "pass", 1)):             # a SELECTIVE run is still no merge gate
        done = _run_gate(mode, dfss)
        assert done.returncode == code, (mode, dfss, done.stdout)
        assert "::error::DFSS" not in done.stdout
