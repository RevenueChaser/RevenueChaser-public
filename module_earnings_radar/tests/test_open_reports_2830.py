"""Rows a newer calendar snapshot dropped, awaited reports that are out, and stored results that cannot be right (#2830).
Offline; the names of the issue's cases stand in the docstrings, every row is made up."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from revenuechaser.core import calendar, earnings_dates
from revenuechaser.module_earnings_radar import pipeline, report, results, shown, store_reads, stored_inputs, v2_split
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_earnings_radar.tests.test_shown_fields_2819 import NOW, _pipeline

FINNHUB, AV = stored_inputs.FINNHUB_CALENDAR_SOURCE, stored_inputs.AV_CALENDAR_SOURCE
TODAY, OLD = date(2026, 12, 24), date(2026, 12, 13)
MON, TUE = date(2026, 12, 28), date(2026, 12, 29)
PERIOD = date(2026, 9, 30)


def _row(day, *, source=AV, stamp=TODAY, period=None, cik="1", ticker="ZQAA"):
    return {"cik": cik, "ticker": ticker, "report_date": day, "report_time": "post-market", "eps_estimate": 1.0, "confirmed": False,
            "source": source, "source_as_of": stamp, "fiscal_period_end": period}


def _result(day, period=PERIOD, eps=1.1, estimate=1.0, **more):
    return {"cik": "1", "ticker": "ZQAA", "period_end": period, "report_date": day, "eps_reported": eps, "eps_estimate": estimate,
            "surprise_pct": 10.0, "source": "alphavantage/earnings", **more}


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


@pytest.fixture
def ask(monkeypatch):
    """``ask(rows, filed=[(form, day, period)], reported=[...])``: the places the calendar's rows take, by ticker."""
    def run(rows, days=(date(2026, 12, 15), TODAY, MON, TUE), filed=(), reported=(), lists=TODAY):
        others = [_row(day, cik="9", ticker="ZQZZ") for day in (TODAY, TUE)]          # the calendar was read today and lists both
        read = stored_inputs.market_read
        monkeypatch.setattr(read, "earnings_events", lambda start=None, end=None, **_: [
            r for r in [*rows, *others] if r["report_date"] >= start and (end is None or r["report_date"] <= end)])
        monkeypatch.setattr(read, "filing_items", lambda ciks, form, since=None: [
            {"cik": "1", "form": form, "item": "2.02" if form == "8-K" else None, "filing_date": day, "report_date": period, "accepted_at": None}
            for f, day, period in filed if f == form and "1" in ciks and (since is None or day >= since)])
        monkeypatch.setattr(read, "earnings_reported", lambda cik=None, since=None: [r for r in reported if since is None or r["report_date"] >= since])
        monkeypatch.setattr(read, "fundamental_companies", lambda names: [{"ticker": "ZQAA", "cik": "1", "submissions_as_of": TODAY}])
        monkeypatch.setattr(stored_inputs, "_filings_run_day", lambda: lists)
        got, _ = stored_inputs.av_calendar_items(list(days), TODAY)
        return [(day, item) for (day, _), items in got.items() for item in items if item["symbol"] == "ZQAA"]
    return run


# ── a day the newest snapshot no longer lists ────────────────────────────────

def test_a_day_the_calendar_has_dropped_is_no_card(ask):
    """SIF: Alpha Vantage's snapshot of the 13th named the day, the one of the 24th does not."""
    assert [day for day, _ in ask([_row(MON)])] == [MON]
    assert ask([_row(MON, stamp=OLD)]) == []
    assert [day for day, _ in ask([_row(MON, stamp=OLD), _row(TUE)])] == [TUE], "the day the calendar moved to"
    assert [day for day, _ in ask([_row(MON, stamp=OLD, source=FINNHUB), _row(TUE)])] == [TUE]


def test_a_day_that_passed_before_the_next_snapshot_stands(ask):
    """The last snapshot that covers a past day is the one that counts: a newer one never lists it."""
    assert [day for day, _ in ask([_row(date(2026, 12, 15), stamp=OLD)])] == [date(2026, 12, 15)]


def test_a_dropped_day_gives_a_card_only_where_the_report_is_out(ask):
    """ZS: the calendar dropped the day, and the company reported all the same. The card stands on the filing's day."""
    dropped = _row(MON, stamp=OLD, period=PERIOD)
    (day, item), = ask([dropped], filed=[("10-Q", date(2026, 12, 15), PERIOD)])
    assert day == date(2026, 12, 15) and item["filed_form"] == "10-Q"
    assert ask([dropped], days=(TODAY, MON), filed=[("10-Q", date(2026, 12, 15), PERIOD)]) == [], "its filing's day was not asked for"
    paper = [("10-Q", date(2026, 12, 15), PERIOD)]
    assert ask([dropped, _row(date(2027, 1, 20))], filed=paper) == [], "the company still has a row near it"
    following = [dropped, _row(date(2027, 1, 20), period=date(2026, 12, 31))]
    assert [day for day, _ in ask(following, filed=paper)] == [date(2026, 12, 15)], "that row is the next quarter's"


def test_a_dropped_day_that_is_the_first_one_a_caller_asks_for_stays_dropped():
    """SIF: the screeners ask from today on. The day a list begins with is then the caller's, not where a provider cut its answer."""
    rows = [_row(MON, stamp=OLD), _row(MON, cik="9", ticker="ZQZZ"), _row(TUE, cik="9", ticker="ZQZZ")]
    assert [r["ticker"] for r, _ in earnings_dates.superseded_rows(rows, MON)] == ["ZQAA"]


@pytest.mark.parametrize("form", ["8-K", "6-K"])
@pytest.mark.parametrize("passed", [date(2026, 12, 14), date(2026, 12, 18)])
def test_a_result_days_before_the_calendars_day_holds_after_that_day_too(ask, form, passed):
    """COE: result and paper of the 10th, the calendar said the 14th. A dropped row lost its card once the 14th had passed."""
    out = date(2026, 12, 10)
    filed = [(form, out, None)] + [("10-Q", date(2026, 12, 21), PERIOD)] * (form == "8-K")
    more = dict(days=(out, passed, TODAY), filed=filed, reported=[_result(out)])
    for stamp, day in ((TODAY, passed), (date(2026, 12, 9), passed)):
        between = [_row(d, cik="8", ticker="ZQYY", stamp=date(2026, 12, 11)) for d in (date(2026, 12, 11), date(2026, 12, 23))]
        (got, item), = ask([_row(day, stamp=stamp, period=PERIOD), *between], **more)
        assert (got, item["filed_form"], item["calendar_date"]) == (out, stored_inputs.RESULT, passed.isoformat())


def test_a_dropped_day_that_was_the_reports_day_keeps_its_card(ask):
    out = date(2026, 12, 15)
    rows = [_row(out, stamp=date(2026, 12, 9), period=PERIOD),
            *(_row(d, cik="8", ticker="ZQYY", stamp=date(2026, 12, 11)) for d in (date(2026, 12, 11), date(2026, 12, 23)))]
    (day, item), = ask(rows, filed=[("6-K", out, None)], reported=[_result(out)])
    assert day == out and "filed_form" not in item and "calendar_date" not in item
    assert ask(rows, reported=[_result(out)]) == [], "no filing stands by the result"


def test_the_10q_that_follows_the_release_does_not_move_the_card_again(ask):
    """Release and 8-K on the 15th, the 10-Q a week later: the card stood on the 15th until the 10-Q came."""
    out, later = date(2026, 12, 15), date(2026, 12, 22)
    days, paper = (out, later, MON), [("10-Q", later, PERIOD)]
    told = [("8-K", out, None)]
    for filed in (told, [*told, *paper]):
        (day, item), = ask([_row(MON, period=PERIOD)], days=days, filed=[("10-Q", date(2026, 8, 10), date(2026, 6, 30)), *filed], reported=[_result(out)])
        assert (day, item["filed_form"]) == (out, stored_inputs.RESULT)
    (day, item), = ask([_row(MON, period=PERIOD)], days=days, filed=paper, reported=[_result(out)])
    assert (day, item["filed_form"]) == (later, "10-Q"), "no 8-K stands by the stored day, the 10-Q's own day is sure"


def test_an_early_estimates_8k_does_not_stand_by_a_result_near_the_calendars_day(ask):
    """The 8-K of the 8th told an estimate; the report's own of the 16th is not in the store yet."""
    out, passed = date(2026, 12, 14), date(2026, 12, 16)
    filed = [("10-Q", date(2026, 8, 10), date(2026, 6, 30)), ("8-K", date(2026, 12, 8), None)]
    assert [d for d, _ in ask([_row(passed, period=PERIOD)], days=(out, passed), filed=filed, reported=[_result(out)])] == [passed]


def test_the_days_asked_for_do_not_decide_whether_a_row_was_dropped(ask):
    """The newest snapshot lists somebody on the 24th and the 29th; asked from the 28th on, nobody stands before the dropped day."""
    for days in ((TODAY, MON, TUE), (MON, TUE)):
        assert ask([_row(MON, stamp=OLD)], days=days) == []


def test_a_listed_share_class_is_not_read_as_dropped(ask):
    """Two tickers of one company on one day, the calendar still lists one: the paper of its own day keeps the card there."""
    out, passed = date(2026, 12, 14), date(2026, 12, 16)
    between = [_row(d, cik="8", ticker="ZQYY", stamp=date(2026, 12, 11)) for d in (date(2026, 12, 11), date(2026, 12, 23))]
    rows = [_row(passed, period=PERIOD), _row(passed, stamp=date(2026, 12, 9), period=PERIOD, ticker="ZQAB"), *between]
    got = ask(rows, days=(out, passed, TODAY), filed=[("6-K", out, None), ("6-K", passed, None)], reported=[_result(out)])
    assert [d for d, _ in got] == [passed]


def test_a_dropped_share_class_does_not_name_the_period_of_the_listed_one(ask):
    """The calendar lists one ticker of the company with its quarter to November; the row it dropped of the other still names September's,
    whose 10-Q is long out. The listed card moved to that 10-Q's day."""
    listed, dropped = _row(MON, period=date(2026, 11, 30)), _row(MON, stamp=OLD, period=PERIOD, ticker="ZQAB")
    for rows in ([listed, dropped], [dropped, listed]):
        (day, item), = ask(rows, days=(date(2026, 11, 9), MON), filed=[("10-Q", date(2026, 11, 9), PERIOD)])
        assert (day, item["awaited_period"]) == (MON, date(2026, 11, 30))
    # Nor where the listed quarter has just ended, so that nothing is asked of it yet.
    january, out = date(2027, 1, 20), date(2026, 12, 7)
    rows = [_row(january, period=date(2026, 12, 31)), _row(january, stamp=OLD, period=date(2026, 10, 31), ticker="ZQAB"),
            _row(date(2027, 1, 21), cik="8", ticker="ZQYY")]
    paper = [("10-Q", out, date(2026, 10, 31))]
    assert [d for d, _ in ask(rows, days=(out, january), filed=paper, reported=[_result(out, period=date(2026, 10, 31))])] == [january]


def test_the_paper_nearer_to_the_calendars_day_keeps_the_card_there(ask):
    """The stored day is two days early; the 8-K of the calendar's own day says so."""
    out, passed = date(2026, 12, 14), date(2026, 12, 16)
    days, spring = (out, passed, TODAY), ("10-Q", date(2026, 8, 10), date(2026, 6, 30))
    for filed in ([spring, ("8-K", passed, None)], [("6-K", passed, None)]):
        assert [d for d, _ in ask([_row(passed, period=PERIOD)], days=days, filed=filed, reported=[_result(out)])] == [passed]


# ── the awaited report is out ────────────────────────────────────────────────

@pytest.mark.parametrize("form", ["10-Q", "20-F", "40-F"])
def test_a_foreign_companys_year_closes_the_card_too(ask, form):
    """DFSC: the 20-F of the awaited period came on 15 December, the calendar says January."""
    (day, item), = ask([_row(MON, period=PERIOD)], filed=[(form, date(2026, 12, 15), PERIOD)])
    assert (day, item["filed_form"], item["calendar_date"]) == (date(2026, 12, 15), form, "2026-12-28")


def test_finnhubs_row_takes_the_period_alpha_vantage_names(ask):
    """Finnhub serves no period, so an older quarter's 10-Q could close the card and the awaited one's could not beyond ten days."""
    rows = [_row(MON, source=FINNHUB), _row(TUE, period=PERIOD)]
    assert [(d, i["source"]) for d, i in ask(rows, filed=[("10-Q", date(2026, 12, 15), PERIOD)])] == [(date(2026, 12, 15), "Finnhub")]
    ended = [_row(MON, source=FINNHUB), _row(TUE, period=date(2026, 11, 30))]
    assert [d for d, _ in ask(ended, filed=[("10-Q", date(2026, 12, 22), PERIOD)])] == [MON], "that 10-Q is of the quarter before"


def test_a_stored_result_of_the_awaited_period_closes_the_card(ask):
    """HIHO: a foreign company files a 6-K, which the store cannot tell from the others; its result is stored."""
    out, passed = date(2026, 12, 1), date(2026, 12, 15)
    days, paper = (out, passed, TODAY), [("6-K", date(2026, 12, 2), None)]
    (day, item), = ask([_row(passed, period=PERIOD)], days=days, filed=paper, reported=[_result(out)])
    assert (day, item["report_day"], item["filed_form"], item["calendar_date"]) == (out, out, stored_inputs.RESULT, "2026-12-15")
    for why, results_ in {
            "the quarter before": [_result(out, period=date(2026, 6, 30))],
            "a week after the period's end, so it is of the period before": [_result(date(2026, 10, 7))],
            "an empty row": [_result(out, eps=0.0)], "no result yet": [_result(out, eps=None)]}.items():
        assert [d for d, _ in ask([_row(passed, period=PERIOD)], days=days, filed=paper, reported=results_)] == [passed], why
    assert [d for d, _ in ask([_row(passed)], days=days, filed=paper, reported=[_result(out)])] == [passed], "no calendar names the period"
    for soon in (MON, date(2026, 12, 23)):
        ahead = ask([_row(soon, period=PERIOD)], days=(*days, soon), filed=paper, reported=[_result(out)])
        assert [d for d, _ in ahead] == [soon], "any news comes with a 6-K: the days around the calendar's have to pass first"


def test_a_foreign_companys_stored_result_needs_a_filing_by_it_and_none_by_the_calendars_day(ask):
    """EH and ALAR: the store has the result on 2 December, the companies reported in the middle of the month, by the calendar's day."""
    out, passed = date(2026, 12, 2), date(2026, 12, 16)
    days = (out, passed, TODAY)
    def at(*filed):
        return [d for d, _ in ask([_row(passed, period=PERIOD)], days=days, filed=[("6-K", d, None) for d in filed], reported=[_result(out)])]
    assert at(out) == [out]
    assert at() == [passed], "nothing was filed when the result is said to have come"
    assert at(date(2026, 12, 8)) == [passed]
    assert at(out, date(2026, 12, 15)) == [passed], "a filing by the calendar's day too"
    passed = date(2026, 12, 18)
    days = (out, passed, TODAY)
    assert at(out) == [out]
    assert at(out, date(2026, 12, 22)) == [passed], "two sessions late, four days after a Friday"
    for lists in (date(2026, 12, 23), None):
        got = ask([_row(passed, period=PERIOD)], days=days, filed=[("6-K", out, None)], reported=[_result(out)], lists=lists)
        assert [d for d, _ in got] == [passed], "the filing lists do not reach past the third session"


def test_a_company_that_once_filed_10qs_is_not_read_as_a_foreign_one(ask):
    """SJ: the paper of 26 October was the quarter before's, the store has it under the awaited one. Its last 10-K is two years old."""
    out = date(2026, 12, 15)
    filed = [("10-K", date(2024, 9, 16), date(2024, 6, 30)), ("6-K", out, None)]
    assert [d for d, _ in ask([_row(MON, period=PERIOD)], filed=filed, reported=[_result(out)])] == [MON]


def test_a_us_companys_stored_result_needs_a_filing_near_it(ask):
    """ATHR: a result is stored, and a company that files 10-Qs filed nothing near it."""
    out, spring = date(2026, 12, 15), ("10-Q", date(2026, 8, 10), date(2026, 6, 30))
    assert [d for d, _ in ask([_row(MON, period=PERIOD)], filed=[spring], reported=[_result(out)])] == [MON]
    (day, item), = ask([_row(MON, period=PERIOD)], filed=[spring, ("8-K", date(2026, 12, 14), None)], reported=[_result(out)])
    assert day == out and item["filed_form"] == stored_inputs.RESULT


def test_a_late_10q_of_the_quarter_before_does_not_stand_by_a_result_of_the_awaited_one(ask):
    """IPST (#3330): its 10-Q of June came on 23 October, and the store has a result of the September quarter for that day."""
    out, passed = date(2026, 10, 23), date(2026, 12, 21)
    def day(*filed):
        return [d for d, _ in ask([_row(passed, period=PERIOD)], days=(out, passed, TODAY), filed=[("10-Q", out, date(2026, 6, 30)), *filed], reported=[_result(out)])]
    assert day() == [passed]
    assert day(("8-K", out, None)) == [out], "an 8-K with results came that day too"
    assert day(("10-Q", out, date(2026, 9, 12))) == [out], "a quarter of 12 weeks that the calendar names by the month's end"


def test_an_old_label_on_the_next_report_closes_nothing(ask):
    """The calendar can name the period before on the coming report: 104 days after its end the result is the last report's."""
    january = date(2027, 1, 12)
    assert [d for d, _ in ask([_row(january, period=PERIOD)], days=(date(2026, 12, 15), january), reported=[_result(date(2026, 12, 15))])] == [january]


def test_a_20f_that_follows_the_result_does_not_give_the_day(ask):
    year = [("20-F", date(2026, 12, 18), PERIOD)]          # within three days of either result
    days = (date(2026, 12, 15), date(2026, 12, 18), MON)
    for out, form in ((date(2026, 12, 15), stored_inputs.RESULT), (date(2026, 12, 21), "20-F")):
        (day, item), = ask([_row(MON, period=PERIOD)], days=days, filed=year, reported=[_result(out)])
        assert item["filed_form"] == form and day == min(out, date(2026, 12, 18))
    out, passed = date(2026, 12, 1), date(2026, 12, 18)
    late = [("6-K", out, None), ("20-F", date(2026, 12, 16), PERIOD)]
    (day, item), = ask([_row(passed, period=PERIOD)], days=(out, date(2026, 12, 16), passed), filed=late, reported=[_result(out)])
    assert (day, item["filed_form"]) == (out, stored_inputs.RESULT), "the 20-F came weeks later, by the calendar's day"


def test_an_empty_row_moves_no_past_card(ask):
    """A result of 0 against an estimate, dated five days after the calendar's day."""
    past = date(2026, 12, 16)
    for eps, day in ((1.1, date(2026, 12, 21)), (0.0, past)):
        assert [d for d, _ in ask([_row(past)], days=(past, date(2026, 12, 21)), reported=[_result(date(2026, 12, 21), eps=eps)])] == [day]


def test_the_card_says_that_a_stored_result_moved_it():
    p = _pipeline(report="2026-12-15", time="")
    p.cal_meta["ZQAA"] |= {"calendar_date": "2026-12-28", "filed_form": stored_inputs.RESULT}
    assert p._score("ZQAA").day_note == ("A result of the awaited quarter is stored for 2026-12-15, so this report is out. The calendar "
                                         "still waits for it on 2026-12-28.")


# ── results that cannot be right ─────────────────────────────────────────────

ENDS = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30"]
DAYS = ["2026-11-05", "2026-08-05", "2026-05-05", "2026-02-05", "2025-11-05", "2025-08-05"]


def _series(*numbers, days=DAYS):
    """``(result, estimate)`` of each quarter, the newest first."""
    return [_result(date.fromisoformat(d), date.fromisoformat(e), eps, est) for e, d, (eps, est) in zip(ENDS, days, numbers)]


def _kept(rows):
    return [(str(r["period_end"]), r["eps_estimate"], "doubt" in r) for r in results.believable(rows)]


def test_a_result_of_exactly_zero_against_an_estimate_is_an_empty_row():
    """BHP reports half-yearly; the quarters between held 0."""
    rows = _series((1.0, 1.1), (0.0, 0.9), (0.0, 0.01), (0.0, None), (None, 1.0))
    assert [end for end, *_ in _kept(rows)] == [ENDS[0], *ENDS[2:5]]


def test_the_same_numbers_twice_within_weeks_are_shown_under_no_quarter():
    """IPST: one row under two quarters, reported 48 days apart."""
    close = ["2026-11-05", "2026-04-14", "2026-02-25", "2025-11-05"]
    assert [e for e, *_ in _kept(_series((1.0, 0.9), (-6.4, 2.2), (-6.4, 2.2), (0.5, 0.4), days=close))] == [ENDS[0], ENDS[3]]
    for same, days in (((-6.4, 2.2), DAYS), ((0.05, 0.04), close), ((-6.4, None), close)):       # a quarter apart; cents; no estimate
        assert len(_kept(_series((1.0, 0.9), same, same, (0.5, 0.4), days=days))) == 4


def test_an_estimate_on_another_share_basis_is_not_shown():
    """USBC: estimates of dollars against results of cents, quarter after quarter."""
    often = _kept(_series((-0.03, -2.4), (-0.04, -2.8), (-0.03, -1.9), (-0.03, -0.04)))
    assert often == [*((e, None, True) for e in ENDS[:3]), (ENDS[3], -0.04, False)]
    assert _kept(_series((0.004, 0.6), (0.5, 0.6)))[0] == (ENDS[0], None, True), "a hundred times, once"
    for once in ((-0.03, -2.4), (0.001, 0.4), (-0.004, 0.6)):       # 80 times, once; under 50 cents; a loss against a profit
        assert _kept(_series(once, (0.5, 0.6)))[0] == (ENDS[0], once[1], False)


def test_every_reader_of_the_stored_results_leaves_them_out(monkeypatch):
    rows = _series((1.0, 1.1), (0.0, 0.9), (0.004, 0.6))
    monkeypatch.setattr(store_reads.read, "earnings_reported", lambda cik=None, since=None: list(rows))
    monkeypatch.setattr(store_reads.read, "fundamental_companies", lambda names: [{"ticker": "ZQAA", "cik": "1"}])
    assert [str(r["period_end"]) for r in store_reads.reported_quarters(["ZQAA"])["ZQAA"]] == [ENDS[0], ENDS[2]]
    beats = store_reads.beat_history("ZQAA")
    assert [(q["period_end"], q["surprise_pct"], q.get("doubt")) for q in beats] == [(ENDS[0], 10.0, None), (ENDS[2], None, results.BASIS_NOTE)]
    html = report._beat_miss_cell(SimpleNamespace(beat_history=beats))
    assert f"{ENDS[2]}: 0.004 (alphavantage/earnings); {results.BASIS_NOTE}" in html and "vs None" not in html


# ── a result without a filing ────────────────────────────────────────────────

def test_a_result_without_a_filing_near_it_keeps_its_place_and_gets_a_mark(tmp_path):
    quarters = [{"period_end": e, "report_date": d, "eps_reported": 1.1, "eps_estimate": 1.0, "surprise_pct": 10.0, "source": "x"}
                for e, d in zip(ENDS, ["2026-12-20", *DAYS[1:]])]
    filed = {date(2026, 8, 15), date(2026, 2, 1), date(2025, 11, 5)}
    marked = results.mark_unfiled(quarters, filed, TODAY)
    # 20 December is too new for its filing, 5 August 2025 lies before the first filing that was read.
    assert [bool(q.get("unfiled")) for q in marked] == [False, False, True, False, False, False]
    assert results.mark_unfiled(quarters, None, TODAY) == quarters
    card = radar_rows.cards()[0]
    card.beat_history = marked
    page = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", [card]))
    chips = page["sections"][0]["rows"][0]["cells"]["beatMiss"]["chips"]
    assert [c.get("nofile", False) for c in chips] == [False, False, False, True, False, False], "the oldest stands left"
    assert chips[3]["t"] == "+10" and f"; reported 2026-05-05: {results.NO_FILING_NOTE}" in chips[3]["tip"]


def test_only_a_company_that_files_10qs_is_asked_for_a_filing(monkeypatch):
    held = [("10-Q", "1", date(2026, 11, 6), None), ("8-K", "1", date(2026, 8, 5), "2.02"), ("8-K", "1", date(2026, 7, 1), "5.02"), ("8-K", "2", date(2026, 8, 5), "2.02")]
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda ciks, form, since=None: [
        {"cik": cik, "filing_date": day, "item": item} for f, cik, day, item in held if f == form and cik in ciks and day >= since])
    rows = _series((1.0, 1.1), (1.0, 1.2))
    asked = {"ZQAA": rows, "ZQFO": [{**r, "cik": "2"} for r in rows], "ZQNO": []}
    assert stored_inputs.filing_days(asked) == {"ZQAA": {date(2026, 11, 6), date(2026, 8, 5)}}
    held += [("6-K", "1", date(2026, 7, 30), None), ("6-K", "2", date(2026, 7, 30), None)]
    assert stored_inputs.filing_days(asked) == {"ZQAA": {date(2026, 11, 6), date(2026, 8, 5), date(2026, 7, 30)}}, "SJ files both kinds"
    monkeypatch.setattr(stored_inputs.market_read, "filing_items", lambda *a, **k: 1 / 0)
    assert stored_inputs.filing_days(asked) == {}


# ── a half day (#3159), and the day the page's numbers are of (#3033) ────────

def test_an_8k_after_a_half_days_close_names_the_next_session():
    half, before = date(2026, 12, 24), date(2026, 12, 23)           # it closed at 13:00 New York
    assert shown.reaction_session(half.isoformat(), [datetime(2026, 12, 24, 18, 30)]) == "2026-12-28"
    assert shown.reaction_session(half.isoformat(), [datetime(2026, 12, 24, 17, 59)]) is None
    assert shown.reaction_session(before.isoformat(), [datetime(2026, 12, 23, 18, 30)]) is None, "a full day is open then"
    assert shown.reaction_session("2026-12-28", [datetime(2026, 12, 24, 18, 30)]) == "2026-12-28", "after the close of the session before"
    assert shown.reaction_session("2023-11-24", [datetime(2023, 11, 24, 21, 5)]) == "2023-11-27", "older than the half-day table"


def test_the_expiry_holds_the_latest_of_the_three_days(monkeypatch):
    seen = {}
    monkeypatch.setattr(stored_inputs, "confirmed_reports", lambda days: {})
    monkeypatch.setattr(stored_inputs.market_read, "straddles_before", lambda own, days: seen.update(own=own) or [{"ticker": "OUT"}])
    monkeypatch.setattr(stored_inputs, "_straddle_move", lambda rows, day, when: seen.update(day=day) or 0.05)
    assert stored_inputs._moves_before({"OUT": (date(2026, 12, 23), "")}, {"OUT": "2026-12-08"}) == {"OUT": 0.05}
    assert seen["day"] == date(2026, 12, 23)


def test_the_page_says_the_run_and_v2_the_day_of_its_prices(tmp_path):
    page = radar_rows.write_page(tmp_path / "page.html", radar_rows.cards()[:1], data_day="2026-12-23")
    said = v2_split.read_page(page)
    assert (said["last_sync"], said["asof"]) == ("Last sync: Thursday, December 24, 2026 06:35 ET", "2026-12-23")
    older = v2_split.read_page(radar_rows.write_page(tmp_path / "old.html", radar_rows.cards()[:1]))
    assert older["asof"] == "2026-12-24T11:35:00+00:00", "a page written before it"
    p = pipeline.EarningsPipeline(["ZQAA"], {})
    assert p.data_day is None
    p._past_closes = {"ZQAA": [{"date": "2026-12-22", "close": 1.0}], "ZQBB": [{"date": "2026-12-23", "close": 1.0}], "ZQCC": []}
    assert p.data_day == "2026-12-23"
