"""Which stored results a card may show (#2830).

``earnings_reported`` holds its source's numbers as served, and some cannot be right: a result of exactly 0 for a quarter without a
report (BHP reports half-yearly), one quarter's numbers under the next one too (IPST), an estimate on another share basis (USBC).
The limits below were counted on the live store on 27 Dec 2026. Pure: no store read. The store keeps its rows.
"""
from __future__ import annotations

from datetime import date, timedelta

#: A result of exactly 0 against an estimate of this size or more is an empty row: 6 of 8 with an SEC figure were not 0.
ZERO_ESTIMATE = 0.05
#: The same result and the same estimate, not mere cents, in two quarters after each other whose reports lie closer than two quarters'
#: reports can: one of them is a copy, and nothing says which.
COPY_DAYS, COPY_EPS = 50, 0.10
#: An estimate this many times the result, of the same sign and at least ``BASIS_EPS``, is on another share basis: at once, or in
#: ``BASIS_QUARTERS`` of the last ``QUARTERS``.
BASIS_ONCE, BASIS_OFTEN, BASIS_QUARTERS, BASIS_EPS, QUARTERS = 100, 10, 3, 0.5, 8
BASIS_NOTE = "the stored estimate looks to be on another share basis, so it is not shown"

#: A company that files a 10-Q or 10-K files something this close to each report. Two of 100 stored results have nothing there.
FILING_DAYS = 10
NO_FILING_NOTE = f"no 8-K with results, 10-Q, 10-K or foreign report within {FILING_DAYS} days of this day"


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _copies(new: dict, old: dict) -> bool:
    days = _date(new.get("report_date")), _date(old.get("report_date"))
    return (abs(new["eps_reported"]) >= COPY_EPS and new["eps_reported"] == old["eps_reported"]
            and new.get("eps_estimate") is not None and new["eps_estimate"] == old.get("eps_estimate")
            and None not in days and abs((days[0] - days[1]).days) < COPY_DAYS)


def believable(rows) -> list[dict]:
    """One company's ``earnings_reported`` rows without the results that cannot be right, in their own order. A result whose estimate
    is on another basis stays, without estimate and surprise, and its ``doubt`` says why."""
    rows = list(rows or ())
    known = sorted((r for r in rows if r.get("eps_reported") is not None), key=lambda r: str(r.get("period_end")), reverse=True)
    wrong = {id(r) for r in known if r["eps_reported"] == 0 and abs(r.get("eps_estimate") or 0) >= ZERO_ESTIMATE}
    for new, old in zip(known, known[1:]):
        if _copies(new, old):
            wrong |= {id(new), id(old)}
    times = {id(r): r["eps_estimate"] / r["eps_reported"] for r in known[:QUARTERS]
             if r["eps_reported"] and abs(r.get("eps_estimate") or 0) >= BASIS_EPS}
    limit = BASIS_OFTEN if sum(t >= BASIS_OFTEN for t in times.values()) >= BASIS_QUARTERS else BASIS_ONCE
    return [{**r, "eps_estimate": None, "surprise_pct": None, "doubt": BASIS_NOTE} if times.get(id(r), 0) >= limit else r
            for r in rows if id(r) not in wrong]


def mark_unfiled(quarters: list[dict], filed, today: date) -> list[dict]:
    """``quarters`` (``store_reads.beat_history``) with ``unfiled`` on each whose report day has no filing of the company near it.
    ``filed`` holds the days of its filings that come with a report (``stored_inputs.filing_days``); None marks nothing, and
    neither does a day before the first of them or too new for its filing."""
    if not filed:
        return quarters
    span = timedelta(days=FILING_DAYS)

    def bare(day: date | None) -> bool:
        return day is not None and min(filed) + span < day < today - span and all(abs(day - f) > span for f in filed)
    return [{**q, "unfiled": True} if bare(_date(q.get("report_date"))) else q for q in quarters]
