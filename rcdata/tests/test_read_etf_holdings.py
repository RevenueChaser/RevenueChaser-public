"""``rcdata.read.etf_holding_tickers``: each fund's newest day of the spine's whole ETF holdings (D4 of the
9 Nov 2026 review, E1 of #342), the source Relatedness reads instead of ``raw.duckdb.etf_holdings``."""
from __future__ import annotations

from revenuechaser.rcdata import read

from . import spine_fixture as fx


def test_each_fund_is_read_from_its_own_newest_day():
    fx.write_etf_holdings({"SMH": ["NVDA", "INTC"], "XBI": ["VRTX"]}, as_of="2026-11-05")
    fx.write_etf_holdings({"SMH": ["NVDA", "TSM"]}, as_of="2026-11-07")
    out = read.etf_holding_tickers(["SMH", "xbi"])
    assert out == {"SMH": {"NVDA", "TSM"}, "XBI": {"VRTX"}}


def test_a_line_with_no_ticker_is_no_holding_and_an_unheld_fund_is_an_empty_set():
    fx.write_etf_holdings({"ARKQ": ["TSLA", None]})
    assert read.etf_holding_tickers(["ARKQ", "KBE"]) == {"ARKQ": {"TSLA"}, "KBE": set()}


def test_no_spine_file_is_every_fund_empty_not_an_error():
    assert read.etf_holding_tickers(["SMH"]) == {"SMH": set()}
    assert read.etf_holding_tickers([]) == {}
    assert read.etf_holding_tickers() == {}


def test_no_fund_named_is_every_fund_the_spine_holds():
    """#1673: Relatedness's co-holding column reads every fund, each on its own day."""
    fx.write_etf_holdings({"SMH": ["NVDA", "INTC"], "XBI": ["VRTX"]}, as_of="2026-11-05")
    fx.write_etf_holdings({"SMH": ["NVDA", "TSM"]}, as_of="2026-11-07")
    assert read.etf_holding_tickers() == {"SMH": {"NVDA", "TSM"}, "XBI": {"VRTX"}}


# ── ``read.etf_holdings``: the lines themselves, ticker, name and weight (#642 F9) ──────────────────────────────

def test_holdings_are_each_funds_newest_day_by_weight_with_name_and_weight():
    fx.write_etf_holdings({"SMH": ["NVDA", "INTC"]}, as_of="2026-11-05")
    fx.write_etf_holdings({"SMH": ["NVDA", "TSM"], "ARKQ": ["TSLA", None]}, as_of="2026-11-07")
    rows = read.etf_holdings(["smh", "arkq", "KBE"])
    assert [(r["etf"], r["ticker"], r["name"], r["weight"]) for r in rows] == [
        ("ARKQ", "TSLA", "TSLA NAME", 2.0), ("ARKQ", None, "NONE NAME", 1.0),
        ("SMH", "NVDA", "NVDA NAME", 2.0), ("SMH", "TSM", "TSM NAME", 1.0)]
    assert {str(r["as_of"]) for r in rows} == {"2026-11-07"}
    assert {r["provider"] for r in rows} == {"test"}                   # Data Health's provider share reads it


def test_a_spine_file_without_the_holdings_table_is_no_rows():
    """The reader shares the table's name; a file built before the table existed must read as no rows, not as
    DuckDB's replacement scan finding the Python function (#642 PR 3 CI, 11 Nov 2026)."""
    fx.write_security([])
    assert read.etf_holdings(["SMH"]) == []
    assert read.etf_holding_tickers(["SMH"]) == {"SMH": set()}


def test_holdings_of_nothing_or_no_spine_file_are_no_rows():
    assert read.etf_holdings(["SMH"]) == []
    assert read.etf_holdings([]) == []


# ── the UW 250-line cap: a cut list says so (#354 C5) ───────────────────────────────────────────────────────────

def test_a_uw_list_of_exactly_the_cap_is_flagged_as_cut():
    """UW answers at most ``read.UW_HOLDINGS_CAP`` holdings a fund (measured on VTI, avo 2 Nov 2026), so a UW day
    of exactly that length is a cut list, not a whole one, and every row of it says so."""
    fx.write_etf_holdings({"VTI": [f"T{i}" for i in range(read.UW_HOLDINGS_CAP)]}, provider="uw")
    rows = read.etf_holdings(["VTI"])
    assert len(rows) == read.UW_HOLDINGS_CAP
    assert all(r["truncated"] for r in rows)


def test_a_shorter_uw_list_and_an_issuer_list_of_the_cap_are_not_flagged():
    """Only UW caps its answer: an issuer file of the same length is the whole fund, and a UW answer under the cap
    was not cut by it. A flag on either would read as missing data where there is none."""
    fx.write_etf_holdings({"SMH": [f"T{i}" for i in range(read.UW_HOLDINGS_CAP - 1)]}, provider="uw")
    fx.write_etf_holdings({"IVV": [f"S{i}" for i in range(read.UW_HOLDINGS_CAP)]}, provider="ishares")
    rows = read.etf_holdings(["SMH", "IVV"])
    assert not any(r["truncated"] for r in rows)


def test_each_fund_is_judged_on_its_own_line_count():
    """One cut fund in a multi-fund read must not flag the others (the count is per fund, not per answer)."""
    fx.write_etf_holdings({"VTI": [f"T{i}" for i in range(read.UW_HOLDINGS_CAP)], "KBE": ["WFC", "KEY"]},
                          provider="uw")
    rows = read.etf_holdings(["VTI", "KBE"])
    assert {r["etf"] for r in rows if r["truncated"]} == {"VTI"}
    assert {r["etf"] for r in rows if not r["truncated"]} == {"KBE"}


# ── the source order (#1365 T4): issuer file -> TickerInside daily -> TickerInside N-PORT -> UW ─────────────────

def _day(fund):
    rows = read.etf_holdings([fund])
    return {(str(r["as_of"]), r["provider"], r["source_layer"]) for r in rows}


def test_an_issuer_file_wins_over_a_newer_tickerinside_nport_day_within_the_week():
    fx.write_etf_holdings({"SMH": ["NVDA"]}, as_of="2026-11-05", provider="ssga")
    fx.write_etf_holdings({"SMH": ["TSM"]}, as_of="2026-11-07", provider="tickerinside", source_layer="sec_nport")
    assert _day("SMH") == {("2026-11-05", "ssga", None)}
    assert read.etf_holding_tickers(["SMH"]) == {"SMH": {"NVDA"}}


def test_tickerinside_daily_wins_over_its_nport_layer_and_over_uw():
    fx.write_etf_holdings({"PAVE": ["CAT"]}, as_of="2026-11-04", provider="tickerinside", source_layer="issuer")
    fx.write_etf_holdings({"PAVE": ["DE"]}, as_of="2026-11-06", provider="tickerinside", source_layer="sec_nport")
    fx.write_etf_holdings({"PAVE": ["ETN"]}, as_of="2026-11-07", provider="uw")
    assert _day("PAVE") == {("2026-11-04", "tickerinside", "issuer")}


def test_a_better_source_older_than_the_week_gives_way_to_the_newest_day():
    fx.write_etf_holdings({"XBI": ["VRTX"]}, as_of="2026-11-01", provider="ssga")
    fx.write_etf_holdings({"XBI": ["REGN"]}, as_of="2026-11-20", provider="tickerinside", source_layer="sec_nport")
    assert _day("XBI") == {("2026-11-20", "tickerinside", "sec_nport")}


def test_two_days_of_one_source_read_the_newest():
    fx.write_etf_holdings({"ITB": ["DHI"]}, as_of="2026-11-05", provider="ishares")
    fx.write_etf_holdings({"ITB": ["LEN"]}, as_of="2026-11-06", provider="ishares")
    assert _day("ITB") == {("2026-11-06", "ishares", None)}
