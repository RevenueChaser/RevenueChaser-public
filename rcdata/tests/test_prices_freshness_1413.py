"""#1413 / prices plan v4 step 3: the newest stock session, the half-cent floor of the difference report, and the
WRDS history's ``source_as_of``.

On homesrv (23 Nov 2026) the served file's newest session read 2026-11-20 with the ``index:SPX`` row and 2026-11-19
without it: ``prices/serving``'s check reported the store a session fresher than its stock bars."""
from __future__ import annotations

from datetime import date

import duckdb

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.prices import serving as prices_serving, stage, wrds_history


def test_the_serving_check_reports_the_newest_stock_session_not_the_index_row(monkeypatch):
    con = duckdb.connect()
    con.execute("CREATE TABLE price_bar_daily (security_id TEXT, session_date DATE)")
    con.executemany("INSERT INTO price_bar_daily VALUES (?, ?)",
                    [("001690:01", date(2026, 11, 19)), ("index:SPX", date(2026, 11, 20))])
    monkeypatch.setattr(stage, "compare_live", lambda *a, **k: (0, 0))
    monkeypatch.setattr(stage, "count", lambda *a, **k: 2)
    ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME, as_of=date(2026, 11, 20))
    assert prices_serving.DATASET.check(ctx, con)["source_as_of"] == "2026-11-19"


def test_every_newest_session_site_reads_the_one_stock_rule():
    """One rule, not three copies: the unfiltered ``max(session_date)`` is the bug this replaces."""
    text = open(prices_serving.__file__, encoding="utf-8").read()
    assert "SELECT max(session_date) FROM price_bar_daily\"" not in text
    assert text.count("NEWEST_STOCK_SQL") >= 4                         # the constant and its three readers


def _report(alpaca: float, compustat: float) -> dict:
    con = duckdb.connect()
    con.execute("CREATE TABLE _hist_all (source TEXT, security_id TEXT, session_date DATE, close DOUBLE)")
    con.execute("CREATE TABLE _alp (security_id TEXT, session_date DATE, close DOUBLE)")
    con.execute("CREATE TABLE _hret (source TEXT, security_id TEXT, session_date DATE, own_return DOUBLE, "
                "ours DOUBLE)")
    con.execute("INSERT INTO _hist_all VALUES (?, 'X', '2026-11-19', ?)", [wrds_history.COMPUSTAT, compustat])
    con.execute("INSERT INTO _alp VALUES ('X', '2026-11-19', ?)", [alpaca])
    rows = con.execute(prices_serving._report_parts()).fetchall()
    return {r[0]: r[3] for r in rows}


def test_a_sub_half_cent_close_difference_is_no_difference():
    """Plan v2 step 2: a 1 bp tolerance alone counts a penny stock's rounding (0.0012 vs 0.0013) as a difference;
    ``alpaca_close_differs`` already has the half-cent floor, the report did not."""
    assert _report(alpaca=0.0013, compustat=0.0012)["compustat_vs_alpaca"] == 0
    assert _report(alpaca=1.00, compustat=1.02)["compustat_vs_alpaca"] == 1      # two cents: still a difference


def test_the_wrds_check_reports_the_newest_staged_session_not_the_fetch_day(monkeypatch):
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_secd (datadate DATE, prccd DOUBLE, source_as_of DATE)")
    con.execute("CREATE TABLE stg_wrds_dsf (dlycaldt DATE, dlyprc DOUBLE, source_as_of DATE)")
    con.execute("CREATE TABLE stg_wrds_divid (datadate DATE, source_as_of DATE)")
    con.execute("INSERT INTO stg_wrds_secd VALUES ('2026-11-19', 10.0, '2026-11-23')")
    con.execute("INSERT INTO stg_wrds_dsf VALUES ('2025-12-31', 10.0, '2026-11-23')")
    monkeypatch.setattr(stage, "compare_live", lambda *a, **k: (0, 0))
    ctx = base.RunContext(run_id="t", dataset=wrds_history.NAME)
    assert wrds_history.DATASET.check(ctx, con)["source_as_of"] == "2026-11-19"


def test_a_yahoo_bar_that_differs_from_alpaca_is_named_yahoo_not_bars():
    """#1514 9f: the detail named its source ``source.split('/')[-1]``, so a Yahoo bar read "bars 10.0000"."""
    con = duckdb.connect()
    con.execute("CREATE TABLE _hist_all (security_id TEXT, session_date DATE, source TEXT, close DOUBLE)")
    con.execute("CREATE TABLE _alp (security_id TEXT, session_date DATE, close DOUBLE)")
    con.execute("INSERT INTO _hist_all VALUES ('figi:X', '2022-01-24', 'yfinance/bars', 10.0), "
                "('A:01', '2022-01-24', 'wrds/compustat', 5.0)")
    con.execute("INSERT INTO _alp VALUES ('figi:X', '2022-01-24', 9.8), ('A:01', '2022-01-24', 4.0)")
    got = prices_serving.alpaca_differs(con)
    assert [d for _, _, d in got] == ["compustat 5.0000, alpaca 4.0000", "yahoo 10.0000, alpaca 9.8000"]


def _gap_kind(rows: list[tuple]) -> list[str]:
    """``serving.GAP_KIND`` over rows of (symbol, type, prev_split, split_close, later_split, prev_shares, shares)."""
    con = duckdb.connect()
    con.execute("CREATE TABLE r (symbol TEXT, security_type TEXT, prev_split DOUBLE, split_close DOUBLE, "
                "later_split DOUBLE, prev_shares DOUBLE, shares_outstanding DOUBLE, n INT, session_date DATE, "
                "later_day DATE)")
    con.executemany("INSERT INTO r VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*row[:7], i, row[7] if len(row) > 7 else "2026-10-20", row[8] if len(row) > 8 else "2026-10-23")
                     for i, row in enumerate(rows)])
    return [k for (k,) in con.execute(f"SELECT {prices_serving.GAP_KIND} FROM r "
                                      "JOIN (SELECT n, security_type FROM r) t USING (n) ORDER BY n").fetchall()]


def test_a_split_sized_gap_is_a_missed_split_only_when_the_shares_move_by_its_inverse():
    """#661 (avo 4 Dec 2026 "C"): of 50 sampled split-sized gaps with no split anywhere none was a missed split; 28 were
    warrants, rights or preferreds by ticker, 6 one-day spikes, the rest real moves."""
    assert _gap_kind([
        ("ABCDW", "common", 1.0, 0.45, 0.46, None, None),         # Nasdaq fifth letter W: a warrant
        ("XYZ-WS", None, 1.0, 2.2, 2.2, None, None),              # NYSE -WS: a warrant
        ("RBS-PQ", None, 1.0, 0.40, 0.40, None, None),            # a preferred
        ("SPK", "common", 10.0, 25.0, 10.5, 1e6, 1e6),            # x2.5 and back within three sessions: a spike
        ("REAL", "common", 10.0, 20.0, 21.0, 1e6, 1e6),           # doubles and stays, shares the same: a real move
        ("MISS", "common", 10.0, 5.0, 5.1, 1e6, 2e6),             # halves, shares double: a missed split
        ("TRIP", "common", 10.0, 30.6, 30.9, None, None),         # x3, outside the split-sized band: still named
        ("NOSH", "common", 10.0, 5.0, 5.1, None, None),           # halves, shares unknown: named, never silenced
        ("LATE", "common", 10.0, 5.0, 10.2, 1e6, 2e6, "2025-06-04", "2026-10-21"),  # "back" a year on: no spike
    ]) == ["price_gap_warrant", "price_gap_warrant", "price_gap_warrant", "price_gap_spike", "price_gap_real_move",
           "price_gap_no_action", "price_gap_no_action", "price_gap_no_action", "price_gap_no_action"]


def test_a_cover_symbol_is_cleaned_to_the_spines_ticker_spelling():
    """#1413 "Symbol cleanup": the filer types the cover's trading symbol, so quotes, spaces and a class dot came in
    raw (21 stored cover symbols on 4 Dec 2026: “CBRE”, DLNG PR A, BRK.B); the spine writes BRK-B."""
    con = duckdb.connect()
    got = [con.execute(f"SELECT {prices_serving.COVER_SYMBOL} FROM (SELECT ?::TEXT AS symbol)", [v]).fetchone()[0]
           for v in ("“CBRE”", "DLNG PR A", "BRK.B", " aapl ", "")]
    assert got == ["CBRE", "DLNG-PR-A", "BRK-B", "AAPL", None]
