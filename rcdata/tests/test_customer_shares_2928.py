"""#2928: a customer's share is kept only when the text and a second source give it alike. Companies are made up, except in
``fixtures/customer_shares_2928.json``: what the model said of 20 annual reports, their tags (both SEC text), and the shares
the trial's frozen script kept (``join_2928.py``, sha256 f83e3b10...), without the data vendor's rows."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.rcdata import customer_shares as cs
from revenuechaser.rcdata.build.fundamentals import ixbrl

from . import fund_fixture as fx

END = date(2025, 12, 31)


def _said(party, percent, **kw):
    return {"quote": f"{party} accounted for {percent}% of our revenue.", "heading": "", "percent": percent, "party": party,
            "party_is": "one customer", "of": "total revenue", "period": "full year", "year": 2025, **kw}


def _tag(customer, share, **kw):
    return {"customer": customer, "share": share, "end": "2025-12-31", "year_long": True, "benchmark": "revenue",
            "type": "us-gaap:CustomerConcentrationRiskMember", "benchmark_member": "us-gaap:SalesRevenueNetMember",
            "other": {}, **kw}


def _got(statements, tags=(), vendor=()):
    return [(r["name"], r["share"], r["source"]) for r in cs.confirmed(list(statements), list(tags), list(vendor), END)]


def test_the_instructions_are_the_ones_that_were_tried():
    # Another word is another trial and another prompt version (prompt "s3" of 27 Dec 2026).
    assert hashlib.sha256(cs.SYSTEM.encode()).hexdigest() == "46d81366cebc506552f5d2cc101dc3d4f7aa1a3bef85c472e1e571311c29b6a4"


def test_the_comparison_keeps_the_shares_the_trials_script_kept():
    companies = json.loads((Path(__file__).parent / "fixtures" / "customer_shares_2928.json").read_text(encoding="utf-8"))
    assert len(companies) == 20
    got = {c["ticker"]: [{k: r[k] for k in ("name", "share", "source")} for r in
                         cs.confirmed(c["statements"], c["tags"], [], date.fromisoformat(c["year_end"]))] for c in companies}
    assert got == {c["ticker"]: c["expected"] for c in companies}


def test_a_share_needs_the_text_and_a_second_source():
    said = [_said("Acme Inc.", 20), _said("Bolt", 15), _said("Crane", 12)]
    assert _got(said, [_tag("Customer A", 0.2)], [("Bolt Corp", 0.15), ("Delta", 0.11)]) == [
        ("Acme Inc.", 0.2, "text and tag"), ("Bolt", 0.15, "text and vendor")]      # Crane: the text alone; Delta: the vendor
    assert _got([], [_tag("Acme", 0.2)]) == []


def test_a_label_takes_the_name_the_second_source_gives():
    assert _got([_said("Customer A", 20)], [_tag("Acme", 0.2)]) == [("Acme", 0.2, "text and tag")]
    assert _got([_said("Acme", 20)], [_tag("Customer A", 0.2)]) == [("Acme", 0.2, "text and tag")]


def test_a_customer_with_its_own_companies_is_one_and_two_customers_with_theirs_are_not_3359():
    """TRIP: Booking and Expedia are 21% together, and the 21% was kept as one customer's."""
    def kept(party):
        return bool(_got([_said(party, 21, party_is="several together")], [_tag("Acme" if "Acme" in party else "Customer A", 0.21)]))

    one = ["Acme Inc. and its affiliated entities", "Acme (and its subsidiaries)", "Acme and its subsidiaries and affiliates",
           "unnamed 1 and its subsidiaries", "Acme.com, Inc., and its affiliates",
           "Acme, Inc. and its affiliates, including Acme Club and Acme.com", "Acme, L.L.C. and its affiliates",
           "our largest customer and its affiliates", "one of our largest customers and its affiliates"]
    more = ["Acme (and its subsidiaries) and Bolt (and its subsidiaries)", "Acme (and its subsidiaries), Bolt (and its subsidiaries)",
            "Acme and Bolt and their subsidiaries", "top five customers and their affiliates",
            "our top five channel partners and their affiliates", "five largest partners and their affiliates",
            "two of our largest customers and their affiliates", "Acme (and its subsidiaries), Samsung (and its subsidiaries)"]
    assert [p for p in one if not kept(p)] == [] and [p for p in more if kept(p)] == []


@pytest.mark.parametrize("change", [
    {"of": "receivables"}, {"of": "part of revenue"}, {"party_is": "several together"}, {"party_is": "kind or channel"},
    {"period": "part of a year"}, {"year": 2024}, {"quote": "No customer accounted for more than 20% of revenue."},
    {"quote": "Acme accounted for 18% of revenue."}, {"percent": None}])
def test_a_figure_that_is_no_customers_share_of_the_newest_years_revenue_is_not_confirmed_by_a_tag(change):
    tag = _tag("Acme", 0.2, other={"us-gaap:StatementBusinessSegmentsAxis": "x:ParcelsMember"})
    assert _got([_said("Acme", 20)], [tag]) != []
    assert _got([{**_said("Acme", 20), **change}], [tag]) == []


def test_a_share_of_a_part_does_not_count_for_another_customer_whose_share_of_the_whole_is_the_same():
    # SBAC: AT&T is 30.6% of a segment and T-Mobile 31.1% of the whole.
    said = [_said("T-Mobile", 31.1), _said("AT&T Wireless", 20.3), _said("AT&T Wireless", 30.6, of="part of revenue")]
    assert _got(said, [_tag("T Mobile", 0.311), _tag("At T", 0.203)]) == [
        ("T-Mobile", 0.311, "text and tag"), ("AT&T Wireless", 0.203, "text and tag")]
    assert _got([_said("Lipsey's", 27, of="part of revenue")], [_tag("Lipseys", 0.27)]) == [("Lipsey's", 0.27, "text and tag")]


def test_an_older_years_tag_of_the_same_figure_does_not_take_the_vendor_away():
    # KHC: Walmart 21% in both years, tagged for the older one only.
    old = _tag("Walmart Inc", 0.21, end="2024-12-31")
    assert _got([_said("Walmart Inc.", 21)], [old], [("WAL-MART STORES INC", 0.21)]) == [("Walmart Inc.", 0.21, "text and vendor")]
    # Nor does this year's tag of receivables, which may even end on another day (POWI: Avnet 32% of both).
    assert _got([_said("Walmart Inc.", 21)], [{**old, "end": "2026-01-05", "benchmark": "accounts_receivable"}],
                [("WAL-MART STORES INC", 0.21)]) == [("Walmart Inc.", 0.21, "text and vendor")]
    # This year's revenue tag is the filing's own word, and Compustat repeats it: one source, not two.
    assert _got([_said("Walmart Inc.", 21)], [{**old, "end": "2025-12-31", "customer": "Target", "year_long": False},
                                              {**old, "end": "2025-12-31"}], [("WAL-MART STORES INC", 0.21)]) == [
        ("Walmart Inc.", 0.21, "text and tag")]


def test_a_share_of_a_segment_is_not_one_of_the_whole_even_when_the_filing_tags_it_so():
    # CETX: "27% of sales for that segment and 14% of consolidated revenues", tagged 27%.
    said = _said("One customer", 27, of="part of revenue", of_words="of sales for that segment")
    assert _got([said], [_tag("Security", 0.27)]) == []
    assert _got([{**said, "of_words": "of our oil and gas revenue"}], [_tag("Security", 0.27)]) != []


def test_a_receivables_tag_of_a_later_day_hides_no_revenue_tag():
    later = _tag("Walmart", 0.4, end="2026-01-03", benchmark="accounts_receivable")
    assert _got([_said("Walmart", 30)], [_tag("Walmart", 0.3), later]) == [("Walmart", 0.3, "text and tag")]


def test_the_last_name_of_a_list_whose_sentence_was_cut_gets_no_share():
    # "... ICE and the U.S. | Marshals Service, accounted for 66.6%": the share of both.
    tag = _tag("US Federal Government", 0.67)
    assert _got([{**_said("Marshals Service", 66.6), "quote": "Marshals Service, accounted for 66.6% of our revenue"}], [tag]) == []
    assert _got([_said("Marshals Service", 66.6)], [tag]) != []
    whole = [{**_said("Walmart Inc.", 21), "quote": "Walmart Inc., accounted for 21% of our net sales"}]
    assert _got(whole, [_tag("Walmart", 0.21)]) == [("Walmart Inc.", 0.21, "text and tag")]     # a second source names it
    assert _got(whole, [_tag("Customer A", 0.21)]) == []
    largest = {**_said("unnamed 1", 21), "quote": "Our largest customer was 21% of revenue"}
    assert _got([*whole, largest], [_tag("Customer A", 0.21)]) == [("Customer A", 0.21, "text and tag")]
    one = "One customer, a channel partner"
    assert _got([{**_said(one, 11), "quote": f"{one}, accounted for 11% of our revenue"}], [_tag("Customer A", 0.11)]) != []


def test_a_share_of_a_part_counts_when_the_filing_tags_it_as_the_whole():
    assert _got([_said("Acme", 20, of="part of revenue")], [_tag("Acme", 0.2)]) == [("Acme", 0.2, "text and tag")]


def test_a_tag_of_receivables_or_of_an_older_year_confirms_nothing():
    said = [_said("Acme", 20)]
    assert _got(said, [_tag("Acme", 0.2, benchmark="accounts_receivable")]) == []
    assert _got(said, [_tag("Acme", 0.2, end="2024-12-31")]) == []
    assert _got(said, [_tag("Acme", 0.2, end="2024-12-31"), _tag("Bolt", 0.3)]) == []


def test_two_sentences_that_differ_and_a_vendor_with_another_share_leave_it_out():
    apart = [_said("Acme", 20), _said("Acme", 26)]
    assert _got(apart, [_tag("Acme", 0.2)]) == []
    said, tags = [_said("Acme", 20), _said("Bolt", 30)], [_tag("Bolt", 0.3), _tag("Customer A", 0.2)]
    assert _got(said, tags) == [("Acme", 0.2, "text and tag"), ("Bolt", 0.3, "text and tag")]
    assert _got(said, tags, [("Acme", 0.35)]) == [("Bolt", 0.3, "text and tag")]


def test_a_figure_tagged_for_another_customer_of_the_text_confirms_no_one():
    said = [_said("Acme", 20), _said("Bolt", 15)]
    assert _got(said, [_tag("Acme", 0.15), _tag("Bolt", 0.2)]) == []


def test_a_kind_of_customer_is_no_customer_whatever_the_tag_says():
    assert _got([_said("Distributors", 50)], [_tag("Distributors", 0.5)]) == []


def test_without_a_year_end_nothing_is_confirmed():
    assert cs.confirmed([_said("Acme", 20)], [_tag("Acme", 0.2)], [("Acme", 0.2)], None) == []


def test_an_odd_quote_or_year_stops_no_read():
    odd = [_said("Acme", 12, quote=["Acme 12%"]), _said("Acme", 8, quote=None), _said("Crane", 9, year="\u00b2")]
    assert _got([*odd, _said("Bolt", 30)], [_tag("Bolt", 0.3)]) == [("Bolt", 0.3, "text and tag")]


def test_a_customers_table_rows_are_added_up():
    rows = [_said("Acme", p, heading="Percentage of revenue", quote=f"Acme {p}%") for p in (12, 8)]
    assert _got(rows, [_tag("Acme", 0.2)]) == [("Acme", 0.2, "text and tag")]


def test_a_fiscal_year_that_ends_early_may_carry_the_year_before():
    said, tag = [_said("Acme", 20, year=2024)], _tag("Acme", 0.2, end="2025-01-31")
    assert [r["name"] for r in cs.confirmed(said, [tag], [], date(2025, 1, 31))] == ["Acme"]


def _row(customer, share, source="wrds/segments", end=END, **kw):
    return {"customer": customer, "share": share, "benchmark": "revenue", "source": source, "period_end": end, **kw}


def test_the_vendors_rows_that_name_no_customer_are_left_out():
    rows = [_row("Acme", 0.2, customer_type="COMPANY"), _row("Travel", 0.3, customer_type="MARKET"),
            _row("Distributors", 0.25), _row("10 Customers", 0.5), _row("Vendor A", 0.12), _row("Not Reported", 0.14),
            _row("Not Reported", 0.05), _row("North America", 0.6, "sec/filings", member="srt:NorthAmericaMember"),
            _row("Old", 0.4, end=date(2024, 12, 31))]
    assert cs.listed(rows, END) == [("Acme", 0.2), ("One customer", 0.14)]
    assert cs.listed(rows, date(2024, 12, 31)) == []                        # the newest rows are of another year
    assert cs.listed([_row("Acme", 0.2)], END, cs.REIT_SIC) == []           # a tenant's rent
    both = [_row("Acme", 0.3), _row("Acme", 0.2, "sec/filings", end=date(2025, 12, 28))]
    assert cs.listed(both, END) == [("Acme", 0.2)]                          # the filing's own share first


def test_the_evidence_is_the_text_around_a_percentage_near_a_customer_word():
    far = "The tax rate was 21% this year. " + "Nothing here. " * 60
    body = far + "Our largest customer accounted for 17.2% of net sales. " + "Nothing here. " * 60
    text = cs.evidence([body, body])
    assert text.count("17.2%") == 1 and "21%" not in text                   # a repeat is sent once
    assert cs.evidence(["We have many customers."]) == ""


def test_over_the_cap_the_excerpts_that_name_no_customer_go_first():
    gap = "\n" + "z " * 600
    body = "".join(f"The major input was {i}% of cost.{gap}" for i in range(30)) + "One customer was 44% of revenue."
    text = cs.evidence([body])
    assert "44%" in text and " 0% " in text and " 29% " not in text and len(text) < cs.MAX_EVIDENCE + 500


def test_a_long_passage_full_of_percentages_is_cut_and_not_left_out():
    text = cs.evidence(["".join(f"Customer number {i} was {i}.5% of our revenue. {'z ' * 150}" for i in range(1, 41))])
    assert " 1.5%" in text and cs.MAX_EXCERPT < len(text) < cs.MAX_EVIDENCE + 500


def test_a_reply_that_is_no_list_of_statements_is_unusable():
    assert cs.parse('```json\n{"statements": [{"party": "Acme"}, 3]}\n```') == {"statements": [{"party": "Acme"}]}
    assert cs.parse('{"customers": []}') is None and cs.parse("none") is None


def test_every_tagged_share_is_kept_with_what_its_context_says():
    axis = {"srt:MajorCustomersAxis": "x:AcmeMember",
            "us-gaap:ConcentrationRiskByTypeAxis": "us-gaap:CustomerConcentrationRiskMember"}
    segment = {**axis, "us-gaap:StatementBusinessSegmentsAxis": "x:ParcelsMember",
               "us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:SalesRevenueNetMember"}
    owed = {**axis, "us-gaap:ConcentrationRiskByBenchmarkAxis": "x:AccountsReceivableAndUnbilledRevenueMember"}
    cost = {**axis, "us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:CostOfRevenuesMember"}
    year, before = ("2025-01-01", "2025-12-31"), ("2024-01-01", "2024-12-31")
    share = "us-gaap:ConcentrationRiskPercentage1"
    html = ("<html><body><ix:header><ix:resources>" + fx._ctx("a", *year, segment) + fx._ctx("b", *year, owed)
            + fx._ctx("c", *before, segment) + fx._ctx("d", *year, cost) + "</ix:resources></ix:header>"
            + "".join(fx._ix(share, c, v, unit="pure", scale="-2") for c, v in (("a", "20"), ("b", "31"), ("c", "9"), ("d", "4")))
            + "</body></html>")
    facts = ixbrl.customer_facts(html)
    assert [(f["customer"], f["share"], f["end"], f["benchmark"]) for f in facts] == [
        ("Acme", pytest.approx(0.2), "2025-12-31", "revenue"), ("Acme", pytest.approx(0.31), "2025-12-31", "accounts_receivable"),
        ("Acme", pytest.approx(0.09), "2024-12-31", "revenue"), ("Acme", pytest.approx(0.04), "2025-12-31", "Cost Of Revenues")]
    assert facts[0]["other"] == {"StatementBusinessSegmentsAxis": "x:ParcelsMember"} and facts[0]["year_long"]
