"""The ``EARNINGS_ESTIMATES`` lane of the transcripts run (#2778): three rounds a week over every company, for R1."""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import date, timedelta

import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import av_earnings, av_estimates, common, transcripts

from . import fund_fixture as fx
from .test_fund_transcripts_1214 import KEY, MEASURED, _asked, av  # noqa: F401 - av is a fixture

#: IBM's answer of 24 Dec 2026 (Alpha Vantage's own demo), one row and fewer fields: a missing count is null.
ANSWER = json.dumps({"symbol": "MSFT", "estimates": [
    {"date": "2027-12-31", "horizon": "fiscal year", "eps_estimate_average": "13.2588",
     "eps_estimate_average_30_days_ago": "13.2386", "eps_estimate_revision_up_trailing_30_days": "17.0000",
     "eps_estimate_revision_down_trailing_30_days": None}]}, indent=4)
E = av_estimates.FUNCTION
BEFORE = date(2026, 10, 28)                                        # before the first round
MONDAY = date(2026, 12, 28)                                        # the first round


COMPANIES = av_estimates.companies                                 # the ``av`` fixture replaces it


def _list(monkeypatch, *names: str) -> None:
    monkeypatch.setattr(av_estimates, "companies", lambda *a: list(names))


def _meta(ticker: str) -> dict:
    return base.read_raw_json(common.meta_path(common.raw_dir(av_estimates.FOLDER) / ticker / "2026-10-28.json.gz"))


def test_estimates_go_before_the_calls(av, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add(f"function={E}", ANSWER)
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM", "GONEQ")
    fx.run(transcripts.NAME, "2026-10-28")
    F = transcripts.FUNCTION
    assert _asked(av) == [(E, "TM", None), (E, "GONEQ", None), (F, "MSFT", "2025Q1"), (F, "HEI", "2024Q4"),
                          (F, "MSFT", "2024Q2"), (F, "HEI", "2024Q2")], _asked(av)   # the watch lists' too
    av.requests.clear()
    fx.run(transcripts.NAME, "2026-10-29")
    assert av.requests == []                                       # one answer is enough before the first round


def test_the_answer_is_kept_whole_and_an_empty_one_too_but_never_a_refusal(av, monkeypatch):  # noqa: F811
    def answer(request):
        t = request.url.params.get("symbol")
        body = {"TM": ANSWER, "NONE": "{}", "BAD": '{"Error Message": "Invalid API call"}',
                "SLOW": '{"Note": "Please spread out your requests."}'}.get(t, MEASURED)
        return 200, body.encode(), {}
    av.add("av.test/query", answer)
    _list(monkeypatch, "TM", "NONE", "BAD", "SLOW")
    check = fx.run(transcripts.NAME, "2026-10-28")
    folder = common.raw_dir(av_estimates.FOLDER)
    assert base.read_raw(folder / "TM" / "2026-10-28.json.gz") == ANSWER.encode()
    meta = _meta("TM")
    assert meta["rows"] == 1 and meta["sha256"] == hashlib.sha256(ANSWER.encode()).hexdigest() and meta["fetched_at"]
    assert _meta("NONE")["rows"] == 0
    assert not [*(folder / "BAD").glob("*.json.gz"), *(folder / "SLOW").glob("*.json.gz")]
    assert "1 answered, 1 empty, 1 unknown, 1 refused, 0 left" in check["note"], check["note"]
    assert av_estimates.waiting(BEFORE) == []
    day_ago = time.time() - 24.1 * 3600
    os.utime(folder / "SLOW" / "refused", (day_ago, day_ago))
    os.utime(folder / "BAD" / "unknown", (day_ago, day_ago))
    assert av_estimates.waiting(BEFORE) == ["SLOW"]                      # a refusal is asked again a day later
    assert KEY.encode() not in b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


@pytest.mark.parametrize("body, calls", [
    (b'{"Information": "premium endpoint"}', av_estimates.REFUSED_IN_A_ROW),
    (b'{"Error Message": "Invalid API call"}', 12)])
def test_an_endpoint_that_answers_nothing_does_not_eat_the_list(av, monkeypatch, body, calls):  # noqa: F811
    monkeypatch.setattr(av_estimates, "NO_ANSWER_IN_A_ROW", 12)    # under the test key's 25 a day
    def answer(request):
        return 200, (body if request.url.params.get("function") == E else MEASURED.encode()), {}
    av.add("av.test/query", answer)
    _list(monkeypatch, *(f"T{n}" for n in range(calls + 5)))
    for _ in range(2):                                             # the rotation starts a run every two minutes
        fx.run(transcripts.NAME, "2026-10-28")
    assert sum(f == E for f, _, _ in _asked(av)) == calls


def test_a_run_for_a_named_ticker_asks_no_estimate(av, monkeypatch):  # noqa: F811
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM")
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    assert av.requests and E not in {f for f, _, _ in _asked(av)}


def test_the_watch_lists_are_asked_first_then_the_rest_of_the_universe(av, monkeypatch):  # noqa: F811
    monkeypatch.setattr(av_estimates, "companies", COMPANIES)
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"TM", "HEI-A"})
    assert av_estimates.waiting(BEFORE) == ["HEI-A", "TM", "MSFT", "ORCL"]


# ── Rounds: Monday, Thursday and Sunday in New York (avo, 26 Dec 2026) ─────────────────────────────────────────────

def _answer(ticker: str, day: date, body: str = ANSWER) -> None:
    raw = common.raw_dir(av_estimates.FOLDER) / ticker / f"{day}.json.gz"
    base.write_raw_json(common.meta_path(raw), {"ticker": ticker, "as_of": day.isoformat(), "fetched_at": 1.0,
                                               "run_id": "r", "rows": len(json.loads(body).get("estimates", []))})
    base.write_raw(raw, body.encode())


def test_every_round_asks_every_company_once(av, monkeypatch):  # noqa: F811
    _list(monkeypatch, "TM", "MSFT")
    due = []
    for n in range(-3, 8):                                         # Friday 25 December to Monday 4 January
        day = MONDAY + timedelta(days=n)
        todo = av_estimates.waiting(day)
        due += [(day.strftime("%a"), len(todo))] if todo else []
        for t in todo:
            _answer(t, day)
    assert due == [("Fri", 2), ("Mon", 2), ("Thu", 2), ("Sun", 2), ("Mon", 2)], due


def test_what_a_round_day_leaves_goes_on_the_day_after(av, monkeypatch):  # noqa: F811
    _list(monkeypatch, "TM", "MSFT")
    _answer("TM", MONDAY)
    _answer("MSFT", MONDAY - timedelta(days=1))
    assert av_estimates.waiting(MONDAY + timedelta(days=1)) == ["MSFT"]


def test_a_company_with_an_empty_answer_waits_a_month(av, monkeypatch):  # noqa: F811
    _list(monkeypatch, "NONE")
    _answer("NONE", date(2026, 12, 25), "{}")
    assert [d for n in range(35) if av_estimates.waiting(d := MONDAY + timedelta(days=n))][0] == date(2027, 1, 24)


def test_a_company_that_reports_within_a_week_is_asked_first(av, monkeypatch):  # noqa: F811
    from revenuechaser.rcdata import read
    monkeypatch.setattr(av_estimates, "companies", COMPANIES)
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"TM", "HEI-A"})
    monkeypatch.setattr(read, "earnings_events", lambda start, end, **kw: [
        {"cik": "789019", "report_date": MONDAY + timedelta(days=7)}] if end - start == timedelta(days=7) else [])
    assert av_estimates.waiting(MONDAY) == ["MSFT", "HEI-A", "TM", "ORCL"]


def test_every_ask_day_has_its_own_table_with_the_day_in_every_row(av, monkeypatch):  # noqa: F811
    import duckdb
    av.add(f"function={E}", ANSWER)
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM", "MSFT")
    _answer("TM", date(2026, 12, 25))                              # asked before the table existed
    fx.run(transcripts.NAME, MONDAY.isoformat())
    con = duckdb.connect(":memory:")
    try:
        rows = con.execute("SELECT ticker, as_of, period_end, horizon, eps_estimate_average, "
                           "eps_estimate_revision_down_trailing_30_days FROM read_parquet(?) ORDER BY as_of, ticker",
                           [str(common.parquet_dir(av_estimates.FOLDER) / "day=*" / "part-0.parquet")]).fetchall()
    finally:
        con.close()
    row = (date(2027, 12, 31), "fiscal year", 13.2588, None)
    assert rows == [("TM", date(2026, 12, 25), *row), ("MSFT", MONDAY, *row), ("TM", MONDAY, *row)], rows


def test_an_unreadable_answer_stops_neither_the_transcripts_nor_the_other_rows(av, monkeypatch):  # noqa: F811
    av.add(f"function={E}", ANSWER)
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM", "MSFT")
    _answer("MSFT", MONDAY)
    (common.raw_dir(av_estimates.FOLDER) / "MSFT" / f"{MONDAY}.json.gz").write_bytes(b"not gzip")
    fx.run(transcripts.NAME, MONDAY.isoformat())
    assert transcripts.held("MSFT", "2025Q1")
    assert _tickers(MONDAY) == ["TM"]


def test_a_day_whose_run_was_killed_is_typed_by_the_next_run(av, monkeypatch):  # noqa: F811
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM")
    _answer("TM", MONDAY)
    folder = common.raw_dir(av_estimates.FOLDER)
    common.parquet_dir(av_estimates.FOLDER).mkdir(parents=True)
    (folder / "untyped").write_text(str(MONDAY))                   # written before the first call of the run
    fx.run(transcripts.NAME, (MONDAY + timedelta(days=1)).isoformat())
    assert _tickers(MONDAY) == ["TM"] and not (folder / "untyped").exists()


def test_a_failed_table_keeps_its_day_for_the_next_run_and_the_transcripts_go_on(av, monkeypatch):  # noqa: F811
    def full(*a, **kw):
        raise OSError("no space left on device")
    monkeypatch.setattr(av_estimates, "to_parquet", full)
    av.add(f"function={E}", ANSWER)
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM")
    fx.run(transcripts.NAME, MONDAY.isoformat())
    assert transcripts.held("MSFT", "2025Q1")
    assert (common.raw_dir(av_estimates.FOLDER) / "untyped").read_text() == str(MONDAY)


def _tickers(day: date) -> list[str]:
    import duckdb
    con = duckdb.connect(":memory:")
    try:
        return [t for t, in con.execute("SELECT DISTINCT ticker FROM read_parquet(?) ORDER BY ticker", [
            str(common.parquet_dir(av_estimates.FOLDER) / f"day={day}" / "part-0.parquet")]).fetchall()]
    finally:
        con.close()
