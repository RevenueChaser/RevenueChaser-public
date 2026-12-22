"""``segment_revenue.revenue_split`` (#2208): which product rows of an annual report add up to the revenue, which are
the same money again, and where nothing adds up. Every company and number here is invented."""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings, fx_rates, segment_split, tables

from . import fund_fixture as fx


def _split(total, *rows):
    """``{segment: label}`` of ``(segment, value, tables...)`` rows against ``total``."""
    rows = [{"axis": "product", "segment": n, "value": v, "report_tables": list(t) or None} for n, v, *t in rows]
    return dict(zip([r["segment"] for r in rows], segment_split.split(rows, total)))


def test_a_list_that_adds_up_is_all_part():
    assert _split(1_000.0, ("Pumps", 600.0), ("Valves", 390.0)) == {"Pumps": "part", "Valves": "part"}


def test_two_views_of_the_same_money_keep_the_finer_table():
    assert _split(1_000.0, ("Product", 700.0, "Income"), ("Service", 300.0, "Income"), ("Pumps", 450.0, "Note"),
                  ("Valves", 250.0, "Note"), ("Repair", 300.0, "Note")) == {
        "Product": "overlap", "Service": "overlap", "Pumps": "part", "Valves": "part", "Repair": "part"}


def test_the_one_parent_in_a_list_is_the_overlap():
    assert _split(1_000.0, ("Equipment", 700.0, "Note"), ("Pumps", 450.0, "Note"), ("Valves", 250.0, "Note"),
                  ("Repair", 300.0, "Note")) == {
        "Equipment": "overlap", "Pumps": "part", "Valves": "part", "Repair": "part"}


def test_a_parent_two_rows_could_be_is_not_guessed():
    assert set(_split(1_000.0, ("A", 500.0), ("B", 500.0), ("C", 500.0)).values()) == {"over"}


def test_a_parent_inside_one_table_is_found_when_another_table_stands_beside_it():
    got = _split(1_000.0, ("Goods", 610.0, "Other"), ("Rest", 100.0, "Other"), ("Equipment", 700.0, "Note"),
                 ("Pumps", 450.0, "Note"), ("Valves", 250.0, "Note"), ("Repair", 300.0, "Note"))
    assert [k for k, v in got.items() if v == "part"] == ["Pumps", "Valves", "Repair"]
    assert {v for k, v in got.items() if k in ("Goods", "Rest", "Equipment")} == {"overlap"}


def test_the_revenue_itself_as_a_row_is_the_part_only_when_nothing_finer_adds_up():
    assert _split(1_000.0, ("All", 1_000.0, "Income"), ("Pumps", 200.0, "Note"), ("Valves", 90.0, "Note")) == {
        "All": "part", "Pumps": "overlap", "Valves": "overlap"}


def test_a_list_nothing_explains_says_on_which_side_it_misses():
    assert set(_split(1_000.0, ("Pumps", 300.0), ("Valves", 90.0)).values()) == {"under"}
    assert set(_split(1_000.0, ("Pumps", 900.0), ("Valves", 440.0)).values()) == {"over"}


def test_without_a_revenue_nothing_is_said():
    assert set(_split(None, ("Pumps", 300.0)).values()) == {None} == set(_split(0.0, ("Pumps", 300.0)).values())


# ── Through the build ─────────────────────────────────────────────────────────────────────────────────────────

def _report(currency: str, **members: str) -> str:
    """An annual report whose products (``member=value``) are tagged in ``currency``, and one country row."""
    year = ("2024-07-01", "2025-06-30")
    revenue = "us-gaap:Revenues"
    contexts = "".join(fx._ctx(f"c-{m}", *year, {"srt:ProductOrServiceAxis": f"msft:{m}Member"}) for m in members)
    contexts += fx._ctx("c-us", *year, {"srt:StatementGeographicalAxis": "country:US"})
    facts = "".join(fx._ix(revenue, f"c-{m}", v, unit="cur", scale="0") for m, v in members.items())
    facts += fx._ix(revenue, "c-us", "281,000", unit="cur", scale="0")
    return ('<html><body><div style="display:none"><ix:header><ix:resources>' + contexts +
            f'<xbrli:unit id="cur"><xbrli:measure>iso4217:{currency}</xbrli:measure></xbrli:unit>'
            "</ix:resources></ix:header></div><p>Item 1. Business</p>" + facts + "</body></html>")


@pytest.fixture
def build(monkeypatch, http_mock):
    """The company's facts (revenue 281,000 USD for the year), then its annual report: ``{segment: label}``."""
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()

    def _run(report: str, facts_first: bool = True) -> dict:
        fx.sec_routes(http_mock, {"789019": fx.msft_facts()})
        if facts_first:
            fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
        fx.filing_routes(http_mock, {"789019": fx.submissions(789019, fx.MSFT_FILINGS)},
                         {"msft-10k.htm": report, "msft-def14a.htm": fx.proxy()})
        check = fx.run(filings.NAME, mode="backfill", to="2026-10-28")
        assert check["result"] == "changed", check["note"]
        return dict(fx.q("SELECT segment, revenue_split FROM segment_revenue"))
    return _run


def test_the_served_product_rows_are_labelled_and_no_other_axis_is(build):
    assert build(_report("USD", Equipment="200,000", Pumps="150,000", Valves="50,000", Repair="81,000")) == {
        "Equipment": "overlap", "Pumps": "part", "Valves": "part", "Repair": "part", "US": None}
    assert fx.q("SELECT sum(value) FROM segment_revenue WHERE revenue_split = 'part'") == [(281_000.0,)]


def test_a_report_in_its_own_currency_is_compared_in_that_currency(build, monkeypatch):
    """The revenue is served in USD and the rows stay as the report has them: 1,405,000 CNY at 0.2, the mean of the
    fiscal year (its last day's rate is 0.15), is 281,000 USD."""
    rates = fx_rates.index_rates([("CNY", "2024-07-01", 0.25), ("CNY", "2025-06-30", 0.15)])
    monkeypatch.setattr(tables.fx_rates, "held_rates", lambda: rates)
    # The report's year starts a week late and ends two days early: the rate is still that of the revenue's own span.
    report = _report("CNY", Pumps="1,000,000", Valves="405,000")
    assert build(report.replace("2024-07-01", "2024-07-08").replace("2025-06-30", "2025-06-28")) == {
        "Pumps": "part", "Valves": "part", "US": None}


def test_a_currency_with_no_rate_is_not_labelled(build, monkeypatch):
    monkeypatch.setattr(tables.fx_rates, "held_rates", dict)
    assert set(build(_report("CNY", Pumps="1,000,000", Valves="405,000")).values()) == {None}


def test_the_labels_follow_a_revenue_that_arrives_after_the_report(build):
    report = _report("USD", Equipment="200,000", Pumps="150,000", Valves="50,000", Repair="81,000")
    assert set(build(report, facts_first=False).values()) == {None}
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-29")
    assert dict(fx.q("SELECT segment, revenue_split FROM segment_revenue")) == {
        "Equipment": "overlap", "Pumps": "part", "Valves": "part", "Repair": "part", "US": None}


def test_two_members_that_read_the_same_are_labelled_apart(build):
    """``us-gaap:EquipmentMember`` (the parent) and the filer's own ``msft:EquipmentMember`` are both "Equipment"."""
    report = _report("USD", Total="200,000", Equipment="150,000", Valves="50,000", Repair="81,000")
    build(report.replace("msft:TotalMember", "us-gaap:EquipmentMember"))
    assert dict(fx.q("SELECT member, revenue_split FROM segment_revenue WHERE axis = 'product'")) == {
        "us-gaap:EquipmentMember": "overlap", "msft:EquipmentMember": "part", "msft:ValvesMember": "part",
        "msft:RepairMember": "part"}
