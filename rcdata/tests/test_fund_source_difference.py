"""``source_difference`` (#2207): every Compustat value and feed EPS that is not the SEC's, with the reason the stored
numbers prove, or none. Invented companies and numbers; no network."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import serving_versions
from revenuechaser.rcdata.build import ticker_history
from revenuechaser.rcdata.build.fundamentals import (av_earnings, differences, filings, fx_rates, tables, uw_frozen,
                                                     wrds_fund, yf_earnings)

CIK, GVKEY = "1", "g1"
Q = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31)]


@pytest.fixture
def con(monkeypatch):
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    monkeypatch.setattr(fx_rates, "held_rates", lambda: fx_rates.index_rates(
        [(cur, d.isoformat(), rate) for cur, rate in (("XAU", 0.5), ("XPT", 1.08)) for d in Q]))
    c = duckdb.connect()
    for table in ("fundamental_company", "fundamental_fact", "earnings_reported", "segment_revenue"):
        tables.create(c, table)
    tables._ensure_staging(c)
    _company(c, CIK, GVKEY)
    return c


def _company(c, cik, gvkey, us_gaap=True, gsector="20"):
    c.execute("INSERT INTO fundamental_company (ticker, cik, gvkey, us_gaap, gsector) VALUES (?, ?, ?, ?, ?)",
              [f"T{cik}", cik, gvkey, us_gaap, gsector])


def _sec(c, field, value, day=Q[3], first=None, period_type="quarterly", cik=CIK):
    c.execute("INSERT INTO fundamental_fact (cik, field, period_type, period_end, value, unit, accn, filed, derived, "
              "preliminary, source, first_value) VALUES (?, ?, ?, ?, ?, 'USD', 'a', DATE '2025-02-01', false, false, "
              "'sec/companyfacts', ?)", [cik, field, period_type, day, value, first])


def _compustat(c, day=Q[3], gvkey=GVKEY, dataset=wrds_fund.FUNDQ, **items):
    c.execute(f"INSERT INTO {dataset.staging} (gvkey, datadate, {', '.join(items)}) VALUES "
              f"(?, ?, {', '.join('?' * len(items))})", [gvkey, day, *items.values()])


def _feed(c, eps, day=Q[3], source=av_earnings.NAME, served=True):
    if served:
        c.execute("INSERT INTO earnings_reported (cik, ticker, period_end, eps_reported, source) VALUES "
                  "(?, 'T1', ?, ?, ?)", [CIK, day, eps, source])
    staging = {av_earnings.NAME: av_earnings.STAGING, uw_frozen.NAME: uw_frozen.STAGING}[source]
    c.execute(f"INSERT INTO {staging} (cik, period_end, eps_reported) VALUES (?, ?, ?)", [CIK, day, eps])


def _reasons(c, field=None):
    tables._differences(c)
    return c.execute("SELECT reason FROM source_difference WHERE ? IS NULL OR field = ? "
                     "ORDER BY cik, period_end, field, source", [field, field]).fetchall()


def test_a_row_is_a_difference_and_an_agreeing_value_has_none(con):
    _sec(con, "revenue", 200e6)
    _sec(con, "net_income", 10e6)
    _compustat(con, revtq=200.5, niq=13.0)             # revenue is inside the half percent
    tables._differences(con)
    assert con.execute("SELECT * FROM source_difference").fetchall() == [
        (CIK, "wrds/fundq", "net_income", "quarterly", Q[3], 13e6, 10e6, None)]
    assert differences.note(con) == "1 differences from the SEC: none explained; 1 unexplained"


def test_a_filer_the_agreement_check_leaves_out_has_no_row(con):
    _company(con, "2", "g2", us_gaap=False)
    _company(con, "3", "g3", gsector="40")
    for cik in ("2", "3"):
        _sec(con, "revenue", 100e6, cik=cik)
        _compustat(con, gvkey=f"g{cik}", revtq=150.0)
    assert _reasons(con) == []


def test_the_sec_other_version_of_the_period_is_a_restatement(con):
    _sec(con, "net_income", 12e6, first=10e6)
    _compustat(con, niq=10.0)
    _sec(con, "net_income", 50e6, first=40e6, period_type="annual")
    _compustat(con, dataset=wrds_fund.FUNDA, ni=50.0)  # funda is held against the first-reported value
    assert _reasons(con) == [("restatement",), ("restatement",)]


def test_a_neighbouring_period_is_a_fiscal_shift_only_to_the_thousandth(con):
    for day, value in zip(Q, (100e6, 120e6, 140e6, 160e6)):
        _sec(con, "revenue", value, day)
    _compustat(con, Q[1], revtq=100.0)
    _compustat(con, Q[2], revtq=160.5)                 # 0.3 % from the next quarter: near, not the same
    assert _reasons(con) == [("fiscal_shift",), (None,)]


def _reports_in(c, currency):
    c.execute("INSERT INTO segment_revenue (cik, period_end, axis, segment, member, concept, value, unit, source) "
              f"VALUES ('1', DATE '2024-12-31', 'product', 'P', 'P', 'R', 1, ?, '{filings.NAME}')", [currency])


def test_a_ratio_that_is_the_filers_own_rate_is_currency(con):
    _reports_in(con, "XAU")
    _sec(con, "revenue", 50e6)
    _sec(con, "net_income", 5e6)
    _compustat(con, revtq=101.0, niq=6.0)              # 101 / 50 is the rate of 0.5; 6 / 5 is not
    assert _reasons(con) == [(None,), ("currency",)]


def test_a_currency_near_the_dollar_proves_nothing(con):
    _reports_in(con, "XPT")                            # at 1.08 any gap of some percent would look like the rate
    _sec(con, "revenue", 100e6)
    _compustat(con, revtq=108.0)
    assert _reasons(con) == [(None,)]


def test_a_company_that_reports_in_dollars_is_never_currency(con):
    _sec(con, "revenue", 50e6)
    _compustat(con, revtq=100.0)
    assert _reasons(con) == [(None,)]


def test_debt_with_the_lease_liabilities_is_leases(con):
    _sec(con, "total_debt", 100e6)
    _sec(con, "operating_lease_noncurrent", 20e6)
    _sec(con, "operating_lease_current", 5e6)
    _compustat(con, dlttq=110.0, dlcq=15.0)
    _sec(con, "total_debt", 100e6, Q[2])
    _compustat(con, Q[2], dlttq=110.0, dlcq=15.0)      # no lease tagged that quarter: nothing proves it
    _sec(con, "total_debt", 100e6, Q[1])
    _sec(con, "operating_lease_total", 25e6, Q[1])
    _compustat(con, Q[1], dlttq=110.0, dlcq=15.5)      # 0.4 % off the sum: near, not the same
    assert _reasons(con) == [(None,), (None,), ("leases",)]


def test_a_debt_of_zero_matches_no_other_zero(con):
    _sec(con, "total_debt", 100e6)
    _sec(con, "total_debt", 0.0, Q[2])
    _sec(con, "lt_debt_total", 0.0)
    _compustat(con, dlttq=0.0, dlcq=0.0)
    assert _reasons(con) == [(None,)]


def test_eps_with_an_agreeing_net_income_is_a_split_when_the_ratio_repeats_else_per_share(con):
    for day, sec, compustat in ((Q[0], 0.50, 1.00), (Q[1], 0.60, 1.20), (Q[2], 0.70, 0.75),
                                (Q[3], 0.50, 2.50)):
        _sec(con, "net_income", 10e6, day)
        _sec(con, "eps_diluted", sec, day)
        _compustat(con, day, niq=10.0, epsfxq=compustat)
    assert _reasons(con) == [("split",), ("split",), ("per_share",), ("per_share",)]


def test_eps_whose_net_income_differs_too_names_it(con):
    _sec(con, "net_income", 10e6)
    _sec(con, "eps_diluted", 0.50)
    _compustat(con, niq=14.0, epsfxq=0.70)
    _sec(con, "net_income", 10e6, Q[2])
    _sec(con, "eps_diluted", 0.50, Q[2])
    _compustat(con, Q[2], niq=10.1, epsfxq=2.00)       # one percent of net income does not make EPS four times
    _sec(con, "net_income", 100e6, Q[1])
    _sec(con, "eps_diluted", 0.50, Q[1])
    _compustat(con, Q[1], niq=99.4, epsfxq=0.48)       # 0.6 percent explains a third of a cent of the two
    assert _reasons(con, "eps_diluted") == [(None,), (None,), ("net_income",)]


def test_a_feeds_eps_is_adjusted_only_when_a_second_feed_gives_it_too(con):
    for day, sec in ((Q[1], 1.00), (Q[2], 1.10), (Q[3], 1.20)):
        _sec(con, "eps_diluted", sec, day)
    _feed(con, 1.15, Q[1])
    _feed(con, 1.15, Q[1], uw_frozen.NAME, served=False)
    _feed(con, 1.30, Q[2])
    _feed(con, 1.55, Q[2], uw_frozen.NAME, served=False)
    _feed(con, 1.21, Q[3])                             # a cent is rounding, not a difference
    assert _reasons(con) == [("adjusted_eps",), (None,)]


def test_yahoo_is_a_second_feed_by_its_report_day(con):
    for day in (Q[2], Q[3]):
        _sec(con, "eps_diluted", 1.00, day)
        _feed(con, 1.15, day)
    con.execute("UPDATE earnings_reported SET report_date = period_end + 30")
    con.execute(f"INSERT INTO {yf_earnings.STAGING} (cik, report_date, eps_reported) VALUES ('1', ?, 1.15)",
                [date(2025, 2, 1)])                    # two days from the report of Q4 only
    assert _reasons(con) == [(None,), ("adjusted_eps",)]


def test_a_feeds_whole_factor_in_three_quarters_is_a_split(con):
    for day, sec in zip(Q, (0.50, 0.60, 0.70, 0.80)):
        _sec(con, "eps_diluted", sec, day)
        _feed(con, sec * (4 if day != Q[3] else 3), day)
    assert _reasons(con) == [("split",)] * 3 + [(None,)]


def test_a_build_on_the_live_copy_makes_the_table_again(con):
    _sec(con, "revenue", 100e6)
    _compustat(con, revtq=150.0)
    assert tables._differences(con) == 1
    con.execute("UPDATE fundamental_fact SET value = 150e6")
    assert tables._differences(con, ciks=[CIK]) == 0
    assert "source_difference" in serving_versions.SHRINKS_BY_CHOICE       # a fixed difference must not stop a build
