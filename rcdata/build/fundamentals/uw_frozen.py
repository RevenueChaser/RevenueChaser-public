"""The Unusual Whales earnings rows, frozen: read from the Parquet already on disk, never fetched again.

avo, 5 Dec 2026: "UW hic kullanilmasin. kodu da kaldir" -- the fundamentals kind calls Unusual Whales no more, and
the ``uw/earnings`` dataset and its client code are gone. The rows it fetched (weekly, the last on 30 Nov 2026) stay
served as they are ("kalsın", avo 5 Dec 2026 09:25, option A): ``earnings_reported`` (the reported EPS, UW's
consensus and surprise of a quarter no newer source has) and ``earnings_report_history`` (the report day of a
quarter no other source dates; before 2017 almost only UW, measured 2 Dec 2026).

This module makes no request and needs no key. :func:`stage` loads ``parquet/uw/earnings/date=*/part-0.parquet`` --
written by the removed dataset, never written again -- into ``stg_uw_earnings``, the newest snapshot's row per
company and quarter, exactly as the dataset's own build did. ``fundamentals/tables`` calls it before it builds, and
uses those rows only for a quarter Alpha Vantage and Yahoo do not have. No file on disk: an empty, typed table.
Removing these rows for good is a delete, and waits on avo's own "sil".
"""
from __future__ import annotations

import duckdb

from . import av_earnings, common

#: The ``source`` the stored rows carry, and the folder their Parquet sits under.
NAME = "uw/earnings"
STAGING = "stg_uw_earnings"
SCHEMA = av_earnings.SCHEMA


def stage(con: duckdb.DuckDBPyConnection) -> int:
    """``stg_uw_earnings`` from the frozen Parquet: the newest snapshot's row per company and quarter; its row count."""
    return common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "date=*/part-0.parquet",
                             select="SELECT * FROM {src} QUALIFY row_number() OVER (PARTITION BY cik, period_end "
                                    "ORDER BY source_as_of DESC, fetched_at DESC) = 1")
