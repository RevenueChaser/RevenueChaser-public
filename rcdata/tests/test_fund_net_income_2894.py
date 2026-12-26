"""#2894 in the served rows: the shareholders' net income with its provenance, and the group's profit beside it."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

DAY = date(2025, 12, 31)


def _one(val, accn="0000000003-26-000001", filed="2026-02-20", form="10-K"):
    return fx._fact(val, "2025-12-31", accn, filed, form, "FY", 2025, "2025-01-01")


def _rows(taxonomy: str, tags: dict) -> dict:
    body = {"cik": 3, "entityName": "Two Owners Co", "facts": {
        taxonomy: {tag: {"units": {"USD": found}} for tag, found in tags.items()}}}
    return {r["field"]: r for r in facts.fact_rows(body, "3")[0] if r["period_type"] == facts.ANNUAL}


def test_both_figures_are_served_each_with_its_own_first_report():
    rows = _rows("us-gaap", {"NetIncomeLoss": [_one(984)], "ProfitLoss": [_one(4_357)]})
    assert {f: (rows[f]["value"], rows[f]["first_value"], rows[f]["period_end"])
            for f in ("net_income", "net_income_incl_minority")} == {
        "net_income": (984, 984, DAY), "net_income_incl_minority": (4_357, 4_357, DAY)}


def test_a_later_filing_of_the_shareholders_part_does_not_make_the_groups_its_first_report():
    # TTEC 2025: the 10-K tags both, the proxy repeats ``NetIncomeLoss``, so only ``ProfitLoss`` still names the 10-K.
    proxy = _one(-192, accn="0000000003-26-000009", filed="2026-04-10", form="DEF 14A") | {"fp": None}
    row = _rows("us-gaap", {"NetIncomeLoss": [_one(-192), proxy], "ProfitLoss": [_one(-185)]})["net_income"]
    assert (row["value"], row["accn"], row["first_value"], row["first_accn"]) == (
        -192, "0000000003-26-000001", -192, "0000000003-26-000001")


def test_a_computed_net_income_has_no_first_reported_value():
    # ``_first`` would find ``ProfitLoss`` on the span and give the group's figure as the first report of this one.
    rows = _rows("us-gaap", {"ProfitLoss": [_one(4_357)],
                             "NetIncomeLossAttributableToNoncontrollingInterest": [_one(3_373)]})
    row = rows["net_income"]
    assert (row["value"], row["accn"], row["filed"], row["derived"]) == (
        984, "0000000003-26-000001", date(2026, 2, 20), False)
    assert [row.get(k) for k in ("first_value", "first_accn", "first_filed")] == [None] * 3
    assert rows["net_income_incl_minority"]["first_value"] == 4_357


def test_a_net_income_from_the_eps_line_has_that_lines_first_report():
    later = _one(80, accn="0000000003-27-000001", filed="2027-02-20")
    row = _rows("us-gaap", {"ProfitLoss": [_one(228)],
                            "NetIncomeLossAvailableToCommonStockholdersBasic": [_one(81), later]})["net_income"]
    assert (row["value"], row["accn"], row["first_value"], row["first_accn"]) == (
        80, "0000000003-27-000001", 81, "0000000003-26-000001")


def test_an_ifrs_filer_gets_the_owners_part_and_the_groups_and_the_minority_tag_makes_no_filer_ifrs():
    def one(val):
        return [_one(val, form="20-F")]
    rows = _rows("ifrs-full", {"ProfitLossAttributableToOwnersOfParent": one(70), "ProfitLoss": one(100)})
    assert (rows["net_income"]["value"], rows["net_income_incl_minority"]["value"]) == (70, 100)
    rows = _rows("ifrs-full", {"ProfitLossAttributableToNoncontrollingInterests": one(30), "ProfitLoss": one(100)})
    assert (rows["net_income"]["value"], rows["net_income_incl_minority"]["value"]) == (70, 100)
    body = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [_one(984)]}}},
                      "ifrs-full": {"ProfitLossAttributableToNoncontrollingInterests": {"units": {"USD": [
                          fx._fact(1, "2026-12-31", "x", "2027-02-20", "10-K", "FY", 2026, "2026-01-01")]}}}}}
    assert facts.reads_ifrs(body) is False
