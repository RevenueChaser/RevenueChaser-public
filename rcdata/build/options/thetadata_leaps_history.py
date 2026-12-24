"""The year of far-dated contracts before the first ThetaData evening, read from permanent storage (#2016, #746 step 6).

**What is stored.** One pull of 10-11 Dec 2026: per session from 5 Dec 2025 to 4 Dec 2026 the open interest and the
end-of-day row of every contract of every root that had a contract 183 days or more out, whole market. It stands as
Parquet beside the datasets' own folders, ``parquet/thetadata/leaps_history/{oi,eod}/date=<D>/part-0.parquet``, under
ThetaData's column names. It is complete and nothing adds to it: the evenings from 10 Dec 2026 on are
``thetadata/far_contracts``'. The sessions between, 7 to 9 Dec 2026, are in neither unless a Fetch with a date range
asked that dataset for them.

**What this reads.** ``sessions()`` lists the stored sessions; ``session_rows(D)`` gives D's rows of
``option_far_contract`` by the evening's own rule (``ibkr_far_contracts.contract_rows``), so a past session and an
evening are the same kind of row. ThetaData answered some market holidays with end-of-day rows; a day that is not a
trading day is no session here. Read it day by day: the open interest file of 7 Sep 2026, a holiday, has no rows and one
column of another name, on which a read over the whole folder fails.

**It is not served.** No row of it goes into ``option_far_contract``. The LEAPS test (#746 step 6) has its rule fixed
before anybody looks at an opened share, and the LEAPS board counts the sessions of that table to say how far it is:
the year in the table would end its "collecting" state before the test has run. Serving it is a step of its own after
the test.

Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from ....core import calendar
from .. import base, thetadata
from . import ibkr_far_contracts, tables
from . import thetadata_far_contracts as far

FOLDER = "thetadata/leaps_history"
STEMS = far.STEMS       # oi, eod


def answer_path(session: date, stem: str) -> Path:
    return tables.partition_path(FOLDER, stem, session)


def sessions() -> list[date]:
    """The trading days with both files, oldest first (none while the folder is not there)."""
    days = {date.fromisoformat(p.parent.name.removeprefix("date="))
            for p in (tables.source_root(FOLDER) / "eod").glob("date=*/part-0.parquet")}
    return sorted(d for d in days if calendar.is_trading_day(d) and answer_path(d, "oi").exists())


def session_rows(session: date) -> list[dict]:
    """``option_far_contract`` rows of ``session``: its far contracts with volume, and the next session's open interest
    where the year holds that session too. The last stored session has no next one: its rows are ``stale``."""
    held = [d for d in (session, calendar.next_trading_day(session)) if all(answer_path(d, s).exists() for s in STEMS)]
    if session not in held or not calendar.is_trading_day(session):
        raise base.SourceError(f"{FOLDER}: {session} is not a stored session")
    nxt_held = len(held) == 2
    oi = [f"LEFT JOIN {_file(d, 'oi')} o{i} USING (symbol, expiration, strike, \"right\")" for i, d in enumerate(held)]
    con = base.scratch_con()
    try:
        found = con.execute(
            "SELECT e.symbol, strftime(CAST(e.expiration AS DATE), '%Y%m%d'), e.\"right\", CAST(e.strike AS DOUBLE), "
            f"CAST(e.volume AS BIGINT), CAST(e.close AS DOUBLE), CAST(o0.open_interest AS BIGINT), "
            f"{'CAST(o1.open_interest AS BIGINT)' if nxt_held else 'NULL'} "
            f"FROM {_file(session, 'eod')} e {' '.join(oi)} "
            "WHERE CAST(e.volume AS BIGINT) > 0 AND CAST(e.expiration AS DATE) >= CAST(? AS DATE)",
            [(session + timedelta(days=far.MIN_DTE)).isoformat()]).fetchall()
    finally:
        con.close()
    ticker_of = far.spine_names({r[0] for r in found})
    snap, nxt = {}, {}
    for root, expiry, side, strike, volume, close, open_interest, oi_next in found:
        key = (root, expiry, thetadata.right(side), strike)
        snap[key] = {"symbol": ticker_of[root], "tradingClass": root, "expiry": expiry, "right": key[2],
                     "strike": strike, "volume": volume, "close": close, "oi": open_interest}
        if oi_next is not None:
            nxt[key] = {"oi": oi_next}
    prov = {"source": far.ROW_SOURCE, "source_as_of": session, "run_id": FOLDER, "observed": False,
            "fetched_at": answer_path(session, "eod").stat().st_mtime}
    return ibkr_far_contracts.contract_rows(session, snap, nxt, nxt_held, True, prov)


def _file(session: date, stem: str) -> str:
    # hive_partitioning off: the folder's ``date=`` is no column of the answer
    return f"read_parquet({base.sql_path(answer_path(session, stem))}, hive_partitioning = false)"
