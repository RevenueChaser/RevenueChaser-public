"""``earnings_report_history``: the day each past quarter was reported (#1181, step A of the WRDS plan).

Compustat's ``rdq`` wherever it has one (F3; avo, 20 Nov 2026: "WRDS'e gecelim tamamen"), the frozen UW report day
(``uw_frozen``, no UW fetch since 5 Dec 2026) only for a quarter no other source dates. The rule is tested on the
staging tables directly, then once through the real build against the fake WRDS worker (never WRDS).
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build.fundamentals import (av_earnings, companyfacts, tables, uw_frozen,
                                                     wrds_fund)
from revenuechaser.rcdata.build import DATASETS
from revenuechaser.rcdata.build.spine import wrds as spine_wrds
from revenuechaser.rcdata.needs import catalog

from . import fund_fixture as fx

MSFT, HEI, ORCL = "789019", "46619", "1341439"
AS_OF = date(2026, 11, 16)


def _con(fundq: list[tuple], uw: list[tuple], links: list[tuple] | None = None) -> duckdb.DuckDBPyConnection:
    """A scratch file with the two staging tables and the company links the rule reads.

    ``fundq`` rows are ``(gvkey, datadate, rdq)``; ``uw`` rows ``(cik, period_end, report_date)``; ``links``
    ``(ticker, cik, gvkey)``."""
    con = duckdb.connect()
    con.execute("CREATE TABLE fundamental_company (ticker TEXT, cik TEXT, gvkey TEXT)")
    con.executemany("INSERT INTO fundamental_company VALUES (?, ?, ?)",
                    links or [("MSFT", MSFT, "012141"), ("HEI", HEI, "005567"), ("HEI-A", HEI, "005567"),
                              ("ORCL", ORCL, "012142")])
    cols = ", ".join(f'"{c}" {t}' for c, t in wrds_fund.FUNDQ.schema + wrds_fund.PROVENANCE)
    con.execute(f"CREATE TEMP TABLE {wrds_fund.FUNDQ.staging} ({cols})")
    for gvkey, datadate, rdq in fundq:
        con.execute(f"INSERT INTO {wrds_fund.FUNDQ.staging} (gvkey, datadate, rdq, source_as_of, fetched_at, run_id) "
                    "VALUES (?, ?, ?, ?, 1.0, 'w1')", [gvkey, datadate, rdq, AS_OF])
    tables.create(con, "filing_item")
    cols = ", ".join(f'"{c}" {t}' for c, t in av_earnings.SCHEMA)
    con.execute(f"CREATE TEMP TABLE {av_earnings.STAGING} ({cols})")
    cols = ", ".join(f'"{c}" {t}' for c, t in uw_frozen.SCHEMA)
    con.execute(f"CREATE TEMP TABLE {uw_frozen.STAGING} ({cols})")
    for cik, period_end, report_date in uw:
        con.execute(f"INSERT INTO {uw_frozen.STAGING} (cik, ticker, period_end, report_date, eps_reported, source, "
                    "source_as_of, fetched_at, run_id) VALUES (?, 'X', ?, ?, 1.0, ?, ?, 2.0, 'u1')",
                    [cik, period_end, report_date, uw_frozen.NAME, AS_OF])
    return con


def _served(con) -> list[tuple]:
    return con.execute("SELECT cik, period_end, report_date, gvkey, source FROM earnings_report_history "
                       "ORDER BY cik, period_end").fetchall()


def test_compustats_report_day_is_served_with_its_company_and_source():
    con = _con([("012141", "2025-09-30", "2025-10-29")], [])
    assert tables._report_history(con) == 1
    assert _served(con) == [(MSFT, date(2025, 9, 30), date(2025, 10, 29), "012141", wrds_fund.FUNDQ.name)]
    assert con.execute("SELECT source_as_of, run_id FROM earnings_report_history").fetchall() == [(AS_OF, "w1")]


def test_compustat_wins_where_both_have_the_quarter():
    """F3: where Compustat has a value it is the one served, also when UW names another day."""
    con = _con([("012141", "2025-09-30", "2025-10-29")], [(MSFT, "2025-09-30", "2025-10-28")])
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 9, 30), date(2025, 10, 29), "012141", wrds_fund.FUNDQ.name)]


def test_uw_fills_a_quarter_compustat_has_no_date_for():
    """``rdq`` is empty on 9.12% of the linked companies' quarters (#1181): there UW's day is served, as UW's."""
    con = _con([("012141", "2025-09-30", None), ("012141", "2025-06-30", "2025-07-30")],
               [(MSFT, "2025-09-30", "2025-10-29"), (MSFT, "2015-09-30", "2015-10-22")])
    tables._report_history(con)
    assert _served(con) == [
        (MSFT, date(2015, 9, 30), date(2015, 10, 22), None, uw_frozen.NAME),      # older than the ten years
        (MSFT, date(2025, 6, 30), date(2025, 7, 30), "012141", wrds_fund.FUNDQ.name),
        (MSFT, date(2025, 9, 30), date(2025, 10, 29), None, uw_frozen.NAME)]



def _item_202(con, cik: str, filed: str, form: str = "8-K") -> None:
    con.execute("INSERT INTO filing_item (cik, accession, form, filing_date, kind, item, source) "
                "VALUES (?, ?, ?, ?, 'item', '2.02', 'sec/filings')", [cik, f"acc-{filed}", form, filed])


def test_the_first_8k_202_after_the_quarter_fills_a_compustat_quarter_with_no_rdq_before_uw():
    """avo 1 Dec 2026: the SEC's own report day takes UW's place where Compustat has none; UW stays the last fill,
    also for a quarter whose only 8-K 2.02 is past ``SEC_REPORT_DAYS`` (the next quarter's release)."""
    con = _con([("012141", "2025-09-30", None), ("012142", "2025-08-31", None)],
               [(MSFT, "2025-09-30", "2025-10-30"), (ORCL, "2025-08-31", "2025-09-09")])
    _item_202(con, MSFT, "2025-08-01")                     # the quarter before's release: before the end, not it
    _item_202(con, MSFT, "2025-10-29")
    _item_202(con, MSFT, "2025-11-03", form="8-K/A")
    _item_202(con, ORCL, "2026-01-16")                     # 138 days on: beyond the window
    tables._report_history(con)
    assert _served(con) == [(ORCL, date(2025, 8, 31), date(2025, 9, 9), None, uw_frozen.NAME),
                            (MSFT, date(2025, 9, 30), date(2025, 10, 29), None, "sec/filings")]


def _release(con, cik: str, event: str, filed: str) -> None:
    """An 8-K item 2.02 whose release (event) day and filing day differ."""
    con.execute("INSERT INTO filing_item (cik, accession, form, filing_date, report_date, kind, item, source) "
                "VALUES (?, ?, '8-K', ?, ?, 'item', '2.02', 'sec/filings')", [cik, f"acc-{event}", filed, event])


def test_the_8k_release_day_wins_over_a_compustat_rdq_that_names_another_day_g7():
    """#1414 G-7: the 8-K 2.02 event day is the truth for a past quarter. ``rdq`` one day later (the next session)
    gives way to it and the row says ``sec/filings``; the 8-K's filing day, two days on, is not the release day."""
    con = _con([("012141", "2025-09-30", "2025-10-30"), ("012142", "2025-08-31", "2025-09-09")], [])
    _release(con, MSFT, "2025-10-29", "2025-10-31")
    _release(con, ORCL, "2025-09-09", "2025-09-10")       # a release on the rdq day keeps the row Compustat's
    tables._report_history(con)
    assert _served(con) == [(ORCL, date(2025, 8, 31), date(2025, 9, 9), "012142", wrds_fund.FUNDQ.name),
                            (MSFT, date(2025, 9, 30), date(2025, 10, 29), None, "sec/filings")]


def test_of_two_releases_the_one_nearest_rdq_is_served_g7():
    """A preliminary 2.02 early in the window and the results release later: the one nearest ``rdq`` is the quarter's."""
    con = _con([("012141", "2025-09-30", "2025-10-31")], [])
    _release(con, MSFT, "2025-10-06", "2025-10-06")
    _release(con, MSFT, "2025-10-30", "2025-10-30")
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 9, 30), date(2025, 10, 30), None, "sec/filings")]


def _report(con, cik: str, period_end: str, filed: str, form: str = "10-Q") -> None:
    """A 10-Q or 10-K as the SEC's list gives it: ``report_date`` is the period's end."""
    con.execute("INSERT INTO filing_item (cik, accession, form, filing_date, report_date, kind, source) "
                "VALUES (?, ?, ?, ?, ?, 'item', 'sec/filings')", [cik, f"acc-{form}-{filed}", form, filed, period_end])


@pytest.mark.parametrize("rdq", [None, "2026-03-15"])               # none, or the 10-K's own day (over 120 days)
def test_an_early_announcement_gives_way_to_the_release_beside_the_10q(rdq):
    """#3080: CTVA's 30 Sep 2025 stood on 1 Oct, an announcement; the results came on 4 Nov, beside the 10-Q."""
    con = _con([("012141", "2025-09-30", rdq)], [])
    _release(con, MSFT, "2025-10-01", "2025-10-01")
    _release(con, MSFT, "2025-11-04", "2025-11-04")
    _report(con, MSFT, "2025-09-30", "2025-11-05")
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 9, 30), date(2025, 11, 4), None, "sec/filings")]


def test_a_release_beside_a_very_late_10q_dates_its_quarter():
    """#3080: RICK filed its 10-Q for 31 Dec 2025 in May 2026, past ``SEC_REPORT_DAYS`` and the next quarter's end."""
    con = _con([("012141", "2025-12-31", None), ("012141", "2026-03-31", "2026-05-20")], [])
    for day in ("2026-01-13", "2026-05-07", "2026-05-20"):
        _release(con, MSFT, day, day)
    _report(con, MSFT, "2025-12-31", "2026-05-07")
    _report(con, MSFT, "2026-03-31", "2026-05-21")
    tables._report_history(con)
    assert [(r[1], r[2]) for r in _served(con)] == [(date(2025, 12, 31), date(2026, 5, 7)),
                                                    (date(2026, 3, 31), date(2026, 5, 20))]
    # What the rule must leave: a release weeks after the quarter's end with another 8-K 2.02 beside the 10-Q; a late
    # 10-Q with no release beside it; and one filed in the days of the next quarter's results, not this quarter's.
    con = _con([("012141", "2025-09-30", None), ("012142", "2025-08-31", None), ("005567", "2025-07-31", None),
                ("005567", "2025-10-31", "2025-12-17")], [])
    for cik, day in ((MSFT, "2025-10-20"), (MSFT, "2025-11-03"), (ORCL, "2025-09-09"),
                     (HEI, "2025-08-10"), (HEI, "2025-12-16")):
        _release(con, cik, day, day)
    _report(con, MSFT, "2025-09-30", "2025-11-04")
    _report(con, ORCL, "2025-08-31", "2025-11-20")
    _report(con, HEI, "2025-07-31", "2025-12-18")
    tables._report_history(con)
    assert {(r[0], r[1]): r[2] for r in _served(con)} == {
        (MSFT, date(2025, 9, 30)): date(2025, 10, 20), (ORCL, date(2025, 8, 31)): date(2025, 9, 9),
        (HEI, date(2025, 7, 31)): date(2025, 8, 10), (HEI, date(2025, 10, 31)): date(2025, 12, 16)}
    # The one release beside a very late 10-K is the next quarter's, also when Compustat dates that one days later.
    for rdq in (None, "2026-05-08"):
        con = _con([("012141", "2025-12-31", None), ("012141", "2026-03-31", rdq)], [])
        for day in ("2026-01-08", "2026-05-05"):
            _release(con, MSFT, day, day)
        _report(con, MSFT, "2025-12-31", "2026-05-06")
        _report(con, MSFT, "2026-03-31", "2026-05-08")
        tables._report_history(con)
        assert [r[2] for r in _served(con)] == [date(2026, 1, 8), date(2026, 5, 5)]


def test_a_release_of_a_late_quarter_dates_no_second_one():
    """#3210: neither quarter has a usable ``rdq``. The release of 7 May is the late Q4's; Q1 has its own on 20 May."""
    con = _con([("012141", "2025-12-31", None), ("012141", "2026-03-31", None)], [])
    for day in ("2026-01-13", "2026-05-07", "2026-05-20"):
        _release(con, MSFT, day, day)
    _report(con, MSFT, "2025-12-31", "2026-05-07")
    _report(con, MSFT, "2026-03-31", "2026-05-21")
    tables._report_history(con)
    assert [r[2] for r in _served(con)] == [date(2026, 5, 7), date(2026, 5, 20)]
    # Both reports filed on one day, each with a release beside it: the earlier quarter takes the first.
    con = _con([("012141", "2025-12-31", None), ("012141", "2026-03-31", None)], [])
    for day in ("2026-01-13", "2026-04-10", "2026-05-20", "2026-05-21"):
        _release(con, MSFT, day, day)
    for end in ("2025-12-31", "2026-03-31"):
        _report(con, MSFT, end, "2026-05-21")
    tables._report_history(con)
    assert [r[2] for r in _served(con)] == [date(2026, 5, 20), date(2026, 5, 21)]


def test_one_release_for_the_next_two_quarters_leaves_a_late_quarter_its_own_g7():
    """Barnes & Noble Education: an 8-K dated on the quarter's end, the late 10-K with its release on 23 Dec, then both
    later 10-Qs with one release on 20 Jan."""
    con = _con([("012141", d, None) for d in ("2025-04-30", "2025-07-31", "2025-10-31")], [])
    for day in ("2025-05-03", "2025-12-23", "2026-01-20"):
        _release(con, MSFT, day, day)
    for end, filed in (("2025-05-03", "2025-12-23"), ("2025-08-02", "2026-01-20"), ("2025-11-01", "2026-01-20")):
        _report(con, MSFT, end, filed)
    tables._report_history(con)
    assert _served(con)[0][2] == date(2025, 12, 23)


def test_an_rdq_past_the_window_is_the_10k_day_and_is_not_served_g7():
    """An ``rdq`` more than ``SEC_REPORT_DAYS`` after the quarter's end is the annual report's filing day. With no
    release the quarter falls to the next source (Alpha Vantage here), not to the 10-K's day."""
    late = date(2025, 12, 31).toordinal() + tables.SEC_REPORT_DAYS + 5
    con = _con([("012141", "2025-12-31", date.fromordinal(late).isoformat())], [])
    con.execute(f"INSERT INTO {av_earnings.STAGING} (cik, ticker, period_end, report_date, eps_reported, source, "
                "source_as_of, fetched_at, run_id) VALUES (?, 'MSFT', '2025-12-31', '2026-01-28', 1.0, ?, ?, 3.0, "
                "'a1')", [MSFT, av_earnings.NAME, AS_OF])
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 12, 31), date(2026, 1, 28), None, av_earnings.NAME)]


def test_a_uw_day_on_or_before_its_quarters_end_is_not_a_report_day_g7():
    """10,112 of UW's rows carry a day on or before the quarter's end: a placeholder, never served."""
    con = _con([], [(MSFT, "2025-09-30", "2025-09-30"), (MSFT, "2025-06-30", "2025-06-01"),
                    (MSFT, "2025-03-31", "2025-04-24")])
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 3, 31), date(2025, 4, 24), None, uw_frozen.NAME)]


def test_alpha_vantage_fills_a_new_quarter_before_uw_and_uw_keeps_the_rest():
    """#1649, the UW exit: a quarter Compustat has not dated yet takes Alpha Vantage's day before UW's; a quarter
    Compustat dates stays Compustat's; UW keeps a quarter neither has."""
    con = _con([("012141", "2026-06-30", "2026-07-29")],
               [(MSFT, "2026-09-30", "2026-10-30"), (MSFT, "2026-06-30", "2026-07-28"),
                (MSFT, "2015-09-30", "2015-10-22")])
    for period_end, report_date in (("2026-09-30", "2026-10-29"), ("2026-06-30", "2026-07-30")):
        con.execute(f"INSERT INTO {av_earnings.STAGING} (cik, ticker, period_end, report_date, eps_reported, source, "
                    "source_as_of, fetched_at, run_id) VALUES (?, 'MSFT', ?, ?, 1.0, ?, ?, 3.0, 'a1')",
                    [MSFT, period_end, report_date, av_earnings.NAME, AS_OF])
    tables._report_history(con)
    assert _served(con) == [
        (MSFT, date(2015, 9, 30), date(2015, 10, 22), None, uw_frozen.NAME),
        (MSFT, date(2026, 6, 30), date(2026, 7, 29), "012141", wrds_fund.FUNDQ.name),
        (MSFT, date(2026, 9, 30), date(2026, 10, 29), None, av_earnings.NAME)]

def test_a_uw_quarter_ending_days_from_compustats_is_the_same_quarter():
    """A 52/53-week year: Compustat writes the month end, UW the real last day. One quarter, so one row."""
    con = _con([("012141", "2025-09-30", "2025-10-29")], [(MSFT, "2025-09-27", "2025-10-29")])
    tables._report_history(con)
    assert [r[1] for r in _served(con)] == [date(2025, 9, 30)]
    con = _con([("012141", "2025-09-30", "2025-10-29")],
               [(MSFT, f"2025-09-{30 - wrds_fund.PERIOD_DAYS - 1:02d}", "2025-10-15")])
    tables._report_history(con)
    assert len(_served(con)) == 2                                   # one day past the window: another quarter
    con = _con([("012141", "2025-09-30", "2025-10-29")],
               [(MSFT, f"2025-09-{30 - wrds_fund.PERIOD_DAYS - 1:02d}", "2025-10-29")])
    tables._report_history(con)
    assert len(_served(con)) == 1                                   # but not on a day already served


def test_a_company_outside_the_universe_and_a_row_without_a_day_serve_nothing():
    con = _con([("099999", "2025-09-30", "2025-10-29")],                      # a gvkey no company links to
               [("555", "2025-09-30", "2025-10-29"), (MSFT, "2025-09-30", None)])
    assert tables._report_history(con) == 0


def test_two_compustat_companies_of_one_cik_keep_the_earlier_day():
    """One CIK linked to two gvkeys that hold the same quarter: one row, the day the results were first public."""
    con = _con([("000002", "2025-09-30", "2025-10-30"), ("000001", "2025-09-30", "2025-10-29"),
                ("000003", "2025-09-30", "2025-10-29")], [],
               links=[("AAA", "1", "000001"), ("AAB", "1", "000002"), ("AAC", "1", "000003")])
    tables._report_history(con)
    assert _served(con) == [("1", date(2025, 9, 30), date(2025, 10, 29), "000001", wrds_fund.FUNDQ.name)]


def test_two_tickers_of_one_company_are_one_row():
    con = _con([("005567", "2025-04-30", "2025-05-28")], [])                  # HEI and HEI-A share cik and gvkey
    tables._report_history(con)
    assert _served(con) == [(HEI, date(2025, 4, 30), date(2025, 5, 28), "005567", wrds_fund.FUNDQ.name)]


def test_the_table_is_declared_everywhere_a_served_table_has_to_be():
    assert "earnings_report_history" in tables.TABLES
    assert read.KIND_OF_TABLE["earnings_report_history"] == "fundamentals"
    assert read.DATASET_OF_TABLE["earnings_report_history"] is None            # two sources write it
    need = catalog.NEEDS["fundamentals.report_history"]
    assert (need.table, need.day_column, need.key_column) == ("earnings_report_history", "period_end", "cik")
    assert need.reader is read.earnings_report_history
    assert "earnings_report_history" in wrds_fund.FUNDQ.feeds
    assert "earnings_report_history" not in wrds_fund.FUNDA.feeds              # the annual table has no ``rdq``
    assert uw_frozen.NAME not in DATASETS                                   # frozen: staged by the table build


@pytest.fixture
def fake(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    conn = fx.FakeFundWrds()
    monkeypatch.setattr(spine_wrds, "_factory", lambda: conn)
    spine_wrds.reset()
    yield conn
    spine_wrds.reset()


def test_the_real_build_serves_the_snapshots_report_days_and_the_reader_returns_them(fake):
    check = fx.run(wrds_fund.FUNDQ.name, mode="backfill", to="2026-10-27")
    assert check["result"] == "changed", check["note"]
    assert fx.q("SELECT cik, period_end, report_date, gvkey, source FROM earnings_report_history "
                "ORDER BY cik, period_end") == [
        (HEI, date(2025, 4, 30), date(2025, 5, 28), "005567", wrds_fund.FUNDQ.name),
        (MSFT, date(2025, 6, 30), date(2025, 7, 30), "012141", wrds_fund.FUNDQ.name),
        (MSFT, date(2025, 9, 30), date(2025, 10, 29), "012141", wrds_fund.FUNDQ.name)]
    assert fx.q("SELECT kind, version FROM serving_schema_version") == [("fundamentals", serving.SERVING_SCHEMA_VERSION["fundamentals"])]
    rows = read.earnings_report_history(MSFT, start="2025-10-01")
    assert [(r["period_end"], r["report_date"], r["source"]) for r in rows] == [
        (date(2025, 9, 30), date(2025, 10, 29), wrds_fund.FUNDQ.name)]
    assert read.earnings_report_history("0000789019", end="2025-08-01")[0]["report_date"] == date(2025, 7, 30)


def test_a_file_built_before_the_table_existed_answers_no_rows(fake):
    fx.run(wrds_fund.FUNDQ.name, mode="backfill", to="2026-10-27")
    con = duckdb.connect(str(serving.live_path("fundamentals")))
    try:
        con.execute("DROP TABLE earnings_report_history")
    finally:
        con.close()
    assert read.earnings_report_history(MSFT) == []


def test_an_8k_release_dates_only_the_latest_quarter_before_it():
    """9 Dec 2026 store: 495 days served for two quarters (sec + fundq). A quarter with no release of its own must not
    take the next quarter's: Q1 keeps its ``rdq``, the release is Q2's."""
    con = _con([("012141", "2025-03-31", "2025-04-24"), ("012141", "2025-06-30", None)], [])
    _release(con, MSFT, "2025-07-29", "2025-07-29")
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2025, 3, 31), date(2025, 4, 24), "012141", wrds_fund.FUNDQ.name),
                            (MSFT, date(2025, 6, 30), date(2025, 7, 29), None, "sec/filings")]


def test_a_release_compustat_dates_another_quarter_on_dates_no_second_one():
    """#3418: the year's results came on 6 Apr, after Q1's end, and Q1's 10-Q without an 8-K: Q1 took 6 Apr. On 31 Dec 2026
    40 served quarters had this shape."""
    con = _con([("012141", "2025-12-31", "2026-04-06"), ("012141", "2026-03-31", "2026-05-12")], [])
    _release(con, MSFT, "2026-04-06", "2026-04-06")
    tables._report_history(con)
    assert [(r[1], r[2], r[4]) for r in _served(con)] == [
        (date(2025, 12, 31), date(2026, 4, 6), wrds_fund.FUNDQ.name),
        (date(2026, 3, 31), date(2026, 5, 12), wrds_fund.FUNDQ.name)]
    # Its own release counts when there is one, also with no ``rdq`` and with Compustat a day off for the year.
    for rdq in ("2026-05-14", None):
        con = _con([("012141", "2025-12-31", "2026-04-07"), ("012141", "2026-03-31", rdq)], [])
        for day in ("2026-04-06", "2026-05-12"):
            _release(con, MSFT, day, day)
        tables._report_history(con)
        assert [r[2] for r in _served(con)] == [date(2026, 4, 7), date(2026, 5, 12)]
    # A year told so late that its own day is not served still keeps it from Q1.
    con = _con([("012141", "2025-12-31", "2026-05-05"), ("012141", "2026-03-31", "2026-05-20")], [])
    _release(con, MSFT, "2026-05-05", "2026-05-05")
    tables._report_history(con)
    assert [(r[1], r[2]) for r in _served(con)] == [(date(2026, 3, 31), date(2026, 5, 20))]


def test_a_release_on_two_quarters_compustat_days_stays_with_the_later_one():
    """#3418 changes nothing where Compustat dates this quarter there too (a late filer's one release for two quarters), or
    where the other row is the same quarter, ended days apart at two Compustat companies of one CIK."""
    con = _con([("012141", "2025-12-31", "2026-04-06"), ("012141", "2026-03-31", "2026-04-07"),
                ("005567", "2025-09-27", "2025-10-30"), ("012142", "2025-09-30", "2025-11-03")], [],
               links=[("MSFT", MSFT, "012141"), ("HEI", HEI, "005567"), ("HEI-A", HEI, "012142")])
    _release(con, MSFT, "2026-04-06", "2026-04-06")
    _release(con, HEI, "2025-10-29", "2025-10-29")
    tables._report_history(con)
    assert [(r[2], r[4]) for r in _served(con)] == [
        (date(2025, 10, 30), wrds_fund.FUNDQ.name), (date(2025, 10, 29), "sec/filings"),
        (date(2026, 4, 6), wrds_fund.FUNDQ.name), (date(2026, 4, 6), "sec/filings")]


def test_compustats_day_is_served_where_the_nearest_release_is_another_quarters():
    """#3418, the shape of CODI and RILY live: two late 10-Qs, the June one with a release in December, September's own
    release after the next quarter's end. An older release in between is not September's either."""
    con = _con([("012141", "2025-06-30", "2025-12-15"), ("012141", "2025-09-30", "2026-01-14"),
                ("012141", "2025-12-31", "2026-03-31")], [])
    for day in ("2025-11-06", "2025-12-15", "2026-01-14", "2026-03-31"):
        _release(con, MSFT, day, day)
    tables._report_history(con)
    assert dict((r[1], r[2]) for r in _served(con))[date(2025, 9, 30)] == date(2026, 1, 14)


def test_a_quarter_compustat_dates_a_day_past_the_window_keeps_its_release():
    """#3418, GBC live: the release 120 days after the quarter's end, Compustat's day for it, and for the quarter before,
    one day later and so past ``SEC_REPORT_DAYS``."""
    con = _con([("012141", "2026-03-31", "2026-10-29"), ("012141", "2026-06-30", "2026-10-29")], [])
    _release(con, MSFT, "2026-10-28", "2026-10-28")
    tables._report_history(con)
    assert [(r[1], r[2], r[4]) for r in _served(con)] == [(date(2026, 6, 30), date(2026, 10, 28), "sec/filings")]


def test_a_fill_never_repeats_a_day_already_served_for_another_quarter():
    """9 Dec 2026 store: 528 days served for a Compustat quarter and a UW quarter a month off it. A UW or Alpha
    Vantage day that dates a served quarter already is not a second quarter; an Alpha Vantage day on or before its
    own quarter's end is a placeholder, as UW's is."""
    con = _con([("012141", "2018-01-31", "2018-03-06")],
               [(MSFT, "2017-12-31", "2018-03-06"), (MSFT, "2017-09-30", "2017-11-02")])
    for period_end, report_date in (("2018-04-30", "2018-03-06"), ("2018-07-31", "2018-07-28")):
        con.execute(f"INSERT INTO {av_earnings.STAGING} (cik, ticker, period_end, report_date, eps_reported, source, "
                    "source_as_of, fetched_at, run_id) VALUES (?, 'MSFT', ?, ?, 1.0, ?, ?, 3.0, 'a1')",
                    [MSFT, period_end, report_date, av_earnings.NAME, AS_OF])
    tables._report_history(con)
    assert _served(con) == [(MSFT, date(2017, 9, 30), date(2017, 11, 2), None, uw_frozen.NAME),
                            (MSFT, date(2018, 1, 31), date(2018, 3, 6), "012141", wrds_fund.FUNDQ.name)]
