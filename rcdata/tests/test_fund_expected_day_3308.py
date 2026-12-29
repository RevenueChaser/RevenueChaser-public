"""An Alpha Vantage report day that passed without a report is no past one (#3308; YCBD, 18 Dec 2026)."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals import av_earnings, common, tables

from .test_fund_report_history import MSFT, _con

END, DAY = date(2026, 9, 30), date(2026, 12, 18)
JUNE, AUGUST = date(2026, 6, 30), date(2026, 8, 13)


def _file(con, form, report_date, filing_date, item=None):
    con.execute("INSERT INTO filing_item (cik, accession, form, item, report_date, filing_date, kind, source) "
                "VALUES (?, 'x', ?, ?, ?, ?, 'item', 'sec/filings')", [MSFT, form, item, report_date, filing_date])


def _answer(con, *quarters):
    """``(period_end, report_date, eps)`` rows of one stored ``EARNINGS`` answer."""
    con.executemany(f"INSERT INTO {av_earnings.STAGING} (cik, ticker, period_end, report_date, eps_reported) "
                    "VALUES (?, 'MSFT', ?, ?, ?)", [[MSFT, *q] for q in quarters])


def _days(con) -> list:
    tables._report_history(con)
    return con.execute("SELECT period_end, report_date FROM earnings_report_history ORDER BY period_end").fetchall()


@pytest.mark.parametrize("filing, served", [
    (None, False),
    (("8-K", "2026-12-13", "2026-12-24", "2.02"), True),           # its event day counts, not its filing day
    (("8-K", None, "2026-12-18", "2.02"), True),
    (("8-K", "2026-12-12", "2026-12-18", "2.02"), False),
    (("8-K", "2026-12-18", "2026-12-18", "5.02"), False),          # an officer change
    (("6-K", None, "2026-12-13"), True),
    (("6-K", None, "2026-12-12"), False),
    (("10-KT", "2026-09-30", "2026-12-18"), True),
    (("10-Q", "2026-09-30", "2026-12-18"), True),
    (("20-F", "2026-09-27", "2027-01-20"), True),                  # a 52/53-week year's end
    (("10-Q", "2026-06-30", "2026-12-18"), False),                 # the quarter before, filed late
])
def test_a_day_without_an_eps_is_served_when_a_filing_shows_the_report(filing, served):
    con = _con([], [])
    _answer(con, (END, DAY, None))
    if filing:
        _file(con, *filing)
    assert _days(con) == ([(END, DAY)] if served else [])


def test_a_day_with_an_eps_needs_no_filing():
    con = _con([], [])
    _answer(con, (JUNE, AUGUST, -0.11), (END, DAY, None))
    assert _days(con) == [(JUNE, AUGUST)]


def _calendar(con, monkeypatch, heirs=None, cik=MSFT) -> list:
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: heirs or {})
    tables._ensure_staging(con)
    con.execute(f"INSERT INTO {av_earnings.FISCAL_STAGING} (cik, ticker, fiscal_year_end_month, latest_period_end, "
                "latest_report_date, latest_label, previous_label) VALUES (?, 'MSFT', 9, ?, ?, '2026Q4', '2026Q3')",
                [cik, END, DAY])
    tables._report_history(con)
    n = tables._fiscal_calendar(con)
    rows = con.execute("SELECT latest_period_end, latest_report_date, latest_label, previous_label FROM fiscal_calendar").fetchall()
    assert n == len(rows)
    return rows


OLDER = ((date(2026, 3, 31), date(2026, 5, 14), -0.08), (JUNE, AUGUST, -0.11))


def test_the_calendar_steps_back_to_the_newest_reported_quarter(monkeypatch):
    con = _con([], [])
    _answer(con, *OLDER, (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


@pytest.mark.parametrize("why", ["eps", "filing", "compustat"])
def test_the_calendar_keeps_a_quarter_that_is_out(why, monkeypatch):
    con = _con([("012141", "2026-09-30", "2026-12-18")] if why == "compustat" else [], [])
    _answer(con, *OLDER, (END, DAY, 0.1 if why == "eps" else None))
    if why == "filing":
        _file(con, "10-K", "2026-09-30", "2026-12-18")
    assert _calendar(con, monkeypatch) == [(END, DAY, "2026Q4", "2026Q3")]


def test_a_company_without_any_reported_quarter_has_no_calendar_row(monkeypatch):
    con = _con([], [])
    _answer(con, (END, DAY, None))
    assert _calendar(con, monkeypatch) == []


@pytest.mark.parametrize("filing", [("10-Q", "2026-06-30", "2026-08-13"), ("8-K", "2026-08-13", "2026-08-13", "2.02")])
def test_the_step_back_stops_at_a_quarter_that_a_filing_shows(filing, monkeypatch):
    con = _con([], [])
    _answer(con, OLDER[0], (JUNE, AUGUST, None), (END, DAY, None))
    _file(con, *filing)
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


def test_the_step_back_stops_at_a_quarter_that_the_history_dates(monkeypatch):
    con = _con([("012141", "2026-06-30", "2026-08-13")], [])
    _answer(con, OLDER[0], (JUNE, AUGUST, None), (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


def test_one_older_quarter_leaves_no_previous_label(monkeypatch):
    con = _con([], [])
    _answer(con, OLDER[1], (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", None)]


def test_a_second_ticker_of_the_company_steps_back_too(monkeypatch):
    """The staging keeps one row per company and quarter, under one of its tickers."""
    con = _con([], [])
    _answer(con, *OLDER, (END, DAY, None))
    con.execute(f"UPDATE {av_earnings.STAGING} SET ticker = 'MSFTB'")
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


def test_an_answer_under_a_predecessors_cik_steps_back_too(monkeypatch):
    con = _con([], [])
    _answer(con, *OLDER, (END, DAY, None))
    con.execute(f"UPDATE {av_earnings.STAGING} SET cik = 'OLD'")
    assert _calendar(con, monkeypatch, {MSFT: ["OLD"]}, "OLD") == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


@pytest.mark.parametrize("day_of, filing, expected", [
    # Compustat has a quarter that Alpha Vantage's answer lacks.
    ("2026-08-20", None, (JUNE, date(2026, 8, 20), "2026Q3", "2026Q2")),
    # Only a periodic filing shows it: it is out from the day it was filed.
    (None, ("20-F", "2026-06-30", "2026-08-25"), (JUNE, date(2026, 8, 25), "2026Q3", "2026Q2")),
    # Both: the filing is no second quarter, and the release day stands, whichever end is the later one.
    ("2026-08-20", ("10-Q", "2026-07-03", "2026-08-25"), (JUNE, date(2026, 8, 20), "2026Q3", "2026Q2")),
    ("2026-08-20", ("10-Q", "2026-06-28", "2026-08-25"), (JUNE, date(2026, 8, 20), "2026Q3", "2026Q2")),
])
def test_the_step_back_finds_a_quarter_that_alpha_vantage_lacks(day_of, filing, expected, monkeypatch):
    con = _con([("012141", "2026-06-30", day_of)] if day_of else [], [])
    _answer(con, OLDER[0], (END, DAY, None))
    if filing:
        _file(con, *filing)
    assert _calendar(con, monkeypatch) == [expected]


def test_the_newest_reported_quarter_can_be_newer_than_the_answer(monkeypatch):
    """CCG, 29 Dec 2026: Alpha Vantage's last quarter was a year old, with no EPS and its own end as its report day."""
    con = _con([("012141", "2026-12-31", "2027-02-10")], [])
    _answer(con, OLDER[0], (END, END, None))
    assert _calendar(con, monkeypatch) == [(date(2026, 12, 31), date(2027, 2, 10), "2027Q1", "2026Q2")]


def test_a_quarter_whose_report_day_is_its_own_end_is_no_answer(monkeypatch):
    """BHP, 29 Dec 2026: an EPS for 31 March 2026, \"reported\" on 31 March 2026."""
    con = _con([], [])
    _answer(con, OLDER[0], (JUNE, JUNE, 0.5), (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(date(2026, 3, 31), date(2026, 5, 14), "2026Q2", None)]


def test_two_quarters_reported_on_one_day_both_count(monkeypatch):
    con = _con([("012141", "2026-03-31", "2026-07-27"), ("012141", "2026-06-30", "2026-07-27")], [])
    _answer(con, (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(JUNE, date(2026, 7, 27), "2026Q3", "2026Q2")]


def test_a_month_s_end_and_the_real_end_are_no_two_quarters(monkeypatch):
    con = _con([], [])
    _answer(con, OLDER[0], (JUNE, AUGUST, 0.1), (END, DAY, None))
    _file(con, "10-Q", "2026-06-20", "2026-08-20")
    assert _calendar(con, monkeypatch) == [(JUNE, AUGUST, "2026Q3", "2026Q2")]


def test_a_late_filer_s_two_quarters_of_one_day_can_come_from_two_sources(monkeypatch):
    con = _con([("012141", "2026-03-31", "2026-07-27")], [])
    _answer(con, (JUNE, date(2026, 7, 27), 0.1), (END, DAY, None))
    assert _calendar(con, monkeypatch) == [(JUNE, date(2026, 7, 27), "2026Q3", "2026Q2")]


@pytest.mark.parametrize("filing", [("10-Q", "2026-07-30", "2026-08-14"),            # a mistyped period: no quarter of this year
                                    ("8-K", "2026-06-30", "2026-07-02", "5.02")])    # an event on a quarter's last day
def test_a_filing_that_ends_no_quarter_is_none(filing, monkeypatch):
    con = _con([], [])
    _answer(con, OLDER[0], (END, DAY, None))
    _file(con, *filing)
    assert _calendar(con, monkeypatch) == [(date(2026, 3, 31), date(2026, 5, 14), "2026Q2", None)]
