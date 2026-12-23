"""#2618: the newest earnings call is the last reported quarter's, not the one fetched last."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import duckdb
import pytest

from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build.fundamentals import tables
from revenuechaser.rcdata.build.sec_reads import questions, reads


@pytest.fixture
def con(monkeypatch):
    con = duckdb.connect()
    for table, schema in (("earnings_transcript", tables.EARNINGS_TRANSCRIPT),
                          ("fiscal_calendar", tables.FISCAL_CALENDAR), (reads.TABLE, reads.SCHEMA)):
        con.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in schema)})")
    monkeypatch.setattr(serving, "read_live", lambda kind, query: query(con))
    yield con
    con.close()


def call(con, ticker: str, quarter: str, fetched: date) -> None:
    for seq in (0, 1):
        con.execute("INSERT INTO earnings_transcript (ticker, quarter, seq, content, source, source_as_of) "
                    "VALUES (?, ?, ?, 'words', 's', ?)", [ticker, quarter, seq, fetched])


def calendar(con, ticker: str, label: str) -> None:
    con.execute("INSERT INTO fiscal_calendar (ticker, latest_label, source) VALUES (?, ?, 's')", [ticker, label])


def newest(*tickers: str) -> dict[str, str]:
    rows = read.earnings_transcript(tickers)
    assert len(rows) == 2 * len(tickers)                                       # one call each, whole
    return {r["ticker"]: r["quarter"] for r in rows}


def test_a_backfilled_old_call_is_not_the_newest(con):
    call(con, "AAPL", "2026Q4", date(2026, 12, 8))
    call(con, "AAPL", "2019Q3", date(2026, 12, 21))                             # fetched last, held in 2019
    calendar(con, "AAPL", "2026Q4")
    call(con, "CPB", "2027Q1", date(2026, 12, 20))
    call(con, "CPB", "2026Q3", date(2026, 12, 21))                              # no calendar row: the highest label
    assert newest("AAPL", "CPB") == {"AAPL": "2026Q4", "CPB": "2027Q1"}


def test_the_calendars_quarter_goes_before_a_higher_label_when_it_is_stored(con):
    for quarter in ("2027Q1", "2026Q3"):
        call(con, "MOVED", quarter, date(2026, 12, 20))
        call(con, "WAITS", quarter, date(2026, 12, 20))
    calendar(con, "MOVED", "2026Q3")                                            # its fiscal year changed
    calendar(con, "WAITS", "2027Q2")                                            # reported, the call not stored yet
    assert newest("MOVED", "WAITS") == {"MOVED": "2026Q3", "WAITS": "2027Q1"}


def answer(con, accession: str, filed: date | None, asked: float, cik: str = "42", prompt: str = "v") -> None:
    con.execute("INSERT INTO read_answer (question, prompt_version, cik, accession, filing_date, status, answer, "
                "fetched_at) VALUES ('test.call', ?, ?, ?, ?, 'ok', '{}', ?)", [prompt, cik, accession, filed, asked])


def test_the_answer_of_the_newest_quarter_wins_over_an_old_call_read_later(con, monkeypatch):
    monkeypatch.setitem(questions.QUESTIONS, "test.call", SimpleNamespace(prompt_version="v"))
    answer(con, "ACME:2026Q4", None, 1.0, prompt="older")                        # AVGO, 23 Dec: not re-read yet
    answer(con, "ACME:2019Q3", None, 2.0)
    answer(con, "ACME:2026Q3+0001-26-9", date(2026, 9, 4), 3.0)                 # paired, so it has a filing day
    answer(con, "0001-25-1", date(2025, 2, 1), 2.0, cik="43")                   # an SEC filing: by its filing day
    answer(con, "0001-26-1", date(2026, 2, 1), 1.0, cik="43")
    got = {r["cik"]: r["accession"] for r in read.sec_reads(["42", "43"], "test.call")}
    assert got == {"42": "ACME:2026Q4", "43": "0001-26-1"}
