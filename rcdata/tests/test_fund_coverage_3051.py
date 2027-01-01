"""#3051: a coverage figure counts, above the line, only the Tier A companies it is divided by.

The served tables also hold companies that left the universe and the blank checks whose filing lists are read, so on
26 Dec 2026 ``sec/filings`` read 103.5 % and ``yfinance/estimates`` 101.2 %. Each dataset's ``check`` is asked over
its served table alone: two Tier A companies, one of them in the table, beside two companies outside Tier A."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, estimates, filings, recommendation, tables, wrds_fund

DAY = date(2026, 12, 26)
MSFT, ORCL, GONE, SHELL = "789019", "1341439", "46619", "4000050"
STAMP = {"source_as_of": DAY, "fetched_at": 1.0, "run_id": "r"}


def _con(table: str, **row) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    tables.load(con, "fundamental_company", [
        {**{c: None for c, _ in tables.SCHEMAS["fundamental_company"]}, "ticker": t, "cik": c}
        for t, c in (("MSFT", MSFT), ("ORCL", ORCL))])
    tables.load(con, table, [{**{c: None for c, _ in tables.SCHEMAS[table]}, **STAMP, **row, "cik": c}
                             for c in (MSFT, GONE, SHELL)])
    return con


def _check(dataset, con, monkeypatch) -> tuple[dict, str]:
    monkeypatch.setattr(common, "compare_live", lambda *a, **kw: (0, 0))
    ctx = base.RunContext(run_id="r", dataset=dataset.name, as_of=DAY)
    return dataset.check(ctx, con), "; ".join(ctx.notes)


def test_a_filing_list_of_a_company_outside_tier_a_does_not_raise_the_coverage(monkeypatch):
    con = _con("filing_item", accession="a-1", form="10-Q", kind="item", source=filings.NAME)
    row, note = _check(filings.DATASET, con, monkeypatch)
    assert row["coverage"] == 0.5 and row["rows"] == 3
    assert "1 of 2 Tier A companies have a filing list" in note


@pytest.mark.parametrize("module, table, extra, said", [
    (estimates, "estimate_latest", {"period": "0q"},
     "1 of 2 Tier A companies have estimates, 0 of them Alpha Vantage's (1 read from Yahoo since "),
    (recommendation, "recommendation_trend",
     {"period": date(2026, 12, 1), **{c: 1 for c in recommendation.COUNTS.values()}},
     "1 of 2 Tier A companies have a rated month")])
def test_an_analyst_answer_of_a_company_outside_tier_a_does_not_raise_the_coverage(monkeypatch, module, table, extra,
                                                                                   said):
    con = _con(table, ticker="X", source=module.NAME, **extra)
    con.execute(f"CREATE TABLE {module.STAGING} AS SELECT * FROM {table}")
    row, note = _check(module.DATASET, con, monkeypatch)
    assert row["coverage"] == 0.5 and row["rows"] == 3
    assert said in note


def test_the_segment_note_counts_tier_a_companies_only():
    name = wrds_fund.SEGMENTS.name
    con = _con("segment_revenue", period_end=date(2026, 6, 30), axis="business", value=1.0, source=name)
    tables.create(con, "customer_share")
    assert "1 of 2 Tier A companies with segments (3 segment-years)" in wrds_fund.SEGMENTS.note(con)
