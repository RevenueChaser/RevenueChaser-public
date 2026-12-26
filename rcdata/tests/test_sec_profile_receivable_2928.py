"""#2928 (avo, 25 Dec 2026): ``company.profile`` from v3f on gives a customer's share of total sales, newest year.

The trial of 24 Dec 2026 read shares of accounts receivable as shares of sales (Veeva, Vulcan, W&T) and an earlier
year's share as the current one (Micron, Estee Lauder, Red Cat). The message fed the first: it carried every XBRL
customer line of the filing, whatever the percentage was of, and a line with no stated base read "of revenue".
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.rcdata import read, sec_profile
from revenuechaser.rcdata.build.sec_reads import company_profile as cp

YEAR_END = date(2026, 6, 30)


def _row(customer: str, share, benchmark="revenue", period_end=YEAR_END) -> dict:
    return {"customer": customer, "share": share, "benchmark": benchmark, "period_end": period_end}


def _checked(quote: str, share=0.88, message: str | None = None) -> dict:
    prof = sec_profile.parse(json.dumps({"summary": "S.", "customers": [
        {"name": "Acme", "type": "oem", "share": share, "share_year": 2026, "quote": quote}]}))
    return sec_profile.check(prof, message or f"Company: X\n{quote}")["customers"][0]


@pytest.fixture
def context(monkeypatch):
    """The prompt's context lines of one company whose stored customer rows are ``rows``."""
    monkeypatch.setattr(read, "form_whole", lambda ciks: [])
    monkeypatch.setattr(read, "form_notes", lambda ciks, local_name: [])
    monkeypatch.setattr(read, "segments", lambda cik, source: [])

    def of(rows: list[dict], report_date=YEAR_END, sic=None) -> str:
        monkeypatch.setattr(read, "customers", lambda cik: rows)
        got = {"doc": {"cik": "1", "accession": "a", "report_date": report_date}, "text": "We make things."}
        return sec_profile.build_user("X", "We make things.", cp._context("1", {"sic": sic}, got))
    return of


def test_a_receivables_share_is_not_sent_as_a_customers_share(context):
    user = context([_row("Customer A", 0.88, "accounts_receivable"), _row("Customer B", 0.31, None),
                    _row("Customer C", 0.12)])
    assert "Customer C: 12.0% of revenue in the year ended 2026-06-30" in user
    assert "- Customer A\n" in user and "- Customer B\n" in user           # still named, without the figure
    assert "88.0%" not in user and "31.0%" not in user


def test_compustats_unnamed_customer_gets_a_label_and_a_reits_rent_is_no_share(context):
    rows = [{**_row(name, share), "source": "wrds/segments"}
            for name, share in (("Not Reported", 0.12), ("BIG CO", 0.075))]
    assert "- One customer: 12.0% of revenue" in context(rows) and "BIG CO: 7.5%" in context(rows)
    assert "One customer" not in context([{**rows[0], "share": 0.01}]) and "Not Reported" not in context(rows)
    two = context([rows[0], {**rows[0], "share": 0.15}])
    assert "- Customer 1: 12.0% of revenue" in two and "- Customer 2: 15.0% of revenue" in two
    reit = context([*rows, {**_row("Acme", 0.2), "source": "sec/filings"}], sic=6798)
    assert "- BIG CO\n" in reit and "7.5%" not in reit and "Acme: 20.0%" in reit


def test_a_customer_with_both_bases_keeps_its_share_of_revenue_once(context):
    user = context([_row("Customer A", 0.40, "accounts_receivable"), _row("Customer A", 0.22)])
    assert user.count("Customer A") == 1 and "Customer A: 22.0% of revenue" in user


def test_customers_of_an_earlier_year_than_the_report_are_not_sent(context):
    old = [_row("Customer A", 0.17, period_end=date(2025, 6, 30))]
    assert "Customer A" not in context(old)
    assert "Customer A: 17.0%" in context(old, report_date=None)           # the report's year is not known
    # Compustat dates a 52-week filer's year at the month's end; both sources' customers of that year are sent.
    both = context([_row("BIG CO", 0.17), {**_row("Customer B", 0.11, period_end=date(2026, 6, 26)),
                                           "source": "sec/filings"}])
    assert "Customer B: 11.0%" in both and "BIG CO: 17.0%" in both
    assert "Customer A: 17.0%" in context([_row("Customer A", 0.17)], report_date=date(2026, 7, 2))


def test_the_message_names_the_newest_fiscal_year(context):
    assert "Newest fiscal year: the one that ended 2026-06-30\n" in context([])
    assert "Newest fiscal year" not in context([], report_date=None)


def test_a_share_quoted_from_receivables_is_taken_out_and_the_customer_stays():
    got = _checked("Acme accounted for 88% of accounts receivable at June 30, 2026.")
    assert (got["name"], got["type"], got["share"]) == ("Acme", "oem", None)
    assert "share_year" not in got and got["quote"].startswith("Acme accounted")
    # A share of sales is kept, also beside a receivable's figure.
    assert _checked("Acme accounted for 12% of net sales.", 0.12)["share"] == 0.12
    assert _checked("Acme was 12% of revenue and 22% of accounts receivable.", 0.12)["share"] == 0.12
    assert _checked("Acme is our largest customer.", 0.12)["share"] == 0.12
    # The receivable's own figure is taken out, whatever else the sentence says of sales.
    both = "Acme was 12% of revenue and 22% of our trade accounts receivable."
    assert _checked(both, 0.22)["share"] is None and _checked(both, 0.12)["share"] == 0.12
    assert _checked("Acme was 22% of accounts receivable; sales are seasonal.", 0.22)["share"] is None


def _customers(*rows, message: str) -> list[dict]:
    prof = sec_profile.parse(json.dumps({"summary": "S.", "customers": list(rows)}))
    return sec_profile.check(prof, message)["customers"]


def test_an_earlier_years_share_is_taken_out():
    row = {"name": "Acme", "share": 0.17, "share_year": 2025}

    def share(year_end: str):
        return _customers(row, message=f"Company: X\nNewest fiscal year: the one that ended {year_end}\n")[0]["share"]

    assert share("2026-08-27") is None              # Micron: 17% was 2025's
    assert share("2025-08-28") == 0.17
    assert share("2026-06-30") is None
    assert share("2026-01-31") == share("2026-03-31") == 0.17       # such a year may be called 2025
    assert _customers(row, message="Company: X")[0]["share"] == 0.17


def test_a_share_its_own_quote_gives_as_another_percent_is_taken_out():
    quote = "BP and Shell accounted for 33% and 17%, respectively, of our revenue."
    got = _customers({"name": "BP", "share": 0.324, "quote": quote}, {"name": "Shell", "share": 0.42, "quote": quote},
                     message=quote)
    assert [(c["name"], c["share"]) for c in got] == [("BP", 0.324), ("Shell", None)]


@pytest.mark.parametrize("share, quote, tagged", [
    (0.12, "Acme accounted for more than 10% of net sales.", ""),
    (0.12, "Customers of 10% or more of net sales are in the table below.", ""),
    (0.12, "Acme is a customer with sales greater than 10% of the total.", ""),
    (0.20, "Acme and Bolt together were 35% of net sales.", ""),
    (0.31, "Four customers accounted for approximately 97.5% of net sales.", ""),
    (0.105, "Acme accounted for 10,5% of revenue.", ""),
    (0.12, "Acme bought 40% of the units we sold.", "- Acme: 12.0% of revenue in the year ended 2026-06-30\n"),
    (0.12, "Acme bought 40% of the units we sold.", "- Acme: 12.4% of revenue in the year ended 2026-06-30\n"),
    (0.12, "Acme bought twelve percent of our output.", ""),
])
def test_a_percent_that_is_not_that_customers_own_leaves_the_share(share, quote, tagged):
    # Beside each, the same share is taken out when the quote does state another percent as the customer's own.
    message = f"Company: X\n{tagged}{quote}"
    assert _checked(quote, share, message)["share"] == share
    assert _checked("Acme accounted for 40% of net sales.", share)["share"] is None
    assert _checked("Acme accounted for 40% of net sales; no other customer exceeded 10%.", share)["share"] is None
    assert _checked("Two customers, Acme and Bolt, were 40% and 25% of net sales.", share)["share"] is None
    assert _checked("Two customers each accounted for 40% of net sales.", share)["share"] is None


def test_another_customers_tagged_share_does_not_save_a_wrong_one():
    quote = "Acme accounted for 40% of net sales."
    message = f"Company: X\n- Bolt: 12.0% of revenue in the year ended 2026-06-30\n{quote}"
    assert _checked(quote, 0.12, message)["share"] is None


def test_a_stand_in_name_goes_when_one_named_customer_has_its_share():
    def names(*rows) -> list[str]:
        return [c["name"] for c in _customers(*({"name": n, "share": s} for n, s in rows), message="Company: X")]

    assert names(("U.S. Government", 0.73), ("Customer One", 0.73)) == ["U.S. Government"]
    assert names(("Acme", 0.12), ("One customer", 0.12)) == ["Acme"]
    assert names(("Acme", 0.12), ("Major Customer A", 0.12)) == ["Acme"]
    beside = "Acme and one other customer each accounted for 12% of net sales."
    got = _customers({"name": "Acme", "share": 0.12}, {"name": "One customer", "share": 0.12, "quote": beside},
                     message=beside)
    assert [c["name"] for c in got] == ["Acme", "One customer"]
    assert names(("Acme", 0.11), ("Bolt", 0.11), ("Customer B", 0.11)) == ["Acme", "Bolt"]           # Liberty Energy
    # Two sources round one customer apart (NIO 18% and 18.5%, YB twice 34%); a lettered one is a customer of its own.
    assert names(("Customer A", 0.18), ("One customer", 0.185)) == ["Customer A"]
    assert names(("Customer", 0.34), ("One customer", 0.34)) == ["Customer"]
    assert names(("Customer A", 0.18), ("Customer B", 0.18), ("One customer", 0.3)) == [
        "Customer A", "Customer B", "One customer"]
    # Its own sentence, not the tagged list: about the same share is no proof that it is the same customer.
    for share, quote in ((0.12, "A second customer accounted for 12% of revenue."), (0.125, "One customer was 12.5%.")):
        got = _customers({"name": "Acme", "share": 0.12}, {"name": "One customer", "share": share, "quote": quote}, message=quote)
        assert [c["name"] for c in got] == ["Acme", "One customer"]
    assert names(("Acme", None), ("Customer B", None), ("Customer C", 0.2)) == ["Acme", "Customer B", "Customer C"]


def test_two_spellings_of_one_customer_are_one():
    names = ("AeroRep\u00fablica S.A.", "Aerorepublica SA", "Haisu Machinery Co., Ltd", "Haisu Machinery Co.Ltd",
             "Amazon.com, Inc.", "U.S.A.")
    got = _customers(*({"name": n} for n in names), message="Company: X")
    assert [c["name"] for c in got] == ["AeroRep\u00fablica S.A.", "Haisu Machinery Co., Ltd", "Amazon.com, Inc.",
                                        "U.S.A."]


def test_one_customer_under_a_short_and_a_long_name_stays_once():
    def names(*rows) -> list[str]:
        return [c["name"] for c in _customers(*({"name": n, "share": s} for n, s in rows), message="Company: X")]

    assert names(("Kenya Power & Lighting Co Ltd", 0.119), ("KPLC", 0.119)) == ["Kenya Power & Lighting Co Ltd"]
    assert names(("Vivid Army developer", 0.2), ("Vivid Army and related developer", 0.2)) == [
        "Vivid Army and related developer"]
    assert names(("Servicios Liverpool, S.A. de C.V.", None), ("Servicios Liverpool SA De CV", None)) == [
        "Servicios Liverpool, S.A. de C.V."]
    assert names(("Nevada Power", None), ("Sierra Power and Nevada Power", 0.138)) == ["Sierra Power and Nevada Power"]
    assert names(("Acme", 0.1), ("Acme Pacific", 0.2), ("Bolt", 0.1)) == ["Acme", "Acme Pacific", "Bolt"]
    quote = "Vivid Army and related developer contributed 20.2%, 30.1% and 40.3% of our revenue for 2026, 2025 and 2024, respectively."
    got = [{"name": n, "share": 0.202, "quote": quote} for n in ("Vivid Army developer", "Vivid Army and related developer")]
    assert [c["name"] for c in _customers(*got, message=quote)] == ["Vivid Army and related developer"]
    # Two sentences, one that says "each", or one with the figure twice speak of two customers.
    each = "Toyota and Toyota Tsusho each were 10% of revenue."
    twice = "Toyota and Toyota Tsusho were 10% and 10% of revenue, respectively."
    for one, two in ((each, each), (twice, twice), ("Toyota was 10% of revenue.", "Toyota Tsusho was 10% of revenue.")):
        got = _customers({"name": "Toyota", "share": 0.1, "quote": one}, {"name": "Toyota Tsusho", "share": 0.1, "quote": two},
                         message=f"{one}\n{two}")
        assert [c["name"] for c in got] == ["Toyota", "Toyota Tsusho"]


@pytest.mark.parametrize("name", ["10 Customers", "Top Five Customer", "Three Largest Clearing Members", "Customers",
                                  "No Single Customer", "Managed Care", "Medicare Advantage", "Distributors",
                                  "Other third-party payors", "Consumer & Retail", "State and local government",
                                  "Three largest wholesalers", "Several customers", "Business to business (B2B)", "Enterprise",
                                  "Aerospace & Defense", "Financial services", "Domestic Customers"])
def test_a_group_or_a_kind_of_customer_is_no_party_and_is_not_sent(context, name):
    assert _customers({"name": name, "share": 0.2}, {"name": "Acme", "share": 0.1}, message="Company: X")[0]["name"] == "Acme"
    assert f"- {name}" not in context([_row(name, 0.2), _row("Acme", 0.1)])


@pytest.mark.parametrize("name", ["Customer 1", "One customer", "Two Customer", "U.S. Government", "Medicare", "Walmart Inc",
                                  "BJ's Wholesale Club", "Best Buy", "Department of War", "7-Eleven Inc", "Dollar Tree",
                                  "Direct Energy", "Consumers Energy", "Enterprise Products Partners", "Partners HealthCare",
                                  "Top Customer", "Distributor"])
def test_a_party_with_a_name_or_a_label_stays(context, name):
    # Beside a group, which goes: a rule that drops nothing would pass this test otherwise.
    got = _customers({"name": "10 Customers", "share": 0.3}, {"name": name, "share": 0.2}, message="Company: X")
    assert [(c["name"], c["share"]) for c in got] == [(name, 0.2)]
    sent = context([_row("10 Customers", 0.3), _row(name, 0.2)])
    assert f"- {name}: 20.0% of revenue" in sent and "10 Customers" not in sent


def test_a_group_of_suppliers_is_dropped_and_a_supplier_stays():
    prof = sec_profile.parse(json.dumps({"summary": "S.", "suppliers": [{"name": "Five Unrelated Suppliers"},
                                                                        {"name": "Direct Energy"}, {"name": "Vendor A"}]}))
    assert [s["name"] for s in sec_profile.check(prof, "Company: X")["suppliers"]] == ["Direct Energy", "Vendor A"]


def test_a_vendor_tagged_among_the_customers_is_not_sent(context):
    user = context([_row("Vendor A", 0.2), _row("Two Supplier", 0.2), _row("Acme", 0.1)])
    assert "Vendor A" not in user and "Two Supplier" not in user and "- Acme: 10.0%" in user


def test_a_threshold_is_no_share():
    assert _checked("Acme and Bolt each accounted for more than 10% of revenue.", 0.1)["share"] is None
    assert _checked("Customers that were 10% or more of revenue: Acme.", 0.1)["share"] is None
    assert _checked("Acme was 10% of revenue; no other customer was more than 10%.", 0.1)["share"] == 0.1
    quote = "Customers that were 10% or more of revenue: Acme."
    assert _checked(quote, 0.11)["share"] == 0.11
    for words in ("more than ten percent", ">10%", "greater than or equal to 10%"):
        assert _checked(f"Acme was {words} of revenue.", 0.1)["share"] is None
    # Its own tagged line at the figure is taken at its word (Knowles); two named ones at it are a threshold (Tripadvisor).
    tag = "- {}: 10.0% of revenue in the year ended 2026-06-30\n"
    one = "Company: X\n" + tag.format("Customer B") + tag.format("Acme Inc")
    assert _checked(quote, 0.1, one + quote)["share"] == 0.1
    assert _checked(quote, 0.1, one + tag.format("Bolt") + quote)["share"] is None
    alone = _customers({"name": "One customer", "share": 0.1, "quote": "One customer was more than 10% of revenue."},
                       message=tag.format("One customer") + "One customer was more than 10% of revenue.")
    assert alone[0]["share"] is None


def test_a_share_of_a_part_of_the_sales_is_taken_out():
    assert _checked("Acme was 41.4% of the total aeronautical revenues.", 0.414)["share"] is None
    assert _checked("Acme was 34.8% of the segment's total net revenues.", 0.348)["share"] is None
    assert _checked("Acme, in the lease revenue line, was 12% of our total revenues.", 0.12)["share"] == 0.12
    for words in ("the revenue of our Aerospace segment", "our rental income", "lease income revenues", "the division's sales",
                  "segment revenue, versus 38% of sales last year"):
        assert _checked(f"Acme was 40% of {words}.", 0.4)["share"] is None
    for more in ("and 45% of Aerospace segment revenue", "in 2026; rental revenues are straight-line",
                 "excluding inter-segment sales"):
        assert _checked(f"Acme accounted for 22% of revenue {more}.", 0.22)["share"] == 0.22
    row = "Acme 13.4 % 14.3 % 14.6 %"
    head = "Customers {} Year ended December 31, 2023 2024 2025\u200b\n"
    for base, kept in (("based on the percentage of regulated revenues", None), ("Percentage of Asur Colombian Revenues", None),
                       ("percentage of total revenues", 0.146), ("", 0.146)):
        assert _checked(row, 0.146, f"Company: X\n{head.format(base)}{row}")["share"] == kept
    # The nearest heading counts, not one of another table above it.
    far = "Income as a percentage of segment revenues\n" + "Other text. " * 60 + "\nCustomers over 10% of total revenues\n"
    assert _checked(row, 0.146, f"Company: X\n{far}{row}")["share"] == 0.146
    # The quote's own percent is another one: it says nothing against the tagged share (CoreWeave of Core Scientific).
    tagged = "- Acme: 20.5% of revenue in the year ended 2026-06-30\n"
    quote = "Acme is 100% of our Colocation segment revenue."
    assert _checked(quote, 0.205, f"Company: X\n{tagged}{quote}")["share"] == 0.205


def test_a_segments_share_of_its_sales_is_a_share_of_a_part():
    """Valhi: "its" is the segment's; a company with one segment speaks of its own sales."""
    part = ("Our Component Products Segment\u2019s largest ten customers accounted for approximately 52% of its consolidated net "
            "sales, with a single customer accounting for 26% of its consolidated net sales.")
    assert _checked(part, share=0.26)["share"] is None
    both = "Our Component Products Segment\u2019s largest customer was 26% of its net sales and 3% of total consolidated net sales."
    assert _checked(both, share=0.26)["share"] is None and _checked(both, share=0.03)["share"] == 0.03
    whole = "The Company operates in one segment and Acme accounted for 26% of its consolidated net sales."
    assert _checked(whole, share=0.26)["share"] == 0.26


def test_a_share_of_a_part_of_the_year_is_none_of_the_year():
    """Prairie Operating: tagged as Customer One, 83%."""
    assert _checked("During the second half of 2025, two of our largest customers accounted for 83% and 10% of our revenues.",
                    share=0.83)["share"] is None
    for whole in ("Acme accounted for 12% of revenue in the year ended June 30, 2026 and 15% in the second half of 2025.",
                  "Acme accounted for 12% of our revenue in 2026. In the fourth quarter of 2026, Acme renewed its agreement."):
        assert _checked(whole, share=0.12)["share"] == 0.12


def test_a_share_sold_to_several_customers_is_no_ones_share():
    """EON Resources: the tag "Customer Four", 100%, is four customers."""
    def shares(text: str) -> list:
        tag = "Customer Four: 100.0% of revenue in the year ended 2026-06-30"
        return [c["share"] for c in _customers({"name": "Customer Four", "what": "company", "share": 1.0, "quote": tag},
                                               message=f"- {tag}\n{text}")]

    assert shares("The Company sold 100 % of its crude oil production to four and two customers for the years ended June 30, "
                  "2026 and 2025, respectively.") in ([], [None])
    for one in ("The Company sold 100 % of its crude oil production to one of its four customers.",
                "We sell primarily to three customers, the largest of which accounted for 100% of revenue."):
        assert shares(one) == [1.0]


def test_one_share_of_two_customers_together_is_no_share_of_each():
    def shares(quote: str) -> list:
        rows = ({"name": n, "share": 0.138, "quote": quote} for n in ("Sierra", "Nevada"))
        return [c["share"] for c in _customers(*rows, message=quote)]

    assert shares("Sierra and Nevada 136,730 13.8 133,108 15.1") == [None, None]
    assert shares("Sierra and Nevada each accounted for 13.8% of revenue.") == [0.138, 0.138]
    assert shares("Sierra and Nevada were 13.8% and 13.8% of revenue.") == [0.138, 0.138]
    assert shares("Sierra and Nevada both accounted for 13.8% of revenue.") == [0.138, 0.138]


def test_a_stand_in_and_the_name_from_two_chunks_become_one():
    def prof(name):
        return sec_profile.parse(json.dumps({"summary": "S.", "customers": [{"name": name, "share": 0.22}]}))

    merged, _ = sec_profile.merge_chunks([(prof("Customer B"), 10), (prof("Lenbrook"), 10)])
    assert [c["name"] for c in merged["customers"]] == ["Lenbrook"]
    merged, _ = sec_profile.merge_chunks([(prof("KPLC"), 10), (prof("Kenya Power & Lighting Co Ltd"), 10)])
    assert [c["name"] for c in merged["customers"]] == ["Kenya Power & Lighting Co Ltd"]


def test_a_receivables_quote_the_message_does_not_hold_loses_both_share_and_quote():
    got = _checked("Acme is 88% of our receivables.", message="Company: X\nAcme is a customer.")
    assert (got["share"], got["quote"]) == (None, "")


def test_a_customer_the_model_calls_a_kind_a_group_or_a_region_is_dropped():
    said = {"Dealer": "kind", "Medicaid MCO": "Kind", "Four Customer": "group", "Outside North America": "region",
            "Acme": "company", "Medicare": "agency", "Customer A": "unnamed customer", "Beta": "partner", "Gamma": None}
    got = _customers(*({"name": n, "what": w, "share": None} for n, w in said.items()), message="Company: X")
    assert [c["name"] for c in got] == ["Acme", "Medicare", "Customer A", "Beta", "Gamma"]
    assert all("what" not in c for c in got)                                # the stored answer keeps its shape
    # Medicare is one programme, whatever the model calls it; dropped names take no place from the customers after them.
    got = _customers(*({"name": f"Channel {i}", "what": "kind"} for i in range(25)), {"name": "Medicare", "what": "kind"},
                     *({"name": f"Firm {i}", "what": "company"} for i in range(20)), message="Company: X")
    assert [c["name"] for c in got][:2] == ["Medicare", "Firm 0"] and len(got) == 21
    got = _customers({"name": "U.S. Government", "what": "kind"}, {"name": "Medicaid", "what": "kind"},
                     {"name": "Acme", "what": "kind"}, {"name": "Acme", "what": "company"}, message="Company: X")
    assert [c["name"] for c in got] == ["U.S. Government", "Acme"]


def test_a_tagged_share_that_the_text_gives_to_something_else_is_taken_out():
    def share(name: str, pct: float, *text: str):
        tag = f"{name}: {pct:.1f}% of revenue in the year ended 2026-06-30"
        got = _customers({"name": name, "share": pct / 100, "quote": tag}, message="\n".join(("Company: X", f"- {tag}", *text)))
        return got[0]["share"]

    owed = "Customer 2 was 14% of total accounts receivable."
    assert share("Customer 2", 14, owed) is None
    assert share("Customer 2", 14, owed, "Customer 2 was 14% of revenue.") == 0.14
    assert share("Customer 2", 14, "* customer below 14% of accounts receivable") == 0.14
    assert share("Customer 2", 14, "Receivables from Customer 2 were 14% of the total.") is None
    assert share("Customer 2", 14, owed, "One distributor accounted for 14% of net sales.") == 0.14
    assert share("Customer 1", 14, owed) == 0.14                            # another label's receivables
    assert share("Acme", 14, owed) == 0.14                                  # a named customer's tag stands
    both = "Our two largest customers in the aggregate represented approximately 35% of net revenues."
    assert share("One customer", 35, both) is None and share("One customer", 11.5, both) == 0.115
    assert share("One customer", 35, "Two customers accounted for approximately 35% of net revenues.") is None
    assert share("One customer", 35, "One of our two customers accounted for 35% of net revenues.") == 0.35
    assert share("One customer", 35, "The largest of our three customers accounted for 35% of net revenues.") == 0.35
    assert share("Customer 2", 14, "Customer 2 accounted for 14% of both revenue and accounts receivable.") == 0.14
    own = "Customer A accounted for 35% of revenue."
    assert _customers({"name": "Customer A", "share": 0.35, "quote": own}, message=own + "\nTwo customers accounted for 35% "
                      "of accounts receivable.")[0]["share"] == 0.35
    assert share("Customer 1", 32, "In 2026, three customers accounted for 32%, 19% and 16% of revenue.") == 0.32
    assert share("Customer A", 10, "Our top 10 customers combined accounted for 62% of revenue.") == 0.1
    assert share("One customer", 10, "One customer accounted for greater than 10% of revenue.") is None
    assert share("One customer", 10, "One customer accounted for 10% of revenue.") == 0.1


def test_a_single_customer_of_a_threshold_is_no_customer():
    got = _customers(*({"name": n, "share": 0.02} for n in ("Any Single Customer", "Single Customer", "Single Source Ltd")),
                     message="Company: X")
    assert [c["name"] for c in got] == ["Single Source Ltd"]
    assert _customers({"name": "Single Customer", "share": 0.34}, message="Company: X")[0]["share"] == 0.34


def test_a_label_rounded_apart_from_a_named_customer_is_that_customer():
    def names(label: float, named: float, quote: str, of_named: str = "") -> list[str]:
        return [c["name"] for c in _customers({"name": "Acme", "share": named, "quote": of_named},
                                              {"name": "Customer A", "share": label, "quote": quote},
                                              message=f"{of_named}\n{quote}")]

    tag = "Customer A: 17.0% of revenue in the year ended 2026-06-30"
    assert names(0.17, 0.165, tag) == ["Acme"]                              # the tagged list only: the text rounds
    assert names(0.43, 0.431, "Customer A was 43.0% of revenue.") == ["Acme"]
    assert names(0.17, 0.165, "Customer A was 17% of revenue.") == ["Acme", "Customer A"]
    assert names(0.121, 0.12, "Customer A was 12.1% of revenue.", "Acme was 12.0% of revenue.") == ["Acme", "Customer A"]
    # One label for one name: the nearest.
    tags = [f"Customer {i}: {p}% of revenue in the year ended 2026-06-30" for i, p in ((1, "11.0"), (2, "11.5"))]
    got = _customers({"name": "Acme", "share": 0.11, "quote": "Acme was 11% of revenue."},
                     {"name": "Customer 1", "share": 0.11, "quote": tags[0]},
                     {"name": "Customer 2", "share": 0.115, "quote": tags[1]}, message="\n".join(tags) + " Acme was 11% of revenue.")
    assert [c["name"] for c in got] == ["Acme", "Customer 2"]


def test_a_label_of_another_word_beside_the_name_of_its_share_is_that_customer():
    """Tsakos tags its charterers twice, by letter and by name; "Charterer A" (17.0%) is Equinor (16.7%)."""
    tags = [f"{n}: {p}% of revenue in the year ended 2026-06-30" for n, p in
            (("Charterer A", "17.0"), ("Charterer B", "12.0"), ("Equinor ASA", "16.7"), ("Exxon", "12.1"))]
    rows = [{"name": n, "share": s, "quote": t}
            for (n, s), t in zip((("Charterer A", 0.17), ("Charterer B", 0.12), ("Equinor ASA", 0.167), ("Exxon", 0.121)), tags)]
    assert [c["name"] for c in _customers(*rows, message="\n".join(tags))] == ["Equinor ASA", "Exxon"]
    alone = _customers(rows[0], {"name": "Tenant Solutions Inc", "share": 0.3}, message="\n".join(tags))
    assert [c["name"] for c in alone] == ["Charterer A", "Tenant Solutions Inc"]


def test_a_customer_its_own_quote_shortens_is_one():
    long = {"name": "Teva Pharmaceutical Industries Ltd.", "share": None,
            "quote": "We won a contract with Teva Pharmaceutical Industries Ltd. (\u201cTeva\u201d) for its fleet."}
    got = _customers({"name": "Teva", "share": None}, long, {"name": "Cemex", "share": None}, message=long["quote"])
    assert [c["name"] for c in got] == [long["name"], "Cemex"]


def test_a_customer_named_again_in_brackets_is_one():
    got = _customers({"name": "AeroRepublica S.A. (COPA Airlines)", "share": 0.12}, {"name": "Copa Airlines", "share": None},
                     {"name": "Avianca", "share": None}, message="Company: X")
    assert [c["name"] for c in got] == ["AeroRepublica S.A. (COPA Airlines)", "Avianca"]


def test_a_customer_with_and_without_its_brackets_or_by_its_initials_is_one():
    def names(*rows) -> list[str]:
        return [c["name"] for c in _customers(*({"name": n, "share": s} for n, s in rows), message="Company: X")]

    air = "Aeroenlaces Nacionales, S. A. de C. V."
    assert names((f"{air} (VivaAerobus)", None), (air, None)) == [f"{air} (VivaAerobus)"]
    assert names(("LSEG", 0.05), ("London Stock Exchange Group", None)) == ["LSEG"]
    assert names(("LSEG", None), ("London Stock Exchange Group", None)) == ["London Stock Exchange Group"]
    assert names(("LSEG", 0.05), ("London Stock Exchange Group plc", None)) == ["LSEG"]
    assert names(("TSMC", None), ("Taiwan Semiconductor Manufacturing Company Limited", 0.2)) == [
        "Taiwan Semiconductor Manufacturing Company Limited"]
    assert names((f"{air} (VivaAerobus)", None), (air, 0.1)) == [air]
    assert names((air, None), ("LSEG", None), ("Legal Services", None)) == [air, "LSEG", "Legal Services"]


def test_a_label_without_a_share_goes_only_beside_a_customer_it_may_be():
    def names(*rows, message: str = "Company: X") -> list[str]:
        return [c["name"] for c in _customers(*({"name": n, "share": s} for n, s in rows), message=message)]

    tag = "- Customer J: 100.0% of revenue in the year ended 2026-06-30"
    core = (("CoreWeave", 0.205), ("One customer", 0.718), ("Customer J", None))
    assert names(*core, message=tag) == ["CoreWeave", "One customer"]
    assert names(*core) == [n for n, _ in core]                             # the text gives no figure of it: another one
    assert names(("Customer C", 0.47), ("One Customer", None)) == ["Customer C"]
    assert names(("Largest customer", None), ("One customer", 0.3)) == ["One customer"]
    assert names(("Customer A", 0.16), ("Customer J", None), message=tag) == ["Customer A", "Customer J"]
    assert names(("Acme", None), ("One customer", None)) == ["Acme", "One customer"]


def test_the_third_customer_is_no_group_unless_the_text_adds_them_up():
    def shares(name: str, pct: float, text: str = "") -> list:
        tag = f"{name}: {pct:.1f}% of revenue in the year ended 2026-06-30"
        got = _customers({"name": name, "what": "group", "share": pct / 100, "quote": tag}, message=f"- {tag}\n{text}")
        return [c["share"] for c in got]

    assert shares("Three Customer", 14) == [0.14] and shares("Three Customers", 14) == []
    assert shares("Four Customer", 88, "The Company had 4 customers accounting for more than 10% of its revenue each (the "
                  "combination of them represented 88 %).") == []
    assert shares("One customer", 22) == [] and _customers(
        {"name": "One customer", "share": 0.22}, message="One customer together with its affiliates accounted for 22% of "
        "revenue, and our five largest customers accounted for 50%.")[0]["share"] == 0.22


def test_a_market_or_a_region_of_the_customer_rows_is_not_sent(context):
    user = context([{**_row("Dealer", 0.89), "customer_type": "MARKET"}, {**_row("Overseas", 0.4), "customer_type": "GEOREG"},
                    {**_row("North America", 0.3), "member": "srt:NorthAmericaMember"},
                    {**_row("United States", 0.2), "member": "country:US"},
                    {**_row("Acme", 0.12), "customer_type": "COMPANY", "member": "x:AcmeMember"},
                    {**_row("US Navy", 0.11), "customer_type": "GOVDOM"}])
    assert "Acme: 12.0%" in user and "US Navy: 11.0%" in user
    assert not [n for n in ("Dealer", "Overseas", "North America", "United States") if n in user]


def test_the_prompt_states_the_two_rules_under_a_new_version():
    from revenuechaser.module_relatedness import config
    assert sec_profile.PROMPT_VERSION == config.PROMPT_VERSION == cp.PROFILE.prompt_version == "v3i"
    assert "accounts receivable" in sec_profile.SYSTEM and "never an earlier year's" in sec_profile.SYSTEM
    assert "never list regions as segments" in sec_profile.SYSTEM
    assert "without its name is listed too" in sec_profile.SYSTEM and "only a part of the sales" in sec_profile.SYSTEM
    assert all(f'"{w}"' in sec_profile.SYSTEM for w in sec_profile.WHATS)
    assert "a supplier is a company the text names as selling or providing" in sec_profile.SYSTEM
