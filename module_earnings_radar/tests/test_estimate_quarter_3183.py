"""R1 scores no estimate that is about another quarter than the card's report (#3183). Offline; every row is made up."""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import composite, store_reads, stored_inputs
from revenuechaser.module_earnings_radar.rules import rule1_drivers
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_estimates
from revenuechaser.module_earnings_radar.tests.test_open_reports_2830 import FINNHUB, MON, OLD, PERIOD, _result, _row, ask  # noqa: F401 - a fixture
from revenuechaser.module_earnings_radar.tests.test_shown_fields_2819 import NOW, _pipeline

ROW = {"eps_trend_current": 1.2, "eps_trend_30d": 1.0, "eps_rev_up_30d": 4, "eps_rev_down_30d": 0}
SEP, DEC = date(2026, 9, 30), date(2026, 12, 31)
LATE = date(2027, 1, 11)                     # 103 days after 30 September


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


@pytest.fixture
def store(monkeypatch):
    """``store(filed=[(form, period)], results=[row])``: what the store holds about company 1."""
    def fill(filed=(), results=()):
        read = stored_inputs.market_read
        monkeypatch.setattr(read, "filing_items", lambda ciks, form, since=None: [
            {"cik": "1", "form": f, "item": None, "filing_date": date(2026, 11, 12), "report_date": period}
            for f, period in filed if f == form and "1" in ciks and since <= date(2026, 11, 12)])
        monkeypatch.setattr(read, "earnings_reported", lambda cik=None, since=None: list(results))
    fill()
    return fill


def _is(day, end, awaited=None, cik="1") -> str:
    return stored_inputs.estimate_quarters({"ZQAA": (cik, day, awaited, end)})["ZQAA"]


# ── which quarter the row is about ───────────────────────────────────────────

@pytest.mark.parametrize("why, day, end, awaited, right", [
    ("the quarter before the report", MON, SEP, None, True),
    ("a hundred days after its end", date(2027, 1, 8), SEP, None, True),
    ("one day more, and no calendar names it", date(2027, 1, 9), SEP, None, False),
    ("it ends on the day of the report", MON, MON, None, False),
    ("the next quarter", MON, DEC, None, False),
    ("the calendar names the same quarter", MON, SEP, SEP, True),
    ("a 52-week company's quarter ends days earlier", MON, SEP, date(2026, 9, 26), True),
    ("their ends lie fifteen days apart", MON, SEP, date(2026, 10, 15), True),
    ("sixteen", MON, SEP, date(2026, 10, 16), False),
    ("the calendar names another quarter", MON, SEP, date(2026, 11, 30), False),
    ("the calendar names another quarter, long ago", LATE, SEP, DEC, False),
    ("years old", MON, date(2011, 3, 31), None, False),
])
def test_the_estimates_quarter_is_the_reports(store, why, day, end, awaited, right):
    got = _is(day, end, awaited)
    assert (got == stored_inputs.RIGHT) is right, why
    assert right or got == f"no data: the stored estimate is of the quarter to {end}, not of this report"


def test_without_a_day_nothing_is_said(store):
    assert _is(MON, None, SEP) == _is(None, SEP) == stored_inputs.UNDATED


# ── more than a hundred days: both labels can be old ─────────────────────────

def test_a_late_report_keeps_its_score_while_its_quarter_is_not_out(store):
    """ALP: the calendar and the estimate name September, the report is due 103 days after it."""
    assert _is(LATE, SEP, SEP) == stored_inputs.RIGHT
    store(filed=[("10-Q", date(2026, 6, 30))], results=[_result(date(2026, 8, 12), period=date(2026, 6, 30))])
    assert _is(LATE, SEP, SEP) == stored_inputs.RIGHT, "the quarter before it is out, not this one"


@pytest.mark.parametrize("form", stored_inputs.PERIODIC_FORMS)
def test_two_old_labels_after_a_filing_score_nothing(store, form):
    store(filed=[(form, SEP)])
    assert _is(LATE, SEP, SEP) == "no data: the estimates are of a quarter that is already reported"


def test_two_old_labels_after_a_stored_result_score_nothing(store):
    store(results=[_result(date(2026, 11, 12), period=SEP)])
    assert _is(LATE, SEP, SEP) == "no data: the estimates are of a quarter that is already reported"
    assert _is(MON, SEP, SEP) == stored_inputs.RIGHT, "up to a hundred days the named quarter decides"


def test_the_store_is_asked_from_the_hundred_and_first_day_and_for_this_company(store):
    store(filed=[("10-Q", SEP)])
    assert _is(date(2027, 1, 8), SEP, SEP) == stored_inputs.RIGHT
    assert _is(date(2027, 1, 9), SEP, SEP) == "no data: the estimates are of a quarter that is already reported"
    assert _is(date(2027, 1, 9), SEP, SEP, cik="2") == stored_inputs.RIGHT


def test_where_the_store_cannot_say_nothing_is_scored(store, monkeypatch):
    said = "no data: nothing says whether the quarter to 2026-09-30, which the estimate is of, is already reported"
    assert _is(LATE, SEP, SEP, cik=None) == said
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a, **k: 1 / 0)
    assert _is(LATE, SEP, SEP) == said


# ── from the store to the card ───────────────────────────────────────────────

@pytest.mark.parametrize("payload, end", [
    ({"period_end": {"endDate": "2026-09-30"}}, SEP), ({"period_end": {"endDate": "soon"}}, None), ({"period_end": None}, None), ({}, None), (None, None)])
def test_the_store_row_carries_its_quarters_end(rawstore_tmp_db, payload, end):
    serve_estimates([{"ticker": "ZQAA", "period": "0q", **ROW, "payload": None if payload is None else json.dumps(payload)}])
    rows, _ = store_reads.estimates(["ZQAA"])
    assert rows["ZQAA"]["quarter_end"] == end and rows["ZQAA"]["eps_trend_current"] == 1.2


def test_the_calendars_row_says_which_report_it_is(ask):  # noqa: F811
    (_, item), = ask([_row(MON, period=PERIOD)])
    event = runners._calendar_event(item, MON, "afterhours")
    assert (event["cik"], event["awaited_period"]) == ("1", PERIOD)


def test_a_period_the_calendar_corrected_is_the_newer_one(ask):  # noqa: F811
    """PKE: two snapshots of Alpha Vantage name the same day with two period ends. Finnhub's row, which names none, takes the newer,
    in whichever order the store gives them, and whether it is the later period or the earlier one (PKE's)."""
    day, right = date(2027, 1, 12), date(2026, 11, 30)
    for wrong in (PERIOD, date(2026, 12, 31)):
        old, new = _row(day, stamp=OLD, period=wrong), _row(day, period=right)
        for rows in ([new, old], [old, new]):
            (_, item), = ask([_row(day, source=FINNHUB), *rows], days=(day,))
            assert (item["source"], item["awaited_period"]) == ("Finnhub", right)


@pytest.mark.parametrize("listed", [[_row(MON, source=FINNHUB), _row(MON, period=date(2026, 11, 30))], [_row(MON, period=date(2026, 11, 30))]])
def test_the_period_a_calendar_took_back_moves_no_card(ask, listed):  # noqa: F811
    """PKE again: the older row was read as a second report on the day, and its period decided whether the report was out."""
    rows, days = [*listed, _row(MON, stamp=OLD, period=PERIOD)], (date(2026, 11, 9), date(2026, 12, 22), date(2026, 12, 24), MON)
    before = [("10-Q", date(2026, 11, 9), PERIOD)]
    assert [day for day, _ in ask(rows, days=days, filed=before)] == [MON], "that is the quarter before"
    own = [*before, ("10-Q", date(2026, 12, 22), date(2026, 11, 30))]
    assert [day for day, _ in ask(rows, days=days, filed=own)] == [date(2026, 12, 22)]


def _r1(end, awaited=None, day=MON):
    p = _pipeline(report=day.isoformat())
    p.cal_meta["ZQAA"] |= {"cik": "1", "awaited_period": awaited}
    p._estimates = {"ZQAA": {**ROW, "quarter_end": end}}
    p._warm_estimate_quarters(["ZQAA"])
    return p._score("ZQAA").rule_audit["rule1_drivers"], p.input_sources["estimate_quarters"]


def test_the_card_scores_only_the_estimate_of_its_own_report(store, monkeypatch, rawstore_tmp_db):
    audit, counts = _r1(SEP)
    assert audit["score"] == 100.0 and rule1_drivers.UNCONFIRMED not in audit["reasons"] and counts == {"right": 1}
    audit, counts = _r1(DEC)
    assert (audit["score"], audit["available"]) == (None, False) and counts == {"of another quarter": 1}
    assert audit["reasons"] == ["no data: the stored estimate is of the quarter to 2026-12-31, not of this report"]
    assert _r1(SEP, SEP, LATE)[1] == {"right": 1}
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a, **k: 1 / 0)
    assert _r1(SEP, SEP, LATE)[1] == {"not known": 1}, "a store that cannot be read is no wrong label"
    audit, counts = _r1(None)
    assert audit["score"] == 100.0 and audit["reasons"][-1] == "quarter not confirmed" and counts == {"undated": 1}


def test_new_records_can_be_told_from_old_ones():
    assert int(composite.SELECTION_VERSION) >= 11
