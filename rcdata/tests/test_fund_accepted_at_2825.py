"""``filing_item.accepted_at`` (fundamentals 12, #2825): when EDGAR accepted a filing, in UTC, typed from the stored
submissions list, so a report's 8-K can say on which session it was first traded. Made-up times."""
from __future__ import annotations

from datetime import date, datetime

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build.fundamentals import common, companyfacts, filings

from . import fund_fixture as fx, fund_store

#: One value per row of ``fx.MSFT_FILINGS``: a time, none, a time that is not UTC, a day alone, and a list one short.
TIMES = ["2025-10-29T20:05:11.000Z", None, "2025-10-20T16:05:11-04:00", "2025-07-30"]
EVENING = datetime(2025, 10, 29, 20, 5, 11)


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    body = fx.submissions(789019, fx.MSFT_FILINGS, "MICROSOFT CORP")
    body["filings"]["recent"]["acceptanceDateTime"] = TIMES
    fx.filing_routes(http_mock, {"789019": body}, {"msft-10k.htm": fx.ten_k(), "msft-def14a.htm": fx.proxy()})
    return http_mock


def test_each_item_of_a_filing_carries_the_time_edgar_accepted_it_and_an_unreadable_time_is_none(sec):
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT item, accepted_at FROM filing_item WHERE accession = ? ORDER BY item", fx.EIGHT_K) == [
        ("2.02", EVENING), ("9.01", EVENING)]
    assert fx.q("SELECT count(*), count(accepted_at) FROM filing_item WHERE accession <> ?", fx.EIGHT_K) == [(4, 0)]
    assert [(r["item"], r["accepted_at"]) for r in read.filing_items(["789019"], "8-K")] == [
        ("2.02", EVENING), ("9.01", EVENING)]


def test_a_list_typed_before_the_column_builds_without_times_and_gets_them_from_the_stored_answer(sec):
    """The build after the deploy reads the old Parquet; the backfill types the stored list again, no new request."""
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    typed = common.parquet_dir(filings.NAME) / "cik=789019" / "filings.parquet"
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE old AS SELECT * EXCLUDE (accepted_at) FROM read_parquet('{typed}', hive_partitioning = false)")
        con.execute(f"COPY old TO '{typed}' (FORMAT parquet)")
    finally:
        con.close()
    fx.sec_routes(sec, {"789019": fx.msft_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT item, accepted_at FROM filing_item WHERE accession = ? ORDER BY item", fx.EIGHT_K) == [
        ("2.02", None), ("9.01", None)]
    fx.run(filings.NAME, mode="backfill", to="2026-10-29")
    assert fx.q("SELECT DISTINCT accepted_at FROM filing_item WHERE accession = ?", fx.EIGHT_K) == [(EVENING,)]
    assert len(sec.calls("submissions/CIK0000789019")) == 1


def test_a_live_file_without_the_column_still_answers_its_filings():
    """Between the deploy and the build the live file is version 11: the readers of the filing list go on."""
    fund_store.put_filings([{"cik": "42", "accession": "0000000042-26-000001", "form": "8-K",
                             "filing_date": "2026-10-28", "items": "2.02"}])
    con = duckdb.connect(str(serving.live_path("fundamentals")))
    try:
        con.execute("ALTER TABLE filing_item DROP COLUMN accepted_at")
        con.execute("CHECKPOINT")
    finally:
        con.close()
    assert [{k: v for k, v in r.items() if k in ("cik", "form", "filing_date", "item", "accepted_at")}
            for r in read.filing_items(["42"], "8-K")] == [
        {"cik": "42", "form": "8-K", "filing_date": date(2026, 10, 28), "item": "2.02"}]
