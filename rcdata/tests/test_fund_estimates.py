"""``yfinance/estimates`` (build plan PR 12): analyst estimates per Tier A company, asked in three rounds a week
(``core/providers/yfinance.get_earnings_trend``, the yfinance library faked at its ``Ticker``, never Yahoo); the
newest snapshot served as ``estimate_latest`` and the old ``estimate_snapshots`` shape."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import spend
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base, due, ticker_history
from revenuechaser.rcdata.build.fundamentals import av_earnings, av_estimates, common, estimates, recommendation, tables

from . import fund_fixture as fx


def _blocks(eps_avg=1.5, nan_avg=False) -> dict:
    """The four blocks as yfinance's ``get_*(as_dict=True)`` gives them: ``{field: {period: value}}``."""
    periods = ["0q", "+1q", "0y", "+1y"]

    def block(**cols):
        return {k: dict(zip(periods, v)) for k, v in cols.items()}
    return {
        "earnings_estimate": block(numberOfAnalysts=[30, 28, 40, 38],
                                   avg=[float("nan") if nan_avg else eps_avg, 1.6, 6.5, 7.2],
                                   low=[1.4, 1.5, 6.1, 6.6], high=[1.7, 1.8, 7.0, 8.0], currency=["USD"] * 4),
        "revenue_estimate": block(numberOfAnalysts=[25, 24, 35, 33], avg=[9.1e10, 9.5e10, 3.9e11, 4.2e11]),
        "eps_trend": block(current=[1.5, 1.6, 6.5, 7.2], **{"7daysAgo": [1.5] * 4}),
        "eps_revisions": block(upLast7days=[2, 1, 3, 2], downLast7Days=[0, 0, 1, 0]),
    }


@pytest.fixture
def yf(monkeypatch):
    import yfinance
    asked: list[str] = []
    answers: dict[str, object] = {}

    class Ticker:
        def __init__(self, ticker):
            asked.append(ticker)
            self.answer = answers.get(ticker, _blocks())
            if isinstance(self.answer, dict) and "trend" in self.answer:
                self._analysis = SimpleNamespace(_earnings_trend=self.answer["trend"])

        def _get(self, name):
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer.get(name, {})

        def get_earnings_estimate(self, as_dict=False):
            return self._get("earnings_estimate")

        def get_revenue_estimate(self, as_dict=False):
            return self._get("revenue_estimate")

        def get_eps_trend(self, as_dict=False):
            return self._get("eps_trend")

        def get_eps_revisions(self, as_dict=False):
            return self._get("eps_revisions")

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    fx.spine()
    return asked, answers


def test_one_request_per_company_and_the_newest_snapshot_served(yf):
    asked, answers = yf
    answers["MSFT"] = _blocks(nan_avg=True)
    check = fx.run(estimates.NAME, "2026-10-26")
    assert check["result"] == "changed", check["note"]
    assert asked == ["HEI", "MSFT", "ORCL", "TM"]                 # one per company: HEI, not HEI-A
    assert ops.calls_today("yfinance") == 4
    assert fx.q("SELECT period, eps_est_avg, eps_est_analysts, rev_est_avg, eps_rev_down_7d, source_as_of "
                "FROM estimate_latest WHERE ticker = 'MSFT' ORDER BY period") == [
        ("+1q", 1.6, 28.0, 9.5e10, 0.0, date(2026, 10, 26)), ("+1y", 7.2, 38.0, 4.2e11, 0.0, date(2026, 10, 26)),
        ("0q", None, 30.0, 9.1e10, 0.0, date(2026, 10, 26)),               # Yahoo's NaN is NULL, never 0
        ("0y", 6.5, 40.0, 3.9e11, 1.0, date(2026, 10, 26))]
    assert fx.q("SELECT cik FROM estimate_latest WHERE ticker = 'HEI' GROUP BY cik") == [("46619",)]
    assert fx.q("SELECT ticker, session_date, period, eps_est_avg, source FROM estimate_snapshots "
                "WHERE ticker = 'ORCL' AND period = '0q'") == [("ORCL", date(2026, 10, 26), "0q", 1.5, "yfinance")]
    assert "4 of 4 Tier A companies have estimates" in check["note"]


def test_the_day_each_period_ends_is_kept_with_the_answer(yf):
    """Earnings Radar R1's test (ES01) must show which quarter a ``0q`` row was: Yahoo says it, the library drops it."""
    asked, answers = yf
    ends = {"0q": "2027-01-31", "+1q": "2027-04-30", "0y": "2027-01-31", "+1y": "2028-01-31"}
    answers["MSFT"] = {**_blocks(), "trend": [{"period": p, "endDate": d} for p, d in ends.items()]}
    check = fx.run(estimates.NAME, "2026-10-26")
    assert len(asked) == 4                                        # no request of its own
    raw = base.read_raw_json(estimates.day_dir("2026-10-26") / "MSFT.json.gz")
    assert raw["blocks"]["period_end"] == {"endDate": ends}
    served = dict(fx.q("SELECT period, payload FROM estimate_latest WHERE ticker = 'MSFT'"))
    assert {p: json.loads(v)["period_end"]["endDate"] for p, v in served.items()} == ends
    assert "3 answers without a period end date" in check["note"]  # the other companies: their estimates are kept
    assert "period_end" not in json.loads(fx.q("SELECT payload FROM estimate_latest WHERE ticker = 'ORCL' "
                                               "AND period = '0q'")[0][0])


def test_asked_again_on_the_next_round_day_and_the_newer_snapshot_wins(yf):
    asked, answers = yf
    fx.run(estimates.NAME, "2026-10-26")
    fx.run(estimates.NAME, "2026-10-28")
    assert len(asked) == 4                                        # Monday's round is read: Wednesday asks nothing
    answers["MSFT"] = _blocks(eps_avg=1.55)
    fx.run(estimates.NAME, "2026-10-29")                          # Thursday, a new round
    assert len(asked) == 8
    assert fx.q("SELECT eps_est_avg, source_as_of FROM estimate_latest WHERE ticker = 'MSFT' AND period = '0q'") == [
        (1.55, date(2026, 10, 29))]


def test_a_company_that_changed_ticker_keeps_one_row_a_period(yf):
    """#1545: the provider is asked under the ticker of the day, so after a rename the staging holds the company's
    periods twice -- once under each symbol. ``estimate_latest`` is the company's newest estimates per period, so
    it holds one row a period, named by the ticker the universe holds today (the measured 28 duplicated
    company-periods of the audit of 21 Nov 2026)."""
    asked, answers = yf
    fx.spine([{**c, "ticker": "MSFTOLD"} if c["ticker"] == "MSFT" else c for c in fx.COMPANIES])
    fx.run(estimates.NAME, "2026-10-26")
    assert "MSFTOLD" in asked
    fx.spine()                                                    # the rename reaches the spine
    answers["MSFT"] = _blocks(eps_avg=1.55)
    fx.run(estimates.NAME, "2026-11-02")
    assert fx.q("SELECT ticker, period, eps_est_avg FROM estimate_latest WHERE cik = '789019' "
                "ORDER BY period") == [("MSFT", "+1q", 1.6), ("MSFT", "+1y", 7.2), ("MSFT", "0q", 1.55),
                                       ("MSFT", "0y", 6.5)]
    assert fx.q("SELECT count(*) FROM estimate_latest WHERE ticker = 'MSFTOLD'") == [(0,)]


def _tables(con) -> None:
    """What ``tables._estimates`` reads, empty."""
    for table in ("fundamental_company", "earnings_report_history", "earnings_reported", "filing_item"):
        tables.create(con, table)
    tables._ensure_staging(con)


def _insert(con, table: str, **row) -> None:
    con.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


ON = date(2026, 12, 28)
Q3, Q4, Q1, Q2 = date(2026, 9, 26), date(2026, 12, 26), date(2027, 3, 27), date(2027, 6, 30)


def _served(monkeypatch, answers, reported=(date(2026, 9, 30), date(2026, 11, 1)), ticker="BRK.B") -> list[tuple]:
    """``estimate_latest`` on ``ON`` for one company Yahoo answered too. ``answers``: (ask day, period end, horizon, EPS)."""
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    con = duckdb.connect()
    _tables(con)
    _insert(con, "fundamental_company", ticker=ticker, cik="1")
    if reported:
        _insert(con, "earnings_report_history", cik="1", period_end=reported[0], report_date=reported[1], source="s")
    for period in estimates.PERIODS:
        _insert(con, estimates.STAGING, cik="1", ticker=ticker, period=period, eps_trend_current=9.0, source_as_of=ON,
                fetched_at=1.0, run_id="y")
    for day, ends, horizon, eps, *rest in answers:
        _insert(con, av_estimates.STAGING, ticker=av_estimates.norm_ticker(ticker), as_of=day, period_end=ends,
                horizon=horizon, eps_estimate_average=eps, eps_estimate_low=rest[0] if rest else None, eps_estimate_average_30_days_ago=1.0,
                eps_estimate_revision_up_trailing_30_days=3.0, eps_estimate_revision_down_trailing_30_days=0.0,
                fetched_at=2.0, run_id="a")
    tables._estimates(con, on=ON)
    tables._estimate_view(con)
    return con.execute("SELECT period, eps_trend_current, eps_trend_30d, eps_rev_up_30d, eps_rev_down_30d, "
                       "json_extract_string(payload, '$.period_end.endDate'), source FROM estimate_snapshots "
                       "ORDER BY period").fetchall()


def test_alpha_vantage_is_served_with_the_quarter_not_yet_reported_as_the_current_one_3271(monkeypatch):
    """avo, 28 Dec 2026: "asil kaynak alpha vantage olsun". Its answer names no current quarter and holds old ones."""
    quarters = [(ON, ends, "fiscal quarter", eps) for ends, eps in ((Q3, 0.1), (Q4, 1.1), (Q1, 1.2), (Q2, 1.3))]
    years = [(ON, date(y, 12, 31), "fiscal year", eps) for y, eps in ((2025, 4.0), (2026, 5.0), (2027, 6.0))]
    older = [(date(2026, 12, 24), Q4, "fiscal quarter", 7.0)]
    assert _served(monkeypatch, quarters + years + older) == [
        ("+1q", 1.2, 1.0, 3.0, 0.0, "2027-03-27", "alphavantage"), ("+1y", 6.0, 1.0, 3.0, 0.0, "2027-12-31", "alphavantage"),
        ("0q", 1.1, 1.0, 3.0, 0.0, "2026-12-26", "alphavantage"), ("0y", 5.0, 1.0, 3.0, 0.0, "2026-12-31", "alphavantage")]


@pytest.mark.parametrize("answers, reported", [
    ([(date(2026, 12, 13), Q4, "fiscal quarter", 1.1)], (Q3, date(2026, 11, 1))),       # 15 days old
    ([(ON, Q4, "fiscal quarter", None)], (Q3, date(2026, 11, 1))),                        # no estimate for the quarter
    ([(ON, Q3, "fiscal quarter", 1.1)], (Q3, date(2026, 11, 1))),                         # nothing after the last report
    ([(ON, Q4, "fiscal quarter", 1.1)], (date(2026, 3, 31), date(2026, 5, 1))),            # a gap: which quarter is next?
    ([(ON, Q1, "fiscal quarter", 1.2), (ON, Q2, "fiscal quarter", 1.3)], (Q3, date(2026, 11, 1))),  # it lacks Q4
    ([(ON, Q4, "fiscal quarter", 1.1, 1.2)], (Q3, date(2026, 11, 1))),                    # below its own low (#2160)
    ([(ON, e, "fiscal quarter", 1.1) for e in (date(2026, 6, 30), Q3, Q4)], (date(2026, 3, 31), date(2026, 5, 1))),  # it lags
    ([(ON, Q4, "fiscal quarter", 1.1)], None)])                                            # no reported quarter known
def test_yahoo_stays_whole_where_alpha_vantage_is_not_usable_3271(monkeypatch, answers, reported):
    rows = _served(monkeypatch, answers, reported)
    assert [(r[0], r[1], r[-1]) for r in rows] == [(p, 9.0, "yfinance") for p in sorted(estimates.PERIODS)]


def test_a_quarterly_report_at_the_sec_shows_the_quarter_as_out_3271(monkeypatch):
    """The report day of Q3 is not in the store yet, its 10-Q is: Q3 is not the current quarter any more."""
    create = _tables

    def with_filing(con):
        create(con)
        _insert(con, "filing_item", cik="1", accession="a", form="10-Q", kind="item", filing_date=date(2026, 11, 4),
                report_date=Q3, source="s")
    monkeypatch.setitem(globals(), "_tables", with_filing)
    rows = _served(monkeypatch, [(ON, e, "fiscal quarter", v) for e, v in ((Q3, 1.0), (Q4, 1.1))], (date(2026, 6, 30), date(2026, 8, 1)))
    assert [(r[0], r[1]) for r in rows] == [("0q", 1.1)]


@pytest.mark.parametrize("released, day, source", [
    (date(2026, 12, 17), date(2026, 12, 17), "yfinance"), (date(2026, 12, 11), date(2026, 12, 11), "yfinance"),
    (date(2026, 12, 11), None, "yfinance"), (date(2026, 11, 20), date(2026, 11, 20), "alphavantage")])
def test_results_in_an_8k_after_the_quarters_end_leave_the_company_with_yahoo_3271(monkeypatch, released, day, source):
    """NKE, 28 Dec 2026: the quarter to 30 November was out since the 17th, and neither its 10-Q nor its EPS was stored."""
    create = _tables

    def with_release(con):
        create(con)
        _insert(con, "filing_item", cik="1", accession="a", form="8-K", item="2.02", kind="item", filing_date=released,
                report_date=day, source="s")
    monkeypatch.setitem(globals(), "_tables", with_release)
    rows = _served(monkeypatch, [(ON, date(2026, 11, 30), "fiscal quarter", 1.1)], (date(2026, 8, 31), date(2026, 9, 30)))
    assert {r[-1] for r in rows} == {source}


@pytest.mark.parametrize("eps, served", [(None, "yfinance"), (-0.05, "alphavantage")])
def test_a_report_day_of_alpha_vantage_without_an_eps_does_not_say_the_quarter_is_out_3271(monkeypatch, eps, served):
    """YCBD, 28 Dec 2026: Alpha Vantage's expected day of the September quarter had passed, and no report was out."""
    create = _tables

    def with_day(con):
        create(con)
        _insert(con, "earnings_report_history", cik="1", period_end=Q3, report_date=date(2026, 12, 18), source="alphavantage/earnings")
        if eps is not None:
            _insert(con, "earnings_reported", cik="1", period_end=Q3, report_date=date(2026, 12, 18), eps_reported=eps,
                    source="alphavantage/earnings")
    monkeypatch.setitem(globals(), "_tables", with_day)
    rows = _served(monkeypatch, [(ON, Q3, "fiscal quarter", 1.0), (ON, Q4, "fiscal quarter", 1.1)], (date(2026, 6, 30), date(2026, 8, 13)))
    assert {r[-1] for r in rows} == {served}


@pytest.mark.parametrize("day, served", [
    (date(2026, 12, 27), "yfinance"), (date(2026, 12, 29), "alphavantage")])              # yesterday's; one still to come
def test_a_report_of_yesterday_with_no_filing_stored_yet_leaves_the_company_with_yahoo_3409(monkeypatch, day, served):
    """Alpha Vantage's day is only in its own answer then: ``earnings_report_history`` waits for a filing (#3308)."""
    create = _tables

    def with_answer(con):
        create(con)
        _insert(con, av_earnings.STAGING, cik="1", ticker="BRK.B", period_end=Q3, report_date=day)
    monkeypatch.setitem(globals(), "_tables", with_answer)
    quarters = [(ON, Q3, "fiscal quarter", 1.0), (ON, Q4, "fiscal quarter", 1.1)]
    assert {r[-1] for r in _served(monkeypatch, quarters, (date(2026, 6, 30), date(2026, 8, 13)))} == {served}


def test_a_reported_quarter_under_its_months_end_is_not_the_current_one_3271(monkeypatch):
    """PepsiCo's third quarter ends on 5 September in its 10-Q, and Alpha Vantage may write 30 September."""
    rows = _served(monkeypatch, [(ON, date(2026, 9, 30), "fiscal quarter", 1.0), (ON, date(2026, 12, 31), "fiscal quarter", 1.1)],
                   (date(2026, 9, 5), date(2026, 10, 8)))
    assert [(r[0], r[1]) for r in rows] == [("0q", 1.1)]


def test_no_yahoo_row_of_the_old_sec_number_beside_alpha_vantage_3271(monkeypatch):
    create = _tables

    def with_old_number(con):
        create(con)
        _insert(con, estimates.STAGING, cik="77", ticker="BRK.B", period="+1y", eps_trend_current=9.0, source_as_of=ON,
                fetched_at=1.0, run_id="y")
    monkeypatch.setitem(globals(), "_tables", with_old_number)
    assert [(r[0], r[-1]) for r in _served(monkeypatch, [(ON, Q4, "fiscal quarter", 1.1)])] == [("0q", "alphavantage")]


def test_an_older_answer_never_stands_in_for_the_newest_one_3271(monkeypatch):
    """After a report the newest answer has moved on; the one before it would serve the reported quarter."""
    rows = _served(monkeypatch, [(date(2026, 12, 24), Q4, "fiscal quarter", 1.1), (ON, Q1, "fiscal quarter", 1.2)])
    assert {r[-1] for r in rows} == {"yfinance"}


def test_the_other_share_class_of_the_same_day_is_served_3271(monkeypatch):
    create = _tables

    def with_class_c(con):
        create(con)
        _insert(con, "fundamental_company", ticker="ZZZ", cik="1")
        _insert(con, av_estimates.STAGING, ticker="ZZZ", as_of=ON, period_end=Q4, horizon="fiscal quarter",
                eps_estimate_average=1.3, fetched_at=2.0, run_id="a")
    monkeypatch.setitem(globals(), "_tables", with_class_c)
    assert [(r[0], r[1]) for r in _served(monkeypatch, [(ON, Q4, "fiscal quarter", None)])] == [("0q", 1.3)]


def test_a_company_whose_old_ticker_is_reused_keeps_its_yahoo_rows_3271(monkeypatch):
    create = _tables

    def with_former_owner(con):
        create(con)
        _insert(con, "fundamental_company", ticker="OTHER", cik="2")
        _insert(con, estimates.STAGING, cik="2", ticker="BRK.B", period="0q", eps_trend_current=5.0, source_as_of=ON,
                fetched_at=1.0, run_id="y")
    monkeypatch.setitem(globals(), "_tables", with_former_owner)
    assert sorted((r[1], r[-1]) for r in _served(monkeypatch, [(ON, Q4, "fiscal quarter", 1.1)])) == [
        (1.1, "alphavantage"), (5.0, "yfinance")]


def test_no_company_mixes_the_two_sources_3271(monkeypatch):
    """Alpha Vantage names one quarter only: Yahoo does not fill the other periods."""
    assert [(r[0], r[-1]) for r in _served(monkeypatch, [(ON, Q4, "fiscal quarter", 1.1)])] == [("0q", "alphavantage")]


def test_a_build_serves_the_stored_alpha_vantage_answer_3271(yf, monkeypatch):
    """The whole path: the lane's Parquet, the staging and the served row, and the note that counts it."""
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(tables, "_report_history", lambda con, ciks=None: tables.load(con, "earnings_report_history", [
        {"cik": "789019", "period_end": date(2026, 9, 30), "report_date": date(2026, 10, 28), "source": "s"}]))
    con = base.scratch_con()
    base.rows_table(con, "rows", av_estimates.SCHEMA, [
        {**dict.fromkeys(c for c, _ in av_estimates.SCHEMA), "ticker": "MSFT", "as_of": ON, "period_end": ends,
         "horizon": "fiscal quarter", "eps_estimate_average": 3.5, "fetched_at": 2.0, "run_id": "a"}
        for ends in (date(2020, 12, 31), date(2026, 12, 31))])
    base.write_parquet(con, "SELECT * FROM rows", common.parquet_dir(av_estimates.FOLDER) / f"day={ON}" / "part-0.parquet")
    con.close()
    check = fx.run(estimates.NAME, "2026-12-28")
    assert "1 of them Alpha Vantage's (4 read from Yahoo since 2026-12-28)" in check["note"], check["note"]
    assert fx.q("SELECT ticker, eps_est_avg, source FROM estimate_latest WHERE period = '0q' ORDER BY ticker") == [
        ("HEI", 1.5, estimates.NAME), ("MSFT", 3.5, av_estimates.FOLDER), ("ORCL", 1.5, estimates.NAME),
        ("TM", 1.5, estimates.NAME)]


@pytest.mark.parametrize("build, staging, table, periods, columns", [
    (tables._estimates, estimates.STAGING, "estimate_latest", ("0q", "+1q"), {}),
    (tables._recommendations, recommendation.STAGING, "recommendation_trend", (date(2026, 12, 1), date(2026, 11, 1)),
     {**dict.fromkeys(recommendation.COUNTS.values(), 1), "valid": True})])
def test_a_ticker_with_a_new_sec_number_has_one_row_a_period_3117(monkeypatch, build, staging, table, periods, columns):
    """BIP moved from 1406234 to 2155396: the new number's answer is served, whichever was asked last and under
    whichever of the company's tickers, and the old one's only for the period the new number has none for."""
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    con = duckdb.connect()
    _tables(con)
    con.execute("INSERT INTO fundamental_company (ticker, cik) VALUES ('BIP', '2155396'), ('BIP-A', '2155396')")
    now, later = periods
    for cik, ticker, period, day in (
            ("1406234", "BIP", now, date(2026, 12, 21)), ("1406234", "BIP", later, date(2026, 11, 16)),
            ("1406235", "BIP-A", now, date(2026, 12, 21)), ("2155396", "BIP", now, date(2026, 12, 20))):
        row = {"cik": cik, "ticker": ticker, "period": period, "source_as_of": day, "fetched_at": 1.0, "run_id": "r",
               **columns}
        con.execute(f"INSERT INTO {staging} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    assert build(con) == 2
    assert set(con.execute(f"SELECT ticker, cik, period FROM {table}").fetchall()) == {
        ("BIP", "2155396", now), ("BIP", "1406234", later)}


def test_yahoo_estimates_outside_their_own_range_are_not_served_2160(monkeypatch):
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    con = duckdb.connect()
    _tables(con)
    for cik, ticker, avg, low, high, payload in (
            ("1", "DHT", 3.42552, 1.04, 1.45, '{"dht": true}'),
            ("2", "OPRX", 0.336, 0.27, 0.22, '{"oprx": true}'),
            ("3", "SANE", 1.0, 0.9, 1.1, '{"sane": true}')):
        con.execute("INSERT INTO fundamental_company (ticker, cik) VALUES (?, ?)", [ticker, cik])
        con.execute(f"INSERT INTO {estimates.STAGING} (cik, ticker, period, eps_est_avg, eps_est_low, eps_est_high, "
                    "payload, source_as_of, fetched_at, run_id) VALUES (?, ?, '0q', ?, ?, ?, ?, "
                    "DATE '2026-12-01', 1.0, 'r')", [cik, ticker, avg, low, high, payload])
    tables._estimates(con)
    assert con.execute("SELECT ticker, eps_est_avg, eps_est_low, eps_est_high, payload "
                       "FROM estimate_latest ORDER BY ticker").fetchall() == [
        ("DHT", None, None, None, '{"dht": true}'),
        ("OPRX", None, None, None, '{"oprx": true}'),
        ("SANE", 1.0, 0.9, 1.1, '{"sane": true}')]


def test_failures_in_a_row_stop_the_run(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    answers["HEI"] = answers["MSFT"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-26")
    assert check["result"] == "failed" and asked == ["HEI", "MSFT"]
    answers.clear()
    answers["MSFT"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-27")
    assert check["result"] == "changed" and "1 failed" in check["note"]
    assert fx.q("SELECT DISTINCT ticker FROM estimate_latest ORDER BY 1") == [("HEI",), ("ORCL",), ("TM",)]


def test_the_companies_a_stopped_run_left_are_asked_the_next_day(yf, monkeypatch):
    """#2636: 12 Dec 2026 stopped with 1,296 companies not asked, and they waited a whole week."""
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 1)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 26, 15, 0, tzinfo=timezone.utc))
    answers["MSFT"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-26")
    assert "2 not asked" in check["note"] and asked == ["HEI", "MSFT"]
    assert due.is_due(estimates.DATASET)[0] is False              # not again on the day of the stop
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 27, 15, 0, tzinfo=timezone.utc))
    assert due.is_due(estimates.DATASET)[0] is True
    answers.clear()
    fx.run(estimates.NAME, "2026-10-27")
    assert asked[2:] == ["ORCL", "TM", "MSFT"]                    # the rest only, HEI is read; what failed goes last


@pytest.mark.parametrize("day, left, due_on", [
    ("2026-10-26", False, "2026-10-29"),                          # Monday: Thursday
    ("2026-10-29", False, "2026-11-01"),                          # Thursday: Sunday, which is no trading day
    ("2026-11-01", False, "2026-11-02"),                          # Sunday: Monday
    ("2026-10-29", True, "2026-10-30"),
    ("2026-10-30", True, "2026-10-31")])                          # what Friday left goes on Saturday
def test_the_next_run_is_the_next_round_day_or_the_day_after_a_stop(yf, day, left, due_on):
    """avo, 28 Dec 2026: Yahoo as often as Alpha Vantage. The default next day is the next session, which would put
    Sunday's round off to Monday."""
    _, answers = yf
    if left:
        answers["MSFT"] = RuntimeError("429 Too Many Requests")
    assert fx.run(estimates.NAME, day)["next_check_due"] == due_on


def test_empty_answers_at_the_end_of_a_round_are_asked_the_next_day(yf, monkeypatch):
    """None of them counts as read (#2642), so the round is not finished although nothing failed."""
    _, answers = yf
    monkeypatch.setattr(estimates, "EMPTY_RUN", 2)
    answers.update(ORCL={}, TM={})
    assert fx.run(estimates.NAME, "2026-10-26")["next_check_due"] == "2026-10-27"


def test_a_staged_round_and_its_build_wait_for_the_next_round_day(yf, monkeypatch):
    """Live, the fetch pass stages and the night build writes the newest check row."""
    def on(day):
        monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, day, 15, 0, tzinfo=timezone.utc))
    on(26)
    fx.run(estimates.NAME, "2026-10-26", no_duckdb=True)
    on(27)
    built = fx.run(estimates.NAME, "2026-10-27", build_only=True)
    assert built["result"] == "changed" and built["next_check_due"] == "2026-10-29"
    for day, is_due in ((27, False), (28, False), (29, True)):
        on(day)
        assert due.is_due(estimates.DATASET, "parquet")[0] is is_due, day


def test_yahoo_and_alpha_vantage_keep_the_same_rounds():
    days = [date(2026, 12, 28) + timedelta(days=n) for n in range(14)]
    assert sorted({av_estimates.newest_round(d) for d in days}) == [
        date(2026, 12, 28), date(2026, 12, 31), date(2027, 1, 3), date(2027, 1, 4), date(2027, 1, 7), date(2027, 1, 10)]


def test_the_night_build_does_not_put_off_the_next_fetch(monkeypatch):
    """#2636: live, the fetch pass stages and the night build writes its own check row; under the weekly cadence that
    row started the week again (13 Dec 2026)."""
    ops.record_check(estimates.NAME, "skipped", source_as_of="2026-10-27", next_check_due="2026-10-28",
                     checked_on="2026-10-27", note=base.NO_DUCKDB_NOTE)
    ops.record_check(estimates.NAME, "changed", source_as_of="2026-10-27", next_check_due="2026-10-29",
                     checked_on="2026-10-28")
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 28, 15, 0, tzinfo=timezone.utc))
    assert due.is_due(estimates.DATASET, "parquet")[0] is True


def test_a_days_few_leftovers_that_all_fail_do_not_fail_the_run(yf):
    asked, answers = yf
    answers["MSFT"] = RuntimeError("Too Many Requests. Rate limited. Try after a while.")
    fx.run(estimates.NAME, "2026-10-26")
    check = fx.run(estimates.NAME, "2026-10-27")                  # only MSFT is due
    assert asked[4:] == ["MSFT"]
    assert check["result"] != "failed" and "1 failed" in check["note"]
    assert check["source_as_of"] == "2026-10-26"                  # no answer: the card's age does not start again


@pytest.mark.parametrize("answer", [RuntimeError("429 Too Many Requests"), {}])
def test_leftovers_that_fail_again_wait_a_day_and_never_open_the_next_round_3270(yf, monkeypatch, answer):
    """A failed run is due again every hour, and companies without any answer stood first in every new round."""
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    monkeypatch.setattr(estimates, "EMPTY_RUN", 2)
    answers.update(HEI=answer, MSFT=answer)
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "failed"      # the first two, and nothing read yet
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "changed" and asked[2:] == ["ORCL", "TM", "HEI", "MSFT"]
    check = fx.run(estimates.NAME, "2026-10-27")                  # HEI and MSFT alone
    assert check["result"] != "failed" and check["next_check_due"] == "2026-10-28", check["note"]
    del asked[:]
    fx.run(estimates.NAME, "2026-10-29")
    assert asked == ["ORCL", "TM", "HEI", "MSFT"]


def test_a_new_company_is_asked_before_the_ones_that_keep_failing_3270(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 1)
    answers["HEI"] = RuntimeError("429 Too Many Requests")
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "failed"      # nothing read in this round yet
    fx.run(estimates.NAME, "2026-10-26")
    fx.spine([*fx.COMPANIES, {**fx.COMPANIES[0], "ticker": "ZNEW", "cik": "1999999", "gvkey": "099999", "name": "NEW CO"}])
    fx.run(estimates.NAME, "2026-10-27")
    assert asked == ["HEI", "MSFT", "ORCL", "TM", "HEI", "ZNEW", "HEI"]


def test_a_dead_source_on_the_rounds_second_day_is_a_failed_run_3270(yf, monkeypatch):
    _, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 1)
    monkeypatch.setattr(estimates, "EMPTY_RUN", 1)
    answers.update(dict.fromkeys(("MSFT", "ORCL", "TM"), RuntimeError("429 Too Many Requests")))
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "changed"     # HEI is read
    assert fx.run(estimates.NAME, "2026-10-27")["result"] == "failed"      # one asked, two more waiting


def test_a_dead_source_after_a_stop_of_the_same_day_is_a_failed_run_3270(yf, monkeypatch):
    _, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 1)
    answers.update(dict.fromkeys(("MSFT", "ORCL", "TM"), RuntimeError("429 Too Many Requests")))
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "changed"
    assert fx.run(estimates.NAME, "2026-10-26")["result"] == "failed"      # HEI's answer of this morning is no sign of life


@pytest.mark.parametrize("parquet", ["none", "older than its answers"])
def test_a_killed_runs_answers_reach_the_next_days_build_3270(yf, parquet):
    """Within a round the next day does not ask for them again, so without Parquet nothing served them."""
    asked, answers = yf
    answers["MSFT"] = RuntimeError("429 Too Many Requests")
    fx.run(estimates.NAME, "2026-10-28")                          # Wednesday, the last day of its round
    day = common.parquet_dir(estimates.NAME) / "date=2026-10-28" / "part-0.parquet"
    day.unlink() if parquet == "none" else os.utime(day, (1, 1))  # as after a kill before the Parquet step
    answers.clear()
    fx.run(estimates.NAME, "2026-10-29")
    assert len(asked) == 8 and day.stat().st_mtime > 1
    assert fx.q("SELECT count(DISTINCT ticker) FROM estimate_latest") == [(4,)]


def test_a_build_after_a_pause_keeps_the_fetchs_next_day_3270(yf, monkeypatch):
    """The pause writes a check row without a next day; Saturday's build then put Sunday's round off to Monday."""
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 29, 15, 0, tzinfo=timezone.utc))
    fx.run(estimates.NAME, "2026-10-29", no_duckdb=True)
    ops.record_check(estimates.NAME, "skipped", source_as_of=None, next_check_due=None, checked_on="2026-10-30",
                     note="paused by avo")
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc))
    check = fx.run(estimates.NAME, "2026-10-31", build_only=True)
    assert check["next_check_due"] == "2026-11-01"
    assert "(4 read from Yahoo since 2026-10-29)" in check["note"]


def test_a_run_of_empty_answers_fails_and_none_counts_as_read_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "EMPTY_RUN", 4)
    nothing = {"earnings_estimate": {"avg": dict.fromkeys(estimates.PERIODS, float("nan"))}}
    answers.update(HEI={}, MSFT=nothing, ORCL={}, TM={})
    check = fx.run(estimates.NAME, "2026-10-26")
    assert check["result"] == "failed" and "4 empty answers in a row" in check["note"]
    answers["MSFT"] = _blocks()
    check = fx.run(estimates.NAME, "2026-10-27")
    assert asked[4:] == ["HEI", "MSFT", "ORCL", "TM"]             # the empty ones were due again
    assert check["result"] == "changed", check["note"]            # one answer with values: the rest have no estimate
    fx.run(estimates.NAME, "2026-10-28")
    assert len(asked) == 8


def test_empty_answers_that_start_midway_stop_the_run_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "EMPTY_RUN", 2)
    answers.update(MSFT={}, ORCL={})
    check = fx.run(estimates.NAME, "2026-10-26")
    assert asked == ["HEI", "MSFT", "ORCL"]
    assert check["result"] == "changed"
    assert "2 empty answers in a row, none counts as read; 1 not asked" in check["note"]
    assert "failures in a row" not in check["note"]
    answers.clear()
    fx.run(estimates.NAME, "2026-10-27")
    assert asked[3:] == ["TM", "MSFT", "ORCL"]                    # the two that did not count go last


def test_an_empty_answer_before_a_dead_source_does_not_count_as_read_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    answers.update(MSFT={}, ORCL=RuntimeError("429 Too Many Requests"), TM=RuntimeError("429 Too Many Requests"))
    fx.run(estimates.NAME, "2026-10-26")
    answers.clear()
    fx.run(estimates.NAME, "2026-10-27")
    assert asked[4:] == ["MSFT", "ORCL", "TM"]


def test_an_empty_answer_between_failures_does_not_start_the_count_again_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    answers.update(MSFT=RuntimeError("429 Too Many Requests"), ORCL={}, TM=RuntimeError("429 Too Many Requests"))
    fx.run(estimates.NAME, "2026-10-26")
    answers.clear()
    fx.run(estimates.NAME, "2026-10-27")
    assert sorted(asked[4:]) == ["MSFT", "ORCL", "TM"]


def test_no_estimate_request_waits_on_a_pacer(yf, monkeypatch):
    """avo, 23 Nov 2026 (#1473): no rate limit of ours on Yahoo."""
    asked = []
    monkeypatch.setattr(base, "run_pacer", lambda ctx, provider: asked.append(provider))
    fx.run(estimates.NAME, "2026-10-26")
    assert asked == []


@pytest.fixture
def clean_spend(monkeypatch):
    """This test measures only its own run's spend counts.

    ``core/providers/spend.py``'s buffer is a module global shared by every test in the xdist worker, so counts an
    earlier test left pending would make ``pending()`` non-empty on their own and the assertion would depend on
    the order the shard happened to run -- #1267's shape exactly, and what mutation round 2 of #1277 surfaced.
    """
    monkeypatch.setattr(spend, "_pending", {})
    monkeypatch.setattr(spend, "_since", {})
    monkeypatch.setattr(spend, "_ledger", None)
    monkeypatch.setattr(spend, "_dropped", {})


def test_the_provider_module_does_not_count_the_run_a_second_time(yf, clean_spend):
    """#1277, the same shape as ``yfinance/fx``: the dataset's own ``ctx.count`` and the provider module's spend
    count both reached the one ``provider_calls_daily`` row. Forced flush, because the provider's half is
    buffered until ``spend.FLUSH_EVERY``."""
    fx.run(estimates.NAME, "2026-10-26")
    assert "yfinance" not in spend.pending()
    spend.flush()
    assert ops.calls_today("yfinance") == 4                        # four companies, four counts, not eight


def _failed_open() -> list[str]:
    return sorted(i["key"] for i in ops.open_issues(estimates.NAME, limit=20)[1] if i["kind"] == "fetch_failed")


def test_a_failed_ticker_answered_by_the_next_run_closes_its_row(yf):
    """#1423 G-13: a failed ticker is due again at once, but ``ctx.issue`` only added rows, so its row stayed open
    after the next run read it (5 open on 6 Dec 2026). A run that asks it and gets an answer closes it; a ticker
    that fails again keeps its rows."""
    asked, answers = yf
    answers["MSFT"] = answers["ORCL"] = RuntimeError("429 Too Many Requests")
    fx.run(estimates.NAME, "2026-10-26")
    assert _failed_open() == ["MSFT", "ORCL"]
    answers.clear()
    answers["ORCL"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-27")
    assert check["result"] == "changed", check["note"]
    assert sorted(asked[4:]) == ["MSFT", "ORCL"]                   # only the two failed tickers were due
    assert _failed_open() == ["ORCL", "ORCL"]


def test_an_empty_answer_that_does_not_count_leaves_the_failure_open_2642(yf, monkeypatch):
    _, answers = yf
    answers["HEI"] = answers["MSFT"] = RuntimeError("429 Too Many Requests")
    fx.run(estimates.NAME, "2026-10-26")
    assert _failed_open() == ["HEI", "MSFT"]
    monkeypatch.setattr(estimates, "EMPTY_RUN", 1)
    answers.clear()
    answers["MSFT"] = {}
    fx.run(estimates.NAME, "2026-10-27")
    assert set(_failed_open()) == {"MSFT"}
