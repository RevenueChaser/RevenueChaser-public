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
        ("US", "agree", 1010.0), ("Europe", "differ", 380.0), ("DE", "differ", 205.0), ("JP", "differ", 130.0),
        ("CN", "no_compustat", None), ("Other Countries", "no_peer", None), ("CA", "state", None)]
    assert round(got["rows"][0]["diff"], 4) == round(1000 / 1010 - 1, 4)
    assert got["rows"][1]["basis"] == "region" and got["rows"][0]["basis"] == "country"
    assert got["rows"][1]["compustat_countries"] == ["FR"]             # DE is our own row: never added
    assert got["summary"] == {"areas": 7, "compared": 3, "agree": 1, "regions_compared": 1, "regions_agree": 0,
                              "no_compustat": 1, "region": 0, "state": 1, "no_peer": 1}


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


def test_a_report_not_in_usd_is_not_compared_with_compustats_usd_2273():
    # #2273 item 13 (13 Dec copy): 1070304 files its areas in JPY, Compustat's are USD; every row read "differ".
    rows = [_ours("country:JP", 9_190_903_000_000.0, unit="JPY"), _cs("country:JP", 20_948_429_000.0)]
    assert countries.company(rows) is None
    assert countries.country_revenue(["AAA"], rows=rows, cik_of={"AAA": "1"}) == {}
    assert countries.company([_ours("country:US", 100.0, unit=None), _cs("country:US", 100.0)])["rows"][0][
        "kind"] == "agree"                                                  # no unit stated reads as USD, as before


def test_country_revenue_by_ticker_and_the_one_summary_row():
    rows = [_ours("country:US", 100.0), _cs("country:US", 100.0), {**_ours("country:GB", 9.0), "cik": "2"}]
    got = countries.country_revenue(["AAA", "BBB", "CCC"], rows=rows, cik_of={"AAA": "1", "BBB": "2"})
    assert sorted(got) == ["AAA", "BBB"]
    assert countries.board_summary(got) == {"companies": 2, "areas": 2, "compared": 1, "agree": 1,
                                            "regions_compared": 0, "regions_agree": 0,
                                            "no_compustat": 1, "region": 0, "state": 0, "no_peer": 0}


# Option A (avo, 7 Dec 2026 13:35 Amsterdam): each of our region labels against Compustat's one region code.
OPTION_A = {"us-gaap:NonUsMember": "OTHER", "srt:EuropeMember": "EUROPE", "srt:NorthAmericaMember": "N_AMER",
            "srt:AmericasMember": "AMERICAS", "srt:AsiaMember": "ASIA", "srt:LatinAmericaMember": "L_AMER",
            "srt:SouthAmericaMember": "S_AMER", "srt:AfricaMember": "AFRICA", "us-gaap:MiddleEastMember": "MID_EAST",
            "us-gaap:EuropeanUnionMember": "EUR_UN", "srt:CentralAmericaMember": "C_AMER"}


def test_each_region_label_is_compared_with_its_one_compustat_code_option_a():
    for member, code in OPTION_A.items():
        got = countries.company([_ours(member, 100.0), _cs("region:" + code, 101.0)])
        row = got["rows"][0]
        assert (row["kind"], row["compustat"], row["basis"]) == ("agree", 101.0, "region"), member
        assert got["summary"]["regions_compared"] == 1 and got["summary"]["regions_agree"] == 1
        assert got["summary"]["compared"] == 0                            # countries are counted apart


def test_a_region_is_never_paired_with_another_labels_code():
    got = countries.company([_ours("srt:EuropeMember", 100.0), _cs("region:OTHER", 100.0),
                             _cs("region:EMEA", 100.0), _cs("country:DE", 100.0)])
    assert got["rows"][0]["kind"] == "no_compustat" and got["rows"][0]["compustat"] is None


def test_non_us_takes_other_first_and_rest_of_world_only_without_it():
    both = countries.company([_ours("us-gaap:NonUsMember", 100.0), _cs("region:OTHER", 100.0),
                              _cs("region:R_WORLD", 40.0)])
    world = countries.company([_ours("us-gaap:NonUsMember", 100.0), _cs("region:R_WORLD", 100.0)])
    assert both["rows"][0]["compustat"] == 100.0 and world["rows"][0]["kind"] == "agree"


def test_asia_pacific_and_emea_stay_not_compared():
    got = countries.company([_ours("srt:AsiaPacificMember", 100.0, "Asia Pacific"), _ours("us-gaap:EMEAMember", 90.0),
                             _cs("region:ASIA", 100.0), _cs("region:EUROPE", 90.0), _cs("region:PAC_RIM", 100.0)])
    assert [(r["kind"], r["compustat"]) for r in got["rows"]] == [("region", None), ("region", None)]
    assert got["summary"]["region"] == 2 and got["summary"]["regions_compared"] == 0


def test_a_region_adds_compustats_own_countries_inside_it_that_we_do_not_list():
    # FTNT, 7 Dec 2026: the filer's Americas $2.70B; Compustat splits it into the US and "Other Americas" (AMERICAS).
    ftnt = countries.company([_ours("srt:AmericasMember", 2.70e9, "Americas"), _cs("country:US", 1.93e9),
                              _cs("region:AMERICAS", 0.771e9), _cs("country:DE", 5e8)])
    row = ftnt["rows"][0]
    assert row["kind"] == "agree" and row["compustat"] == 1.93e9 + 0.771e9 and row["compustat_countries"] == ["US"]
    # A country we list on its own row is compared there, never added to our region's peer as well.
    split = countries.company([_ours("country:US", 1.93e9), _ours("srt:AmericasMember", 0.77e9, "Other Americas"),
                               _cs("country:US", 1.93e9), _cs("region:AMERICAS", 0.771e9)])
    assert [(r["kind"], r["compustat"]) for r in split["rows"]] == [("agree", 1.93e9), ("agree", 0.771e9)]
    # NonUs takes every Compustat country but the US; no code row means no peer at all.
    # FTNT as filed: the US on its own row AND inside the Americas (rows add up to more than the whole). Live 7 Dec.
    nested = countries.company([_ours("country:US", 1.93e9), _ours("srt:AmericasMember", 2.70e9, "Americas"),
                                _ours("us-gaap:EMEAMember", 2.0e9), _cs("country:US", 1.93e9),
                                _cs("region:AMERICAS", 0.771e9), _cs("GEOSEG 3", 2.0e9)])
    assert [(r["label"], r["kind"]) for r in nested["rows"]][:2] == [("Americas", "agree"), ("EMEAMember", "region")]
    assert nested["rows"][0]["compustat_countries"] == ["US"]
    nonus = countries.company([_ours("us-gaap:NonUsMember", 100.0), _cs("region:OTHER", 60.0),
                               _cs("country:GB", 40.0), _cs("country:US", 500.0)])
    assert nonus["rows"][0]["compustat"] == 100.0
    bare = countries.company([_ours("srt:EuropeMember", 100.0), _cs("country:DE", 100.0)])
    assert bare["rows"][0]["kind"] == "no_compustat"


def test_americas_is_marked_weaker_evidence_and_no_other_label_is():
    got = countries.company([_ours("srt:AmericasMember", 100.0), _cs("region:AMERICAS", 100.0),
                             _ours("srt:EuropeMember", 50.0), _cs("region:EUROPE", 50.0)])
    assert [r.get("weak", False) for r in got["rows"]] == [True, False]


def test_the_summary_line_counts_regions_beside_countries():
    block = countries.company([_ours("country:US", 4.2e9), _cs("country:US", 4.2e9),
                               _ours("srt:EuropeMember", 1.0e9, "Europe"), _cs("region:EUROPE", 1.0e9),
                               _ours("srt:AmericasMember", 5.0e8, "Americas"), _cs("region:AMERICAS", 9.0e8)])
    html = _page(block, countries.board_summary({"AGCO": block}))
    assert "<b>1 of 1</b> countries within 2% of Compustat; <b>1 of 2</b> regions" in html
    assert "function geoMark" in html and 'class="weak"' in html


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
