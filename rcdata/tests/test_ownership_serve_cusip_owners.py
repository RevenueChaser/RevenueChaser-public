"""``ownership/serve``: what names a 13F CUSIP whose holder has left the spine -- its delisted owner's dated symbol
(#1562), one name for one CUSIP, and the replaced line of a security that is still listed (#1749).

The world is ``ownership_serve_world`` (#1153); the other sources of a name are ``test_ownership_serve_cusips.py``.
"""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import serve
from revenuechaser.rcdata.build.spine import wrds

from .ownership_serve_world import (
    NOBODY, OLD_VYLR, Q2, Q3, WFC_PC, _issues, _serve, _served, built, store
)  # noqa: F401 (the shared world: its helpers and the fixtures a test asks for by name)


def _owner_dated_world(owners, tics) -> None:
    """``owners``: ``[(gvkey, iid, cusip)]`` Compustat gives for 2026-01-01..2026-07-31 (so 30 Jun 2026), today's
    holder from 1 Aug (a CUSIP no spine row holds stays its owner's); ``tics``: see ``_tics``."""
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    # Today's holder takes the CUSIP on 1 Aug (as in #278's case), so its own undated row is no second owner then.
    today = {"594918104": ("012141", "01"), "G29183103": ("016478", "01")}
    dated = [(g, i, c, "DATE '2026-01-01'", "DATE '2026-07-31'" if c in today else "NULL::DATE") for g, i, c in owners]
    dated += [(*today[c], c, "DATE '2026-08-01'", "NULL") for c in sorted({c for _, _, c in owners} & set(today))]
    rows = " UNION ALL ".join(f"SELECT '{g}' AS gvkey, '{i}' AS iid, 'CUSIP' AS item, '{c}' AS itemvalue, "
                              f"{fr} AS efffrom, {to} AS effthru" for g, i, c, fr, to in dated)
    con = duckdb.connect()
    try:
        con.execute(f"COPY ({rows}) TO {base.sql_path(folder / 'sec_idhist.parquet')} (FORMAT parquet)")
    finally:
        con.close()
    _tics(tics)


def _tics(tics) -> None:
    """``[(gvkey, iid, symbol, valid_from[, valid_to])]`` as ``tic`` rows in the live spine's ``security_history`` with no
    ticker, as #1562 PR 1 carries a delisted security's; an earlier call's rows of these companies go first."""
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("DELETE FROM security_history WHERE gvkey IN ('888001', '999999') AND field = 'tic'")
        con.executemany("INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, "
                        "source) VALUES (NULL, NULL, ?, ?, 'tic', ?, ?, ?, 'wrds/sec_idhist')",
                        [[*t, None][:5] for t in tics])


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


def test_a_renamed_company_has_its_whole_history_under_its_newest_symbol(store):
    """#3198: SGMO became SGMOQ in its bankruptcy, and each quarter had the symbol of its own time, so the board had the
    company twice, the older quarters under a symbol that ended. 888001 was VAYL until 31 July 2026 (its June quarter is
    MSFT's CUSIP, #1562's case) and is VAYLQ since. The older quarter keeps its own symbol where the newest one could
    name another security then or later."""
    own = [("888001", "01", "VAYL", date(2020, 1, 1), date(2026, 8, 1)), ("888001", "01", "VAYLQ", date(2026, 8, 1))]
    _owner_dated_world([("888001", "01", "594918104"), ("888001", "01", NOBODY), ("888001", "02", "G29183103")], own)

    def names(*more, renamed="VAYLQ"):
        _tics([own[0], (*own[1][:2], renamed, own[1][3]), *more])
        _serve(allow_shrink=True)
        return _served("SELECT period, cusip, ticker FROM sec13f_cusip_map WHERE map_source = 'compustat/owner_dated' "
                       "ORDER BY ALL")

    june, sept, sister = (Q2, "594918104"), (Q3, NOBODY), (Q2, "G29183103")
    assert names() == [(*june, "VAYLQ"), (*sept, "VAYLQ")]
    assert names(renamed="VAYA") == [(*june, "VAYA"), (*sept, "VAYA")]            # the newest, not the last in the alphabet
    # a symbol that starts after the last served quarter: the guard of an earlier company's quarters does not see it
    assert names(("888001", "01", "VAYX", date(2026, 11, 1))) == [(*june, "VAYLQ"), (*sept, "VAYLQ")]
    # a listed name's symbol today: the September quarter has no name at all, as before
    assert names(renamed="WFC") == [(*june, "VAYL")]
    # another company had the symbol in the June quarter, and gave it up before 888001 took it
    assert names(("999999", "01", "VAYLQ", date(2020, 1, 1), date(2026, 7, 15))) == [(*june, "VAYL"), (*sept, "VAYLQ")]
    # another company has it from later in the span: the June quarter would join the two
    assert names(("999999", "01", "VAYLQ", date(2026, 9, 1))) == [(*june, "VAYL")]
    # a sister line of the company has it in the June quarter, or gets the same newest symbol
    assert names(("888001", "02", "VAYLQ", date(2020, 1, 1), date(2026, 7, 1))) == [
        (*june, "VAYL"), (*sister, "VAYLQ"), (*sept, "VAYLQ")]
    assert names(("888001", "02", "VAYB", date(2020, 1, 1), date(2026, 7, 1)),
                 ("888001", "02", "VAYLQ", date(2026, 7, 1), date(2026, 8, 1))) == [
        (*june, "VAYL"), (*sister, "VAYB"), (*sept, "VAYLQ")]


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


def _owned_by_vayl(cusip: str, iids: tuple[str, ...] = ("01",), also: tuple[str, str] | None = None) -> None:
    """Compustat gives ``cusip`` to 888001/01 (each of ``iids``) from 2020, whose dated symbol is VAYL; no spine row is
    888001. ``also`` is a second owner's ``(gvkey, iid)``."""
    owners = ", ".join(f"('{g}', '{i}')" for g, i in [*(("888001", i) for i in iids), *([also] if also else [])])
    folder = wrds.parquet_dir(wrds.SEC_IDHIST.name) / "delta=9999-12-31"
    folder.mkdir(parents=True)
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT gvkey, iid, 'CUSIP' AS item, '{cusip}' AS itemvalue, "
                    f"DATE '2020-01-01' AS efffrom, CAST(NULL AS DATE) AS effthru "
                    f"FROM (VALUES {owners}) t(gvkey, iid)) "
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


def test_a_canadian_line_of_the_same_security_is_no_second_owner(store):
    """#3149: Compustat gives Brookfield Infrastructure's CUSIP to its lines 01 and 01C, so it had two owners and no
    name once the spine dropped it; with it PXD, HES, FL and 1,783 more."""
    _owned_by_vayl(NOBODY, ("01", "01C"))
    _serve()
    assert _served("SELECT DISTINCT ticker, map_source FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [
        ("VAYL", "compustat/owner_dated")]


def test_a_canadian_line_that_is_the_only_owner_names_its_cusip(store):
    """#3171: 8,524 CUSIPs belong to a line 01C or 01W alone; left out as a second line, it left them with no owner."""
    _owned_by_vayl(NOBODY, ("01C",))
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("INSERT INTO security (ticker, gvkey, iid) VALUES ('VAYC', '888001', '01C')")
    _serve()
    assert _served("SELECT DISTINCT ticker, map_source FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [
        ("VAYC", "compustat/owner")]


@pytest.mark.parametrize("line, share, ticker", [("01C", "01", "VAYT"), ("01W", "01", "VAYT"), ("02C", "01", None),
                                                 ("01C", None, None)])
def test_a_companys_own_canadian_line_does_not_refuse_its_listed_name(store, line, share, ticker):
    """#3171: the spine holds the CUSIP under 888001/01 and Compustat gives it to that share's line 01C or 01W alone. The
    line of another share of the company (02C) is another security, so the name stays refused; so does it where the spine
    does not say which share it holds."""
    _owned_by_vayl(NOBODY, (line,))
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("INSERT INTO security (ticker, gvkey, iid, cusip) VALUES ('VAYT', '888001', ?, ?)", [share, NOBODY])
    _serve()
    assert _served("SELECT DISTINCT ticker, map_source FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [
        (ticker, "spine/security" if ticker else "refused")]


@pytest.mark.parametrize("line, ticker", [("01C", "WFC-PC"), ("02C", None)])
def test_a_companys_own_canadian_line_does_not_refuse_openfigis_name(store, line, ticker):
    """#3171: the same for the name OpenFIGI gives a CUSIP the spine holds nowhere: WFC-PC is 888001/01 here."""
    _owned_by_vayl(WFC_PC, (line,))
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("UPDATE security SET gvkey = '888001', iid = '01' WHERE ticker = 'WFC-PC'")
    _serve(allow_shrink=True)             # a refused name leaves the store, and the swap would refuse that
    assert _served("SELECT DISTINCT ticker FROM sec13f_cusip_map WHERE cusip = ?", WFC_PC) == [(ticker,)]


def test_a_canadian_line_of_another_company_is_an_owner(store):
    """#3171: with the line 01C of 999999 left out, 888001 was the CUSIP's one owner and gave it its name."""
    _owned_by_vayl(NOBODY, ("01",), also=("999999", "01C"))
    _serve()
    assert _served("SELECT DISTINCT ticker FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [(None,)]


def test_a_symbol_an_earlier_company_gave_up_names_its_last_one(store):
    """#3149: UTZ was Coca-Cola Hellenic's until 2020, so Utz Brands had no name in any quarter once the spine dropped
    it. The earlier company's symbol ended before the quarter: the CUSIP is named."""
    _owned_by_vayl(NOBODY)
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, source) "
                    "VALUES (NULL, NULL, '999999', '01', 'tic', 'VAYL', DATE '2026-07-01', DATE '2026-08-01', "
                    "'wrds/sec_idhist')")
    _serve()
    assert _served("SELECT DISTINCT period, ticker FROM sec13f_cusip_map WHERE cusip = ?", NOBODY) == [(Q3, "VAYL")]


@pytest.mark.parametrize("spine", [
    # an ETF the spine lists with no CUSIP of its own (561 on 17 Dec 2026: TOT, LMNX, ULTI)
    "CREATE TABLE IF NOT EXISTS etf (ticker TEXT); INSERT INTO etf (ticker) VALUES ('VAYL')",
    # another company's symbol in the quarter or later in the served span (MON, DCT)
    "INSERT INTO security_history (ticker, cik, gvkey, iid, field, value, valid_from, valid_to, source) VALUES "
    "(NULL, NULL, '999999', '01', 'tic', 'VAYL', DATE '2026-07-01', NULL, 'wrds/sec_idhist')",
], ids=["etf-without-cusip", "other-gvkey-in-the-span"])
def test_an_unheld_cusips_dated_symbol_that_names_another_security_leaves_it_unnamed(store, spine):
    """Gemini review r1 F2, F3 (Fable F2): for a CUSIP no spine row holds, the dated symbol is the ticker key of every
    served quarter, so it must name no ETF today and no other company in the quarter or later in the served span (#3149)."""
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
    _cusip, gvkey, iid, _first, period, units = max(
        (m for m in serve.LINE_MOVES if m[1] == "028272"), key=lambda m: m[4])
    assert (f"{gvkey}:{iid}", ratio) == (sid, units) and period <= last < serve.shift(period, 1)


def test_tevas_ads_is_the_ordinary_share_one_for_one_in_every_quarter():
    """#2997: the ADS (881624209) became the ordinary share (gvkey 014538, iid 03) on 14 Sep 2026, so TEVA read as 11.8
    thousand shares, then 588.7 million bought. One for one, so a filer that writes the old CUSIP later is right too."""
    (gvkey, iid, first, last, units), = [m[1:] for m in serve.LINE_MOVES if m[0] == "881624209"]
    assert (gvkey, iid, units) == ("014538", "03", 1.0) and first < date(2013, 1, 1) and last > date(2100, 1, 1)


def test_a_line_whose_holders_all_came_at_once_is_listed_when_an_unnamed_cusip_lost_them():
    """#2997, TEVA 2026 Q3: 583 holders after 1, and the unnamed ADS had 680. NEWC is a listing with no old line, BIGG
    had its holders already, and FEWH's old CUSIP had too few to be a line. TDAY shares only a word with New Gold, which
    keeps its holders, and ELFF one with a company that was bought and had ten times as many."""
    con = duckdb.connect()
    con.execute("CREATE TABLE sec13f_periods (period DATE, filing_deadline DATE)")
    con.executemany("INSERT INTO sec13f_periods VALUES (?, ?)", [(Q2, date(2026, 8, 14)), (Q3, date(2026, 11, 16)),
                                                               (date(2026, 12, 31), date(2027, 2, 16))])
    con.execute("CREATE TABLE sec13f_ticker_period (ticker TEXT, period DATE, holders INTEGER)")
    con.executemany("INSERT INTO sec13f_ticker_period VALUES (?, ?, ?)", [
        ("TEVA", Q2, 1), ("TEVA", Q3, 583), ("NEWC", Q3, 90), ("BIGG", Q2, 80), ("BIGG", Q3, 90), ("FEWH", Q3, 60),
        ("TDAY", Q3, 109), ("ELFF", Q3, 83)])
    con.execute("CREATE TABLE sec13f_cusip_map (cusip TEXT, period DATE, ticker TEXT, issuer_name TEXT, "
                "holders INTEGER)")
    con.executemany("INSERT INTO sec13f_cusip_map VALUES (?, ?, ?, ?, ?)", [
        ("881624209", Q2, None, "TEVA PHARMACEUTICAL INDS LTD", 680), ("881624AB1", Q2, None, "TEVA PHARM FIN", 55),
        ("M8769Q102", Q3, "TEVA", "Teva Pharmaceutical Industries", 583), ("000000001", Q3, "NEWC", "NEWCO INC", 90),
        ("000000002", Q3, "BIGG", "BIG CORP", 90), ("000000003", Q2, None, "BIG CORP", 90),
        ("000000004", Q3, "FEWH", "THE FEW HOLDERS", 60), ("000000005", Q2, None, "FEW HOLDERS INC", 9),
        ("881624209", Q3, None, "TEVA PHARMACEUTICAL INDS LTD", 24), ("000000006", Q3, "TDAY", "NEW MEDIA INV", 109),
        ("000000007", Q2, None, "NEW GOLD INC", 170), ("000000007", Q3, None, "NEW GOLD INC", 165),
        ("000000008", Q3, "ELFF", "E L F BEAUTY", 83), ("000000009", Q2, None, "E M C CORP MASS", 1107)])
    (kind, key, detail), = serve.OwnershipServe._replaced_lines(con, date(2026, 12, 27))
    assert (kind, key) == ("line_replaced", "TEVA") and "881624209" in detail and "583 holder(s) after 1" in detail
