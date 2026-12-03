"""``analyst_rating`` (fundamentals 8, avo 3 Dec 2026): the UW analyst archive served whole from its staging,
delisted names included, under UW's ticker string."""
from __future__ import annotations

from datetime import datetime

import duckdb

from revenuechaser.rcdata.build.fundamentals import tables, uw_analysts
from revenuechaser.rcdata.serving_versions import SERVING_SCHEMA_VERSION


def _staged(rows):
    con = duckdb.connect()
    cols = ", ".join(f'"{c}" {t}' for c, t in uw_analysts.SCHEMA)
    con.execute(f"CREATE TEMP TABLE {uw_analysts.STAGING} ({cols})")
    for r in rows:
        con.execute(f"INSERT INTO {uw_analysts.STAGING} (ticker, published_at, action, recommendation, target, firm, "
                    "source) VALUES (?, ?, ?, ?, ?, ?, ?)", r)
    return con


def test_every_staged_event_is_served_and_a_keyless_row_is_not():
    con = _staged([("FRC", datetime(2023, 3, 13, 12), "downgraded", "hold", 23.0, "Wedbush", uw_analysts.NAME),
                   ("ATVI", datetime(2023, 1, 5, 9), "maintained", "buy", 95.0, "Citi", uw_analysts.NAME),
                   (None, datetime(2023, 1, 6), "maintained", "buy", 1.0, "X", uw_analysts.NAME)])
    assert tables._analyst_ratings(con) == 2
    assert con.execute("SELECT ticker, firm, target, source FROM analyst_rating ORDER BY ticker").fetchall() == [
        ("ATVI", "Citi", 95.0, uw_analysts.NAME), ("FRC", "Wedbush", 23.0, uw_analysts.NAME)]


def test_the_table_is_served_by_the_kind_and_the_version_moved():
    assert "analyst_rating" in tables.SCHEMAS and SERVING_SCHEMA_VERSION["fundamentals"] == 8
    assert uw_analysts.DATASET.feeds == ("analyst_rating",)
