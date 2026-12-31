"""``sec/earnings_releases`` into ``earnings_release`` (#3449): the item 2.02 filings of every filer in the SEC's one file,
companies that left included, each with the second EDGAR accepted it, and what ``sec/filings`` read since. Made-up times."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import filings, sec_releases as rel

from . import fund_fixture as fx

GONE = 718877                                               # Activision Blizzard, bought on 13 October 2023
SUMMER, WINTER = "2023-07-19T20:05:07.000Z", "2012-02-09T21:05:11.000Z"


def _page(rows: list[tuple], name: str = "", cik=GONE) -> dict:
    """``rows``: (accession, form, filing day, items, accepted)."""
    body = fx.submissions(cik, [(a, f, d, d, "x.htm", i) for a, f, d, i, _ in rows], name)
    body["filings"]["recent"]["acceptanceDateTime"] = [r[4] for r in rows]
    return body


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in members.items():
            z.writestr(name, json.dumps(body))
    return buf.getvalue()


OLD_PAGE = _page([("0000718877-12-000001", "8-K", "2012-02-09", "2.02,9.01", WINTER)])["filings"]["recent"]
MEMBERS = {
    "CIK0000718877.json": _page([("0000718877-23-000009", "10-Q", "2023-07-19", "", SUMMER)], "ACTIVISION BLIZZARD, INC."),
    "CIK0000718877-submissions-001.json": OLD_PAGE,
    "CIK0000789019.json": _page([(fx.EIGHT_K, "8-K", "2025-10-29", "2.02,9.01", "2025-10-29T20:05:11.000Z"),
                                 ("0000789019-25-000050", "8-K/A", "2025-08-01", "2.02", None),
                                 ("0000789019-25-000051", "8-K", "2025-07-01", "5.02", SUMMER),
                                 ("0000789019-25-000052", "8-K", "2025-06-01", "12.02", SUMMER)], "MICROSOFT CORP", 789019),
    "placeholder.txt": {"items": "2.02"},
}


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    return http_mock


def _bulk(sec, members: dict) -> None:
    sec.routes.insert(0, ("bulkdata/submissions.zip", _zip(members), 200, {"last-modified": "Thu, 31 Dec 2026 08:00:00 GMT"}))


def test_a_company_that_left_has_its_releases_with_their_hour_in_new_york(sec):
    _bulk(sec, MEMBERS)
    check = fx.run(rel.NAME, "2026-10-28")
    assert check["result"] == "changed" and check["rows"] == 3, check["note"]
    assert "3 releases of 2 companies, 1 of them not on our list; 1 without a time" in check["note"], check["note"]
    gone, = read.earnings_releases([GONE])
    assert (gone["company_name"], gone["ticker"], gone["form"], gone["filing_date"]) == (
        "ACTIVISION BLIZZARD, INC.", None, "8-K", date(2012, 2, 9))
    assert gone["accepted_at"] == datetime(2012, 2, 9, 21, 5, 11) and gone["accepted_ny"] == datetime(2012, 2, 9, 16, 5, 11)
    ours = read.earnings_releases(["0000789019"], start=date(2025, 10, 1))
    assert [(r["ticker"], r["accepted_ny"]) for r in ours] == [("MSFT", datetime(2025, 10, 29, 16, 5, 11))]   # summer time
    assert read.earnings_releases([]) == []
    assert not list(rel.raw_path("2026-10-28").parent.glob("*.part"))


def test_a_killed_download_is_cleared_and_a_run_that_may_not_ask_is_not_a_try(sec, monkeypatch):
    _bulk(sec, MEMBERS)
    folder = rel.raw_path("x").parent
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".2026-10-01.zip.part").write_bytes(b"half")
    with monkeypatch.context() as m:
        m.setattr(base.RunContext, "check_cap", lambda self, provider: (_ for _ in ()).throw(base.CapReached("day cap reached")))
        fx.run(rel.NAME, "2026-10-28")
    assert sec.calls("submissions.zip") == [] and not list(folder.glob("*.asked"))
    assert fx.run(rel.NAME, "2026-10-28")["result"] == "changed"
    assert not list(folder.glob(".*.part"))


def test_a_release_read_since_the_list_is_added_and_none_is_served_twice(sec):
    later = "0001193125-26-000777"
    body = _page([(later, "8-K", "2026-10-27", "2.02,9.01", "2026-10-27T20:01:00.000Z"),
                  (fx.EIGHT_K, "8-K", "2025-10-29", "2.02,9.01", "2025-10-29T20:05:11.000Z")], "MICROSOFT CORP", 789019)
    fx.filing_routes(sec, {"789019": body})
    _bulk(sec, MEMBERS)
    fx.run(rel.NAME, "2026-10-28")
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT accession, source FROM earnings_release WHERE cik = '789019' ORDER BY filing_date DESC") == [
        (later, filings.NAME), (fx.EIGHT_K, rel.NAME), ("0000789019-25-000050", rel.NAME)]
    assert fx.q("SELECT count(*) - count(DISTINCT (cik, accession)) FROM earnings_release") == [(0,)]


def test_a_stored_list_is_not_asked_again_and_a_short_one_is_refused(sec):
    _bulk(sec, MEMBERS)
    fx.run(rel.NAME, "2026-10-28")
    fx.run(rel.NAME, "2026-10-28")
    assert len(sec.calls("submissions.zip")) == 1
    _bulk(sec, {k: v for k, v in MEMBERS.items() if "718877" not in k})
    check = fx.run(rel.NAME, "2026-11-28")
    assert check["result"] == "failed" and "not stored" in check["note"], check["note"]
    assert len(list(rel.common.parquet_dir(rel.NAME).glob("date=*"))) == 1


def test_a_list_the_swap_would_refuse_is_not_stored_either(sec):
    def many(n: int) -> dict:
        return {"CIK0000718877.json": _page([(f"0000718877-23-{i:06d}", "8-K", "2023-07-19", "2.02", SUMMER)
                                             for i in range(n)], "ACTIVISION BLIZZARD, INC.")}
    _bulk(sec, many(100))
    assert fx.run(rel.NAME, "2026-10-28")["rows"] == 100
    _bulk(sec, many(95))
    assert "not stored" in fx.run(rel.NAME, "2026-11-28")["note"]
    _bulk(sec, many(99))
    assert fx.run(rel.NAME, "2026-12-28")["rows"] == 99


@pytest.mark.parametrize("status, body", [(403, b"denied"), (200, b"<html>busy</html>"),
                                          (200, _zip({"CIK0000789019.json": {"filings": "2.02"}}))])
def test_an_answer_that_is_not_the_file_is_not_kept_nor_asked_again_that_day(sec, status, body):
    sec.add("bulkdata/submissions.zip", body, status)
    assert fx.run(rel.NAME, "2026-10-28")["result"] == "failed"
    assert [p.name for p in rel.raw_path("x").parent.iterdir()] == ["2026-10-28.asked"]
    sec.requests.clear()
    assert "again on the next New York day" in fx.run(rel.NAME, "2026-10-28")["note"]
    assert sec.calls("submissions.zip") == []                               # 1.58 GB is not asked again an hour later
    _bulk(sec, MEMBERS)
    assert fx.run(rel.NAME, "2026-10-29")["result"] == "changed"
