"""RC-public #3290: how far two providers of the same kind of data agree, from their stored bytes, in counts only."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import httpx
import pytest

from revenuechaser.app import dashboard
from revenuechaser.app.source_test import checks
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common
from revenuechaser.scripts import board_fetch

TODAY = date.today()
QUARTER = TODAY + timedelta(days=10)
KIND = {k.key: k for k in checks.KINDS}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(checks, "LEAST", 1)
    read = checks._read

    def named(k):                                       # a source a reader misspells would be dropped without a word
        found = read(k)
        assert set(found) - {"day"} <= {s.name for s in k.sources}
        return found
    monkeypatch.setattr(checks, "_read", named)
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: [])
    monkeypatch.setattr(common, "universe", lambda: [{"ticker": f"ZQ{c}", "cik": str(n)} for n, c in enumerate("ABCDE", 1)])


def parquet(path: str, columns: str, rows: list) -> None:
    target = base.parquet_root() / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as con:
        con.execute(f"CREATE TABLE t ({columns})")
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(rows[0]))})", rows)
        con.execute(f"COPY t TO '{target}' (FORMAT parquet)")


def served(kind: str, columns: str, table: str, rows: list) -> None:
    path = serving.live_path(kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute(f"CREATE TABLE {table} ({columns})")
        con.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)


def ciks() -> dict[str, str]:
    """Ticker letter -> the CIK as the readers write it."""
    return {names[0][-1]: cik for cik, names in common.tickers_by_cik(common.universe()).items()}


def estimates() -> None:
    columns = "ticker TEXT, as_of DATE, period_end DATE, horizon TEXT, eps_estimate_average DOUBLE, eps_estimate_analyst_count DOUBLE"

    def ask(day, *rows):
        parquet(f"alphavantage/earnings_estimates/day={day}/part-0.parquet", columns,
                [[f"ZQ{c}", day, QUARTER, horizon, value, 4] for c, horizon, value in rows])
    ask(TODAY - timedelta(days=30), ("D", "fiscal quarter", 1.0))                                    # too old to be today's
    ask(TODAY - timedelta(days=1), ("A", "fiscal quarter", 5.0), ("B", "fiscal quarter", 0.50), ("C", "fiscal quarter", 2.00))
    ask(TODAY, ("A", "fiscal quarter", 1.21), ("A", "fiscal year", 9.0), ("E", "fiscal quarter", None))   # the rest of the round
    cik, columns = ciks(), "cik TEXT, period TEXT, eps_trend_current DOUBLE, eps_est_analysts DOUBLE, payload TEXT, source_as_of DATE, fetched_at DOUBLE"

    def row(letter, value, ends=QUARTER, day=TODAY):
        return [cik[letter], "0q", value, 4, f'{{"period_end": {{"endDate": "{ends}"}}}}', day, 1.0]
    old = TODAY - timedelta(days=7)
    parquet(f"yfinance/estimates/date={old}/part-0.parquet", columns, [row("A", 7.0, day=old)])     # an older answer
    parquet(f"yfinance/estimates/date={TODAY}/part-0.parquet", columns, [
        row("A", 1.20), row("B", 0.58, QUARTER - timedelta(days=2)),            # one cent off, float noise and all; eight cents off
        row("C", 2.00, QUARTER - timedelta(days=91)), row("D", 1.0)])           # another quarter; only at Yahoo


def test_estimates_are_compared_for_the_same_quarter_and_within_a_cent():
    estimates()
    found = checks._read(KIND["eps_estimates"])
    assert found == {"Alpha Vantage": {"has": 3, "of": 5}, "Yahoo": {"has": 4, "of": 5, "compared": 2, "same": 1, "equal": 0}}


def test_equal_estimates_are_the_same_number_from_the_same_analysts():
    cik = ciks()
    parquet(f"alphavantage/earnings_estimates/day={TODAY}/part-0.parquet",
            "ticker TEXT, as_of DATE, period_end DATE, horizon TEXT, eps_estimate_average DOUBLE, eps_estimate_analyst_count DOUBLE",
            [[f"ZQ{c}", TODAY, QUARTER, "fiscal quarter", 1.2345, n] for c, n in (("A", 4), ("B", 5), ("C", 4))])
    parquet(f"yfinance/estimates/date={TODAY}/part-0.parquet",
            "cik TEXT, period TEXT, eps_trend_current DOUBLE, eps_est_analysts DOUBLE, payload TEXT, source_as_of DATE, fetched_at DOUBLE",
            [[cik[c], "0q", v, 4, f'{{"period_end": {{"endDate": "{QUARTER}"}}}}', TODAY, 1.0] for c, v in (("A", 1.2345), ("B", 1.2345), ("C", 1.2395))])
    found = checks._read(KIND["eps_estimates"])["Yahoo"]
    assert (found["compared"], found["same"], found["equal"]) == (3, 3, 1)


@pytest.mark.parametrize("equal", [39, 33])                                       # 33: one source's round lags by some days
def test_two_sources_of_one_feed_do_not_agree_they_repeat(monkeypatch, equal):
    only(monkeypatch, "eps_estimates", lambda _: {
        "Alpha Vantage": {"has": 40, "of": 50}, "Yahoo": {"has": 40, "of": 50, "compared": 40, "same": 40, "equal": equal}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    assert checks.main([]) == 0
    row = kind("eps_estimates")
    assert (row["state"], row["share"]) == ("one feed", 100.0)
    assert "one feed, so Yahoo is no check" in row["says"][0]


def test_an_independent_source_beside_one_feed_decides(monkeypatch):
    feed = {"Alpha Vantage": {"has": 40, "of": 50}, "Yahoo": {"has": 40, "of": 50, "compared": 40, "same": 40, "equal": 40}}
    only(monkeypatch, "eps_estimates", lambda _: {**feed, "TradingView": {"has": 40, "of": 50, "compared": 40, "same": 24}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    assert checks.main([]) == 0
    row = kind("eps_estimates")
    assert (row["state"], row["share"]) == ("differ", 60.0)
    assert "one feed" in row["says"][0]


def test_tradingviews_estimate_is_of_the_quarter_after_the_one_it_names():
    estimates()
    columns = "ticker TEXT, cik TEXT, eps_estimate DOUBLE, currency TEXT, last_period_end DATE, source_as_of DATE"
    before, two, yesterday = QUARTER - timedelta(days=91), QUARTER - timedelta(days=182), TODAY - timedelta(days=1)
    parquet(f"tradingview/estimates/date={yesterday}/part-0.parquet", columns, [
        ["ZQA", None, 9.99, "USD", before, yesterday], ["ZQB", None, 0.50, "USD", two, yesterday],            # older; another quarter
        ["ZQC", None, 2.00, "CAD", before, yesterday]])                                                  # not in dollars
    parquet(f"tradingview/estimates/date={TODAY}/part-0.parquet", columns, [["ZQA", None, 1.21, "USD", before, TODAY]])   # one name asked by hand
    assert checks._read(KIND["eps_estimates"])["TradingView"] == {"has": 2, "of": 5, "compared": 1, "same": 1}


@pytest.mark.parametrize("ticker, days, compared", [("ZQA", 91, 1), ("ZQAB", 91, 0), ("ZQA", 59, 0), ("ZQA", 121, 0)])
def test_tradingviews_estimate_is_of_the_same_share_class_and_of_the_next_quarter(monkeypatch, ticker, days, compared):
    estimates()
    named = common.universe()
    monkeypatch.setattr(common, "universe", lambda: [*named, {"ticker": "ZQAB", "cik": "1"}])          # the company's second class
    parquet(f"tradingview/estimates/date={TODAY}/part-0.parquet",
            "ticker TEXT, cik TEXT, eps_estimate DOUBLE, currency TEXT, last_period_end DATE, source_as_of DATE",
            [[ticker, None, 1.21, "USD", QUARTER - timedelta(days=days), TODAY]])
    assert checks._read(KIND["eps_estimates"])["TradingView"]["compared"] == compared


def test_the_calendar_is_judged_by_the_snapshot_from_before_the_release():
    release, cik = TODAY - timedelta(days=3), ciks()
    served("fundamentals", "cik TEXT, item TEXT, form TEXT, filing_date DATE, report_date DATE", "filing_item",
           [[cik[c], "2.02", "8-K", release + timedelta(days=1), release] for c in "ABC"] + [[cik["D"], "8.01", "8-K", release, release]])
    before, columns = release - timedelta(days=1), "symbol TEXT, report_date DATE, source_as_of DATE"
    for source, days in (("finnhub", {"A": 0, "B": 2}), ("alphavantage", {"A": 0, "B": 0, "C": 0}), ("nasdaq", {"A": 0, "B": 0, "C": 30})):
        parquet(f"{source}/earnings_calendar/date={before}/part-0.parquet", columns,
                [[f"ZQ{c}", release + timedelta(days=off), before] for c, off in days.items()])
        parquet(f"{source}/earnings_calendar/date={release}/part-0.parquet", columns,       # written on the day: it proves nothing
                [[f"ZQ{c}", release, release] for c in "ABC"])
    found = checks._read(KIND["earnings_calendar"])
    assert {n: (f["has"], f["of"], f["same"]) for n, f in found.items()} == {
        "Finnhub": (2, 3, 1), "Alpha Vantage": (3, 3, 3), "Nasdaq": (2, 3, 2)}


def test_a_release_one_calendar_has_no_earlier_snapshot_for_is_judged_for_none():
    old, new, cik = TODAY - timedelta(days=20), TODAY - timedelta(days=3), ciks()
    served("fundamentals", "cik TEXT, item TEXT, form TEXT, filing_date DATE, report_date DATE", "filing_item",
           [[cik["A"], "2.02", "8-K", old, old], [cik["B"], "2.02", "8-K", new, new]])
    for source, days in (("finnhub", [5]), ("alphavantage", [22, 5]), ("nasdaq", [5])):
        for back in days:
            as_of = TODAY - timedelta(days=back)
            parquet(f"{source}/earnings_calendar/date={as_of}/part-0.parquet", "symbol TEXT, report_date DATE, source_as_of DATE",
                    [["ZQA", old, as_of], ["ZQB", new, as_of]])
    assert {f["compared"] for f in checks._read(KIND["earnings_calendar"]).values()} == {1}


def test_the_chain_is_compared_on_the_newest_session_both_hold():
    columns, shared, later = "option_symbol TEXT, ticker TEXT, open_interest BIGINT, oi_date DATE", TODAY - timedelta(days=9), TODAY - timedelta(days=1)
    parquet(f"thetadata/option_chain/option_quote/date={shared}/part-0.parquet", columns,
            [["ZQA1", "ZQA", 5, shared], ["ZQA2", "ZQA", 6, shared], ["ZQB1", "ZQB", 7, shared]])
    parquet(f"thetadata/option_chain/option_quote/date={later}/part-0.parquet", columns, [["ZQA1", "ZQA", 5, later]])
    parquet(f"alpaca/option_chain/option_quote/date={shared}/part-0.parquet", columns,
            [["ZQA1", "ZQA", 5, shared], ["ZQA2", "ZQA", 9, shared], ["ZQB1", "ZQB", 7, shared - timedelta(days=1)]])   # another day's
    found = checks._read(KIND["option_chain"])
    assert found["Alpaca"] == {"has": 2, "compared": 2, "same": 1}
    assert checks.judged(found, "2026-12-29")["tested"] == shared.isoformat()


REVENUE = "cik TEXT, field TEXT, period_type TEXT, period_end DATE, value DOUBLE, preliminary BOOLEAN, filed DATE"


def test_segments_are_judged_by_the_reported_revenue():
    year, cik, stopped = date(TODAY.year - 1, 12, 31), ciks(), TODAY - timedelta(days=40)

    def lines(letter, source, *rows, unit="USD"):
        return [[cik[letter], source, "business", member, value, unit, year, "a1" if source == "sec/filings" else None, year, tables,
                 TODAY if source == "sec/filings" else stopped]
                for member, value, tables in rows]
    served("fundamentals", "cik TEXT, source TEXT, axis TEXT, member TEXT, value DOUBLE, unit TEXT, period_end DATE, accession TEXT, "
           "document_date DATE, report_tables VARCHAR[], source_as_of DATE", "segment_revenue",
           # a parent beside its two children adds up; Compustat's two lists are not one, and its elimination counts
           lines("A", "sec/filings", ("Whole", 100.0, ["R1"]), ("Left", 60.0, ["R2"]), ("Right", 40.0, ["R2"]))
           + lines("A", "wrds/segments", ("BUSSEG 1", 110.0, None), ("BUSSEG 2", -10.0, None), ("OPSEG 1", 100.0, None))
           + lines("B", "sec/filings", ("One", 60.0, None), ("Two", 70.0, None))                       # above the revenue
           + lines("B", "wrds/segments", ("BUSSEG 1", 55.0, None), ("BUSSEG 2", 45.0, None))
           + lines("C", "sec/filings", ("One", 100.0, None), unit="CAD") + lines("C", "wrds/segments", ("BUSSEG 1", 100.0, None))
           + lines("D", "sec/filings", ("One", 100.0, None)))                                          # Compustat has none
    served("fundamentals", REVENUE, "fundamental_fact", [[cik[c], "revenue", "annual", year, 100.0, False, year] for c in "ABCD"])
    found = checks._read(KIND["segments"])
    assert found == {"SEC": {"has": 4, "compared": 2, "same": 1}, "Compustat": {"has": 3, "compared": 2, "same": 2},
                     "day": stopped.isoformat()}


def test_a_fund_list_is_compared_with_our_first_read_after_its_day():
    held, first, later = (TODAY - timedelta(days=n) for n in (4, 3, 1))
    for day, weight in ((held, 1.0), (first, 5.0), (later, 9.0)):              # the file read on ``held`` holds the day before
        parquet(f"funds/etf_holdings/date={day}/part-0.parquet", "as_of DATE, etf TEXT, provider TEXT, ticker TEXT, weight DOUBLE",
                [[day, "ZQF", "ssga", "ZQA", weight], [day, "ZQF", "ssga", "ZQB", weight], [day, "ZQF", "ssga", "ZQD", 0.02], [day, "ZQG", "tickerinside", "ZQA", 1.0]])
    parquet(f"tickerinside/archive/fund_holdings/date={later}/part.parquet", "date DATE, fund TEXT, holdings_as_of TEXT, ticker TEXT, weight DOUBLE",
            [[later, "ZQF", held.isoformat(), "ZQA", 5.1], [later, "ZQF", held.isoformat(), "ZQC", 5.0],
             [later, "ZQF", held.isoformat(), "ZQD", 0.20],                    # 0.18 points apart, and ten times the weight
             [later, "ZQG", held.isoformat(), "ZQA", 1.0]])
    found = checks._read(KIND["etf_holdings"])
    assert found == {"Fund files": {"has": 1, "of": 1}, "TickerInside": {"has": 1, "of": 1, "compared": 4, "same": 1},
                     "day": first.isoformat()}


def test_an_index_is_compared_on_the_day_of_the_monthly_snapshot():
    old, snap, now = TODAY - timedelta(days=400), TODAY - timedelta(days=20), TODAY - timedelta(days=2)
    served("spine", "index_slug TEXT, ticker TEXT, valid_from DATE, valid_to DATE, source TEXT, source_as_of DATE", "index_membership", [
        ["sp500", "ZQA", old, None, "funds", now], ["sp500", "ZQA", old, None, "wrds/idxcst_his", snap],
        ["sp500", "ZQB", old, now, "funds", now], ["sp500", "ZQB", old, None, "wrds/idxcst_his", snap],        # left since: still the same
        ["sp500", "ZQC", now, None, "funds", now],                                                             # came since: not counted
        ["sp500", "ZQD", old, None, "funds", now],                                                             # Compustat lacks it
        ["sp500", "ZQE", old, None, "wrds/idxcst_his", snap], ["sp500", "ZQF", old, old, "wrds/idxcst_his", snap],  # the funds lack it; left long ago
        ["dow", "ZQA", old, None, "funds", now]])                                                              # no second source
    found = checks._read(KIND["index_members"])
    assert found == {"Fund files": {"has": 3}, "Compustat": {"has": 3, "compared": 4, "same": 2}, "day": snap.isoformat()}


def test_reported_eps_joins_the_reports_by_their_days():
    cik, day = ciks(), TODAY - timedelta(days=20)
    columns = "cik TEXT, ticker TEXT, period_end DATE, report_date DATE, eps_reported DOUBLE, eps_estimate DOUBLE, surprise_pct DOUBLE, source_as_of DATE, fetched_at DOUBLE"

    def row(letter, value, off=0, estimate=1.0):
        return [cik[letter], f"ZQ{letter}", day - timedelta(days=30), day + timedelta(days=off), value, estimate, None, TODAY, 1.0]
    parquet("alphavantage/earnings/ticker=ZQA/part-0.parquet", columns, [row("A", 1.00), row("B", 2.00), row("C", 3.00)])
    parquet(f"yfinance/earnings/date={TODAY}/part-0.parquet", columns, [
        row("A", 1.01, 1), row("B", 2.05), row("C", 3.00, 9),                  # a day apart; five cents off; another report
        row("A", 7.00, 1, None)])                                              # Yahoo's second row of a day: the one with an estimate wins
    found = checks._read(KIND["reported_eps"])
    assert found == {"Alpha Vantage": {"has": 3, "of": 5}, "Yahoo": {"has": 3, "of": 5, "compared": 2, "same": 1},
                     "day": day.isoformat()}


def test_past_report_days_are_judged_by_the_filing_and_only_where_there_is_one():
    cik, ends = ciks(), TODAY - timedelta(days=100)
    told = ends + timedelta(days=30)
    served("fundamentals", "gvkey TEXT, cik TEXT", "fundamental_company", [[c, cik[c]] for c in "ABC"])
    served("fundamentals", "cik TEXT, item TEXT, form TEXT, filing_date DATE, report_date DATE", "filing_item",
           [[cik[c], "2.02", "8-K", told + timedelta(days=1), told] for c in "AB"]
           + [[cik["A"], "2.02", "8-K", told + timedelta(days=50), told + timedelta(days=50)]])       # a later one neither names
    parquet(f"wrds/fundq/snapshot={TODAY}/fundq.parquet", "gvkey TEXT, datadate DATE, rdq DATE", [[c, ends, told] for c in "ABC"])
    parquet(f"uw/earnings/date={TODAY}/part-0.parquet", "cik TEXT, period_end DATE, report_date DATE, source_as_of DATE, fetched_at DOUBLE",
            [[cik["A"], ends, told, TODAY, 1.0], [cik["B"], ends, told + timedelta(days=1), TODAY, 1.0], [cik["C"], ends, told, TODAY, 1.0]])
    found = checks._read(KIND["report_days"])
    assert found == {"Compustat": {"has": 3, "compared": 2, "same": 2}, "Unusual Whales": {"has": 3, "compared": 2, "same": 1},
                     "day": told.isoformat()}


def test_prices_take_the_builds_own_report_and_its_day():
    columns = "comparison TEXT, as_of DATE, securities INTEGER, sessions INTEGER, close_differs INTEGER, last_session DATE"
    last = TODAY - timedelta(days=12)
    served("prices", columns, "wrds_price_diff", [["compustat_vs_alpaca", TODAY, 7, 100, 3, last], ["crsp_vs_alpaca", TODAY, 7, 100, 90, last],
                                                  ["compustat_vs_alpaca", TODAY - timedelta(days=30), 7, 100, 50, last]])
    found = checks._read(KIND["prices"])
    assert found == {"Compustat": {}, "Alpaca": {"has": 7, "compared": 100, "same": 97}, "day": last.isoformat()}


def test_the_float_is_compared_for_companies_with_one_line(monkeypatch):
    monkeypatch.setattr(common, "universe", lambda: [{"ticker": f"ZQ{c}", "cik": n} for c, n in (("A", "1"), ("B", "2"), ("C", "3"), ("D", "3"))])
    cik = {t: c for c, names in common.tickers_by_cik(common.universe()).items() for t in names}
    columns = "ticker TEXT, cik TEXT, float_shares DOUBLE, source_as_of DATE, fetched_at DOUBLE"
    for folder, floats in (("tradingview/float", (100.0, 100.0, 60.0, 40.0)), ("yfinance/float", (104.0, 120.0, 100.0, 100.0))):
        parquet(f"{folder}/date={TODAY}/part-0.parquet", columns, [[t, cik[t], f, TODAY, 1.0] for t, f in zip(("ZQA", "ZQB", "ZQC", "ZQD"), floats)])
    found = checks._read(KIND["float"])
    assert found == {"TradingView": {"has": 3, "of": 3}, "Yahoo": {"has": 3, "of": 3, "compared": 2, "same": 1}}


def test_a_float_answer_that_is_weeks_old_is_none():
    cik, old = ciks(), TODAY - timedelta(days=checks.ROUND_DAYS)
    columns = "ticker TEXT, cik TEXT, float_shares DOUBLE, source_as_of DATE, fetched_at DOUBLE"
    for folder, day in (("tradingview/float", old), ("yfinance/float", TODAY)):
        parquet(f"{folder}/date={day}/part-0.parquet", columns, [["ZQA", cik["A"], 100.0, day, 1.0]])
    assert checks._read(KIND["float"])["Yahoo"] == {"has": 1, "of": 5, "compared": 0, "same": 0}


def test_statements_leave_a_banks_revenue_and_a_foreign_filer_out():
    cik, ends = ciks(), TODAY - timedelta(days=60)
    served("fundamentals", "gvkey TEXT, cik TEXT, us_gaap BOOLEAN, gsector TEXT, sic TEXT", "fundamental_company",
           [["A", cik["A"], True, "45", "3571"], ["B", cik["B"], True, "40", "6020"], ["C", cik["C"], False, "45", "3571"],
            ["D", cik["D"], True, "45", "3571"]])
    served("fundamentals", "cik TEXT, source TEXT, unit TEXT", "segment_revenue",                     # D files US GAAP in Canadian dollars
           [[cik["A"], "sec/filings", "USD"], [cik["D"], "sec/filings", "USD"], [cik["D"], "sec/filings", "CAD"]])
    served("fundamentals", REVENUE, "fundamental_fact",
           [[cik[c], field, "quarterly", ends, value, False, TODAY] for c in "ABCD" for field, value in (("revenue", 100e6), ("net_income", 10e6))])
    snap = TODAY - timedelta(days=20)                                                               # Compustat stopped: the day says it
    parquet(f"wrds/fundq/snapshot={snap}/fundq.parquet", "gvkey TEXT, datadate DATE, revtq DOUBLE, niq DOUBLE",
            [["A", ends, 100.4, 11.0], ["B", ends, 50.0, 10.0], ["C", ends, 100.0, 10.0], ["D", ends, 137.0, 13.7]])
    found = checks._read(KIND["fundamentals"])
    assert found == {"SEC": {"has": 4}, "Compustat": {"has": 2, "compared": 3, "same": 2}, "day": snap.isoformat()}


def test_exchange_rates_are_compared_day_by_day():
    from revenuechaser.rcdata.build.fundamentals import fx_rates
    days = [TODAY - timedelta(days=n) for n in (2, 3)]
    parquet(f"{fx_rates.EXRT_NAME}/snapshot={TODAY}/{fx_rates.EXRT_TABLE}.parquet", "fromcurd TEXT, tocurd TEXT, datadate DATE, exratd DOUBLE",
            [["GBP", to, day, rate] for day in days for to, rate in (("USD", 1.25), ("EUR", 1.0))])                # a euro is 1.25 dollars
    parquet("yfinance/fx/part-0.parquet", "currency TEXT, day DATE, usd_per_unit DOUBLE", [["EUR", days[0], 1.255], ["EUR", days[1], 1.30]])
    found = checks._read(KIND["fx"])
    assert found == {"Compustat": {"has": 1, "of": 1}, "Yahoo": {"has": 1, "of": 1, "compared": 2, "same": 1},
                     "day": days[0].isoformat()}


def test_a_source_that_agrees_does_not_hide_one_that_differs():
    ended = TODAY - timedelta(days=60)
    served("options", "session_date DATE, ticker TEXT, days INTEGER, volatility DOUBLE, source TEXT", "iv_daily",
           [[ended, "ZQA", 30, 0.50, "ibkr"], [ended, "ZQA", 30, 0.50, "thetadata"], [TODAY, "ZQA", 30, 0.90, "thetadata"], [TODAY, "ZQA", 30, 0.50, "uw"]])
    checks.main([])
    row = kind("iv")
    assert (row["state"], row["share"], row["tested"]) == ("differ", 0.0, TODAY.isoformat())


def test_a_source_that_ended_is_compared_on_its_last_days_and_says_until_when(monkeypatch):
    last = TODAY - timedelta(days=60)
    served("options", "session_date DATE, ticker TEXT, days INTEGER, volatility DOUBLE, source TEXT", "iv_daily",
           [[last, "ZQA", 30, 0.50, "ibkr"], [last, "ZQA", 30, 0.51, "thetadata"], [TODAY, "ZQA", 30, 0.90, "thetadata"]])
    assert checks.main([]) in (0, checks.EXIT_FAILED)
    assert kind("iv")["tested"] == last.isoformat()                                 # not today: today has only ThetaData
    row = {s["name"]: s for s in kind("iv")["sources"]}
    assert (row["IBKR"]["compared"], row["IBKR"]["share"], row["IBKR"]["rhythm"]) == (1, 100.0, f"Until {last:%-d %b}")
    assert row["Unusual Whales"]["share"] is None


@pytest.mark.parametrize("same, word", [(95, "agree"), (94, "look"), (80, "look"), (79, "differ")])
def test_the_word_follows_the_share(same, word):
    assert checks.word(checks._share({"compared": 100, "same": same})) == word


def test_a_share_is_cut_and_not_rounded_up_to_the_next_word():
    assert checks._share({"compared": 10_000, "same": 9_496}) == 94.9
    assert checks._share({"compared": 10_000, "same": 9_999}) == 99.9


@pytest.mark.parametrize("nasdaq, closest", [(44, []), (45, ["Nasdaq"])])
def test_a_source_is_closer_only_with_a_clear_lead(monkeypatch, nasdaq, closest):
    only(monkeypatch, "earnings_calendar", lambda _: {
        "Finnhub": {"has": 90, "of": 100, "compared": 100, "same": 40}, "Nasdaq": {"has": 90, "of": 100, "compared": 100, "same": nasdaq}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    assert checks.main([]) == 0
    assert [s["name"] for s in kind("earnings_calendar")["sources"] if s["closest"]] == closest


def test_a_missing_folder_is_named_without_its_partition():
    with pytest.raises(checks.NoInput, match=r"^nasdaq/earnings_calendar$"):
        checks._parquet("nasdaq/earnings_calendar/date=*/*.parquet")


def test_too_few_rows_are_no_result(monkeypatch):
    monkeypatch.setattr(checks, "LEAST", 30)
    assert checks.word(checks._share({"compared": 29, "same": 29})) == "not tested"
    with pytest.raises(checks.NoInput):
        checks.judged({"Yahoo": {"compared": 29, "same": 29}}, "2026-12-29")


def only(monkeypatch, key: str, read) -> None:
    monkeypatch.setattr(checks, "KINDS", (KIND[key]._replace(read=read),))


def kind(key: str) -> dict:
    return next(k for k in checks.report()["kinds"] if k["key"] == key)


def test_a_run_that_cannot_judge_keeps_the_last_result_and_says_why(monkeypatch):
    only(monkeypatch, "earnings_calendar", lambda _: {
        "Finnhub": {"has": 7, "of": 10, "compared": 10, "same": 4}, "Alpha Vantage": {"has": 9, "of": 10, "compared": 10, "same": 5},
        "Nasdaq": {"has": 9, "of": 10, "compared": 10, "same": 6}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    assert checks.main([]) == 0
    first = kind("earnings_calendar")
    assert (first["state"], first["share"], first["compared"], first["why"]) == ("differ", 40.0, 10, None)
    assert [s["name"] for s in first["sources"] if s["closest"]] == ["Nasdaq"]
    assert first["says"][0] == "Nasdaq passes this test more often than Finnhub, the first source."

    def gone(_):
        raise checks.NoInput("nasdaq/earnings_calendar")
    only(monkeypatch, "earnings_calendar", gone)
    assert checks.main([]) == 0
    assert kind("earnings_calendar") == {**first, "why": "no input: nasdaq/earnings_calendar"}

    def broken(_):
        raise ValueError("ZQA 1.21")
    only(monkeypatch, "earnings_calendar", broken)
    assert checks.main([]) == checks.EXIT_FAILED
    assert kind("earnings_calendar")["why"] == "failed: ValueError"               # the message can hold a value

    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: ["job lock rcdata_build"])
    assert checks.main([]) == checks.EXIT_NOT_RUN
    assert (kind("earnings_calendar")["state"], kind("earnings_calendar")["why"]) == ("differ", "failed: ValueError")     # the failure stands


@pytest.mark.parametrize("busy, state", [([], "not tested"), (["job lock rcdata_build"], "agree")])
def test_an_agree_that_a_run_could_not_repeat_is_not_said_again(monkeypatch, busy, state):
    only(monkeypatch, "float", lambda _: {"TradingView": {"has": 50, "of": 50}, "Yahoo": {"has": 50, "of": 50, "compared": 50, "same": 50}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    assert checks.main([]) == 0 and kind("float")["state"] == "agree"

    def gone(_):
        raise FileNotFoundError("/market/ticker=ZQA")
    only(monkeypatch, "float", gone)
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: busy)
    checks.main([])
    row = kind("float")
    assert (row["state"], row["share"]) == (state, 100.0) and "ZQ" not in row["why"]
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: ["job lock rcdata_build"])
    checks.main([])                                                               # a skipped run after it wipes no failure
    assert (kind("float")["state"], kind("float")["why"]) == (state, row["why"])


def test_a_dashboard_that_does_not_answer_is_not_a_busy_store(monkeypatch):
    only(monkeypatch, "float", lambda _: {"TradingView": {"has": 50, "of": 50}, "Yahoo": {"has": 50, "of": 50, "compared": 50, "same": 50}})
    monkeypatch.setattr(checks, "_read", lambda k: k.read(None))
    checks.main([])
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: ["job lock rcdata_build"])
    checks.main([])

    def down(*_):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(board_fetch, "_wait_idle", down)
    assert checks.main([]) == checks.EXIT_NOT_RUN
    assert (kind("float")["state"], kind("float")["why"]) == ("not tested", "not run: the dashboard did not answer")


def test_print_stores_nothing_and_the_output_has_no_ticker(monkeypatch, capsys):
    estimates()
    only(monkeypatch, "eps_estimates", checks._estimates)
    assert checks.main(["--print"]) == 0
    assert "ZQ" not in capsys.readouterr().out
    assert ops.setting_changes(checks.STATE) == []


def test_the_route_answers_every_kind_before_the_first_run():
    body = dashboard.app.test_client().get("/api/source-test").get_json()
    assert body["ok"] and body["ran"] is None
    assert {k["key"] for k in body["kinds"]} == set(KIND)
    assert {k["state"] for k in body["kinds"]} == {"not tested"}


def test_every_kind_has_two_sources_and_its_reader_names_only_them():
    for k in checks.KINDS:
        assert len(k.sources) >= 2, k.key
        assert k.sources[0].role == "first", k.key


def test_the_screens_name_the_limits_the_code_judges_by():
    line = (f"Agree: {checks.AGREE:.0f}% or more. Look: {checks.LOOK:.0f} to {checks.AGREE:.0f}%. Differ: below {checks.LOOK:.0f}%.")
    root = Path(checks.__file__).parents[2]
    for screen in ("v2/web/src/settings/SourceTest.tsx", "v2/android/app/src/main/java/com/revenuechaser/v2/ui/settings/SourceTestSection.kt"):
        assert line in (root / screen).read_text(encoding="utf-8"), screen
