"""``earnings_reported`` off UW (#1643): Alpha Vantage's new quarters first, Yahoo's history second, the frozen UW
rows (``uw_frozen``, never fetched again since 5 Dec 2026) last.

The rule is tested on the staging tables directly; the two sources' parsers and Alpha Vantage's due rule on plain
inputs. No network: nothing here asks a provider."""
from __future__ import annotations

import itertools
import json
from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata.build import base, ticker_history
from revenuechaser.rcdata.build.base import SourceError
from revenuechaser.rcdata.build.fundamentals import av_earnings, tables, uw_frozen, yf_earnings

ORCL, MSFT = "1341439", "789019"


@pytest.fixture
def con(monkeypatch):
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    c = duckdb.connect()
    tables.create(c, "fundamental_company")
    c.execute("INSERT INTO fundamental_company (ticker, cik) VALUES ('ORCL', ?), ('MSFT', ?)", [ORCL, MSFT])
    tables.create(c, "earnings_report_history")
    tables._ensure_staging(c)
    return c


def _quarter(c, table, cik, period_end, report_date, eps, source):
    c.execute(f"INSERT INTO {table} (cik, ticker, period_end, report_date, eps_reported, eps_estimate, surprise_pct, "
              "source, source_as_of, fetched_at, run_id) VALUES (?, 'X', ?, ?, ?, 1.0, 5.0, ?, DATE '2026-12-01', "
              "1.0, 'r')", [cik, period_end, report_date, eps, source])


def _served(c):
    return c.execute("SELECT cik, ticker, period_end, eps_reported, source FROM earnings_reported "
                     "ORDER BY cik, period_end").fetchall()


def test_alpha_vantage_wins_then_yahoo_matched_to_a_report_day_then_uw(con):
    # ORCL 2026-08-31: all three; AV is served. 2026-05-31: Yahoo and UW; Yahoo is served, its quarter from the report
    # day it matches (2 days apart). 2026-02-28: UW alone.
    _quarter(con, av_earnings.STAGING, ORCL, "2026-08-31", "2026-09-09", 1.70, av_earnings.NAME)
    _quarter(con, uw_frozen.STAGING, ORCL, "2026-08-31", "2026-09-09", 1.69, uw_frozen.NAME)
    _quarter(con, uw_frozen.STAGING, ORCL, "2026-05-31", "2026-06-11", 1.60, uw_frozen.NAME)
    _quarter(con, uw_frozen.STAGING, ORCL, "2026-02-28", "2026-03-10", 1.40, uw_frozen.NAME)
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{ORCL}', DATE '2026-05-31', DATE '2026-06-11', 'wrds/fundq')")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, eps_estimate, "
                "surprise_pct, source_as_of, fetched_at, run_id) VALUES "
                f"('{ORCL}', 'ORCL', DATE '2026-06-13', 1.62, 1.5, 8.0, DATE '2026-12-01', 1.0, 'y'), "
                f"('{ORCL}', 'ORCL', DATE '2026-12-15', NULL, 1.8, NULL, DATE '2026-12-01', 1.0, 'y')")
    tables._earnings_reported(con)
    assert _served(con) == [
        (ORCL, "ORCL", date(2026, 2, 28), 1.40, uw_frozen.NAME),
        (ORCL, "ORCL", date(2026, 5, 31), 1.62, yf_earnings.NAME),
        (ORCL, "ORCL", date(2026, 8, 31), 1.70, av_earnings.NAME)]


def test_an_eps_no_company_reports_is_not_served_and_the_quarter_falls_through(con):
    """5 Dec 2026 build: Yahoo scales a reverse-split name's EPS by the split product (TOPS 4.65e14) and UW wrote
    +-999,999.9999 placeholders. Beyond ``EPS_REPORTED_MAX`` a row is not served: ORCL 2026-05-31's Yahoo row gives
    way to UW's real one; MSFT 2026-06-30 has only a UW placeholder and stays empty; Berkshire-sized 20,000 stays."""
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{ORCL}', DATE '2026-05-31', DATE '2026-06-11', 'wrds/fundq')")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, source_as_of, "
                f"fetched_at, run_id) VALUES ('{ORCL}', 'ORCL', DATE '2026-06-11', 4.65e14, DATE '2026-12-01', 1.0, 'y')")
    _quarter(con, uw_frozen.STAGING, ORCL, "2026-05-31", "2026-06-11", 1.60, uw_frozen.NAME)
    _quarter(con, uw_frozen.STAGING, MSFT, "2026-06-30", "2026-07-29", -999999.9999, uw_frozen.NAME)
    _quarter(con, av_earnings.STAGING, MSFT, "2026-09-30", "2026-10-29", 20000.0, av_earnings.NAME)
    tables._earnings_reported(con)
    assert _served(con) == [(ORCL, "ORCL", date(2026, 5, 31), 1.60, uw_frozen.NAME),
                            (MSFT, "MSFT", date(2026, 9, 30), 20000.0, av_earnings.NAME)]


def test_a_yahoo_row_no_dated_quarter_matches_is_not_served(con):
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, source_as_of, "
                f"fetched_at, run_id) VALUES ('{MSFT}', 'MSFT', DATE '2026-10-28', 3.1, DATE '2026-12-01', 1.0, 'y')")
    tables._earnings_reported(con)
    assert _served(con) == []


def test_alpha_vantage_answer_is_parsed_as_served_and_a_refusal_is_no_answer():
    body = {"symbol": "ORCL", "quarterlyEarnings": [
        {"fiscalDateEnding": "2026-08-31", "reportedDate": "2026-09-09", "reportedEPS": "1.7",
         "estimatedEPS": "1.65", "surprise": "0.05", "surprisePercentage": "3.0303", "reportTime": "post-market"},
        {"fiscalDateEnding": "2026-11-30", "reportedDate": "2026-12-15", "reportedEPS": "None",
         "estimatedEPS": "1.8", "surprisePercentage": "None"},
        {"reportedDate": "2026-01-01"}]}
    assert av_earnings.parse(json.dumps(body)) == [
        {"period_end": date(2026, 8, 31), "report_date": date(2026, 9, 9), "eps_reported": 1.7,
         "eps_estimate": 1.65, "surprise_pct": 3.0303},
        {"period_end": date(2026, 11, 30), "report_date": date(2026, 12, 15), "eps_reported": None,
         "eps_estimate": 1.8, "surprise_pct": None}]
    with pytest.raises(SourceError, match="refused"):
        av_earnings.parse(json.dumps({"Information": "rate limit"}))


def test_only_a_company_that_reported_since_its_last_answer_is_due():
    events = [{"cik": ORCL, "report_date": date(2026, 11, 28)}, {"cik": MSFT, "report_date": date(2026, 11, 25)},
              {"cik": "1", "report_date": date(2026, 10, 1)}]                       # too old
    newest = {"ORCL": date(2026, 11, 20), "MSFT": date(2026, 11, 26)}.get       # MSFT answered after its report
    tickers = {ORCL: ["ORCL"], MSFT: ["MSFT"], "1": ["ONE"]}
    assert av_earnings.due(events, tickers, newest, date(2026, 12, 1)) == [(ORCL, "ORCL")]


def test_one_yahoo_release_dates_one_quarter_and_a_placeholder_day_is_not_served(con):
    """9 Dec 2026 store: 712 Yahoo days served for two quarters, and 9,386 UW / 417 AV rows dated on or before their
    own quarter's end. The Yahoo release goes to the latest quarter that ended before it; a placeholder day falls
    through to the next source."""
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{ORCL}', DATE '2022-09-30', DATE '2023-01-20', 'sec/filings'), "
                f"('{ORCL}', DATE '2022-12-31', DATE '2023-01-20', 'wrds/fundq')")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, source_as_of, "
                f"fetched_at, run_id) VALUES ('{ORCL}', 'ORCL', DATE '2023-01-20', 0.42, DATE '2026-12-01', 1.0, 'y')")
    _quarter(con, av_earnings.STAGING, MSFT, "2026-05-31", "2026-05-28", 4.93, av_earnings.NAME)
    _quarter(con, uw_frozen.STAGING, MSFT, "2026-05-31", "2026-06-05", 4.90, uw_frozen.NAME)
    _quarter(con, uw_frozen.STAGING, MSFT, "2026-02-28", "2026-02-28", 4.50, uw_frozen.NAME)
    tables._earnings_reported(con)
    assert _served(con) == [(ORCL, "ORCL", date(2022, 12, 31), 0.42, yf_earnings.NAME),
                            (MSFT, "MSFT", date(2026, 5, 31), 4.90, uw_frozen.NAME)]


def test_a_uw_quarter_on_a_day_a_newer_source_dates_is_not_a_second_quarter(con):
    """10 Dec 2026 store: 320 days served for a Yahoo quarter and a UW quarter a month off it (52/53-week labels)."""
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{ORCL}', DATE '2018-01-31', DATE '2018-03-06', 'wrds/fundq')")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, source_as_of, "
                f"fetched_at, run_id) VALUES ('{ORCL}', 'ORCL', DATE '2018-03-06', 0.70, DATE '2026-12-01', 1.0, 'y')")
    _quarter(con, uw_frozen.STAGING, ORCL, "2017-12-31", "2018-03-06", 0.69, uw_frozen.NAME)
    _quarter(con, uw_frozen.STAGING, ORCL, "2017-09-30", "2017-12-14", 0.62, uw_frozen.NAME)
    tables._earnings_reported(con)
    assert _served(con) == [(ORCL, "ORCL", date(2017, 9, 30), 0.62, uw_frozen.NAME),
                            (ORCL, "ORCL", date(2018, 1, 31), 0.70, yf_earnings.NAME)]


def test_a_yahoo_row_on_alpha_vantages_report_day_is_not_a_second_quarter(con):
    """#2273 item 12 (MR01, 13 Dec 2026 copy): 75 report days served twice, AV and Yahoo, for 5 January-year-end
    retailers (ZUMZ 36, TLYS 33, BBW 4). BBW 2018-02-15: AV dates it 2018-01-31, Yahoo's report day matched the
    2017-12-31 quarter, 31 days off, so the quarter-end test alone kept both. One release is one row: AV's."""
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{ORCL}', DATE '2017-12-31', DATE '2018-02-15', 'wrds/fundq')")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, ticker, report_date, eps_reported, source_as_of, "
                f"fetched_at, run_id) VALUES ('{ORCL}', 'ORCL', DATE '2018-02-15', 0.43, DATE '2026-12-01', 1.0, 'y')")
    _quarter(con, av_earnings.STAGING, ORCL, "2018-01-31", "2018-02-15", 0.43, av_earnings.NAME)
    tables._earnings_reported(con)
    assert _served(con) == [(ORCL, "ORCL", date(2018, 1, 31), 0.43, av_earnings.NAME)]


WOLF = "895419"


def _yahoo_answer(rows, ticker="WOLF", cik=WOLF, as_of="2026-12-05", fetched_at=1.0):
    """One stored Yahoo answer, as ``fetch`` writes it: ``rows`` are ``(report day, reported, estimate, surprise)``."""
    names = ("report_date", "eps_reported", "eps_estimate", "surprise_pct")
    return base.write_raw_json(yf_earnings.day_dir(as_of) / f"{ticker}.json.gz", {
        "ticker": ticker, "cik": cik, "as_of": as_of, "fetched_at": fetched_at, "run_id": "y",
        "rows": [dict(zip(names, r)) for r in rows]})


def _staged(c, raws):
    yf_earnings.DATASET.to_parquet_all(None, raws)
    yf_earnings.DATASET.build(None, c)
    return c.execute(f"SELECT report_date, eps_reported, eps_estimate, surprise_pct FROM {yf_earnings.STAGING} "
                     "ORDER BY report_date").fetchall()


@pytest.mark.parametrize("reported_first", [True, False])
def test_of_two_yahoo_rows_of_one_day_the_reported_eps_is_served(con, reported_first):
    """#2718: Yahoo gave WOLF's 19 Aug 2026 twice in one answer, once with -2.26 and once with no reported EPS. The
    build kept either, so the quarter was Yahoo's in one build and the frozen UW row's in the next."""
    con.execute("INSERT INTO fundamental_company (ticker, cik) VALUES ('WOLF', ?)", [WOLF])
    con.execute("INSERT INTO earnings_report_history (cik, period_end, report_date, source) VALUES "
                f"('{WOLF}', DATE '2026-06-30', DATE '2026-08-19', 'wrds/fundq')")
    _quarter(con, uw_frozen.STAGING, WOLF, "2026-06-30", "2026-08-19", -2.44, uw_frozen.NAME)
    rows = [("2026-08-19", -2.26, -0.75, -201.0), ("2026-08-19", None, -0.75, None)]
    _staged(con, [_yahoo_answer(rows if reported_first else rows[::-1])])
    tables._earnings_reported(con)
    assert _served(con) == [(WOLF, "WOLF", date(2026, 6, 30), -2.26, yf_earnings.NAME)]


def test_the_row_yahoo_happens_to_list_first_never_decides(con):
    # Every order of the four rows stages the same one: a reported EPS, then an estimate, then the EPS nearest zero,
    # so an EPS ``_earnings_reported`` would drop (-5.8e12) does not take the day from a sane one.
    rows = [("2022-10-27", -0.60, -0.50, -20.0), ("2022-10-27", -5.8e12, -0.50, None),
            ("2022-10-27", -0.55, None, None), ("2022-10-27", None, -0.50, None)]
    got = [_staged(con, [_yahoo_answer(order)]) for order in itertools.permutations(rows)]
    assert got == [[(date(2022, 10, 27), -0.60, -0.50, -20.0)]] * 24


def test_a_newer_yahoo_answer_still_wins_over_a_fuller_older_one(con):
    old = _yahoo_answer([("2026-08-19", -2.26, -0.75, -201.0)], as_of="2026-11-05", fetched_at=1.0)
    new = _yahoo_answer([("2026-08-19", -2.30, None, None)], as_of="2026-12-05", fetched_at=2.0)
    assert _staged(con, [old, new]) == [(date(2026, 8, 19), -2.30, None, None)]
