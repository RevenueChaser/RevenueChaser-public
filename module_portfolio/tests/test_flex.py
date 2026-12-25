"""#1818: IBKR's report as rows. Every value is the report's own, and every error names a field and never a value."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_portfolio import flex
from revenuechaser.module_portfolio.tests import flex_xml as xml


def _one(body: bytes) -> dict:
    [account] = flex.parse(body)
    return account


def test_a_report_gives_its_day_its_positions_and_the_value_of_each_day():
    got = _one(xml.report())
    assert got["report"] == {
        "report_date": date(2026, 12, 23), "account": "…789", "period_from": date(2025, 12, 24),
        "period_to": date(2026, 12, 23), "generated_at": "20261224;011500", "base_currency": "EUR", "positions": 6,
        "net_value": pytest.approx(1000 + 4500 + 3600 + 2000 - 270 + 4410 - 540), "adds_up": True, "off_kinds": None}
    assert [v["value_date"] for v in got["values"]] == [date(2026, 12, 22), date(2026, 12, 23)]
    assert {c["currency"]: c["amount"] for c in got["cash"]} == {"EUR": 550.0, "USD": 500.0}, "the total is no currency"


def test_a_value_is_the_reports_own_and_only_the_rate_is_applied():
    by = {p["conid"]: p for p in _one(xml.report())["positions"]}
    assert by["101"]["value"] == 5000 and by["101"]["value_base"] == 4500
    assert by["105"]["value"] == 4900, "a bond is quoted per 100: quantity times price would say 490,000"
    assert by["104"]["value"] == -300 and by["104"]["expiry"] == date(2027, 1, 15) and by["104"]["put_call"] == "C"


def test_only_a_dollar_listing_on_a_us_exchange_gets_our_ticker():
    rows = (*xml.POSITIONS, xml.position("FFFF", "107", 1, 10.0, 10.0, listingExchange="LSE"))
    by = {p["conid"]: p["ticker"] for p in _one(xml.report(xml.statement(rows)))["positions"]}
    assert by == {"101": "AAAA", "102": "BB-B", "103": None, "104": "AAAA", "105": None, "106": "EEEE", "107": None}


def test_lots_beside_their_summary_are_not_counted_twice():
    lot = {**xml.POSITIONS[0], "levelOfDetail": "LOT", "position": "60"}
    assert _one(xml.report(xml.statement((xml.POSITIONS[0], lot))))["report"]["positions"] == 1
    with pytest.raises(flex.ReportError, match="Tick Summary"):
        flex.parse(xml.report(xml.statement((lot,))))


def test_a_report_broken_out_by_day_uses_the_newest_days_positions_and_every_days_value():
    old = xml.statement(xml.POSITIONS[:1], values=[xml.value_day("20261222", xml.POSITIONS[:1])], to="20261222")
    new = xml.statement(values=[xml.value_day("20261223")])
    got = _one(xml.report(new, old))
    assert got["report"]["positions"] == 6 and len(got["values"]) == 2


def test_two_accounts_stay_apart_and_two_alike_are_refused():
    other = xml.statement(xml.POSITIONS[:1], account="DEMO-ACCOUNT-456")
    assert [a["report"]["account"] for a in flex.parse(xml.report(xml.statement(), other))] == ["…789", "…456"]
    with pytest.raises(flex.ReportError, match="same three characters"):
        flex.parse(xml.report(xml.statement(), xml.statement(account="OTHER-789")))


def test_a_sum_that_differs_from_the_reports_own_figure_is_said_and_not_refused():
    day = xml.value_day("20261223")
    got = _one(xml.report(xml.statement(values=[{**day, "stock": str(float(day["stock"]) * 1.02)}])))["report"]
    assert got["adds_up"] is False and got["off_kinds"] == "stock"
    got = _one(xml.report(xml.statement(values=[{**day, "stock": str(float(day["stock"]) * 1.004)}])))["report"]
    assert got["adds_up"] is True


def test_no_positions_is_a_report_only_when_the_account_value_has_none_either():
    empty = _one(xml.report(xml.statement((), values=[xml.value_day("20261223", ())])))
    assert empty["report"]["positions"] == 0 and empty["report"]["report_date"] == date(2026, 12, 23)
    with pytest.raises(flex.ReportError, match="Open Positions is empty"):
        flex.parse(xml.report(xml.statement((), values=[xml.value_day("20261223")])))


@pytest.mark.parametrize("field", flex.POSITION_FIELDS)
def test_a_field_not_ticked_is_named(field):
    row = {k: v for k, v in xml.POSITIONS[0].items() if k != field}
    with pytest.raises(flex.ReportError, match=f"no field {field}"):
        flex.parse(xml.report(xml.statement((row,), values=[xml.value_day("20261223", xml.POSITIONS[:1])])))


@pytest.mark.parametrize("field", flex.OPTION_FIELDS)
def test_an_option_without_its_terms_is_named_and_a_share_needs_none_of_them(field):
    share, option = ({k: v for k, v in p.items() if k != field} for p in (xml.POSITIONS[0], xml.POSITIONS[3]))
    with pytest.raises(flex.ReportError, match=f"no field {field}"):
        flex.parse(xml.report(xml.statement((option,))))
    assert _one(xml.report(xml.statement((share,))))["report"]["positions"] == 1


@pytest.mark.parametrize("shape, ok", [("20261223", True), ("2026-12-23", True), ("23-Dec-26", True), ("12/23/2026", False)])
def test_a_date_that_could_be_read_two_ways_is_refused(shape, ok):
    rows = ({**xml.POSITIONS[0], "reportDate": shape},)
    body = xml.report(xml.statement(rows, values=[xml.value_day("20261223", rows)]))
    if ok:
        assert _one(body)["report"]["report_date"] == date(2026, 12, 23)
    else:
        with pytest.raises(flex.ReportError, match="yyyyMMdd"):
            flex.parse(body)


@pytest.mark.parametrize("body, said", [
    (b"no xml", "not readable"),
    (b"<!DOCTYPE x [<!ENTITY a 'b'>]><FlexQueryResponse/>", "not readable"),
    (b"<FlexQueryResponse/>", "no account"),
    (xml.report(xml.statement(values=[])), "no Net Asset Value"),
    (xml.report(xml.statement(({**xml.POSITIONS[0], "position": "PLANTED-4711"},))), "no number"),
    (xml.report(xml.statement((xml.POSITIONS[0], xml.POSITIONS[0]))), "twice"),
])
def test_an_unusable_report_says_what_is_wrong_and_no_value(body, said):
    with pytest.raises(flex.ReportError, match=said) as caught:
        flex.parse(body)
    assert "4711" not in str(caught.value) and caught.value.__context__ is None
