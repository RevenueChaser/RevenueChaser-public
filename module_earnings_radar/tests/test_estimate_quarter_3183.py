"""R1 scores no estimate that is about another quarter than the card's report (#3183). Offline; every row is made up."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from revenuechaser.app import runners
from revenuechaser.core import calendar
from revenuechaser.core.tests.board_js import run_board_js
from revenuechaser.module_earnings_radar import composite, report, store_reads, stored_inputs
from revenuechaser.module_earnings_radar.models import TradeCard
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
    """``store(filed=[(form, period[, filing day])], results=[row])``: what the store holds about company 1. ``KNOWN`` is a company whose
    quarter before is out."""
    def fill(filed=(), results=()):
        read = stored_inputs.market_read
        papers = [(f, period, *(day or [date(2026, 11, 12)])) for f, period, *day in filed]
        monkeypatch.setattr(read, "filing_items", lambda ciks, form, since=None: [
            {"cik": "1", "form": f, "item": None, "filing_date": day, "report_date": period}
            for f, period, day in papers if f == form and "1" in ciks and since <= day])
        monkeypatch.setattr(read, "earnings_reported", lambda cik=None, since=None: list(results))
    fill()
    return fill


KNOWN = [("10-Q", date(2026, 6, 30), date(2026, 8, 10))]
RIGHT, OPEN = stored_inputs.RIGHT, stored_inputs.OPEN
OTHER = "no data: the stored estimate is of the quarter to 2026-09-30, not of this report"
OUT = "no data: the estimates are of a quarter that is already reported"
UNSAID = "no data: nothing says whether the quarter to 2026-09-30, which the estimate is of, is already reported"


def _is(day, end, awaited=None, cik="1") -> str:
    return stored_inputs.estimate_quarters({"ZQAA": (cik, day, awaited, end)})["ZQAA"]


# ── which quarter the row is about ───────────────────────────────────────────

@pytest.mark.parametrize("why, day, end, awaited, said", [
    ("the quarter before the report, and no calendar names it", MON, SEP, None, OPEN),
    ("a hundred days after its end", date(2027, 1, 8), SEP, None, OPEN),
    ("one day more, and no calendar names it", date(2027, 1, 9), SEP, None, None),
    ("it ends on the day of the report", MON, MON, None, None),
    ("the next quarter", MON, DEC, None, None),
    ("the calendar names the next quarter as the estimate does", MON, DEC, DEC, None),
    ("the calendar names the same quarter", MON, SEP, SEP, RIGHT),
    ("a 52-week company's quarter ends days earlier", MON, SEP, date(2026, 9, 26), RIGHT),
    ("their ends lie forty-five days apart", MON, SEP, date(2026, 11, 14), RIGHT),
    ("forty-six", MON, SEP, date(2026, 11, 15), None),
    ("forty-five, the calendar's the earlier", MON, SEP, date(2026, 8, 16), RIGHT),
    ("forty-six, the calendar's the earlier", MON, SEP, date(2026, 8, 15), None),
    ("the calendar names another quarter", MON, SEP, date(2026, 11, 30), None),
    ("the calendar names another quarter, long ago", LATE, SEP, DEC, None),
    ("years old", MON, date(2011, 3, 31), None, None),
])
def test_the_estimates_quarter_is_the_reports(store, why, day, end, awaited, said):
    store(filed=KNOWN)
    assert _is(day, end, awaited) == (said or f"no data: the stored estimate is of the quarter to {end}, not of this report"), why


def test_without_a_day_nothing_is_said(store):
    assert _is(MON, None, SEP) == _is(None, SEP) == stored_inputs.UNDATED


# ── where the calendar alone does not decide, the store is asked (#3314) ─────

@pytest.mark.parametrize("awaited, asked", [
    (None, True), (SEP, False), (date(2026, 9, 15), False), (date(2026, 10, 15), False), (date(2026, 9, 14), True), (date(2026, 10, 16), True)])
def test_a_quarter_that_is_out_is_not_the_cards(store, awaited, asked):
    """AEHR and TGTX name no period; HOVR, NTRP and PKE name an end 16 to 31 days away. Up to fifteen days the calendar decides."""
    store(filed=[("10-Q", SEP)])
    assert _is(MON, SEP, awaited) == (OUT if asked else RIGHT)
    store(filed=KNOWN)
    assert _is(MON, SEP, awaited) == (OPEN if awaited is None else RIGHT)


@pytest.mark.parametrize("off, out", [(-16, False), (-15, True), (15, True), (16, False)])
def test_a_stored_quarter_is_the_estimates_up_to_fifteen_days_either_way(store, off, out):
    period = SEP + timedelta(days=off)
    store(filed=[("10-Q", period)])
    assert _is(MON, SEP) == (OUT if out else OPEN)
    store(results=[_result(date(2026, 11, 12), period=period)])
    assert _is(MON, SEP) == (OUT if out else OPEN)


def test_a_result_within_ten_days_of_the_quarters_end_is_the_quarter_befores(store):
    for day, said in ((date(2026, 10, 9), OPEN), (date(2026, 10, 10), OUT)):
        store(results=[_result(day, period=SEP)])
        assert _is(MON, SEP) == said


@pytest.mark.parametrize("form, filed, awaited, said", [
    ("10-Q", date(2026, 10, 23), None, OPEN), ("10-Q", date(2026, 10, 23), date(2026, 10, 31), RIGHT), ("10-Q", date(2026, 10, 26), None, OPEN),
    ("10-Q", date(2026, 10, 19), None, OUT), ("10-Q", date(2026, 8, 10), None, OUT),
    ("20-F", date(2026, 10, 23), None, OUT)])          # a yearly report can come beside the next quarter's own results
def test_a_result_that_came_with_the_filing_of_another_quarter_is_that_quarters(store, form, filed, awaited, said):
    store(filed=[(form, date(2026, 6, 30), filed)], results=[_result(date(2026, 10, 23), period=SEP)])          # IPST, #3330
    assert _is(MON, SEP, awaited) == said


def test_the_results_of_another_company_say_nothing(store):
    store(results=[_result(date(2026, 11, 12), period=SEP, cik="2")])
    assert _is(MON, SEP) == _is(LATE, SEP, SEP) == OPEN


def test_each_card_gets_the_answer_of_its_own_company_and_quarter(store):
    store(filed=[("10-Q", SEP), *KNOWN])
    asked = {"ZQAA": ("1", MON, None, SEP), "ZQBB": ("2", MON, None, SEP), "ZQCC": ("1", MON, None, date(2026, 11, 30)), "ZQDD": (None, MON, None, SEP)}
    assert stored_inputs.estimate_quarters(asked) == {"ZQAA": OUT, "ZQBB": OPEN, "ZQCC": OPEN, "ZQDD": OPEN}


@pytest.mark.parametrize("day", [MON, date(2027, 1, 11)])
@pytest.mark.parametrize("filed, results", [([("10-Q", SEP)], ()), ([], [_result(date(2026, 11, 10), period=SEP)])])
def test_of_two_labels_of_one_quarter_a_report_under_the_calendars_counts_too(store, day, filed, results):
    """The estimate ends on 31 August, the calendar names 30 September, and that quarter is out."""
    store(filed=filed, results=results)
    assert _is(day, date(2026, 8, 31), SEP) == OUT


@pytest.mark.parametrize("period, said", [(date(2026, 11, 30), OUT), (DEC, RIGHT)])
def test_a_results_ten_days_count_from_the_end_it_matches(store, period, said):
    """PKE: the estimate ends on 30 November, the calendar names 31 December. A result of 7 January is 38 days after the one and
    seven after the other."""
    store(results=[_result(date(2027, 1, 7), period=period)])
    assert _is(date(2027, 1, 14), date(2026, 11, 30), DEC) == said


def test_a_company_whose_last_report_is_old_is_unknown_beside_an_older_card_too(store):
    store(filed=[("10-Q", date(2025, 6, 30), date(2025, 8, 11))])
    asked = {"ZQAA": ("1", MON, date(2026, 10, 31), SEP), "ZQBB": ("1", date(2025, 11, 3), None, date(2025, 9, 30))}
    assert stored_inputs.estimate_quarters(asked) == {"ZQAA": OPEN, "ZQBB": OPEN}


# ── more than a hundred days: both labels can be old ─────────────────────────

def test_a_late_report_keeps_its_score_while_its_quarter_is_not_out(store):
    """RR: the calendar and the estimate name September, the report is due 103 days after it."""
    store(filed=KNOWN)
    assert _is(LATE, SEP, SEP) == RIGHT, "the quarter before it is out, not this one"
    store(results=[_result(date(2026, 8, 12), period=date(2026, 6, 30))])
    assert _is(LATE, SEP, SEP) == RIGHT


@pytest.mark.parametrize("form", stored_inputs.PERIODIC_FORMS)
def test_two_old_labels_after_a_filing_score_nothing(store, form):
    store(filed=[(form, SEP)])
    assert _is(LATE, SEP, SEP) == OUT


def test_two_old_labels_after_a_stored_result_score_nothing(store):
    store(results=[_result(date(2026, 11, 12), period=SEP)])
    assert _is(LATE, SEP, SEP) == OUT
    assert _is(MON, SEP, SEP) == RIGHT, "up to a hundred days the named quarter decides"


def test_the_store_is_asked_from_the_hundred_and_first_day(store):
    store(filed=[("10-Q", SEP)])
    assert _is(date(2027, 1, 8), SEP, SEP) == RIGHT
    assert _is(date(2027, 1, 9), SEP, SEP) == OUT


# ── a store that cannot tell ─────────────────────────────────────────────────

def test_a_company_without_any_stored_report_is_not_confirmed(store):
    assert _is(LATE, SEP, SEP) == _is(MON, SEP, date(2026, 10, 31)) == _is(MON, SEP) == OPEN


@pytest.mark.parametrize("filed, said", [
    ([("6-K", None, date(2026, 11, 19))], OPEN), ([("6-K", None, SEP)], RIGHT), ([("10-Q", date(2026, 6, 30)), ("6-K", None, date(2026, 11, 19))], RIGHT)])
def test_a_foreign_companys_6k_since_the_quarters_end_can_be_the_report(store, filed, said):
    """ALP: its 6-K of 19 November names no period. One from before the end, or of a company that files 10-Qs, is no sign."""
    store(filed=[("20-F", date(2025, 12, 31), date(2026, 4, 20)), *filed])
    assert _is(LATE, SEP, SEP) == said


def test_where_the_store_cannot_be_asked_only_an_unnamed_near_quarter_is_scored(store, monkeypatch):
    assert _is(LATE, SEP, SEP, cik=None) == UNSAID
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a, **k: 1 / 0)
    assert _is(LATE, SEP, SEP) == _is(MON, SEP, date(2026, 10, 31)) == UNSAID
    assert _is(MON, SEP) == OPEN and _is(MON, SEP, SEP) == RIGHT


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
    store(filed=KNOWN)
    audit, counts = _r1(SEP, SEP)
    assert audit["score"] == 100.0 and rule1_drivers.UNCONFIRMED not in " ".join(audit["reasons"]) and counts == {"right": 1}
    audit, counts = _r1(SEP)
    assert audit["score"] == 100.0 and audit["reasons"][0].endswith(", quarter not confirmed") and counts == {"not confirmed": 1}
    audit, counts = _r1(DEC)
    assert (audit["score"], audit["available"]) == (None, False) and counts == {"of another quarter": 1}
    assert audit["reasons"] == ["no data: the stored estimate is of the quarter to 2026-12-31, not of this report"]
    assert _r1(SEP, SEP, LATE)[1] == {"right": 1}
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a, **k: 1 / 0)
    assert _r1(SEP, SEP, LATE)[1] == {"not known": 1}, "a store that cannot be read is no wrong label"
    audit, counts = _r1(None)
    assert audit["score"] == 100.0 and audit["reasons"][0].endswith(", quarter not confirmed") and counts == {"undated": 1}


def test_the_drawn_card_says_that_the_quarter_is_not_confirmed(store, rawstore_tmp_db, tmp_path, monkeypatch):
    """The drawer prints one reason a rule, so the words stood in the record and nowhere on the page (1 Jan 2027, AEHR, ALP, PXED, TGTX)."""
    store(filed=KNOWN)
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    (tmp_path / "earnings").mkdir()
    cards = [TradeCard(ticker=ticker, name="Made Up Co", cluster="Tech", earnings_date=MON, report_time_label="PM", direction_score=0.0,
                       confidence_score=10.0, bias_label="NEUTRAL", expected_move_pct=5.0, eps_estimate="1.25", final_action="NO_TRADE",
                       rule_audit={"rule1_drivers": _r1(SEP, awaited)[0]}) for ticker, awaited in (("ZQOPEN", None), ("ZQRIGHT", SEP))]
    page = report.export_html(cards, [], {}, filename="earnings/card.html").read_text(encoding="utf-8")
    drawn = run_board_js(page, """
console.log(JSON.stringify(['ZQOPEN', 'ZQRIGHT'].map(function(t){ CUR_DETAIL.ticker = t; renderRuleList(); return _els['dr-rules'].innerHTML; })));
""", tmp_path)
    assert all("EPS estimate +20.0% over 30 days" in d for d in drawn)
    assert ["quarter not confirmed" in d for d in drawn] == [True, False]


def test_new_records_can_be_told_from_old_ones():
    assert int(composite.SELECTION_VERSION) >= 13
