"""``ownership/serve``: how a 13F CUSIP is named -- Compustat's dated table, then the spine's current CUSIP, then
OpenFIGI behind the reused-ticker guard -- and what becomes of one that no source names or that two sources claim.

The world is ``ownership_serve_world`` (#1153); the served tables are ``test_ownership_serve.py``.
"""

from __future__ import annotations

import json
from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import common, sec, sec13f, sec13f_list, serve
from revenuechaser.rcdata.build.spine import wrds

from . import ownership_fixture as ox
from .ownership_serve_world import (
    MSFT_OLD, NOBODY, OLD_VYLR, Q2, Q3, WFC_PC, _book, _book_day, _f, _h, _issues, _serve, _served, _thirteen_f,
    built, store
)  # noqa: F401 (the shared world: its helpers and the fixtures a test asks for by name)


def test_the_openfigi_map_asks_the_newest_quarters_13f_cusips_no_other_source_holds(store, built):
    asked = {j["idValue"] for c in built.calls("figi.test/v3/mapping") for j in json.loads(c.content)}
    assert asked == {OLD_VYLR, NOBODY, WFC_PC}         # not MSFT's 2001 CUSIP: only the two newest periods


def test_the_recent_cusips_read_only_the_holdings_filed_after_the_older_of_the_two_periods(store, monkeypatch):
    """Review S5: the weekly OpenFIGI run asks the two newest quarters' CUSIPs; it must not scan every holdings
    partition ever written (about 50 million rows after the 2025 fill) to find them."""
    read_days = []
    real = common.files_sql

    def spy(files):
        read_days.extend(f.parent.name for f in files if f.parent.parent.name == "holdings")
        return real(files)
    monkeypatch.setattr(common, "files_sql", spy)
    cusips = sec13f.recent_cusips()
    assert {"594918104", OLD_VYLR, WFC_PC} <= cusips and MSFT_OLD not in cusips
    assert sorted(read_days) == ["day=2026-08-14", "day=2026-10-27"]          # not 2001-11-14


def test_the_recent_cusips_keep_a_report_filed_on_the_older_periods_own_end_day(store):
    """Delta review D5: the partition cut keeps the older period's end day itself; a holding filed that day is
    still one of the period's CUSIPs for OpenFIGI to name."""
    holdings = sec13f.DATASET.parquet_dir() / "holdings"
    (holdings / "day=2026-06-30").mkdir()
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT * REPLACE ('99999X101' AS cusip) "
                    f"FROM read_parquet({base.sql_path(holdings / 'day=2026-08-14' / 'part-0.parquet')}) "
                    f"WHERE period = DATE '{Q2}' LIMIT 1) "
                    f"TO {base.sql_path(holdings / 'day=2026-06-30' / 'part-0.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    assert "99999X101" in sec13f.recent_cusips()


def test_each_cusip_is_named_with_its_source_and_none_is_dropped(store):
    assert _served("SELECT cusip, period, ticker, map_source, candidate_ticker, value, holders "
                   "FROM sec13f_cusip_map ORDER BY period, cusip") == [
        (MSFT_OLD, date(2001, 9, 30), "MSFT", "wrds/sec_idhist", None, 6_000.0, 1),
        ("594918104", Q2, "MSFT", "spine/security", None, 520_000.0, 2),
        ("G29183103", Q2, "ETN", "spine/security", None, 180_000.0, 2),
        ("422806109", Q3, "HEI", "spine/security", None, 20_000.0, 1),
        ("422806208", Q3, "HEI-A", "wrds/sec_idhist", None, 16_000.0, 1),
        ("594918104", Q3, "MSFT", "spine/security", None, 620_000.0, 2),
        ("62944T105", Q3, "NVR", "spine/security", None, 250_000.0, 1),
        (OLD_VYLR, Q3, None, "refused", "VYLR", 1_000.0, 1),
        ("949746101", Q3, "WFC", "spine/security", None, 10_000.0, 1),
        (WFC_PC, Q3, "WFC-PC", "openfigi/map", None, 250.0, 1),
        (NOBODY, Q3, None, None, None, 500.0, 1),
        ("G29183103", Q3, "ETN", "spine/security", None, 160_000.0, 1)]



def test_an_etfs_own_cusip_names_its_13f_lines(store):
    """#1436: 13F holds ETFs ($10.32T of the $10.89T unmapped on 2026-09-30, measured 2 Dec 2026); the spine's
    ``etf`` table carries their CUSIPs (#1451), so a CUSIP no stock source names is named by its ETF."""
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("CREATE TABLE IF NOT EXISTS etf (ticker TEXT)")
        con.execute("ALTER TABLE etf ADD COLUMN IF NOT EXISTS cusip TEXT")
        con.execute(f"INSERT INTO etf (ticker, cusip) VALUES ('NOBE', '{NOBODY}')")
    assert _serve()["result"] != "failed"
    assert _served("SELECT ticker, map_source FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [
        ("NOBE", "spine/security")]
    assert common.spine_cusips()[NOBODY] == "NOBE"

def test_an_old_companys_cusip_openfigi_gives_a_reused_ticker_is_refused_and_an_issue(store):
    """#236 in 13F: OpenFIGI names VYLR for the old company's CUSIP; Compustat gives that CUSIP to gvkey 123456,
    and VYLR is linked to 040001 today. The holding stays in the map unnamed, never VYLR's, and is one issue."""
    assert not _served("SELECT * FROM sec13f_ticker_period WHERE ticker = 'VYLR'")
    detail = _issues()[("cusip_owner_differs", OLD_VYLR)]
    assert "VYLR" in detail and "123456/01" in detail and "040001/01" in detail


def test_the_largest_unmapped_cusips_are_those_of_the_newest_complete_quarter(store):
    """Review N2: on 28 Oct 2026 the 30 Sep quarter is still filling (deadline 16 Nov); the list describes 30 Jun,
    where every CUSIP is named, as the plan's counts do. Once the deadline has passed it describes 30 Sep."""
    assert not [key for kind, key in _issues() if kind == "cusip_unmapped_large"]
    _serve("2026-11-17")
    issues = _issues()
    assert issues[("cusip_unmapped_large", NOBODY)].startswith("2026-09-30: NOBODY KNOWS INC")
    assert ("cusip_unmapped_large", OLD_VYLR) not in issues                   # refused, not unmapped


def test_a_current_cusip_compustat_gave_another_security_in_the_period_is_refused_there_only(store):
    """Review S1 (#236 on the current-CUSIP branch): Compustat's dated history gives MSFT's CUSIP to the old Vaylor
    security from January to July 2026. The spine's current CUSIP names MSFT; for 30 Jun 2026 that is refused, kept
    unnamed and one issue, and 30 Sep 2026 (after the other security's dates) stays MSFT's. The issue names the
    security that held the CUSIP in the refused period, not one that held it years before (delta review D3)."""
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT '123456' AS gvkey, '01' AS iid, 'CUSIP' AS item, '594918104' AS itemvalue, "
                    f"DATE '2026-01-01' AS efffrom, DATE '2026-07-31' AS effthru "
                    f"UNION ALL SELECT '654321', '01', 'CUSIP', '594918104', DATE '2010-01-01', DATE '2012-12-31') "
                    f"TO {base.sql_path(folder / 'sec_idhist.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    _serve(allow_shrink=True)                       # MSFT's 30 Jun 2026 row goes: more than the 1% the swap allows
    assert _served("SELECT period, ticker, map_source, candidate_ticker FROM sec13f_cusip_map "
                   "WHERE cusip = '594918104' ORDER BY period") == [(Q2, None, "refused", "MSFT"),
                                                                    (Q3, "MSFT", "spine/security", None)]
    detail = _issues()[("cusip_owner_differs", "594918104")]
    assert "the spine's current CUSIP names MSFT (012141/01)" in detail
    assert "Compustat gives the CUSIP to 123456/01 in those periods: 1 period(s), $520,000 kept unnamed" in detail
    assert _served("SELECT period FROM sec13f_ticker_period WHERE ticker = 'MSFT' ORDER BY period") == [
        (date(2001, 9, 30),), (Q3,)]


def test_a_cusip_is_named_through_compustats_owner_in_the_period(store):
    """#278: Compustat moved MSFT's CUSIP to it only on 1 Aug 2026; before that it was Wells Fargo's (008007/01, a
    spine row). The spine's current CUSIP is refused for 30 Jun and Compustat's owner names it WFC there; 30 Sep stays
    MSFT's. NOBODY's CUSIP no spine CUSIP holds is NVR's (025648/01) in Compustat's history: named NVR. Neither is
    a ``cusip_owner_differs`` issue any more."""
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT '008007' AS gvkey, '01' AS iid, 'CUSIP' AS item, '594918104' AS itemvalue, "
                    f"DATE '2026-01-01' AS efffrom, DATE '2026-07-31' AS effthru "
                    f"UNION ALL SELECT '012141', '01', 'CUSIP', '594918104', DATE '2026-08-01', NULL "
                    f"UNION ALL SELECT '025648', '01', 'CUSIP', '{NOBODY}', DATE '2020-01-01', NULL) "
                    f"TO {base.sql_path(folder / 'sec_idhist.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    _serve(allow_shrink=True)
    assert _served("SELECT cusip, period, ticker, map_source, candidate_ticker FROM sec13f_cusip_map "
                   "WHERE cusip IN ('594918104', ?) ORDER BY cusip, period", NOBODY) == [
        ("594918104", Q2, "WFC", "compustat/owner", None), ("594918104", Q3, "MSFT", "spine/security", None),
        (NOBODY, Q3, "NVR", "compustat/owner", None)]
    issues = _issues()
    assert ("cusip_owner_differs", "594918104") not in issues and ("cusip_unmapped_large", NOBODY) not in issues


def test_an_eight_digit_cusip_that_lost_its_leading_zero_gets_it_back_when_its_check_digit_agrees(monkeypatch,
                                                                                                   http_mock):
    """#937, live v4: 54,086 CUSIP rows under nine characters, none mapped; '37833100' is AAPL's 037833100."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    filers = [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 4)]
    short = _book()
    short[4] = _h("APPLE INC", "37833100", 23_000, 100)                                 # the zero dropped
    short.append(_h("NOT A CUSIP", "12345678", 1_000, 10))                             # check digit wrong: kept
    filers.append(_f("0002000004-26-000004", 2000004, "2026-10-27", short))
    e.add_day("2026-10-27", filers)
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT holders FROM sec13f_cusip_map WHERE cusip = '037833100'") == [(4,)]
    assert _served("SELECT cusip FROM sec13f_cusip_map WHERE length(cusip) < 9") == [("12345678",)]


def test_a_quarters_cusips_not_on_the_13f_list_are_counted_not_dropped(monkeypatch, http_mock):
    """#926: the SEC's 13(f) list for the quarter marks a CUSIP it does not hold; nothing leaves the totals."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    _book_day(http_mock, {"2026-10-27": [(1.0, "09-30-2026")] * 4})
    _serve()
    held = _served("SELECT cusip, value FROM sec13f_cusip_map WHERE period = DATE '2026-09-30' ORDER BY value DESC")
    totals = _served("SELECT ticker, value FROM sec13f_ticker_period ORDER BY ticker")
    (top, top_value), rest = held[0], held[1:]
    sec13f_list.raw_dir().mkdir(parents=True, exist_ok=True)
    (sec13f_list.raw_dir() / "2026q3.txt").write_bytes(b"".join(
        f"{c} {'ISSUER':<30}{'COM':<39}E\n".encode() for c, _ in rest)
        + f"{top} {'DELETED':<30}{'COM':<20}*D*{'':<16}E\n".encode())
    sec13f_list.DATASET.to_parquet_all(base.RunContext(run_id="l1", dataset=sec13f_list.NAME), [])
    _serve()
    detail = _issues()[("cusip_not_listed", "2026-09-30")]
    assert detail.startswith(f"2026-09-30: 1 of {len(held)} CUSIP(s), ${top_value:,.0f} of ")
    assert f"; the largest {top} (" in detail
    assert _served("SELECT ticker, value FROM sec13f_ticker_period ORDER BY ticker") == totals


def _owner_dated_world(owners, tics) -> None:
    """``owners``: ``[(gvkey, iid, cusip)]`` Compustat gives for 2026-01-01..2026-07-31 (so 30 Jun 2026), today's
    holder from 1 Aug; ``tics``:
    ``[(gvkey, iid, symbol, valid_from)]`` open-ended ``tic`` rows in the live spine's ``security_history`` with no
    ticker, as #1562 PR 1 carries a delisted security's."""
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    # Today's holder takes the CUSIP on 1 Aug (as in #278's case), so its own undated row is no second owner then.
    today = {"594918104": ("012141", "01"), "G29183103": ("016478", "01")}
    dated = [(g, i, c, "DATE '2026-01-01'", "DATE '2026-07-31'") for g, i, c in owners]
    dated += [(*today[c], c, "DATE '2026-08-01'", "NULL") for c in sorted({c for _, _, c in owners})]
    rows = " UNION ALL ".join(f"SELECT '{g}' AS gvkey, '{i}' AS iid, 'CUSIP' AS item, '{c}' AS itemvalue, "
                              f"{fr} AS efffrom, {to} AS effthru" for g, i, c, fr, to in dated)
    con = duckdb.connect()
    try:
        con.execute(f"COPY ({rows}) TO {base.sql_path(folder / 'sec_idhist.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.executemany("INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, "
                        "source) VALUES (NULL, NULL, ?, ?, 'tic', ?, ?, NULL, 'wrds/sec_idhist')",
                        [list(t) for t in tics])


def test_a_refused_cusip_whose_owner_has_no_spine_row_is_named_by_the_owners_dated_symbol(store):
    """#1562: Compustat gives MSFT's CUSIP to 888001/01 for 30 Jun 2026, a security the spine no longer lists (EQR's
    case: $1.27T refused). Its own ``tic`` then was VAYL, which names no security today: the row is VAYL's, marked
    ``compustat/owner_dated``, and no ``cusip_owner_differs`` issue. 30 Sep stays MSFT's."""
    _owner_dated_world([("888001", "01", "594918104")], [("888001", "01", "VAYL", date(2020, 1, 1))])
    _serve(allow_shrink=True)
    assert _served("SELECT period, ticker, map_source, candidate_ticker FROM sec13f_cusip_map "
                   "WHERE cusip = '594918104' ORDER BY period") == [(Q2, "VAYL", "compustat/owner_dated", None),
                                                                    (Q3, "MSFT", "spine/security", None)]
    assert _served("SELECT period FROM sec13f_ticker_period WHERE ticker = 'VAYL'") == [(Q2,)]
    assert ("cusip_owner_differs", "594918104") not in _issues()


def test_two_cusips_of_one_delisted_owner_share_its_dated_symbol(store):
    _owner_dated_world([("888001", "01", "594918104"), ("888001", "01", "G29183103")],
                       [("888001", "01", "VAYL", date(2020, 1, 1))])
    _serve(allow_shrink=True)
    assert _served("SELECT cusip, ticker, map_source FROM sec13f_cusip_map WHERE period = ? ORDER BY cusip", Q2) == [
        ("594918104", "VAYL", "compustat/owner_dated"), ("G29183103", "VAYL", "compustat/owner_dated")]


@pytest.mark.parametrize("owners, tics", [
    # the symbol is a spine ticker today: ticker is the sum key, so it would merge two companies (Fable B2)
    ([("888001", "01", "594918104")], [("888001", "01", "WFC", date(2020, 1, 1))]),
    # another gvkey holds the same symbol in the period: a reused ticker (#236)
    ([("888001", "01", "594918104")], [("888001", "01", "VAYL", date(2020, 1, 1)),
                                       ("999999", "01", "VAYL", date(2026, 3, 1))]),
    # another security of the same company is named by it in the same period
    ([("888001", "01", "594918104"), ("888001", "02", "G29183103")],
     [("888001", "01", "VAYL", date(2020, 1, 1)), ("888001", "02", "VAYL", date(2020, 1, 1))]),
    # ticker_history's noise: a when-issued or numbered line is no listing symbol
    ([("888001", "01", "594918104")], [("888001", "01", "VAYL.1", date(2020, 1, 1))]),
    # the symbol starts after the period
    ([("888001", "01", "594918104")], [("888001", "01", "VAYL", date(2026, 7, 1))]),
], ids=["spine-ticker", "other-gvkey", "other-iid-same-period", "noise", "not-in-force"])
def test_a_dated_symbol_that_could_name_another_security_leaves_the_row_refused(store, owners, tics):
    _owner_dated_world(owners, tics)
    _serve(allow_shrink=True)
    assert _served("SELECT ticker, map_source, candidate_ticker FROM sec13f_cusip_map "
                   "WHERE cusip = '594918104' AND period = ?", Q2) == [(None, "refused", "MSFT")]
    assert not _served("SELECT * FROM sec13f_cusip_map WHERE map_source = 'compustat/owner_dated'")


def test_a_ticker_in_both_spine_tables_names_a_cusip_once(store):
    """#2273 item 1 (MR01 P5-F1, K2-M1): a ticker the spine lists in ``security`` and in ``etf`` with another CUSIP
    (166 of the 452 such tickers on 13 Dec 2026) had two ``_sp_security`` rows; OpenFIGI's ticker joined to both, so
    the map held its CUSIP twice and every later table doubled its holdings (SPY 2026-09-30 $870.6bn for $435.3bn)."""
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("CREATE TABLE IF NOT EXISTS etf (ticker TEXT)")
        con.execute("ALTER TABLE etf ADD COLUMN IF NOT EXISTS cusip TEXT")
        con.execute("INSERT INTO etf (ticker, cusip) VALUES ('WFC-PC', '949746999')")
    assert _serve()["result"] != "failed"
    assert _served("SELECT ticker, map_source, value FROM sec13f_cusip_map WHERE cusip = ? AND period = ?",
                   WFC_PC, Q3) == [("WFC-PC", "openfigi/map", 250.0)]
    assert not _served("SELECT cusip, period FROM sec13f_cusip_map GROUP BY ALL HAVING count(*) > 1")


def _owned_by_vayl(cusip: str) -> None:
    """Compustat gives ``cusip`` to 888001/01 from 2020, whose dated symbol is VAYL; no spine row is 888001."""
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT '888001' AS gvkey, '01' AS iid, 'CUSIP' AS item, '{cusip}' AS itemvalue, "
                    f"DATE '2020-01-01' AS efffrom, CAST(NULL AS DATE) AS effthru) "
                    f"TO {base.sql_path(folder / 'sec_idhist.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, "
                    "source) VALUES (NULL, NULL, '888001', '01', 'tic', 'VAYL', DATE '2020-01-01', NULL, "
                    "'wrds/sec_idhist')")


def test_a_cusip_no_spine_row_holds_is_named_by_its_delisted_owners_dated_symbol(store):
    """#2273 item 11 (MR01 P5-F4): WBD's CUSIP 934423104 is held by no spine row today and Compustat gives it to one
    security only, delisted, whose own ``tic`` then was WBD; the dated symbol was tried only where a spine row held the
    CUSIP and was refused, so every period stayed unnamed. Here NOBODY's CUSIP is 888001/01's, symbol VAYL."""
    _owned_by_vayl(NOBODY)
    _serve()
    assert _served("SELECT ticker, map_source, candidate_ticker FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [
        ("VAYL", "compustat/owner_dated", None)]


@pytest.mark.parametrize("spine", [
    # an ETF the spine lists with no CUSIP of its own (561 on 17 Dec 2026: TOT, LMNX, ULTI)
    "CREATE TABLE IF NOT EXISTS etf (ticker TEXT); INSERT INTO etf (ticker) VALUES ('VAYL')",
    # another company's symbol inside the served span, in force at no quarter end (MON, DCT: 325 on 17 Dec 2026)
    "INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, source) VALUES "
    "(NULL, NULL, '999999', '01', 'tic', 'VAYL', DATE '2026-07-01', DATE '2026-08-01', 'wrds/sec_idhist')",
], ids=["etf-without-cusip", "other-gvkey-in-the-span"])
def test_an_unheld_cusips_dated_symbol_that_names_another_security_leaves_it_unnamed(store, spine):
    """Gemini review r1 F2, F3 (Fable F2): for a CUSIP no spine row holds, the dated symbol is the ticker key of every
    served quarter, so it must name no ETF today and no other company anywhere in the served span."""
    _owned_by_vayl(NOBODY)
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute(spine)
    _serve()
    assert _served("SELECT DISTINCT ticker FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [(None,)]


def test_openfigis_present_name_goes_before_an_unheld_cusips_dated_symbol(store):
    """Fable review r1 F1: with no spine row holding the CUSIP, the dated symbol came before OpenFIGI's name, so a
    renamed unlinked line (an ETF, a preferred) moved its older quarters to the old symbol and cut its series."""
    _owned_by_vayl(WFC_PC)
    _serve()
    assert _served("SELECT ticker, map_source, candidate_ticker FROM sec13f_cusip_map WHERE cusip = ? AND period = ?",
                   WFC_PC, Q3) == [("WFC-PC", "openfigi/map", None)]


def test_a_second_map_row_for_a_cusip_fails_the_build():
    """Fable review r1 F4: the guard after the map; no world reaches it once the fan-out is gone."""
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE sec13f_cusip_map AS SELECT * FROM (VALUES ('X', DATE '2026-09-30'), "
                    "('X', DATE '2026-09-30'), ('Y', DATE '2026-09-30')) t(cusip, period)")
        with pytest.raises(base.SourceError, match="holds 1 "):
            serve._one_per_key(con)
    finally:
        con.close()


def test_an_etf_twin_of_a_ticker_does_not_lift_the_reused_ticker_refusal(store):
    """#2273 item 1, Fable plan claim 3: an ETF row has no Compustat link, so its own ``refused`` is always false;
    joined beside the stock row it named OpenFIGI's refused CUSIP after all. The stock row now wins the ticker."""
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("CREATE TABLE IF NOT EXISTS etf (ticker TEXT)")
        con.execute("ALTER TABLE etf ADD COLUMN IF NOT EXISTS cusip TEXT")
        con.execute("INSERT INTO etf (ticker, cusip) VALUES ('VYLR', '92900X999')")
    assert _serve()["result"] != "failed"
    assert _served("SELECT ticker, map_source, candidate_ticker FROM sec13f_cusip_map WHERE cusip = ?",
                   OLD_VYLR) == [(None, "refused", "VYLR")]


def test_a_replaced_lines_cusip_is_the_new_lines_ticker_in_its_share_units(store, monkeypatch):
    """#1749: AstraZeneca's ADS (2 to a share, until January 2026) was unnamed, so AZN read as 57 holders at the end of
    2025 and 1,340 a quarter later. Here NOBODY's CUSIP (50 units, $500) is MSFT's old line, 2 units to a share."""
    monkeypatch.setattr(serve, "LINE_MOVES", ((NOBODY, "012141", "01", date(2026, 7, 1), Q3, 2.0),), raising=False)
    before = _served("SELECT shares, value, holders FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3)
    _serve(allow_shrink=True)
    assert _served("SELECT ticker, map_source, candidate_ticker, value FROM sec13f_cusip_map WHERE cusip = ?",
                   NOBODY) == [("MSFT", "line_moved", None, 500.0)]
    shares, value, holders = before[0]
    assert _served("SELECT shares, value, holders FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?",
                   Q3) == [(shares + 25, value + 500, holders + 1)]


def test_a_holder_that_crosses_the_line_move_is_not_a_new_holder(store, monkeypatch):
    """#1749: 1,263 AZN holders of March 2026 read as new, because their December rows were the unnamed ADS. Here filer
    1 holds 500 of ETN's CUSIP in Q2, read as HEI's old line (5 to a share), and 100 HEI in Q3; filer 2 leaves."""
    flow = "SELECT new_holders, exited_holders, buy_flow, sell_flow FROM sec13f_ticker_period " \
           "WHERE ticker = 'HEI' AND period = ?"
    assert _served(flow, Q3) == [(1, 0, 100.0, 0.0)]
    monkeypatch.setattr(serve, "LINE_MOVES", (("G29183103", "005567", "01", date(2020, 1, 1), Q2, 5.0),), raising=False)
    _serve(allow_shrink=True)
    assert _served(flow, Q3) == [(0, 1, 0.0, 20.0)]
    # the old CUSIP after its last period is not the new line's
    assert _served("SELECT period, ticker FROM sec13f_cusip_map WHERE cusip = 'G29183103' ORDER BY period") == [
        (Q2, "HEI"), (Q3, "ETN")]


def test_option_lines_on_a_replaced_line_count_in_the_new_lines_shares(store, monkeypatch):
    """#1749: the put on 400 of MSFT's CUSIP is a put on 200 HEI when that CUSIP is HEI's old line, 2 to a share."""
    monkeypatch.setattr(serve, "LINE_MOVES", (("594918104", "005567", "01", Q3, Q3, 2.0),), raising=False)
    _serve(allow_shrink=True)
    assert _served("SELECT sum(shares), sum(value) FROM sec13f_option_exposure WHERE ticker = 'HEI' AND period = ?",
                   Q3) == [(200.0, 90_000.0)]


def test_astrazenecas_line_move_is_the_prices_builds_own():
    """One fact in two builds: the last ADS day and the ratio after 2015 are the prices build's ``PREDECESSORS``."""
    from revenuechaser.rcdata.build.prices import wrds_history
    (sid, _gid, last, ratio), = wrds_history.PREDECESSORS
    *_, (_cusip, gvkey, iid, _first, period, units) = serve.LINE_MOVES
    assert (f"{gvkey}:{iid}", ratio) == (sid, units) and period <= last < serve.shift(period, 1)
