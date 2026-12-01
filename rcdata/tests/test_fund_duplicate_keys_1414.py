"""``duplicate_key`` (#1414 G-12): a served table that repeats its ``TABLE_KEYS`` key is named after the build.

Built on a bare connection, like the G-5 checks: the rule reads the served tables and writes nothing."""
from __future__ import annotations

import duckdb

from revenuechaser.rcdata.build.fundamentals import tables as fund_tables


def _world() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for table in fund_tables.TABLE_KEYS:
        fund_tables.create(con, table)
    return con


def test_a_repeated_customer_key_is_named_once_for_its_table_and_nothing_is_dropped():
    con = _world()
    row = "('1', DATE '2025-12-31', 'Walmart', NULL, NULL, 0.2, NULL, NULL, 'a', '10-K', NULL, 'sec/filings', NULL, NULL, NULL)"
    con.execute(f"INSERT INTO customer_share VALUES {row}, {row}")
    found = fund_tables._duplicate_key_issues(con)
    assert [(k, key) for k, key, _ in found] == [("duplicate_key", "customer_share")]
    assert "1 extra rows over 1 repeated keys" in found[0][2] and "named, not dropped" in found[0][2]
    assert con.execute("SELECT count(*) FROM customer_share").fetchone() == (2,)


def test_distinct_keys_are_not_named():
    con = _world()
    con.execute("INSERT INTO estimate_latest (cik, ticker, period, source) VALUES "
                "('1', 'A', '2026Q1', 'yfinance'), ('1', 'A', '2026Q2', 'yfinance')")
    assert fund_tables._duplicate_key_issues(con) == []


def test_every_key_names_columns_of_its_table_and_the_kind_is_registered():
    for table, key in fund_tables.TABLE_KEYS.items():
        assert set(key) <= {c for c, _ in fund_tables.SCHEMAS[table]}, table
    assert "TABLE_KEYS" in fund_tables.ISSUE_KINDS["duplicate_key"]
