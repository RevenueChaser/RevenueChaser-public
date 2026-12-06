"""#1334 K-A: an unlinked ``etp`` row takes the Compustat series of its ``etf`` row (``security.link_funds``)."""
from __future__ import annotations

import duckdb

from revenuechaser.rcdata.build.spine import etf, security

# (ticker, security_type, gvkey, iid, link_source, composite_figi)
SECURITY = [
    ("GLD", "etp", None, None, None, None),           # the K-A case: links
    ("FGDL", "etp", None, None, None, "BBG0FGDL"),     # a FIGI id: prices keeps its bars there, stays
    ("MSFT", "common", None, None, None, None),       # not a fund
    ("SPYX", "etp", "108132", "01", "tic", None),     # already linked
    ("DUPA", "etp", None, None, None, None),          # its series is another security row's
    ("OWNR", "common", "200001", "01", "tic", None),
    ("TWOA", "etp", None, None, None, None),          # two etf rows claim one series
    ("NOSR", "etp", None, None, None, None),          # its etf row has no series
]
# (ticker, gvkey, iid)
ETF = [("GLD", "162353", "01"), ("FGDL", "041385", "01"), ("MSFT", "012141", "01"), ("SPYX", "999999", "01"),
       ("DUPA", "200001", "01"), ("TWOA", "300001", "01"), ("TWOB", "300001", "01"), ("NOSR", None, None)]


def _con():
    con = duckdb.connect()
    con.execute("CREATE TABLE security (ticker TEXT PRIMARY KEY, security_type TEXT, gvkey TEXT, iid TEXT, "
                "link_source TEXT, composite_figi TEXT)")
    con.executemany("INSERT INTO security VALUES (?, ?, ?, ?, ?, ?)", SECURITY)
    con.execute(f"CREATE TABLE {etf.TABLE} (ticker TEXT, gvkey TEXT, iid TEXT)")
    con.executemany(f"INSERT INTO {etf.TABLE} VALUES (?, ?, ?)", ETF)
    return con


def _rows(con):
    return {t: (g, i, s) for t, g, i, s in con.execute(
        "SELECT ticker, gvkey, iid, link_source FROM security").fetchall()}


def test_an_unlinked_fund_takes_its_etf_rows_series_and_nothing_else_moves():
    con = _con()
    assert security.link_funds(con) == 1
    got = _rows(con)
    assert got["GLD"] == ("162353", "01", security.FUND_LINK)
    assert got["FGDL"] == (None, None, None)
    assert got["MSFT"] == (None, None, None)
    assert got["SPYX"] == ("108132", "01", "tic")
    assert got["DUPA"] == (None, None, None)
    assert got["TWOA"] == (None, None, None)
    assert got["NOSR"] == (None, None, None)


def test_a_second_run_links_nothing_more():
    con = _con()
    security.link_funds(con)
    before = _rows(con)
    assert security.link_funds(con) == 0
    assert _rows(con) == before
