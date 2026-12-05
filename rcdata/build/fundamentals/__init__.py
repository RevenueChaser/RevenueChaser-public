"""The fundamentals data layer (build plan PR 12): what each Tier A company reported, when, and in which filing,
served from ``fundamentals.duckdb``.

The source datasets fetch raw files and type them to Parquet; none of them writes a serving table of its own. Each
one's ``build`` loads its Parquet into TEMP staging tables of the build connection (as the spine's sources do), and
the last dataset of the kind, ``fundamentals/tables``, builds the served tables and views from them
(``tables.py`` holds their schemas). A source that never ran has empty staging tables, never a missing one.

The companies are avo's own list (``my_universe``, the spine's ``stock`` rows; the spine's Tier A names where it
holds no list -- ``common.universe``), the same names the boards that read this file screen: their CIKs, gvkeys and
GICS codes come from ``spine.duckdb``, so the spine is built first. Every dataset ``starts_by_hand``: none is due before a first CLI run
or Fetch built it, so the first hourly pass after a deploy does not start them before the attended backfill.

No dataset of the kind calls Unusual Whales (avo, 5 Dec 2026: "UW hic kullanilmasin. kodu da kaldir"). The UW
earnings rows fetched up to 30 Nov 2026 stay served as they are, frozen ("kalsın", avo 5 Dec 2026 09:25): ``uw_frozen``
stages their Parquet and nothing writes it again. The analyst archive of 27 Nov 2026 (``uw/screener_analysts``) was
never built into a served table; its raw and Parquet files stay on disk until avo says otherwise.
"""
from __future__ import annotations

KIND = "fundamentals"
