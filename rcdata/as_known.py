"""What was known before a past day opened, read from the raw files the fetches keep (#3019). For backtests only.

The stores hold today's version of the past: a restated figure replaces the first one, and a corrected share count the
wrong one. The raw files keep every answer under the day it was read, so a past day is rebuilt from them instead of from
a second history in the stores (avo, 27 Dec 2026). No board and no build reads this module (``test_as_known.py``).

- **Which file:** the newest one read *before* ``day``. A file read on ``day`` itself can hold a filing or a correction
  that came after the open.
- **Which rules:** those of the code that is checked out. What a board showed on that day also needs that day's commit:
  on 27 Dec 2026 six weekly copies of ``fundamentals.duckdb`` were rebuilt this way, 1,392,026 figures without a
  difference, but with today's rules only 4 of 155 companies were wholly equal for 29 Nov.
- **How far back:** SEC facts to any day (a day before the first read, 5 Nov 2026, is cut from the oldest file by the
  filing date). Prices only after their first read, 28 Oct 2026: Compustat does not say when it changed a row.

Every row names its file and the day it was read, for the input list of the test.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from pathlib import Path

from ..module_earnings_radar.financials import facts_filed_before
from .build import base, secd
from .build.fundamentals import companyfacts, fx_rates
from .build.fundamentals.facts import fact_rows
from .build.prices import wrds_history

_SECD = [("gvkey", "TEXT"), ("iid", "TEXT"), ("datadate", "DATE"), ("prccd", "DOUBLE"), ("cshoc", "DOUBLE"),
         ("curcdd", "TEXT")]


def _reads(folder: Path, suffix: str) -> list[tuple[date, Path]]:
    """The raw files of ``folder`` with the day each was read, oldest first."""
    return sorted((date.fromisoformat(p.name.removesuffix(suffix)), p) for p in folder.glob(f"*{suffix}"))


def facts(ciks: Iterable[str], day: date) -> dict[str, list[dict] | None]:
    """The rows of ``fundamental_fact`` per CIK as the SEC's file gave them before ``day``; ``[]`` for a company that had
    filed nothing yet, ``None`` for one with no raw file.

    A CIK's own filings only: ask the predecessor's CIK for what a reorganised company filed before. Another currency is
    converted at the rates held today for that day.
    """
    fx, out = fx_rates.held_rates(), {}
    for cik in ciks:
        reads = _reads(companyfacts.cik_dir(cik), ".json.gz")
        if not reads:
            out[cik] = None
            continue
        read_on, raw = next((r for r in reversed(reads) if r[0] < day), reads[0])
        rows = fact_rows(facts_filed_before(base.read_raw_json(raw), day), cik, fx)[0]
        # One row a key, the last filing's, as ``tables._facts`` serves it (of two in one filing, the first).
        served = {(r["field"], r["period_type"], r["period_end"]): r
                  for r in sorted(reversed(rows), key=lambda r: (r["filed"] or date.min, r["accn"] or ""))}
        out[cik] = [{**r, "read_on": read_on, "raw_file": str(raw)} for r in served.values()]
    return out


def prices(ids: Iterable[str], first: date, day: date) -> list[dict]:
    """Close and share count of each ``gvkey:iid`` in ``ids`` on the sessions from ``first`` to before ``day``, as
    Compustat gave them before ``day``: one row a session, the raw close, no split or dividend taken out.

    A return over two years' files comes from the backtests' ``secd_index``, never from two of these closes: a split
    between them is not in either. ``LookupError`` when a year had not been read yet.
    """
    ids, out = sorted(set(ids)), []
    con = base.scratch_con()
    try:
        for year in range(first.year, day.year + 1):
            reads = _reads(wrds_history.raw_dir("secd", year), wrds_history.RAW_SUFFIX)
            known = [r for r in reads if r[0] < day]
            if not known:
                if year == day.year > first.year:      # early January: the new year has no answer yet
                    continue
                raise LookupError(f"Compustat's prices of {year} were not read before {day}; the first read is "
                                  f"{reads[0][0] if reads else 'missing'}")
            read_on, raw = known[-1]
            rows = con.execute(f"""
                SELECT gvkey || ':' || iid AS security_id, datadate, prccd, cshoc, curcdd
                FROM ({wrds_history.typed_rows(raw, _SECD)})
                WHERE {secd.PRICED} AND datadate >= ? AND datadate < ? AND list_contains(?, gvkey || ':' || iid)
                ORDER BY 1, 2""", [first, day, ids]).fetchall()
            out += [{"security_id": i, "session_date": d, "close": c, "shares_outstanding": s, "currency": cur,
                     "read_on": read_on, "raw_file": str(raw)} for i, d, c, s, cur in rows]
    finally:
        con.close()
    return out
