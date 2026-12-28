"""#2719: a transcript stored under the company's own name for its quarter is still the newest call."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import call_quarter as cq, read
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_special

REPORT = date(2026, 12, 8)
CALENDAR = {"fiscal_year_end_month": 1, "latest_label": "2027Q3", "latest_report_date": REPORT, "latest_period_end": date(2026, 10, 31)}


def _release(text, day=REPORT):
    return {"accession": "0001-26-9", "document": "ex991.htm", "filing_date": day, "text": text}


def _turns(opening, quarter="2026Q3"):
    return [{"quarter": quarter, "speaker": "Operator", "title": "Operator", "content": "Good day and welcome."},
            {"quarter": quarter, "speaker": "Jane CEO", "title": "CEO", "content": opening}]


OWN = _release("ACME Reports Third Quarter Fiscal 2026 Results\n\nRevenue rose from the third quarter of fiscal 2025.")


@pytest.mark.parametrize("text, names", [
    ("third quarter of fiscal 2026", ["2026Q3"]), ("THIRD QUARTER FISCAL YEAR 2026", ["2026Q3"]), ("Q3 2026 and Q4'26", ["2026Q3", "2026Q4"]),
    ("our fiscal 2026 third quarter", ["2026Q3"]), ("the 2026 second quarter", ["2026Q2"]), ("Q1 FY27", ["2027Q1"]),
    ("third fiscal quarter of 2026", ["2026Q3"]), ("third quarter 26 stores, Q3 25.4 million, fourth quarter 20% growth", []),
    ("Fourth Quarter and Full Year 2025", ["2025Q4"]), ("Q4 & Full Fiscal Year 2025", ["2025Q4"]), ("December 8, 2026 Third Quarter", []),
    ("3Q 2026, 3rd quarter 2026", ["2026Q3", "2026Q3"]), ("third\xa0quarter, fiscal 2026", ["2026Q3"]),
    ("third quarter fiscal 26.5 million", []), ("third quarter ended October 31, 2026", []), ("", []), (None, [])])
def test_the_quarters_a_text_names(text, names):
    assert cq.named(text) == names


def test_a_quarter_a_text_compares_with_is_not_its_own():
    text = "Up from the second quarter of 2026, compared to $1.2 billion in the third quarter of 2025. The third quarter of 2026 was strong."
    assert cq.named(text, own=True) == ["2026Q3"] and len(cq.named(text)) == 3


SEPTEMBER = {"fiscal_year_end_month": 9, "latest_label": "2026Q4", "latest_report_date": REPORT, "latest_period_end": date(2026, 9, 30)}
DECEMBER = {**SEPTEMBER, "fiscal_year_end_month": 12, "latest_label": "2026Q3"}
JUNE = {**SEPTEMBER, "fiscal_year_end_month": 6, "latest_period_end": date(2026, 6, 30)}


@pytest.mark.parametrize("held, opening, calendar, release, label", [
    # LULU, TGT: the new call under the company's own name
    ("2026Q3", "Welcome to our third quarter fiscal 2026 call.", CALENDAR, OWN, "2027Q3"),
    # BJ: the call one quarter back, under the company's own name
    ("2026Q2", "Welcome to our second quarter fiscal 2026 call.", CALENDAR, OWN, "2027Q2"),
    # AEO, WOOF: the same label, but the call of a year ago
    ("2026Q3", "Welcome to our third quarter 2025 call.", CALENDAR, OWN, "2026Q3"),
    # BKE: that call names the quarter it is compared with first
    ("2026Q3", "Up from the third quarter of fiscal 2024. In the third quarter 2025 we grew.", CALENDAR, OWN, "2026Q3"),
    # the same year-old call beside a look at the year ahead
    ("2026Q3", "Welcome to our third quarter 2025 call. We open stores in the third quarter of 2026.", CALENDAR, OWN, "2026Q3"),
    # SHOE, FLYX: it could be either, and the opening fits neither
    ("2026Q3", "We expect growth in the first quarter 2027.", CALENDAR, OWN, None), ("2026Q3", "Welcome to our call.", CALENDAR, OWN, None),
    ("2026Q3", "The first quarter 2026 is strong after the third quarter 2025.", CALENDAR, OWN, None),
    # RH, KR: nothing named, but as the company's name it would be a quarter not reported yet
    ("2026Q4", "Welcome to our call.", CALENDAR, OWN, "2026Q4"),
    # LOT: a half-year reporter with no release
    ("2026Q2", "Welcome to the First Half 2026 earnings conference call. Sales start in the fourth quarter.", JUNE, None, None),
    # CAAS, IMCR, TAK: a half named beside the quarter, a half that is not the one last reported
    ("2026Q2", "Welcome to our second quarter call. The first half of 2026 was strong.", DECEMBER, None, "2026Q2"),
    ("2025Q4", "Welcome to our full year 2025 call. We launch in the first half of 2026.", JUNE, None, "2025Q4"),
    ("2026Q2", "Welcome to our call. We expect a stronger second half of 2026.", DECEMBER, None, "2026Q2"),
    ("2025Q3", "Welcome to our call. We launch in the first half of 2026.", DECEMBER, None, "2025Q3"),
    # GUTS: its release speaks more of the quarters to come than of its own
    ("2026Q3", "Welcome to our third quarter 2026 call.", SEPTEMBER,
     _release("Third Quarter 2026 Results. Data in the fourth quarter of 2026, a filing in the fourth quarter of 2026."), "2026Q4"),
    # a title without its year, before another quarter
    ("2026Q3", "Welcome to our third quarter 2026 call.", SEPTEMBER,
     _release("Fourth Quarter Results. Revenue was $1.4 billion. The third quarter of fiscal 2026 was weak."), "2026Q3"),
    ("2026Q3", "Welcome to our third quarter fiscal 2026 call.", CALENDAR,
     _release("Third Quarter Results. We expect a fourth quarter 2026 gain."), "2026Q3"),
    # QNT: a new listing whose year end the calendar has wrong; and its call of the quarter before
    ("2026Q3", "Welcome to our third quarter 2026 call.", SEPTEMBER, OWN, "2026Q4"),
    ("2026Q2", "Welcome to our second quarter 2026 call.", SEPTEMBER, OWN, "2026Q3"),
    # ADIG: such a release gives a guide for the quarter the calendar names; a company whose year does end in September
    ("2026Q3", "Welcome to our third quarter 2026 call.", SEPTEMBER, _release("Third Quarter 2026 Results. Guide for the fourth quarter of 2026."), "2026Q4"),
    ("2026Q3", "Welcome to our third quarter 2026 call.", SEPTEMBER, _release("Fourth Quarter and Fiscal 2026 Results. Third quarter 2026 was weak."), "2026Q3"),
    # a release whose own title is not understood, up on the quarter before or on the year before
    ("2026Q2", "Welcome to our second quarter 2026 call.", DECEMBER, _release("Quarterly results. It fell in the second quarter of 2026."), "2026Q2"),
    ("2025Q3", "Welcome to our third quarter 2025 call.", DECEMBER, _release("Recorded in the third quarter of 2025."), "2025Q3"),
    # AIRI: a year-old call of a company that names its quarters as the calendar does
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR, _release("ACME Reports Third Quarter 2027 Results"), "2026Q3"),
    # AMZN: its release names last year's quarter first
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR,
     _release("Sales rose 10% compared with third quarter 2026.\n\nThird Quarter 2027 highlights"), "2026Q3"),
    # SCHW: a release that names another quarter only far down
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR, _release("x" * cq.HEAD + " third quarter 2026"), "2026Q3"),
    # a release of another report, none, no calendar, and the calendar's own label
    ("2026Q3", "Our third quarter fiscal 2026.", CALENDAR, _release(OWN["text"], date(2026, 9, 1)), "2026Q3"),
    ("2026Q3", "Our third quarter fiscal 2026.", CALENDAR, None, "2026Q3"), ("2026Q3", "", CALENDAR, None, "2026Q3"),
    ("2026Q3", "Our third quarter fiscal 2026.", None, OWN, "2026Q3"),
    ("2027Q3", "Our third quarter fiscal 2026.", CALENDAR, OWN, "2027Q3"),
    # never past the newest reported quarter
    ("2026Q4", "Our fourth quarter fiscal 2026.", CALENDAR, OWN, "2026Q4"),
])
def test_the_calendars_label_of_a_stored_call(held, opening, calendar, release, label):
    assert cq.calendar_label(held, calendar, _turns(opening, held), release) == label


def test_a_call_that_could_be_of_either_quarter_gives_both():
    """UMAC: whichever it is, it is an older call; FLYX and SHOE have no one label."""
    calendar = {**SEPTEMBER, "latest_label": "2026Q4"}
    assert cq.readings("2025Q4", calendar, _turns("We look to the first quarter 2026.", "2025Q4"), OWN) == ["2025Q4", "2026Q1"]


@pytest.mark.parametrize("opening, accession, report", [
    ("Welcome to our third quarter fiscal 2026 call.", "ACME:2026Q3+0001-26-9", REPORT),
    ("Welcome to our third quarter 2025 call.", "ACME:2026Q3", None)])
def test_the_newest_call_under_its_own_name_gets_its_release_its_officer_filings_and_its_days(monkeypatch, opening, accession, report):
    monkeypatch.setattr(earnings_call, "_ready", lambda: None)
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": "ACME", "quarter": "2026Q3"}])
    monkeypatch.setattr(read, "fundamental_companies", lambda t: [{"cik": "42", "ticker": "ACME"}])
    monkeypatch.setattr(read, "earnings_transcript", lambda t: [{**x, "ticker": "ACME"} for x in _turns(opening)])
    monkeypatch.setattr(read, "fiscal_calendar", lambda t: [{**CALENDAR, "ticker": "ACME"}])
    monkeypatch.setattr(read, "form_release", lambda c: [{**OWN, "cik": "42"}])
    monkeypatch.setattr(read, "sec_reads", lambda c, q: [])
    monkeypatch.setattr(read, "filing_items", lambda c, form: [
        {"cik": "42", "accession": "0001-26-7", "filing_date": date(2026, 11, 1), "item": "5.02"}])
    call = earnings_call.inputs(["42"])[0]["42"]
    assert (call.accession, call.report_date) == (accession, report)
    assert ("0001-26-7" in call.text) == ("Third Quarter Fiscal 2026 Results" in call.text) == (report is not None)
    third = earnings_special.inputs(["42"])[0]["42"]
    assert third.accession == "ACME:2026Q3"
    assert ("Results released: 2026-12-08" in third.text) == ("ended: 2026-10-31" in third.text) == (report is not None)
