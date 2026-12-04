"""``gleif/lei`` (#1596): GLEIF's ISIN-LEI map and its Level 1 golden copy, two bulk zips named by two small JSON
answers, streamed to raw, joined into one row per ISIN with the LEI's legal name, and served as the newest snapshot
only; a file already held is not asked again."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import gleif

GOLD_HEAD = '"LEI","Entity.LegalName","Entity.LegalAddress.Country","Entity.EntityCategory","Entity.EntityStatus",' \
            '"Registration.RegistrationStatus"'


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def _mapping(stamp: str) -> bytes:
    return json.dumps({"data": [{"attributes": {"fileName": f"isin-lei-{stamp}.zip",
                                                "downloadLink": f"https://mapping.gleif.test/{stamp}/download"}}]}).encode()


def _golden(day: str) -> bytes:
    return json.dumps({"data": {"lei2": {"publish_date": f"{day} 16:00:00", "full_file": {"csv": {
        "url": f"https://goldencopy.gleif.test/{day}-gleif-goldencopy-lei2-golden-copy.csv.zip"}}}}}).encode()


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
    """A new week's map replaces the old one; it grows, as the real one does week to week, so the shrink guard of
    the swap (which a snapshot that lost rows would meet) stays in force."""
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


def test_an_answer_that_is_not_a_zip_is_refused_and_not_kept(src):
    src.routes.insert(0, ("/20261203T081511/download", b"<html>busy</html>", 200, {}))
    row = _run("2026-12-04")
    assert row["result"] == "failed"
    assert not (gleif.raw_dir() / "isin-lei-20261203T081511.zip").exists()
