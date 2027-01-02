"""#400 10-K package WP4: the inline XBRL rules of the 10-K reading report (section 6, #3-#5, 8 Nov 2026).

#3 a segment tagged with a second dimension ``ConsolidationItemsAxis = OperatingSegmentsMember`` (40 of 130
documents: PG, PLD, TJX, NEE ...) is a segment; #4 a 20-F's IFRS revenue in its own currency (TSM, TM, SAP, NVO)
is read with that currency; #5 a named customer on ``MajorCustomersAxis`` counts whatever concentration type the
filer wrote (VRTX: McKesson 22% as ``ProductConcentrationRiskMember``).
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.build.fundamentals import ixbrl

from . import fund_fixture as fx

FY = ("2024-07-01", "2025-06-30")
SEG = "us-gaap:StatementBusinessSegmentsAxis"
OPS = {"srt:ConsolidationItemsAxis": "us-gaap:OperatingSegmentsMember"}
CHIPS = {"srt:ProductOrServiceAxis": "x:ChipsMember"}
TAIWAN = {"srt:StatementGeographicalAxis": "country:TW"}
UNITS = ('<xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
         '<xbrli:unit id="eur"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>'
         '<xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit>')


def _doc(contexts: list[str], facts: list[str]) -> str:
    return ('<html><body><ix:header><ix:resources>' + "".join(contexts) + UNITS
            + "</ix:resources></ix:header>" + "".join(facts) + "</body></html>")


def test_a_segment_with_the_operating_segments_consolidation_member_is_a_segment():
    rev = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    html = _doc([fx._ctx("a", *FY, {SEG: "pg:BeautyMember", **OPS}),
                 fx._ctx("b", *FY, {SEG: "pg:BeautyMember", "srt:ConsolidationItemsAxis": "us-gaap:CorporateMember"})],
                [fx._ix(rev, "a", "15,000"), fx._ix(rev, "b", "9")])
    segments, _ = ixbrl.parse(html)
    assert [(s["label"], s["value"]) for s in segments] == [("Beauty", 15_000e6)]


def test_an_ifrs_revenue_in_its_own_currency_is_read_with_that_currency():
    html = _doc([fx._ctx("a", *FY, {SEG: "sap:CloudMember"})], [fx._ix("ifrs-full:Revenue", "a", "17,000", unit="eur")])
    segments, _ = ixbrl.parse(html)
    assert [(s["label"], s["unit"]) for s in segments] == [("Cloud", "EUR")]


def test_a_named_customer_counts_whatever_concentration_type_the_filer_wrote():
    dims = {"srt:MajorCustomersAxis": "vrtx:McKessonCorporationMember",
            "us-gaap:ConcentrationRiskByTypeAxis": "us-gaap:ProductConcentrationRiskMember",
            "us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:RevenueFromContractWithCustomerMember"}
    html = _doc([fx._ctx("a", *FY, dims)],
                [fx._ix("us-gaap:ConcentrationRiskPercentage1", "a", "22", unit="pure", scale="-2")])
    _, customers = ixbrl.parse(html)
    assert [(c["customer"], c["share"]) for c in customers] == [("Mc Kesson Corporation", pytest.approx(0.22))]
    supplier = {**dims, "us-gaap:ConcentrationRiskByTypeAxis": "us-gaap:SupplierConcentrationRiskMember"}
    html = _doc([fx._ctx("a", *FY, supplier)],
                [fx._ix("us-gaap:ConcentrationRiskPercentage1", "a", "22", unit="pure", scale="-2")])
    assert ixbrl.parse(html)[1] == []                                    # a supplier is not a customer


def test_a_customers_share_of_a_part_of_the_revenue_is_not_one_of_revenue():
    """#3086, from the fourth trial of #2928: Valhi's "one customer 26%" is of its Component Products segment, 8% of the group.
    The customer stays, under another benchmark than ``revenue``. Argan tags a segment beside a share of the whole."""
    rev, part = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", ixbrl.PART_OF_REVENUE

    def shares(*rows: tuple) -> set:
        """A group of 1,000: Coal 80, Power 920. ``rows``: (customer, percent, further dimensions)."""
        base = {"us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:RevenueFromContractWithCustomerMember"}
        html = _doc([fx._ctx("all", *FY, {}), fx._ctx("coal", *FY, {SEG: "x:CoalSegmentMember", **OPS}),
                     fx._ctx("power", *FY, {SEG: "x:PowerSegmentMember"}), fx._ctx("chips", *FY, CHIPS),
                     fx._ctx("tw", *FY, TAIWAN)]
                    + [fx._ctx(f"c{i}", *FY, {"srt:MajorCustomersAxis": f"x:{name}Member", **base, **more})
                       for i, (name, _pct, more) in enumerate(rows)],
                    [fx._ix(rev, "all", "1,000"), fx._ix(rev, "coal", "80"), fx._ix(rev, "power", "920"),
                     fx._ix(rev, "chips", "1,000"), fx._ix(rev, "tw", "200")]
                    + [fx._ix("us-gaap:ConcentrationRiskPercentage1", f"c{i}", str(pct), unit="pure", scale="-2")
                       for i, (_name, pct, _more) in enumerate(rows)])
        return {(c["customer"], round(c["share"], 2), c["benchmark"]) for c in ixbrl.parse(html)[1]}

    coal, power = {SEG: "x:CoalMember"}, {SEG: "x:PowerMember"}
    # Bigger than the segment: its base is the segment, for every customer of that segment.
    assert shares(("Acme", 26, coal), ("Bravo", 5, coal)) == {("Acme", 0.26, part), ("Bravo", 0.05, part)}
    # Within the segment's own part of the group: the share is one of revenue, the segment is where it buys.
    assert shares(("Acme", 40, power), ("Bravo", 7, coal)) == {("Acme", 0.40, "revenue"), ("Bravo", 0.07, "revenue")}
    # One customer with two shares has one of each segment; a share with no segment beside it is the whole's.
    assert shares(("Acme", 40, power), ("Acme", 5, coal), ("Bravo", 7, coal)) == {("Acme", 0.40, part), ("Bravo", 0.07, part)}
    assert shares(("Acme", 6, power), ("Acme", 5, coal)) == {("Acme", 0.06, part)}       # one point apart is two figures
    assert shares(("Acme", 40, power), ("Acme", 37, {})) == {("Acme", 0.37, "revenue"), ("Acme", 0.40, part)}
    # Together they pass 100%, which a share with no segment beside it does not count for.
    assert shares(("Acme", 60, power), ("Bravo", 55, power)) == {("Acme", 0.60, part), ("Bravo", 0.55, part)}
    assert ("Acme", 0.12, "revenue") in shares(("Acme", 12, power), ("TopTen", 60, {}), ("TopFive", 45, {}))
    # NVIDIA: two customers of a segment have 22% and 14% of the whole, beside a region's 76% of another base.
    assert shares(("Taiwan", 76, TAIWAN), ("Acme", 22, power), ("Bravo", 14, power)) == {
        ("Taiwan", 0.76, part), ("Acme", 0.22, "revenue"), ("Bravo", 0.14, "revenue")}
    # Magnachip: a group and its own member pass 100% together, beside a product that is the whole company.
    assert shares(("TopTen", 74, CHIPS), ("Acme", 30, CHIPS)) == {("Top Ten", 0.74, "revenue"), ("Acme", 0.30, "revenue")}
    # "Up to 30%", and a share of another company's revenue.
    assert shares(("Acme", 30, {"srt:RangeAxis": "srt:MaximumMember"})) == {("Acme", 0.30, part)}
    assert shares(("Acme", 30, {"dei:LegalEntityAxis": "x:OtherMember"})) == {("Acme", 0.30, part)}



def test_a_segments_share_is_told_by_the_whole_company_and_by_the_customers_own_share_3419():
    """P1: a segment that is all of the contract revenue is a fifth of the company. P2: a customer with 22% of the whole and
    70% beside a segment has the 70% of that segment, and so has every other customer of it."""
    part, seg = ixbrl.PART_OF_REVENUE, {SEG: "x:RetailMember"}
    base = {"us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:RevenueFromContractWithCustomerMember"}

    def shares(revenues: list[tuple], *rows: tuple) -> set:
        html = _doc([fx._ctx("all", *FY, {}), fx._ctx("seg", *FY, seg)]
                    + [fx._ctx(f"c{i}", *FY, {"srt:MajorCustomersAxis": f"x:{name}Member", **base, **more})
                       for i, (name, _pct, more) in enumerate(rows)],
                    [fx._ix(f"us-gaap:{concept}", ctx, value) for concept, ctx, value in revenues]
                    + [fx._ix("us-gaap:ConcentrationRiskPercentage1", f"c{i}", str(pct), unit="pure", scale="-2")
                       for i, (_name, pct, _more) in enumerate(rows)])
        return {(c["customer"], round(c["share"], 2), c["benchmark"]) for c in ixbrl.parse(html)[1]}

    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    fifth = [("Revenues", "all", "1,000"), (contract, "all", "200"), ("Revenues", "seg", "200"), (contract, "seg", "200")]
    assert shares(fifth, ("Acme", 70, seg), ("Bravo", 60, seg)) == {("Acme", 0.70, part), ("Bravo", 0.60, part)}
    most = [("Revenues", "all", "1,000"), ("Revenues", "seg", "800")]
    assert shares(most, ("Acme", 22, {}), ("Acme", 70, seg), ("Bravo", 20, seg)) == {
        ("Acme", 0.22, "revenue"), ("Acme", 0.70, part), ("Bravo", 0.20, part)}
    # Smaller than its share of the whole, the segment's share can be of either: it stays as tagged.
    assert ("Bravo", 0.20, "revenue") in shares(most, ("Acme", 22, {}), ("Acme", 15, seg), ("Bravo", 20, seg))
    # "Up to" and another company's figure say nothing about the segment.
    for more in ({"srt:RangeAxis": "srt:MaximumMember"}, {"dei:LegalEntityAxis": "x:OtherMember"}):
        assert ("Bravo", 0.20, "revenue") in shares(most, ("Acme", 22, {}), ("Acme", 70, {**seg, **more}), ("Bravo", 20, seg))
        assert ("Bravo", 0.20, "revenue") in shares(most, ("Acme", 22, more), ("Acme", 70, seg), ("Bravo", 20, seg))
    # Nor does a share of one sales channel, or of one channel within the segment: neither is of the whole or the segment.
    direct = {"srt:SalesChannelAxis": "x:DirectMember"}
    assert ("Bravo", 0.20, "revenue") in shares(most, ("Acme", 22, direct), ("Acme", 70, seg), ("Bravo", 20, seg))
    assert ("Bravo", 0.20, "revenue") in shares(most, ("Acme", 22, {}), ("Acme", 70, {**seg, **direct}), ("Bravo", 20, seg))
    # The only segment of a company with 5% of rent beside its contracts is the company: a group and its member may pass 100%.
    only = [("Revenues", "all", "1,000"), (contract, "all", "950"), (contract, "seg", "950")]
    assert shares(only, ("TopTen", 74, seg), ("Acme", 30, seg)) == {("Top Ten", 0.74, "revenue"), ("Acme", 0.30, "revenue")}
