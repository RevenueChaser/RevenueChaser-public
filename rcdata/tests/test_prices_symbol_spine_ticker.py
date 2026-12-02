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


def test_only_a_tier_a_spine_ticker_that_is_not_the_newest_symbol_becomes_an_open_symbol():
    """One test, because the two guards alone would pass on the merge base and prove nothing (``red_on_base``)."""
    got = _symbols([("133764:01", "EBMT", date(2024, 12, 31)), ("133764:01", "OBMT", date(2025, 1, 2)),
                    ("012345:01", "AAPL", date(2025, 1, 2)), ("179216:08", "BIPF-PA", date(2025, 1, 2))],
                   [("133764:01", "EBMT", "A"), ("012345:01", "AAPL", "A"), ("179216:08", "BIP-PA", "B")])
    assert ("133764:01", "OBMT", date(2025, 1, 2), None) in got
    assert ("133764:01", "EBMT", None, None) in got                      # renamed: the spine's ticker is served
    assert {r for r in got if r[0] == "012345:01"} == {("012345:01", "AAPL", date(2025, 1, 2), None)}
    assert {r for r in got if r[0] == "179216:08"} == {("179216:08", "BIPF-PA", date(2025, 1, 2), None)}
