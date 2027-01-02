"""A bank's revenue: its net interest income plus its noninterest income (#3222, avo 29 Dec 2026).

Most banks tag no total. The extraction then served nothing (Wells Fargo), or took a small tag for the whole: the fees
under the contract tag (Huntington's 1,562 m for 2025, where its lines add up to 8,166 m), or a total that still holds
the interest the bank pays (First BanCorp). Now both lines of one report for one span are added; a total of the filer's
own that says the same is served as filed. The interest it earns less what it pays is the net line where only those are
tagged (ACNB since 2024): they agree in 99.7 % of the 59,314 spans that have all three (29 Dec 2026).

A span with no such sum takes the filer's total net of interest expense, if that is its sum elsewhere (Bread since
2023). Before the first span with either, ``Revenues`` stays as filed (State Street 2008), unless it is less than a line
it must hold or holds the interest paid. After it nothing else is read, or the quarters of a year would not be those of
the year (Bread 2019: gross in its own 10-Qs, net in a later 10-K). The contract tag alone is always a part.

This reverses option B of #54 for these companies. An IFRS bank keeps its own field (``facts._bank_top_line``, #2210).
"""
from __future__ import annotations

from ....core.providers import sec_edgar

NET, OTHER = "InterestIncomeExpenseNet", "NoninterestIncome"
EARNED, PAID = "InterestAndDividendIncomeOperating", ("InterestExpense", "InterestExpenseOperating")
NET_TOTAL, TOTAL = "RevenuesNetOfInterestExpense", "Revenues"
#: Not read from the first year with such a revenue: the cost of one business (SoFi's platform) leaves no gross profit.
COSTS = ("GrossProfit", *sec_edgar.CONCEPTS["cost_of_revenue"][0])
#: A bank: an SIC code in this range (credit institutions too: Fannie Mae, OneMain), or deposits of at least this part
#: of its balance sheet. Goldman Sachs, Morgan Stanley and Cass have the code of a broker or a service company. Of the
#: filers with both lines and another code the banks have 26 % or more, the others 3 % at most (29 Dec 2026).
BANK_SIC = (6000, 6199)
DEPOSITS = 0.1
#: A total of the filer's own is the sum with this much to spare: U.S. Bancorp's 28,656 m for 2025 counts its tax-free
#: interest as if it were taxed, 28,540 m without. Where this part of its reports say so, it is taken as filed, but
#: not less than a line it must hold (Community Financial's 0.3 m of 2022). ``NET_TOTAL`` must be the sum itself: it can
#: be the total of the segments, before what they charge each other (Community Financial, 750.5 m for 746.3 m in 2024).
NEAR, OWN = 0.02, 0.75
#: Two figures of a report in another currency are one with this much to spare: each was converted by itself (#3376).
CONVERTED = 1e-9
#: The reports whose total speaks for a later one without it; a proxy statement's does not (#3376).
STATEMENTS = ("10-K", "10-Q", "20-F", "40-F")


def _usd(gaap: dict, tag: str) -> list[dict]:
    return [f for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or [] if f.get("val") is not None]


def _flows(gaap: dict, tag: str) -> dict[tuple, dict]:
    """``{(accession, start, end): fact}``."""
    return {(f.get("accn"), f["start"], f.get("end")): f for f in _usd(gaap, tag) if f.get("start")}


def is_bank(gaap: dict, sic: str | None) -> bool:
    if sic and sic.isdigit() and BANK_SIC[0] <= int(sic) <= BANK_SIC[1]:
        return True
    assets = {(f.get("accn"), f.get("end")): f["val"] for f in _usd(gaap, "Assets")}
    return any(f["val"] >= DEPOSITS * whole for f in _usd(gaap, "Deposits")
               if (whole := assets.get((f.get("accn"), f.get("end")), 0)) > 0)


def with_revenue(facts: dict, tags: list[str], sic: str | None = None) -> dict:
    """``facts`` with one revenue tag, ``Revenues``, that holds the bank's revenue; itself for any other company.
    ``tags``: those the revenue is read from. A sum no report gives is named in ``computed_quarters``."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    if OTHER not in gaap or not is_bank(gaap, sic):
        return facts
    net, other, earned = (_flows(gaap, t) for t in (NET, OTHER, EARNED))
    paid = {k: f for t in PAID for k, f in _flows(gaap, t).items()}
    for k, f in earned.items():
        if k in paid and (k not in net or net[k]["val"] == paid[k]["val"] - f["val"] < 0):      # the sign turned
            net[k] = {**f, "val": f["val"] - paid[k]["val"]}
    whole = {k: net[k]["val"] + other[k]["val"] for k in net.keys() & other.keys()}
    if not whole:
        return facts

    def says(k: tuple, f: dict, near: float) -> bool:
        return abs(f["val"] - whole[k]) <= max(near, CONVERTED) * abs(whole[k])

    def gross(k: tuple, f: dict) -> bool:
        """The total still holds the interest the bank pays (#3376), where that is more than ``NEAR`` itself: else every
        total that is near the sum would be one."""
        return k in paid and paid[k]["val"] > NEAR * abs(f["val"]) and abs(f["val"] - whole[k] - paid[k]["val"]) <= NEAR * abs(f["val"])
    found: dict[tuple, dict] = {}
    totals = [(_flows(gaap, t), NEAR) for t in tags] + [(_flows(gaap, NET_TOTAL), 0)]
    for total, near in totals:
        told = [says(k, f, near) for k, f in total.items() if k in whole]
        if told and sum(told) >= OWN * len(told):
            found = {**{k: f for k, f in total.items() if k not in whole or says(k, f, near)
                        or f["val"] >= max(net[k]["val"], other[k]["val"]) and not gross(k, f)}, **found}
    made = {key[1:] for key in facts.get("computed_quarters") or ()}
    computed = {(TOTAL, *k, f["val"]) for k, f in found.items() if (*k, f["val"]) in made}
    newest = {k[1:]: (k, f) for k, f in sorted(found.items(), key=lambda kf: kf[1].get("filed") or "")
              if str(f.get("form")).startswith(STATEMENTS)}
    for k in whole.keys() - found.keys():
        line = max(net[k], other[k], key=lambda f: f.get("filed") or "")
        said, total = newest.get(k[1:], (None, None))
        if total and (line.get("filed") or "") >= (total.get("filed") or "") and says(
                k, total, NEAR) and (said not in whole or abs(whole[said] - whole[k]) <= CONVERTED * abs(whole[k])):
            continue                                    # a later report without the total says no other revenue
        own = next((t[k] for t, _ in totals if k in t and says(k, t[k], 0)), None)
        found[k] = own or {**{key: v for key, v in line.items() if key != "frame"}, "val": whole[k]}
        if not own or (*k, own["val"]) in made:
            computed.add((TOTAL, *k, found[k]["val"]))
    since = min(start for _, start, _ in found)
    for k, f in _flows(gaap, TOTAL).items():
        parts = [t[k]["val"] for t in (net, other) if k in t]
        interest = earned[k]["val"] if k in earned else 0
        if f["end"] <= since and f["val"] >= max(parts, default=0) and not (
                f["val"] / 2 < interest <= f["val"] * (1 + NEAR)):
            found[k] = f
    rows = sorted(found.values(), key=lambda f: (f["end"], f["start"], f.get("filed") or "", f.get("accn") or ""))
    others = {tag: body for tag, body in gaap.items() if tag not in tags}
    for tag in others.keys() & set(COSTS):
        others[tag] = {**gaap[tag], "units": {**(gaap[tag].get("units") or {}), "USD": [
            f for f in _usd(gaap, tag) if f["end"] <= since]}}
    body = gaap.get(TOTAL) or gaap[OTHER]
    return {**facts, "computed_quarters": computed | set(facts.get("computed_quarters") or ()),
            "facts": {**facts["facts"], "us-gaap": {**others, TOTAL: {**body, "units": {"USD": rows}}}}}
