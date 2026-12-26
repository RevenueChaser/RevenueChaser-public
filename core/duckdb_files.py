"""The one storage format every DuckDB file of this app is written in (#2606).

DuckDB 2 reads and writes a file an older version made and leaves its format alone, but a file it *creates* gets the
2.x format unless told otherwise, and no 1.x can open that. So every connection that can create a file names the
format, and moving to 2.x stays reversible until the format itself is raised, which is its own decision
(claude-coordinator ``repos/revenuechaser/store_all/plans/2026-12-22_1308_duckdb-2-upgrade-plan.md``, step 4).

``v1.0.0`` is what 1.x writes by default, so naming it changes nothing today. It holds for a file made by ``ATTACH`` on
the connection too (``core.rawstore.compact``).

One process may not open one file twice with different settings (``ConnectionException``), so every read-write open of
a store file takes its settings from here.
"""
from __future__ import annotations

STORAGE_VERSION = "v1.0.0"


def file_config(**settings) -> dict:
    """``duckdb.connect``'s ``config`` with the storage format in it, plus the caller's own ``settings``."""
    return {**settings, "storage_compatibility_version": STORAGE_VERSION}
