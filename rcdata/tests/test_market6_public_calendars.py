"""Market 6 (#1433 lane F, #1417 G-4): the economic and FDA calendars from keyless sources, beside UW's stored days.

Every source is mocked at the HTTP boundary. The rows are cut from the real answers of 23 Nov 2026 (TradingView's
calendar, the Fed's ``calendar.json``, an EDGAR full-text search hit and its 8-K exhibit, a Federal Register
notice), shortened to the fields the code reads.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import DATASETS, base, econ_calendar_sources as econ, fda_calendar_sources as fda

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc)
TV = {"status": "ok", "result": [
    {"id": "1", "title": "Initial Jobless Claims", "country": "US", "date": "2026-11-25T13:30:00.000Z",
     "forecast": 222, "previous": 220, "actual": None, "period": "Nov/22", "importance": 0},
    {"id": "2", "title": "CPI", "country": "US", "date": "2026-12-10T13:30:00.000Z", "forecast": None,
     "previous": 325.1, "actual": None, "period": "Nov", "importance": 0},
    {"id": "3", "title": "no time", "country": "US", "date": None},
    {"id": "4", "title": "Cleveland Fed CPI MoM", "country": "US", "date": "2026-12-10T16:00:00.000Z",
     "importance": -1}]}
FED = {"events": [
    {"month": "2026-11", "days": "20", "time": "12:15 p.m.", "title": "Speech - Governor Lisa D. Cook",
     "description": "The U.S. Economy in Global Context", "type": "Speeches"},
    {"month": "2026-12", "days": "9", "time": "2:00 p.m.", "title": "FOMC Meeting",
     "description": "&lt;p&gt;Two-day meeting, December 8 - 9&lt;/p&gt;", "type": "FOMC"},
    {"month": "2026-11", "days": "25", "time": "2:00 p.m.", "title": "Beige Book", "description": None,
     "type": "Beige"},
    {"month": "2026-11", "days": "24", "time": "4:30 p.m.", "title": "H.4.1 Factors", "type": "Stat"},
    {"month": "2026-11", "days": "18", "time": "2:00 p.m.", "title": "FOMC Minutes", "type": "FOMC"},
    {"month": "2019-03", "days": "20", "time": "2:00 p.m.", "title": "FOMC Meeting", "type": "FOMC"}]}
UW_PDUFA = {"ticker": "IOVA", "drug": "Lifileucel", "status": "NDA", "catalyst": "PDUFA Date",
            "start_date": "2026-12-04", "end_date": "2026-12-04", "indication": "Advanced Melanoma"}
UW_CPI = {"event": "CPI", "type": "report", "time": "2026-12-10T13:30:00Z", "forecast": "0.3%", "prev": "0.4%",
          "reported_period": "November"}
EFTS = {"hits": {"total": {"value": 1}, "hits": [
    {"_id": "0001689548-26-000086:praxisq32026pr.htm",
     "_source": {"ciks": ["0001689548"], "display_names": ["Praxis Precision Medicines, Inc.  (PRAX)  (CIK 0001689548)"],
                 "file_date": "2026-11-09", "form": "8-K"}}]}}
EXHIBIT = ("<html><body><p>Praxis Precision Medicines Provides Corporate Update.</p>"
           "<p>The NDA for relutrigine for the treatment of SCN2A and SCN8A DEEs remains under FDA review, with a "
           "PDUFA target action date of December 27, 2026.</p>"
           "<p>The New Drug Application (NDA) for ulixacaltamide was accepted with a PDUFA date of Jan. 29, 2027.</p>"
           "<p>This release contains forward-looking statements about the PDUFA date of December 27, 2026.</p>"
           "</body></html>")
FEDREG = {"count": 2, "results": [
    {"title": "Oncologic Drugs Advisory Committee; Notice of Meeting; Establishment of a Public Docket",
     "dates": "The meeting will be held on December 15, 2026, from 8:00 a.m. to 5:00 p.m. Eastern Time.",
     "abstract": "The Food and Drug Administration (FDA) announces a forthcoming public advisory committee meeting.",
     "html_url": "https://www.federalregister.gov/documents/2026/11/20/x", "publication_date": "2026-11-20"},
    {"title": "Tobacco Products Scientific Advisory Committee; Notice of Meeting",
     "dates": "The meeting will be held on December 3, 2026.", "html_url": "https://example.test/t"}]}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


def _run(name: str) -> dict:
    return base.run_request({"dataset": name, "params": {}})


def _econ_routes(http_mock, fed=FED, fed_status=200):
    http_mock.add("/events", TV)
    http_mock.add("/json/calendar.json", fed, status=fed_status)


def _fda_routes(http_mock):
    http_mock.add("/LATEST/search-index", EFTS)
    http_mock.add("/Archives/edgar/data/1689548/000168954826000086/praxisq32026pr.htm", EXHIBIT)
    http_mock.add("/api/v1/documents.json", FEDREG)


# ── the economic calendar ─────────────────────────────────────────────────────────────────────────────────────

def test_both_sources_land_in_economic_event_with_their_source_and_read_back(http_mock):
    _econ_routes(http_mock)
    row = _run(econ.NAME)
    assert row["result"] == "changed", row
    got = read.economic_calendar()
    by_event = {r["event"]: r for r in got}
    assert set(by_event) == {"Initial Jobless Claims", "CPI", "Speech - Governor Lisa D. Cook", "FOMC Meeting",
                             "Beige Book", "FOMC Minutes"}, \
        "a Fed statistical release, a 2019 meeting and TradingView's importance -1 rows are left out"
    assert by_event["FOMC Minutes"]["type"] == "report", "the minutes are not a rate decision (Earnings R6)"
    assert by_event["CPI"]["source"] == "tradingview" and by_event["CPI"]["type"] == "report"
    assert by_event["Initial Jobless Claims"]["forecast"] == "222" and by_event["CPI"]["prev"] == "325.1"
    assert by_event["Speech - Governor Lisa D. Cook"]["type"] == "fed-speaker"
    assert by_event["FOMC Meeting"]["type"] == "fomc" and by_event["FOMC Meeting"]["source"] == "fed"
    assert by_event["Beige Book"]["type"] == "report"
    # The Fed's times are New York times: 2:00 p.m. on 9 Dec 2026 is 19:00 UTC.
    assert by_event["FOMC Meeting"]["event_ts"] == datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc).timestamp()
    assert by_event["FOMC Meeting"]["reported_period"] == "Two-day meeting, December 8 - 9"


def test_a_day_with_the_keyless_sources_leaves_uws_rows_of_that_day_out_and_a_uw_only_day_reads_as_before(http_mock):
    from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_economic
    serve_economic({date(2026, 11, 23): [UW_CPI]})          # UW's frozen folder (its fetch is gone since 5 Dec)
    assert [(r["event"], r["source"]) for r in read.economic_calendar()] == [("CPI", "uw")]
    _econ_routes(http_mock)
    assert _run(econ.NAME)["result"] == "changed"
    got = read.economic_calendar()
    assert {r["source"] for r in got} == {"tradingview", "fed"}, "UW's CPI would be the same release twice"
    assert all(r["source"] != "uw" for r in read.economic_events())
    with serving.open_read("market") as con:
        stored = con.execute("SELECT source, count(*) FROM economic_event GROUP BY source ORDER BY 1").fetchall()
    assert dict(stored)["uw"] == 1, "UW's row is still stored: the key holds the source, so both CPI rows fit"


def test_a_run_where_one_source_fails_keeps_nothing(http_mock):
    """The News board retires what its newest fetch no longer lists, so a run must never keep one source alone."""
    _econ_routes(http_mock, fed={"events": []})
    row = _run(econ.NAME)
    assert row["result"] in ("skipped", "failed"), row
    assert read.economic_calendar() == []
    assert not list(econ.day_dir(date(2026, 11, 23)).glob("*.json.gz"))


@pytest.mark.parametrize("month, days, clock, expected", [
    ("2026-11", "19", "9:25 a.m.", datetime(2026, 11, 19, 9, 25)),
    ("2026-12", "9", "2:00 p.m.", datetime(2026, 12, 9, 14, 0)),
    ("2026-12", "8-9", "12:30 p.m.", datetime(2026, 12, 8, 12, 30)),
    ("2026-11", "19", "", None),
    ("2026-11", None, "9:25 a.m.", None),
    ("2026-02", "30", "9:00 a.m.", None),
])
def test_the_feds_month_day_and_clock_are_a_new_york_time(month, days, clock, expected):
    got = econ.fed_ts(month, days, clock)
    want = None if expected is None else expected.replace(tzinfo=ZoneInfo("America/New_York")).timestamp()
    assert got == want


# ── the FDA calendar ──────────────────────────────────────────────────────────────────────────────────────────

def test_pdufa_dates_from_an_8k_and_a_meeting_from_the_federal_register_land_in_fda_event(http_mock):
    _fda_routes(http_mock)
    row = _run(fda.NAME)
    assert row["result"] == "changed", row
    got = {(r["ticker"], r["drug"]): r for r in read.fda_calendar()}
    assert set(got) == {("PRAX", "relutrigine"), ("PRAX", "ulixacaltamide"),
                        ("", "Oncologic Drugs Advisory Committee")}, "tobacco and the forward-looking text are out"
    r = got[("PRAX", "relutrigine")]
    assert r["target_date"] == date(2026, 12, 27) and r["target_precision"] == fda.DAY
    assert r["catalyst"] == "PDUFA Date" and r["application_status"] == "NDA" and r["source"] == "sec"
    assert r["source_link"].endswith("/1689548/000168954826000086/praxisq32026pr.htm")
    assert got[("PRAX", "ulixacaltamide")]["target_date"] == date(2027, 1, 29), "a month cut short is read"
    meeting = got[("", "Oncologic Drugs Advisory Committee")]
    assert meeting["target_date"] == date(2026, 12, 15) and meeting["catalyst"] == "Advisory Committee Meeting"
    assert meeting["source"] == "federalregister"


def test_a_day_with_the_keyless_fda_sources_leaves_uws_rows_of_that_day_out(http_mock):
    """The FDA twin of the economic rule: UW's row of a day reads only until the SEC or the Federal Register has one."""
    from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_fda
    serve_fda({date(2026, 11, 23): [UW_PDUFA]})             # UW's frozen folder (its fetch is gone since 5 Dec)
    assert [(r["ticker"], r["source"]) for r in read.fda_calendar()] == [("IOVA", "uw")]
    _fda_routes(http_mock)
    assert _run(fda.NAME)["result"] == "changed"
    assert all(r["source"] != "uw" for r in read.fda_calendar()), "a keyless day hides UW's rows of that day"
    assert all(r["source"] != "uw" for r in read.fda_events())


def test_a_search_page_that_comes_back_empty_before_the_announced_total_fails_the_run(http_mock):
    """A short list would retire every row of the News board it lacks (PR #3160)."""
    first = {"hits": {**EFTS["hits"], "total": {"value": 150}}}
    http_mock.add("from=100", {"hits": {"total": {"value": 150}, "hits": []}})
    http_mock.add("/LATEST/search-index", first)
    _fda_routes(http_mock)
    assert _run(fda.NAME)["result"] == "failed"
    assert len(http_mock.calls("/LATEST/search-index")) >= 2
    assert not list(fda.day_dir(date(2026, 11, 23)).glob("*.json.gz"))


def test_a_filed_document_is_fetched_once(http_mock):
    _fda_routes(http_mock)
    _run(fda.NAME)
    _run(fda.NAME)
    assert len(http_mock.calls("/Archives/edgar/data/")) == 1


@pytest.mark.parametrize("text, day, precision", [
    ("a PDUFA target action date of March 15, 2027.", date(2027, 3, 15), "day"),
    ("a PDUFA date of Dec. 4, 2026", date(2026, 12, 4), "day"),
    ("a PDUFA date of Sept. 4, 2026", date(2026, 9, 4), "day"),
    ("PDUFA date in the first quarter of 2027", date(2027, 1, 1), "quarter"),
    ("PDUFA goal in Q3 2027", date(2027, 7, 1), "quarter"),
    ("PDUFA date expected 1H 2027", date(2027, 1, 1), "half"),
    ("PDUFA in the second half of 2027", date(2027, 7, 1), "half"),
    ("a mid-2027 PDUFA", date(2027, 7, 1), "mid"),
    ("PDUFA late 2027", date(2027, 10, 1), "late"),
    ("a PDUFA action date of February 2027", date(2027, 2, 1), "month"),
    ("NDA submission on track for Q2 2026; anticipated PDUFA date in Q1 2027 o Tablets", date(2027, 1, 1), "quarter"),
    ("PDUFA date for mRNA-1010 of August 5, 2027.", date(2027, 8, 5), "day"),
    ("a December 2026 PDUFA date for Quimilza", date(2026, 12, 1), "month"),
    ("a target action date of January 28, 2027, under the Prescription Drug User Fee Act (PDUFA).",
     date(2027, 1, 28), "day"),
    ("the PDUFA goal date for its mitapivat sNDA by three months, from November 1, 2026, to February 1, 2027.",
     date(2027, 2, 1), "day"),
    # A moved date is the new one, also without the old date's "from" (Grok on PR #3160); another event that moved is not.
    ("The PDUFA target action date of December 15, 2026 has been extended to March 15, 2027.", date(2027, 3, 15), "day"),
    ("The FDA extended the PDUFA goal date by three months to June 15, 2027.", date(2027, 6, 15), "day"),
    ("The FDA extended the PDUFA goal date for relutrigine by three (3) months, to June 15, 2027.", date(2027, 6, 15), "day"),
    ("The FDA has extended the PDUFA date to June 15, 2027.", date(2027, 6, 15), "day"),
    ("The December 15, 2026 PDUFA date was moved to March 15, 2027.", date(2027, 3, 15), "day"),
    ("The PDUFA date of March 15, 2027 is on track and the launch has been moved to June 15, 2027.", date(2027, 3, 15), "day"),
    ("The PDUFA date of March 15, 2027 for relutrigine is on track and the launch was moved to June 15, 2027.",
     date(2027, 3, 15), "day"),
    ("We have a PDUFA date of March 15, 2027 for X-101 and our cash runway has been extended to June 30, 2028.",
     date(2027, 3, 15), "day"),
    ("The PDUFA target action date of March 15, 2027 for relutrigine remains unchanged, and the Phase 3 readout was delayed "
     "to September 30, 2027.", date(2027, 3, 15), "day"),
    ("The PDUFA date of December 15, 2026 for relutrigine in SCN2A has been extended to March 15, 2027.", date(2027, 3, 15), "day"),
    ("a PDUFA target action date of December 15, 2026 (extended to March 15, 2027)", date(2027, 3, 15), "day"),
    ("The FDA extended the PDUFA date for LNTH-2501(Ga 68 edotreotide), the Company\u2019s PET diagnostic imaging kit for "
     "neuroendocrine tumors (NETs), by three months to June 29, 2026, to allow additional time", date(2026, 6, 29), "day"),
    ("PDUFA date of March 15, 2027 for X-101 \u2013 cash runway extended to June 30, 2028", date(2027, 3, 15), "day"),
    ("The PDUFA date of March 15, 2027 for relutrigine with the launch moved to June 15, 2027.", date(2027, 3, 15), "day"),
    ("a PDUFA date for vonoprazan that would allow us to launch prior to June 30, 2027", None, None),
    ("a PDUFA goal date of no later than June 30, 2027", date(2027, 6, 30), "day"),
    ("a PDUFA date on or about April 13, 2027", date(2027, 4, 13), "day"),
    ("a PDUFA target action date of [March 15, 2027]", date(2027, 3, 15), "day"),
    ("no date at all", None, None),
    # #3004: a date the word PDUFA does not own is no PDUFA date, and an unreadable one is not skipped for the next.
    ("the target PDUFA date is in late September of this year and we expect to launch in Q1 of 2027.", None, None),
    ("Target PDUFA Date in 2028 Peter Anastasiou to Succeed Jeffrey Dayno Effective January 1, 2027", None, None),
    ("February 28, 2027 PDUFA Target Action Date 2029+ Additional Potential Approvals", date(2027, 2, 28), "day"),
    ("sNDA filed Q4 2027 Potential PDUFA date with priority review Q1 2028 Potential launch", None, None),
])
def test_a_pdufa_date_is_read_with_its_precision(text, day, precision):
    got = [(d.day, d.precision) for d in fda.pdufa_dates(text)]
    assert got == ([(day, precision)] if day else [])


def _hit(doc: str, file_date: str, ticker: str = "TEST") -> dict:
    return {"doc": doc, "file_date": file_date, "url": "u", "display_names": [f"Test Inc.  ({ticker})  (CIK 0000000001)"]}


def _pdufa(*filings: tuple[str, list[str]], day: date = date(2026, 12, 26)) -> list[tuple]:
    """The rows of filings given as ``(file date, sentences)``: ``(drug, target day, precision)``."""
    hits = [_hit(f"d{i}", filed) for i, (filed, _) in enumerate(filings)]
    rows, _, _ = fda.sec_rows(hits, {f"d{i}": s for i, (_, s) in enumerate(filings)}, day)
    return sorted((r["drug"], r["target_date"], r["target_precision"]) for r in rows)


# The sentences of #3004's wrong rows, as the companies filed them (shortened), and what each one says.
@pytest.mark.parametrize("sentence, want", [
    pytest.param("BBP-418 for LGMD2I/R9 has a November 27, 2026 PDUFA date. - Encaleret for ADH1 has a May 8, 2027 PDUFA "
                 "date, with Priority Review, and the MAA is under EMA review with potential EU approval in the second half "
                 "of 2027.", [("Encaleret", date(2027, 5, 8), "day")], id="BBIO EU approval"),
    pytest.param("reach at least 90% of these centers by the PDUFA date. \u2022 the Company intends to submit a Marketing "
                 "Authorization Application for BBP-418 in the first half of 2028", [], id="BBIO European filing"),
    pytest.param("sBCC, for which we have a PDUFA date in late September of this year and expect to launch in Q1 of 2027.",
                 [], id="BFRI launch"),
    pytest.param("Troriluzole | BHV-4157 2H 2026 1H 2027 2H 2027 NDA Resubmission Accepted AdCom PDUFA Target Action Date",
                 [], id="BHVN chart heading"),
    pytest.param("EPX-100 PHASE 3 \u2022 Topline data expected in mid-2027 \u2022 Potential PDUFA in 2028", [],
                 id="HRMY trial data"),
    pytest.param("Pitolisant HD Phase 3 Topline Data in 2027, Target PDUFA Date in 2028 Peter Anastasiou to Succeed Jeffrey "
                 "Dayno, MD, as President and Chief Executive Officer Effective January 1, 2027", [], id="HRMY new CEO"),
    pytest.param("BEST1 Pivotal Study Start Q1 2027 LCA5 Phase 3 dosing initiation Oct 2026 PDUFA date for Phentolamine sNDA "
                 "Sept 2026 2H 2027 RHO clinical study initiation", [], id="IRD study starts"),
    pytest.param("Submission of remaining modules expected 2H 2026 Expect to receive PDUFA date at the time of acceptance for "
                 "filing of the nomlabofusp BLA", [], id="LRMR submission"),
    pytest.param("Lumvoa (veligrotug-vvze) approved on June 26, 2026, ahead of target PDUFA date and launched - Elegrobart BLA "
                 "submission planned for Q1 2027", [], id="VRDN submission"),
    pytest.param("August 25, 2026 U.S. PDUFA target action date for zanidatamab has potential to unlock a milestone \u2022 "
                 "Acquisition of Theravance expected to close in 2H 2026", [], id="ZYME acquisition"),
    pytest.param("The FDA granted Priority Review to the ARIKAYCE sNDA and set a target action date of January 28, 2027, under the "
                 "Prescription Drug User Fee Act (PDUFA). \u2022 Insmed plans to submit data in the fourth quarter of 2026",
                 [("ARIKAYCE", date(2027, 1, 28), "day")], id="INSM other date"),
    pytest.param("DECEMBER 22, 2026 CLENE ANNOUNCES December 22, 2026 FDA ACCEPTS NDA for CNM-Au8 \u25cf FDA assigns June 9, 2027 PDUFA "
                 "target action date and issues its Day 74 Letter", [("CNM-Au8", date(2027, 6, 9), "day")], id="CLNN other date"),
    pytest.param("cash will fund operations into late 2028, well past all three pending PDUFA action dates for bezuclastinib.",
                 [], id="COGT cash runway"),
    pytest.param("cash balances will support operations into the first quarter of 2027, beyond the target PDUFA date for INO-3107.",
                 [], id="INO cash runway"),
    pytest.param("FDA review of deramiocel and PDUFA date unaffected \u25cf Cash balance expected to support operations into Q4 2027",
                 [], id="CAPR cash runway"),
    pytest.param("PDUFA Date in August 2026 Phase 2b Program with PN-881 Planned to Initiate Early Q1 2027", [], id="PTGX study start"),
    pytest.param("QTORIN\u2122 rapamycin was accepted by the FDA with a February 28, 2027 PDUFA target action date. \u2022 Advanced "
                 "preparations for a U.S. launch in the first half of 2027", [("rapamycin", date(2027, 2, 28), "day")],
                 id="PVLA launch"),
    pytest.param("Nintedanib PRX-115 topline 2H 2027 NASP (sirolimus plus pegadricase) PDUFA Date \u2013 June 2026 Significant "
                 "milestone payments", [], id="PLX trial data"),
    # Not from a filing: a fiscal year and a drug class are no drug (Grok on PR #3160).
    pytest.param("The PDUFA target action date for relutrigine in FY2027 is March 15, 2027.",
                 [("relutrigine", date(2027, 3, 15), "day")], id="fiscal year"),
    pytest.param("a PDUFA date of March 15, 2027 for our GLP-1 agonist semaglutide", [("semaglutide", date(2027, 3, 15), "day")],
                 id="drug class"),
])
def test_a_pdufa_row_takes_only_the_date_and_the_drug_the_word_owns(sentence, want):
    assert _pdufa(("2026-11-30" if "June 9" not in sentence else "2026-12-22", [sentence])) == want


def test_a_chart_label_is_no_drug_and_the_date_goes_to_the_drug_beside_it():
    """PRAX "Eating" (#3004), the v2 page's next catalyst of 26 Dec 2026: a label of a survey chart."""
    chart = ("Everyday Moments Most Impacted by Essential Tremor Eating (dining with others) 210 (16%) Writing 289 (22%) "
             "Relutrigine First medicine designed for SCN2A and SCN8A DEEs Dec 27, 2026 PDUFA date 57")
    assert _pdufa(("2026-11-12", [chart])) == [("Relutrigine", date(2026, 12, 27), "day")]


def test_one_application_is_one_row_however_many_drugs_its_filings_name():
    """DYN (#3004): one PDUFA date, four rows, three of them other drugs of the company."""
    filings = [
        ("2026-07-29", ["PDUFA target action date set for January 21, 2027 - - IND cleared by FDA for DYNE-302 in FSHD",
                        "Key milestones for z-rostudirsen \u2022 Dyne\u2019s BLA was accepted (Prescription Drug User Fee Act (PDUFA) "
                        "target action date set for January 21, 2027). \u2022 Preclinical data for DYNE-253"]),
        ("2026-11-05", ["PDUFA target action date of January 21, 2027 - - data from the ACHIEVE trial of z-basivarsen",
                        "z-rostudirsen \u2022 Dyne\u2019s BLA is under review with a PDUFA target action date of January 21, 2027."])]
    assert _pdufa(*filings) == [("z-rostudirsen", date(2027, 1, 21), "day")]


def test_a_drug_written_with_and_without_a_capital_is_one_drug():
    """BBIO (#3004): "Encaleret" and "encaleret" stood beside each other; a moved date replaces the old one too."""
    assert _pdufa(("2026-07-22", ["NDA for Encaleret for ADH1 has a PDUFA date of May 7, 2027."]),
                  ("2026-10-29", ["the NDA for encaleret has a PDUFA target action date of May 8, 2027."])) == [
        ("encaleret", date(2027, 5, 8), "day")]


def test_one_filing_with_two_dates_for_one_drug_keeps_both():
    """COGT: bezuclastinib has one application a disease, each with its own date."""
    assert _pdufa(("2026-11-05", ["approval of bezuclastinib in NonAdvSM \u2013 PDUFA date of December 30, 2026 \u2022 approval of "
                                  "bezuclastinib in AdvSM \u2013 PDUFA date of June 29, 2027"])) == [
        ("bezuclastinib", date(2026, 12, 30), "day"), ("bezuclastinib", date(2027, 6, 29), "day")]


def test_a_newer_date_that_has_passed_still_replaces_the_older_one():
    """VNDA: August's "December 2026" was a day in October's filing; once that day is behind, the month is not ahead."""
    assert _pdufa(("2026-08-05", ["a December 2026 PDUFA date for imsidolimab"]),
                  ("2026-10-28", ["The BLA for imsidolimab has a PDUFA target action date of December 12, 2026."])) == []


def test_a_pdufa_day_without_a_drug_is_shown_as_its_day_and_counted():
    """MRK, ETON, VSTM: the date is right and the filing names the drug in no way a pattern reads."""
    rows, _, no_drug = fda.sec_rows([_hit("d", "2026-11-30")], {"d": ["The FDA has assigned a PDUFA date of September 17, 2027."]},
                                    date(2026, 12, 26))
    assert [(r["drug"], r["target_date"]) for r in rows] == [("PDUFA 2027-09-17", date(2027, 9, 17))]
    assert no_drug == ["TEST 2027-09-17"]


def test_a_pdufa_period_without_a_drug_is_counted_and_not_shown():
    """HRMY's slide "PDUFA date anticipated in Q1 2027" is its drug's 1 April 2027, told earlier and vaguer."""
    rows, _, no_drug = fda.sec_rows([_hit("d", "2026-05-07")], {"d": ["NDA submission 2Q26, PDUFA date anticipated in Q1 2027"]},
                                    date(2026, 12, 26))
    assert rows == [] and no_drug == ["TEST 2027-01-01"]


def test_a_nameless_day_of_a_drug_that_has_moved_does_not_stay():
    """PRAX: May's deck says "PDUFA September 27, 2026" on one slide and names relutrigine on another; June moved it."""
    assert _pdufa(("2026-05-07", ["NDA accepted with PDUFA September 27, 2026",
                                  "The relutrigine NDA has a PDUFA target action date of September 27, 2026."]),
                  ("2026-06-29", ["The relutrigine NDA has a PDUFA target action date of December 27, 2026."]),
                  day=date(2026, 8, 15)) == [("relutrigine", date(2026, 12, 27), "day")]


# #3004: right dates whose sentence names no drug; the application stands in the one or two sentences before.
@pytest.mark.parametrize("text, drug", [
    pytest.param("Gossamer Bio announced that the FDA has accepted the Company\u2019s New Drug Application (\u201cNDA\u201d) filing for "
                 "seralutinib for the treatment of pulmonary arterial hypertension. The FDA has set a PDUFA target action date of "
                 "September 17, 2027.", "seralutinib", id="GOSS"),
    pytest.param("The FDA accepted the Biologics License Application (BLA) resubmission for tabelecleucel in Epstein-Barr virus positive "
                 "post-transplant lymphoproliferative disease. The BLA has a PDUFA target action date of September 17, 2027.",
                 "tabelecleucel", id="ATRA, not the disease"),
    pytest.param("The FDA accepted Insmed\u2019s Supplemental New Drug Application (sNDA) for review of ARIKAYCE for lung disease. The FDA "
                 "set a target action date of September 17, 2027, under the Prescription Drug User Fee Act (PDUFA).", "ARIKAYCE",
                 id="INSM"),
    pytest.param("The FDA accepted the supplemental Biologics License Application for Reblozyl in adult patients. The acceptance was "
                 "supported by the Phase 3 INDEPENDENCE study. The FDA granted a PDUFA date of September 17, 2027.", "Reblozyl",
                 id="BMY, two sentences before"),
    pytest.param("KHINDIVI label expansion Prior Approval Supplement accepted for review and assigned September 17, 2027 PDUFA date.",
                 "KHINDIVI", id="ETON"),
    # A drug the sentence before only mentions is not the one the date is for.
    pytest.param("We are pleased with the continued strong growth of Fanapt\u00ae and the launch of NEREUS\u2122. The FDA has set a PDUFA "
                 "date of September 17, 2027.", "PDUFA 2027-09-17", id="VNDA, other drugs before"),
])
def test_a_date_whose_sentence_names_no_drug_takes_the_application_before_it(text, drug):
    assert _pdufa(("2026-11-30", fda.pdufa_sentences(f"<p>{text}</p>"))) == [(drug, date(2027, 9, 17), "day")]


def test_sec_requests_go_through_the_shared_sec_pace(http_mock, monkeypatch):
    """EDGAR answers an unpaced burst with 429 (measured 23 Nov 2026, after 264 calls): search and documents both
    take the run's SEC spacing."""
    from revenuechaser.rcdata.build.fundamentals import common
    paced = []
    real = common.sec_spacing
    monkeypatch.setattr(common, "sec_spacing", lambda ctx: paced.append(1) or real(ctx))
    _fda_routes(http_mock)
    _run(fda.NAME)
    assert len(paced) >= 2, "one search page and one document, both paced"


@pytest.mark.parametrize("sentence, file_date, day, want", [
    # A quarter that has begun is still ahead until it ends.
    ("The NDA for relutrigine has a PDUFA target action date in the fourth quarter of 2026.", "2026-08-01", date(2026, 11, 23),
     date(2026, 10, 1)),
    # A date before the word that is the filing's own day is not a target.
    ("On November 3, 2026, the FDA accepted the NDA for relutrigine; PDUFA review is underway.", "2026-11-03",
     date(2026, 11, 3), None),
    # A period before the word is judged by its end: Q4 2026 has not ended on 3 November.
    ("A decision in the fourth quarter of 2026 under PDUFA is expected for relutrigine.", "2026-11-03",
     date(2026, 11, 3), date(2026, 10, 1)),
    # The earliest words win: the period after PDUFA, not the day the company said it.
    ("The relutrigine PDUFA date is in Q3 2027, the Company said on November 20, 2026.", "2026-11-20", date(2026, 11, 24),
     date(2027, 7, 1)),
    # A moved target: "from <old> to <new>" is the new date.
    ("The FDA extended the relutrigine PDUFA target action date from December 15, 2026 to March 15, 2027.", "2026-11-20",
     date(2026, 11, 24), date(2027, 3, 15)),
    # The same shape with a date after the filing is a target.
    ("A decision on March 15, 2027 under PDUFA is expected for relutrigine.", "2026-11-03", date(2026, 11, 3),
     date(2027, 3, 15)),
])
def test_which_pdufa_dates_stay_on_the_calendar(sentence, file_date, day, want):
    hit = {"doc": "d", "file_date": file_date, "url": "u",
           "display_names": ["Praxis Precision Medicines, Inc.  (PRAX)  (CIK 0001689548)"]}
    rows, _, _ = fda.sec_rows([hit], {"d": [sentence]}, day)
    assert [r["target_date"] for r in rows] == ([want] if want else [])


def test_a_sentence_is_not_cut_at_us():
    doc = "<p>The U.S. Food and Drug Administration accepted the NDA for relutrigine with a PDUFA date of May 1, 2027.</p>"
    assert fda.pdufa_sentences(doc) == [
        "The U.S. Food and Drug Administration accepted the NDA for relutrigine with a PDUFA date of May 1, 2027."]


@pytest.mark.parametrize("sentence, name", [
    ("the FDA accepted the BLA for INO-3107 with a PDUFA date", "INO-3107"),
    ("Exhibit EX-99 says the NDA for relutrigine has a PDUFA date", "relutrigine"),
    ("approval of Zurzuvae (zuranolone) with a PDUFA date", "Zurzuvae"),
    ("The BLA has a PDUFA target action date of March 31, 2027.", None),
    # Market thread, 3 Dec 2026: the live snapshot named "disease" for five companies and "release" for three; an
    # ordinary word is skipped and the next match is the product, or there is none
    ("for patients with Fabry disease, with a PDUFA date of June 1, 2027", None),
    ("the application for dostarlimab in Fabry disease, with a PDUFA date", "dostarlimab"),
    ("a selective kinase inhibitor; the NDA has a PDUFA date", None),
    ("the FDA accepted, with a PDUFA date of May 1, 2027, the oral filing", None),
    ("the NDA for adult patients has a PDUFA date", None),
])
def test_the_product_a_sentence_names(sentence, name):
    assert fda.product(sentence) == name


# ── market 6 ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_market_6_keys_both_calendars_with_their_source_and_registers_the_two_new_datasets():
    assert serving.SERVING_SCHEMA_VERSION["market"] >= 6      # 7 since #1753: ``ai_debt``
    assert "source" in econ.KEY and "source" in fda.KEY
    for ds, table in ((econ.DATASET, econ.TABLE), (fda.DATASET, fda.TABLE)):
        assert DATASETS[ds.name] is ds and ds.kind == "market" and ds.cadence == "hourly"
        assert ds.tables == (table,), "the keyless dataset builds its table since UW's was removed (5 Dec 2026)"
        assert ds.starts_by_hand, "a new dataset starts by hand (decision F4)"


def test_spx_gammas_week_calendar_reads_the_store_and_not_uw(http_mock):
    """#1433: SPX Gamma's volatility calendar (A8) is the market store's, so the board asks UW for nothing here."""
    from revenuechaser.module_spx_gamma import snapshot as spx_snap, store_reads, vol_calendar
    assert store_reads.vol_calendar(date(2026, 11, 23))["stored"] is False, "nothing stored yet: says so"
    _econ_routes(http_mock)
    assert _run(econ.NAME)["result"] == "changed"
    out = store_reads.vol_calendar(date(2026, 11, 24))          # no snapshot of the 24th yet: the newest before it
    assert out["stored"] is True and out["source_as_of"] == "2026-11-23"
    week = vol_calendar.week_events(out["payload"], "2026-11-23")   # through Fri 27 Nov
    assert [r["event"] for r in week] == ["Initial Jobless Claims", "Beige Book"]
    assert week[0]["forecast"] == "222" and week[0]["local"] == "Wed 25 Nov 14:30"
    assert "economic_calendar" not in spx_snap.BASE_ENDPOINTS
