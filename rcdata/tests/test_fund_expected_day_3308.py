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
    (("8-K", "2026-12-17", "2026-12-18", "2.02"), True),
    (("8-K", "2026-12-17", "2026-12-18", "5.02"), False),          # an officer change
    (("8-K", "2026-12-10", "2026-12-10", "2.02"), False),
    (("6-K", None, "2026-12-15"), True),
    (("6-K", None, "2026-12-10"), False),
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


def _calendar(con, monkeypatch) -> list:
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {})
    tables._ensure_staging(con)
    con.execute(f"INSERT INTO {av_earnings.FISCAL_STAGING} (cik, ticker, fiscal_year_end_month, latest_period_end, "
                "latest_report_date, latest_label, previous_label) VALUES (?, 'MSFT', 9, ?, ?, '2026Q4', '2026Q3')",
                [MSFT, END, DAY])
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
