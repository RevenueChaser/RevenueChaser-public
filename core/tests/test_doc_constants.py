"""Docs that state a value the code owns must match the code (#134).

``docs/data_architecture.md`` said schema version 6 for a while after #114 made it 7.
"""
from __future__ import annotations

import re
from pathlib import Path

from revenuechaser.core import config, rawstore
from revenuechaser.scripts.select_tests import MARKDOWN_READ_BY_TESTS as _MARKDOWN_READ_BY_TESTS
from revenuechaser.scripts.select_tests import docs_only as _docs_only

_REPO = Path(__file__).resolve().parents[2]


def test_earnings_radar_overview_weights_are_the_code_weights():
    """The overview's weight column is a value the code owns: ``config.RULE_WEIGHTS`` (Muse re-read 06.1-F1).

    It said R5 20 % after R5 became a 0-weight tag, while the code gave it no vote.
    """
    text = (_REPO / "docs" / "module_earnings_radar" / "00_overview.md").read_text(encoding="utf-8")
    rows = {int(n): int(w) for n, w in re.findall(r"^\| R(\d) [^|]+\| (\d+)% \|", text, re.M)}
    assert set(rows) == {int(k[4]) for k in config.RULE_WEIGHTS if k != "rule1_drivers"}, f"weight rows: {sorted(rows)}"
    for n, weight in rows.items():
        key = next(k for k in config.RULE_WEIGHTS if k.startswith(f"rule{n}_"))
        assert round(config.RULE_WEIGHTS[key] * 100) == weight, f"R{n}: doc {weight}%, code {config.RULE_WEIGHTS[key]}"


def test_data_architecture_names_the_current_schema_version():
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    m = re.search(r"Schema version `(\d+)`", text)
    assert m, "docs/data_architecture.md no longer states the schema version"
    assert m.group(1) == rawstore._SCHEMA_VERSION


def test_data_architecture_lists_exactly_the_board_files():
    """The store's contents are a value the code owns: ``rawstore.BOARD_DBS`` (#1167).

    The doc described ``raw.duckdb``, ``edgar.duckdb``, ``history.duckdb`` and ``.store/prices.duckdb`` as the
    store for five days after #860 deleted them, which is how #166 came to be written around a table that no
    longer exists.
    """
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    m = re.search(r"The board files today \(`rawstore\.BOARD_DBS`\): ([^.]+)\.", text)
    assert m, "docs/data_architecture.md no longer lists the board files"
    listed = tuple(re.findall(r"`([a-z0-9_]+)`", m.group(1)))
    assert listed == rawstore.BOARD_DBS


def test_data_architecture_gives_no_retired_table_a_row_of_its_own():
    """A table row reads as the current contract, whatever a banner above it says (#1167).

    ``rawstore.RETIRED_TABLES`` is the code's own list of the removed stores' table names that nothing reads any
    more; ``core/tests/test_no_old_store.py`` keeps them out of the code. Prose about one is provenance and stays
    — only a row of a table is checked, because that is what a reader takes for the layout as it is.
    """
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    rows = {m.group(1) for m in re.finditer(r"^\| `([a-z0-9_]+)` \|", text, re.M)}
    named = sorted(rows & set(rawstore.RETIRED_TABLES))
    assert not named, f"docs/data_architecture.md has a table row for retired tables: {named}"


def test_data_architecture_names_how_long_a_runs_rows_are_kept():
    """The one year of ops.prune_runs is a value the code owns (step 9, 20 Nov 2026)."""
    from revenuechaser.rcdata import ops
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    assert f"**{ops.RUN_ROWS_DAYS} days** (`ops.RUN_ROWS_DAYS`)" in text


def test_both_docs_state_the_build_lock_splits_gap_ceiling():
    """The 24 hours of ``due.STAGE_GAP_MAX_H`` is a value the code owns (#1532, avo 25 Nov 2026)."""
    from revenuechaser.rcdata.build import due
    hours = int(due.STAGE_GAP_MAX_H)
    arch = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    retr = (_REPO / "docs" / "data_retrieval.md").read_text(encoding="utf-8")
    assert f"`due.STAGE_GAP_MAX_H` hours ({hours})" in arch
    assert f"**The gap ceiling is {hours} hours** (`due.STAGE_GAP_MAX_H`)" in retr


def test_data_architecture_names_the_current_per_id_shrink_tolerance():
    """The prices swap guard's per-security tolerance is a value the code owns (#1096)."""
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    m = re.search(r"tolerance of `(\d+)` bars \(`PER_ID_SHRINK_BARS`\)", text)
    assert m, "docs/data_architecture.md no longer states the per-id shrink tolerance"
    assert int(m.group(1)) == prices_serving.PER_ID_SHRINK_BARS


# ``.env.example`` is the one place a new user learns which variables exist. It listed 3 of the 8
# provider variables (#169a); these tests compare it with the code that owns the names.
_ENV_EXTRAS = ("RC_SEC_USER_AGENT",
               "RC_ALLOWED_HOSTS", "RC_IBKR_LOGIN_URL",                         # #159 / the gateway shortcut
               "RC_BUILDER_TIMER_URL",                                          # #527: the builder timer button
               "RC_OWNER_LOGIN",                                                # #1818: whose login reads Portfolio
               "RC_IBKR_LOGIN_CHECK", "RC_IBKR_HOST", "RC_IBKR_PORT",           # #162
               "RC_IBKR_FLEX_QUERY_ID", "RC_IBKR_FLEX_EXPIRES",                 # #1818
               "RC_SCHEDULER", "RC_UNIT_ENV_FILE",                              # #158 / #191 item 6
               "RC_HTTP_CONTACT",                                               # #206, the builder's User-Agent
               "WRDS_USERNAME", "RC_WRDS_PYTHON",                               # PR 5, the spine
               "RC_EDGARTOOLS_PYTHON", "RC_SEC_FORMS_CUTTER")                  # #754, the sec_forms cutter


def _env_example_lines() -> list[str]:
    return (_REPO / ".env.example").read_text(encoding="utf-8").splitlines()


def test_env_example_lists_every_provider_variable_and_the_known_extras():
    from revenuechaser.core import credentials
    wanted = {p.env_var for p in credentials.PROVIDERS.values()} | set(_ENV_EXTRAS)
    listed = {m.group(1) for line in _env_example_lines() if (m := re.match(r"([A-Z][A-Z0-9_]*)=", line))}
    assert listed == wanted, (f"missing from .env.example: {sorted(wanted - listed)}; "
                              f"not a provider variable or known extra: {sorted(listed - wanted)}")


def test_env_example_has_names_only_and_a_one_line_comment_on_each():
    lines = _env_example_lines()
    for i, line in enumerate(lines):
        m = re.match(r"([A-Z][A-Z0-9_]*)=(.*)$", line)
        if not m:
            continue
        assert m.group(2).strip() == "", f"{m.group(1)} has a value in .env.example"
        assert i > 0 and lines[i - 1].startswith("# "), f"{m.group(1)} has no comment line above it"


def test_every_redirectable_base_url_in_the_code_is_in_the_data_retrieval_table():
    """A provider's ``RC_*_BASE`` seam that the doc does not list is a seam nobody finds (#169a P23)."""
    text = (_REPO / "docs" / "data_retrieval.md").read_text(encoding="utf-8")
    section = text.split("## Base URLs are redirectable", 1)[1].split("\n---", 1)[0].split("\n## ", 1)[0]
    documented = set(re.findall(r"RC_[A-Z0-9_]+?_BASE(?:_ROOT)?\b", section))
    skip = {"tests", "module_testing", ".git", ".hermes", "__pycache__", ".cache", ".store"}
    read_in_code: dict[str, str] = {}
    for path in _REPO.rglob("*.py"):
        rel = path.relative_to(_REPO)
        if skip & set(rel.parts) or rel.name == "conftest.py" or rel.name.startswith("test_"):
            continue
        if rel.parts[:2] == ("scripts", "research"):    # one-off research scripts, not app seams
            continue
        for name in re.findall(r"RC_[A-Z0-9_]+?_BASE(?:_ROOT)?\b", path.read_text(encoding="utf-8", errors="ignore")):
            read_in_code.setdefault(name, rel.as_posix())
    missing = {n: f for n, f in sorted(read_in_code.items()) if n not in documented}
    assert not missing, f"base-URL variables read in code but not in docs/data_retrieval.md: {missing}"


def test_every_manifest_table_has_a_row_in_the_per_table_column_table():
    """The per-table table in ``data_architecture.md`` lists every MANIFEST table (#164)."""
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    start = text.index("| Table | Typed (selectable) columns")
    section = text[start:].split("\n\n")[0]
    documented: set[str] = set()
    for line in section.splitlines()[2:]:
        documented |= set(re.findall(r"`([a-z_0-9]+)`", line.split("|")[1]))
    missing = sorted(set(rawstore.MANIFEST) - documented)
    assert not missing, f"tables without a row in the per-table column table: {missing}"




def test_the_stage_2_table_names_the_file_each_table_lives_in():
    """The DB column of the Stage 2 table is the file the MANIFEST routes each table to (#293: it said raw for
    ``index_levels_daily`` while #371 read it as the decision still open)."""
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    start = text.index("| Table | Content | DB | TTL |")
    section = text[start:].split("\n\n")[0]
    wrong = {}
    for line in section.splitlines()[2:]:
        cells = [c.strip() for c in line.split("|")[1:-1]]
        for name in re.findall(r"`([a-z_0-9]+)`", cells[0]):
            if name in rawstore.MANIFEST and rawstore._db_of(name) != cells[-2]:
                wrong[name] = (cells[-2], rawstore._db_of(name))
    assert not wrong, f"Stage 2 rows whose DB column is not the MANIFEST file (doc, code): {wrong}"


def test_data_architecture_names_the_weekly_backup_the_code_owns():
    """Backups section: the root, the steps, the retention and the restore command, as ``rcdata/backup.py`` has them."""
    from revenuechaser.rcdata import backup
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text.split("## Backups, restore and compaction", 1)[1]
    assert not hasattr(config, "RAW_STORE_BACKUP_WEEKLY") and not hasattr(config, "RAW_STORE_BACKUP_MIRROR")
    for name in (f"`{backup.ROOT}/", *backup.STEPS, backup.MANIFEST_NAME, "RAW_STORE_BACKUP_DIR", "RC-Backup-Weekly",
                 "rcdata restore", "restore-check", "--into", "--live", ".pre-restore", "--only <kind>"):
        assert name in section, f"the Backups section of docs/data_architecture.md does not name {name}"
    assert f"newest {backup.KEEP} " in section and f"{backup.SETTLE_SECONDS // 60} minutes" in section
    for table in backup.OPS_BACKUP_TABLES:
        assert f"`{table}`" in section, table
    assert "backup_store" not in section and "RAW_STORE_BACKUP_MIRROR" not in section


def test_the_spx_tree_row_no_longer_calls_it_external():
    """B3: the storage table said "external ... outside the repo"; the tree is ``module_spx_gamma/data`` in the repo (#276)."""
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if "SPX_GAMMA_DATA_ROOT" in line and line.startswith("|"))
    assert "module_spx_gamma/data" in row and "outside the repo" not in row and "external" not in row




def test_data_health_lookup_line_names_the_500_case_and_the_served_files():
    """#715: the Ticker lookup answers 500 "serving read failed" (DF98), not only 404, and names no old store."""
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "docs" / "data_health.md").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if "Ticker lookup `GET /api/settings/lookup/<t>`" in l)
    start = text.index(line)
    end = text.find("\n- ", start + 1)
    block = text[start:end]
    assert "500" in block and "serving read failed" in block and "404" in block
    assert "/api/settings/ticker/<t>` is gone" in block

# Every Markdown file a test reads by path: scripts/select_tests.py owns the list. A change to one is never docs-only
# there (a docs-only PR runs no test), and tests.yml's push filter, which drops ``**.md``, adds each one back.
# Keep it in step with the tests (grep them for ``.md``); the test below also fails on a ``.md`` fixture that lives
# under a ``tests`` directory and is missing from it.


def _trigger_path_lists() -> dict[str, list[str]]:
    wf = (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    lists: dict[str, list[str]] = {}
    for trigger in ("pull_request", "push"):
        block = re.search(rf"^  {trigger}:\n(?:    .*\n)+", wf, re.M).group(0)
        if found := re.findall(r'^      - "([^"]+)"$', block, re.M):
            lists[trigger] = found
    return lists


def test_ci_paths_list_every_markdown_file_a_unit_test_reads():
    """#358 B1: the push filter drops **.md, so a doc a test reads must be added back, after the drop."""
    paths = _trigger_path_lists()["push"]
    assert "!**.md" in paths
    after_drop = paths[paths.index("!**.md") + 1:]
    missing = [d for d in _MARKDOWN_READ_BY_TESTS if d not in after_drop]
    assert not missing, f"tests.yml push.paths does not add back (after !**.md): {missing}"


def test_a_pull_request_always_runs_ci_and_a_doc_a_test_reads_is_never_docs_only():
    """A docs-only PR must still get a merge-gate result, so pull_request has no path filter (the selector's DOCS
    mode stands in for it), and no doc a test reads may pass as docs-only there."""
    assert "pull_request" not in _trigger_path_lists()
    for doc in _MARKDOWN_READ_BY_TESTS:
        assert not _docs_only([doc]), doc


def test_every_markdown_the_tests_read_exists_and_every_test_fixture_markdown_is_listed():
    for doc in _MARKDOWN_READ_BY_TESTS:
        assert (_REPO / doc).is_file(), f"{doc} is listed as read by a test but is not in the tree"
    fixtures = {p.relative_to(_REPO).as_posix() for p in _REPO.rglob("*.md")
                if "tests" in p.relative_to(_REPO).parts[:-1] and not {".git", ".cache", ".store"} & set(p.parts)}
    assert fixtures <= set(_MARKDOWN_READ_BY_TESTS), sorted(fixtures - set(_MARKDOWN_READ_BY_TESTS))


def _market_store_section() -> str:
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    return text.split("## The market store (`market/`)", 1)[1].split("\n## ", 1)[0]


def test_the_market_store_section_states_the_versions_and_kinds_the_code_owns():
    """#206: the ops schema version, each serving kind and its serving schema version, as rcdata has them."""
    from revenuechaser.rcdata import ops, serving
    section = _market_store_section()
    assert f"ops schema version `{ops.OPS_SCHEMA_VERSION}`" in section
    for kind, version in serving.SERVING_SCHEMA_VERSION.items():
        assert f"`{kind}` (serving schema version `{version}`)" in section, kind
    kinds = re.search(r"Serving kinds: (.+)\.", section)
    assert kinds and set(re.findall(r"`([a-z_]+)`", kinds.group(1))) == set(serving.KINDS)


def test_the_market_store_section_names_every_ops_table_root_and_cap():
    from revenuechaser.rcdata import backup, caps, ops
    section = _market_store_section()
    for table in ops.TABLES:
        assert f"`{table}`" in section, table
    for name in ("RC_MARKET_DIR", "RC_MARKET_RAW_DIR", "RAW_STORE_BACKUP_DIR", backup.MANIFEST_NAME,
                 f"`{backup.ROOT}/"):
        assert name in section, name
    flat = " ".join(section.split())
    for provider, cap in caps.DAY_CAPS.items():
        assert f"{provider} {cap:,}" in flat, provider
    assert "uw" not in caps.DAY_CAPS and "UW has none (owner-removed avo 2026-11-10)" in flat
    units = {1.0: "a second", 60.0: "a minute", 3_600.0: "an hour"}
    for provider, (limit, window) in caps.WINDOWS.items():
        assert f"{provider} {limit:,} {units[window]}" in flat, provider
    assert f"newest {backup.KEEP}" in section
    for table in sorted(backup.OPS_BACKUP_TABLES):
        assert f"`{table}`" in section, table


def test_data_architecture_names_the_builder_units_and_their_times():
    """PR 2: the builder service's unit names, schedule and limits are the registry's (core/automations.py)."""
    from revenuechaser.core import automations
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    for name in ("RC-Build", "RC-Backup-Weekly"):
        e = automations.entry(name)
        assert f"unit `{e.unit}`" in text, f"docs/data_architecture.md does not name the unit {e.unit}"
        limit = e.settings.limit_minutes
        assert (f"{limit} min limit" if limit is not None else "no time limit") in text
    assert automations.entry("RC-Build").unit == automations.BUILDER_UNIT == "life-rc-builder"
    assert automations.entry("RC-Backup-Weekly").unit == automations.BACKUP_WEEKLY_UNIT == "life-rc-backup-weekly"


def test_data_health_states_the_new_section_limits_the_code_owns():
    """PR 2: the cycle lengths, the backup warning, the backfill confirm threshold and the handle rule."""
    from revenuechaser.module_settings import newdata, report
    text = (_REPO / "docs" / "data_health.md").read_text(encoding="utf-8")
    section = text[text.index('### 2.0 The "New data system" section'):text.index("### 2.1 The summary tiles")]
    assert f"for {newdata.CYCLE_DAYS['weekly']} days" in section
    assert f"monthly one for {newdata.CYCLE_DAYS['monthly']}" in section
    assert f"past {newdata.BACKUP_WARN_DAYS} days" in section
    assert f"over {report.ND_BACKFILL_CONFIRM_OVER:,}" in section
    assert f"over {newdata.RETIREMENT_DAYS} days" in section
    assert f"SPX expiry-strike {newdata.COVERAGE_TARGET['uw/spot_expiry_strike']:.0%}" in section
    assert "`rcdata.serving.open_read(kind)`" in section and "No connection is cached" in section
    assert f"`{newdata.RETENTION_ENV}`" in section and f"`{newdata.RETENTION_ROW}`" in section


def test_data_architecture_states_the_spx_gamma_store_reads_the_code_owns():
    """PR 3: the market-store section says how SPX Gamma reads it; the lags and the requester are the code's."""
    from revenuechaser.app import runners
    from revenuechaser.module_spx_gamma import store_reads
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("**The first board on it: SPX Gamma"):].split("\n\n")[0].replace("\n", " ")
    for kind in ("vix", "cot"):
        assert f"inside {store_reads.MAX_LAG[kind]} sessions" in section, kind
    assert f"Tuesday + {store_reads.RELEASE_DAYS} days" in section
    # #330: the board reads through the needs layer, judged against the rendered day; the needs are its READS.
    from revenuechaser import module_spx_gamma
    assert "`needs.ask(need, as_of=day)`" in section
    for need in module_spx_gamma.READS:
        assert f"`{need}`" in section, need
    assert f"`requested_by` `{runners.SPX_REQUESTED_BY}`" in section
    for name in runners.SPX_BUILDER_DATASETS:
        assert f"`{name}`" in section


def test_data_retrieval_says_spx_gamma_reads_through_the_needs_layer():
    """#330: the Refresh bullet names the path the code takes, judged against the rendered day."""
    text = (_REPO / "docs" / "data_retrieval.md").read_text(encoding="utf-8")
    bullet = text[text.index("- **SPX Gamma's `?refresh=1` is its own.**"):].split("\n- ")[0].replace("\n", " ")
    assert "`needs.ask(..., as_of=day)`" in bullet and "over `rcdata.read`" not in bullet


def test_the_spine_section_states_what_the_code_owns():
    """PR 5: the spine's datasets, tables, views, tier rule version, issue kinds and the flag, as the code has them."""
    from revenuechaser.rcdata.build import DATASETS
    from revenuechaser.rcdata.build.spine import KIND, security, tier, views
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("### The identity spine (`spine.duckdb`, PR 5)"):text.index("## Migration")]
    for name, ds in DATASETS.items():
        if ds.kind == KIND:
            assert f"| `{name}` |" in section, name
    for table in security.TABLES:
        assert f"| `{table}` |" in section, table
    for view in views.VIEWS:
        assert f"`{view}`" in section, view
    for kind in security.ISSUE_KINDS:
        assert f"`{kind}`" in section, kind
    assert f"**Tier rule v{tier.VERSION}**" in section
    assert "RC_UNIVERSE_SOURCE=" not in section                             # the switch went with #642 PR 6


def test_the_prices_section_states_what_the_code_owns():
    """PR 7 (G2): the prices store's datasets, tables, views, issue kinds and the numbers its rules use."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import caps, read
    from revenuechaser.rcdata.build import DATASETS
    from revenuechaser.rcdata.build.prices import KIND, actions, bars, floats, serving, wrds_history
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("### The prices store (`prices.duckdb` in `RC_MARKET_DIR`, PR 7)"):text.index("## Migration")]
    for name, ds in DATASETS.items():
        if ds.kind == KIND:
            assert f"| `{name}` |" in section, name
    for table in serving.TABLES:
        assert f"| `{table}` |" in section, table
    for view in ("price_bars_daily", "price_actions", "index_levels_daily"):
        assert f"`{view}`" in section, view
    for kind in serving.ISSUE_KINDS:
        assert f"`{kind}`" in section, kind
    assert f"the last {bars.WINDOW} complete sessions" in section and f"{bars.CHUNK} symbols a request" in section
    assert f"from {actions.LOOKBACK.days} days back to {actions.AHEAD.days} days ahead" in section
    # avo 23 Nov 2026 (#1473): Yahoo's float asks every Tier A name, with no pause or window of ours
    assert not hasattr(floats, "SLICE") and not hasattr(floats, "INTERVAL_S")
    assert "every Tier A name a run, not paced" in section
    assert f"{serving.GAP_FACTOR} times" in section and f"at most {serving.CLOSE_BEFORE_DAYS} days" in section
    assert f"over {serving.FLOAT_OVER} times" in section and f"{serving.FLOAT_DISAGREE:.0%} apart" in section
    assert f"`comp.secd` from {wrds_history.START_YEAR}" in section
    assert f"`crsp.dsf_v2` per year to {wrds_history.CRSP_LAST_YEAR}" in section
    assert "wrds" not in caps.DAY_CAPS and "`wrds` has no day cap" in section
    words = {1: "one", 2: "two", 3: "three"}
    assert f"the last {words[wrds_history.REFRESH_YEARS]} years again" in " ".join(section.split())
    assert (f"only once its partition is {wrds_history.OLDER_YEAR_REFRESH_DAYS} days old"
            in " ".join(section.split()))
    assert f"{newdata.COVERAGE_TARGET['alpaca/bars']:.0%}" in section
    assert f"at most {read.LATEST_WITHIN_DAYS} days before the store's newest session" in " ".join(section.split())
    assert f"each at its newest cap at most {serving.ISSUER_WITHIN_DAYS} days old" in section
    assert f"`sharesOutstanding` more than {serving.SHARES_DISAGREE:.0%} apart" in " ".join(section.split())


def test_the_ownership_section_states_what_the_code_owns():
    """PR 16: the ownership store's datasets, served tables, views and build issue kinds, as the code has them."""
    from revenuechaser.rcdata.build import DATASETS
    from revenuechaser.rcdata.build.ownership import KIND, serve
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("### The ownership store (`ownership.duckdb`, PR 16)"):text.index("## Migration")]
    for name, ds in DATASETS.items():
        if ds.kind == KIND:
            assert f"| `{name}` |" in section, name
            for table in ds.tables:
                assert f"| `{table}` |" in section, table
    for view in serve.VIEWS:
        assert f"`{view}`" in section, view
    for kind in serve.ISSUE_KINDS:
        assert f"`{kind}`" in section, kind


def test_the_fundamentals_section_states_what_the_code_owns():
    """PR 12: the fundamentals layer's datasets and cadences, served tables, views, issue kinds, flag, attended
    command and read API, as the code has them."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata.build import DATASETS
    from revenuechaser.rcdata.build.fundamentals import KIND, tables
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("### Fundamentals (`fundamentals.duckdb`, PR 12)"):text.index("## Migration")]
    for name, ds in DATASETS.items():
        if ds.kind == KIND:
            cadence = ds.cadence + (", attended" if getattr(ds, "attended", False) else "")
            assert f"| `{name}` | {cadence} |" in section, name
    for table in tables.TABLES:
        assert f"| `{table}` |" in section, table
    for view in tables.VIEWS:
        assert f"`{view}`" in section, view
    for kind in tables.ISSUE_KINDS:
        assert f"`{kind}`" in section, kind
    # #1361: no fundamentals dataset is attended any more, so the kind has no attended command. What the section
    # must still carry is the by-hand whole-build line, because the monthly snapshot is ``whole_build_by_hand``.
    assert newdata.attended_command(KIND) is None
    flat = section.replace("\n", " ")
    assert "python -m revenuechaser.rcdata.build backfill wrds/fundq wrds/funda" in flat
    for fn in ("statements", "earnings_events", "estimates", "filing_text", "segments", "customers", "peers",
               "recommendation", "revisions", "statements_many", "fundamental_companies", "filing_items", "filing_texts",
               "customer_shares", "segments_many"):
        assert f"`rcdata.read.{fn}(" in section, fn
    assert "RC_FUNDAMENTALS_SOURCE" not in section        # G6's switch went with #642 PR 6
    assert "uw/financials" not in section                # the dataset went with #659 (avo: "sil")
    health = (_REPO / "docs" / "data_health.md").read_text(encoding="utf-8")
    for name in newdata.WRDS_DIFFERENCE:
        assert f"`{name}`" in health, name


def test_the_options_section_states_what_the_code_owns():
    """G8: the options data's datasets, tables, window, page sizes, pacing, call arithmetic and retention rule."""
    from revenuechaser.rcdata import caps, retention
    from revenuechaser.rcdata.build import DATASETS, options
    from revenuechaser.rcdata.build.options import ibkr_iv, tables, uw, uw_screener
    text = (_REPO / "docs" / "data_architecture.md").read_text(encoding="utf-8")
    section = text[text.index("### The options data (`options.duckdb`, G8)"):text.index("## Migration")]
    flat = " ".join(section.split())
    for name, ds in DATASETS.items():
        if ds.kind == options.KIND:
            assert f"`{name}`" in section, name
    for table in tables.TABLES:
        assert f"| `{table}` |" in section, table
    assert f"the last {tables.EOD_SESSIONS} sessions" in flat
    assert f"after {uw.RUN_BUDGET_S // 60} minutes" in flat and f"next {uw_screener.DAYS_AHEAD} days" in flat
    assert f"`option-contracts` ({uw.PAGE_LIMIT} a page)" in flat
    assert f"{uw_screener.SCREENER_BATCH} names a call" in flat and f"{uw_screener.CALENDAR_LIMIT} a page" in flat
    assert f"{ibkr_iv.PER_MINUTE} requests a minute, one at a time: politeness, not a provider limit" in flat
    assert (f"A list name is {options.LIST_CALLS} calls plus {options.EXPIRY_CALLS} per expiry" in flat
            and f"an earnings-set name {options.EARNINGS_CALLS}" in flat)
    for n, words in ((0, "with SPX alone"), (100, "with 100 list names"), (500, "with 500")):
        assert f"{options.uw_calls_a_session(n):,} calls {words}" in flat or \
            f"{options.uw_calls_a_session(n):,} {words}" in flat, n
    assert "uw" not in caps.DAY_CAPS and "UW has no day cap since avo removed it on 2026-11-10" in flat
    assert f"`{retention.ENV}`" in section and f"`{retention.ROW}`" in section


def test_data_health_states_the_control_boards_values_the_code_owns():
    """Design v28: the control board's thresholds, its fill switch and its one read route, as the code has them."""
    from revenuechaser.module_settings import control, control_render, newdata
    from revenuechaser.rcdata.needs import screen
    text = (_REPO / "docs" / "data_health.md").read_text(encoding="utf-8")
    section = text[text.index("### 2.0a The control board"):text.index('### 2.0 The "New data system" section')]
    assert f"silent for over {control.BUILDER_SILENT_MINUTES} minutes" in section
    assert f"{control.CAP_WARN:.0%} of its day cap" in section and f"{control.CAP_BAD:.0%}" in section
    assert f"older than {control_render.STALE_MINUTES} minutes" in section
    assert f"`{screen.FILL_ENV}`" in section
    assert f"`GET {control_render.ROUTES['sample']}<table>`" in section
    assert f"{newdata.SAMPLE_ROWS} rows" in section


def test_data_health_states_the_news_tape_values_the_code_owns():
    """#727: the listener's beat, its re-ask interval and the card's staleness, as the code has them."""
    from revenuechaser.module_news import tape, tape_state
    text = (_REPO / "docs" / "data_health.md").read_text(encoding="utf-8")
    section = " ".join(text[text.index("### 3.2a IBKR news feeds"):text.index("### 3.3 Backups")].split())
    assert f"with its {tape.TRIGGER_S // 60}-minute trigger" in section
    assert f"asked again (every {tape.RESUB_S // 60} minutes)" in section
    assert f"A record older than {tape_state.STALE_MINUTES} minutes" in section


def test_the_metrics_table_in_data_health_matches_the_code():
    """#527 plan B1: the /metrics names are a contract with the Grafana boards; the doc lists exactly the code's."""
    from revenuechaser.module_settings import metrics
    text = (_REPO / "docs" / "data_health.md").read_text(encoding="utf-8")
    section = text.split("## 9. Live in Grafana", 1)[1]
    listed = re.findall(r"^\| `(rc_[a-z0-9_]+)` \|", section, flags=re.M)   # names may hold digits: rc_price_revisions_30d
    assert listed == list(metrics.HELP), "docs/data_health.md section 9 and module_settings/metrics.HELP differ"


def test_r6_doc_states_the_calibrated_rate_thresholds_and_the_measurement():
    """``docs/module_earnings_radar/r6_macro.md``'s |β| table states values ``core/config`` owns (#635).

    The doc said "> 4 veto / > 2 reason" while the constants were recalibrated to the beta's measured scale,
    which is the drift #134 is about: a reader takes the table for the contract. The percentiles the cuts were
    set from have to be in the doc too — a threshold whose measurement is not written down cannot be judged or
    re-taken (#1250).
    """
    text = (_REPO / "docs" / "module_earnings_radar" / "r6_macro.md").read_text(encoding="utf-8")
    # The warning names a rate event only on an overlap and a non-noisy beta (rule6_macro.py).
    warn = re.search(r"\| > ([\d.]+) \| warning \(reason\) `extreme rate sensitivity`; it \*\*names the rate event\*\*"
                     r" \(FOMC/CPI\) when one overlaps the print ±1 trading day and the beta is not noisy \(`\\\|t\\\| ≥ 2`\)", text)
    high = re.search(r"\| > ([\d.]+) \| reason only", text)
    assert warn and high, "r6_macro.md no longer states the |beta| thresholds in its table"
    assert float(warn.group(1)) == config.R6_RATE_VETO
    assert float(high.group(1)) == config.R6_RATE_HIGH
    for figure in ("median 14.1", "p75 22.0", "p90 26.7"):
        assert figure in text, f"r6_macro.md no longer states the measured {figure}"


def test_llm_spend_doc_states_the_day_cap_and_the_measured_price_the_code_owns():
    """#166: the default day cap and the measured cost a call are money, so a stale doc misleads about money.

    The measured figure names its pilot in the doc as well: ``rcdata/caps.py``'s rule is that a number states
    where it came from, and a price with no measurement behind it cannot be judged or re-taken.
    """
    from revenuechaser.core import llm_prices, llm_spend
    text = (_REPO / "docs" / "llm_spend.md").read_text(encoding="utf-8")
    assert f"**{llm_spend.DEFAULT_DAY_CAP_USD} USD a New York day**" in text
    assert f"`{llm_spend.CAP_ENV}`" in text and f"`{llm_spend.ENV}=0`" in text
    per_call = llm_prices.MEASURED_USD_PER_CALL["deepseek-v4-flash"]
    assert f"`{per_call}` USD for `deepseek-v4-flash`" in text
    assert "400 names, 668 calls" in text, "the measured figure no longer names what measured it"
