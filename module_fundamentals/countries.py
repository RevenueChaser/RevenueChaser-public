"""Revenue by country on the Fundamentals card (#1351; mock approved by avo 26 Nov 2026 10:40 Amsterdam).

Per company, its newest annual report's geographic revenue (``segment_revenue``, ``source = 'sec/filings'``), one
row per area, the biggest first, and beside each country Compustat's figure for the same country and fiscal year
(``wrds/segments``, a segment ``seg_geo`` gives exactly one country, served as ``country:XX``). avo's decisions of
26 Nov 2026 on the issue: a second series shown beside ours (1), one summary row instead of a build issue per
company (2).

What a row says (``kind``):

- ``agree``: Compustat's figure is within :data:`BAND` (2 %) of ours.
- ``differ``: both figures exist and are further apart; ``diff`` is ours over Compustat's, less one.
- ``no_compustat``: a country of ours with no single-country Compustat row of that year (Compustat files that money
  under a region code or a segment spanning several areas).
- ``region``: a region of ours (``srt:EuropeMember``, ``us-gaap:NonUsMember``...). Not compared yet: Compustat keeps
  most regional money under its own region codes, and mapping those to our labels is avo's open decision (the
  7 Dec 2026 measurement on #1351: summing Compustat's countries into M49 regions gave a median of 1.17).
- ``state``: a US state (``stpr:XX``), part of the United States.
- ``no_peer``: the filer's own member (``eeft:OtherCountriesMember``): no Compustat row can ever match it.

**Display only.** Nothing here is scored, ranked, bucketed or frozen. Read-only store reads, no network call; a
company the store cannot answer for gets no ``countries`` key.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import regions

#: Two figures agree when they are this close, over the larger one (the 2 % band of the #1351 measurement).
BAND = 0.02
#: A Compustat fiscal year pairs with the annual report's when the period ends are this many days apart or fewer
#: (``wrds_fund.PERIOD_DAYS``, the fundamentals check's own pairing).
PERIOD_DAYS = 7
OURS, COMPUSTAT = "sec/filings", "wrds/segments"
COUNTRY, STATE = "country:", "stpr:"
#: The order of the summary's "not compared" reasons, as the card prints them.
NOT_COMPARED = ("no_compustat", "region", "state", "no_peer")
CHUNK = 2000


def _day(v) -> date | None:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _kind_of(member: str) -> str:
    if member.startswith(COUNTRY):
        return "country"
    if member.startswith(STATE):
        return "state"
    if member in regions.PLAIN or member in regions.CONVENTIONS or member in (regions.NON_US, regions.EUROPEAN_UNION):
        return "region"
    return "no_peer"


def company(rows: list[dict]) -> dict | None:
    """One company's country block from its geographic ``segment_revenue`` rows (both sources), or None when its
    annual report has no geographic row. ``{period_end, unit, rows, summary}``; ``rows`` are ours, biggest first,
    each ``{label, member, value, compustat, diff, kind}``."""
    ours = [r for r in rows if r.get("source") == OURS and r.get("value") is not None and _day(r.get("period_end"))]
    if not ours:
        return None
    end = max(_day(r["period_end"]) for r in ours)
    ours = [r for r in ours if _day(r["period_end"]) == end]
    theirs: dict[str, float] = {}
    for r in rows:
        day, member = _day(r.get("period_end")), str(r.get("member") or "")
        if (r.get("source") == COMPUSTAT and day and abs((day - end).days) <= PERIOD_DAYS
                and member.startswith(COUNTRY) and r.get("value") is not None):
            theirs[member] = theirs.get(member, 0.0) + float(r["value"])
    out, summary = [], {"areas": 0, "compared": 0, "agree": 0, **{k: 0 for k in NOT_COMPARED}}
    for r in sorted(ours, key=lambda x: (-float(x["value"]), str(x.get("member") or ""))):
        member = str(r.get("member") or "")
        value = float(r["value"])
        kind, cs, diff = _kind_of(member), None, None
        if kind == "country":
            cs = theirs.get(member)
            if cs is None:
                kind = "no_compustat"
            else:
                top = max(abs(value), abs(cs))
                kind = "agree" if top == 0 or abs(value - cs) <= BAND * top else "differ"
                diff = None if cs == 0 else value / cs - 1
        summary["areas"] += 1
        if kind in ("agree", "differ"):
            summary["compared"] += 1
            summary["agree"] += kind == "agree"
        else:
            summary[kind] += 1
        out.append({"label": r.get("segment") or member, "member": member, "value": value, "compustat": cs,
                    "diff": diff, "kind": kind})
    return {"period_end": end.isoformat(), "unit": ours[0].get("unit") or "USD", "rows": out, "summary": summary}


def country_revenue(tickers, *, rows: list[dict] | None = None, cik_of: dict[str, str] | None = None) -> dict:
    """``{ticker: block}`` (:func:`company`) for the tickers whose newest annual report has a geographic row.
    ``rows`` (``segment_revenue`` rows) and ``cik_of`` (ticker -> CIK) replace the store reads in a test."""
    wanted = list(dict.fromkeys(t for t in (tickers or []) if t))
    if not wanted:
        return {}
    from revenuechaser.rcdata import read as rc_read
    if cik_of is None:
        cik_of = {}
        for i in range(0, len(wanted), CHUNK):
            for row in rc_read.fundamental_companies(wanted[i:i + CHUNK]):
                if row.get("ticker") and row.get("cik"):
                    cik_of[row["ticker"]] = rc_read._cik(row["cik"])
    ciks = sorted(set(cik_of.values()))
    if rows is None:
        rows = []
        for i in range(0, len(ciks), CHUNK):
            rows += rc_read.segments_many(ciks[i:i + CHUNK], axis="geographic")
    by_cik: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("axis", "geographic") == "geographic":
            by_cik.setdefault(str(r.get("cik")), []).append(r)
    out = {}
    for ticker in wanted:
        cik = cik_of.get(ticker)
        block = company(by_cik.get(cik, [])) if cik else None
        if block:
            out[ticker] = block
    return out


def board_summary(blocks: dict) -> dict:
    """The one summary row over every card (avo's decision 2): companies, areas, countries compared, within the
    band, and the areas not compared by reason."""
    total = {"companies": len(blocks), "areas": 0, "compared": 0, "agree": 0, **{k: 0 for k in NOT_COMPARED}}
    for block in blocks.values():
        for k, v in block["summary"].items():
            total[k] = total.get(k, 0) + v
    return total
