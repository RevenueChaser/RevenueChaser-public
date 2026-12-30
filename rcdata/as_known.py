"""What our store knew before a past day opened, read from the raw files the fetches keep (#3019). For backtests only.

The stores hold today's version of the past: a restated figure replaces the first one, and a corrected share count the
wrong one. The raw files keep every answer under the day it was read, so a past day is rebuilt from them instead of from
a second history in the stores (avo, 27 Dec 2026). No board and no build reads this module (``test_as_known.py``).

- **Which file:** the newest one asked for before 09:00 New York on ``day``, by the time in its sidecar. The name is
  not enough: a run by hand can ask today under a past day's name. Compustat's file of that morning holds the session
  before.
- **Which rules:** those of the code that is checked out. What a board showed on that day also needs that day's commit:
  on 27 Dec 2026 six weekly copies of ``fundamentals.duckdb`` were rebuilt this way, 1,392,026 figures without a
  difference, but with today's rules only 4 of 155 companies were wholly equal for 29 Nov.
- **What our store knew, not the public:** the newest file can be some days old, so a report filed after it was read is
  missing (168 of 249 newer filings on at least one later morning, 250 companies, 27 Dec 2026), and so is a session when
  Compustat was asked after 09:00. That is late, never early. ``read_at`` in every row says how old the answer is.
- **Not as of the day:** the SIC code, which tells a bank from another company, and the exchange rates. A figure in another currency is converted at the rate held today for its
  own date, so a rate that was corrected later is the corrected one.
- **How far back:** SEC facts to any day. A day before that company's own first read (5 Nov 2026 at the earliest) is cut
  from its oldest file by the filing date: what the public knew, not our store, and ``read_at`` is then after ``day``.
  Prices only after their first read, 28 Oct 2026: Compustat does not say when it changed a row. Files asked before
  the exchanges 17 and 21 (Arca, BATS) joined the query (on ``main`` since 5 Nov 2026; the sidecar's ``query`` says
  which) hold no price for a security there.

Every row names its file and when it was read, for the input list of the test.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ..core.calendar import NY, next_trading_day
from ..module_earnings_radar.financials import facts_filed_before
from .build import base, secd
from .build.fundamentals import common, companyfacts, fx_rates
from .build.fundamentals.facts import fact_rows
from .build.prices import wrds_history

_EVERY = ", ".join(f'"{c}" NULLS LAST' for c, _ in wrds_history.SECD)


def _reads(folder: Path, suffix: str) -> list[tuple[datetime, Path]]:
    """The raw files of ``folder`` with the New York time each was asked for, oldest first. A file without its sidecar
    fails the call: nothing else says when it was read."""
    return sorted((datetime.fromtimestamp(base.read_raw_json(common.meta_path(raw))["fetched_at"], NY), raw)
                  for raw in folder.glob(f"*{suffix}"))


def _opens(day: date) -> datetime:
    """Half an hour before the open: a Compustat year is stamped when it is asked and takes minutes to arrive."""
    return datetime.combine(day, time(9), NY)


def facts(ciks: Iterable[str], day: date) -> dict[str, list[dict] | None]:
    """The figures of ``fundamental_fact`` per CIK as the SEC's file gave them before ``day``, without the store's own
    columns (source, build stamps, ``preliminary``). A row that no single filing reported (derived, year to date) has no
    ``first_*`` keys. ``[]`` when the file gives no figure for that day (nothing filed yet, or no tag or exchange rate
    we can read), ``None`` without a raw file.

    A CIK's own filings only: ask the predecessor's CIK for what a reorganised company filed before.
    """
    fx, out = fx_rates.held_rates(), {}
    for cik in ciks:
        reads = _reads(companyfacts.cik_dir(common.norm_cik(cik)), ".json.gz")
        if not reads:
            out[cik] = None
            continue
        read_at, raw = next((r for r in reversed(reads) if r[0] < _opens(day)), reads[0])
        own = common.norm_cik(cik)
        rows = fact_rows(facts_filed_before(base.read_raw_json(raw), day), own, fx, companyfacts.sic(own))[0]
        # One row a key, the last filing's, as ``tables._facts`` serves it (of two in one filing, the first).
        served = {(r["field"], r["period_type"], r["period_end"]): r
                  for r in sorted(reversed(rows), key=lambda r: (r["filed"] or date.min, r["accn"] or ""))}
        out[cik] = [{**r, "read_at": read_at, "raw_file": str(raw)} for r in served.values()]
    return out


def prices(ids: Iterable[str], first: date, day: date) -> dict[str, list[dict]]:
    """Close and share count of each ``gvkey:iid`` in ``ids`` on the sessions from ``first`` to before ``day``, as
    Compustat gave them before ``day`` opened; ``[]`` for an id Compustat gave no price for, a misspelled one too (a
    gvkey keeps its leading zeros).

    These are Compustat's own rows, not the served bars. The store leaves out the days off its exchanges and in another
    currency, and joins some securities to their predecessor (AstraZeneca before 2 Feb 2026 is its ADS times two). The
    close is raw: a return comes from the backtests' ``secd_index``, never from two of these closes. ``LookupError``
    when a year had not been read yet, or its newest file is older than the first session asked for.
    """
    if first >= day:
        raise ValueError(f"no session from {first} to before {day}")
    out: dict[str, list[dict]] = {i: [] for i in ids}
    con = base.scratch_con()
    try:
        for year in range(first.year, day.year + 1):
            reads = _reads(wrds_history.raw_dir("secd", year), wrds_history.RAW_SUFFIX)
            known = [r for r in reads if r[0] < _opens(day)]
            if not known:
                if first.year < year and next_trading_day(date(year - 1, 12, 31)) >= day:   # no session yet
                    continue
                raise LookupError(f"Compustat's prices of {year} were not read before {day}; the first read is "
                                  f"{reads[0][0]:%Y-%m-%d %H:%M} New York" if reads else
                                  f"Compustat's prices of {year} were never read")
            read_at, raw = known[-1]
            # Else every id would look like one without a price. No file is older than 2026, the calendar is not endless.
            if read_at.date() <= next_trading_day(max(first, date(2026, 1, 1)) - timedelta(days=1)):
                raise LookupError(f"the newest prices known before {day} were read {read_at:%Y-%m-%d %H:%M} New York: "
                                  f"they hold no session from {first}")
            # One row a session, picked as the build picks it (``wrds_history._convert``).
            rows = con.execute(f"""
                SELECT gvkey || ':' || iid AS id, datadate, prccd, cshoc, curcdd
                FROM ({wrds_history.typed_rows(raw, wrds_history.SECD)})
                WHERE datadate >= ? AND datadate < ? AND list_contains(?, gvkey || ':' || iid)
                QUALIFY row_number() OVER (PARTITION BY gvkey, iid, datadate ORDER BY {_EVERY}) = 1 AND {secd.PRICED}
                ORDER BY 1, 2""", [first, day, list(out)]).fetchall()
            for i, session, close, shares, currency in rows:
                out[i].append({"session_date": session, "close": close, "shares_outstanding": shares,
                               "currency": currency, "read_at": read_at, "raw_file": str(raw)})
    finally:
        con.close()
    return out
