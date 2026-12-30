"""scripts/trial_build.py: the fundamentals store built with the old and the new code, and compared (#3297). The company's
figures are invented; the case is Exxon Mobil's new SEC number, whose older years come from the old one (#749)."""
from __future__ import annotations

import csv
import errno
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest

from revenuechaser.core import config, job_lock
from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base, dirty
from revenuechaser.rcdata.build.fundamentals import common, companyfacts
from revenuechaser.scripts import sec_count
from revenuechaser.scripts import trial_build as mod

from . import fund_fixture as fx
from .test_fund_predecessor_cik import XOM_NEW, sec  # noqa: F401  (a fixture)

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def live(sec, monkeypatch):  # noqa: F811
    """A live store with the company in it."""
    monkeypatch.setenv("RC_STORE_DIR", str(config.DATA_DIR))
    assert fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")["result"] == "changed"


def _tree_that_forgets_the_old_number(root: Path) -> Path:
    """The code of this checkout with one mistake in ``tables.py``: the old number's years are not joined."""
    tree = root / "revenuechaser"
    shutil.copytree(_REPO, tree, ignore=shutil.ignore_patterns(".*", "tests", "v2", "android", "node_modules", "docs", "__pycache__"))
    with open(tree / "rcdata/build/fundamentals/tables.py", "a", encoding="utf-8") as code:
        code.write("\n\ndef _predecessor_facts(con, ciks=None):\n    return 0\n")
    return root


def _run(monkeypatch, out: Path, after: Path, *options: str, sides: str = "ba") -> int:
    """The command, with this checkout as BEFORE and the code in ``after`` as AFTER."""
    monkeypatch.setattr(sec_count, "commit", lambda repo, name: name * 40)
    monkeypatch.setattr(sec_count, "unpack", lambda repo, sha, work: _REPO.parent if sha[0] == "b" else after)
    return mod.main([*sides, "--out", str(out), *options])


def _files() -> dict:
    """The serving files and the Parquet, each by its identity: a replaced or rewritten file shows."""
    paths = [*Path(config.MARKET_DIR).glob("*.duckdb"), *(p for p in base.parquet_root().rglob("*") if p.is_file())]
    return {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_size) for p in paths}


def test_a_mistake_in_the_new_code_is_listed_and_nothing_live_is_touched(live, tmp_path, monkeypatch, capfd):
    before, out = _files(), tmp_path / "out"
    assert _run(monkeypatch, out, _tree_that_forgets_the_old_number(tmp_path / "new")) == 0
    last = capfd.readouterr().out.splitlines()[-1]
    assert last.startswith(f"Live check: {'a' * 40}, trial build of 2 companies, 0 changed, ") and "(against bbbbbbbbb)" in last
    with open(out / "facts.csv", encoding="utf-8", newline="") as f:
        lost = {(r["cik"], r["field"], r["period_end"], r["before"]) for r in csv.DictReader(f) if r["kind"] == "lost"}
    assert {(XOM_NEW, "revenue", "2023-12-31", "200.0"), (XOM_NEW, "revenue", "2024-12-31", "300.0"),
            (XOM_NEW, "net_income", "2024-12-31", "50.0")} <= lost and {cik for cik, *_ in lost} == {XOM_NEW}
    assert (out / "fundamental_fact.csv").exists()
    assert _files() == before and not [p for p in out.iterdir() if p.is_dir()]


def test_the_same_code_twice_differs_nowhere_and_a_run_without_the_live_file_gives_no_line(live, tmp_path, monkeypatch, capfd):
    out = tmp_path / "out"
    assert _run(monkeypatch, out, _REPO.parent, "--no-live") == 0
    said = capfd.readouterr().out
    assert "2 companies: 0 values changed, 0 new, 0 lost, 0 marked; 0 tables differ, 0 views redefined" in said
    assert "Live check:" not in said and [p.name for p in out.iterdir()] == ["facts.csv"]


def test_a_source_that_is_missing_stops_the_comparison(live, tmp_path, monkeypatch, capfd):
    shutil.rmtree(common.parquet_dir(companyfacts.NAME))
    with pytest.raises(SystemExit) as stop:
        _run(monkeypatch, tmp_path / "out", _REPO.parent)
    said = capfd.readouterr()
    assert stop.value.code == 2 and "fundamental_fact 0 of" in said.err and "Live check:" not in said.out


def test_nothing_starts_beside_another_build(live, tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(mod, "build_side", lambda *a: pytest.fail("a build was started"))
    with job_lock.acquire(base.BUILDER_LOCK) as got, pytest.raises(SystemExit) as stop:
        assert got
        _run(monkeypatch, tmp_path / "out", _REPO.parent)
    assert stop.value.code == 2 and "not started" in capfd.readouterr().err


def test_the_builders_lock_is_held_while_a_side_is_built(live, tmp_path, monkeypatch):
    def build_side(*args):
        with job_lock.acquire(base.BUILDER_LOCK) as got:
            assert not got
        raise sec_count.Stop("seen")
    monkeypatch.setattr(mod, "build_side", build_side)
    with pytest.raises(SystemExit):
        _run(monkeypatch, tmp_path / "out", _REPO.parent)
    with job_lock.acquire(base.BUILDER_LOCK) as got:
        assert got


def test_a_side_reaches_no_live_folder_and_not_the_servers_redis(tmp_path, monkeypatch):
    monkeypatch.setenv("RC_REDIS_URL", "redis://live")
    monkeypatch.setenv("RC_REDIS_NAMESPACE", "rc:ops:live")
    for name in ("RC_SERVING_PREV_DIR", "RC_DUCKDB_TEMP_DIR", "RC_TMP_DIR", "RC_TMP_HDD_DIR"):
        monkeypatch.setenv(name, "/live")
    seen = {}
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, env, **k: seen.update(env) or SimpleNamespace(returncode=1))
    work = tmp_path / "trial" / "before"
    work.mkdir(parents=True)
    with pytest.raises(SystemExit):
        mod.build_side(_REPO.parent, work.parent, work, "2026-12-30")
    assert (seen["RC_REDIS_URL"], seen["RC_REDIS_NAMESPACE"]) == ("", "")
    folders = {name: value for name, value in seen.items() if name in _folders()}
    assert len(folders) == 10 and all(Path(value).is_relative_to(work.parent) for value in folders.values()), folders


def _folders() -> set[str]:
    """Every setting that names a folder a build writes to or reads its input from."""
    return {"RC_STORE_DIR", "RC_CACHE_DIR", "RC_EDGAR_DOCS_DIR", "RC_MARKET_DIR", "RC_MARKET_RAW_DIR", "RC_SERVING_PREV_DIR",
            "RC_DUCKDB_TEMP_DIR", "RC_TMP_DIR", "RC_TMP_HDD_DIR", "TMPDIR"}


@pytest.mark.parametrize("wrong, said", [("no store folder", "RC_STORE_DIR not set"), ("one commit", "the same commit"),
                                         ("inside", "inside the live raw root")])
def test_a_wrong_start_is_refused_before_anything_is_built(live, tmp_path, monkeypatch, capfd, wrong, said):
    monkeypatch.setattr(mod, "build_side", lambda *a: pytest.fail("a build was started"))
    out = Path(config.MARKET_RAW_DIR) / "parquet" / "trial" if wrong == "inside" else tmp_path / "out"
    if wrong == "no store folder":
        monkeypatch.delenv("RC_STORE_DIR")
    with pytest.raises(SystemExit) as stop:
        _run(monkeypatch, out, _REPO.parent, sides="bb" if wrong == "one commit" else "ba")
    assert stop.value.code == 2 and said in capfd.readouterr().err


@pytest.mark.parametrize("dataset", [mod.DATASET, companyfacts.NAME])
def test_a_live_file_of_other_code_proves_nothing(live, tmp_path, monkeypatch, capfd, dataset):
    con = duckdb.connect(str(serving.live_path(mod.KIND)))
    con.execute(f"UPDATE {dirty.RULES_TABLE} SET fingerprint = 'other' WHERE dataset = ?", [dataset])
    con.close()
    with pytest.raises(SystemExit) as stop:
        _run(monkeypatch, tmp_path / "out", _REPO.parent)
    assert stop.value.code == 2 and f"was not built with BEFORE's code ({dataset})" in capfd.readouterr().err


def test_columns_types_and_views_that_change_are_named(tmp_path, capfd):
    for name, kind, view in (("old", "INTEGER", "SELECT 1 AS x"), ("new", "BIGINT", "SELECT 2 AS x")):
        con = duckdb.connect(str(tmp_path / f"{name}.duckdb"))
        con.execute("CREATE TABLE fundamental_fact (cik TEXT, field TEXT, period_type TEXT, period_end DATE, value DOUBLE, accn TEXT)")
        con.execute(f'CREATE TABLE fundamental_company (cik TEXT, "name" TEXT, entity_name TEXT, employees {kind})')
        con.execute(f"CREATE VIEW earnings_calendar AS {view}")
        con.close()
    with duckdb.connect() as con:
        for name in ("old", "new"):
            con.execute(f"ATTACH '{tmp_path / name}.duckdb' AS {name} (READ_ONLY)")
        n = mod.compare(con, tmp_path)
    said = capfd.readouterr().out
    assert (n["tables"], n["views"]) == (1, 1) and "of another type: employees" in said and "earnings_calendar" in said


def test_an_older_result_is_not_mixed_with_this_run(live, tmp_path, monkeypatch, capfd):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "facts.csv").touch()
    with pytest.raises(SystemExit):
        _run(monkeypatch, tmp_path / "out", _REPO.parent)
    assert "is not empty" in capfd.readouterr().err


def test_a_file_a_fetch_replaces_meanwhile_stays_as_it_was_for_both_sides(tmp_path):
    part = tmp_path / "live" / "sec" / "cik=1" / "part-0.parquet"
    part.parent.mkdir(parents=True)
    part.write_text("old", encoding="utf-8")
    mod.link_parquet(tmp_path / "live", tmp_path / "copy")
    (tmp_path / "next").write_text("new", encoding="utf-8")
    os.replace(tmp_path / "next", part)
    assert (tmp_path / "copy" / "sec" / "cik=1" / "part-0.parquet").read_text(encoding="utf-8") == "old"


def test_a_folder_on_another_disk_is_refused_in_words(tmp_path, monkeypatch, capfd):
    (tmp_path / "live").mkdir()
    (tmp_path / "live" / "a.parquet").touch()

    def other_disk(*_):
        raise OSError(errno.EXDEV, "cross-device link")
    monkeypatch.setattr(os, "link", other_disk)
    with pytest.raises(SystemExit):
        mod.link_parquet(tmp_path / "live", tmp_path / "copy")
    assert "choose another --out" in capfd.readouterr().err


def test_a_build_that_fails_stops_the_command(live, tmp_path, monkeypatch, capfd):
    broken = tmp_path / "new" / "revenuechaser"
    broken.mkdir(parents=True)
    with pytest.raises(SystemExit) as stop:
        _run(monkeypatch, tmp_path / "out", broken.parent)
    assert stop.value.code == 2 and "after: the store was not built" in capfd.readouterr().err
    assert serving.live_path(mod.KIND).exists()
