"""A cost of revenue that is only one part of the cost of sales gives no gross margin (#2989).

A filer with no ``GrossProfit`` gets one derived: revenue less its cost-of-revenue tag. Insurers, hospitals, utilities,
oil producers, restaurants and landlords often put that tag on one small line (UnitedHealth 2025: 50.7 bn of products
sold, beside 314 bn of benefits paid), and the margin came out near 100 %.

The check adds up what the income statement names: the cost line, selling and overhead, research, depreciation, and
one-off charges. What is left of all operating costs is a cost the margin does not see. Above ``UNNAMED_MAX`` of
revenue, in a year and in the nearest year before or after it that can be asked, the line is a part: the cost and the
gross profit derived from it are not served. Two years, because a charge under a tag of the filer's own comes once and
a cost of sales comes every year; the only year of a new filer is judged alone. An IFRS filer is not asked: the build
reads none of its overhead, research or impairment lines, so all of them would count as unnamed (Ferrari).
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
    if not totals:
        pretax = next((v for c in sec_edgar.CONCEPTS["pretax_income"][0] if (v := tag(c)) is not None), None)
        if pretax is None:
            return None
        totals = [revenue["value"] - pretax - largest(sec_edgar.CONCEPTS["interest_expense"][0])]
    intangibles = max(largest((INTANGIBLES,)), sum(largest((c,)) for c in INTANGIBLE_PARTS))
    impaired = max(largest((GOODWILL,)) + intangibles, largest(ANY_ASSET))
    one_off = (max(impaired + largest(RESTRUCTURING), largest(RESTRUCTURING_AND_IMPAIRMENT))
               + sum(largest(group) for group in OTHER_ONE_OFF))
    named = (cost["value"] + max(tag(OVERHEAD) or 0.0, (tag(GENERAL) or 0.0) + largest(SELLING)) + largest(RESEARCH)
             + max(largest(DEPRECIATION), (tag("Depreciation") or 0.0) + (tag("AmortizationOfIntangibleAssets") or 0.0))
             + one_off + max(-(tag(CRYPTO_GAIN) or 0.0), 0.0))
    return (min(totals) - named) / revenue["value"]


def drop_partial_cost(rows: list[dict], index) -> list[dict]:
    """``rows`` without the cost of revenue, and the gross profit derived from it, of the periods where it is a part.

    Asked per year. A year whose gross profit the filer reported itself is never a part, and a quarter's is never
    dropped, also where it is the difference of two reported ones. A quarter, and a year that cannot be asked, follow the
    year they lie in, else the nearest year before, else the first one after."""
    years: dict[object, dict[str, dict]] = {}
    for r in rows:
        if r["period_type"] == "annual" and r["field"] in ("revenue", "gross_profit", *COST_FIELDS):
            years.setdefault(r["period_end"], {})[r["field"]] = r
    shares: list[tuple] = []
    for end, year in sorted(years.items()):
        cost, gross = next((year[f] for f in COST_FIELDS if f in year), None), year.get("gross_profit")
        if "revenue" not in year or (cost is None and gross is None):
            continue
        share = 0.0 if gross is not None and not gross["derived"] else unnamed_share(year["revenue"], cost, index)
        if share is not None:
            shares.append((end, share > UNNAMED_MAX))
    if not any(over for _, over in shares):
        return rows
    ends = [end for end, _ in shares]
    parts = [over and (len(shares) == 1 or any(shares[j][1] for j in (i - 1, i + 1) if 0 <= j < len(shares)))
             for i, (_, over) in enumerate(shares)]

    def is_part(end) -> bool:
        i = bisect.bisect_left(ends, end)               # the first year that ends on or after ``end``
        inside = i < len(ends) and (ends[i] - end).days < 350
        return parts[i if inside or i == 0 else i - 1]
    reported = {(r["period_type"], r["period_start"], r["period_end"]) for r in rows
                if r["field"] == "gross_profit" and (not r["derived"] or (
                    r["period_type"] != "annual" and ("GrossProfit", str(r["period_end"])) in index.at_end))}
    return [r for r in rows if r["field"] not in ("gross_profit", *COST_FIELDS) or not is_part(r["period_end"])
            or (r["period_type"], r["period_start"], r["period_end"]) in reported]
