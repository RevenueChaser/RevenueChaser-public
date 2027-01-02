"""A line of the statement that lost its minus, or got one too many, in one report or in all of them (#3354).

The statement itself says which sign is right: the profit before tax less the tax is the profit, the revenue less all
costs the operating income, and the three cash flows are the change in cash. Where another report gives the line with
the other sign, the figures proven wrong are left out, and the newest report that has it right is served (GoodRx's 10-K
for 2021 has its loss as a profit). Where every report has it wrong, the figure is turned and called computed: Crown
Castle's 10-Qs of 2020 give the tax it paid as one it got back. Nothing is decided where the lines prove both signs.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from ....core.providers import sec_edgar
from .turned_eps import FUND
from .wrong_unit import EPS

PRETAX = tuple(sec_edgar.CONCEPTS["pretax_income"][0])
REVENUE, GOODS = tuple(sec_edgar.CONCEPTS["revenue"][0]), "SalesRevenueGoodsNet"
#: Between the profit before tax and the profit, where the filer has them. Whether the one before tax already holds the
#: associates' part no tag says, so these lines turn no sign by themselves (Green Plains, September 2025): they defend
#: one, and decide to the dollar between two reports that give both (IMAX's tax of September 2016).
BESIDE = ("IncomeLossFromEquityMethodInvestments", "IncomeLossFromDiscontinuedOperationsNetOfTax",
          "IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity")
OWN, GROUP = "NetIncomeLoss", "ProfitLoss"
PROFIT = (OWN, GROUP, "IncomeLossFromContinuingOperations",
          "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest")
TAX, EBIT, CASH = "IncomeTaxExpenseBenefit", "OperatingIncomeLoss", "NetCashProvidedByUsedInOperatingActivities"
GROSS, COSTS, EXPENSES = "GrossProfit", "CostsAndExpenses", "OperatingExpenses"
INVESTING, FINANCING = (f"NetCashProvidedByUsedIn{kind}Activities" for kind in ("Investing", "Financing"))
CHANGE = tuple(f"{cash}PeriodIncreaseDecrease{rate}" for cash, rate in (
    ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "IncludingExchangeRateEffect"),
    ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "ExcludingExchangeRateEffect"),
    ("CashAndCashEquivalents", ""), ("CashAndCashEquivalents", "ExcludingExchangeRateEffect")))
RATES = ("EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
         "EffectOfExchangeRateOnCashAndCashEquivalents")
RATE_WITH_SOLD = RATES[0] + "IncludingDisposalGroupAndDiscontinuedOperations"
LINES = (OWN, GROUP, *PRETAX, TAX, EBIT, CASH)
OPERATING = (EBIT, COSTS, EXPENSES)
#: How many other lines turn a figure that every report gives alike. The company's own profit is turned only where the
#: figure per share is a loss (Seabridge Gold 2022 to 2024): else the lines beside it are the turned ones (Quantum
#: Computing's year 2025 has a loss of 45.9 m below 45.9 m before tax). A profit per share proves nothing against a
#: loss: it can have lost its minus too (Oramed, November 2015).
ENOUGH = {TAX: 1, EBIT: 1, CASH: 1, GROUP: 1, **dict.fromkeys(PRETAX, 2)}
PARTS = "parts"     # the name of what ``_by_the_parts`` says: no tag
SAME = 0.005
DIGITS = 3      # of a figure that the lines of ``BESIDE`` decide: in round millions a small sum hits by chance
EXACT = 0.0001  # a report's own subtraction (Alexander's expenses of 2012 are its operating income but for 0.2 %)
SMALL = 0.01    # of the lines it is the difference of: rounding, or a line left out (Pfizer, June 2023: 4 of 24,403)
NEAR = 0.2      # a profit line this close with the same sign speaks for the figure (BriaCell's minority owners: 1 %)


def _by_the_statement(line: str, said: dict[str, float]) -> list[tuple[str, float]]:
    """``(the line that says so, value)``: what the other lines of one report (``said``) make of ``line``."""
    def of(*tags: str) -> list[tuple[str, float]]:
        return [(tag, said[tag]) for tag in tags if tag in said]

    if line == TAX:
        return [(tag, before - profit) for tag, before in of(*PRETAX) for _, profit in of(*PROFIT)]
    if line == CASH:
        return [(tag, change - one - two - rate) for tag, change in of(*CHANGE) for _, one in of(INVESTING)
                for _, two in of(FINANCING) for _, rate in [*(of(*RATES) or of(RATE_WITH_SOLD)), ("", 0.0)]]
    whole = of(*REVENUE)
    if said.get(GOODS, 0) > max((revenue for _, revenue in whole), default=0):      # else they can be a part
        whole = of(GOODS)
    operating = ([(COSTS, revenue - costs) for _, revenue in whole for _, costs in of(COSTS) if costs > 0]
                 + [(EXPENSES, gross - costs) for _, gross in of(GROSS) or [("", 0.0)] * (not whole)
                    for _, costs in of(EXPENSES) if costs > 0])
    if line == EBIT:
        return operating
    # A shell's expenses are its loss: they speak up where its profit lines are the turned ones (Bravo Multinational).
    operating += of(EBIT)
    tax = said.get(TAX, 0.0)
    if line in PRETAX:
        return operating + [(tag, profit + tax) for tag, profit in of(*PROFIT)]
    return (operating + [(tag, before - tax) for tag, before in of(*PRETAX)]
            + [one for one in of(*PROFIT) if one[0] != line])


def _with_beside(line: str, said: dict[str, float]) -> list[tuple[str, float]]:
    """What the other lines make of ``line`` with the lines of ``BESIDE``, under no name: it turns no sign alone."""
    if line != TAX and (line not in PRETAX or TAX not in said):
        return []
    associates, *sold = (said.get(tag, 0.0) for tag in BESIDE)
    found = []
    for tag in PROFIT:
        # The profit of the continuing operations holds nothing of a business sold.
        between = {associates, *(part + one for one in sold for part in (0.0, associates) if tag in (OWN, GROUP))}
        for part in between - {0.0} if tag in said else ():
            found += ([said[before] + part - said[tag] for before in PRETAX if before in said] if line == TAX
                      else [said[tag] + said[TAX] - part])
    return [("", value) for value in found]


def _by_the_parts(given: dict[tuple, set[float]], both: set[tuple]) -> dict[tuple, set[float]]:
    """What the two spans that make up the span of a tax make of it, where the reports give it with both signs and each
    of the two with one (#3400): Hexcel's nine months of 2021 are its half year and the third quarter, -3.5 and 5.1 m."""
    taxes = {(start, end): next(iter(said)) for (tag, start, end), said in given.items() if tag == TAX and len(said) == 1}
    found: dict[tuple, set[float]] = defaultdict(set)
    for tag, start, end in both:
        for (since, until), first in taxes.items() if tag == TAX else ():
            if since == start and start < until < end:
                after = (date.fromisoformat(until) + timedelta(days=1)).isoformat()
                if (after, end) in taxes:
                    found[tag, start, end].add(first + taxes[after, end])
    return found


def _digits(value: float) -> int:
    return len(f"{abs(value):.0f}".rstrip("0"))


def _small(line: str, value: float, said: dict[str, float]) -> bool:
    of = {CASH: (INVESTING, FINANCING, *CHANGE), EBIT: (*REVENUE, GOODS, GROSS, COSTS, EXPENSES)}.get(line, ())
    return abs(value) < SMALL * max((abs(said[tag]) for tag in of if tag in said), default=0)


def _turned(a: float, b: float, by: float = SAME) -> bool:
    return a * b < 0 and abs(a + b) <= by * abs(a)


def right_signs(facts: dict) -> dict:
    """``facts`` without the figures whose sign the statement proves wrong; ``facts`` itself for a filer with none."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    if FUND in gaap:        # its expenses can stand under the tag of the operating income (BlackRock Private Credit)
        return facts
    given: dict[tuple, set[float]] = defaultdict(set)
    reports: dict[tuple, dict[str, float]] = defaultdict(dict)
    for tag in {*LINES, *PROFIT, *BESIDE, *REVENUE, GOODS, *CHANGE, *RATES, RATE_WITH_SOLD, GROSS, COSTS, EXPENSES,
                INVESTING, FINANCING}:
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
            if f.get("val") and f.get("start"):
                given[tag, f["start"], f["end"]].add(f["val"])
                reports[f["start"], f["end"], f.get("accn")][tag] = f["val"]
    both = {key for key, said in given.items() if any(_turned(a, b) for a in said if a > 0 for b in said)}
    per_share: dict[tuple, set[bool]] = defaultdict(set)
    for tag in EPS:
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD/shares") or []:
            if f.get("val") and f.get("start"):
                per_share[f["start"], f["end"]].add(f["val"] > 0)
    said_of: dict[tuple, set[tuple[str, float]]] = defaultdict(set)
    small: set[tuple] = set()
    for (start, end, _), said in reports.items():
        # Costs below zero in a period of loss: the whole statement is turned (Tenax, March 2020). Else a gain stands
        # among them (Riot, March 2024).
        if min(said.get(COSTS, 0), said.get(EXPENSES, 0)) < 0 and False in per_share.get((start, end), ()):
            continue
        # Of a profit that the reports give with both signs, the loss speaks where the figure per share is one.
        sure = {tag: value for tag, value in said.items() if (tag, start, end) not in both
                or tag in (OWN, GROUP) and value < 0 and per_share.get((start, end)) == {False}}
        for line in LINES:
            if (line, start, end) in given:
                said_of[line, start, end].update(_by_the_statement(line, sure) + _with_beside(line, sure))
                if line in said and _small(line, said[line], sure):
                    small.add((line, start, end, said[line]))
    for key, sums in _by_the_parts(given, both).items():
        said_of[key].update((PARTS, value) for value in sums)
    wrong: dict[str, dict[tuple, bool]] = defaultdict(dict)     # tag -> figure -> whether no report has it right
    for (line, start, end), values in given.items():
        if line not in LINES:
            continue
        proofs, shares = said_of[line, start, end], per_share.get((start, end))
        for v in values:
            if line in (OWN, *PRETAX) and shares == {v > 0}:
                continue        # the figure per share has the same sign
            against = {tag for tag, value in proofs if (tag or _digits(v) >= DIGITS)
                       and _turned(v, value, EXACT if line == EBIT or not tag else SAME)}
            if line == GROUP and v < 0 and (shares == {False} or shares != {True} and not any(
                    value > 0 for tag, value in proofs if tag != OWN)):
                against -= {OWN}      # the owners' profit is the turned one (Alterity's 20-Fs)
            # A profit on a loss per share, filed with both signs: no other profit line defends it (Fury Gold, 2022).
            lost = line in (OWN, GROUP) and v > 0 and shares == {False} and any(_turned(v, other) for other in values)
            if lost:
                against.add(EPS[0])
            if line in (OWN, GROUP, *PRETAX):
                # The operating result turns no profit, and one line alone does not outvote it (Newegg's own profit is
                # the turned one).
                against -= set(OPERATING)
                defended = any(abs(v - value) <= (NEAR if tag else SAME) * abs(v)
                               or len(against - {""}) < 2 and tag in OPERATING and v * value > 0
                               for tag, value in proofs if not (lost and tag in PROFIT))
            else:
                defended = any(abs(v - value) <= SAME * abs(v) for _, value in proofs)
            if against and not defended:
                alone = not any(_turned(v, other) for other in values)
                enough = 1 if line == OWN and shares == {False} else ENOUGH.get(line, len(LINES))
                sure = len(against - {""}) >= enough and (line, start, end, v) not in small
                if not alone or sure:
                    wrong[line][start, end, v] = alone
    # The quarters are the differences of a year's spans. Where one span's loss was filed as a profit, a profit inside
    # or around it is a loss too if its figure per share is one, unless the profit before tax is a profit (Tenax, 2017).
    turned = [(line, start, end) for line in (OWN, GROUP) for start, end, v in wrong.get(line, ())
              if v > 0 and per_share.get((start, end)) == {False}]
    for (line, start, end), values in given.items():
        if per_share.get((start, end)) == {False} and min(values) > 0 and any(
                line == other and (since <= start and end <= until or start <= since and until <= end)
                for other, since, until in turned) and not any(
                tag in PRETAX and value > 0 for tag, value in said_of[line, start, end]):
            wrong[line].update({(start, end, v): True for v in values})
    if not wrong:
        return facts
    fixed, computed = {}, set()
    for tag, figures in wrong.items():
        rows = []
        for f in gaap[tag]["units"]["USD"]:
            turn = figures.get((f.get("start"), f.get("end"), f.get("val")))
            if turn:
                f = {**f, "val": -f["val"]}
                computed.add((tag, f.get("accn"), f["start"], f["end"], f["val"]))
            if turn is not False:
                rows.append(f)
        fixed[tag] = {**gaap[tag], "units": {**gaap[tag]["units"], "USD": rows}}
    return {**facts, "facts": {**facts["facts"], "us-gaap": {**gaap, **fixed}},
            "computed_quarters": computed | set(facts.get("computed_quarters") or ())}
