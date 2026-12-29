"""Figures a report gives a thousand or a million times too small or too large (#3092).

A report now and then tags a table in the wrong unit: Spirit AeroSystems' 10-K of 2012 its whole statements in millions
of millions (net income of 192.4 dollars), Allakos' last 10-K/A the profits of its pay table in thousands. The newest
report wins, so the wrong figure was served although an older report has the right one.

Two reports that give one period the same number in two units prove that one of them is wrong. ``_right`` says
which one, by the size of the tag's other periods and by the rounding: 138,389 dollars in a report that has all else in
round thousands is 138,389 thousand. A report wrong for ``PROVEN`` figures and right for hardly any is wrong for the
rest too, also for its new periods, which no other report repeats yet (Universe Pharmaceuticals' year 2025: a revenue of 17.9 m,
not 17.9 bn). A wrong fact is left out where a report of the same form has the right figure, else put right (a year's
sheet that only later 10-Qs repeat). Where none of this is clear, both stay.
Money and per-share figures are judged apart. Share counts have a rule of their own (``facts._share_units``).
"""
from __future__ import annotations

from collections import Counter, defaultdict

from ....core.providers import sec_edgar

SCALES = (1e3, 1e6)
#: At least this many other periods tell the usual size, and this many times as many must say the one as the other.
OTHERS, CLEAR = 2, 2
#: This many wrong figures prove a whole report wrong, where at most a tenth as many are right.
PROVEN = 2
#: A report with more than this share of its figures in round thousands is one in thousands (EPS and rates are apart).
ROUNDED = 0.7


def _scale(a: float, b: float) -> float | None:
    """How many times too large ``a`` is, if ``b`` is the same number in another unit (below 1: too small)."""
    small, large = sorted((abs(a), abs(b)))
    for scale in SCALES:
        if small and abs(small * scale - large) <= min(scale / 2, large / 50):
            return scale if abs(a) == large else 1 / scale
    return None


def _right(spans: dict[tuple, list[dict]], span: tuple, a: float, b: float, rounded: set[str]) -> float | None:
    """Which of ``a`` and ``b`` is nearer in size to the tag's other periods, in the reports that give neither. Where
    those are few or do not agree (a filer that was wrong for years, too), the larger if only reports in round thousands
    give the smaller, itself no round thousand; also None where that and the size contradict each other."""
    small, large = sorted((a, b), key=abs)
    between = abs(a * b) ** 0.5
    votes = Counter(vote for other, items in spans.items() if other != span
                    for vote in {abs(f["val"]) > between for f in items
                                 if not any(f["accn"] == g["accn"] for g in spans[span] if g["val"] in (a, b))})
    usual = None
    if votes.total() >= OTHERS and max(votes[True], votes[False]) >= CLEAR * min(votes[True], votes[False]):
        usual = large if votes[True] > votes[False] else small
    given_by = {f["accn"] for f in spans[span] if f["val"] == small}
    if small % 1000 and given_by and given_by <= rounded:
        return None if usual == small else large
    return usual


def _judge(spans: dict[str, dict[tuple, list[dict]]]) -> dict[int, float | None]:
    """``{id of a wrong fact: the right figure, None where another report of its form has it}`` of one unit's facts."""
    rounds: dict[str, list[bool]] = defaultdict(list)
    for f in (f for of_tag in spans.values() for items in of_tag.values() for f in items):
        rounds[f["accn"]].append(f["val"] % 1000 == 0)
    rounded = {accn for accn, each in rounds.items() if sum(each) > ROUNDED * len(each)}
    disputed: list[tuple[list[dict], list[dict], float, bool]] = []     # who says a, who says b, a / b, b is right
    alone: list[tuple[str, tuple, dict]] = []
    lost, right = Counter(), Counter()
    for tag, of_tag in spans.items():
        for span, items in of_tag.items():
            says: dict[float, list[dict]] = defaultdict(list)
            for f in items:
                says[f["val"]].append(f)
            pairs = [(a, b, scale) for a in says for b in says if (scale := _scale(a, b))] if len(says) > 1 else []
            for a, b, scale in pairs:
                b_right = _right(of_tag, span, a, b, rounded) == b
                disputed.append((says[a], says[b], scale, b_right))
                if b_right:
                    lost.update((accn, scale) for accn in {f["accn"] for f in says[a]})
                    right.update({f["accn"] for f in says[b]})
            reports = {f["accn"] for f in items}
            if len(reports) == 1:
                alone.extend((tag, span, f) for f in items)
            elif not pairs:
                right.update(reports)
    off = {accn: scale for (accn, scale), n in lost.items() if n >= PROVEN and right[accn] * 10 <= n}
    out: dict[int, float | None] = {}
    for a, b, scale, b_right in disputed:
        a_off, b_off = (all(off.get(f["accn"]) == by for f in side) for side, by in ((a, scale), (b, 1 / scale)))
        if a_off or b_right and not b_off:
            out.update((id(f), None if any(g["form"][:4] == f["form"][:4] for g in b) else b[0]["val"]) for f in a)
    for tag, span, f in alone:
        if f["accn"] in off:
            val = round(f["val"] / off[f["accn"]], 6)
            if _right(spans[tag], span, f["val"], val, set()) != f["val"]:
                out[id(f)] = val
    return out


def right_units(facts: dict) -> dict:
    """``facts`` without the figures in a wrong unit; ``facts`` itself for a filer with none. The figures put right are
    named in ``computed_quarters``, so that a row says no report gave them."""
    computed = set()
    gaap = as_filed = sec_edgar._gaap(facts)
    for unit in ("USD", "USD/shares"):
        spans: dict[str, dict[tuple, list[dict]]] = {}
        for tag, body in gaap.items():
            for f in ((body or {}).get("units") or {}).get(unit) or []:
                if f.get("val") and f.get("end") and f.get("form") and "14" not in f["form"]:    # no proxy's pay table
                    spans.setdefault(tag, {}).setdefault((f.get("start"), f["end"]), []).append(f)
        wrong = _judge(spans)
        if not wrong:
            continue
        changed = {}
        for tag in spans:
            items = gaap[tag]["units"][unit]
            if any(id(f) in wrong for f in items):
                put_right = [{**f, "val": wrong[id(f)]} for f in items if wrong.get(id(f)) is not None]
                computed |= {(tag, f["accn"], f.get("start") or "", f["end"], f["val"]) for f in put_right}
                changed[tag] = {**gaap[tag], "units": {
                    **gaap[tag]["units"], unit: [f for f in items if id(f) not in wrong] + put_right}}
        gaap = {**gaap, **changed}
    if gaap is as_filed:
        return facts
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}, "computed_quarters": computed}
