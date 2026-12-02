"""``prices/serving.SYMBOL_SQL``: a Tier A spine ticker that is not its security's newest symbol is served as an open
symbol of that security too (2 Dec 2026: Compustat restates a renamed series' ``tic`` over whole refreshed years, so
EBMT's bars read OBMT from 2025 on and a lookup by the spine's ticker found nothing)."""
from __future__ import annotations

from datetime import date

import duckdb

from revenuechaser.rcdata.build.prices import serving


def _symbols(bars, spine):
    con = duckdb.connect()
    con.execute("CREATE TABLE price_bar_daily (security_id TEXT, symbol TEXT, cik TEXT, session_date DATE, "
                "source TEXT)")
    con.executemany("INSERT INTO price_bar_daily VALUES (?, ?, NULL, ?, 'wrds/compustat')", bars)
    con.execute("CREATE TABLE _hist_all AS SELECT * FROM price_bar_daily WHERE false")
    con.execute("CREATE TABLE stg_spine (security_id TEXT, ticker TEXT, cik TEXT, tier TEXT)")
    con.executemany("INSERT INTO stg_spine VALUES (?, ?, NULL, ?)", spine)
    return {(r[0], r[1], r[2], r[3]) for r in con.execute(
        f"SELECT security_id, symbol, valid_from, valid_to FROM ({serving.SYMBOL_SQL})").fetchall()}


def test_the_spine_ticker_is_an_open_symbol_when_compustat_names_the_series_otherwise():
    got = _symbols([("133764:01", "EBMT", date(2024, 12, 31)), ("133764:01", "OBMT", date(2025, 1, 2))],
                   [("133764:01", "EBMT", "A")])
    assert ("133764:01", "OBMT", date(2025, 1, 2), None) in got
    assert ("133764:01", "EBMT", None, None) in got


def test_a_spine_ticker_that_is_the_newest_symbol_adds_nothing():
    got = _symbols([("012345:01", "AAPL", date(2025, 1, 2))], [("012345:01", "AAPL", "A")])
    assert got == {("012345:01", "AAPL", date(2025, 1, 2), None)}


def test_a_tier_b_spine_ticker_adds_nothing():
    got = _symbols([("179216:08", "BIPF-PA", date(2025, 1, 2))], [("179216:08", "BIP-PA", "B")])
    assert got == {("179216:08", "BIPF-PA", date(2025, 1, 2), None)}
