"""F31 (avo, 5 Dec 2026): once ownership schema 8 labelled the 13F filers itself, the ``uw/institutions`` dataset and
its code were removed; its last snapshots stay as frozen Parquet, served by ``ownership/serve`` into the same two
tables, and their tags stay the ``uw/frozen`` origin of ``sec13f_filer_type``."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from revenuechaser.rcdata.build import DATASETS
from revenuechaser.rcdata.build.ownership import serve, uw_frozen

from revenuechaser.rcdata.build.ownership import sec

from . import ownership_fixture as ox
from . import uw_frozen_fixture
from .ownership_serve_world import _f, _h, _serve, _served, _thirteen_f


def _world(monkeypatch, http_mock) -> None:
    """One 13F filer on one filing day, so ``ownership/serve`` has a quarter to derive."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")

BUILD = Path(serve.__file__).resolve().parents[1]


def test_no_dataset_reads_uws_institution_list_any_more():
    assert "uw/institutions" not in DATASETS
    asks = [p.relative_to(BUILD).as_posix() for p in BUILD.rglob("*.py") if '"/institutions"' in p.read_text()]
    assert asks == []


def test_serve_loads_every_frozen_snapshot_with_the_source_that_read_it(monkeypatch, http_mock):
    _world(monkeypatch, http_mock)
    uw_frozen_fixture.write_snapshot(date(2026, 9, 5), [{"cik": "4000001", "name": "OLD", "tags": ["energy"]}])
    uw_frozen_fixture.write_snapshot(date(2026, 11, 12), [
        {"cik": "4000001", "name": "MANAGER", "tags": ["value_investor", "energy"]},
        {"cik": "4000002", "name": "HEIR", "tags": [],
         "succession": {"predecessors": [{"cik": "4000003", "name": "GONE", "effective_report_date": "2026-09-30"}]}}])
    assert _serve(day="2026-11-20").get("result") in ("changed", "unchanged")
    assert _served("SELECT snapshot_date, cik, tags, source FROM uw_institution ORDER BY 1, 2") == [
        (date(2026, 9, 5), "0004000001", ["energy"], "uw/institutions"),
        (date(2026, 11, 12), "0004000001", ["energy", "value_investor"], "uw/institutions"),
        (date(2026, 11, 12), "0004000002", [], "uw/institutions")]
    assert _served("SELECT predecessor_cik, successor_cik, effective_report_date, source "
                   "FROM uw_institution_succession") == [
        ("0004000003", "0004000002", date(2026, 9, 30), "uw/institutions")]
    assert _served("SELECT cik, tag, origin FROM sec13f_filer_type WHERE origin = 'uw/frozen' ORDER BY tag") == [
        ("4000001", "energy", "uw/frozen"), ("4000001", "value_investor", "uw/frozen")]


def test_with_no_frozen_snapshot_the_tables_are_there_and_empty(monkeypatch, http_mock):
    _world(monkeypatch, http_mock)
    assert _serve(day="2026-11-20").get("result") in ("changed", "unchanged")
    assert _served(f"SELECT count(*) FROM {uw_frozen.TABLE}") == [(0,)]
    assert _served(f"SELECT count(*) FROM {uw_frozen.SUCCESSION_TABLE}") == [(0,)]
