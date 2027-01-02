"""A quarter that a later report gives anew under another tag, where that figure alone makes the four quarters the year
(#3300).

A field is read tag by tag, so a later report's figure under a tag further down never meets the older one: Kinetik's
10-Q has 233.559 m under ``NetIncomeLoss`` for March 2024, and the next year's 11.55 m only under the line its earnings
per share stand on. Three quarters and the year stand; the fourth is the year less those three in one of the two alone.
The later figure is then set under the served tag as well, and the reading by filing date does the rest. That second
reading stands only where the four now make the year and nothing else that was served moved or went (``holds``).

A quarter two years hold, after a merger or a moved year end, says nothing.

A quarter restated while its year still stands as first filed is the other way round: its newest figure is the one that
does not make the year. So only a figure filed after every report of the served one counts.
"""
from __future__ import annotations

from datetime import date
from typing import NamedTuple

from ....core.providers import sec_edgar

FIELDS = ("revenue", "cost_of_revenue", "net_income")
PART = {"CostOfGoodsSold", "CostOfServices"}      # often one half of the cost (Verizon, T-Mobile), so no proof
APART, SAME = 0.01, 0.001      # of the year: the quarters do not make it; of the quarter: the figure is the rest


def _months(f: dict) -> int | None:
    return sec_edgar._months_of(sec_edgar._span_days(f.get("start") or "", f["end"]) or 0)


class Later(NamedTuple):
    field: str
    tag: str        # the served one
    fact: dict      # the later report's
    year_end: str
    whole: float


def _year(quarterly: list[dict], field: str, end: str) -> list[tuple[date, float]]:
    return [(day, q[field]) for q in quarterly if q.get(field) is not None
            and 0 <= (date.fromisoformat(end) - (day := date.fromisoformat(q["period"]))).days < 290]


def later_figures(facts: dict, annual: list[dict], quarterly: list[dict]) -> list[Later]:
    """Those figures; ``annual`` and ``quarterly`` are the records read from ``facts``."""
    gaap = sec_edgar._gaap(facts)
    found: list[Later] = []
    for field in FIELDS:
        tags = [tag for tag in sec_edgar.CONCEPTS[field][0] if tag not in PART]
        ends = [date.fromisoformat(d) for y in annual if y.get(field) is not None
                if (d := (y.get("period_ends") or {}).get(field))]
        spans: dict[str, list[tuple[str, dict]]] = {}      # a quarter's last day -> its figures
        for year in annual:
            whole, end = year.get(field), (year.get("period_ends") or {}).get(field)
            row = _year(quarterly, field, end) if end else []
            rest = (whole or 0) - sum(v for _, v in row)
            if not whole or len(row) != 4 or abs(rest) <= APART * abs(whole):
                continue
            if not spans:
                also = (*sec_edgar._EPS_LINES, sec_edgar._MINORITY_PART) if field == "net_income" else ()
                for tag in (*tags, *also):
                    for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
                        if f.get("start") and f.get("val") is not None and _months(f) == 3 and (
                                "14A" not in (f.get("form") or "")):
                            spans.setdefault(f["end"], []).append((tag, f))
            fits = []
            for day, served in row:
                if sum(0 <= (e - day).days < 290 for e in ends) > 1:
                    continue        # two companies' years hold it (Riley and Tengasco, December 2019)
                given = spans.get(day.isoformat()) or []
                minority = [f["val"] for tag, f in given if tag == sec_edgar._MINORITY_PART]
                given = [(tag, f) for tag, f in given if tag != sec_edgar._MINORITY_PART]
                as_served = [(tag, f) for tag, f in given if f["val"] == served]
                right = [f for _, f in given if abs(f["val"] - served - rest) <= SAME * abs(served + rest)]
                last_served = max((f.get("filed") or "" for _, f in as_served), default=None)
                newest = max(right, key=lambda f: f.get("filed") or "", default=None)
                if newest is None or last_served is None or (newest.get("filed") or "") <= last_served:
                    continue
                # Apart by the minority owners' part, it is the group's profit (Permian, June 2019). A thousand times
                # smaller, it lost its unit, and the last quarter was counted from it (American Realty, March 2012).
                apart = [abs(newest["val"] - served - part) for part in minority]
                apart += [abs(newest["val"] * unit - served) for unit in (1e3, 1e6)]
                if min(apart) > SAME * abs(served):
                    tag = next((t for t, _ in as_served if t in tags), tags[0])
                    fits.append(Later(field, tag, newest, end, whole))
            if len(fits) == 1:
                found += fits
    return found


def with_figure(facts: dict, later: Later) -> dict:
    gaap = sec_edgar._gaap(facts)
    body = gaap.get(later.tag) or {}
    units = body.get("units") or {}
    return {**facts, "facts": {**facts["facts"], "us-gaap": {**gaap, later.tag: {
        **body, "units": {**units, "USD": [*(units.get("USD") or []), later.fact]}}}}}


def holds(later: Later, before: tuple[list[dict], list[dict]], after: tuple[list[dict], list[dict]]) -> bool:
    """Whether the second reading (its years and quarters) has the four make the year, and else all that the first one
    has. The gross profit of the quarter itself may move: it is counted from the revenue and the cost."""
    row = _year(after[1], later.field, later.year_end)
    if len(row) != 4 or abs(later.whole - sum(v for _, v in row)) > APART * abs(later.whole):
        return False
    own = {(later.fact["end"], field) for field in (later.field, "gross_profit")}
    for (old, new), key in zip(zip(before, after), ("fiscal_year", "period")):
        now = {rec[key]: rec for rec in new}
        for rec in old:
            for field in sec_edgar.CONCEPTS:
                was, value = rec.get(field), (now.get(rec[key]) or {}).get(field)
                if was is not None and (rec[key], field) not in own and (
                        value is None or abs(value - was) > SAME * abs(was)):
                    return False
    return True
