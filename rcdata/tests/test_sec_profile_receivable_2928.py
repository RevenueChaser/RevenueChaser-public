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
    assert names(("Acme", 0.11), ("Bolt", 0.11), ("Customer B", 0.11)) == ["Acme", "Bolt", "Customer B"]
    assert names(("Acme", None), ("Customer B", None), ("Customer C", 0.2)) == ["Acme", "Customer B", "Customer C"]


def test_two_spellings_of_one_customer_are_one():
    names = ("AeroRep\u00fablica S.A.", "Aerorepublica SA", "Haisu Machinery Co., Ltd", "Haisu Machinery Co.Ltd",
             "Amazon.com, Inc.", "U.S.A.")
    got = _customers(*({"name": n} for n in names), message="Company: X")
    assert [c["name"] for c in got] == ["AeroRep\u00fablica S.A.", "Haisu Machinery Co., Ltd", "Amazon.com, Inc.",
                                        "U.S.A."]


def test_a_stand_in_and_the_name_from_two_chunks_become_one():
    def prof(name):
        return sec_profile.parse(json.dumps({"summary": "S.", "customers": [{"name": name, "share": 0.22}]}))

    merged, _ = sec_profile.merge_chunks([(prof("Customer B"), 10), (prof("Lenbrook"), 10)])
    assert [c["name"] for c in merged["customers"]] == ["Lenbrook"]


def test_a_receivables_quote_the_message_does_not_hold_loses_both_share_and_quote():
    got = _checked("Acme is 88% of our receivables.", message="Company: X\nAcme is a customer.")
    assert (got["share"], got["quote"]) == (None, "")


def test_the_prompt_states_the_two_rules_under_a_new_version():
    from revenuechaser.module_relatedness import config
    assert sec_profile.PROMPT_VERSION == config.PROMPT_VERSION == cp.PROFILE.prompt_version == "v3g"
    assert "accounts receivable" in sec_profile.SYSTEM and "never an earlier year's" in sec_profile.SYSTEM
    assert "never list regions as segments" in sec_profile.SYSTEM
    assert "without its name is listed too" in sec_profile.SYSTEM and "only a part of the sales" in sec_profile.SYSTEM
