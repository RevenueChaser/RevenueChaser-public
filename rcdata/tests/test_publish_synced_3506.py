"""A raw or Parquet file is on the disk before it gets its name (#3506): a power cut shortly after the rename left a
new name with nothing in it, and an empty file counts as fetched. One case per place that renames by itself."""
from __future__ import annotations

import gzip
import io
import os
import zipfile
from pathlib import Path

import duckdb
import pytest

from revenuechaser.core import edgar_docs
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import thetadata_far_contracts as fc
from revenuechaser.rcdata.build.ownership import gleif, nport, sec
from revenuechaser.rcdata.build.spine import wrds_worker

from . import test_options_thetadata_far_contracts as far
from .test_options_thetadata_far_contracts import env  # noqa: F401 - its autouse ThetaData world


@pytest.fixture
def renames(monkeypatch) -> dict[str, bool]:
    """Every renamed file by its new name: were all its bytes synced before the rename?"""
    out: dict[str, bool] = {}
    seen: dict[int, int] = {}                      # inode -> the size that reached the disk
    fsync, replace = os.fsync, os.replace

    def _fsync(fd):
        fsync(fd)
        seen[os.fstat(fd).st_ino] = os.fstat(fd).st_size

    def _replace(src, dst, **kw):
        stat = os.stat(src)
        out[Path(dst).name] = seen.get(stat.st_ino) == stat.st_size
        replace(src, dst, **kw)

    monkeypatch.setattr(os, "fsync", _fsync)
    monkeypatch.setattr(os, "replace", _replace)
    return out


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.csv", "a,b\n")
    return buf.getvalue()


def _ctx(name: str) -> base.RunContext:
    return base.RunContext(run_id="r1", dataset=name, sleep=lambda s: None)


def test_the_shared_writers_sync_before_the_rename(renames, tmp_path):
    raw = base.write_raw(tmp_path / "x.csv.gz", b"a,b")
    base.write_raw_json(base.meta_path(raw), {"url": "u"})
    base.write_raw(tmp_path / "empty", b"")         # empty on purpose: a provider's "no data" answer
    with duckdb.connect() as con:
        base.write_parquet(con, "SELECT 1 AS a", tmp_path / "part-0.parquet")
    assert renames == {"x.csv.gz": True, "x.csv.gz.meta.json": True, "empty": True, "part-0.parquet": True}
    assert base.read_raw(raw) == b"a,b" and not list(tmp_path.glob("*.tmp"))


def test_a_streamed_zip_is_synced_before_the_rename(renames, http_mock):
    http_mock.add("zips.test", _zip())
    got = gleif.GleifLei()._download(_ctx(gleif.NAME), "isin-lei.zip", "https://zips.test/isin-lei.zip")
    ctx = _ctx(nport.NAME)
    held = nport._download(ctx, sec.Pacer(ctx, shared=lambda: True), "2026q3_nport.zip", "https://zips.test/q3.zip")
    assert renames["isin-lei.zip"] is True and renames["2026q3_nport.zip"] is True
    assert got.read_bytes() == held.read_bytes() == _zip()


def test_an_evenings_thetadata_answers_are_synced_before_the_rename(renames, monkeypatch):
    far._evening(monkeypatch, far.D)
    with far._ctx(far._handler(far.D)[0]) as ctx:
        fc.DATASET.fetch(ctx, far.D)
    for path in (fc.answer_path(far.D, "oi"), fc.answer_path(far.D, "eod"), fc.done_path(far.D)):
        assert renames[path.name] is True, path.name


def test_a_filing_the_value_chain_keeps_is_synced_before_the_rename(renames):
    edgar_docs.write_html("1", "0000000001-26-000001", "<p>x</p>")
    assert renames == {"0000000001-26-000001.html.gz": True}
    assert edgar_docs.exists("1", "0000000001-26-000001")


def test_the_wrds_worker_syncs_by_itself(renames, tmp_path):
    """It runs without this package, so it cannot use ``base.publish``."""
    class Con:
        def raw_sql(self, sql, chunksize=None, return_iter=False):
            return iter([[{"GVKEY": "001"}]])

    assert wrds_worker._write(Con(), "SELECT 1", str(tmp_path / "a.jsonl.gz")) == 1
    assert renames == {"a.jsonl.gz": True}
    assert gzip.open(tmp_path / "a.jsonl.gz", "rt").read() == '{"gvkey": "001"}\n'
