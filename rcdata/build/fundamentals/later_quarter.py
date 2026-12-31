"""A quarter that a later report gives anew under another tag, where that figure alone makes the four quarters the year
(#3300).

A field is read tag by tag, so a later report's figure under a tag further down never meets the older one: Kinetik's
10-Q has 233.559 m under ``NetIncomeLoss`` for March 2024, and the next year's 11.55 m only under the line its earnings
per share stand on. Three quarters and the year stand; the fourth is the year less those three in one of the two alone.
The later figure is then set under the served tag as well, and the reading by filing date does the rest.

A quarter two years hold, after a merger or a moved year end, says nothing.

A quarter restated while its year still stands as first filed is the other way round: its newest figure is the one that
does not make the year. So only a figure filed after every report of the served one counts.
"""
from __future__ import annotations

from datetime import date

from ....core.providers import sec_edgar

FIELDS = ("revenue", "gross_profit", "cost_of_revenue", "ebit", "pretax_income", "net_income")
PART = {"CostOfGoodsSold", "CostOfServices"}      # often one half of the cost (Verizon, T-Mobile), so no proof
APART, SAME = 0.01, 0.001      # of the year: the quarters do not make it; of the quarter: the figure is the rest


def _months(f: dict) -> int | None:
    return sec_edgar._months_of(sec_edgar._span_days(f.get("start") or "", f["end"]) or 0)


def with_later_figures(facts: dict, annual: list[dict], quarterly: list[dict]) -> dict | None:
    """``facts`` with those figures under the served tag; None where there is none. ``annual`` and ``quarterly`` are
    the records read from ``facts``."""
    gaap = sec_edgar._gaap(facts)
    found: dict[str, list[dict]] = {}
    for field in FIELDS:
        tags = [tag for tag in sec_edgar.CONCEPTS[field][0] if tag not in PART]
        quarters = [(date.fromisoformat(q["period"]), q[field]) for q in quarterly if q.get(field) is not None]
        ends = [date.fromisoformat(d) for y in annual if y.get(field) is not None
                if (d := (y.get("period_ends") or {}).get(field))]
        spans: dict[str, list[tuple[str, dict]]] = {}      # a quarter's last day -> its figures
        for year in annual:
            whole, end = year.get(field), (year.get("period_ends") or {}).get(field)
            row = [(e, v) for e, v in quarters if end and 0 <= (date.fromisoformat(end) - e).days < 290]
            rest = (whole or 0) - sum(v for _, v in row)
            if not whole or len(row) != 4 or abs(rest) <= APART * abs(whole):
                continue
            if not spans:
                for tag in (*tags, *(sec_edgar._EPS_LINES if field == "net_income" else ())):
                    for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
                        if f.get("start") and f.get("val") is not None and _months(f) == 3:
                            spans.setdefault(f["end"], []).append((tag, f))
            fits = []
            for day, served in row:
                if sum(0 <= (e - day).days < 290 for e in ends) > 1:
                    continue        # two companies' years hold it (Riley and Tengasco, December 2019)
                given = spans.get(day.isoformat()) or []
                as_served = [(tag, f) for tag, f in given if f["val"] == served]
                right = [f for _, f in given if abs(f["val"] - served - rest) <= SAME * abs(served + rest)]
                newest = max(right, key=lambda f: f.get("filed") or "", default=None)
                last_served = max((f.get("filed") or "" for _, f in as_served), default=None)
                if newest and last_served is not None and (newest.get("filed") or "") > last_served:
                    fits.append((next((t for t, _ in as_served if t in tags), tags[0]), newest))
            if len(fits) == 1:
                found.setdefault(fits[0][0], []).append(fits[0][1])
    if not found:
        return None
    changed = {tag: {**(gaap.get(tag) or {}), "units": {**((gaap.get(tag) or {}).get("units") or {}), "USD": [
        *(((gaap.get(tag) or {}).get("units") or {}).get("USD") or []), *new]}} for tag, new in found.items()}
    return {**facts, "facts": {**facts["facts"], "us-gaap": {**gaap, **changed}}}
