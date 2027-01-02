"""``gleif/lei`` (#1596, #1925): GLEIF's ISIN-LEI map, Level 1 golden copy and Relationship Record, bulk zips named
by two small JSON answers, streamed to raw, joined into one row per ISIN with the LEI's legal name, plus every
relationship record in ``parent.parquet``; served as the newest snapshot only; a file already held is not asked
again."""
from __future__ import annotations

import io
import json
import zipfile

import duckdb
import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import gleif

GOLD_HEAD = '"LEI","Entity.LegalName","Entity.LegalAddress.Country","Entity.EntityCategory","Entity.EntityStatus",' \
            '"Registration.RegistrationStatus"'
RR_HEAD = '"Relationship.StartNode.NodeID","Relationship.EndNode.NodeID","Relationship.RelationshipType",' \
          '"Relationship.RelationshipStatus","Registration.RegistrationStatus",' \
          '"Relationship.Period.1.startDate","Relationship.Period.1.endDate","Relationship.Period.1.periodType"'


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def _mapping(stamp: str) -> bytes:
    return json.dumps({"data": [{"attributes": {"fileName": f"isin-lei-{stamp}.zip",
                                                "downloadLink": f"https://mapping.gleif.test/{stamp}/download"}}]}).encode()


def _golden(day: str) -> bytes:
    return json.dumps({"data": {
        "lei2": {"publish_date": f"{day} 16:00:00", "full_file": {"csv": {
            "url": f"https://goldencopy.gleif.test/{day}-gleif-goldencopy-lei2-golden-copy.csv.zip"}}},
        "rr": {"publish_date": f"{day} 16:00:00", "full_file": {"csv": {
            "url": f"https://goldencopy.gleif.test/{day}-gleif-goldencopy-rr-golden-copy.csv.zip"}}}}}).encode()


@pytest.fixture
def src(monkeypatch, http_mock):
    monkeypatch.setattr(gleif, "MAPPING_URL", "https://mapping.gleif.test/api/v2/isin-lei")
    monkeypatch.setattr(gleif, "GOLDEN_URL", "https://goldencopy.gleif.test/api/latest")
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    http_mock.add("/api/v2/isin-lei", _mapping("20261203T081511"))
    http_mock.add("/api/latest", _golden("2026-12-03"))
    http_mock.add("/20261203T081511/download", _zip("lei-isin.csv", "LEI,ISIN\n"
                                                    "HWUPKR0MPOU8FGXBT394,US0378331005\n"
                                                    "HWUPKR0MPOU8FGXBT394,US0378331096\n"
                                                    "5493000IBP32UQZ0KL24,US29476L1070\n"))
    http_mock.add("lei2-golden-copy.csv.zip", _zip("lei2.csv", GOLD_HEAD + "\n"
                                                   '"HWUPKR0MPOU8FGXBT394","Apple Inc.","US","GENERAL","ACTIVE","ISSUED"\n'
                                                   '"5493000IBP32UQZ0KL24","VIVMARK RESIDENTIAL","US","GENERAL","ACTIVE",'
                                                   '"LAPSED"\n'
                                                   '"OTHERLEI000000000000","Not in the map","GB","GENERAL","ACTIVE",'
                                                   '"ISSUED"\n'))
    http_mock.add("rr-golden-copy.csv.zip", _zip("rr.csv", RR_HEAD + "\n"
                                                 '"CHILD000000000000001","PARENTDIR00000000001",'
                                                 '"IS_DIRECTLY_CONSOLIDATED_BY","INACTIVE","LAPSED",'
                                                 '"2010-01-01T00:00:00.000Z","2011-01-01T00:00:00.000Z",'
                                                 '"RELATIONSHIP_PERIOD"\n'
                                                 '"CHILD000000000000001","PARENTULT00000000001",'
                                                 '"IS_ULTIMATELY_CONSOLIDATED_BY","ACTIVE","ISSUED",'
                                                 '"2012-11-29T00:00:00.000Z","","RELATIONSHIP_PERIOD"\n'
                                                 '"CHILD000000000000002","PARENTULT00000000001",'
                                                 '"IS_ULTIMATELY_CONSOLIDATED_BY","ACTIVE","ISSUED",'
                                                 '"","",""\n'))
    return http_mock


def _run(day: str) -> dict:
    return base.run_request({"dataset": gleif.NAME, "params": {"as_of": day}}, sleep=lambda s: None)


def _served(sql: str) -> list[tuple]:
    with serving.open_read("ownership") as con:
        return con.execute(sql).fetchall()


def test_each_isin_gets_its_lei_and_that_entitys_legal_name(src):
    row = _run("2026-12-04")
    assert row["result"] == "changed" and row["source_as_of"] == "2026-12-03"
    assert _served(f"SELECT isin, lei, legal_name, registration_status, CAST(date AS TEXT) FROM {gleif.TABLE} "
                   "ORDER BY isin") == [
        ("US0378331005", "HWUPKR0MPOU8FGXBT394", "Apple Inc.", "ISSUED", "2026-12-03"),
        ("US0378331096", "HWUPKR0MPOU8FGXBT394", "Apple Inc.", "ISSUED", "2026-12-03"),
        ("US29476L1070", "5493000IBP32UQZ0KL24", "VIVMARK RESIDENTIAL", "LAPSED", "2026-12-03")]


def test_a_file_already_held_is_not_downloaded_again(src):
    _run("2026-12-04")
    src.requests.clear()
    _run("2026-12-05")
    assert [r for r in src.requests if "download" in str(r.url) or "golden-copy.csv" in str(r.url)] == []


def test_only_the_newest_snapshot_is_served(src):
    """A new week's map replaces the old one."""
    _run("2026-12-04")
    src.routes.insert(0, ("/api/latest", _golden("2026-12-10"), 200, {}))
    src.routes.insert(0, ("/api/v2/isin-lei", _mapping("20261210T081511"), 200, {}))
    src.add("/20261210T081511/download", _zip("lei-isin.csv", "LEI,ISIN\n"
                                              "HWUPKR0MPOU8FGXBT394,US0378331005\n"
                                              "HWUPKR0MPOU8FGXBT394,US0378331096\n"
                                              "5493000IBP32UQZ0KL24,US29476L1070\n"
                                              "HWUPKR0MPOU8FGXBT394,US0378331187\n"))
    _run("2026-12-11")
    assert _served(f"SELECT DISTINCT CAST(date AS TEXT) FROM {gleif.TABLE}") == [("2026-12-10",)]
    assert _served(f"SELECT count(*) FROM {gleif.TABLE}") == [(4,)]


def _week(src, stamp: str, day: str, isins: int) -> dict:
    """The run of a week whose list holds ``isins`` ISINs of one LEI."""
    src.routes.insert(0, ("/api/latest", _golden(day), 200, {}))
    src.routes.insert(0, ("/api/v2/isin-lei", _mapping(stamp), 200, {}))
    src.routes.insert(0, (f"/{stamp}/download", _zip("lei-isin.csv", "LEI,ISIN\n" + "".join(
        f"HWUPKR0MPOU8FGXBT394,US{i:010d}\n" for i in range(isins))), 200, {}))
    return _run(day)


def test_a_list_that_isins_left_is_served(src):
    """31 Dec 2026: GLEIF's list lost 2.8 % of its rows at the year's end, more than the swap guard's 1 %, and the
    refused swap held back every table of ``ownership``."""
    _week(src, "20261210T081511", "2026-12-10", 100)
    assert _week(src, "20261217T081511", "2026-12-17", 90)["result"] == "changed"
    assert _served(f"SELECT count(*), CAST(max(date) AS TEXT) FROM {gleif.TABLE}") == [(90, "2026-12-17")]


@pytest.mark.parametrize("isins", [89, 50, 0])
def test_an_incomplete_list_is_not_stored_and_the_last_one_stays(src, isins):
    _week(src, "20261210T081511", "2026-12-10", 100)
    row = _week(src, "20261217T081511", "2026-12-17", isins)
    assert row["result"] == "failed" and "of the last stored list" in json.dumps(row, default=str)
    assert not (gleif.parquet_dir() / "date=2026-12-17").exists()
    assert _served(f"SELECT count(*), CAST(max(date) AS TEXT) FROM {gleif.TABLE}") == [(100, "2026-12-10")]
    # the next run finds the files held and still fails, until a full list comes
    assert _run("2026-12-18")["result"] == "failed"
    assert _week(src, "20261224T081511", "2026-12-24", 100)["result"] == "changed"


def test_a_second_list_of_the_same_day_is_compared_with_the_first(src):
    _week(src, "20261210T081511", "2026-12-10", 100)
    assert _week(src, "20261211T081511", "2026-12-10", 50)["result"] == "failed"
    assert _served(f"SELECT count(*) FROM {gleif.TABLE}") == [(100,)]


def test_an_answer_that_is_not_a_zip_is_refused_and_not_kept(src):
    src.routes.insert(0, ("/20261203T081511/download", b"<html>busy</html>", 200, {}))
    row = _run("2026-12-04")
    assert row["result"] == "failed"
    assert not (gleif.raw_dir() / "isin-lei-20261203T081511.zip").exists()


def test_rr_url_names_the_relationship_record_csv_in_the_golden_answer():
    answer = json.loads(_golden("2026-12-03"))
    assert gleif.rr_url(answer) == (
        "2026-12-03-gleif-goldencopy-rr-golden-copy.csv.zip",
        "https://goldencopy.gleif.test/2026-12-03-gleif-goldencopy-rr-golden-copy.csv.zip")


def test_relationship_records_are_typed_into_parent_parquet_with_first_period_start_date(src):
    """#1925: every Relationship Record row is typed beside the ISIN map, the first period's start date as a DATE."""
    _run("2026-12-04")
    path = gleif.parquet_dir() / "date=2026-12-03" / "parent.parquet"
    assert path.exists()
    con = duckdb.connect()
    rows = con.execute(f"""
        SELECT child_lei, parent_lei, relationship_type, relationship_status, registration_status,
               CAST(start_date AS TEXT)
        FROM read_parquet('{path}') ORDER BY child_lei, relationship_type""").fetchall()
    con.close()
    assert rows == [
        ("CHILD000000000000001", "PARENTDIR00000000001", "IS_DIRECTLY_CONSOLIDATED_BY", "INACTIVE", "LAPSED",
         "2010-01-01"),
        ("CHILD000000000000001", "PARENTULT00000000001", "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED",
         "2012-11-29"),
        ("CHILD000000000000002", "PARENTULT00000000001", "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", None)]


def test_an_old_pair_without_rr_still_types_without_parent_parquet(src):
    """An older raw pair names only its ISIN and Level 1 zips: it types as before and writes no parent.parquet."""
    _run("2026-12-04")
    folder = gleif.parquet_dir() / "date=2026-12-03"
    parent = folder / "parent.parquet"
    pair = gleif.raw_dir() / "2026-12-03.pair.json"
    payload = base.read_raw_json(pair)
    payload.pop("rr")
    base.write_raw_json(pair, payload)
    parent.unlink()
    ctx = base.RunContext(run_id="r2", dataset=gleif.NAME)
    out = gleif.DATASET.to_parquet_all(ctx, [pair])
    assert folder / "part-0.parquet" in out and not parent.exists()


def test_a_downloaded_list_is_on_the_disk_before_it_gets_its_name(src, renamed):
    _run("2026-12-03")
    zips = {name: synced for name, synced in renamed.items() if name.endswith(".zip")}
    assert len(zips) == 3 and all(zips.values())
