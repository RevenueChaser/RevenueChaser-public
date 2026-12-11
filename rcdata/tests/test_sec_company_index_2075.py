"""#2075: since 7 Dec 2026 sec.gov answers the bucket's 403 for every daily ``master.<day>.idx`` while the same day's
``company.<day>.idx`` answers 200. Every reader of the daily index asks ``master`` first and, when the bucket holds no
such object, reads the company index rewritten into the master's lines."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import base, company_index
from revenuechaser.rcdata.build.fundamentals import sec_index
from revenuechaser.rcdata.build.ownership import edgar, sec
from revenuechaser.rcdata.build.prices import cover_shares

from .sec_answers import MISSING_HEADERS, MISSING_OBJECT, REFUSED_HEADERS, REFUSED_PAGE

# The head of ``company.20261204.idx`` and four of its rows, as sec.gov served them on 11 Dec 2026: the column header
# runs over two lines, a long form pushes the CIK right, and a long name is cut at 60 characters.
COMPANY = (
    "Description:           Daily Index of EDGAR Dissemination Feed by Company Name\n"
    "Last Data Received:    Dec 4, 2026\n"
    "Comments:              webmaster@sec.gov\n"
    "Anonymous FTP:         ftp://ftp.sec.gov/edgar/\n"
    " \n \n \n \n"
    "Company Name                                                  Form Type   CIK\n"
    "      Date Filed  File Name\n"
    + "-" * 145 + "\n"
    "10x Genomics, Inc.                                            SCHEDULE 13G/A   1770787     20261204    "
    "edgar/data/1770787/0000080255-26-000749.txt\n"
    "AMBARELLA INC                                                 10-Q             1280263     20261204    "
    "edgar/data/1280263/0001193125-26-488240.txt\n"
    "AMERICAN EAGLE OUTFITTERS INC                                 10-Q             919012      20261204    "
    "edgar/data/919012/0001193125-26-488505.txt\n"
    "Tax-Free High Grade Portfolio Bond Fund for Puerto Rico Resi  IRANNOTICE       1847282     20261204    "
    "edgar/data/1847282/0001193125-26-488045.txt\n"
).encode("latin-1")
ROWS = [("1770787", "10x Genomics, Inc.", "SCHEDULE 13G/A", "2026-12-04", "0000080255-26-000749"),
        ("1280263", "AMBARELLA INC", "10-Q", "2026-12-04", "0001193125-26-488240"),
        ("919012", "AMERICAN EAGLE OUTFITTERS INC", "10-Q", "2026-12-04", "0001193125-26-488505"),
        ("1847282", "Tax-Free High Grade Portfolio Bond Fund for Puerto Rico Resi", "IRANNOTICE", "2026-12-04",
         "0001193125-26-488045")]
DAY, AS_OF = date(2026, 12, 4), date(2026, 12, 11)


def _rows(text: str) -> list[tuple]:
    return [(r["cik"], r["company"], r["form"], r["filed"], r["accession"]) for r in sec_index.parse(text)]


def test_the_company_index_is_rewritten_into_the_masters_lines():
    text = company_index.company_as_master(COMPANY).decode("latin-1")
    assert company_index.MASTER_HEADER in text.splitlines()
    assert _rows(text) == ROWS
    # Every other reader of the master parses it the same.
    assert [r["form"] for r in cover_shares.parse_index(text)] == [r[2] for r in ROWS]
    assert [(r["cik"], r["form"], r["filed"], r["accession"]) for r in edgar.parse_index(text.encode("latin-1"))] == [
        (c, f, date.fromisoformat(d), a) for c, _, f, d, a in ROWS]


def test_a_body_that_is_not_the_company_index_is_refused():
    with pytest.raises(base.SourceError, match="company index"):
        company_index.company_as_master(b"<html>Your Request Originates from an Undeclared Automated Tool</html>")


@pytest.fixture
def archive(monkeypatch, http_mock):
    """sec.gov with no master index for 4 Dec and its company index."""
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    http_mock.add("master.20261204.idx", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    http_mock.add("company.20261204.idx", COMPANY)
    return http_mock


def _ctx():
    return base.RunContext(run_id="r", dataset="sec/companyfacts", sleep=lambda s: None)


def test_the_fundamentals_scan_reads_the_company_index_when_master_is_missing(archive):
    ctx = _ctx()
    raw = sec_index.fetch_day(ctx, DAY, AS_OF)
    assert raw is not None and _rows(base.read_raw(raw).decode("latin-1")) == ROWS
    assert base.read_raw_json(sec_index.common.meta_path(raw))["url"].endswith("/company.20261204.idx")
    assert ctx.notes == ["2026-12-04: no daily master index, read the company index instead"]


def test_cover_shares_reads_the_company_index_when_master_is_missing(archive):
    ctx = _ctx()
    text = cover_shares.DATASET._index(ctx, DAY, AS_OF, cover_shares.DATASET._getter(ctx))
    assert [r["accession"] for r in cover_shares.parse_index(text)] == [r[4] for r in ROWS]
    assert cover_shares.index_path(DAY).exists()


def test_the_ownership_walk_reads_the_company_index_when_master_is_missing(archive):
    ctx = _ctx()
    index = edgar.read_index(ctx, sec.Pacer(ctx), DAY)
    assert index.answered and [r["accession"] for r in index.rows] == [r[4] for r in ROWS]
    assert edgar.index_path(DAY).exists()


def test_a_missing_company_index_is_a_day_with_no_index_and_a_refused_one_fails_the_run(archive):
    archive.routes.insert(0, ("company.20261204.idx", MISSING_OBJECT, 403, dict(MISSING_HEADERS)))
    ctx = _ctx()
    assert sec_index.fetch_day(ctx, DAY, AS_OF) is None
    assert cover_shares.DATASET._index(ctx, DAY, AS_OF, cover_shares.DATASET._getter(ctx)) is None
    assert edgar.read_index(ctx, sec.Pacer(ctx), DAY).rows is None
    assert not sec_index.raw_path(DAY).exists() and not edgar.index_path(DAY).exists()

    archive.routes.insert(0, ("company.20261204.idx", REFUSED_PAGE, 403, dict(REFUSED_HEADERS)))
    with pytest.raises(base.SourceError, match="HTTP 403"):
        sec_index.fetch_day(ctx, DAY, AS_OF)
    with pytest.raises(base.SourceError, match="HTTP 403"):
        cover_shares.DATASET._index(ctx, DAY, AS_OF, cover_shares.DATASET._getter(ctx))
    with pytest.raises(base.SourceError, match="HTTP 403"):
        edgar.read_index(ctx, sec.Pacer(ctx), DAY)


def test_the_probes_accept_a_kept_day_that_only_the_company_index_holds(archive):
    """A day kept from the company index has no master index; the probe a stretch of missing days asks must not read
    that as a path refusing everything."""
    ctx = _ctx()
    assert sec_index.fetch_day(ctx, DAY, AS_OF) is not None
    assert sec_index.kept_answers(ctx)
    assert edgar.read_index(ctx, sec.Pacer(ctx), DAY).answered
    assert edgar.Feed._archive_answers(None, ctx, sec.Pacer(ctx))
