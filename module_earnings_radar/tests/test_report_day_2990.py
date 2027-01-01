"""A report that came after the calendar's day (#2990), a past day without any sign of a report, and R1 once the report is out
(#3006). Offline; the companies' names stand for the cases of the issue, every row is made up."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.app import runners
from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import around, shown, stored_inputs, v2_split
from revenuechaser.module_earnings_radar.report import _edge_cell, _trade_by_iso
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_earnings_radar.tests.test_shown_fields_2819 import NOW, ROWS, _pipeline

FINNHUB, AV = stored_inputs.FINNHUB_CALENDAR_SOURCE, stored_inputs.AV_CALENDAR_SOURCE
TODAY = date(2026, 12, 24)                                          # Thursday, before the open
TUE, WED, THU, FRI, TUE2 = (date(2026, 12, d) for d in (15, 16, 17, 18, 22))
LAST_QUARTER = datetime(2026, 9, 17, 7, 0)
FRI_NOV = date(2026, 11, 20)
PAGE = [date(2026, 12, d) for d in (14, 15, 16, 17, 18, 21, 22, 23, 24)]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


class Store:
    """One company's rows, as the four readers of ``rcdata.read`` answer them."""

    def __init__(self, monkeypatch, day, when="", *, accepted=(), filed=(), results=(), listed=TODAY, second=None, awaited=None, ended=None):
        rows = [{"cik": "1", "ticker": "ZQAA", "report_date": day, "report_time": when, "eps_estimate": 1.0, "confirmed": False,
                 "source": FINNHUB, "source_as_of": TODAY, "fiscal_period_end": awaited}]
        rows += [{**rows[0], "report_date": date(2027, 3, 18), "report_time": ""},          # its next quarter, and another company
                 {**rows[0], "cik": "2", "ticker": "ZQZZ", "report_date": date(2027, 1, 20)}]
        if second:
            rows.append({**rows[0], "report_date": second, "report_time": "pre-market", "source": AV})
        utc = [a.replace(tzinfo=calendar.NY).astimezone(timezone.utc).replace(tzinfo=None) if a else None for a in accepted]
        eight = [{"cik": "1", "form": "8-K", "item": "2.02", "filing_date": a.date() if a else day, "report_date": day, "accepted_at": a} for a in utc]
        self.periodic = periodic = [{"cik": "1", "form": form, "item": None, "filing_date": on, "report_date": period} for form, on, period in filed]

        def items(ciks, form, since=None):
            if "1" not in ciks:
                return []
            return eight if form == "8-K" else [f for f in periodic if f["form"] == form and f["filing_date"] >= since]
        read = stored_inputs.market_read
        monkeypatch.setattr(read, "earnings_events", lambda start=None, end=None, **_: [
            r for r in rows if r["report_date"] >= start and (end is None or r["report_date"] <= end)])
        monkeypatch.setattr(read, "filing_items", items)
        monkeypatch.setattr(read, "earnings_reported", lambda cik=None, since=None: [
            {"cik": "1", "report_date": d, "period_end": ended, "eps_reported": 1.1} for d in results if since is None or d >= since])
        monkeypatch.setattr(read, "fundamental_companies", lambda names: [{"ticker": t, "cik": "1", "submissions_as_of": listed} for t in names])


def _event(days=PAGE) -> dict | None:
    return runners._fetch_calendar_days(list(days))[1].get("ZQAA")


def _is(event) -> tuple:
    return event["earnings_date"], event["earnings_time"], event["day_state"]


# ── the report came later than the calendar's day ────────────────────────────

LATE = {
    "GIS": (TUE, "pre-market", datetime(2026, 12, 17, 7, 2), (THU, "BMO")),
    "NKE": (WED, "post-market", datetime(2026, 12, 17, 16, 15), (THU, "AMC")),
    "PAYX": (THU, "pre-market", datetime(2026, 12, 22, 8, 35), (TUE2, "BMO")),
    "FCEL": (WED, "pre-market", datetime(2026, 12, 17, 7, 35), (THU, "BMO")),
    "after the close of a half day": (TUE2, "pre-market", datetime(2026, 12, 24, 13, 5), (TODAY, "AMC")),
    "a Saturday": (THU, "pre-market", datetime(2026, 12, 19, 9, 0), (date(2026, 12, 21), "BMO")),
    "during a session, days later": (TUE, "pre-market", datetime(2026, 12, 18, 11, 0), (FRI, "Other")),
}


@pytest.mark.parametrize("case", LATE)
def test_the_8k_moves_the_card_to_the_reports_own_day(monkeypatch, case):
    day, when, accepted, (own, session) = LATE[case]
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 12, 24, 19, 0, tzinfo=timezone.utc))
    Store(monkeypatch, day, when, accepted=[LAST_QUARTER, accepted])
    event = _event()
    assert _is(event) == (own, session, "out") and event["calendar_date"] == day.isoformat()
    assert event["day_note"] == (f"Finnhub's calendar named {day}. The 8-K with results was accepted on "
                                 f"{accepted:%Y-%m-%d} at {accepted:%H:%M} New York time.")


def test_the_reports_day_finds_the_company_when_the_calendars_was_not_asked_for(monkeypatch):
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 17, 16, 15)])
    assert _is(_event([THU])) == (THU, "AMC", "out"), "today's page would miss a company the calendar put on yesterday"
    assert _is(_event([WED])) == (THU, "AMC", "out") and _event([FRI]) is None
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER])
    assert _event([THU]) is None


def test_a_stored_result_says_the_day_against_a_later_8k(monkeypatch):
    """Counted 27 Dec 2026: where the two disagree by two sessions or more, the stored day is the right one two times in three."""
    eight = datetime(2026, 12, 21, 7, 0)
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, eight], results=[WED])
    event = _event()
    assert _is(event) == (WED, "AMC", "out") and event["calendar_date"] == ""
    assert event["day_note"] == ("The result is stored for 2026-12-16, as the calendar said. The 8-K with results was accepted on "
                                 "2026-12-21 at 07:00 New York time.")
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, eight], results=[FRI])
    assert _is(_event()) == (FRI, "Other", "out") and _event()["day_note"].endswith("The result is stored for 2026-12-18.")
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 18, 16, 30)], results=[FRI])
    assert _is(_event()) == (FRI, "AMC", "out")
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 16, 16, 15)], results=[THU])
    assert _is(_event()) == (WED, "AMC", "out"), "the calendar and the 8-K agree"
    assert _event()["day_note"].endswith("at 16:15 New York time. The result is stored for 2026-12-17.")
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 17, 7, 35)], results=[THU])
    assert _is(_event()) == (THU, "BMO", "out"), "the 8-K and the stored result name the next morning"
    Store(monkeypatch, TUE, "pre-market", accepted=[LAST_QUARTER, datetime(2026, 12, 16, 18, 5)], results=[THU])
    assert _is(_event()) == (THU, "BMO", "out"), "the evening before: the stored day is the first session that trades it"
    Store(monkeypatch, WED, "post-market", results=[date(2026, 12, 19)])
    assert _is(_event()) == (date(2026, 12, 21), "Other", "out"), "a result stored on a Saturday"
    Store(monkeypatch, THU, "pre-market", accepted=[LAST_QUARTER, eight], results=[WED])
    assert _is(_event()) == (THU, "BMO", ""), "out before the calendar's day: as before"


def test_the_10q_moves_the_card_where_no_8k_with_results_is_stored(monkeypatch):
    quarter = date(2026, 10, 31)
    Store(monkeypatch, WED, "post-market", filed=[("10-Q", FRI, quarter)])
    event = _event()
    assert _is(event) == (FRI, "Other", "out") and "The 10-Q was filed on 2026-12-18" in event["day_note"]
    Store(monkeypatch, WED, "post-market", filed=[("10-Q", FRI, quarter)], results=[WED])
    assert _is(_event()) == (WED, "AMC", ""), "a stored result says the day; the 10-Q often follows days later"
    Store(monkeypatch, WED, "post-market", filed=[("10-Q", FRI, date(2026, 7, 31))], awaited=quarter)
    assert _is(_event()) == (WED, "AMC", ""), "the 10-Q of the quarter before"
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 14, 7, 0)], filed=[("10-Q", FRI, quarter)])
    assert _is(_event()) == (WED, "AMC", ""), "an early 8-K is stored: the 10-Q's day is not the report's"


# ── the calendar's day stands ────────────────────────────────────────────────

STANDS = {
    "accepted at 18:05 on the day itself, which EDGAR dates on the next": (WED, "post-market", [datetime(2026, 12, 16, 18, 5)], "out"),
    "the next morning, before the first session that trades it": (WED, "post-market", [datetime(2026, 12, 17, 8, 0)], "out"),
    "filed late, during that session": (WED, "post-market", [datetime(2026, 12, 17, 11, 20)], "out"),
    "filed late, during the session after a morning report": (WED, "pre-market", [datetime(2026, 12, 17, 11, 20)], "out"),
    "the evening of a morning's day": (WED, "pre-market", [datetime(2026, 12, 16, 16, 5)], "out"),
    "an early 8-K alone moves nothing (avo, 24 Dec 2026)": (THU, "pre-market", [datetime(2026, 12, 8, 7, 0)], ""),
    "eleven days later is another matter": (date(2026, 12, 11), "pre-market", [datetime(2026, 12, 22, 7, 0)], ""),
}


@pytest.mark.parametrize("case", STANDS)
def test_the_calendars_day_stands(monkeypatch, case):
    day, when, accepted, state = STANDS[case]
    Store(monkeypatch, day, when, accepted=[LAST_QUARTER, *accepted])
    event = _event([date(2026, 12, 11), *PAGE])
    assert _is(event) == (day, "AMC" if when == "post-market" else "BMO", state)
    assert (event["calendar_date"], event["day_note"], event["report_time"]) == ("", "", when)


# ── no sign of a report ──────────────────────────────────────────────────────

def test_a_past_day_without_a_sign_takes_the_second_calendars_later_day(monkeypatch):
    """CAG: Finnhub said 17 December, nothing was filed, Alpha Vantage says 6 January."""
    january = date(2027, 1, 6)
    Store(monkeypatch, THU, "pre-market", accepted=[LAST_QUARTER], second=january)
    event = _event()
    assert _is(event) == (january, "BMO", "coming") and event["calendar_date"] == "2026-12-17"
    assert event["day_note"].endswith("so nothing says that this report is out. The second calendar names 2027-01-06.")
    for second in (None, date(2027, 3, 18), date(2026, 12, 23)):     # none; the next quarter's; a day that has passed too
        Store(monkeypatch, THU, "pre-market", accepted=[LAST_QUARTER], second=second)
        event = _event()
        assert _is(event) == (THU, "BMO", "unconfirmed") and event["calendar_date"] == "", second


@pytest.mark.parametrize("why, more", [
    ("a foreign company files no 8-K with results", {}),
    ("the list of filings is as old as the report's session", {"accepted": [LAST_QUARTER], "listed": FRI}),
    ("the list of filings was never read", {"accepted": [LAST_QUARTER], "listed": None}),
    ("a result is stored near the day", {"accepted": [LAST_QUARTER], "results": [WED]}),
    ("an 8-K without a stored time", {"accepted": [LAST_QUARTER, None]}),
    ("its 10-Q was filed that day", {"accepted": [LAST_QUARTER], "filed": [("10-Q", THU, date(2026, 10, 31))]}),
])
def test_nothing_is_claimed_where_the_store_cannot_know(monkeypatch, why, more):
    Store(monkeypatch, THU, "pre-market", second=date(2027, 1, 6), **more)
    assert _is(_event()) == (THU, "BMO", ""), why


def test_an_old_result_of_a_company_with_10qs_counts_only_beside_a_filing(monkeypatch):
    """IPST (#3330): a result dated 30 November, three days after the company said that its 10-Q was late, held up its past day."""
    last, stored, day = ("10-Q", date(2026, 10, 23), date(2026, 6, 30)), date(2026, 11, 30), date(2026, 12, 21)

    def event(day, *filed, **more):
        Store(monkeypatch, day, "post-market", accepted=[datetime(2026, 8, 14, 7, 0)], results=[stored], filed=filed, **more)
        return _event([day])
    assert _is(event(day, last)) == (day, "AMC", "unconfirmed") and "no result is stored since" in event(day, last)["day_note"]
    assert _is(event(day, last, ("10-Q", date(2026, 12, 8), date(2026, 9, 30)))) == (day, "AMC", ""), "filed eight days after the result"
    assert _is(event(day, ("6-K", date(2026, 10, 23), None))) == (day, "AMC", ""), "a foreign company"
    late = ("10-Q", date(2026, 12, 15), date(2026, 9, 30))
    assert _is(event(stored, last, late, awaited=date(2026, 9, 30))) == (stored, "AMC", ""), "the calendar speaks for the result too"


def test_a_10q_of_another_quarter_does_not_stand_by_an_old_result(monkeypatch):
    """CELU and SEGG (#3330): a result of September stored for the day of June's late 10-Q hid the 10-Q of September that came in December."""
    june, september = date(2026, 6, 30), date(2026, 9, 30)
    stored, day, out = date(2026, 11, 2), date(2026, 12, 10), date(2026, 12, 16)
    spring, late, own = ("10-Q", date(2026, 10, 8), date(2026, 3, 31)), ("10-Q", stored, june), ("10-Q", out, september)

    def event(*filed, awaited=september):
        Store(monkeypatch, day, "post-market", accepted=[datetime(2026, 8, 14, 7, 0)], filed=filed, results=[stored], ended=september, awaited=awaited)
        return _event([stored, day, out])
    seen = event(spring, late, own)
    assert (seen["earnings_date"], seen["day_state"]) == (out, "out") and "The 10-Q was filed on 2026-12-16" in seen["day_note"]
    assert _is(event(spring, late, awaited=None)) == (day, "AMC", "unconfirmed")
    assert _is(event(spring, ("10-Q", stored, september), awaited=None)) == (day, "AMC", ""), "the paper of its own quarter stands by the result"


# ── signs from long before the calendar's day, and reports long after it (#3497) ──────────────────────

def test_the_quarter_before_does_not_hold_the_card(monkeypatch):
    """CIIT: the 10-K of July and its 8-K came days after October's quarter ended, and a result was stored under October for that day."""
    day, july, october = date(2026, 12, 10), date(2026, 7, 31), date(2026, 10, 31)
    old, new = datetime(2026, 11, 5, 17, 10), datetime(2026, 12, 14, 17, 17)
    filed = [("10-K", date(2026, 11, 4), july), ("10-Q", date(2026, 12, 14), october)]

    def event(**more):
        Store(monkeypatch, day, "post-market", **{"accepted": [LAST_QUARTER, old, new], "filed": filed, "results": [date(2026, 11, 4)],
                                                  "ended": october, "awaited": october, **more})
        return _event([day, *PAGE])
    assert _is(event()) == (date(2026, 12, 14), "AMC", "out") and "accepted on 2026-12-14 at 17:17" in event()["day_note"]
    assert _is(event(awaited=None)) == (day, "AMC", ""), "no calendar says which period it awaits"
    nothing = {"accepted": [LAST_QUARTER, old], "filed": filed[:1]}
    assert _is(event(**nothing, second=date(2027, 1, 6))) == (day, "AMC", "unconfirmed"), "nothing came since"
    assert _is(event(**nothing, results=[date(2026, 11, 4), date(2026, 12, 22)])) == (day, "AMC", ""), "a result is stored since"


def test_an_early_8k_does_not_say_that_the_report_is_out(monkeypatch):
    """DRVN: early figures on 3 November, a notice that the 10-Q is late, and nothing since."""
    early, second = datetime(2026, 11, 3, 8, 8), date(2027, 1, 6)

    def event(*accepted, **more):
        Store(monkeypatch, TUE, "pre-market", accepted=[LAST_QUARTER, *accepted], awaited=date(2026, 9, 30), **more)
        return _event()
    seen = event(early, second=second)
    assert _is(seen) == (TUE, "BMO", "unconfirmed"), "and no move to the second calendar's day"
    assert seen["day_note"].endswith("The 8-K with results of 2026-11-03 can be an early estimate.")
    assert _is(event(early, datetime(2026, 12, 7, 8, 0))) == (TUE, "BMO", ""), "eight days before the day it is the report's"
    assert _is(event(early, filed=[("10-Q", FRI, date(2026, 9, 30))])) == (TUE, "BMO", ""), "the 10-Q alone: either can be the report"
    for awaited in (None, date(2026, 10, 31)):        # its 10-Q came with the 8-K: the report is out, under a month's wrong label too
        Store(monkeypatch, FRI_NOV, "pre-market", accepted=[LAST_QUARTER, early], filed=[("10-Q", date(2026, 11, 4), date(2026, 9, 30))], awaited=awaited)
        assert _is(_event([FRI_NOV])) == (FRI_NOV, "BMO", ""), awaited


@pytest.mark.parametrize("early", [[], [datetime(2026, 11, 3, 8, 8)]])
def test_a_report_filed_long_after_the_calendars_day_gives_its_own(monkeypatch, early):
    """JOB: its 10-K came 14 days after the calendar's day. The 8-K beside it took the word "unconfirmed" away and gave no day."""
    day, year, out = date(2026, 12, 8), date(2026, 9, 30), date(2026, 12, 21)

    def event(eight, ten_k=out, **more):
        Store(monkeypatch, day, "post-market", accepted=[LAST_QUARTER, *early, eight], filed=[("10-K", ten_k, year)], **{"awaited": year, **more})
        return _event([day, *PAGE])
    assert _is(event(datetime(2026, 12, 21, 16, 30))) == (out, "AMC", "out")
    later = event(datetime(2026, 12, 22, 8, 0))
    assert _is(later) == (out, "Other", "out") and "The 10-K was filed on 2026-12-21, and its 8-K with results came on 2026-12-22." in later["day_note"]
    assert _is(event(datetime(2026, 12, 21, 16, 30), awaited=None)) == (day, "AMC", ""), "no calendar says which period it awaits"


def test_a_quiet_companys_old_list_is_as_fresh_as_the_last_run(monkeypatch):
    """CAG's list was read on 3 December, its last filing; the runs since then found nothing new of it."""
    Store(monkeypatch, THU, "pre-market", accepted=[LAST_QUARTER], listed=date(2026, 12, 3), second=date(2027, 1, 6))
    for day, state in ((None, ""), ("2026-12-18", ""), ("2026-12-23", "coming")):
        monkeypatch.setattr(stored_inputs.ops, "latest_good_check", lambda name, day=day: {"source_as_of": day} if day else None)
        assert _event()["day_state"] == state, day


def test_a_coming_day_and_a_failed_read_leave_the_calendar_alone(monkeypatch):
    Store(monkeypatch, date(2026, 12, 28), "pre-market", accepted=[LAST_QUARTER])
    assert _is(_event([date(2026, 12, 28)])) == (date(2026, 12, 28), "BMO", "")
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 17, 16, 15)])
    monkeypatch.setattr(stored_inputs.market_read, "fundamental_companies", lambda names: 1 / 0)
    assert _is(_event()) == (WED, "AMC", "")


# ── one day in every cell of the card ────────────────────────────────────────

ESTIMATE = {"eps_trend_current": 1.2, "eps_trend_30d": 1.0, "eps_rev_up_30d": 4, "eps_rev_down_30d": 0}


def _card(event, rows=ROWS, evening=None):
    p = _pipeline(rows=rows)
    p.cal_meta["ZQAA"] = {**event, "full_name": "Aster", "expected_move_perc": 0.05}
    p._estimates = {"ZQAA": ESTIMATE}
    p._er_options = {} if evening is None else {"ZQAA": {"report_date": evening, "session_date": evening, "gex_levels": {}}}
    return p, p._score("ZQAA")


def _r1(card) -> list[str]:
    return card.rule_audit["rule1_drivers"]["reasons"]


def test_every_cell_of_a_late_report_stands_on_one_day(monkeypatch, rawstore_tmp_db):
    Store(monkeypatch, WED, "post-market", accepted=[LAST_QUARTER, datetime(2026, 12, 17, 16, 15)])
    p, card = _card(_event(), evening=WED)
    assert (card.earnings_date, card.report_time_label, _trade_by_iso(card)) == (THU, "PM", "2026-12-17")
    assert card.earn_days[:2] == ["2026-12-17", "2026-09-17"] and card.last_er_label.startswith("12-17")
    assert p._options_stored == {"ZQAA"}, "R4 lost the evening that was fetched for the calendar's day"
    assert card.day_note.startswith("Finnhub's calendar named 2026-12-16.") and card.day_state == "out"


def test_an_unconfirmed_card_claims_no_report(monkeypatch, rawstore_tmp_db, tmp_path):
    Store(monkeypatch, THU, "pre-market", accepted=[LAST_QUARTER])
    _, card = _card(_event())
    assert (card.earnings_date, card.earn_days[0], card.earn_m1_pct, card.return_since_er) == (THU, "", "", "")
    assert card.earn_note == card.day_note and "nothing says that this report is out" in card.day_note
    assert card.edge_note == card.day_note and "This one is out" not in _edge_cell(card) and "EPS estimate +20.0% over 30 days" in _r1(card)[0]
    cards = radar_rows.cards()[:2]
    cards[0].day_state = "unconfirmed"
    page = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", cards))
    assert {r["ticker"]: r["cells"]["datetime"]["t"] for s in page["sections"] for r in s["rows"]} == {
        "ZQAA": "12/24 AM unconfirmed", "ZQBB": "12/24 AM"}
    assert [around.card_of(page, t)["unconfirmed"] for t in ("ZQAA", "ZQBB")] == [True, False], "the view draws a path for it"


# ── the return since the report starts at the last close before it ───────────

def _ny(*at) -> datetime:
    return datetime(*at, tzinfo=calendar.NY).astimezone(timezone.utc).replace(tzinfo=None)


@pytest.mark.parametrize("day, timing, accepted, said", [
    ("2026-12-09", "", (2026, 12, 9, 8, 57), "bmo"), ("2026-12-15", "", (2026, 12, 14, 16, 21), "bmo"),
    ("2026-12-09", "", (2026, 12, 9, 16, 5), "amc"), ("2026-12-09", "", (2026, 12, 9, 11, 0), ""), ("2026-12-09", "", None, ""),
    ("2026-12-09", "post-market", (2026, 12, 9, 7, 0), "bmo"),             # the release is out when its 8-K is
    ("2026-12-09", "pre-market", (2026, 12, 9, 16, 30), "bmo"),            # an 8-K filed late moves nothing
    ("2026-12-09", "post-market", None, "amc"), ("2026-12-12", "", (2026, 12, 12, 9, 0), "bmo"), ("", "", None, "")])
def test_the_8k_says_whether_the_report_came_before_the_open(day, timing, accepted, said):
    assert shown.release_time(day, timing, [_ny(*accepted)] if accepted else []) == said
    assert accepted or shown.release_time(day, timing, None) == said


def test_a_report_known_from_its_10k_takes_that_filings_hour(monkeypatch):
    """OPXS: the calendar said 21 December, the 10-K came on the 15th at 16:06 New York time and the 8-K with results a day later.
    One test, because the cases without an hour also pass without the rule."""
    day, after, own = date(2026, 12, 15), (2026, 12, 15, 16, 6), [(2026, 9, 14, 16, 30), (2026, 12, 16, 16, 28)]
    for ten_k, eight_ks, label, base in (
            (after, own, "PM", "12-15"), ((2026, 12, 15, 8, 0), own, "AM", "12-14"), ((2026, 12, 14, 18, 0), own, "AM", "12-14"),
            (after, None, "PM", "12-15"),                                       # a company that files no 8-K with results
            ((2026, 12, 15, 11, 0), own, "—", "12-15"), (None, own, "—", "12-15"),
            (after, [], "—", "12-15"),                                          # its 8-Ks carry no stored time
            (after, [(2026, 12, 15, 11, 0)], "—", "12-15"), (after, [(2026, 12, 10, 7, 0)], "—", "12-15"),      # out before the 10-K
            (after, [(2026, 12, 15, 7, 0)], "AM", "12-14"),
            ((2026, 12, 15, 8, 0), [(2026, 12, 15, 16, 28)], "AM", "12-14"),    # the 10-K was out before its 8-K
            ((2026, 12, 15, 11, 0), [(2026, 12, 15, 16, 28)], "—", "12-15")):
        store = Store(monkeypatch, date(2026, 12, 21), accepted=[datetime(*t) for t in eight_ks or ()],
                      filed=[("10-K", day, date(2026, 9, 27))], awaited=date(2026, 9, 27))
        store.periodic[0]["accepted_at"] = _ny(*ten_k) if ten_k else None
        event = _event()
        assert (event["earnings_date"], event["filed_form"]) == (day, "10-K")
        p = _pipeline(report="2026-12-15", time="")
        p.cal_meta["ZQAA"] = event
        p._releases = {} if eight_ks is None else {"ZQAA": [_ny(*t) for t in eight_ks]}
        card = p._score("ZQAA")
        assert (card.earnings_date, card.report_time_label, card.last_er_label) == (day, label, base), (ten_k, eight_ks)
    p.cal_meta["ZQAA"] = {**event, "filed_at": _ny(*after), "results_date": "2026-12-01"}        # the results came long before it
    p._releases = {"ZQAA": [_ny(2026, 12, 1, 7, 0)]}
    assert p._score("ZQAA").report_time_label == "—"


def test_a_late_10q_gives_its_hour_too(monkeypatch):
    """IHT: the calendar said 14 December, the 10-Q came on the 18th at 17:27 New York time. The card had the day without the hour.
    One test, because the cases without an hour also pass without the rule."""
    for ten_q, label, base in (((2026, 12, 18, 17, 27), "PM", "12-18"), ((2026, 12, 18, 7, 0), "AM", "12-17"),
                               ((2026, 12, 18, 11, 0), "—", "12-18"), (None, "—", "12-18")):
        store = Store(monkeypatch, date(2026, 12, 14), filed=[("10-Q", FRI, date(2026, 10, 31))])
        store.periodic[0]["accepted_at"] = _ny(*ten_q) if ten_q else None
        event = _event()
        assert _is(event) == (FRI, "Other", "out") and event["filed_form"] == ""
        p = _pipeline(report="2026-12-18", time="")
        p.cal_meta["ZQAA"], p._releases = event, {}
        card = p._score("ZQAA")
        assert (card.earnings_date, card.report_time_label, card.last_er_label) == (FRI, label, base), ten_q


def test_a_day_listed_twice_with_two_estimates_has_none(monkeypatch):
    """MSS: one calendar held two rows for 21 December, 0.202 and 0.5757, and the card took the one that came first. One test,
    because the rows that agree also pass without the rule."""
    Store(monkeypatch, THU, "pre-market")
    rows = stored_inputs.market_read.earnings_events(start=THU)
    for second, said in ((0.5, None), (1.0, 1.0), (None, 1.0)):
        twice = [rows[0], {**rows[0], "eps_estimate": second}, *rows[1:]]
        for listed in (twice, [twice[1], twice[0], *rows[1:]]):
            monkeypatch.setattr(stored_inputs.market_read, "earnings_events", lambda start=None, end=None, listed=listed, **_: listed)
            assert _event()["street_mean_est"] == said, second


@pytest.mark.parametrize("timing, accepted, base, known", [
    ("", (2026, 12, 17, 7, 0), "12-16", True), ("AMC", (2026, 12, 17, 7, 0), "12-16", True),
    ("", (2026, 12, 17, 16, 5), "12-17", True), ("", None, "12-17", False), ("BMO", None, "12-16", True)])
def test_since_er_starts_before_the_report(tmp_path, timing, accepted, base, known):
    p = _pipeline(report="2026-12-17", time=timing)
    p._releases = {"ZQAA": [_ny(*accepted)] if accepted else []}
    card = p._score("ZQAA")
    assert card.last_er_label == base and card.return_since_er.startswith(f"{base} M: ")
    assert card.report_time_label == (("AM" if base == "12-16" else "PM") if known else "—"), "two sessions on one card"
    page = [*radar_rows.cards()[:1]]
    page[0].since_er_chart = card.since_er_chart
    cell = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", page))["sections"][0]["rows"][0]["cells"]["sinceEr"]
    assert cell.get("tip", "") == ("" if known else shown.TIME_NOT_KNOWN) and cell["line"]["to"] == "12-23 M"


# ── R1 once the report is out (#3006) ────────────────────────────────────────

@pytest.mark.parametrize("event", [
    {"earnings_date": WED, "day_state": "out"}, {"earnings_date": TODAY, "day_state": "out"},
    {"earnings_date": WED}, {"earnings_date": WED, "filed_form": "10-Q", "calendar_date": "2026-12-28"}])
def test_r1_does_not_score_the_next_quarters_estimate(rawstore_tmp_db, event):
    said = ["no data: report already filed (the stored estimate is the next quarter's)"]
    assert _r1(_card(event)[1]) == said
    for days in (0, 4):                                                     # a report still to come is scored
        assert _r1(_card({"earnings_date": TODAY + timedelta(days=days)})[1]) != said
