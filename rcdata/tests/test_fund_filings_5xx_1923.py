"""#1923: one SEC 5xx skips one filing of ``sec/filings``, not the whole run.

The watch-list release backfill of 7 Dec 2026 stopped five times on a single 502/504 and was resumed by hand each
time. ``common.get`` did retry a 5xx, but three times over about six seconds, and then raised a ``SourceError`` that
nothing in ``read_documents`` or ``backfill`` caught. What is asked here: the longer ladder of one filing, the skip
recorded on ``<cik>:<accession>``, the run going on, the ceiling on skips in a row, and a later run closing the row.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build.fundamentals import filings

from . import fund_fixture as fx
from .sec_answers import GATEWAY_HEADERS, GATEWAY_PAGE, REFUSED_HEADERS, REFUSED_PAGE

LISTS = {"789019": fx.submissions(789019, fx.MSFT_FILINGS, "MICROSOFT CORP")}
DOCS = {"msft-10k.htm": fx.ten_k(), "msft-def14a.htm": fx.proxy()}
MSFT = "789019"


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    fx.filing_routes(http_mock, LISTS, DOCS)
    return http_mock


def _fail(sec, substring: str, status: int = 502, body=GATEWAY_PAGE, headers=GATEWAY_HEADERS) -> None:
    """Every request for ``substring`` answers ``status``, ahead of the route that served it."""
    sec.routes.insert(0, (substring, body, status, headers))


def _heal(sec, substring: str) -> None:
    sec.routes = [r for r in sec.routes if not (r[0] == substring and r[2] >= 400)]


def _fetch_failed() -> list[str]:
    return sorted(i["key"] for i in ops.open_issues(filings.NAME, limit=100)[1] if i["kind"] == "fetch_failed")


def test_a_release_exhibit_the_sec_keeps_failing_is_skipped_and_the_run_goes_on(sec):
    _fail(sec, f"/{fx.RELEASE_EXHIBIT}")
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] != "failed", check["note"]
    assert _fetch_failed() == [f"{MSFT}:{fx.EIGHT_K}"]
    assert filings._doc_path(MSFT, fx.K25).exists() and filings._doc_path(MSFT, fx.PROXY).exists()
    assert filings.stored_release(MSFT, fx.EIGHT_K) is None, "nothing is stored for a failed request"
    assert len(sec.calls(f"/{fx.RELEASE_EXHIBIT}")) == filings.FILING_ATTEMPTS
    assert "skipped after the SEC failed them" in check["note"], check["note"]
    assert fx.q("SELECT count(*) FROM filing_item WHERE kind = 'item' AND cik = ?", MSFT)[0][0] > 0, \
        "the company's filing list is still typed and served"


def test_the_next_run_asks_the_skipped_filing_again_and_closes_its_row(sec):
    _fail(sec, f"/{fx.RELEASE_EXHIBIT}")
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert _fetch_failed() == [f"{MSFT}:{fx.EIGHT_K}"]
    _heal(sec, f"/{fx.RELEASE_EXHIBIT}")
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-29")
    assert check["result"] != "failed", check["note"]
    assert filings.stored_release(MSFT, fx.EIGHT_K) is not None
    assert _fetch_failed() == []


def test_a_5xx_that_clears_within_the_ladder_stores_the_document_with_no_issue(sec):
    answers = iter([(504, GATEWAY_PAGE, GATEWAY_HEADERS)] * (filings.FILING_ATTEMPTS - 1))

    def flaky(request):
        return next(answers, (200, fx.ten_k().encode("utf-8"), {}))
    sec.routes.insert(0, ("/msft-10k.htm", flaky, 200, {}))
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] != "failed", check["note"]
    assert filings._doc_path(MSFT, fx.K25).exists()
    assert len(sec.calls("/msft-10k.htm")) == filings.FILING_ATTEMPTS
    assert _fetch_failed() == []


def test_a_filing_list_the_sec_keeps_failing_is_skipped_on_its_cik(sec):
    _fail(sec, f"submissions/CIK{int(MSFT):010d}.json", status=503)
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] != "failed", check["note"]
    assert _fetch_failed() == [MSFT]
    assert not filings._subs_raws(MSFT)


def test_skips_in_a_row_up_to_the_ceiling_stop_the_run(sec, monkeypatch):
    monkeypatch.setattr(filings, "FAILED_RUN", 2)
    _fail(sec, "/msft-10k.htm", status=503)
    _fail(sec, "/msft-def14a.htm", status=504)
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] == "failed"
    assert "in a row" in check["note"], check["note"]


def test_an_answer_between_two_skips_starts_the_count_again(sec, monkeypatch):
    monkeypatch.setattr(filings, "FAILED_RUN", 2)
    _fail(sec, "/msft-10k.htm", status=503)                      # skip 1
    _fail(sec, f"{fx.EIGHT_K}-index-headers.html", status=502)   # skip 2, after the proxy answered
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] != "failed", check["note"]
    assert _fetch_failed() == sorted([f"{MSFT}:{fx.K25}", f"{MSFT}:{fx.EIGHT_K}"])
    assert filings._doc_path(MSFT, fx.PROXY).exists()


def test_a_refusal_after_a_skip_still_stops_the_run(sec):
    """Only a transient failure is skipped: the SEC's refusal page (a plain 403) stops the run as before, and the
    5xx skipped before it is still on the book."""
    _fail(sec, "/msft-10k.htm", status=502)
    _fail(sec, f"/{fx.RELEASE_EXHIBIT}", status=403, body=REFUSED_PAGE, headers=REFUSED_HEADERS)
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] == "failed"
    assert "refused" in check["note"], check["note"]
    assert _fetch_failed() == [f"{MSFT}:{fx.K25}"]
    assert len(sec.calls(f"/{fx.RELEASE_EXHIBIT}")) == 1, "a refusal is not retried"
