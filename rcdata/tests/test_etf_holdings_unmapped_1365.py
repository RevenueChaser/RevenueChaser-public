"""#1365 T6: the lines of ``funds/etf_holdings`` with no served ticker are counted by reason, and their share of
the weight is recorded as ``unmapped_pct`` in the build note."""
from __future__ import annotations

import duckdb

from revenuechaser.rcdata.build.spine import etf_holdings as etf


def _con(rows):
    con = duckdb.connect()
    con.execute("CREATE TABLE src (as_of DATE, etf TEXT, ticker TEXT, ticker_raw TEXT, weight DOUBLE)")
    con.executemany("INSERT INTO src VALUES (?, ?, ?, ?, ?)", rows)
    return con


def test_each_unserved_line_is_counted_by_its_reason_on_the_newest_day_only():
    con = _con([
        ("2026-11-07", "VXUS", "NVDA", "NVDA", 50.0),
        ("2026-11-07", "VXUS", None, "7203.JP", 20.0),     # TickerInside's foreign key
        ("2026-11-07", "VXUS", None, "6954 JT", 10.0),     # an issuer file's foreign key
        ("2026-11-07", "VXUS", None, "JPM.PFD", 5.0),
        ("2026-11-07", "VXUS", None, "999USDZ92", 10.0),
        ("2026-11-07", "VXUS", None, None, 5.0),
        ("2026-11-06", "VXUS", None, "OLD.JP", 99.0),      # an older day of the fund: not counted
    ])
    note = etf.unmapped_note(con, "src")
    assert note.startswith("unmapped_pct 50.0 ")
    assert "foreign 2" in note and "preferred 1" in note and "other 1" in note and "no key 1" in note


def test_a_fully_served_day_says_none():
    con = _con([("2026-11-07", "SMH", "NVDA", "NVDA", 10.0)])
    assert etf.unmapped_note(con, "src") == "unmapped_pct 0.0 (lines with no served ticker on each fund's newest day: none)"
