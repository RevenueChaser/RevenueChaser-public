"""The reports of a company under hyperinflation accounting, read for the turn into USD (#2974).

IAS 29: every figure of the report, flows too, is in the money of the report's last day, and the years beside the
newest are restated to it. IAS 21 paragraph 42: such a report goes to a stable currency whole at the closing rate of
that day, and a year keeps the figure its own report gave. Converted by the rule for every other filer, a restated year
met its own year's far higher rate: Grupo Galicia's assets of 2022 came to three times what its report of 2022 says.

``own_reports`` therefore takes each year from its own report and notes that report's last day on it (``rate_day``, read
by ``facts._in_usd``). A year with no report of its own under these rules goes out: its money is not known. A report that gives its own year again in later money (Telecom Argentina's 6-K of February 2026)
is only a later report of that year.

The currency alone does not tell: YPF reported in pesos without restating. The proof is in the figures: a later report
gives the balances of one day all larger by one factor.
"""
from __future__ import annotations

from statistics import median

#: The currencies, with the first period end their reports are restated for.
SINCE = {"ARS": "2018-07-01", "TRY": "2022-04-01"}
#: A price step: the balances of one day are larger by at least this in the next report (inflation of a year).
YEAR_STEP = 1.1
#: The same for a report that gives its own day again: more than this is later money (inflation of a quarter).
LATER_MONEY = 1.01
#: At least this many balances are compared, and at least half of them agree on the factor within ``SAME``.
BALANCES = 5
SAME = 0.01


def _items(branch: dict, cur: str):
    """Every ``(concept, unit, fact)`` of ``branch`` in ``cur``, per share too."""
    for concept, body in branch.items():
        for unit, facts in ((body or {}).get("units") or {}).items():
            if unit.partition("/")[0] == cur:
                yield from ((concept, unit, f) for f in facts or [])


def _step(old: dict, new: dict) -> float | None:
    """The one factor between two reports' balances of a day, or None."""
    ratios = [new[c] / old[c] for c in old.keys() & new.keys() if old[c]]
    if len(ratios) < BALANCES:
        return None
    mid = median(ratios)
    return mid if 2 * sum(abs(r - mid) <= SAME * abs(mid) for r in ratios) >= len(ratios) else None


def _reports(branch: dict, cur: str) -> tuple[dict[str, str], dict[str, tuple[int, float]], dict[str, tuple[int, float]],
                                              dict[str, str]]:
    """The restating reports in ``cur``: ``{accession: its last day}``, ``{accession: price level of its money}``,
    ``{day: price level of that day}``, and ``{accession: its last day}`` of the reports too short to tell their money.
    Levels are chained over the days two reports share. A level is ``(chain, level)``: a report that shares no day with
    the ones before it (a missing year) starts a chain of its own, and levels compare only inside one. Empty when the
    company never restates."""
    balances: dict[str, dict[str, dict]] = {}
    filed: dict[str, tuple[str, str]] = {}
    short: dict[str, str] = {}
    for concept, _, f in _items(branch, cur):
        accn, end = f.get("accn"), f.get("end")
        if accn and end and SINCE[cur] <= end <= (f.get("filed") or ""):       # a later day is a schedule's
            short[accn] = max(short.get(accn, ""), end)
        if accn and end and not f.get("start") and isinstance(f.get("val"), (int, float)):
            balances.setdefault(accn, {}).setdefault(end, {})[concept] = f["val"]
            filed[accn] = (f.get("filed") or "", accn)
    days: dict[str, str] = {}
    money: dict[str, tuple[int, float]] = {}
    levels: dict[str, tuple[int, float]] = {}
    first: dict[str, dict] = {}                 # a day's balances in the report of that day
    proven = False
    for accn in sorted(balances, key=filed.get):
        sheets = balances[accn]
        steps = {day: _step(first[day], sheet) for day, sheet in sheets.items() if day in first}
        proven |= any((step or 0) >= YEAR_STEP for step in steps.values())
        full = [day for day, sheet in sheets.items() if len(sheet) >= BALANCES]
        if not full:
            continue
        short.pop(accn, None)
        day = max(full)                         # not the newest day: that can be a note on what came after
        if day >= SINCE[cur]:
            days[accn] = day
            known = max((d for d, step in steps.items() if step and d in levels), default=None)
            chain, level = levels[known] if known else (len(money), 1.0)
            money[accn] = chain, level * (steps[known] if known else 1.0)
            if day not in first:
                levels[day] = money[accn]
        first.setdefault(day, sheets[day])
    return (days, money, levels, short) if proven else ({}, {}, {}, {})


def _own_years(items: list[dict], days: dict, money: dict, levels: dict, short: dict) -> list[dict]:
    """One tag's facts: each year as its own report gave it, or as a later one does, in the money of that year, where
    the own report lacks the figure (Cresud's owners' profit of 2022) or is a thousandfold off the newest
    (Transportadora de Gas del Sur's of 2019, 12.8 million for 12.8 billion). A report too short to tell its money (a
    20-F/A of a few lines) gives only what no other report does, and only of its own last day: a year before it is in
    later money."""
    out, own, others = [], {}, {}
    for f in items:
        accn, end = f.get("accn"), f.get("end") or ""
        day = days.get(accn)
        if end < short.get(accn, ""):
            continue
        if day is None or end > day:
            out.append(f)
            continue
        (chain, level), (of, then) = money[accn], levels.get(end, (None, 1.0))
        step = level / then if chain == of else None
        if end == day and (step is None or step <= LATER_MONEY):
            own.setdefault((f.get("start"), end), []).append({**f, "rate_day": day})
        elif step and isinstance(f.get("val"), (int, float)):
            others.setdefault((f.get("start"), end), []).append({**f, "val": f["val"] / step, "rate_day": end})
    for span, later_facts in others.items():
        later_facts.sort(key=lambda f: f.get("filed") or "")
        held, newest = own.get(span), later_facts[-1]["val"]
        if not held:
            own[span] = later_facts[:1]
        elif newest and any(abs((f.get("val") or 0) * k / newest - 1) <= SAME for f in held for k in (1e3, 1e-3)):
            own[span] = later_facts[-1:]
    return [f for f in out if (f.get("start"), f.get("end") or "") not in own] + [f for facts in own.values() for f in facts]


def own_reports(facts: dict) -> dict:
    """``facts`` with each restating report's figures of its own period only, marked with its last day; ``facts``
    itself for every other company."""
    branches = facts.get("facts") or {}
    ifrs = branches.get("ifrs-full") or {}
    used = {unit.partition("/")[0] for body in ifrs.values() for unit in (body or {}).get("units") or {}}
    for cur in SINCE.keys() & used:
        reports = _reports(ifrs, cur)
        if reports[0]:
            ifrs = {concept: {**(body or {}), "units": {
                unit: _own_years(items or [], *reports) if unit.partition("/")[0] == cur else items
                for unit, items in ((body or {}).get("units") or {}).items()}} for concept, body in ifrs.items()}
            facts = {**facts, "facts": {**branches, "ifrs-full": ifrs}}
    return facts
