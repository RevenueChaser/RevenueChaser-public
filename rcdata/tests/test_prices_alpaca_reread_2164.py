"""``ALPACA_REREAD_SQL`` (#2164): Alpaca's re-read of a cash dividend under a new action id leaves only the newest
fetch, and keeps every row that is a different dividend.

Bare DuckDB, cases from the live shapes of 19 Dec 2026 (COST, DCBO, PNNT)."""
from __future__ import annotations

from datetime import date

import duckdb

from revenuechaser.rcdata.build.prices import serving as prices_serving

ALPACA = prices_serving.ALPACA_ACTIONS


def _world(rows: list[tuple]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TABLE _act (source TEXT, security_id TEXT, action_id TEXT, action_type TEXT, ex_date DATE, "
                "rate DOUBLE, currency TEXT, fetched_at DOUBLE)")
    con.executemany("INSERT INTO _act VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return con


def _act(sid: str, action_id: str, ex: str, rate: float, fetched_at: float, action_type: str = "cash_dividend",
         currency: str = "USD") -> tuple:
    return (ALPACA, sid, action_id, action_type, date.fromisoformat(ex), rate, currency, fetched_at)


def _left(con: duckdb.DuckDBPyConnection) -> set[str]:
    con.execute(prices_serving.ALPACA_REREAD_SQL)
    return {r[0] for r in con.execute("SELECT action_id FROM _act").fetchall()}


def test_the_same_dividend_from_a_later_fetch_replaces_the_older_one():
    con = _world([_act("005405:01", "cost-old", "2026-11-24", 30.0, 100.0),
                  _act("005405:01", "cost-new", "2026-11-24", 30.0, 100.0 + 86400.0)])
    assert _left(con) == {"cost-new"}


def test_a_different_amount_the_same_day_stays():
    con = _world([_act("DCBO:01", "dcbo-1", "2026-10-15", 2.42, 100.0),
                  _act("DCBO:01", "dcbo-2", "2026-10-15", 2.057, 200.0)])
    assert _left(con) == {"dcbo-1", "dcbo-2"}


def test_a_capital_gains_distribution_is_not_a_cash_dividends_copy():
    con = _world([_act("FUND:01", "fund-div", "2026-12-10", 0.5, 100.0),
                  _act("FUND:01", "fund-cg", "2026-12-10", 0.5, 200.0, action_type="capital_gains_distribution")])
    assert _left(con) == {"fund-div", "fund-cg"}


def test_another_currency_is_not_a_copy():
    con = _world([_act("MAPLE:01", "usd", "2026-10-15", 0.5, 100.0, currency="USD"),
                  _act("MAPLE:01", "cad", "2026-10-15", 0.5, 200.0, currency="CAD")])
    assert _left(con) == {"usd", "cad"}


def test_twins_of_one_fetch_both_stay():
    con = _world([_act("177216:01", "pnnt-1", "2026-10-15", 0.04, 100.0),
                  _act("177216:01", "pnnt-2", "2026-10-15", 0.04, 100.0)])
    assert _left(con) == {"pnnt-1", "pnnt-2"}
