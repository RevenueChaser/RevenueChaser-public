"""The window around a report, for "Moves around earnings" (C47): which close is the last untouched one, which sessions stand
on either side of it, and that its first figure is the one the card shows. Offline; every price is invented."""
from __future__ import annotations

from datetime import date, datetime
from unittest import mock

import pytest

from revenuechaser.module_earnings_radar import around, shown
from revenuechaser.module_earnings_radar.tests import around_rows as rows


def test_41_sessions_by_the_exchanges_calendar_across_holidays():
    days = around.sessions(date(2025, 12, 23), date(2025, 12, 24))
    assert len(days) == 41 and days[20:23] == [date(2025, 12, 23), date(2025, 12, 24), date(2025, 12, 26)]
    assert days[0] == date(2025, 11, 24) and date(2025, 11, 27) not in days and date(2026, 1, 1) not in days


@pytest.mark.parametrize(("accepted", "day0", "first", "known"), [
    (datetime(2026, 10, 22, 20, 5), date(2026, 10, 22), date(2026, 10, 23), True),        # 16:05 New York: the next session trades it
    (datetime(2026, 10, 22, 11, 0), date(2026, 10, 21), date(2026, 10, 22), True),        # 07:00: that day's session does
    (datetime(2026, 10, 22, 15, 0), date(2026, 10, 21), date(2026, 10, 23), False),       # 11:00: nothing says which
])
def test_the_filing_time_decides_the_last_untouched_close(accepted, day0, first, known):
    session = shown.reaction_session("2026-10-22", [accepted])
    assert around.frame(date(2026, 10, 22), date.fromisoformat(session) if session else None) == (day0, first, known)


def test_a_line_starts_at_0_and_a_missing_close_is_a_gap_not_the_close_before():
    days = around.sessions(date(2026, 10, 22), date(2026, 10, 23))
    closes = {d: 40.0 + i for i, d in enumerate(days)}
    del closes[days[7]], closes[days[25]]
    line = around.path(closes, days)
    assert line[0] == 0 and line[20] == pytest.approx(0.5) and line[7] is None and line[25] is None and line[26] is not None
    assert around.moves(closes, days)[4] is None, "one week after: that session has no close"
    del closes[days[0]]
    assert around.path(closes, days) is None, "a young listing has no line"
    assert around.moves(closes, days)[:2] == [None, pytest.approx(60 / 50 - 1)], "and still its later figures"


@pytest.mark.parametrize("hour_known", [True, False])
def test_the_first_day_after_is_the_cards_own_figure(hour_known):
    with rows.stores(times=None if hour_known else []):
        got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)["reports"]
    card_bars = [{"date": r["session_date"].date().isoformat(), "close": r["close"]} for r in rows.bars(rows.TICKER, rows.jumps(), 0.002)]
    assert len(got) == 8 and {r["known"] for r in got} == {hour_known}
    for r, (day, *_) in zip(got, rows.REPORTS):
        exact = shown.move_1d(card_bars, shown.reaction_session(day, [rows.evening(day)]))
        assert r["own"]["moves"][3] == pytest.approx(exact if hour_known else shown.move_2d(card_bars, day))


def test_eight_reports_of_a_company_that_reports_twice_a_year_are_all_drawn():
    """Found live, 26 Dec 2026: the closes were read 900 days back, and 52 of 786 reports lost their line."""
    twice = [(f"{year}-{month}-20", 1.0, 0.9, 0.03) for year in (2026, 2025, 2024, 2023) for month in ("08", "02")]
    closes = rows.bars(rows.TICKER, rows.jumps(twice), 0.0005, first=date(2022, 6, 1))
    with rows.stores(reported=rows.earnings(twice), times=[], closes=closes):
        got = around.answer(rows.TICKER, None, rows.TODAY)["reports"]
    assert [r["own"]["line"] is not None for r in got] == [True] * 8


def test_a_day_history_far_before_the_oldest_report_still_marks_it():
    theirs = {"period_end": date(2024, 12, 31), "report_date": date(2024, 11, 1)}
    with rows.stores():
        with mock.patch.object(around.read, "earnings_report_history", lambda cik, since: [theirs] if theirs["report_date"] >= since else []):
            got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)["reports"]
    assert got[-1]["unsure"] == "2024-11-01" and not got[-1]["counts"]


def test_no_more_closes_are_read_than_the_oldest_report_needs():
    asked = []
    with rows.stores():
        real = around.prices.daily_bars
        with mock.patch.object(around.prices, "daily_bars", lambda names, basis, start: asked.append(start) or real(names, basis=basis, start=start)):
            got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)["reports"]
    assert asked == [date(2025, 1, 23) - around._LEAD] and got[-1]["own"]["line"][0] == 0


def test_the_coming_report_is_placed_by_the_cards_session():
    def coming(session, day="2026-12-28"):
        with rows.stores():
            return around.answer(rows.TICKER, {"day": day, "session": session, "implied": 6.4}, rows.TODAY)["coming"]
    assert [coming(s)["day0"] for s in ("AM", "PM")] == ["2026-12-24", "2026-12-28"]
    assert [coming(s)["known"] for s in ("AM", "PM", "")] == [True, True, False]
    assert not coming("AM")["out"] and [v for v in coming("AM")["own"]["line"][20:] if v is not None] == []
    out = coming("AM", "2026-12-16")
    assert out["out"] and out["day0"] == "2026-12-15" and sum(v is not None for v in out["own"]["line"][21:]) == 6, "out, and no result stored yet"


def test_the_cards_session_stands_against_an_8k_filed_later_the_same_day():
    """The card reads such an 8-K as filed after a morning release (``shown.release_time``), so the view does too."""
    evening = [datetime(2026, 12, 16, 21, 30)]                                                   # 16:30 New York
    with rows.stores(), mock.patch.object(around, "_result_times", lambda cik, since: evening):
        def day0(session):
            return around.answer(rows.TICKER, {"day": "2026-12-16", "session": session, "implied": 6.4}, rows.TODAY)["coming"]["day0"]
        assert [day0(s) for s in ("AM", "PM", "")] == ["2026-12-15", "2026-12-16", "2026-12-16"]


def test_a_past_day_that_nothing_confirms_has_no_path():
    with rows.stores():
        got = around.answer(rows.TICKER, {"day": "2026-12-16", "session": "AM", "implied": 6.4, "unconfirmed": True}, rows.TODAY)
    assert (got["coming"], got["implied"]) == (None, None) and len(got["reports"]) == 8
    assert got["why"] == "Nothing stored says that the report of 16 Dec 2026 came, so no path is drawn for it."


def test_a_report_more_than_four_weeks_away_has_no_line_and_the_panel_says_so():
    with rows.stores():
        got = around.answer(rows.TICKER, {**rows.CARD, "day": "2027-02-18"}, rows.TODAY)
    assert got["coming"] is None and got["why"] == "The next report, 18 Feb 2027, is more than four weeks away." and got["implied"] is None


def test_the_reports_of_a_company_whose_card_is_one_of_them_are_not_drawn_twice():
    with rows.stores():
        got = around.answer(rows.TICKER, {**rows.CARD, "day": "2026-10-22"}, rows.TODAY)
    assert (got["coming"], got["why"], len(got["reports"])) == (None, "", 8) and got["implied"]["pct"] == pytest.approx(0.064)


def test_stored_prices_that_end_too_early_are_said_so_and_not_called_a_far_report():
    old = rows.bars(rows.TICKER, rows.jumps(), 0.002, last=date(2026, 11, 20))
    with rows.stores(closes=old):
        got = around.answer(rows.TICKER, {**rows.CARD, "day": "2026-12-29"}, rows.TODAY)
    assert got["coming"] is None
    assert got["why"] == "The stored prices end on 20 Nov 2026, before the four weeks ahead of the next report, 29 Dec 2026."


def test_a_window_that_holds_a_second_report_names_it():
    close_by = [rows.REPORTS[0], ("2026-10-08", 1.2, 1.1, 0.04), *rows.REPORTS[1:]]
    with rows.stores(reported=rows.earnings(close_by)):
        got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)["reports"]
    assert [r["also"] for r in got[:3]] == [["2026-10-08"], ["2026-10-22"], []]


def test_the_closes_are_the_cards_splits_taken_out_and_dividends_left_in():
    asked = []
    with rows.stores():
        real = around.prices.daily_bars
        # undone before the made-up stores are, or the next test file reads them
        with mock.patch.object(around.prices, "daily_bars", lambda names, basis, start: asked.append(basis) or real(names, basis=basis, start=start)):
            around.answer(rows.TICKER, rows.CARD, rows.TODAY)
    assert asked == ["nominal"]
