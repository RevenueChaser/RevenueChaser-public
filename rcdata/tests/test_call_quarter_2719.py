"""#2719: a transcript stored under the company's own name for its quarter is still the newest call."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import call_quarter as cq, read
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_special

REPORT = date(2026, 12, 8)
CALENDAR = {"latest_label": "2027Q3", "latest_report_date": REPORT, "latest_period_end": date(2026, 10, 31)}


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
    ("third quarter ended October 31, 2026", []), ("", []), (None, [])])
def test_the_quarters_a_text_names(text, names):
    assert cq.named(text) == names


@pytest.mark.parametrize("held, opening, calendar, release, label", [
    # LULU, TGT: the new call under the company's own name
    ("2026Q3", "Welcome to our third quarter fiscal 2026 call.", CALENDAR, OWN, "2027Q3"),
    # BJ: the call one quarter back, under the company's own name
    ("2026Q2", "Welcome to our second quarter fiscal 2026 call.", CALENDAR, OWN, "2027Q2"),
    # AEO, WOOF: the same label, but the call of a year ago
    ("2026Q3", "Welcome to our third quarter 2025 call.", CALENDAR, OWN, "2026Q3"),
    # a call that does not say which quarter it is of
    ("2026Q3", "Welcome to our call.", CALENDAR, OWN, "2026Q3"),
    # PRLD: an opening that names a coming quarter
    ("2025Q3", "We expect data in the first quarter 2026.", CALENDAR, OWN, "2025Q3"),
    # AIRI: a year-old call of a company that names its quarters as the calendar does
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR, _release("ACME Reports Third Quarter 2027 Results"), "2026Q3"),
    # AMZN: its release names last year's quarter first
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR,
     _release("Sales rose 10% compared with third quarter 2026.\n\nThird Quarter 2027 highlights"), "2026Q3"),
    # SCHW: a release that names another quarter only far down
    ("2026Q3", "Welcome to our third quarter 2026 call.", CALENDAR, _release("x" * cq.HEAD + " third quarter 2026"), "2026Q3"),
    # LFCR: the calendar's year end is out of date, the distance is three quarters
    ("2026Q2", "Welcome to our second quarter 2026 call.", {**CALENDAR, "latest_label": "2027Q2"}, OWN, "2027Q1"),
    # a release of another report, none, no calendar, and the calendar's own label
    ("2026Q3", "Our third quarter fiscal 2026.", CALENDAR, _release(OWN["text"], date(2026, 9, 1)), "2026Q3"),
    ("2026Q3", "Our third quarter fiscal 2026.", CALENDAR, None, "2026Q3"),
    ("2026Q3", "Our third quarter fiscal 2026.", None, OWN, "2026Q3"),
    ("2027Q3", "Our third quarter fiscal 2026.", CALENDAR, OWN, "2027Q3"),
    # never past the newest reported quarter
    ("2026Q4", "Our fourth quarter fiscal 2026.", CALENDAR, OWN, "2026Q4"),
])
def test_the_calendars_label_of_a_stored_call(held, opening, calendar, release, label):
    assert cq.calendar_label(held, calendar, _turns(opening, held), release) == label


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
