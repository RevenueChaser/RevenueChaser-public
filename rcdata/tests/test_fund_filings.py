"""``sec/filings`` (build plan PR 12): the filing list and its 8-K items, the documents it stores for the one
cutter to cut, and the list's read date (F2).

**It cuts nothing since #858.** The cap, the ``capped`` label, ``document_sections`` and the ``kind = 'document'``
rows were this layer's second cut of the documents ``sec/forms`` cuts; the cut's own tests are
``test_sec_forms_serving.py`` and ``test_sec_sections*.py``. What is asked here is the fetch side that stayed: the
filing list, the 8-K items, which documents and exhibits are stored, and the misses.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build.fundamentals import filings

from . import fund_fixture as fx
from .sec_answers import MISSING_HEADERS, MISSING_OBJECT

CAP = 200_000


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    return http_mock


def _msft(sec, ten_k=None, rows=None):
    fx.filing_routes(sec, {"789019": fx.submissions(789019, rows or fx.MSFT_FILINGS, "MICROSOFT CORP")},
                     {"msft-10k.htm": ten_k or fx.ten_k(), "msft-def14a.htm": fx.proxy()})


def test_the_backfill_serves_the_filing_list_its_8k_items_and_stores_the_two_documents(sec):
    _msft(sec, ten_k=fx.ten_k(CAP + 10_000))
    check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert fx.q("SELECT item FROM filing_item WHERE accession = ? AND kind = 'item' ORDER BY item", fx.EIGHT_K) == [
        ("2.02",), ("9.01",)]
    assert fx.q("SELECT items, form, filing_date FROM sec_submissions WHERE accession = ?", fx.EIGHT_K) == [
        ("2.02,9.01", "8-K", date(2025, 10, 29))]
    assert fx.q("SELECT items FROM sec_submissions WHERE accession = ?", fx.Q26) == [(None,)]
    # #858: no document row at all, and no text column filled. The documents are on disk, which is what
    # ``sec/forms`` cuts, and the cut is served as ``filing_section``.
    assert fx.q("SELECT count(*) FROM filing_item WHERE kind <> 'item'") == [(0,)]
    assert fx.q("SELECT count(*) FROM filing_item WHERE text IS NOT NULL OR chars IS NOT NULL "
                "OR quality IS NOT NULL") == [(0,)]
    assert filings._doc_path("789019", fx.K25).exists() and filings._doc_path("789019", fx.PROXY).exists()
    assert fx.q("SELECT submissions_as_of FROM fundamental_company WHERE ticker = 'MSFT'") == [(date(2026, 10, 28),)]
    assert fx.q("SELECT submissions_as_of FROM fundamental_company WHERE ticker = 'HEI'") == [(None,)]  # never read
    calls = len(sec.requests)
    fx.run(filings.NAME, mode="backfill", to="2026-10-29")
    assert len(sec.calls("submissions/CIK0000789019")) == 1 and len(sec.calls("msft-10k.htm")) == 1   # resumable
    assert len(sec.requests) > calls                                     # the companies that answered 404 again


def test_the_filing_list_of_a_spac_outside_the_universe_is_still_read(sec):
    """#2750: a SPAC typed by Compustat's SIC is Tier B, and only its 8-K item 5.06 says that the merger closed."""
    spac = {"tier": "B", "exchange": "Nasdaq", "security_type": "spac"}
    fx.spine(fx.COMPANIES + [
        {**spac, "ticker": "AESP", "cik": "4000050", "name": "AEON I", "type_source": "compustat_sic(9995)"},
        {**spac, "ticker": "NAMD", "cik": "4000051", "name": "NAMED ACQUISITION CORP", "type_source": "name_rule(x)"}])
    closed = ("0000950170-26-100009", "8-K", "2026-10-27", "2026-10-27", "aesp-8k.htm", "2.01,5.06")
    fx.filing_routes(sec, {"4000050": fx.submissions(4000050, [closed], "AEON I")}, {})
    fx.sec_routes(sec, {}, {})
    fx.run(filings.NAME, "2026-10-28")
    assert len(sec.calls("submissions/CIK0004000050")) == 1 and not sec.calls("submissions/CIK0004000051")
    assert fx.q("SELECT items FROM sec_submissions WHERE cik = '4000050'") == [("2.01,5.06",)]


def _exhibit(cik, accession, name) -> dict | None:
    """The stored exhibit's ``.meta.json``, or None when the file is not there. #858: whether an exhibit was
    picked by its name or by its number alone is on the stored file now, not on a ``filing_item`` row."""
    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.fundamentals import common
    path = filings._exhibit_path(cik, accession, name)
    return base.read_raw_json(common.meta_path(path)) if path.exists() else None


def test_a_company_that_filed_has_its_list_read_again_and_its_new_report_fetched(sec):
    _msft(sec)
    fx.run(filings.NAME, mode="backfill", to="2026-10-26")
    new_k = ("0000950170-26-100001", "10-K", "2026-10-27", "2026-06-30", "msft-10k-2026.htm", "")
    sec.routes.clear()
    fx.filing_routes(sec, {"789019": fx.submissions(789019, [new_k] + fx.MSFT_FILINGS)},
                     {"msft-10k-2026.htm": fx.ten_k(7_000)})
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-K", "20261027", new_k[0])])})
    check = fx.run(filings.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert filings._doc_path("789019", new_k[0]).exists(), "the new report is stored for sec/forms to cut"
    assert fx.q("SELECT count(*) FROM filing_item WHERE kind <> 'item'") == [(0,)]
    assert fx.q("SELECT submissions_as_of FROM fundamental_company WHERE ticker = 'MSFT'") == [(date(2026, 10, 28),)]


def test_a_list_stored_by_a_run_that_never_typed_it_is_typed_by_the_next_run(sec):
    # #1597 B: a raw-only run stores the new list, so its accessions are held and the next run's ``due`` is empty;
    # the served filing list then stayed a report behind the section ``sec/forms`` cut from that same list.
    _msft(sec)
    fx.run(filings.NAME, mode="backfill", to="2026-10-26")
    new_k = ("0000950170-26-100001", "10-K", "2026-10-27", "2026-06-30", "msft-10k-2026.htm", "")
    sec.routes.clear()
    fx.filing_routes(sec, {"789019": fx.submissions(789019, [new_k] + fx.MSFT_FILINGS)},
                     {"msft-10k-2026.htm": fx.ten_k(7_000)})
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-K", "20261027", new_k[0])])})
    fx.run(filings.NAME, "2026-10-28", no_parquet=True)
    assert filings._doc_path("789019", new_k[0]).exists()
    lists = len(sec.calls("submissions/CIK0000789019"))
    check = fx.run(filings.NAME, "2026-10-29")
    assert check["result"] == "changed", check["note"]
    assert "1 stored lists typed again" in check["note"], check["note"]
    assert len(sec.calls("submissions/CIK0000789019")) == lists, "typed from the stored list, not read again"
    assert fx.q(f"SELECT form FROM filing_item WHERE accession = '{new_k[0]}'") == [("10-K",)]


def test_a_filing_made_during_an_outage_longer_than_the_lookback_is_still_listed(sec):
    # The Opus review's S1, for the filing list: read on 1 Sep, an 8-K filed on 13 Oct, the next run on 28 Oct.
    _msft(sec)
    fx.run(filings.NAME, mode="backfill", to="2026-09-01")
    eight_k = ("0000950170-26-100002", "8-K", "2026-10-13", "2026-10-13", "msft-8k.htm", "2.02")
    sec.routes.clear()
    _msft(sec, rows=[eight_k] + fx.MSFT_FILINGS)
    fx.sec_routes(sec, {}, {"20261013": fx.daily_index([("789019", "MICROSOFT CORP", "8-K", "20261013", eight_k[0])])})
    check = fx.run(filings.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert fx.q(f"SELECT item FROM filing_item WHERE accession = '{eight_k[0]}'") == [("2.02",)]
    assert fx.q("SELECT submissions_as_of FROM fundamental_company WHERE ticker = 'MSFT'") == [(date(2026, 10, 28),)]


def test_an_aif_exhibit_with_no_aif_in_its_name_is_still_typed(sec):
    """The blocker of the first review: ``stored_exhibits`` found the stored file by name, so the fallback branch's
    pick (``ex99-1.htm``, no "aif" in it) was fetched, written to disk and never typed -- a row the owner asked
    for, silently absent. It reads the stored index now."""
    fx.filing_routes(sec, {"1094517": fx.submissions(1094517, [
        ("0001193125-25-150000", "40-F", "2025-06-25", "2025-03-31", "tm-40f.htm", "")])})
    sec.add("tm-40f.htm", fx.ten_k(20_000))
    sec.add("index.json", {"directory": {"item": [
        {"name": "tm-40f.htm", "size": "900000"},
        {"name": "ex99-1.htm", "size": "500000"},
        {"name": "ex99-2.htm", "size": "4000000"},
    ]}})
    sec.add("ex99-1.htm", fx.ten_k(9_000))
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    meta = _exhibit("1094517", "0001193125-25-150000", "ex99-1.htm")
    assert meta and meta["by_name"] is False, meta   # ex99-1.htm: its number chose it, not its name
    assert filings._doc_path("1094517", "0001193125-25-150000").exists()
    assert not sec.calls("ex99-2.htm"), "the statements exhibit is not the business description"


def test_the_primary_document_is_never_fetched_twice_as_its_own_exhibit():
    """``index.json`` lists the 40-F itself; a primary named like an AIF would be fetched and typed twice."""
    listing = {"directory": {"item": [
        {"name": "cnq-40f-aif.htm", "size": "6572360"},
        {"name": "ex99-1aif.htm", "size": "900000"},
    ]}}
    assert filings.aif_exhibits(listing, "cnq-40f-aif.htm") == ["ex99-1aif.htm"]
    assert filings.aif_exhibits(listing) == ["cnq-40f-aif.htm", "ex99-1aif.htm"], "without it, the primary wins"


def test_an_exhibit_named_exhibit991_is_found_too():
    """EDGAR writes the number as ``exhibit991`` as often as ``ex99-1``."""
    for name in ("exhibit991.htm", "exhibit99-1.htm", "ex99_1.htm", "d12345dex991.htm"):
        listing = {"directory": {"item": [{"name": name, "size": "500000"}]}}
        assert filings.aif_exhibits(listing) == [name], name
    assert filings.aif_exhibits({"directory": {"item": [{"name": "ex99-13.htm", "size": "9"}]}}) == []


def test_ex99d1_and_an_aif_named_in_words_are_found():
    """#751: the 40-Fs with no exhibit stored. 25 of 49 name 99.1 ``…xex99d1.htm``; 10 spell the form out."""
    for name in ("dnn-20251231xex99d1.htm", "bh_ex99z1.htm"):
        listing = {"directory": {"item": [{"name": name, "size": "500000"},
                                          {"name": name.replace("99d1", "99d2").replace("99z1", "99z2"),
                                           "size": "900000"},
                                          {"name": name.replace("99d1", "99d10").replace("99z1", "99z10"),
                                           "size": "9"}]}}
        assert filings.aif_exhibits(listing) == [name], name
    for name in ("a2025annualinformationform.htm", "ballard993123125annualinfo.htm",
                 "a9972026annualinformatio.htm", "cybin-annualinformationfor.htm"):
        listing = {"directory": {"item": [{"name": name, "size": "500000"},
                                          {"name": "a2025managementsdiscussion.htm", "size": "900000"},
                                          {"name": "a2025supplementaryinformat.htm", "size": "800000"}]}}
        assert filings.aif_exhibits(listing) == [name], name
        assert filings.picked_by_name(listing, name) is True


def test_ex99_pages_with_no_aif_among_them_are_a_named_miss():
    """"The AIF is in the primary document" and "the AIF was missed" are not the same answer, and this is the one
    case the code can tell apart."""
    none_named = {"directory": {"item": [{"name": "ex99-2.htm", "size": "9"},
                                         {"name": "ex99-3.htm", "size": "9"}]}}
    assert filings.missed_exhibits(none_named) == 2
    assert filings.missed_exhibits({"directory": {"item": [{"name": "ex99-1aif.htm", "size": "9"}]}}) == 0
    assert filings.missed_exhibits({"directory": {"item": []}}) == 0


def test_a_40f_filers_primary_document_is_read_like_any_other(sec):
    """It was skipped whole, on the premise that a 40-F keeps its business description in an exhibit. Measured on
    two real filings (5 Nov 2026): Canadian Natural writes everything into the primary document and Brookfield
    files an Annual Information Form exhibit beside it, so both shapes exist and the primary is always read."""
    fx.filing_routes(sec, {"1094517": fx.submissions(1094517, [
        ("0001193125-25-150000", "40-F", "2025-06-25", "2025-03-31", "tm-40f.htm", "")])})
    sec.add("tm-40f.htm", fx.ten_k(20_000))
    sec.add("index.json", {"directory": {"item": []}})
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert filings._doc_path("1094517", "0001193125-25-150000").exists() and sec.calls("tm-40f.htm")


def test_a_document_the_archive_does_not_hold_is_a_named_miss_not_a_failed_run(sec):
    """A primary document that is not there answers the bucket's 403, where the code read only a 404: the run
    failed instead of naming the miss."""
    _msft(sec)
    sec.routes = [r for r in sec.routes if "msft-10k.htm" not in r[0]]
    sec.add("/msft-10k.htm", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    check = fx.run(filings.NAME, "2026-10-28")
    assert check["result"] != "failed", check["note"]
    kinds = [i["kind"] for i in ops.open_issues(filings.NAME)[1]]
    assert "document_missing" in kinds


# ── The document kept whole, and a 40-F read at all (avo, 5 Nov 2026) ─────────────────────────────────────────

def test_an_aif_exhibit_is_picked_by_name_largest_first():
    listing = {"directory": {"item": [
        {"name": "bn-20251231.htm", "size": "1064676"},
        {"name": "a2025-40xfex991aif.htm", "size": "1263940"},
        {"name": "ex991aif-small.htm", "size": "9000"},
        {"name": "bn-20251231_htm.xml", "size": "8009950"},
        {"name": "cover.jpg", "size": "608032"},
    ]}}
    assert filings.aif_exhibits(listing) == ["a2025-40xfex991aif.htm", "ex991aif-small.htm"]
    assert filings.aif_exhibits({"directory": {"item": []}}) == []
    assert filings.aif_exhibits({}) == []


def test_an_exhibit_chosen_by_its_number_alone_says_so_on_the_row(sec):
    """The number is one filer's layout, not a rule of the form, so a by-number pick is a guess -- a filer who
    keeps the AIF in the primary and files its statements as 99.1 would otherwise get an ``aif`` row that reads
    like Brookfield's real one."""
    fx.filing_routes(sec, {"1094517": fx.submissions(1094517, [
        ("0001193125-25-150000", "40-F", "2025-06-25", "2025-03-31", "tm-40f.htm", "")])})
    sec.add("tm-40f.htm", fx.ten_k(20_000))
    sec.add("index.json", {"directory": {"item": [{"name": "ex99-1.htm", "size": "500000"}]}})
    sec.add("ex99-1.htm", fx.ten_k(9_000))
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    meta = _exhibit("1094517", "0001193125-25-150000", "ex99-1.htm")
    assert meta and meta["by_name"] is False, meta
    assert filings.picked_by_name({}, "ex99-1aif.htm") is True
    assert filings.picked_by_name({}, "ex99-1.htm") is False


def test_the_statements_exhibit_is_never_mistaken_for_the_business_description():
    """A 40-F files 99.1 (the Annual Information Form), 99.2 (the statements) and 99.3 (the MD&A), and the
    statements are usually the largest -- so "the biggest ex99" picked the wrong one."""
    listing = {"directory": {"item": [
        {"name": "ex99-1aif.htm", "size": "900000"},
        {"name": "ex99-2financialstatements.htm", "size": "4000000"},
        {"name": "ex99-3mda.htm", "size": "2000000"},
    ]}}
    assert filings.aif_exhibits(listing) == ["ex99-1aif.htm"], "the name that says aif wins outright"
    # No name says aif: only 99.1 is taken, by its number, and 99.2 and 99.3 are left alone.
    no_aif = {"directory": {"item": [
        {"name": "ex99-1.htm", "size": "900000"},
        {"name": "ex99-2.htm", "size": "4000000"},
        {"name": "ex99-13.htm", "size": "5000000"},
    ]}}
    assert filings.aif_exhibits(no_aif) == ["ex99-1.htm"]


def test_a_transition_period_10kt_is_an_annual_report():
    """#400 package (avo's condition, 8 Nov 2026: every SEC reading covered): a 10-KT, the report of a fiscal-year
    change, is the newest annual report when nothing newer exists; Value Chain's picker agrees."""
    from revenuechaser.module_value_chain import edgar_text
    rows = [{"form": "10-K", "filing_date": "2025-03-01", "accession": "a", "primary_document": "a.htm"},
            {"form": "10-KT", "filing_date": "2026-02-01", "accession": "b", "primary_document": "b.htm"}]
    assert filings.pick(rows, filings.ANNUAL_FORMS)["accession"] == "b"
    payload = {"filings": {"recent": {"form": ["10-K", "10-KT"], "filingDate": ["2025-03-01", "2026-02-01"],
                                      "accessionNumber": ["a", "b"], "primaryDocument": ["a.htm", "b.htm"]}}}
    assert edgar_text.pick_filing(payload)["accession"] == "b"
