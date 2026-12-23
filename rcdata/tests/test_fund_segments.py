"""``segment_revenue`` and ``customer_share`` (build plan PR 12): the inline XBRL of the stored annual report
(revenue by business segment, product and country; a major customer's ``ConcentrationRiskPercentage1``) and
Compustat's segments and customers (``wrds/segments``, a fake worker, never WRDS)."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings, ixbrl, wrds_fund
from revenuechaser.rcdata.build.spine import wrds as spine_wrds

from . import fund_fixture as fx

FY25 = date(2025, 6, 30)


def test_the_newest_year_by_one_dimension_and_the_first_revenue_concept():
    segments, customers = ixbrl.parse(fx.ixbrl_10k())
    assert sorted((s["axis"], s["label"], s["value"], s["concept"], s["period_start"], s["period_end"])
                  for s in segments) == [
        ("business", "Intelligent Cloud", 106_265e6, "RevenueFromContractWithCustomerExcludingAssessedTax",
         date(2024, 7, 1), FY25),
        ("business", "More Personal Computing", 51_500e6, "RevenueFromContractWithCustomerExcludingAssessedTax",
         date(2024, 7, 1), FY25),
        ("geographic", "US", 144_546e6, "RevenueFromContractWithCustomerExcludingAssessedTax", date(2024, 7, 1), FY25),
        ("product", "Xbox Content And Services", 23_455e6, "RevenueFromContractWithCustomerExcludingAssessedTax",
         date(2024, 7, 1), FY25)]
    assert [(c["customer"], c["member"], c["benchmark"], c["share"], c["period_end"]) for c in customers] == [
        ("Customer A", "msft:CustomerAMember", "revenue", 0.12, FY25)]


@pytest.mark.parametrize("text, fmt, scale, sign, value", [
    ("1,234.5", "ixt:num-dot-decimal", "6", "", 1_234.5e6), ("1.234,5", "ixt:num-comma-decimal", "3", "", 1_234_500.0),
    ("—", "ixt:fixed-zero", "6", "", 0.0), ("(12)", "ixt:num-dot-decimal", "0", "-", -12.0),
    ("7", "ixt-sec:numwordsen", "0", "", None)])
def test_a_number_as_displayed(text, fmt, scale, sign, value):
    assert ixbrl.number(text, fmt, scale, sign) == value


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    return http_mock


def test_the_annual_report_serves_its_segments_and_customer(sec):
    fx.filing_routes(sec, {"789019": fx.submissions(789019, fx.MSFT_FILINGS)},
                     {"msft-10k.htm": fx.ixbrl_10k(), "msft-def14a.htm": fx.proxy()})
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT axis, segment, value, accession, source FROM segment_revenue WHERE axis = 'business' "
                "ORDER BY segment") == [("business", "Intelligent Cloud", 106_265e6, fx.K25, filings.NAME),
                                        ("business", "More Personal Computing", 51_500e6, fx.K25, filings.NAME)]
    assert fx.q("SELECT cik, customer, benchmark, share, period_end, accession, source FROM customer_share") == [
        ("789019", "Customer A", "revenue", 0.12, FY25, fx.K25, filings.NAME)]


@pytest.fixture
def fake(monkeypatch, http_mock, sec):
    fx.sec_routes(http_mock, {"789019": fx.msft_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")       # MSFT's FY2025 revenue: 281,000
    conn = fx.FakeFundWrds()
    monkeypatch.setattr(spine_wrds, "_factory", lambda: conn)
    spine_wrds.reset()
    yield conn
    spine_wrds.reset()


def test_compustat_segments_and_customers(fake):
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    catalog, seg_q, cust_q, _ = fake.queries
    assert "FROM information_schema.columns WHERE table_name IN ('wrds_segmerged', 'seg_customer', 'seg_geo')" in catalog
    assert "FROM comp_segments_hist_daily.wrds_segmerged" in seg_q and "stype IN ('BUSSEG', 'GEOSEG', 'OPSEG')" in seg_q
    # The server run of 2026-10-29 (PR 249): ``seg_customer`` has no ``srcdate``, so it is not asked for there.
    assert cust_q.startswith("SELECT gvkey, datadate, cnms, ctype, salecs, stype, sid "
                             "FROM comp_segments_hist_daily.seg_customer WHERE ")
    assert "comp_segments_hist_daily.seg_customer has no srcdate (read as empty)" in check["note"]
    # The newest source filing of a segment; the state segment is not kept; Compustat's millions in USD.
    assert fx.q("SELECT axis, segment, member, value, period_end, source FROM segment_revenue ORDER BY axis") == [
        ("business", "Intelligent Cloud", "BUSSEG 1", 106_265.0, FY25, wrds_fund.SEGMENTS.name),
        ("geographic", "United States", "GEOSEG 2", 144_546.0, FY25, wrds_fund.SEGMENTS.name)]
    # Customer A's 33,720 of sales over the SEC's 281,000 of revenue.
    rows = fx.q("SELECT customer, customer_type, sales, share, benchmark, source FROM customer_share")
    assert [r[:3] + (round(r[3], 4),) + r[4:] for r in rows] == [
        ("Customer A", "COMPANY", 33_720.0, 0.12, "revenue", wrds_fund.SEGMENTS.name)]
    assert "1 of 4 Tier A companies with segments" in check["note"]


def test_a_customers_segment_rows_are_left_out_only_where_the_company_states_the_total_2637(fake, monkeypatch):
    """The company's own row already holds the segments' sales, and a reader adds the rows of one customer."""
    def row(customer, sales, stype, sid):
        return {"gvkey": "012141", "datadate": "2025-06-30", "cnms": customer, "ctype": "GOVDOM", "salecs": sales,
                "stype": stype, "sid": sid}

    monkeypatch.setattr(fx, "SEG_CUSTOMER_ROWS", [
        row("Total stated", "0.03", "", "0"), row("Total stated", "0.02", "BUSSEG", "1"),
        row("Segments only", "0.02", "BUSSEG", "1"), row("Segments only", "0.01", "BUSSEG", "2"),
        row("Total without sales", None, "", "0"), row("Total without sales", "0.02", "BUSSEG", "1")])
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    assert fx.q("SELECT customer, round(sales) FROM customer_share WHERE sales IS NOT NULL ORDER BY 1, 2") == [
        ("Segments only", 10_000.0), ("Segments only", 20_000.0), ("Total stated", 30_000.0),
        ("Total without sales", 20_000.0)]


def test_only_the_annual_reports_rows_name_their_report_tables_compustats_are_null(fake, sec):
    """#1048: ``report_tables`` comes from the filing's definition linkbase, which Compustat's rows do not have."""
    fx.filing_routes(sec, {"789019": fx.submissions(789019, fx.MSFT_FILINGS)},
                     {"msft-10k.htm": fx.ixbrl_10k(), "msft-def14a.htm": fx.proxy()})
    fx.linkbase_routes(sec)
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT source, count(*), count(report_tables) FROM segment_revenue GROUP BY source ORDER BY source"
                ) == [(filings.NAME, 4, 3), (wrds_fund.SEGMENTS.name, 2, 0)]


def test_a_customer_table_without_its_sales_column_fails_naming_the_columns_wrds_has(fake):
    fake.catalog = {**fx.WRDS_CATALOG, ("comp_segments_hist_daily", "seg_customer"): ["gvkey", "datadate", "cnms"]}
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "failed"
    assert "comp_segments_hist_daily.seg_customer has no salecs (it has cnms, datadate, gvkey)" in check["note"]
    assert len(fake.queries) == 1                                        # no table is asked


def test_compustats_geographic_areas_are_asked_for_the_geographic_segments_1351(fake):
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    geo_q = fake.queries[-1]
    assert geo_q.startswith("SELECT gvkey, datadate, srcdate, stype, sid, gareag, gareat "
                            "FROM comp_segments_hist_daily.seg_geo WHERE ")
    assert "stype = 'GEOSEG'" in geo_q
    snap = wrds_fund.SEGMENTS.snapshot_file("2026-10-27", "seg_geo")
    assert fx.q(f"SELECT gvkey, stype, sid, gareag, gareat, srcdate FROM read_parquet('{snap}') ORDER BY gareag") == [
        ("012141", "GEOSEG", "2", "CAN", "ISO", date(2025, 7, 30)),                  # one segment, two areas
        ("012141", "GEOSEG", "2", "USA", "ISO", date(2025, 8, 15))]                  # the newer source filing


def test_seg_geos_area_code_is_wrds_gareag_and_a_missing_one_fails_rather_than_collapse_areas_1351(fake):
    """5 Dec 2026: WRDS names the area code ``gareag``; asking ``gareac`` read it as empty and the key folded a
    segment's areas into one row. The code is required now; ``gareat`` and ``srcdate`` stay optional."""
    fake.catalog = {**fx.WRDS_CATALOG,
                    ("comp_segments_hist_daily", "seg_geo"): ["gvkey", "datadate", "stype", "sid", "gareag"]}
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    assert "comp_segments_hist_daily.seg_geo has no srcdate, gareat (read as empty)" in check["note"]
    fake.catalog = {**fx.WRDS_CATALOG,
                    ("comp_segments_hist_daily", "seg_geo"): ["gvkey", "datadate", "stype", "sid", "gareac"]}
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-28")
    assert check["result"] == "failed"
    assert "comp_segments_hist_daily.seg_geo has no gareag" in check["note"]


def test_a_snapshot_typed_before_seg_geo_still_serves_its_segments_1351(fake):
    fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    wrds_fund.SEGMENTS.snapshot_file("2026-10-27", "seg_geo").unlink()
    assert wrds_fund.SEGMENTS.snapshots() == ["2026-10-27"]                  # still a whole snapshot
    con = duckdb.connect()
    wrds_fund.SEGMENTS.build(None, con)
    seg, cust, geo = [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                      for t in ("stg_wrds_segments", "stg_wrds_customers", "stg_wrds_seg_geo")]
    assert seg > 0 and cust > 0 and geo == 0
    con.close()


def test_a_compustat_segment_with_one_area_is_served_under_that_areas_member_1351(fake, monkeypatch):
    """#1351: a geographic segment ``seg_geo`` gives one ISO country is served as the annual report's own country
    member (``country:DE``), so the two sources pair on ``member``; one Compustat region code as ``region:EUROPE``
    (its mapping to our labels is avo's open decision); a segment spanning several areas keeps ``GEOSEG <sid>``."""
    monkeypatch.setattr(fx, "SEGMERGED_ROWS", fx.SEGMERGED_ROWS + [
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "3",
         "snms": "Germany", "sales": "0.02"},
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "4",
         "snms": "Rest of Europe", "sales": "0.03"},
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "5",
         "snms": "Atlantis", "sales": "0.001"}])
    monkeypatch.setattr(fx, "SEG_GEO_ROWS", fx.SEG_GEO_ROWS + [
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "3",
         "gareag": "DEU", "gareat": "ISO"},
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "4",
         "gareag": "EUROPE", "gareat": "REG"},
        {"gvkey": "012141", "datadate": "2025-06-30", "srcdate": "2025-07-30", "stype": "GEOSEG", "sid": "5",
         "gareag": "XXX", "gareat": "ISO"}])                                         # no ISO country: kept as is
    check = fx.run(wrds_fund.SEGMENTS.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    assert fx.q("SELECT segment, member, value FROM segment_revenue WHERE axis = 'geographic' ORDER BY segment") == [
        ("Atlantis", "GEOSEG 5", 1_000.0), ("Germany", "country:DE", 20_000.0),
        ("Rest of Europe", "region:EUROPE", 30_000.0), ("United States", "GEOSEG 2", 144_546.0)]
    from revenuechaser.rcdata import read
    got = read.segments_many(["0000789019", "1"], axis="geographic")
    assert [(r["member"], r["value"]) for r in got] == [
        ("GEOSEG 2", 144_546.0), ("region:EUROPE", 30_000.0), ("country:DE", 20_000.0), ("GEOSEG 5", 1_000.0)]
    assert read.segments_many([]) == []
