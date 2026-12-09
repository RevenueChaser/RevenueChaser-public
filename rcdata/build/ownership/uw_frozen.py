"""UW's institution map, frozen (F31, avo 5 Dec 2026): the last snapshots Unusual Whales' ``GET /institutions``
gave, served as they are and never asked again.

``uw/institutions`` (#775) read the map of every 13F institution once a quarter: ``cik``, ``name``, ``tags``,
``is_hedge_fund``, the report and filing dates, the values, and the predecessor and successor pairs. Once ownership
schema 8 labelled the filers from SEC Form ADV and our own derivations (``sec13f_filer_type``, #1653), that dataset
and its fetch were removed; what it typed stays in Parquet (``parquet/uw/institutions/{institution,succession}/
date=<snapshot day>/part-0.parquet``) and ``ownership/serve`` loads it into the same two tables on every build. Its
tags are the ``uw/frozen`` origin of ``sec13f_filer_type`` and its pairs merge a succeeded filer with its successor
(#776). Nothing here calls a provider, so nothing here is ever due.

The rows keep ``source = 'uw/institutions'``, the dataset that read them, so the served tables are the same rows the
live file already holds.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from .. import base
from ..spine.stage import partitions
from . import common

#: The origin name ``sec13f_filer_type`` gives these tags.
ORIGIN = "uw/frozen"
#: The ``source`` the rows were served with: the dataset that read them, gone since F31.
SOURCE = "uw/institutions"
TABLE = "uw_institution"
SUCCESSION_TABLE = "uw_institution_succession"

SCHEMA = [("snapshot_date", "DATE"), ("cik", "TEXT"), ("name", "TEXT"), ("short_name", "TEXT"),
          ("tags", "VARCHAR[]"), ("is_hedge_fund", "BOOLEAN"), ("report_date", "DATE"), ("filing_date", "DATE"),
          ("total_value", "DOUBLE"), ("share_value", "DOUBLE"), ("succeeded_by_cik", "TEXT"),
          ("succeeded_by_report_date", "DATE"), ("current_holder_cik", "TEXT"), ("source_as_of", "DATE"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA + [("source", "TEXT")]

SUCCESSION_SCHEMA = [("snapshot_date", "DATE"), ("predecessor_cik", "TEXT"), ("successor_cik", "TEXT"),
                     ("effective_report_date", "DATE"), ("predecessor_name", "TEXT"), ("successor_name", "TEXT"),
                     ("origin", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SUCCESSION_SERVED = SUCCESSION_SCHEMA + [("source", "TEXT")]

#: What ``scaffold._ownership_schemas`` reads: the two tables served from the frozen Parquet.
SCHEMAS = {TABLE: SERVED, SUCCESSION_TABLE: SUCCESSION_SERVED}
TABLES = tuple(SCHEMAS)
ORDER = {TABLE: "snapshot_date, cik", SUCCESSION_TABLE: "snapshot_date, predecessor_cik, successor_cik, "
                                                         "effective_report_date"}


def parquet_dir(table: str = TABLE) -> Path:
    leaf = "succession" if table == SUCCESSION_TABLE else "institution"
    return base.dataset_dir("uw/institutions", "parquet") / leaf


def build(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Both tables again from every frozen snapshot on disk; an empty table when there is none (a new box)."""
    counts = {}
    for table, schema in SCHEMAS.items():
        con.execute(f"DROP TABLE IF EXISTS {table}")
        files = [f for _, f in partitions(parquet_dir(table), "date")]
        select = (f"SELECT * FROM (SELECT p.*, '{SOURCE}' AS source FROM {common.files_sql(files)} p) "
                  f"ORDER BY {ORDER[table]}") if files else None
        counts[table] = common.create_table(con, table, schema, select)
    return counts
