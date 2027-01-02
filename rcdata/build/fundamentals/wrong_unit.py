"""Figures a report gives a thousand or a million times too small or too large (#3092).

A report now and then tags a table in the wrong unit: Spirit AeroSystems' 10-K of 2012 its whole statements in millions
of millions (net income of 192.4 dollars), Allakos' last 10-K/A the profits of its pay table in thousands. The newest
report wins, so the wrong figure was served although an older report has the right one.

Two reports that give one period the same number in two units prove that one of them is wrong. A report's own profit
says best which one: earnings per share times the shares on the cover, neither of them a sum of money (``_shown``). Else
``_right`` does, by the size of the tag's other periods and by the rounding: 138,389 dollars in a report that has all
else in round thousands is 138,389 thousand. The old years of a filer that was wrong for years outnumber its first right
report, so a newest report that agrees with no other one stays unless some report is shown right.
A report wrong for ``PROVEN`` figures and right for hardly any is wrong for the rest too, also for its new periods,
which no other report repeats yet (Universe Pharmaceuticals' year 2025: a revenue of 17.9 m, not 17.9 bn); a line whose
usual size nothing tells follows only where the profit says so too, or ``WHOLE`` figures are wrong. A wrong fact is left
out where a report of the same form has the right figure, else put right (a year's sheet that only later 10-Qs repeat).
Where none of this is clear, both stay. A reverse split of 1 for 1,000 is no wrong unit: the shares tell.
Money and per-share figures are judged apart. Share counts have a rule of their own (``facts._share_units``).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import median

from ....core.providers import sec_edgar

SCALES = (1e3, 1e6)
#: At least this many other periods tell the usual size, and this many times as many must say the one as the other.
OTHERS, CLEAR = 2, 2
#: This many wrong figures prove a whole report wrong, where at most a tenth as many are right.
PROVEN = 2
#: And this many prove that its other lines are wrong too, where nothing tells their usual size.
WHOLE = 20
#: A report with more than this share of its figures in round thousands is one in thousands (EPS and rates are apart).
ROUNDED = 0.7
#: What a report's own profit is held against: its EPS times the shares on its cover, right within this many times.
PROFITS = ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")
EPS = ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic")
NEAR = 8
#: A reverse split makes the EPS larger and the shares as many times fewer, give or take the shares sold since.
SPLIT = 30
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
          "WeightedAverageNumberOfSharesOutstandingBasic")


def _scale(a: float, b: float) -> float | None:
    """How many times too large ``a`` is, if ``b`` is the same number in another unit (below 1: too small)."""
    small, large = sorted((abs(a), abs(b)))
    for scale in SCALES:
        if small and abs(small * scale - large) <= min(scale / 2, large / 50):
            return scale if abs(a) == large else 1 / scale
    return None


def _shown(facts: dict) -> tuple[dict[str, float], dict]:
    """``({accn: how many times too large its own profit is}, shares)``. The first by its earnings per share times the
    shares on its cover, 1.0 where they agree: a filer wrong for years is known by this alone. A report whose
    profit is near none of the scales (939 companies have one) is not in it: that tells no unit. ``shares``: those of the
    cover by ``accn``, the average ones by ``(accn, start, end)``."""
    def of(tags: tuple[str, ...], unit: str, taxonomy: str = "us-gaap") -> list[dict]:
        body = (facts.get("facts") or {}).get(taxonomy) or {}
        return [f for tag in tags for f in ((body.get(tag) or {}).get("units") or {}).get(unit) or []
                if f.get("val") and f.get("accn")]

    cover: dict[str, float] = {}
    for f in of(("EntityCommonStockSharesOutstanding",), "shares", "dei"):
        if f["val"] > 0:
            cover[f["accn"]] = max(cover.get(f["accn"], 0), f["val"])
    eps = {(f["accn"], f.get("start"), f.get("end")): f["val"] for f in of(EPS, "USD/shares")}
    ratios: dict[str, list[float]] = defaultdict(list)
    for f in of(PROFITS, "USD"):
        if f["accn"] in cover and (each := eps.get((f["accn"], f.get("start"), f.get("end")))):
            ratios[f["accn"]].append(abs(f["val"] / each / cover[f["accn"]]))
    average: dict[tuple, float] = {(f["accn"], f.get("start"), f.get("end")): f["val"]
                                   for f in of(SHARES, "shares") if f["val"] > 0}
    most: dict[str, float] = {}
    for (accn, *_), count in average.items():
        most[accn] = max(most.get(accn, 0), count)
    # An average filed in thousands beside a cover in shares (BioCryst's 10-Qs of 2021) would look like a split.
    in_shares = {accn: next((by for by in SCALES if by / SPLIT < cover.get(accn, 0) / count < by * SPLIT), 1)
                 for accn, count in most.items()}
    return {accn: by for accn, found in ratios.items() for by in (1.0, *SCALES, *(1 / scale for scale in SCALES))
            if by / NEAR < median(found) < by * NEAR}, {
        **cover, **{span: count * in_shares[span[0]] for span, count in average.items()}}


def _right(spans: dict[tuple, list[dict]], span: tuple, a: float, b: float, rounded: set[str],
           off: dict[str, float]) -> float | None:
    """Which of ``a`` and ``b`` is nearer in size to the tag's other periods, in the reports that give neither and are
    not ``off``. Where those are few or do not agree, the larger if only reports in round thousands give the smaller,
    itself no round thousand; also None where that and the size contradict each other."""
    small, large = sorted((a, b), key=abs)
    between = abs(a * b) ** 0.5
    votes = Counter(vote for other, items in spans.items() if other != span
                    for vote in {abs(f["val"]) > between for f in items if f["accn"] not in off
                                 and not any(f["accn"] == g["accn"] for g in spans[span] if g["val"] in (a, b))})
    usual = None
    if votes.total() >= OTHERS and max(votes[True], votes[False]) >= CLEAR * min(votes[True], votes[False]):
        usual = large if votes[True] > votes[False] else small
    given_by = {f["accn"] for f in spans[span] if f["val"] == small}
    if small % 1000 and given_by and given_by <= rounded:
        return None if usual == small else large
    return usual


def _judge(spans: dict[str, dict[tuple, list[dict]]], shown: dict[str, float],
           shares: dict) -> dict[int, float | None]:
    """``{id of a wrong fact: the right figure, None where another report of its form has it}`` of one unit's facts.
    ``shares`` (``_shown``) for per-share figures only."""
    rounds: dict[str, list[bool]] = defaultdict(list)
    for f in (f for of_tag in spans.values() for items in of_tag.values() for f in items):
        rounds[f["accn"]].append(f["val"] % 1000 == 0)
    rounded = {accn for accn, each in rounds.items() if sum(each) > ROUNDED * len(each)}

    def split(span: tuple, a: list[dict], b: list[dict], scale: float) -> bool | None:
        """Whether a reverse split stands between the two; None where no share counts tell."""
        said = [x * scale / y for f in a for g in b for x, y in (
            [shares.get((h["accn"], *span)) for h in (f, g)], [shares.get(h["accn"]) for h in (f, g)]) if x and y]
        return 1 / SPLIT < said[0] < SPLIT if said else None

    disputed: list[tuple] = []       # tag, span, who says a, who says b, a / b, no split
    alone: list[tuple[str, tuple, dict]] = []
    clash, right = Counter(), Counter()
    for tag, of_tag in spans.items():
        for span, items in of_tag.items():
            says: dict[float, list[dict]] = defaultdict(list)
            for f in items:
                says[f["val"]].append(f)
            units = [(says[a], says[b], scale) for a in says for b in says if (scale := _scale(a, b))] if len(says) > 1 else []
            # One report's own two values, a table in thousands beside the statement, prove nothing.
            of_two = [unit for unit in units if len({f["accn"] for f in unit[0] + unit[1]}) > 1]
            pairs = [(a, b, scale, by_split is False) for a, b, scale in of_two
                     if not (by_split := split(span, a, b, scale))]
            for a, b, scale, no_split in pairs:
                disputed.append((tag, span, a, b, scale, no_split))
                clash.update((accn, scale) for accn in {f["accn"] for f in a})
            reports = {f["accn"] for f in items}
            if len(reports) == 1:
                alone.extend((tag, span, f) for f in items if not units)
            elif not pairs and of_two == units:
                in_unit = Counter(shown.get(accn) for accn in reports)
                right.update(accn for accn in reports       # two in the same wrong unit do not make each other right
                             if shown.get(accn) in (1, None) or in_unit[shown[accn]] < len(reports))
    # Its own profit alone is no proof: a wrong share count or EPS shows the same.
    off = {accn: scale for (accn, scale), n in clash.items()
           if n >= PROVEN and shown.get(accn) == scale and right[accn] * 10 <= n}

    def proven(one: list[dict], other: list[dict], scale: float) -> bool:
        """A report with a wrong profit and some right tables is not ``off``, but it is the wrong one of these two."""
        return any(off.get(f["accn"]) == scale or shown.get(f["accn"]) == scale and clash[f["accn"], scale] >= PROVEN
                   and any(shown.get(g["accn"]) == 1 for g in other) for f in one)

    lost: Counter = Counter()
    vouched = set()      # wrong reports beside one with a right profit (or, for an EPS, the same shares)
    judged = []
    for tag, span, a, b, scale, no_split in disputed:
        a_off, b_off = proven(a, b, scale), proven(b, a, 1 / scale)
        b_right = a_off if a_off != b_off else (
            _right(spans[tag], span, a[0]["val"], b[0]["val"], rounded, off) == b[0]["val"]
            # The newest report, if it agrees with no other one, can be the first right one of a filer wrong for years.
            and (no_split or any(right[f["accn"]] for f in a) or any(shown.get(f["accn"]) == 1 for f in b)
                 or max(f["filed"] for f in b) > min(f["filed"] for f in a))
            # A fund's first 200,000 are small beside its later years: most reports, before and after the other, say so,
            # and next to all else in them is right (not so in a filer's that were in thousands).
            and not (len(a) > len(b) and min(f["filed"] for f in a) < min(f["filed"] for f in b)
                     and max(f["filed"] for f in b) < max(f["filed"] for f in a)
                     and (shares or all(right[f["accn"]] >= 10 * clash[f["accn"], scale] for f in a))))
        judged.append((a, b, scale, b_right))
        if b_right:
            lost.update((accn, scale) for accn in {f["accn"] for f in a if shown.get(f["accn"]) != 1})
            right.update({f["accn"] for f in b})
            if no_split or any(shown.get(f["accn"]) == 1 for f in b):
                vouched |= {f["accn"] for f in a}
    whole = {**{accn: scale for (accn, scale), n in lost.items() if n >= PROVEN and right[accn] * 10 <= n}, **off}
    out: dict[int, float | None] = {}
    for a, b, scale, b_right in judged:
        a_off, b_off = (all(whole.get(f["accn"]) == by for f in side) for side, by in ((a, scale), (b, 1 / scale)))
        if (a_off or b_right) and not b_off:
            out.update((id(f), None if any(g["form"][:4] == f["form"][:4] for g in b) else b[0]["val"]) for f in a)
    for tag, span, f in alone:
        if f["accn"] in whole:
            val = round(f["val"] / whole[f["accn"]], 6)
            usual = _right(spans[tag], span, f["val"], val, set(), off)
            if f["accn"] in off or clash[f["accn"], whole[f["accn"]]] >= WHOLE:
                told = usual != f["val"]
            else:
                told = usual == val and f["accn"] in vouched
            if told:
                out[id(f)] = val
    return out


def right_units(facts: dict) -> dict:
    """``facts`` without the figures in a wrong unit; ``facts`` itself for a filer with none. The figures put right are
    named in ``computed_quarters``, so that a row says no report gave them."""
    computed = set()
    gaap = as_filed = sec_edgar._gaap(facts)
    shown, cover = _shown(facts)
    for unit in ("USD", "USD/shares"):
        spans: dict[str, dict[tuple, list[dict]]] = {}
        for tag, body in gaap.items():
            for f in ((body or {}).get("units") or {}).get(unit) or []:     # no proxy: a pay table proves nothing
                if all(f.get(k) for k in ("val", "end", "accn", "form", "filed")) and "14" not in f["form"]:
                    spans.setdefault(tag, {}).setdefault((f.get("start"), f["end"]), []).append(f)
        # An EPS a thousand times too large makes the profit look as many times too small.
        wrong = (_judge(spans, shown, {}) if unit == "USD" else
                 _judge(spans, {accn: 1 / by for accn, by in shown.items()}, cover))
        if not wrong:
            continue
        changed = {}
        group = {(*span, wrong.get(id(f), f["val"])) for span, items in spans.get("ProfitLoss", {}).items() for f in items}
        for tag in spans:
            items = gaap[tag]["units"][unit]
            if any(id(f) in wrong for f in items):
                put_right = [{**f, "val": wrong[id(f)]} for f in items if wrong.get(id(f)) is not None]
                if tag == sec_edgar._MINORITY_PART:      # the whole profit under this tag too: nothing for the shareholders
                    put_right = [f for f in put_right if (f.get("start"), f["end"], f["val"]) not in group]
                computed |= {(tag, f["accn"], f.get("start") or "", f["end"], f["val"]) for f in put_right}
                changed[tag] = {**gaap[tag], "units": {
                    **gaap[tag]["units"], unit: [f for f in items if id(f) not in wrong] + put_right}}
        gaap = {**gaap, **changed}
    if gaap is as_filed:
        return facts
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}, "computed_quarters": computed}
