"""A security's Compustat predecessor is served as its own history (IN1-D3 of #2335, avo 20 Dec 2026, option "A").

AstraZeneca's Nasdaq ADS (028272:90, 2 ADS = 1 ordinary share) traded to 2026-01-30; the ordinary share (028272:01)
is listed from 2026-02-02 and was OTC before. Bare DuckDB over the real ``comp.secd`` rows of both lines (homesrv raw
Parquet, 20 Dec 2026): the ADS rows before 2015-07-27, when 1 ADS was 1 share (``ajexdi`` 2), and after it."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata.build.prices import incremental, wrds_history as w

AZN, ADS = "028272:01", "028272:90"
# gvkey, iid, datadate, tic, prcod, prchd, prcld, prccd, cshtrd, cshoc, ajexdi, trfd, exchg, div (the real rows)
ROWS = [
    # 2002-02-20: the same dividend on both lines; the share's own day has no price (OTC, not served).
    ("028272", "01", "2002-02-20", "AZN", None, None, None, None, None, None, None, None, 11, 0.5222),
    ("028272", "90", "2002-02-20", "AZN.2", None, 49.96, 49.25, 49.7, 403400.0, 1751465000.0, 2.0, 1.29348035, 14,
     0.5222),
    ("028272", "90", "2014-06-02", "AZN.2", 72.74, 73.57, 72.65, 73.37, 3603710.0, 1262448000.0, 2.0, 2.09782686, 14, None),
    ("028272", "90", "2015-07-24", "AZN.2", 66.35, 66.63, 65.63, 65.76, 1970949.0, 1263642000.0, 2.0, 2.1851622, 14, None),
    ("028272", "90", "2015-07-27", "AZN.2", 32.68, 32.79, 32.6, 32.71, 1278319.0, 1263642000.0, 1.0, 2.1851622, 14, None),
    ("028272", "90", "2025-08-08", "AZN.2", 73.47, 73.9, 73.11, 73.55, 4929397.0, 1550683000.0, 1.0, 3.01036053, 14,
     0.515),
    ("028272", "90", "2026-01-30", "AZN.2", 93.03, 93.51, 92.46, 92.77, 5554859.0, 1550908000.0, 1.0, 3.01036053, 14, None),
    ("028272", "01", "2026-01-30", "AZN", 183.0, 187.1, 182.275, 187.1, 1738.0, 1550908000.0, 1.0, None, 11, None),
    ("028272", "01", "2026-02-02", "AZN", 187.5, 192.79, 186.18, 188.41, 3228192.0, 1550908000.0, 1.0, None, 11, None),
]


def _world(universe=(AZN, ADS)) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for name, schema in (("stg_wrds_secd", w.SECD), ("stg_wrds_divid", w.DIVID), ("stg_wrds_split", w.SPLIT)):
        con.execute(f"CREATE TABLE {name} (" + ", ".join(f"{c} {t}" for c, t in schema + w.PROVENANCE) + ")")
    con.execute("CREATE TABLE stg_wrds_exchg (" + ", ".join(f"{c} {t}" for c, t in w.EXCHG_STAGE) + ")")
    for g, i, d, tic, o, h, lo, c, v, sh, aj, tr, ex, div in ROWS:
        con.execute("INSERT INTO stg_wrds_secd (gvkey, iid, datadate, tic, curcdd, prcod, prchd, prcld, prccd, cshtrd, "
                    "cshoc, ajexdi, trfd, exchg, curcddv, div, divd, run_id) "
                    "VALUES (?, ?, ?, ?, 'USD', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'USD', ?, ?, 'r')",
                    [g, i, d, tic, o, h, lo, c, v, sh, aj, tr, ex, div, div])
    # The ordinary share was OTC (19) to 2026-02-01 and is on the NYSE (11) from 2026-02-02 (sec_idhist).
    con.execute("INSERT INTO stg_wrds_exchg VALUES ('028272', '01', 19, '2003-07-21', '2026-02-01'), "
                "('028272', '01', 11, '2026-02-02', '2900-01-01')")
    con.execute("INSERT INTO stg_wrds_split (gvkey, iid, datadate, split, run_id) "
                "VALUES ('028272', '90', '2015-07-27', 2.0, 'r')")
    con.execute("CREATE TEMP TABLE _gvkey_alias (gid TEXT, security_id TEXT)")
    con.execute("CREATE TEMP TABLE _universe AS SELECT unnest(?) AS security_id", [list(universe)])
    con.execute(f"CREATE TEMP TABLE _secd_listed AS {w.SECD_LISTED}")
    return con


def _bars(con) -> dict[tuple[str, date], tuple]:
    return {(sid, day): (close, volume, series, symbol, shares) for sid, day, close, volume, series, symbol, shares in
            con.execute(f"SELECT security_id, session_date, close, volume, series, symbol, shares_outstanding "
                        f"FROM ({w.COMP_BARS})").fetchall()}


def test_the_ads_days_are_served_as_the_ordinary_shares_history_in_share_units():
    bars = _bars(_world())
    azn = {day: b for (sid, day), b in bars.items() if sid == AZN}
    assert sorted(azn) == [date(2002, 2, 20), date(2014, 6, 2), date(2015, 7, 24), date(2015, 7, 27), date(2025, 8, 8),
                           date(2026, 1, 30), date(2026, 2, 2)], "every listed ADS day, then the share's own"
    # 2 ADS = 1 share on the last ADS day: price x 2, volume / 2; the ADS's own series and no symbol of its own.
    assert azn[date(2026, 1, 30)][:4] == (pytest.approx(185.54), pytest.approx(2777429.5), ADS, None)
    # Before 2015-07-27 (ajexdi 2) 1 ADS was 1 share: the price stays, so no step where the ADS ratio changed.
    assert azn[date(2014, 6, 2)][:2] == (pytest.approx(73.37), pytest.approx(3603710.0))
    assert azn[date(2015, 7, 24)][0] == pytest.approx(65.76) and azn[date(2015, 7, 27)][0] == pytest.approx(65.42)
    assert azn[date(2026, 1, 30)][4] == 1550908000.0, "cshoc is the company's count on both lines"
    # The share's own day, and its OTC day before the listing, are as before.
    assert azn[date(2026, 2, 2)][:3] == (188.41, 3228192.0, AZN)
    # The ADS keeps its own id and values; nothing moves away from it.
    assert bars[(ADS, date(2026, 1, 30))][:2] == (92.77, 5554859.0)
    assert sum(1 for sid, _ in bars if sid == ADS) == 6


def test_no_predecessor_day_after_its_last_day_and_none_outside_the_universe():
    con = _world()
    con.execute("INSERT INTO stg_wrds_secd (gvkey, iid, datadate, tic, curcdd, prccd, ajexdi, exchg, run_id) "
                "VALUES ('028272', '90', '2026-02-02', 'AZN.2', 'USD', 94.0, 1.0, 14, 'r')")
    con.execute(f"CREATE OR REPLACE TEMP TABLE _secd_listed AS {w.SECD_LISTED}")
    got = con.execute(f"SELECT series FROM ({w.COMP_BARS}) WHERE security_id = '{AZN}' "
                      "AND session_date = DATE '2026-02-02'").fetchall()
    assert got == [(AZN,)], "a predecessor row after its last day is never the security's"
    assert not any(sid == AZN and b[2] == ADS for (sid, _), b in _bars(_world(universe=(ADS,))).items())


def test_the_ads_dividends_are_the_shares_and_its_ratio_changes_are_not_splits_of_the_share():
    acts = {(sid, aid): (kind, rate, ratio) for sid, aid, kind, rate, ratio in _world().execute(
        f"SELECT security_id, action_id, action_type, rate, new_rate FROM ({w.ACTIONS_SQL})").fetchall()}
    assert acts[(AZN, "pred:wrds:secddiv:028272:90:2025-08-08")] == ("cash_dividend", pytest.approx(1.03), None)
    assert acts[(ADS, "wrds:secddiv:028272:90:2025-08-08")] == ("cash_dividend", 0.515, None)
    assert (ADS, "wrds:split:028272:90:2015-07-27") in acts
    assert not [k for k in acts if k[0] == AZN and acts[k][0] != "cash_dividend"], "no ADS split on the share"
    # The share's own 2002 dividend is its unserved OTC line's; the ADS's of the same day stands for it, once.
    azn_2002 = [k for k in acts if k[0] == AZN and k[1].endswith("2002-02-20")]
    assert azn_2002 == [(AZN, "pred:wrds:secddiv:028272:90:2002-02-20")], azn_2002


def test_the_old_lines_permno_links_to_the_predecessor_not_to_the_successor_by_ticker():
    """CRSP's PERMNO 79363 is the ADS (ticker AZN, header CUSIP 04635310) to 2025-12-31. The ticker rule put it on
    028272:01, whose spine ticker AZN is; its CUSIP finds the ADS's own Compustat line instead (rule 4)."""
    con = _world()
    con.execute("CREATE TABLE stg_wrds_dsf (permno TEXT, dlycaldt DATE, hdrcusip TEXT, cusip TEXT, ticker TEXT)")
    con.execute("INSERT INTO stg_wrds_dsf VALUES ('79363', '2025-12-31', '04635310', '04635310', 'AZN')")
    con.execute("UPDATE stg_wrds_secd SET cusip = CASE iid WHEN '90' THEN '046353108' ELSE 'G0593M107' END")
    con.execute("INSERT INTO stg_wrds_secd (gvkey, iid, datadate, tic, cusip, curcdd, prccd, ajexdi, exchg, run_id) "
                "VALUES ('028272', '01', '2025-12-31', 'AZN', 'G0593M107', 'USD', 150.0, 1.0, 11, 'r')")
    con.execute("CREATE TABLE stg_spine (security_id TEXT, ticker TEXT, cusip TEXT, is_etf BOOLEAN, inception DATE)")
    con.execute(f"INSERT INTO stg_spine VALUES ('{AZN}', 'AZN', NULL, false, NULL)")
    assert con.execute(w.PERMNO_LINK).fetchall() == [("79363", ADS, "compustat")]


def test_the_link_is_part_of_the_recorded_identity():
    """A build on the live copy reloads both ids whole when a link forms or goes (``incremental.scope``)."""
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE _universe (security_id TEXT)")
    con.execute("CREATE TEMP TABLE _permno_link (permno TEXT, security_id TEXT, how TEXT)")
    con.execute("CREATE TEMP TABLE _gvkey_alias (gid TEXT, security_id TEXT)")
    con.execute("CREATE TEMP TABLE _common_class (security_id TEXT)")
    con.execute("CREATE TEMP TABLE _unlisted_class (cik TEXT, as_of DATE, listed DOUBLE, shares DOUBLE, partner DOUBLE)")
    assert con.execute(incremental.identity_sql()).fetchall() == [("predecessor", ADS, AZN, None)]
