"""#2556: a Compustat dividend on a split day is measured against the close on its own share basis
(``serving.CLOSE_CARRIED_SQL``), and one dividend Compustat dates on two days of one record date is one row, the later
(``wrds_history._div_copy``).

Bare DuckDB, the real rows measured on the Dell on 20 Dec 2026 (#2556 comments M1b, M2): JBIO 038987:01 (2.4 on
25 Apr 2025 before its 1-for-35, 84.0 on 29 Apr after it, record date 25 Apr on both, pay 29 and 28 Apr), CPIX
178097:01 (1.5 on 23 Jul and 3 Aug 2026, record 23 Jul, pay 31 Jul on both), PNNT 177216:01 (two dividends of one
amount a month apart, their own record dates)."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata.build.prices import serving as prices_serving, wrds_history

from . import test_prices_compustat_div_2543 as world     # module import: its tests are not collected twice here

WRDS, ALPACA = wrds_history.NAME, prices_serving.ALPACA_ACTIONS


# ── the close carried across a split (item 1) ──────────────────────────────────────────────────────────────────

def _carried(actions: list[tuple], splits: list[tuple]) -> dict[str, float]:
    con = duckdb.connect()
    con.execute("CREATE TABLE _act_close (source TEXT, security_id TEXT, action_id TEXT, action TEXT, ex_date DATE, "
                "amount DOUBLE, close_before DOUBLE, close_day DATE)")
    con.executemany("INSERT INTO _act_close VALUES (?, ?, ?, 'cash_dividend', ?, ?, ?, ?)", actions)
    con.execute("CREATE TABLE _splits (security_id TEXT, ex_date DATE, ratio DOUBLE)")
    con.executemany("INSERT INTO _splits VALUES (?, ?, ?)", splits)
    con.execute(prices_serving.CLOSE_CARRIED_SQL.format(t="_act_close", id="action_id",
                                                         splits="SELECT * FROM _splits"))
    return dict(con.execute("SELECT action_id, close_before FROM _act_close").fetchall())


JBIO_SPLIT = [("038987:01", date(2025, 4, 29), 1 / 35)]


def test_a_compustat_dividend_on_a_split_day_is_measured_on_the_new_basis():
    got = _carried([(WRDS, "038987:01", "a", date(2025, 4, 29), 84.0, 2.68, date(2025, 4, 28))], JBIO_SPLIT)
    assert got["a"] == pytest.approx(93.8, rel=1e-9)
    assert 84.0 < got["a"]


def test_a_split_after_the_ex_date_does_not_move_the_close():
    got = _carried([(WRDS, "038987:01", "a", date(2025, 4, 25), 2.4, 2.72, date(2025, 4, 24))], JBIO_SPLIT)
    assert got["a"] == 2.72


def test_an_alpaca_dividend_on_a_split_day_keeps_the_raw_close():
    # AVZO 039359:01: 13.9 ex 23 Nov 2026 beside its 1-for-2 that day (#2483's case; Alpaca's basis not measured).
    got = _carried([(ALPACA, "039359:01", "a", date(2026, 11, 23), 13.9, 15.47, date(2026, 11, 20))],
                   [("039359:01", date(2026, 11, 23), 0.5)])
    assert got["a"] == 15.47


# ── one dividend on two datadates (item 2) ─────────────────────────────────────────────────────────────────────

def _divid(gvkey: str, day: str, div: float, record: str, pay: str, special: bool = True) -> dict:
    return {"gvkey": gvkey, "iid": "01", "datadate": date.fromisoformat(day), "div": div,
            "divd": None if special else div, "divsp": div if special else None, "curcddv": "USD",
            "paydate": date.fromisoformat(pay), "recorddate": date.fromisoformat(record),
            "source_as_of": date(2026, 10, 27), "fetched_at": 1.0, "run_id": "r"}


def _cash_days(con) -> set[tuple[str, float, bool]]:
    rows = con.execute(f"SELECT ex_date, rate, special FROM ({wrds_history._ACTIONS}) "
                       "WHERE action_type = 'cash_dividend'").fetchall()
    return {(str(d), rate, special) for d, rate, special in rows}


def test_one_dividend_on_two_datadates_of_one_record_is_the_later_row():
    secd = [world._row("178097", "01", "2026-07-23", 6.985, 1.5, None, 1.5),
            world._row("178097", "01", "2026-08-03", 7.18, 1.5, None, 1.5)]
    divid = [_divid("178097", "2026-07-23", 1.5, "2026-07-23", "2026-07-31"),
             _divid("178097", "2026-08-03", 1.5, "2026-07-23", "2026-07-31")]
    assert _cash_days(world._world(secd, divid)) == {("2026-08-03", 1.5, True)}


def test_the_copy_before_a_split_is_matched_on_one_share_basis():
    secd = [{**world._row("038987", "01", "2025-04-25", 2.68, 2.4, None, 2.4), "ajexdi": 0.02857143},
            world._row("038987", "01", "2025-04-29", 10.14, 84.0, None, 84.0)]
    divid = [_divid("038987", "2025-04-25", 2.4, "2025-04-25", "2025-04-29"),
             _divid("038987", "2025-04-29", 84.0, "2025-04-25", "2025-04-28")]
    assert _cash_days(world._world(secd, divid)) == {("2025-04-29", 84.0, True)}


def test_two_dividends_of_their_own_record_dates_stay_two_rows():
    secd = [world._row("177216", "01", "2026-10-15", 8.0, 0.04, 0.04, None),
            world._row("177216", "01", "2026-10-28", 8.0, 0.04, 0.04, None)]
    divid = [_divid("177216", "2026-10-15", 0.04, "2026-10-15", "2026-10-31", special=False),
             _divid("177216", "2026-10-28", 0.04, "2026-10-28", "2026-11-14", special=False)]
    assert _cash_days(world._world(secd, divid)) == {("2026-10-15", 0.04, False), ("2026-10-28", 0.04, False)}


def test_without_sec_divid_rows_nothing_is_merged():
    secd = [world._row("178097", "01", "2026-07-23", 6.985, 1.5, None, 1.5),
            world._row("178097", "01", "2026-08-03", 7.18, 1.5, None, 1.5)]
    assert _cash_days(world._world(secd)) == {("2026-07-23", 1.5, True), ("2026-08-03", 1.5, True)}
