"""RC-public #3290: how far two providers of the same kind of data agree, from their stored bytes, in counts only."""
from __future__ import annotations

from datetime import date, timedelta

import duckdb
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
    parquet(f"alphavantage/earnings_estimates/day={TODAY}/part-0.parquet",
            "ticker TEXT, period_end DATE, horizon TEXT, eps_estimate_average DOUBLE",
            [["ZQA", QUARTER, "fiscal quarter", 1.21], ["ZQA", QUARTER, "fiscal year", 9.0], ["ZQB", QUARTER, "fiscal quarter", 0.50],
             ["ZQC", QUARTER, "fiscal quarter", 2.00], ["ZQE", QUARTER, "fiscal quarter", None]])
    cik, columns = ciks(), "cik TEXT, period TEXT, eps_trend_current DOUBLE, payload TEXT, source_as_of DATE, fetched_at DOUBLE"

    def row(letter, value, ends=QUARTER, day=TODAY):
        return [cik[letter], "0q", value, f'{{"period_end": {{"endDate": "{ends}"}}}}', day, 1.0]
    old = TODAY - timedelta(days=7)
    parquet(f"yfinance/estimates/date={old}/part-0.parquet", columns, [row("A", 7.0, day=old)])     # an older answer
    parquet(f"yfinance/estimates/date={TODAY}/part-0.parquet", columns, [
        row("A", 1.20), row("B", 0.58, QUARTER - timedelta(days=2)),            # one cent off, float noise and all; eight cents off
        row("C", 2.00, QUARTER - timedelta(days=91)), row("D", 1.0)])           # another quarter; only at Yahoo


def test_estimates_are_compared_for_the_same_quarter_and_within_a_cent():
    estimates()
    found = checks._read(KIND["eps_estimates"])
    assert found == {"Alpha Vantage": {"has": 3, "of": 5}, "Yahoo": {"has": 4, "of": 5, "compared": 2, "same": 1}}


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


def test_an_index_member_only_one_source_names_is_not_the_same():
    served("spine", "index_slug TEXT, ticker TEXT, valid_to DATE, source TEXT", "index_membership", [
        ["sp500", "ZQA", None, "funds"], ["sp500", "ZQA", None, "wrds/idxcst_his"], ["sp500", "ZQB", None, "funds"],
        ["sp500", "ZQC", None, "wrds/idxcst_his"], ["sp500", "ZQD", TODAY, "wrds/idxcst_his"],      # left
        ["dow", "ZQA", None, "funds"]])                                                              # no second source
    assert checks._read(KIND["index_members"]) == {"Fund files": {"has": 2}, "Compustat": {"has": 2, "compared": 3, "same": 1}}


@pytest.mark.parametrize("same, word", [(95, "agree"), (94, "look"), (80, "look"), (79, "differ")])
def test_the_word_follows_the_share(same, word):
    assert checks.word(checks._share({"compared": 100, "same": same})) == word


def test_too_few_rows_are_no_result(monkeypatch):
    monkeypatch.setattr(checks, "LEAST", 30)
    assert checks.word(checks._share({"compared": 29, "same": 29})) == "not tested"
    with pytest.raises(checks.NoInput):
        checks.judged({"Yahoo": {"compared": 29, "same": 29}}, "2026-12-29")


def only(monkeypatch, key: str, read) -> None:
    monkeypatch.setattr(checks, "KINDS", tuple(k._replace(read=read if k.key == key else None) for k in checks.KINDS))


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
    assert checks.report()["kinds"][0]["key"] == "earnings_calendar"             # a result stands above "not tested"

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
    assert kind("earnings_calendar")["state"] == "differ"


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
