"""``security_symbol_now`` names a security by the spine's ticker when the spine added it (#2273 item 9).

``SYMBOL_SQL`` adds a Tier A security's spine ticker as an open row exactly when the bars' newest symbol is another
(LAB's Compustat bars read TRLN from 2 Jan 2026). The view sorted that row (``valid_from`` NULL) last, so
``price_bars_daily`` served LAB's bars under TRLN and a board asking for LAB got none (MR01, 15 Tier A stocks on the
13 Dec copy). Bare connection with the served tables and :meth:`PricesServing._views`."""
from __future__ import annotations

from datetime import date

import duckdb

from revenuechaser.rcdata.build.prices import serving as prices_serving

LAB = "179840:01"
SPINE = "spine/security"          # ``serving.SPINE_SYMBOL``; spelled out so the test runs on the base too


def _world(symbols: list[tuple]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for table, cols in prices_serving.SCHEMAS.items():
        con.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
    con.execute("CREATE TABLE serving_schema_version (built_at TIMESTAMP)")
    con.executemany("INSERT INTO security_symbol VALUES (?, ?, NULL, ?, ?, ?)", symbols)
    con.executemany("INSERT INTO price_bar_daily (security_id, session_date, symbol, close, source) "
                    "VALUES (?, ?, ?, 10.0, 'wrds/compustat')",
                    [(sid, date(2026, 12, 10), sym) for sid, sym, _, valid_to, _ in symbols if valid_to is None])
    prices_serving.PricesServing._views(con)
    return con


def _now(con) -> dict[str, str]:
    return dict(con.execute("SELECT security_id, symbol FROM security_symbol_now").fetchall())


def test_the_spine_ticker_wins_over_the_bars_newer_symbol():
    con = _world([(LAB, "LAB", date(2020, 1, 2), date(2026, 1, 2), "wrds/compustat"),
                  (LAB, "TRLN", date(2026, 1, 2), None, "wrds/compustat"),
                  (LAB, "LAB", None, None, SPINE)])
    assert _now(con) == {LAB: "LAB"}
    tickers = {t for (t,) in con.execute("SELECT DISTINCT ticker FROM price_bars_daily").fetchall()}
    assert tickers == {"LAB"}


def test_without_a_spine_row_the_newest_open_symbol_stands():
    con = _world([("011111:01", "OLDN", date(2020, 1, 2), date(2025, 6, 2), "wrds/compustat"),
                  ("011111:01", "NEWN", date(2025, 6, 2), None, "wrds/compustat"),
                  ("022222:01", "ONLY", None, None, SPINE)])
    assert _now(con) == {"011111:01": "NEWN", "022222:01": "ONLY"}


def test_a_closed_symbol_never_beats_an_open_one():
    con = _world([("033333:01", "WAS", date(2026, 1, 2), date(2026, 6, 1), SPINE),
                  ("033333:01", "NOW", date(2026, 6, 1), None, "wrds/compustat")])
    assert _now(con) == {"033333:01": "NOW"}


def test_the_spine_source_is_the_one_symbol_sql_writes():
    assert prices_serving.SPINE_SYMBOL == SPINE and f"'{SPINE}'" in prices_serving.SYMBOL_SQL
