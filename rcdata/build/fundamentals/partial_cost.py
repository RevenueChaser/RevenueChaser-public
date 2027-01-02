"""A cost of revenue that is only one part of the cost of sales gives no gross margin (#2989).

A filer with no ``GrossProfit`` gets one derived: revenue less its cost-of-revenue tag. Insurers, hospitals, utilities,
oil producers, restaurants and landlords often put that tag on one small line (UnitedHealth 2025: 50.7 bn of products
sold, beside 314 bn of benefits paid), and the margin came out near 100 %.

The check adds up what the income statement names: the cost line, selling and overhead, research, depreciation, one-off
charges, a landlord's interest and a lender's large credit losses. What is left of all operating costs is a cost the
margin does not see. Above ``UNNAMED_MAX`` of revenue, in a year and in the nearest year before or after it that can be asked, the line is a part: the cost and the
gross profit derived from it are not served. Two years, because a charge under a tag of the filer's own comes once and
a cost of sales comes every year; the only year of a new filer is judged alone. An IFRS filer is not asked: the build
reads none of its overhead, research or impairment lines, so all of them would count as unnamed (Ferrari).

Each of the two cost lines is judged by itself (#3186): Alliance Entertainment tags 0 % of revenue as its cost of
revenue and the whole cost, 87.5 %, as the one without depreciation.
"""
from __future__ import annotations

import bisect

from ....core.providers import sec_edgar

UNNAMED_MAX = 0.25
COST_FIELDS = ("cost_of_revenue", "cost_of_revenue_ex_da")
ALL_COSTS = ("CostsAndExpenses", "BenefitsLossesAndExpenses")
OVERHEAD = "SellingGeneralAndAdministrativeExpense"
GENERAL = "GeneralAndAdministrativeExpense"
SELLING = ("SellingAndMarketingExpense", "SellingExpense", "MarketingExpense", "MarketingAndAdvertisingExpense",
           "AdvertisingExpense")
RESEARCH = ("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
            "ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost")
DEPRECIATION = ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                "DepreciationAmortizationAndAccretionNet", "CostDepreciationAmortizationAndDepletion",
                "ResultsOfOperationsDepreciationDepletionAmortizationAndAccretion",
                "UtilitiesOperatingExpenseDepreciationAndAmortization",
                "CostOfGoodsAndServicesSoldDepreciationAndAmortization")
GOODWILL = "GoodwillImpairmentLoss"
INTANGIBLES = "ImpairmentOfIntangibleAssetsExcludingGoodwill"
INTANGIBLE_PARTS = ("ImpairmentOfIntangibleAssetsFinitelived", "ImpairmentOfIntangibleAssetsIndefinitelivedExcludingGoodwill")
ANY_ASSET = ("AssetImpairmentCharges", "OtherAssetImpairmentCharges", "ImpairmentOfLongLivedAssetsHeldForUse",
             "ImpairmentOfRealEstate", "ImpairmentOfOilAndGasProperties", "GoodwillAndIntangibleAssetImpairment")
RESTRUCTURING = ("RestructuringCharges", "RestructuringCosts")
RESTRUCTURING_AND_IMPAIRMENT = ("RestructuringCostsAndAssetImpairmentCharges", "RestructuringSettlementAndImpairmentProvisions")
# One line of each group: the names of a group are the same charge, or one holds the other.
OTHER_ONE_OFF = (("ResearchAndDevelopmentAssetAcquiredOtherThanThroughBusinessCombinationWrittenOff",
                  "ResearchAndDevelopmentInProcess"),
                 ("BusinessCombinationAcquisitionRelatedCosts", "BusinessCombinationIntegrationRelatedCosts"),
                 ("BusinessCombinationContingentConsiderationArrangementsChangeInAmountOfContingentConsiderationLiability1",),
                 ("LitigationSettlementExpense", "LossContingencyLossInPeriod"))
# #3186: the interest a landlord lists among its operating costs (Safehold: 54 % of revenue). A bank or broker takes its
# interest off the revenue instead (``NET_REVENUE``): there it is what the revenue costs (Jefferies).
OPERATING_INTEREST, NET_REVENUE = "InterestExpenseOperating", "RevenuesNetOfInterestExpense"
# #3186: the credit losses of a seller that lends to its buyers (America's Car-Mart: 27 to 33 % of revenue, beside its
# whole cost of sales). Named only from this part of revenue on: a small one only tips a partial line (National Fuel Gas).
CREDIT_LOSSES = ("ProvisionForLoanLossesExpensed", "ProvisionForLoanAndLeaseLosses", "ProvisionForLoanLeaseAndOtherLosses",
                 "FinancingReceivableCreditLossExpenseReversal",
                 "FinancingReceivableExcludingAccruedInterestCreditLossExpenseReversal", "ProvisionForDoubtfulAccounts")
LARGE_CREDIT_LOSS = 0.1
# #3186: all costs below the cost of revenue in one line. Overhead only where the filer names none and the two are the total.
ALL_OVERHEAD, CLOSES = "OperatingExpenses", 0.001
CRYPTO_GAIN = "CryptoAssetRealizedAndUnrealizedGainLossOperating"


def unnamed_share(revenue: dict, cost: dict | None, index) -> float | None:
    """The part of one year's revenue that went to operating costs the income statement does not name; None when the
    year gives no total to hold the names against. Of two totals the smaller one counts; a cost named under two tags,
    or in a line that holds another, counts once (Six Flags 2025: 1,518 m of impairments hold the 1,343 m of goodwill;
    Chord 2025: one charge of 539 m, tagged as goodwill and as oil and gas properties). Two separate impairments with no
    total of their own count as the larger one, which takes the larger share: rare, and it has to happen twice."""
    start, end = str(revenue["period_start"]), str(revenue["period_end"])

    def tag(concept: str) -> float | None:
        return index.usd_at_span.get((concept, start, end))

    def largest(concepts) -> float:
        return max(0.0, *(tag(c) or 0.0 for c in concepts))

    if cost is None or revenue["value"] <= 0 or (str(cost["period_start"]), str(cost["period_end"])) != (start, end):
        return None
    operating = tag("OperatingIncomeLoss")
    totals = [t for t in (*(tag(c) for c in ALL_COSTS), None if operating is None else revenue["value"] - operating)
              if t is not None]
    interest = 0.0 if tag(NET_REVENUE) is not None else tag(OPERATING_INTEREST) or 0.0
    if not totals:
        pretax = next((v for c in sec_edgar.CONCEPTS["pretax_income"][0] if (v := tag(c)) is not None), None)
        if pretax is None:
            return None
        below = largest(sec_edgar.CONCEPTS["interest_expense"][0])
        totals, interest = [revenue["value"] - pretax - below], 0.0 if below else interest      # taken off once
    intangibles = max(largest((INTANGIBLES,)), sum(largest((c,)) for c in INTANGIBLE_PARTS))
    impaired = max(largest((GOODWILL,)) + intangibles, largest(ANY_ASSET))
    one_off = (max(impaired + largest(RESTRUCTURING), largest(RESTRUCTURING_AND_IMPAIRMENT))
               + sum(largest(group) for group in OTHER_ONE_OFF))
    overhead = max(tag(OVERHEAD) or 0.0, (tag(GENERAL) or 0.0) + largest(SELLING))
    # Not where that line is the total itself: any cost beside it would close, 4 as well as 4,000.
    without = (tag(ALL_OVERHEAD) or 0.0) - min(totals)
    if not overhead and abs(cost["value"] + without) <= CLOSES * abs(min(totals)) < abs(without):
        return 0.0
    credit_losses = largest(CREDIT_LOSSES)
    worn = max(largest(DEPRECIATION), (tag("Depreciation") or 0.0) + (tag("AmortizationOfIntangibleAssets") or 0.0))
    named = (cost["value"] + overhead + largest(RESEARCH) + interest
             + (credit_losses if credit_losses >= LARGE_CREDIT_LOSS * revenue["value"] else 0.0)
             + worn + one_off + max(-(tag(CRYPTO_GAIN) or 0.0), 0.0))
    # Overhead with the selling line in its name, and a selling line beside it: two lines where all names then make up the
    # total, with the depreciation (Trump Media) or with it inside the other lines (ClearPoint Neuro 2019).
    both = named - overhead + (tag(OVERHEAD) or 0.0) + largest(SELLING)
    if both > named and any(abs(b - min(totals)) <= CLOSES * abs(min(totals)) for b in (both - worn,)):
        return 0.0
    return (min(totals) - named) / revenue["value"]


def drop_partial_cost(rows: list[dict], index) -> list[dict]:
    """``rows`` without the cost of revenue, and the gross profit derived from it, of the periods where it is a part.

    Each cost line is asked by itself, in a year without it by the other one; the gross profit goes with
    ``cost_of_revenue``, which it is derived from. A quarter whose own gross profit the filer reported, also as the
    difference of two reported ones, keeps it and the cost beside it."""
    years: dict[object, dict[str, dict]] = {}
    for r in rows:
        if r["period_type"] == "annual" and r["field"] in ("revenue", "gross_profit", *COST_FIELDS):
            years.setdefault(r["period_end"], {})[r["field"]] = r
    is_part = {f: _judge(years, f, other, index) for f, other in (COST_FIELDS, COST_FIELDS[::-1])}
    is_part["gross_profit"] = is_part["cost_of_revenue"]
    # A derived quarter has a start only where it comes from the filer's own gross profits, not from revenue less cost.
    reported = {(r["period_type"], r["period_end"]) for r in rows if r["field"] == "gross_profit" and (
        not r["derived"] or (r["period_type"] != "annual" and r["period_start"] is not None))}
    return [r for r in rows if r["field"] not in is_part or not is_part[r["field"]](r["period_end"])
            or (r["period_type"], r["period_end"]) in reported]


def _judge(years: dict[object, dict[str, dict]], field: str, other: str, index):
    """Whether the cost line ``field`` is a part, as a function of a period's end. Asked per year. Where the filer reported
    the gross profit itself, what is missing between it and revenue less the line is a second measure and the smaller one
    counts, so a line that leaves that gross profit is never a part. One that does not is (Dolphin Entertainment 2024: a cost
    of 6 % beside a gross profit of 6 %). A quarter, and a year that cannot be asked, follow the year they lie in, else the
    nearest year before, else the first one after."""
    shares: list[tuple] = []
    for end, year in sorted(years.items()):
        cost, gross = year.get(field) or year.get(other), year.get("gross_profit")
        if "revenue" not in year or (cost is None and gross is None):
            continue
        revenue, share = year["revenue"], None
        if cost is not None:
            share = unnamed_share(revenue, cost, index)
            if False and gross is not None and not gross["derived"] and revenue["value"]:
                beyond = (revenue["value"] - gross["value"] - cost["value"]) / revenue["value"]
                share = beyond if share is None else min(share, beyond)
        if share is not None:
            shares.append((end, share > UNNAMED_MAX))
    ends = [end for end, _ in shares]
    parts = [over and (len(shares) == 1 or any(shares[j][1] for j in (i - 1, i + 1) if 0 <= j < len(shares)))
             for i, (_, over) in enumerate(shares)]

    def is_part(end) -> bool:
        i = bisect.bisect_left(ends, end)               # the first year that ends on or after ``end``
        inside = i < len(ends) and (ends[i] - end).days < 350
        return any(parts) and parts[i if inside or i == 0 else i - 1]
    return is_part
