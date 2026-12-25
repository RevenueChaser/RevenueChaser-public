"""#2928 (avo, 25 Dec 2026): ``company.profile`` v3f gives a customer's share of total sales, of the newest year only.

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

    def of(rows: list[dict], report_date=YEAR_END) -> str:
        monkeypatch.setattr(read, "customers", lambda cik: rows)
        got = {"doc": {"cik": "1", "accession": "a", "report_date": report_date}, "text": "We make things."}
        return sec_profile.build_user("X", "We make things.", cp._context("1", {}, got))
    return of


def test_a_receivables_share_is_not_sent_as_a_customers_share(context):
    user = context([_row("Customer A", 0.88, "accounts_receivable"), _row("Customer B", 0.31, None),
                    _row("Customer C", 0.12)])
    assert "Customer C: 12.0% of revenue in the year ended 2026-06-30" in user
    assert "- Customer A\n" in user and "- Customer B\n" in user           # still named, without the figure
    assert "88.0%" not in user and "31.0%" not in user


def test_a_customer_with_both_bases_keeps_its_share_of_revenue_once(context):
    user = context([_row("Customer A", 0.40, "accounts_receivable"), _row("Customer A", 0.22)])
    assert user.count("Customer A") == 1 and "Customer A: 22.0% of revenue" in user


def test_customers_of_an_earlier_year_than_the_report_are_not_sent(context):
    old = [_row("Customer A", 0.17, period_end=date(2025, 6, 30))]
    assert "Customer A" not in context(old)
    assert "Customer A: 17.0%" in context(old, report_date=None)           # the report's year is not known
    # Compustat dates a 52-week filer's year at the month's end.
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


def test_a_receivables_quote_the_message_does_not_hold_loses_both_share_and_quote():
    got = _checked("Acme is 88% of our receivables.", message="Company: X\nAcme is a customer.")
    assert (got["share"], got["quote"]) == (None, "")


def test_the_prompt_states_the_two_rules_under_a_new_version():
    from revenuechaser.module_relatedness import config
    assert sec_profile.PROMPT_VERSION == config.PROMPT_VERSION == cp.PROFILE.prompt_version == "v3f"
    assert "accounts receivable" in sec_profile.SYSTEM and "never an earlier year's" in sec_profile.SYSTEM
