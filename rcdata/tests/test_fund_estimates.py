"""``yfinance/estimates`` (build plan PR 12): analyst estimates per Tier A company, each asked weekly, one request each
(``core/providers/yfinance.get_earnings_trend``, the yfinance library faked at its ``Ticker``, never Yahoo); the
newest snapshot served as ``estimate_latest`` and the old ``estimate_snapshots`` shape."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import spend
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base, due, ticker_history
from revenuechaser.rcdata.build.fundamentals import estimates, recommendation, tables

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
    monkeypatch.setattr(estimates, "ROUND_RUNS", 1)               # four companies: the share has its own test
    fx.spine()
    return asked, answers


def test_one_request_per_company_and_the_newest_snapshot_served(yf):
    asked, answers = yf
    answers["MSFT"] = _blocks(nan_avg=True)
    check = fx.run(estimates.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert asked == ["HEI", "MSFT", "ORCL", "TM"]                 # one per company: HEI, not HEI-A
    assert ops.calls_today("yfinance") == 4
    assert fx.q("SELECT period, eps_est_avg, eps_est_analysts, rev_est_avg, eps_rev_down_7d, source_as_of "
                "FROM estimate_latest WHERE ticker = 'MSFT' ORDER BY period") == [
        ("+1q", 1.6, 28.0, 9.5e10, 0.0, date(2026, 10, 28)), ("+1y", 7.2, 38.0, 4.2e11, 0.0, date(2026, 10, 28)),
        ("0q", None, 30.0, 9.1e10, 0.0, date(2026, 10, 28)),               # Yahoo's NaN is NULL, never 0
        ("0y", 6.5, 40.0, 3.9e11, 1.0, date(2026, 10, 28))]
    assert fx.q("SELECT cik FROM estimate_latest WHERE ticker = 'HEI' GROUP BY cik") == [("46619",)]
    assert fx.q("SELECT ticker, session_date, period, eps_est_avg, source FROM estimate_snapshots "
                "WHERE ticker = 'ORCL' AND period = '0q'") == [("ORCL", date(2026, 10, 28), "0q", 1.5, "yfinance")]
    assert "4 of 4 Tier A companies have estimates" in check["note"]


def test_the_day_each_period_ends_is_kept_with_the_answer(yf):
    """Earnings Radar R1's test (ES01) must show which quarter a ``0q`` row was: Yahoo says it, the library drops it."""
    asked, answers = yf
    ends = {"0q": "2027-01-31", "+1q": "2027-04-30", "0y": "2027-01-31", "+1y": "2028-01-31"}
    answers["MSFT"] = {**_blocks(), "trend": [{"period": p, "endDate": d} for p, d in ends.items()]}
    check = fx.run(estimates.NAME, "2026-10-28")
    assert len(asked) == 4                                        # no request of its own
    raw = base.read_raw_json(estimates.day_dir("2026-10-28") / "MSFT.json.gz")
    assert raw["blocks"]["period_end"] == {"endDate": ends}
    served = dict(fx.q("SELECT period, payload FROM estimate_latest WHERE ticker = 'MSFT'"))
    assert {p: json.loads(v)["period_end"]["endDate"] for p, v in served.items()} == ends
    assert "3 answers without a period end date" in check["note"]  # the other companies: their estimates are kept
    assert "period_end" not in json.loads(fx.q("SELECT payload FROM estimate_latest WHERE ticker = 'ORCL' "
                                               "AND period = '0q'")[0][0])


def test_asked_again_after_a_week_and_the_newer_snapshot_wins(yf):
    asked, answers = yf
    fx.run(estimates.NAME, "2026-10-28")
    fx.run(estimates.NAME, "2026-10-30")
    assert len(asked) == 4                                        # inside the week: nothing asked
    answers["MSFT"] = _blocks(eps_avg=1.55)
    fx.run(estimates.NAME, "2026-11-04")
    assert len(asked) == 8
    assert fx.q("SELECT eps_est_avg, source_as_of FROM estimate_latest WHERE ticker = 'MSFT' AND period = '0q'") == [
        (1.55, date(2026, 11, 4))]


def test_a_run_asks_its_share_the_longest_waiting_first_and_names_who_fell_out_3182(yf, monkeypatch):
    """28 Dec 2026: 3,864 companies fell due on one day and held the storage fetch for 33 minutes."""
    asked, _ = yf
    monkeypatch.setattr(estimates, "ROUND_RUNS", 2)
    first = fx.run(estimates.NAME, "2026-10-28")
    assert asked == ["HEI", "MSFT"] and "2 left for the next runs" in first["note"]
    assert ops.open_issues_of_kind(estimates.NAME, "names_waiting")[0]["detail"].startswith("2 names")
    fx.run(estimates.NAME, "2026-10-28")
    assert len(asked) == 2                                        # the day's share is asked: no second one
    fx.run(estimates.NAME, "2026-10-29")
    assert asked[2:] == ["ORCL", "TM"] and not ops.open_issues_of_kind(estimates.NAME, "names_waiting")
    late = fx.run(estimates.NAME, "2026-11-30")                   # a month without a run: every company fell out
    assert asked[4:] == ["HEI", "MSFT"] and "4 names waited over 14 days" in late["note"]


def test_a_company_that_changed_ticker_keeps_one_row_a_period(yf):
    """#1545: the provider is asked under the ticker of the day, so after a rename the staging holds the company's
    periods twice -- once under each symbol. ``estimate_latest`` is the company's newest estimates per period, so
    it holds one row a period, named by the ticker the universe holds today (the measured 28 duplicated
    company-periods of the audit of 21 Nov 2026)."""
    asked, answers = yf
    fx.spine([{**c, "ticker": "MSFTOLD"} if c["ticker"] == "MSFT" else c for c in fx.COMPANIES])
    fx.run(estimates.NAME, "2026-10-28")
    assert "MSFTOLD" in asked
    fx.spine()                                                    # the rename reaches the spine
    answers["MSFT"] = _blocks(eps_avg=1.55)
    fx.run(estimates.NAME, "2026-11-04")
    assert fx.q("SELECT ticker, period, eps_est_avg FROM estimate_latest WHERE cik = '789019' "
                "ORDER BY period") == [("MSFT", "+1q", 1.6), ("MSFT", "+1y", 7.2), ("MSFT", "0q", 1.55),
                                       ("MSFT", "0y", 6.5)]
    assert fx.q("SELECT count(*) FROM estimate_latest WHERE ticker = 'MSFTOLD'") == [(0,)]


@pytest.mark.parametrize("build, staging, table, periods, columns", [
    (tables._estimates, estimates.STAGING, "estimate_latest", ("0q", "+1q"), {}),
    (tables._recommendations, recommendation.STAGING, "recommendation_trend", (date(2026, 12, 1), date(2026, 11, 1)),
     {**dict.fromkeys(recommendation.COUNTS.values(), 1), "valid": True})])
def test_a_ticker_with_a_new_sec_number_has_one_row_a_period_3117(monkeypatch, build, staging, table, periods, columns):
    """BIP moved from 1406234 to 2155396: the new number's answer is served, whichever was asked last and under
    whichever of the company's tickers, and the old one's only for the period the new number has none for."""
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    con = duckdb.connect()
    tables.create(con, "fundamental_company")
    tables._ensure_staging(con)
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
    tables.create(con, "fundamental_company")
    tables._ensure_staging(con)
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
    check = fx.run(estimates.NAME, "2026-10-28")
    assert check["result"] == "failed" and asked == ["HEI", "MSFT"]
    answers.clear()
    answers["MSFT"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-29")
    assert check["result"] == "changed" and "1 failed" in check["note"]
    assert fx.q("SELECT DISTINCT ticker FROM estimate_latest ORDER BY 1") == [("HEI",), ("ORCL",), ("TM",)]


def test_the_companies_a_stopped_run_left_are_asked_the_next_day(yf, monkeypatch):
    """#2636: 12 Dec 2026 stopped with 1,296 companies not asked, and they waited for the next weekly run."""
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 1)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 28, 15, 0, tzinfo=timezone.utc))
    answers["MSFT"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-28")
    assert "2 not asked" in check["note"] and asked == ["HEI", "MSFT"]
    assert due.is_due(estimates.DATASET)[0] is False              # not again on the day of the stop
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 29, 15, 0, tzinfo=timezone.utc))
    assert due.is_due(estimates.DATASET)[0] is True
    answers.clear()
    fx.run(estimates.NAME, "2026-10-29")
    assert asked[2:] == ["MSFT", "ORCL", "TM"]                    # the rest only, HEI is a day old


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
    fx.run(estimates.NAME, "2026-10-28")
    check = fx.run(estimates.NAME, "2026-10-29")                  # only MSFT is due
    assert asked[4:] == ["MSFT"]
    assert check["result"] != "failed" and "1 failed" in check["note"]
    assert check["source_as_of"] == "2026-10-28"                  # no answer: the card's age does not start again


def test_a_run_of_empty_answers_fails_and_none_counts_as_read_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "EMPTY_RUN", 4)
    nothing = {"earnings_estimate": {"avg": dict.fromkeys(estimates.PERIODS, float("nan"))}}
    answers.update(HEI={}, MSFT=nothing, ORCL={}, TM={})
    check = fx.run(estimates.NAME, "2026-10-28")
    assert check["result"] == "failed" and "4 empty answers in a row" in check["note"]
    answers["MSFT"] = _blocks()
    check = fx.run(estimates.NAME, "2026-10-29")
    assert asked[4:] == ["HEI", "MSFT", "ORCL", "TM"]             # the empty ones were due again
    assert check["result"] == "changed", check["note"]            # one answer with values: the rest have no estimate
    fx.run(estimates.NAME, "2026-10-30")
    assert len(asked) == 8


def test_empty_answers_that_start_midway_stop_the_run_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "EMPTY_RUN", 2)
    answers.update(MSFT={}, ORCL={})
    check = fx.run(estimates.NAME, "2026-10-28")
    assert asked == ["HEI", "MSFT", "ORCL"]
    assert check["result"] == "changed"
    assert "2 empty answers in a row, none counts as read; 1 not asked" in check["note"]
    assert "failures in a row" not in check["note"]
    answers.clear()
    fx.run(estimates.NAME, "2026-10-29")
    assert asked[3:] == ["MSFT", "ORCL", "TM"]


def test_an_empty_answer_before_a_dead_source_does_not_count_as_read_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    answers.update(MSFT={}, ORCL=RuntimeError("429 Too Many Requests"), TM=RuntimeError("429 Too Many Requests"))
    fx.run(estimates.NAME, "2026-10-28")
    answers.clear()
    fx.run(estimates.NAME, "2026-10-29")
    assert asked[4:] == ["MSFT", "ORCL", "TM"]


def test_an_empty_answer_between_failures_does_not_start_the_count_again_2642(yf, monkeypatch):
    asked, answers = yf
    monkeypatch.setattr(estimates, "FAIL_STREAK", 2)
    answers.update(MSFT=RuntimeError("429 Too Many Requests"), ORCL={}, TM=RuntimeError("429 Too Many Requests"))
    fx.run(estimates.NAME, "2026-10-28")
    answers.clear()
    fx.run(estimates.NAME, "2026-10-29")
    assert sorted(asked[4:]) == ["MSFT", "ORCL", "TM"]


def test_no_estimate_request_waits_on_a_pacer(yf, monkeypatch):
    """avo, 23 Nov 2026 (#1473): no rate limit of ours on Yahoo."""
    asked = []
    monkeypatch.setattr(base, "run_pacer", lambda ctx, provider: asked.append(provider))
    fx.run(estimates.NAME, "2026-10-28")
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
    fx.run(estimates.NAME, "2026-10-28")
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
    fx.run(estimates.NAME, "2026-10-28")
    assert _failed_open() == ["MSFT", "ORCL"]
    answers.clear()
    answers["ORCL"] = RuntimeError("429 Too Many Requests")
    check = fx.run(estimates.NAME, "2026-10-29")
    assert check["result"] == "changed", check["note"]
    assert sorted(asked[4:]) == ["MSFT", "ORCL"]                   # only the two failed tickers were due
    assert _failed_open() == ["ORCL", "ORCL"]


def test_an_empty_answer_that_does_not_count_leaves_the_failure_open_2642(yf, monkeypatch):
    _, answers = yf
    answers["HEI"] = answers["MSFT"] = RuntimeError("429 Too Many Requests")
    fx.run(estimates.NAME, "2026-10-28")
    assert _failed_open() == ["HEI", "MSFT"]
    monkeypatch.setattr(estimates, "EMPTY_RUN", 1)
    answers.clear()
    answers["MSFT"] = {}
    fx.run(estimates.NAME, "2026-10-29")
    assert _failed_open() == ["MSFT"]
