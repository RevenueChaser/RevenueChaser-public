"""Revenue by country on the Fundamentals card (#1351): the annual report's areas beside Compustat's single-country
segments of the same fiscal year, a 2 % band, and the areas that are not compared named by reason. Display only."""
from __future__ import annotations

from datetime import date

from revenuechaser.module_fundamentals import countries, report

FY = date(2025, 12, 31)


def _ours(member, value, segment=None, end=FY, unit="USD"):
    return {"cik": "1", "axis": "geographic", "source": countries.OURS, "member": member, "value": value,
            "segment": segment or member.split(":")[-1], "period_end": end, "unit": unit}


def _cs(member, value, end=FY):
    return {"cik": "1", "axis": "geographic", "source": countries.COMPUSTAT, "member": member, "value": value,
            "segment": "x", "period_end": end, "unit": "USD"}


def test_each_area_is_compared_or_named_by_why_not():
    rows = [_ours("country:US", 1000.0), _ours("country:DE", 200.0), _ours("country:JP", 100.0),
            _ours("country:CN", 90.0), _ours("srt:EuropeMember", 300.0, "Europe"), _ours("stpr:CA", 5.0),
            _ours("eeft:OtherCountriesMember", 50.0, "Other Countries"),
            _ours("country:FR", 70.0, end=date(2024, 12, 31)),            # an older report: not this card's year
            _cs("country:US", 1010.0), _cs("country:DE", 205.0), _cs("country:JP", 130.0),
            _cs("country:FR", 70.0),                                       # a country we do not list this year
            _cs("country:CN", 999.0, end=date(2025, 6, 30)),               # another fiscal year: not paired
            _cs("region:EUROPE", 310.0), _cs("GEOSEG 7", 40.0)]
    got = countries.company(rows)
    assert got["period_end"] == "2025-12-31" and got["unit"] == "USD"
    assert [(r["label"], r["kind"], r["compustat"]) for r in got["rows"]] == [
        ("US", "agree", 1010.0), ("Europe", "region", None), ("DE", "differ", 205.0), ("JP", "differ", 130.0),
        ("CN", "no_compustat", None), ("Other Countries", "no_peer", None), ("CA", "state", None)]
    assert round(got["rows"][0]["diff"], 4) == round(1000 / 1010 - 1, 4)
    assert got["summary"] == {"areas": 7, "compared": 3, "agree": 1, "no_compustat": 1, "region": 1, "state": 1,
                              "no_peer": 1}


def test_the_band_is_two_percent_of_the_larger_figure():
    assert countries.company([_ours("country:US", 100.0), _cs("country:US", 102.0)])["rows"][0]["kind"] == "agree"
    assert countries.company([_ours("country:US", 100.0), _cs("country:US", 102.1)])["rows"][0]["kind"] == "differ"


def test_a_compustat_year_pairs_within_seven_days_only():
    near = countries.company([_ours("country:US", 100.0), _cs("country:US", 100.0, end=date(2026, 1, 7))])
    far = countries.company([_ours("country:US", 100.0), _cs("country:US", 100.0, end=date(2026, 1, 8))])
    assert near["rows"][0]["kind"] == "agree" and far["rows"][0]["kind"] == "no_compustat"


def test_no_annual_report_row_is_no_block():
    assert countries.company([_cs("country:US", 100.0)]) is None
    assert countries.country_revenue(["AAA"], rows=[_cs("country:US", 100.0)], cik_of={"AAA": "1"}) == {}


def test_country_revenue_by_ticker_and_the_one_summary_row():
    rows = [_ours("country:US", 100.0), _cs("country:US", 100.0), {**_ours("country:GB", 9.0), "cik": "2"}]
    got = countries.country_revenue(["AAA", "BBB", "CCC"], rows=rows, cik_of={"AAA": "1", "BBB": "2"})
    assert sorted(got) == ["AAA", "BBB"]
    assert countries.board_summary(got) == {"companies": 2, "areas": 2, "compared": 1, "agree": 1,
                                            "no_compustat": 1, "region": 0, "state": 0, "no_peer": 0}


def _page(block, summary=None):
    html, _ = report._render({"candidates": [{"ticker": "AGCO", "name": "AGCO", "gates": {}, "countries": block}],
                              "country_summary": summary}, inline=True)
    return html


def test_the_card_carries_a_countries_button_and_the_modal_its_table():
    block = countries.company([_ours("country:US", 4.2e9), _cs("country:US", 4.2e9),
                               _ours("agco:EMEMember", 1.1e9, "EME")])
    html = _page(block, countries.board_summary({"AGCO": block}))
    assert "function openCountries" in html and "function geoLine" in html
    assert '"countries"' in html and '"EME"' in html                     # the block rides in the page (inline)
    assert "Revenue by country: <b>1</b> companies, 2 areas; <b>1 of 1</b> countries within 2% of Compustat" in html
    assert "1 filer&#x27;s own labels" in html or "1 filer's own labels" in html
    assert "Countries</b> on a card" in html                             # the help box says what it is


def test_no_block_no_summary_line():
    html = _page(None)
    assert 'class="geo-sum"' not in html
