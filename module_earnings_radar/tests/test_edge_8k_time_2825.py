"""Edge from the time EDGAR accepted each past report's 8-K (#2825; avo, 25 Dec 2026: companies that file one get it back, for
the others the cell says that the report time is not known). Offline; every name, time and figure is invented."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from revenuechaser.module_earnings_radar import pipeline, shown, stored_inputs, v2_split
from revenuechaser.module_earnings_radar.pipeline import nrc_from_card
from revenuechaser.module_earnings_radar.report import _edge_cell
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_earnings_radar.tests.test_shown_fields_2819 import (  # noqa: F401 - the clock is a fixture
    REPORTS, ROWS, SHOWN, _bars, _pipeline, _store_and_clock)

#: 16:05 New York of each report day, in UTC: winter time in December, summer time in the other three.
EVENINGS = [datetime(2025, 12, 18, 21, 5), datetime(2026, 3, 19, 20, 5), datetime(2026, 6, 18, 20, 5), datetime(2026, 9, 17, 20, 5)]
#: 07:00 New York of the same days.
MORNINGS = [datetime(2025, 12, 18, 12, 0), datetime(2026, 3, 19, 11, 0), datetime(2026, 6, 18, 11, 0), datetime(2026, 9, 17, 11, 0)]


def _card(times, after_close=True, report="2026-12-28", **kw):
    p = _pipeline(report=report, bars=_bars(after_close), **kw)
    p._releases = {} if times is None else {"ZQAA": times}
    return p._score("ZQAA")


@pytest.mark.parametrize(("utc", "session"), [
    (datetime(2026, 10, 27, 11, 0), "2026-10-27"),        # 07:00 on the day
    (datetime(2026, 10, 27, 13, 29), "2026-10-27"),       # 09:29
    (datetime(2026, 10, 27, 13, 30), None),               # 09:30: the market is open
    (datetime(2026, 10, 27, 19, 59), None),               # 15:59
    (datetime(2026, 10, 27, 20, 0), "2026-10-28"),        # 16:00
    (datetime(2026, 10, 28, 12, 0), "2026-10-28"),        # filed the morning after: the same session
    (datetime(2026, 10, 26, 21, 0), "2026-10-27"),        # filed the evening before
    (datetime(2026, 10, 28, 21, 0), None),                # the evening after: it would be the second session
    (datetime(2026, 10, 26, 19, 0), None),                # before the window
    (datetime(2026, 10, 29, 4, 0), None),                 # midnight after it: outside
])
def test_the_filing_time_names_the_session_that_first_traded_the_report(utc, session):
    assert shown.reaction_session("2026-10-27", [utc]) == session


def test_the_first_filing_in_the_window_counts_and_a_weekend_one_is_mondays():
    assert shown.reaction_session("2026-10-27", [datetime(2026, 10, 20, 11, 0), datetime(2026, 10, 27, 11, 0),
                                                 datetime(2026, 10, 28, 12, 0)]) == "2026-10-27"
    assert shown.reaction_session("2026-10-30", [datetime(2026, 10, 31, 13, 0)]) == "2026-11-02"
    assert shown.reaction_session("2026-10-31", [datetime(2026, 10, 31, 13, 0)]) == "2026-11-02"      # a Saturday report
    assert shown.reaction_session("2026-10-27", []) is None


@pytest.mark.parametrize(("times", "after_close"), [(EVENINGS, True), (MORNINGS, False)])
def test_edge_is_the_median_one_day_move_over_the_expected_move(times, after_close):
    """Moves of 8, 6, 4 and 10 %: the median is 7 %, against an expected move of 5 %."""
    card = _card(times, after_close)
    assert (card.edge_median_realized, card.edge_ratio) == (7.0, 1.4)
    assert card.edge_note == "1-day moves: 2026-09-17 +10.0%, 2026-06-18 +4.0%, 2026-03-19 -6.0%, 2025-12-18 +8.0%."
    assert ">1.40x<" in _edge_cell(card) and card.edge_note in _edge_cell(card)


def test_three_decided_reports_are_enough_and_two_are_not():
    in_session = datetime(2026, 9, 17, 15, 0)
    card = _card([*EVENINGS[:3], in_session])
    assert (card.edge_median_realized, card.edge_ratio) == (6.0, 1.2)
    card = _card([*EVENINGS[1:3], in_session])
    assert card.edge_ratio == 0.0 and card.edge_note.endswith("three of the last 4 reports. The filing times of the 8-Ks decide 2.")


def test_a_company_without_such_an_8k_says_that_its_report_time_is_not_known():
    cell = _edge_cell(_card(None))
    assert ">N/A<" in cell and ">report time not known<" in cell and "most often a foreign company" in cell
    unstored = _card([])                                   # it files 8-Ks, and their times are not stored yet
    assert "decide 0." in unstored.edge_note and "report time not known" not in _edge_cell(unstored)


def test_v2_shows_the_same_words(tmp_path):
    cards = radar_rows.cards()[:1]
    cards[0].edge_ratio, cards[0].edge_median_realized, cards[0].edge_note = 0.0, 0.0, shown.NO_RELEASE_TIME
    sections = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", cards))["sections"]
    cell = next(r["cells"]["edge"] for s in sections for r in s["rows"])
    assert (cell["t"], cell["sub"], cell["tip"]) == ("N/A", "report time not known", shown.NO_RELEASE_TIME)


def test_a_passed_report_a_missing_expected_move_and_a_short_history_say_so():
    assert "for a coming report only" in _card(EVENINGS, report="2026-12-22").edge_note
    p = _pipeline()
    p.cal_meta["ZQAA"].pop("expected_move_perc")
    p._releases = {"ZQAA": EVENINGS}
    assert p._score("ZQAA").edge_note == "No expected move is stored for this report."
    assert _card(EVENINGS, rows=ROWS[:2]).edge_note == "Edge needs three past reports. Stored: 2."
    gap = [b for b in _bars() if not "2026-03-01" < b["date"] < "2026-07-01"]          # two of the four without closes
    p = _pipeline(bars=gap)
    p._releases = {"ZQAA": EVENINGS}
    assert p._score("ZQAA").edge_note == "Edge needs three past 1-day moves. The stored closes give 2."


def test_a_report_that_is_out_before_the_calendars_day_has_no_edge():
    """The calendar still waits for 28 December and the result of the 22nd is stored: the option evening is after it."""
    out = {**ROWS[0], "report_date": date(2026, 12, 22), "period_end": date(2026, 11, 30)}
    card = _card(EVENINGS, rows=[*ROWS, out])
    assert card.edge_ratio == 0.0 and "This one is out" in card.edge_note


def test_the_cards_own_report_is_never_one_of_the_four():
    """A report of today whose result is stored already: the four before it count."""
    own = {**ROWS[0], "report_date": date(2026, 12, 24), "period_end": date(2026, 11, 30)}
    card = _card([*EVENINGS, datetime(2026, 12, 24, 11, 0)], report="2026-12-24", rows=[*ROWS, own])
    assert (card.edge_median_realized, card.edge_ratio) == (7.0, 1.4)


def test_no_rule_reads_the_one_day_moves(monkeypatch):
    """R4 has a field of its own for past moves; it stays empty, and nothing but Edge changes on the card."""
    seen = []
    real = pipeline.rule4_volatility.score
    monkeypatch.setattr(pipeline.rule4_volatility, "score", lambda opt: seen.append(opt) or real(opt))
    a, b = _card(EVENINGS), _card(None)
    assert a.edge_ratio and not b.edge_ratio
    assert {k for k in vars(a) if vars(a)[k] != vars(b)[k]} == {"edge_ratio", "edge_median_realized", "edge_note"} <= SHOWN
    assert seen[0] == seen[1] and seen[0]["hist_move_ratio"] is None and nrc_from_card(a, set()) == nrc_from_card(b, set())


def test_the_times_are_the_companys_8ks_with_results(monkeypatch):
    def row(cik, item, at):
        return {"cik": cik, "accession": "x", "form": "8-K", "item": item, "accepted_at": at}
    asked = {}

    def filed(ciks, form, since):
        asked.update(ciks=ciks, form=form, since=since)
        return [row("1", "2.02", EVENINGS[3]), row("1", "9.01", EVENINGS[3]), row("1", "8.01", MORNINGS[1]), row("1", "2.02", EVENINGS[0]),
                {k: v for k, v in row("2", "2.02", None).items() if k != "accepted_at"}]      # a file built before the column
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", filed)
    reported = {"ZQAA": ROWS, "ZQBB": [{**r, "cik": "2"} for r in ROWS], "ZQCC": [{**r, "cik": "3"} for r in ROWS], "ZQDD": []}
    assert stored_inputs.release_times(reported) == {"ZQAA": [EVENINGS[0], EVENINGS[3]], "ZQBB": []}
    assert asked == {"ciks": {"1", "2", "3"}, "form": "8-K", "since": date(2025, 12, 8)} and min(REPORTS) == "2025-12-18"
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a: 1 / 0)
    assert stored_inputs.release_times(reported) == {"ZQAA": [], "ZQBB": [], "ZQCC": []}, "a failed read calls no company foreign"
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a: [])
    assert stored_inputs.release_times(reported) == {"ZQAA": [], "ZQBB": [], "ZQCC": []}, "nor does an empty table"
    assert stored_inputs.release_times({}) == {}
