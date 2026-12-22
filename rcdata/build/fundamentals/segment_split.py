"""Which rows of an annual report's product axis add up to the company's revenue (#2208).

The report tags several views of the same money on one axis: a parent beside its children (Product and Service beside
the lines they split into), or two breakdowns of the whole. The flat list then counts revenue twice. Nothing is
dropped here: every row gets a label, and a reader that wants a breakdown takes the rows labelled ``part``.

Measured 22 Dec 2026 on 2,359 company-years with a revenue: 1,997 have a set that adds up, 107 lists stay above it and
255 below. Of the 207 lists above it that no table explained, 126 were a filer whose segments are in its own currency
beside a revenue served in USD, so the two are compared in the segments' currency.

shortcut: a list that adds up is taken whole, so a parent and its child whose sum happens to be the revenue are both
``part`` (a child under 2 % of the revenue too, so the ``part`` rows can sum to 2 % above it); and one parent at most is
taken out by arithmetic, so a list with several (22 company-years) stays ``over``, and a real product that equals an
untagged elimination is taken for the parent. Upgrade all by keeping the linkbase's parent of each member, which needs
every stored report typed again.
"""
from __future__ import annotations

from ... import read

PART, OVERLAP, OVER, UNDER = "part", "overlap", "over", "under"
TOLERANCE = 0.02
#: A row taken out as the parent of the others must leave the revenue this closely: one row is found by arithmetic
#: alone, with no table that says so.
PARENT_TOLERANCE = 0.005


def _without_parent(rows: list[dict], total: float) -> list[dict] | None:
    """``rows`` without the one row whose removal leaves ``total``; None when no row, or more than one, does."""
    summed = sum(r["value"] for r in rows)
    parents = [r for r in rows if abs(summed - r["value"] - total) <= PARENT_TOLERANCE * total]
    return [r for r in rows if r is not parents[0]] if len(rows) > 2 and len(parents) == 1 else None


def split(rows: list[dict], total: float | None) -> list[str | None]:
    """One label per row of ``rows`` (one filing, one axis, ``segment`` unique), against ``total``, the revenue of the
    same period in the rows' currency; every label None without a ``total`` to compare with.

    ``part``: the row belongs to the set that adds up to the revenue. ``overlap``: it is the same money seen another
    way. When no set adds up, every row says on which side the whole list misses: ``over`` or ``under`` (a report
    often tags only some of its products). The set is the whole list, else the biggest set of two or more members one
    table declares (``read.segment_sets``), else a list (whole or one table's) without its one parent row, else the
    one row that is the revenue itself and stands alone in its table."""
    if not total or total <= 0:
        return [None] * len(rows)
    summed = sum(r["value"] for r in rows)
    if abs(summed - total) <= TOLERANCE * total:
        return [PART] * len(rows)
    sets = [s["members"] for s in read.segment_sets(rows, total, TOLERANCE)]
    tables = {t: [r for r in rows if t in (r["report_tables"] or ())] for r in rows for t in r["report_tables"] or ()}
    left = [k for k in (_without_parent(p, total) for p in [rows, *(tables[t] for t in sorted(tables))]) if k]
    chosen = next((s for s in sets if len(s) > 1), None) or \
        [r["segment"] for r in max(left, key=len, default=[])] or next(iter(sets), None)
    if chosen is None:
        return [OVER if summed > total else UNDER] * len(rows)
    return [PART if r["segment"] in chosen else OVERLAP for r in rows]
