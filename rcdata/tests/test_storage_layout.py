"""The per-DuckDB storage layout: ``<RC_STORAGE_DIR>/<kind>/{raw,parquet}/<provider>/<dataset>`` (avo 9 Dec 2026).

One resolver (``base.dataset_dir``) places every dataset folder; manifest keys stay the logical
``<provider>/<dataset>/...`` whatever the layout, so moving the folders makes no kind build whole.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from revenuechaser.core import config
from revenuechaser.rcdata import backup
from revenuechaser.rcdata.build import DATASETS, base, dirty


@pytest.fixture
def storage(tmp_path, monkeypatch):
    root = tmp_path / "storage"
    monkeypatch.setattr(config, "STORAGE_DIR", root)
    return root


def test_a_listed_folder_resolves_under_its_kind(storage):
    assert base.dataset_dir("sec/13f", "parquet") == storage / "ownership" / "parquet" / "sec" / "13f"
    assert base.dataset_dir("wrds/prices", "raw") == storage / "prices" / "raw" / "wrds" / "prices"
    assert (base.dataset_dir("sec_forms/cutter-2-edgartools-9.9.9", "raw")
            == storage / "sec_forms" / "raw" / "sec_forms" / "cutter-2-edgartools-9.9.9"), "a new version folder too"


@pytest.mark.parametrize("name", ["uw/option_list", "sec/daily_index", "finnhub/ipo_calendar", "ibkr/news_tape",
                                  "never/heard_of", "market_series"])
def test_a_folder_that_did_not_move_stays_under_the_old_root(storage, name):
    assert base.dataset_dir(name, "raw") == base.raw_root() / name
    assert base.dataset_dir(name, "parquet") == base.parquet_root() / name


def test_without_a_storage_root_every_folder_is_under_the_old_root():
    assert config.STORAGE_DIR is None, "the suite never inherits the server's root"
    assert base.dataset_dir("sec/13f", "parquet") == base.parquet_root() / "sec" / "13f"


def test_an_unknown_layer_is_refused(storage):
    with pytest.raises(ValueError):
        base.dataset_dir("sec/13f", "storage_raw")


def test_the_map_agrees_with_the_registry():
    wrong = {n: (d.kind, base.STORAGE_KIND[n]) for n, d in DATASETS.items()
             if n in base.STORAGE_KIND and d.kind != base.STORAGE_KIND[n]}
    assert not wrong, "a dataset's folder sits under the kind that builds it"


#: The datasets that stage no folder of their own: each builds its served tables from the other datasets' Parquet.
NO_FOLDER = {"market_series", "spine/security", "prices/serving", "fundamentals/tables", "ownership/serve",
             "delisted/serving"}


def _listed(name, names):
    return name in names or name.partition("/")[0] + "/*" in names


def test_every_dataset_is_placed_on_purpose():
    """A new dataset is in the map, in ``NOT_MOVED`` or stages nothing: it never lands on the old root unseen."""
    unplaced = sorted(n for n in DATASETS
                      if not (_listed(n, base.STORAGE_KIND) or _listed(n, base.NOT_MOVED) or n in NO_FOLDER))
    assert not unplaced, "give each a line in base._STORAGE_FOLDERS or base.NOT_MOVED"
    both = sorted(n for n in base.STORAGE_KIND if _listed(n, base.NOT_MOVED))
    assert not both, "a folder is moved or not moved, never both"
    for name in ("ibkr/spx_chain", "ibkr/earnings_straddle"):
        assert base.STORAGE_KIND[name] == DATASETS[name].kind == "options"


def test_a_storage_root_inside_the_old_roots_is_refused(monkeypatch):
    monkeypatch.setenv("RC_STORAGE_DIR", str(base.parquet_root() / "storage"))
    with pytest.raises(ValueError):
        config._storage_root()
    monkeypatch.setenv("RC_STORAGE_DIR", str(base.parquet_root().parent / "storage"))
    assert config._storage_root() == (base.parquet_root().parent / "storage").resolve(), "beside them is fine"


def test_the_root_walk_finds_a_folder_a_pattern_line_covers(storage):
    part = _part(storage / "sec_forms" / "parquet" / "sec_forms" / "cutter-9")
    assert part in dirty.changed_partitions(None), "``sec_forms/*`` names no folder: the walk reads the disk"


def _part(folder, mtime=1_700_000_000):
    path = folder / "quarter=2026Q3" / "part-0.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really parquet")
    os.utime(path, (mtime, mtime))
    return path


def test_manifest_keys_are_the_same_before_and_after_the_move(storage, monkeypatch):
    ds = SimpleNamespace(name="sec/13f", parquet_reads=("wrds/sec_idhist",))
    monkeypatch.setattr(config, "STORAGE_DIR", None)
    old = [_part(base.parquet_root() / "sec" / "13f"), _part(base.parquet_root() / "wrds" / "sec_idhist")]
    before = dirty.scan([ds])
    assert list(before) == ["sec/13f/quarter=2026Q3/part-0.parquet", "wrds/sec_idhist/quarter=2026Q3/part-0.parquet"]

    monkeypatch.setattr(config, "STORAGE_DIR", storage)             # the folders move, a link stays at the old path
    for path, kind in zip(old, ("ownership", "spine")):
        folder = path.parent.parent
        new = storage / kind / "parquet" / folder.parent.name / folder.name
        new.parent.mkdir(parents=True)
        folder.rename(new)
        folder.symlink_to(new, target_is_directory=True)
    assert dirty.scan([ds]) == before, "same keys, sizes and mtimes: nothing reads as changed"
    assert all(base.logical_key(p) in before for p in old), "a path through the old link has the same key"
    assert base.dataset_dir(next(iter(before)), "parquet").is_file(), "and a key resolves back to its file"


def test_the_uw_backup_finds_a_dataset_behind_a_link(storage, monkeypatch):
    """A walk from ``raw/uw`` does not descend a link: the copy would find no file and the kept copies age out."""
    real = storage / "options" / "raw" / "uw" / "option_list"
    (real / "2026-11-20").mkdir(parents=True)
    (real / "2026-11-20" / "list.json.gz").write_bytes(b"a")
    uw = base.raw_root() / "uw"
    uw.mkdir(parents=True)
    (uw / "option_list").symlink_to(real, target_is_directory=True)
    assert [rel.as_posix() for rel, _ in backup._source_files("uw", uw)] == ["option_list/2026-11-20/list.json.gz"]

    (uw / "option_list").unlink()                                   # the link is gone, the map names the folder
    monkeypatch.setitem(base.STORAGE_KIND, "uw/option_list", "options")
    assert [rel.as_posix() for rel, _ in backup._source_files("uw", uw)] == ["option_list/2026-11-20/list.json.gz"]
