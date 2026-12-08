"""scripts/dfss_gate.py: a pull request that starts a new design carries its DFSS acceptance table.

Scope is read from the diff (a version value, an added dataset or provider file, an added v2 board), never from a
title or a label; the body passes with a filled table, a plan link or the counted escape.
"""
from __future__ import annotations

from revenuechaser.scripts import dfss_gate as mod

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


def test_the_header_is_matched_by_its_words_in_any_case_and_order():
    body = "| # | How measured | TARGET | Today's value | criterion |\n|---|---|---|---|---|\n| A1 | a query | 5 | 2 | bumps |\n"
    assert mod.body_state(body)[0] == "table"


def test_a_table_with_a_placeholder_target_or_measure_does_not_pass():
    for cell in ("TBD", "todo", "n/a", "-", "?", ""):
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
