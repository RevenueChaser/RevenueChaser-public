"""``senate/ptr``: the eFD session accepts the agreement and pages the year's PTR search, each electronic report's
table is parsed from its HTML (one real report of 2026), a paper report is listed and never asked, and the rows are
typed and named by the spine."""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import senate

from . import ownership_fixture as ox

PTR_ROW = ["Rand", "Paul", "Paul, Rand (Senator)",
           '<a href="/search/view/ptr/99dc7269-2f99-4c8b-8d0c-a3a91328af84/" target="_blank">Periodic Transaction '
           'Report for 11/25/2026</a>', "11/25/2026"]
PAPER_ROW = ["RICHARD ", "BLUMENTHAL", "Senator",
             '<a href="/search/view/paper/929216d5-5dbd-429c-858c-1e9332924627/" target="_blank">Periodic '
             'Transaction Report for 08/31/2026</a>', "08/31/2026"]
FORM = '<form id="agreement_form"><input type="hidden" name="csrfmiddlewaretoken" value="tok123"></form>'


def test_the_search_rows_become_filings_and_a_scan_is_marked_paper():
    got = senate.parse_search([PTR_ROW, PAPER_ROW, ["too", "short"]])
    assert [(f["report_id"][:8], f["kind"], f["filer_name"], f["office"], f["filing_date"]) for f in got] == [
        ("99dc7269", "ptr", "Rand Paul", "Paul, Rand (Senator)", date(2026, 11, 25)),
        ("929216d5", "paper", "RICHARD BLUMENTHAL", "Senator", date(2026, 8, 31))]


def test_a_report_page_gives_its_transactions(fixture_text):
    got = senate.parse_ptr(fixture_text("senate/ptr_99dc7269.html"))
    assert [(t["transaction_date"], t["owner"], t["source_symbol"], t["txn_type"], t["amount_min"], t["amount_max"])
            for t in got] == [(date(2026, 11, d), "self", "NVDA", "buy", 1001.0, 15000.0) for d in (5, 7, 9)]
    assert got[0]["asset_name"] == "NVIDIA Corporation - Common Stock" and got[0]["asset_type"] == "Stock"


@pytest.fixture
def src(monkeypatch, http_mock, fixture_text):
    monkeypatch.setenv("RC_SENATE_PROXY", "")
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    pages = {"start": 0}

    def data(request):
        assert b"csrfmiddlewaretoken" in request.content
        pages["start"] += 1
        return 200, json.dumps({"recordsTotal": 2, "data": [PTR_ROW, PAPER_ROW]}).encode(), {}

    http_mock.add("/search/home/", lambda r: (200, (FORM if r.method == "GET" else "<p>search</p>").encode(), {}))
    http_mock.add("/search/report/data/", data)
    http_mock.add("/search/view/ptr/99dc7269", fixture_text("senate/ptr_99dc7269.html"))
    ox.make_spine(tickers=("NVDA", "AAPL"))
    return http_mock


def _run(day: str) -> dict:
    return base.run_request({"dataset": senate.NAME, "params": {"as_of": day}}, sleep=lambda s: None)


def test_a_run_agrees_searches_and_types_the_reports(src):
    row = _run("2026-11-30")
    assert row["result"] == "changed" and row["source_as_of"] == "2026-11-25"
    posts = [c for c in src.requests if c.method == "POST"]
    assert b"prohibition_agreement=1" in posts[0].content and b"tok123" in posts[0].content
    assert not src.calls("/search/view/paper/")
    with serving.open_read("ownership") as con:
        got = con.execute("SELECT report_id, status, line, ticker, txn_type FROM senate_ptr "
                          "ORDER BY filing_date, line").fetchall()
    assert [(r[0][:8], *r[1:]) for r in got] == [
        ("929216d5", "paper", None, None, None),
        ("99dc7269", "ok", 1, "NVDA", "buy"), ("99dc7269", "ok", 2, "NVDA", "buy"), ("99dc7269", "ok", 3, "NVDA", "buy")]


def test_a_stored_report_is_not_asked_again(src):
    _run("2026-11-30")
    src.requests.clear()
    _run("2026-12-01")
    assert not src.calls("/search/view/")


def test_an_agreement_that_does_not_take_is_refused(src):
    src.routes.insert(0, ("/search/home/", lambda r: (200, FORM.encode(), {}), 200, {}))
    row = _run("2026-11-30")
    assert row["result"] == "failed" and "agreement" in row["note"]


def test_a_refused_report_waits_agrees_again_and_is_asked_once_more(src, fixture_text):
    """1 Dec 2026: Akamai refused the 58th report of a run with 403; the same page answered 200 a minute later."""
    answers = [403, 200]
    src.routes.insert(0, ("/search/view/ptr/99dc7269", lambda r: (
        answers.pop(0), fixture_text("senate/ptr_99dc7269.html").encode(), {}), 200, {}))
    row = _run("2026-11-30")
    assert row["result"] == "changed" and answers == []
    assert len([c for c in src.requests if c.method == "POST" and b"prohibition_agreement" in c.content]) == 2


def test_a_report_refused_twice_ends_the_asking_but_not_the_run(src):
    src.routes.insert(0, ("/search/view/ptr/99dc7269", lambda r: (403, b"Access Denied", {}), 200, {}))
    row = _run("2026-11-30")
    assert row["result"] != "failed" and "refused twice" in row["note"]
    with serving.open_read("ownership") as con:
        assert con.execute("SELECT status FROM senate_ptr ORDER BY filing_date").fetchall() == [("paper",),
                                                                                              ("missing",)]


def test_a_report_cut_twice_through_the_proxy_ends_the_asking_but_not_the_run(src):
    """#1634, 1 Dec 2026: a ConnectError through the VPN proxy failed a backfill after 852 reports with nothing
    typed; a cut connection now ends the asking like a refusal, and what the run stored is typed."""
    import httpx

    def cut(request):
        raise httpx.ConnectError("proxy dropped the connection", request=request)

    src.routes.insert(0, ("/search/view/ptr/99dc7269", cut, 200, {}))
    row = _run("2026-11-30")
    assert row["result"] != "failed" and "refused twice" in row["note"]
    with serving.open_read("ownership") as con:
        assert con.execute("SELECT status FROM senate_ptr ORDER BY filing_date").fetchall() == [("paper",),
                                                                                              ("missing",)]


def _refuse(request):
    return 403, b"Access Denied", {}


@pytest.mark.parametrize("path", ["/search/home/", "/search/report/data/"])
def test_a_search_refused_twice_is_a_failed_check(src, path):
    """#3195: the run ended ``unchanged`` with today's ``checked_on``, so a dead source read as a quiet one."""
    _run("2026-11-30")
    src.routes.insert(0, (path, _refuse, 200, {}))
    row = _run("2026-12-01")
    assert row["result"] == "failed" and "403" in row["note"]


def test_a_search_refused_once_waits_agrees_again_and_goes_on(src):
    answers = [(403, b"Access Denied", {}), (200, json.dumps({"recordsTotal": 2, "data": [PTR_ROW, PAPER_ROW]}).encode(), {})]
    src.routes.insert(0, ("/search/report/data/", lambda r: answers.pop(0), 200, {}))
    assert _run("2026-11-30")["result"] == "changed" and answers == []
    assert len([c for c in src.requests if c.method == "POST" and b"prohibition_agreement" in c.content]) == 2


@pytest.mark.parametrize("answer", [_refuse, lambda r: (200, b"<html>", {})])
def test_a_new_year_without_an_answer_fails_and_the_old_years_reports_are_typed(src, answer):
    """In January the run searches two years. The old one's new files read as unchanged the next day."""
    old = json.dumps({"recordsTotal": 2, "data": [PTR_ROW, PAPER_ROW]}).encode()
    src.routes.insert(0, ("/search/report/data/", lambda r: (200, old, {}) if b"2026" in r.content else answer(r), 200, {}))
    assert _run("2027-01-05")["result"] == "failed"
    src.routes.pop(0)
    empty = json.dumps({"recordsTotal": 0, "data": []}).encode()
    src.routes.insert(0, ("/search/report/data/", lambda r: (200, old if b"2026" in r.content else empty, {}), 200, {}))
    assert _run("2027-01-06")["result"] == "changed"
    with serving.open_read("ownership") as con:
        assert con.execute("SELECT count(*) FROM senate_ptr WHERE status = 'ok'").fetchall() == [(3,)]


def test_a_backfill_whose_later_search_breaks_is_a_failed_check(src):
    """Its missing years are asked by no daily run, so a note alone would lose them."""
    old = json.dumps({"recordsTotal": 2, "data": [PTR_ROW, PAPER_ROW]}).encode()
    src.routes.insert(0, ("/search/report/data/", lambda r: (200, old if b"2025" in r.content else b"<html>", {}), 200, {}))
    row = base.run_request({"dataset": senate.NAME, "params": {"mode": "backfill", "from": "2025-01-01",
                                                               "to": "2026-11-30"}}, sleep=lambda s: None)
    assert row["result"] == "failed" and (senate.parquet_dir() / "year=2025" / "part-0.parquet").exists()


OLD_ROW = [*PTR_ROW[:3], PTR_ROW[3].replace("99dc7269-2f99", "11111111-2f99"), "11/25/2025"]


def _two_years(request):
    rows = [OLD_ROW] if b"2025" in request.content else [PTR_ROW]
    return 200, json.dumps({"recordsTotal": 1, "data": rows}).encode(), {}


def test_a_backfill_with_a_refused_report_asks_the_later_years_and_is_a_failed_check(src):
    """#3207: it stopped at the refused report and ended as a good check, and no daily run asks the later years."""
    src.routes.insert(0, ("/search/report/data/", _two_years, 200, {}))
    src.routes.insert(0, ("/search/view/ptr/11111111", _refuse, 200, {}))
    row = base.run_request({"dataset": senate.NAME, "params": {"mode": "backfill", "from": "2025-01-01",
                                                               "to": "2026-11-30"}}, sleep=lambda s: None)
    assert row["result"] == "failed" and "a report of 2025 was refused twice" in row["note"]
    assert src.calls("/search/view/ptr/99dc7269")
    assert all((senate.parquet_dir() / f"year={y}" / "part-0.parquet").exists() for y in (2025, 2026))


def test_in_january_a_refused_report_of_the_old_year_does_not_hold_the_new_year(src):
    """The run is still a good check: the next day asks the refused report again."""
    new = [*PTR_ROW[:4], "01/04/2027"]
    old = [*OLD_ROW[:4], "12/30/2026"]
    src.routes.insert(0, ("/search/report/data/", lambda r: (200, json.dumps({"recordsTotal": 1, "data": [
        old if b"2026" in r.content else new]}).encode(), {}), 200, {}))
    src.routes.insert(0, ("/search/view/ptr/11111111", _refuse, 200, {}))
    row = _run("2027-01-05")
    assert row["result"] != "failed" and "refused twice" in row["note"]
    with serving.open_read("ownership") as con:
        assert con.execute("SELECT DISTINCT year(filing_date), status FROM senate_ptr ORDER BY 1").fetchall() == [
            (2026, "missing"), (2027, "ok")]


def test_a_backfill_whose_search_is_refused_still_types_the_stored_years(src):
    _run("2026-11-30")
    part = senate.parquet_dir() / "year=2026" / "part-0.parquet"
    part.unlink()
    src.routes.insert(0, ("/search/home/", _refuse, 200, {}))
    row = base.run_request({"dataset": senate.NAME, "params": {"mode": "backfill", "from": "2026-01-01",
                                                               "to": "2026-11-30"}}, sleep=lambda s: None)
    assert row["result"] == "failed" and part.exists()
