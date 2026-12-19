"""Compustat's day total is ``div``, not ``divd + divsp`` (#2543): a special-only day is one dividend, capital gains
are in the regular row, and ``sec_divid`` follows the same rule.

Bare DuckDB, the shape of the real rows of 19 Dec 2026 (CPIX, PNNT, ICVT, ADX)."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata.build.prices import wrds_history

SECD_COLS = ("gvkey", "iid", "datadate", "prccd", "curcdd", "exchg", "ajexdi", "trfd", "div", "divd", "divsp",
             "curcddv", "source_as_of", "fetched_at", "run_id")
DIVID_COLS = [c for c, _ in wrds_history.DIVID + wrds_history.PROVENANCE]


def _row(gvkey: str, iid: str, day: str, close: float, div, divd, divsp, trfd=1.0, exchg: int = 11) -> dict:
    return {"gvkey": gvkey, "iid": iid, "datadate": date.fromisoformat(day), "prccd": close, "curcdd": "USD",
            "exchg": exchg, "ajexdi": 1.0, "trfd": trfd, "div": div, "divd": divd, "divsp": divsp,
            "curcddv": "USD", "source_as_of": date(2026, 10, 27), "fetched_at": 1.0, "run_id": "r"}


def _world(secd: list[dict], divid: list[dict] = ()) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, prccd DOUBLE, curcdd TEXT,
                   exchg INTEGER, ajexdi DOUBLE, trfd DOUBLE, div DOUBLE, divd DOUBLE, divsp DOUBLE, curcddv TEXT,
                   source_as_of DATE, fetched_at DOUBLE, run_id TEXT)""")
    con.execute("CREATE TABLE stg_wrds_divid ("
                + ", ".join(f"{c} {t}" for c, t in wrds_history.DIVID + wrds_history.PROVENANCE) + ")")
    con.execute("CREATE TABLE stg_wrds_split ("
                + ", ".join(f"{c} {t}" for c, t in wrds_history.SPLIT + wrds_history.PROVENANCE) + ")")
    con.execute("CREATE TABLE stg_wrds_exchg ("
                + ", ".join(f"{c} {t}" for c, t in wrds_history.EXCHG_STAGE) + ")")
    if secd:
        con.executemany("INSERT INTO stg_wrds_secd VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [tuple(r[c] for c in SECD_COLS) for r in secd])
    if divid:
        con.executemany(f"INSERT INTO stg_wrds_divid VALUES ({', '.join('?' for _ in DIVID_COLS)})",
                        [tuple(r[c] for c in DIVID_COLS) for r in divid])
    return con


def _cash(con: duckdb.DuckDBPyConnection) -> set[tuple[str, float, bool]]:
    rows = con.execute(f"SELECT action_id, rate, special FROM ({wrds_history._ACTIONS}) "
                       "WHERE action_type = 'cash_dividend'").fetchall()
    return {(aid.split(":")[1], rate, special) for aid, rate, special in rows}


def test_a_special_only_day_is_one_dividend():
    con = _world([_row("178097", "01", "2026-07-23", 6.985, 1.5, None, 1.5)])
    assert _cash(con) == {("secddivsp", 1.5, True)}
    assert con.execute(f"SELECT {wrds_history.SECD_DIV} FROM stg_wrds_secd").fetchone()[0] == 1.5


def test_a_regular_and_a_special_of_one_day_stay_two_rows():
    con = _world([_row("177216", "01", "2026-10-15", 8.0, 0.08, 0.04, 0.04)])
    assert _cash(con) == {("secddiv", 0.04, False), ("secddivsp", 0.04, True)}
    assert con.execute(f"SELECT {wrds_history.SECD_DIV} FROM stg_wrds_secd").fetchone()[0] == 0.08


def test_capital_gains_are_in_the_non_special_row():
    con = _world([_row("024235", "01", "2021-12-01", 89.01, 5.9114, 0.0604, None)])
    assert _cash(con) == {("secddiv", 5.9114, False)}
    con = _world([_row("001119", "01", "2020-11-20", 5.0, 0.88, None, 0.07)])
    assert _cash(con) == {("secddiv", 0.81, False), ("secddivsp", 0.07, True)}
    assert con.execute(f"SELECT {wrds_history.SECD_DIV} FROM stg_wrds_secd").fetchone()[0] == 0.88


def test_a_plain_dividend_is_unchanged():
    con = _world([_row("001690", "01", "2026-10-23", 199.9, 0.26, 0.26, None)])
    assert _cash(con) == {("secddiv", 0.26, False)}


def test_a_row_without_the_total_keeps_divd():
    con = _world([_row("001690", "01", "2026-10-22", 200.0, None, 0.5, None)])
    assert _cash(con) == {("secddiv", 0.5, False)}
    assert con.execute(f"SELECT {wrds_history.SECD_DIV} FROM stg_wrds_secd").fetchone()[0] == 0.5


def test_sec_divid_follows_the_same_rule():
    con = _world([_row("178097", "01", "2026-07-23", 6.985, None, None, None)],
                 divid=[{"gvkey": "178097", "iid": "01", "datadate": date(2026, 7, 23), "div": 1.5, "divd": None,
                         "divsp": 1.5, "curcddv": "USD", "paydate": None, "recorddate": None,
                         "source_as_of": date(2026, 10, 27), "fetched_at": 1.0, "run_id": "r"}])
    assert _cash(con) == {("divsp", 1.5, True)}
    assert con.execute(f"SELECT div_day FROM ({wrds_history.SECD_LISTED})").fetchone()[0] == 1.5


def test_the_day_return_adds_the_total_once():
    con = _world([_row("178097", "01", "2026-07-22", 7.115, None, None, None, trfd=None),
                  _row("178097", "01", "2026-07-23", 6.985, 1.5, None, 1.5, trfd=None)])
    got = con.execute(
        f"SELECT {wrds_history.COMP_RETURN}, {wrds_history.COMP_RETURN_BASIS} FROM ("
        f"SELECT *, {wrds_history.SECD_DIV} AS div_day FROM stg_wrds_secd) "
        "WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate) ORDER BY datadate").fetchall()
    assert got[0] == (None, None)
    assert got[1][0] == pytest.approx((6.985 + 1.5) / 7.115 - 1)
    assert got[1][1] == "price_dividend"
