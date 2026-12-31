"""``read.customer_shares`` over two sources (#2637): Compustat dates a 52-week fiscal year at the month's end, a few
days after the filing's own year end, and that must not drop the filing's customers. Companies are made up."""
from __future__ import annotations

import duckdb
import pytest

from revenuechaser.rcdata import read
from revenuechaser.rcdata.build.fundamentals import tables as fund_tables


@pytest.fixture
def shares(monkeypatch):
    con = duckdb.connect()
    fund_tables.create(con, "customer_share")

    def rows(_table, sql, params):
        cur = con.execute(sql, params)
        return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]

    monkeypatch.setattr(read, "_rows", rows)

    def put(cik, end, customer, share, source, accession=None, benchmark="revenue"):
        con.execute("INSERT INTO customer_share (cik, period_end, customer, benchmark, share, source, accession) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", [cik, end, customer, benchmark, share, source, accession])
    return put


def _got(cik):
    return [(r["customer"], r["source"]) for r in read.customer_shares([cik])]


def test_one_fiscal_year_with_two_period_ends_keeps_both_sources(shares):
    shares("1", "2025-12-28", "Acme", 0.2, "sec/filings", "a")
    shares("1", "2025-12-31", "Acme", 0.2, "wrds/segments")
    shares("1", "2024-12-29", "Old", 0.9, "sec/filings", "b")
    assert _got("1") == [("Acme", "sec/filings"), ("Acme", "wrds/segments")]        # the filing first on the tie
    # A source that is a year behind gives nothing beside a newer one, and its own rows when it stands alone.
    shares("2", "2025-12-31", "Acme", 0.2, "sec/filings", "a")
    shares("2", "2024-12-31", "Bolt", 0.9, "wrds/segments")
    assert _got("2") == [("Acme", "sec/filings")]
    shares("3", "2024-12-31", "Bolt", 0.9, "wrds/segments")
    assert _got("3") == [("Bolt", "wrds/segments")]


def test_a_share_of_a_part_of_the_revenue_comes_only_when_asked_for(shares):
    """#3086: the caller that names no benchmark gets shares of the whole; asked for both, one newest period counts."""
    from revenuechaser.rcdata.build.fundamentals import ixbrl
    assert read.PART_OF_REVENUE == ixbrl.PART_OF_REVENUE
    shares("1", "2025-12-31", "Acme", 0.2, "sec/filings", "a")
    shares("1", "2025-12-31", "Google", 0.99, "sec/filings", "a", ixbrl.PART_OF_REVENUE)
    shares("2", "2024-12-31", "Acme", 0.2, "sec/filings", "b")
    shares("2", "2025-12-31", "Google", 0.99, "sec/filings", "a", ixbrl.PART_OF_REVENUE)
    assert _got("1") == [("Acme", "sec/filings")]
    both = ("revenue", read.PART_OF_REVENUE)
    assert [r["customer"] for r in read.customer_shares(["1"], *both)] == ["Google", "Acme"]
    assert [r["customer"] for r in read.customer_shares(["2"], *both)] == ["Google"]      # the older year is not today's
