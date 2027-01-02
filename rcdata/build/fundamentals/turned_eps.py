"""A loss per share that a report files as a profit (#3369).

TMC's 10-K of 2025 has a net loss of 319.8 m and ``EarningsPerShareDiluted`` 0.83: the statement says "loss per share"
and the tag lost the minus. The other sign is right where the report proves it: its net income over its own share count
is that number, and no profit line of the period has the sign of the figure. The report's other losses follow.

A negative figure on a profit can be true (GCM Grosvenor's diluted loss beside a basic profit), or the profit is the
wrong one of the two (Kustom). It is turned only where the filer turns its losses too, and has hardly a sign right:
Ivanhoe Electric's one profit, of March 2026, is filed as -0.26.

A figure that is the report's own share count is no figure per share and is left out (#3324): Cheniere's 10-Q of March
2013 files 215,634,000 shares under the tag.
"""
from __future__ import annotations

from collections import defaultdict

from ....core.providers import sec_edgar
from .wrong_unit import EPS, PROFITS, SHARES

PRETAX = tuple(sec_edgar.CONCEPTS["pretax_income"][0])
IFRS_SHARES = ("AdjustedWeightedAverageShares", "WeightedAverageShares")
#: Only an investment company files this. Its EPS tag can hold the same income, and that can equal the loss by chance
#: (Steele Creek, March 2026: 0.15 beside a loss of 0.15), so its signs are left alone.
FUND = "InvestmentCompanyInvestmentIncomeLossPerShare"
#: Half a cent of rounding, and a preferred dividend beside the net income (DarioHealth: 3.4 %).
HALF_CENT, NEAR = 0.0051, 0.05
#: A figure per share of at least this much, and equal to a share count of its report, is that count.
COUNT = 1000


def right_signs(facts: dict, as_filed: dict) -> dict:
    """``facts`` with the turned figures put right; ``facts`` itself for a filer with none. Those put right are named in
    ``computed_quarters``, so that a row says no report gave them. ``as_filed``: an IFRS filer's share counts, which
    ``facts.as_gaap`` leaves out."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    if FUND in gaap:
        return facts
    ifrs = (as_filed.get("facts") or {}).get("ifrs-full") or {}

    def of(tag: str, unit: str, side: dict = gaap) -> list[dict]:
        return [f for f in ((side.get(tag) or {}).get("units") or {}).get(unit) or []
                if f.get("val") and all(f.get(k) for k in ("accn", "start", "end"))]

    lines: dict[tuple, dict[str, float]] = defaultdict(dict)
    for tag in (*PROFITS, *PRETAX):
        for f in of(tag, "USD"):
            lines[f["accn"], f["start"], f["end"]][tag] = f["val"]
    for said in lines.values():     # the profit of the per-share table loses its minus with the EPS (Profound Medical)
        if -said.get(PROFITS[2], 0) in (said.get(PROFITS[0]), said.get(PROFITS[1])):
            del said[PROFITS[2]]
    counts: dict[tuple, set[float]] = defaultdict(set)
    for tag, side in (*((tag, gaap) for tag in SHARES), *((tag, ifrs) for tag in IFRS_SHARES)):
        for f in of(tag, "shares", side):
            counts[f["accn"], f["start"], f["end"]] |= {f["val"] * by for by in (1, *sec_edgar.SHARE_SCALES)}

    copied = {id(f) for tag in EPS for f in of(tag, "USD/shares")
              if abs(f["val"]) >= COUNT and abs(f["val"]) in counts[f["accn"], f["start"], f["end"]]}
    against, proven, right = [], [], []      # the figures no profit line agrees with, those of them the shares prove
    for tag in EPS:
        for f in of(tag, "USD/shares"):
            if id(f) in copied:
                continue
            span = (f["accn"], f["start"], f["end"])
            said = lines.get(span, {})
            each = [value / count for line, value in said.items() if line in PROFITS for count in counts[span]]
            near = HALF_CENT + NEAR * abs(f["val"])
            if any(value * f["val"] > 0 for value in said.values()):
                right += [f["accn"]] * any(abs(value - f["val"]) <= near for value in each)
            elif said:
                against.append((tag, f))
                if any(abs(value + f["val"]) <= near for value in each):
                    proven.append((tag, f))
    losses = [(tag, f) for tag, f in proven if f["val"] > 0]
    # A report that turns one loss and has no sign right turns the others too: a preferred dividend can hide the proof
    # (DarioHealth's quarters of 2025): half of a year's quarters turned would add up to nothing.
    turning = {f["accn"] for _, f in losses} - set(right)
    turned = against if len(losses) > len(right) * 10 else [
        (tag, f) for tag, f in against if f["val"] > 0 and (f["accn"] in turning or (tag, f) in losses)]
    wrong = {id(f): tag for tag, f in turned}
    if not wrong and not copied:
        return facts
    computed = {(tag, f["accn"], f["start"], f["end"], -f["val"]) for tag, f in turned}
    changed = {tag: {**gaap[tag], "units": {**gaap[tag]["units"], "USD/shares": [
        {**f, "val": -f["val"]} if id(f) in wrong else f for f in gaap[tag]["units"]["USD/shares"] if id(f) not in copied]}}
        for tag in EPS if (gaap.get(tag) or {}).get("units", {}).get("USD/shares")}
    return {**facts, "facts": {**facts["facts"], "us-gaap": {**gaap, **changed}},
            "computed_quarters": computed | set(facts.get("computed_quarters") or ())}
