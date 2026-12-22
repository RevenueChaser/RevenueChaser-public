"""Compustat as the one primary price source (master plan of 2 Nov 2026, items 1-3 and 8; avo, 3 Nov 2026: "Biz şuan
compustat ile tüm geçmişi doldurmak ve geleceği de böyle devam ettirmek istiyoruz").

The fixture is ``test_prices_wrds``'s (AAPL ``001690:01``, a 2-for-1 split ex 4 Jun 2025 that ``ajexdi`` carries,
a 1.00 dividend ex 5 Jun 2025, CRSP's 3 Jun close 202.1 against Compustat's 202.0); a fake WRDS worker answers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import duckdb
import pytest

from revenuechaser.rcdata.build.prices import wrds_history

from .test_prices_wrds import (AAPL, JUNE, FakeWrds, _backfill, _build, _data, _q, built, env, fake,  # noqa: F401
                               whole_builds)
from revenuechaser.rcdata.build.spine import wrds


def _serve(monkeypatch, data):
    conn = FakeWrds(data)
    monkeypatch.setattr(wrds, "_factory", lambda: conn)
    wrds.reset()
    _build()
    return conn


# ── Step 1: Compustat first, the whole priced history, the Arca listings ─────────────────────────────────────

def test_compustat_history_starts_on_its_earliest_priced_day_and_asks_the_arca_exchanges(monkeypatch):
    monkeypatch.undo()                                       # the real START_YEAR, not the fixture's 2024
    as_of = date(2026, 10, 27)
    assert wrds_history.COMPUSTAT_START == date(1983, 12, 30)
    assert wrds_history.years("secd", as_of)[0] == 1983 and wrds_history.years("sec_divid", as_of)[0] == 1983
    assert wrds_history.COMPUSTAT_EXCHG == (11, 12, 14, 17, 21)
    sql = wrds_history.year_sql("secd", 1983)
    assert "exchg IN (11, 12, 14, 17, 21)" in sql and "BETWEEN '1983-01-01' AND '1983-12-31'" in sql


def test_a_compustat_bar_wins_its_session_over_crsps(built):
    june = _q("SELECT session_date, close, source FROM price_bar_daily WHERE security_id = ? "
              "AND session_date < '2026-01-01' ORDER BY session_date", [AAPL])
    assert [str(r["session_date"]) for r in june] == JUNE
    assert {r["source"] for r in june} == {wrds_history.COMPUSTAT}
    assert june[1]["close"] == 202.0                          # Compustat's, not CRSP's 202.1


def test_an_ajexdi_change_is_a_split_where_compustats_split_table_has_none(monkeypatch):
    data = _data()
    data["comp.sec_split"] = []                               # only ajexdi (2 -> 1 on 4 Jun) says AAPL split
    _serve(monkeypatch, data)
    splits = _q("SELECT ex_date, ratio, applied, source_id FROM corporate_action WHERE security_id = ? "
                "AND action = 'split'", [AAPL])
    assert [(str(s["ex_date"]), s["ratio"], s["applied"]) for s in splits] == [("2025-06-04", 2.0, True)]
    assert splits[0]["source_id"].startswith("wrds:ajexdi:")
    view = {str(r["session_date"]): r["close"] for r in _q(
        "SELECT session_date, close FROM price_bars_daily WHERE ticker = 'AAPL'")}
    assert view["2025-06-03"] == pytest.approx(202.0 / 2)    # split-adjusted by the ajexdi factor


def test_an_ajexdi_split_is_not_added_where_compustats_split_table_has_it(built):
    splits = _q("SELECT source_id FROM corporate_action WHERE security_id = ? AND action = 'split'", [AAPL])
    assert [s["source_id"] for s in splits] == ["wrds:split:001690:01:2025-06-04"]


def _secd_con(rows):
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, curcdd TEXT, prccd DOUBLE, "
                "ajexdi DOUBLE, trfd DOUBLE, div DOUBLE, divd DOUBLE, divsp DOUBLE, source_as_of DATE, "
                "fetched_at DOUBLE, run_id TEXT)")
    con.executemany("INSERT INTO stg_wrds_secd VALUES ('001690', '01', ?, 'USD', ?, ?, 1.0, NULL, NULL, NULL, NULL, "
                    "NULL, ?)", rows)
    con.execute("CREATE TABLE stg_wrds_split (gvkey TEXT, iid TEXT, datadate DATE, split DOUBLE)")
    return con


def test_an_ajexdi_or_return_step_between_two_answers_is_neither_a_split_nor_a_return():
    """A year partition keeps the ``ajexdi`` basis of the day it was asked: the monthly refresh re-asks only the
    newest years, so a split after an older year was asked shows as an ``ajexdi`` step at the partition boundary.
    Only two rows of one answer (one ``run_id``) are compared."""
    con = _secd_con([("2024-12-31", 100.0, 2.0, "old"), ("2025-01-02", 101.0, 1.0, "new"),
                     ("2025-01-03", 51.0, 0.5, "new")])
    got = con.execute(f"SELECT ex_date, new_rate FROM ({wrds_history.AJEXDI_SPLITS})").fetchall()
    assert got == [(date(2025, 1, 3), 2.0)]                  # the in-answer step only
    ret = [r[0] for r in con.execute(f"SELECT {wrds_history.COMP_RETURN} FROM (SELECT *, {wrds_history.SECD_DIV} "
                                     "AS div_day FROM stg_wrds_secd) "
                                     "WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate) "
                                     "ORDER BY datadate").fetchall()]
    assert ret[1] is None and ret[2] == pytest.approx(51.0 / 0.5 / (101.0 / 1.0) - 1)


# ── Step 2: CRSP only as a narrow fallback ─────────────────────────────────────────────────────────────────────

def _crsp(permno, day, close, cusip, ticker):
    return {"permno": permno, "dlycaldt": day, "dlyprc": close, "dlyopen": close, "dlyhigh": close, "dlylow": close,
            "dlyvol": 1e4, "dlyret": 0.0, "shrout": 1e3, "hdrcusip": cusip, "cusip": cusip, "ticker": ticker,
            "dlycumfacpr": 1.0, "dlyorddivamt": 0.0}


def test_no_crsp_bar_is_served_whatever_compustat_has(monkeypatch):
    """avo, 4 Nov 2026: CRSP is the cross-check only. A day only CRSP has is not served (AAPL's 9 Jun), and neither
    is the whole history of a security Compustat never priced (SPY here) -- decision 7 of the 3 Nov switch plan is
    replaced. CRSP's shares size no market cap either."""
    data = _data()
    data["crsp.dsf_v2"] += [_crsp("84398", "2025-06-06", 590.0, "78462F10", "SPY"),            # CRSP's alone
                            {**_data()["crsp.dsf_v2"][4], "dlycaldt": "2025-06-09", "dlyprc": 101.0}]   # AAPL
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] == JUNE[2]:
            r["cshoc"] = None                                 # a Compustat day without shares, trfd present
    _serve(monkeypatch, data)
    assert not _q("SELECT 1 FROM price_bar_daily WHERE source = ?", [wrds_history.CRSP])
    assert not _q("SELECT 1 FROM market_cap_daily WHERE shares_source = ?", [wrds_history.CRSP])


def test_a_day_compustat_prices_without_trfd_is_compustats_bar_with_a_flagged_price_only_return(monkeypatch):
    """Coordinator's homesrv measurement (3 Nov 2026, 0 WRDS queries): an empty ``trfd`` almost always means no
    distribution that day; the price-only return matches CRSP's ``dlyret`` within 0.01 % on 97.69 % of 4,069,937
    matched days, as the ``trfd`` formula does on its rows. So the day stays Compustat's, CUSIP link or not."""
    data = _data()
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] == JUNE[1]:
            r["trfd"] = None                                  # CMG-type: Compustat has the price, no trfd
    _serve(monkeypatch, data)
    june = _q("SELECT session_date, close, source FROM price_bar_daily WHERE security_id = ? "
              "AND session_date < '2026-01-01' ORDER BY session_date", [AAPL])
    assert {r["source"] for r in june} == {wrds_history.COMPUSTAT} and june[1]["close"] == 202.0


def _div_con(rows):
    """``stg_wrds_secd`` rows ``(day, prccd, ajexdi, trfd, div, divd, divsp)`` of one security, one answer."""
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, prccd DOUBLE, ajexdi DOUBLE, "
                "trfd DOUBLE, div DOUBLE, divd DOUBLE, divsp DOUBLE, run_id TEXT)")
    con.executemany("INSERT INTO stg_wrds_secd VALUES ('001690', '01', ?, ?, ?, ?, ?, ?, ?, 'r')", rows)
    return con.execute(f"SELECT {wrds_history.COMP_RETURN}, {wrds_history.COMP_RETURN_BASIS} FROM (SELECT *, "
                       f"{wrds_history.SECD_DIV} AS div_day FROM stg_wrds_secd) "
                       "WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate) ORDER BY datadate").fetchall()


def test_the_return_rule_trfd_else_price_plus_the_days_cash_distribution():
    got = _div_con([("2025-06-02", 100.0, 1.0, 1.0, None, None, None),
                    ("2025-06-03", 101.0, 1.0, 1.01, None, None, None),
                    ("2025-06-04", 100.0, 1.0, None, None, None, None),
                    ("2025-06-05", 99.0, 1.0, None, 0.5, 0.5, None),
                    ("2025-06-06", 49.0, 0.5, None, 0.25, None, 0.25)])
    assert got[0] == (None, None)                            # no return, no basis
    assert got[1][0] == pytest.approx(101.0 * 1.01 / 100.0 - 1) and got[1][1] == "trfd"
    assert got[2][0] == pytest.approx(100.0 / 101.0 - 1) and got[2][1] == "price_only"
    assert got[3][0] == pytest.approx((99.0 + 0.5) / 100.0 - 1) and got[3][1] == "price_dividend"
    assert got[4][0] == pytest.approx((49.0 + 0.25) / 0.5 / 99.0 - 1) and got[4][1] == "price_dividend"


def test_the_secd_pull_names_its_dividend_columns():
    sql = wrds_history.year_sql("secd", 2025)
    for col in ("div", "divd", "divsp", "divrc", "cheqv", "capgn", "curcddv"):
        assert f" {col}," in sql or f" {col} " in sql, col


def test_compustats_secd_dividend_is_the_action_and_sec_divid_only_its_fallback(monkeypatch):
    data = _data()
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] == JUNE[3]:
            r["div"], r["divd"], r["curcddv"] = 1.0, 1.0, "USD"  # secd carries the 5 Jun dividend; sec_divid does too
    data["comp.sec_divid"] += [{"gvkey": "001690", "iid": "01", "datadate": JUNE[1], "div": 0.5, "divd": 0.5,
                                "curcddv": "USD"}]
    _serve(monkeypatch, data)
    divs = _q("SELECT ex_date, amount, source_id FROM corporate_action WHERE security_id = ? "
              "AND action = 'cash_dividend' ORDER BY ex_date", [AAPL])
    june = [d for d in divs if str(d["ex_date"]) == JUNE[3]]
    assert [(d["amount"], d["source_id"]) for d in june] == [(1.0, f"wrds:secddiv:001690:01:{JUNE[3]}")]
    assert [d["source_id"] for d in divs if str(d["ex_date"]) == JUNE[1]] == [f"wrds:div:001690:01:{JUNE[1]}"], \
        "sec_divid's dividend stays where secd has none that day"


def test_a_secd_row_after_the_build_date_is_never_served(monkeypatch):
    """Review SHOULD 1-2 of #382: the cut is the build's own date (the fixture's clock: the 27 Oct 2026 session), not
    the wall clock, so a rebuild for a past day serves nothing later and the test does not rot with the calendar."""
    from datetime import timedelta

    from .test_prices_wrds import _secd
    build_day = date(2026, 10, 27)
    data = _data()
    data["comp.secd"] += [_secd("001690", "01", (build_day + timedelta(days=d)).isoformat(), "AAPL", 300.0)
                          for d in (1, 30)]                            # the next day, and a month on: both later
    _serve(monkeypatch, data)
    assert not _q("SELECT 1 FROM price_bar_daily WHERE session_date > ?", [build_day])


def test_a_crsp_bar_never_replaces_compustats_on_an_empty_trfd_day(monkeypatch):
    data = _data()
    # GAPX: the spine holds no CUSIP for it, so its PERMNO links by ticker; Compustat holds it under 077777:01.
    data["comp.secd"] += [_secd_row("077777", "2025-06-06", "GAPX", 50.0, "454545459", trfd=None)]
    data["crsp.dsf_v2"] += [_crsp("66666", "2025-06-06", 51.0, "45454545", "GAPX")]
    _serve(monkeypatch, data)
    got = _q("SELECT close, source FROM price_bar_daily WHERE session_date = '2025-06-06' AND close IN (50.0, 51.0)")
    assert got == [{"close": 50.0, "source": wrds_history.COMPUSTAT}]


DELIST = "crsp_a_stock.stkdelists"


def test_crsps_delisting_table_serves_no_bar_and_a_delisted_name_is_in_no_table(monkeypatch):
    """avo, 4 Nov 2026: the store holds today's universe, so nothing delisted is in it, and PR 382's "CRSP for
    delisted names" step is gone. OLDCO (Compustat to 4 Mar 2024, a CUSIP-linked PERMNO, a ``stkdelists`` row with a
    delisting price and return) gets no bar at all -- not Compustat's, not CRSP's days up to the delisting, not the
    delisting day's own price. ``stkdelists`` is still fetched (the table is in the WRDS inventory), and nothing in
    the serving build reads it."""
    data = _data()
    data["crsp.dsf_v2"] += [_crsp("50000", d, c, "68000010", "OLDA")
                            for d, c in (("2024-03-01", 5.0), ("2024-03-04", 5.1), ("2024-03-05", 4.0))]
    data["crsp.dsf_v2"] += [{**_crsp("50000", "2024-03-06", None, "68000010", "OLDA"), "dlyret": -0.25}]
    data[DELIST] = [{"permno": "50000", "delistingdt": "2024-03-06", "deldtprc": 3.0, "delret": -0.25}]
    _serve(monkeypatch, data)
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = '099999:01'")
    assert not _q("SELECT 1 FROM price_bar_daily WHERE source = ?", [wrds_history.CRSP])
    assert "stkdelists" in wrds_history.CRSP_TABLES and wrds_history.TABLES["stkdelists"]["sql"] == (
        "SELECT permno, delistingdt, deldtprc, deldtprcflg, delactiontype, delstatustype, delreasontype, "
        "delpaymenttype, delpermno, delpermco, delret, delretmisstype, delnextdt, delnextprc, delnextprcflg, "
        "delamtdt, deldivamt, deldistype, deldlydt FROM crsp_a_stock.stkdelists")


def test_the_difference_report_no_longer_checks_a_delisting_return():
    """``crsp_delisting_returns`` went with the delisted names: there is no delisting day in the store to check
    ``delret`` against. The five comparisons that are left are the cross-check CRSP is now for."""
    assert wrds_history.COMPARISONS == ("crsp_vs_compustat", "compustat_vs_alpaca", "crsp_vs_alpaca",
                                        "compustat_returns", "crsp_returns")
    assert not any(hasattr(wrds_history, name) for name in
                   ("CRSP_FALLBACK", "CRSP_ONLY_DAYS", "DELIST_BARS", "DELISTED", "CRSP_OWN_SPLITS",
                    "delisted_final_days")), "no CRSP serving rule is left"


def _secd_row(gvkey, day, tic, close, cusip, trfd=1.0):
    from .test_prices_wrds import _secd
    return _secd(gvkey, "01", day, tic, close, trfd=trfd, cusip=cusip)


# ── Step 3: Alpaca is the tester, never a served bar ───────────────────────────────────────────────────────────

def test_no_alpaca_bar_is_served_and_compustat_serves_the_newest_sessions(built):
    assert {r["source"] for r in _q("SELECT DISTINCT source FROM price_bar_daily")} <= {
        wrds_history.COMPUSTAT, wrds_history.CRSP, "market_series/cboe"}
    october = _q("SELECT session_date, close, source FROM price_bar_daily WHERE security_id = ? "
                 "AND session_date >= '2026-10-01' ORDER BY session_date", [AAPL])
    assert [(str(r["session_date"]), r["close"]) for r in october] == [
        ("2026-10-21", 199.5), ("2026-10-22", 200.0), ("2026-10-23", 199.9), ("2026-10-26", 201.0),
        ("2026-10-27", 202.5)]
    assert {r["source"] for r in october} == {wrds_history.COMPUSTAT}


def test_the_daily_alpaca_run_asks_only_the_names_at_risk(fake, http_mock):
    from urllib.parse import parse_qs, urlparse

    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.prices import actions, bars
    assert _backfill()["result"] == "changed"
    assert base.run_request({"dataset": actions.NAME, "params": {"as_of": "2026-10-27"}})["result"] != "failed"
    row = base.run_request({"dataset": bars.NAME, "params": {"as_of": "2026-10-27"}})
    asked = {s for r in http_mock.calls("/v2/stocks/bars")
             for s in parse_qs(urlparse(str(r.url)).query)["symbols"][0].split(",")}
    assert asked == {"AAPL"}, "AAPL alone: its Compustat dividend went ex on 23 Oct"
    assert "Alpaca tester: 1 of 5 names at risk (1 dividend)" in row["note"]


def test_the_tester_flags_a_history_close_alpaca_disagrees_with(built):
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    issues = {i["key"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
              if i["kind"] == "alpaca_close_differs"}
    assert issues == {f"{AAPL}:2026-10-27:{wrds_history.COMPUSTAT}": "compustat 202.5000, alpaca 202.0000"}


def test_the_risk_set_names_each_reason(monkeypatch):
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving, stage, tester
    from .test_prices_wrds import _secd

    def rows(gvkey, closes, **kw):
        days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
        return [{**_secd(gvkey, "01", d, gvkey, c, **{k: (v[i] if isinstance(v, list) else v) for k, v in kw.items()}),
                 "datadate": date.fromisoformat(d), "source_as_of": date(2026, 10, 27), "fetched_at": 1.0,
                 "run_id": "r"} for i, (d, c) in enumerate(zip(days, closes))]
    secd = (rows("000001", [10] * 5) + rows("000002", [10] * 5, trfd=[1, 1, None, 1, 1])
            + rows("000003", [20, 20, 10, 10, 10], ajexdi=[2, 2, 1, 1, 1]) + rows("000004", [10] * 5)
            + rows("000005", [4.0] * 5))
    stage.write_rows(secd, wrds_history.SECD + wrds_history.PROVENANCE, wrds_history.partition_path("secd", 2026))
    # secd.exchg is today's code: an exchange move is a sec_idhist EXCHG period starting in the window (the spine's
    # wrds/sec_idhist snapshot).
    from revenuechaser.rcdata.build.spine import wrds as spine_wrds
    stage.write_rows([{"gvkey": "000004", "iid": "01", "item": "EXCHG", "itemvalue": "11",
                       "efffrom": date(2026, 10, 23), "effthru": None, "source_as_of": date(2026, 10, 27),
                       "fetched_at": 1.0, "run_id": "s"},
                      {"gvkey": "000004", "iid": "01", "item": "EXCHG", "itemvalue": "14",
                       "efffrom": date(2001, 1, 2), "effthru": date(2026, 10, 22), "source_as_of": date(2026, 10, 27),
                       "fetched_at": 1.0, "run_id": "s"},
                      {"gvkey": "000001", "iid": "01", "item": "EXCHG", "itemvalue": "14",
                       "efffrom": date(2001, 1, 2), "effthru": None, "source_as_of": date(2026, 10, 27),
                       "fetched_at": 1.0, "run_id": "s"},
                      # a first listing inside the window is no move (delta review NIT of #382)
                      {"gvkey": "000008", "iid": "01", "item": "EXCHG", "itemvalue": "14",
                       "efffrom": date(2026, 10, 23), "effthru": None, "source_as_of": date(2026, 10, 27),
                       "fetched_at": 1.0, "run_id": "s"}],
                     spine_wrds.IDHIST + spine_wrds.PROVENANCE,
                     spine_wrds.parquet_dir("wrds/sec_idhist") / "snapshot=2026-10-27" / "sec_idhist.parquet")
    ops.sync_issues(prices_serving.NAME, prices_serving.ISSUE_KINDS,
                    [("price_gap_no_action", "000006:01:2026-10-22", "x3.000, no split")])
    assert tester.at_risk(date(2026, 10, 27)) == {
        "000002:01": ["trfd_empty"], "000003:01": ["split"], "000004:01": ["exchange_move"],
        "000005:01": ["low_price"], "000006:01": ["price_gap"]}


# ── Step 4 (Order 4): real splits stop raising price_gap_no_action ─────────────────────────────────────────────
# homesrv, 2 Nov 2026: 1,167 open price_gap_no_action issues sit on a split CRSP's dlycumfacpr records and
# corporate_action lacked (22 of them Tier A). The detector (serving.py, GAP_FACTOR) counts a split from any source.

def _gap_issues():
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    # #661: a split-sized gap whose known shares do not move is named as a real move, still an issue
    return {i["key"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
            if i["kind"] in ("price_gap_no_action", "price_gap_real_move")}


def _split_unknown_to_compustat(data):
    """AAPL's 4 Jun 2025 split as comp.secd and comp.sec_split miss it: no split row, ajexdi flat."""
    data["comp.sec_split"] = []
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] < "2026":
            r["ajexdi"] = 1.0
    return data


def test_a_split_only_crsp_records_and_the_served_close_jumps_across_is_applied_from_crsp(monkeypatch):
    """avo, 21 Nov 2026 on #661: a split only ``dlycumfacpr`` records, that no Compustat or Alpaca split is within
    ``SPLIT_SAME_DAYS`` of and the served close jumps ``GAP_FACTOR`` or more across, is a split Compustat lacks and
    the served history is wrong there, so it **is applied**, from CRSP, as source ``wrds/crsp`` -- the one CRSP row
    that is served. It stays named, as ``split_applied_crsp``, so the exception is visible, and the day is no
    ``price_gap_no_action``."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    _serve(monkeypatch, _split_unknown_to_compustat(_data()))      # CRSP's dlycumfacpr: 2.0 -> 1.0 on 4 Jun
    assert f"{AAPL}:{JUNE[2]}" not in _gap_issues()
    splits = _q("SELECT ex_date, ratio, applied, source, source_id FROM corporate_action WHERE security_id = ? "
                "AND action = 'split'", [AAPL])
    assert [(str(s["ex_date"]), s["ratio"], s["applied"], s["source"]) for s in splits] \
        == [(JUNE[2], 2.0, True, wrds_history.CRSP)], splits
    assert splits[0]["source_id"].startswith("wrds:crspsplit:")
    view = {str(r["session_date"]): r["close"] for r in _q(
        "SELECT session_date, close FROM price_bars_daily WHERE ticker = 'AAPL'")}
    assert view[JUNE[1]] == pytest.approx(202.0 / 2), "the served history before the split is adjusted by it"
    issues = {i["kind"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
              if i["key"] == f"{AAPL}:{JUNE[2]}" and i["kind"].startswith("split_")}
    assert set(issues) == {"split_applied_crsp"}, issues
    assert "PERMNO 14593" in issues["split_applied_crsp"] and "applied from CRSP" in issues["split_applied_crsp"]


def test_a_crsp_only_split_and_a_compustat_special_of_one_day_are_both_applied_on_the_old_basis(monkeypatch):
    """#2580: one distribution CRSP books as a split factor and Compustat as a special cash dividend, on one day
    (008214:01 6 Nov 1986: CRSP 2.459537, Compustat 52.0; close 81.625 -> 12.125). The two are not one event counted
    twice: they are two parts of it, and only both explain the close, (81.625 - 52) / 2.459537 = 12.05 (the split
    alone leaves -63 % on the day, the dividend alone -59 %). So both stay applied, and the dividend is measured
    against the close before on the old basis: ``ajexdi`` is flat, so Compustat's amount is per old share, and the
    close is not carried across a CRSP split (``CLOSE_CARRIED_SQL``'s callers, review of #2556). The double that
    #2580 saw was Compustat's regular copy of the special (``div - divsp`` = 0), gone with #2543."""
    data = _split_unknown_to_compustat(_data())                # CRSP's dlycumfacpr: 2.0 -> 1.0 on 4 Jun
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] == JUNE[2]:
            r["div"], r["divsp"], r["curcddv"] = 50.0, 50.0, "USD"
    _serve(monkeypatch, data)
    day = _q("SELECT action, ratio, amount, special, applied, source FROM corporate_action WHERE security_id = ? "
             "AND ex_date = ? ORDER BY action", [AAPL, JUNE[2]])
    assert [(a["action"], a["applied"], a["source"]) for a in day] == [
        ("cash_dividend", True, wrds_history.NAME), ("split", True, wrds_history.CRSP)], day
    assert day[0]["amount"] == 50.0 and day[0]["special"] is True and day[1]["ratio"] == 2.0, day
    rows = _q("SELECT valid_to, split_factor, tr_factor FROM adj_factor WHERE security_id = ? ORDER BY valid_to",
              [AAPL])
    at = [i for i, r in enumerate(rows) if str(r["valid_to"]) == JUNE[2]][0]
    step = {k: rows[at][k] / (rows[at + 1][k] if at + 1 < len(rows) else 1.0) for k in ("split_factor", "tr_factor")}
    assert step["split_factor"] == pytest.approx(0.5), rows
    # 202.0 is the raw close before (3 Jun); carried across CRSP's split it would read 101.0 and give 1 - 50/101.
    assert step["tr_factor"] == pytest.approx((1 - 50.0 / 202.0) / 2.0), rows


def _split_compustat_dates_apart(data, day: str, ratio: float = 2.0):
    """Compustat records AAPL's 2-for-1, but on ``day`` instead of CRSP's 4 Jun ex-date, and ``ajexdi`` is flat so
    that one row is its only split. The served closes still halve across 4 Jun, as NVDA's do across 17 Sep 2001."""
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] < "2026":
            r["ajexdi"] = 1.0
    data["comp.sec_split"] = [{"gvkey": "001690", "iid": "01", "datadate": day, "split": ratio}]
    return data


def _aapl_splits():
    return [(str(s["ex_date"]), s["ratio"], s["source"]) for s in
            _q("SELECT ex_date, ratio, source FROM corporate_action WHERE security_id = ? AND action = 'split' "
               "AND applied ORDER BY ex_date", [AAPL])]


def _aapl_oldest_split_factor():
    """The factor that turns AAPL's oldest nominal close into today's basis: the product of 1/ratio over every
    applied split. Two rows for one split make it the square of what it should be."""
    return _q("SELECT split_factor FROM adj_factor WHERE security_id = ? ORDER BY valid_to", [AAPL])[0][
        "split_factor"]


def test_a_crsp_split_another_source_dates_apart_at_the_same_ratio_is_applied_once(monkeypatch):
    """#661, measured on the live file 21 Nov 2026: NVDA's 2-for-1 is Compustat's 12 Sep 2001 (the first planned
    date, the week the exchanges were closed) and CRSP's 17 Sep 2001 (the real ex-date). Five days apart, so
    ``SPLIT_SAME_DAYS`` did not pair them, and the same ratio, so applying CRSP's row stepped the share basis a
    second time: NVDA's oldest ``split_factor`` came out 1/960 where 1/480 is right, every adjusted close before
    12 Sep 2001 half of it. One split the two sources date apart is applied **once**, and the day it is applied on
    is the day the served bars change basis -- CRSP's here, because the other source's day lies outside the gap the
    jump is measured across (avo, 22 Nov 2026: the real ex-date wins)."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    _serve(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30"))
    assert _aapl_splits() == [(JUNE[2], 2.0, wrds_history.CRSP)], "applied once, on the real ex-date"
    assert _aapl_oldest_split_factor() == pytest.approx(1 / 2), "the share basis steps once, not twice"
    view = {str(r["session_date"]): r["close"] for r in _q(
        "SELECT session_date, close FROM price_bars_daily WHERE ticker = 'AAPL'")}
    assert view[JUNE[1]] == pytest.approx(202.0 / 2), "the bar before the real ex-date is adjusted by the split"
    issues = {i["kind"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
              if i["key"] == f"{AAPL}:{JUNE[2]}" and i["kind"].startswith("split_")}
    assert set(issues) == {"split_crsp_restated"}, issues
    assert "wrds/prices has the same split at ratio 2.0000 on 2025-05-30, 5 day(s) away" \
        in issues["split_crsp_restated"]
    assert f"{AAPL}:{JUNE[2]}" not in _gap_issues(), "the applied split explains the gap"


def test_the_row_the_real_ex_date_stands_in_for_is_kept_unapplied_with_its_reason(monkeypatch):
    """The other source's row is not deleted: it records the same split, so it stays in ``corporate_action``
    unapplied, its reason naming the day the basis changed, and ``action_not_applied`` names it. That is how a
    reader sees the two dates and why one of them won (avo, 22 Nov 2026)."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    _serve(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30"))
    held = _q("SELECT ex_date, source, applied, not_applied_why, source_id FROM corporate_action "
              "WHERE security_id = ? AND action = 'split' AND NOT applied", [AAPL])
    assert [(str(r["ex_date"]), r["source"], r["applied"]) for r in held] \
        == [("2025-05-30", wrds_history.NAME, False)], held
    assert held[0]["not_applied_why"] == ("restated by CRSP: the same split, and the served close changes basis "
                                          f"across {JUNE[2]}, the real ex-date, which CRSP's row carries")
    named = {i["key"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
             if i["kind"] == "action_not_applied"}
    assert held[0]["source_id"] in named, named
    assert "restated by CRSP" in named[held[0]["source_id"]]


def test_the_restated_split_detail_names_the_day_the_served_bars_change_basis(monkeypatch):
    """The two days are not interchangeable: the served close jumps between the bars around CRSP's day and not
    across the other source's, so CRSP's is the real ex-date and the bars in between come onto the right basis."""
    _serve(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30"))
    detail = _crsp_only_details("split_crsp_restated")[f"{AAPL}:{JUNE[2]}"]
    assert ("the served close jumps x0.502 between 2025-06-03 and 2025-06-04 and not across 2025-05-30, so "
            "2025-06-04 is the real ex-date and **CRSP's row is the applied one**; wrds/prices's row stands "
            "unapplied, and the bars between the two days are now on the right basis") in detail


def _split_dates_apart_in_one_bar_gap(data):
    """Both days fall in the same gap between served bars: AAPL's 2025 Compustat bars are 2 and 9 June only (the
    closes halve across the gap), CRSP's ``dlycumfacpr`` steps on the 4th and Compustat dates the split on the 8th.
    Four days apart, so the day rule leaves them alone, and neither day has a served bar on both sides of it."""
    from .test_prices_wrds import _secd
    data["comp.secd"] = [r for r in data["comp.secd"] if not (r["gvkey"] == "001690" and r["datadate"] < "2026")] + [
        _secd("001690", "01", d, "AAPL", c) for d, c in (("2025-06-02", 200.0), ("2025-06-09", 100.0))]
    data["comp.sec_split"] = [{"gvkey": "001690", "iid": "01", "datadate": "2025-06-08", "split": 2.0}]
    return data


def test_where_both_days_fall_in_one_bar_gap_the_other_sources_row_stays_the_applied_one(monkeypatch):
    """The served bars are the evidence, and here they have none: no bar sits between the two days, so neither is
    shown to be the day the basis changed and no bar's basis moves either way. The conservative answer is to leave
    the other source's row applied and hold CRSP's back, as before avo's decision (#661, 22 Nov 2026)."""
    _serve(monkeypatch, _split_dates_apart_in_one_bar_gap(_data()))
    assert _aapl_splits() == [("2025-06-08", 2.0, wrds_history.NAME)], "the other source's row stays applied"
    assert not _q("SELECT 1 FROM corporate_action WHERE security_id = ? AND action = 'split' AND NOT applied",
                  [AAPL]), "nothing is held back where the bars cannot tell the two days apart"
    detail = _crsp_only_details("split_crsp_restated")[f"{AAPL}:{JUNE[2]}"]
    assert ("both days fall between the served bars 2025-06-02 and 2025-06-09, so the bars cannot tell them apart "
            "and no bar's basis moves either way: wrds/prices's row stays the applied one") in detail


def _restated_count(note: str) -> tuple[int, int]:
    """The build note's restated counts: how many pairs the rule took, and how many of those it applied from CRSP
    as the real ex-date. ``(0, 0)`` where it looked at a pair and took neither."""
    import re
    m = re.search(r"(\d+) the same split another source dates within \d+ days at the same ratio "
                  r"\((\d+) of them applied from \S+ as the real ex-date", note)
    assert m, note
    return int(m.group(1)), int(m.group(2))


def test_a_same_ratio_split_further_away_than_the_window_is_still_applied(whole_builds, monkeypatch):
    """The window is the belt (``SPLIT_SAME_RATIO_DAYS``): of the 80 applied CRSP splits measured, a Compustat
    split of the security sits within 7 days of exactly one, and the five pairs further out all have ratios of
    their own. A pair further apart than the window stays two events here, so nothing is silently merged -- the
    rule looked and took none, which is what the note's count of 0 says."""
    note = _serve_note(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-26"))   # 9 days from 4 Jun
    assert _aapl_splits() == [("2025-05-26", 2.0, wrds_history.NAME), (JUNE[2], 2.0, wrds_history.CRSP)]
    assert _aapl_oldest_split_factor() == pytest.approx(1 / 4)
    assert _restated_count(note) == (0, 0), "the rule looked at the pair and took neither day"
    assert not _crsp_only_details("split_crsp_restated")


def test_a_split_of_another_ratio_inside_the_window_is_still_applied(whole_builds, monkeypatch):
    """The ratio is the rule. The five measured pairs that are two events are 2.5 times apart or more (ATI,
    2.02008 against 5.0), far outside ``SPLIT_RATIO_TOLERANCE``: a different ratio a few days off is a second
    event, applied beside CRSP's, and the note's count of 0 says the rule looked at it."""
    note = _serve_note(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30", ratio=5.0))
    assert _aapl_splits() == [("2025-05-30", 5.0, wrds_history.NAME), (JUNE[2], 2.0, wrds_history.CRSP)]
    assert _restated_count(note) == (0, 0), "the rule looked at the pair and took neither day"
    assert not _crsp_only_details("split_crsp_restated")


def test_a_ratio_apart_only_by_the_factors_rounding_is_one_split(monkeypatch):
    """``dlycumfacpr`` and ``ajexdi`` are rounded, so the same split's two quotients differ a little:
    ``SPLIT_RATIO_TOLERANCE`` of each other is one ratio. The pair is then one split, and it is applied on the day
    the served bars change basis, as any other restated pair -- the other source's 2.004 row is held back."""
    _serve(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30", ratio=2.004))
    assert _aapl_splits() == [(JUNE[2], 2.0, wrds_history.CRSP)], "one split, on the real ex-date"
    held = _q("SELECT ex_date, ratio FROM corporate_action WHERE security_id = ? AND action = 'split' "
              "AND NOT applied", [AAPL])
    assert [(str(r["ex_date"]), r["ratio"]) for r in held] == [("2025-05-30", 2.004)], held
    assert set(_crsp_only_details("split_crsp_restated")) == {f"{AAPL}:{JUNE[2]}"}


def test_the_restated_count_is_in_the_build_note(whole_builds, monkeypatch):
    note = _serve_note(monkeypatch, _split_compustat_dates_apart(_data(), "2025-05-30"))
    assert ("split_only_crsp: 0 applied as wrds/crsp (the served close jumps 1.9 times or more: Compustat lacks "
            "the split, #661), 1 the same split another source dates within 7 days at the same ratio (1 of them "
            "applied from wrds/crsp as the real ex-date, the other source's row held back), 0 counted with no jump "
            "in the served bars (a cross-check, not an issue: #1413 P-E), 0 with no served bar on both sides "
            "within 7 days, not named") in note


def test_the_note_counts_a_pair_in_one_bar_gap_as_taken_but_not_moved(whole_builds, monkeypatch):
    note = _serve_note(monkeypatch, _split_dates_apart_in_one_bar_gap(_data()))
    assert _restated_count(note) == (1, 0), "one pair taken, neither day moved"


def test_the_same_gap_with_no_source_of_the_split_is_still_an_issue(monkeypatch):
    data = _split_unknown_to_compustat(_data())
    for r in data["crsp.dsf_v2"]:
        r["dlycumfacpr"] = 1.0
    _serve(monkeypatch, data)
    assert f"{AAPL}:{JUNE[2]}" in _gap_issues()


def _serve_note(monkeypatch, data) -> str:
    """``_serve``, returning the serving build's note (the bars run carries it)."""
    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.prices import actions, bars
    monkeypatch.setattr(wrds, "_factory", lambda: FakeWrds(data))
    wrds.reset()
    assert _backfill()["result"] == "changed"
    assert base.run_request({"dataset": actions.NAME, "params": {"as_of": "2026-10-27"}})["result"] != "failed"
    row = base.run_request({"dataset": bars.NAME, "params": {"as_of": "2026-10-27"}})
    assert row["result"] != "failed", row
    return row["note"]


def _crsp_only_details(kind: str = "split_only_crsp"):
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    return {i["key"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
            if i["kind"] == kind}


def test_a_split_only_crsp_names_the_served_jump_and_one_outside_the_served_bars_is_only_counted(
        whole_builds, monkeypatch):
    """Review M6 of #382: ``split_only_crsp`` stands in for ``price_gap_no_action``, so the one whose served close
    jumps (Compustat lacks the split: the served history is wrong) must not hide among the cross-check's noise. The
    issue names the served close's move across the ex-date, and the note counts the jumps. A CRSP split with no served
    bar of the security on both sides within the gap check's window touches no served bar: counted, not named."""
    data = _split_unknown_to_compustat(_data())
    # CRSP's own split a year before Compustat's AAPL series starts in this fixture: 4.0 -> 2.0 on 2 May 2024.
    data["crsp.dsf_v2"] = [{**data["crsp.dsf_v2"][0], "dlycaldt": d, "dlycumfacpr": f, "dlyret": None}
                           for d, f in (("2024-05-01", 4.0), ("2024-05-02", 2.0))] + data["crsp.dsf_v2"]
    note = _serve_note(monkeypatch, data)
    assert not _crsp_only_details(), "the jumping one is applied, so no split_only_crsp is left"
    applied = _crsp_only_details("split_applied_crsp")
    assert set(applied) == {f"{AAPL}:{JUNE[2]}"}, applied
    assert "the served close jumped x0.502 from 2025-06-03 to 2025-06-04, so Compustat lacks this split" \
        in applied[f"{AAPL}:{JUNE[2]}"]
    assert ("split_only_crsp: 1 applied as wrds/crsp (the served close jumps 1.9 times or more: Compustat lacks the "
            "split, #661), 0 the same split another source dates within 7 days at the same ratio (0 of them "
            "applied from wrds/crsp as the real ex-date, the other source's row held back), 0 counted with no jump "
            "in the served bars (a cross-check, not an issue: #1413 P-E), 1 with no served bar on both sides "
            "within 7 days, not named") in note


def test_a_split_only_crsp_the_served_close_does_not_jump_across_is_counted_not_raised(
        whole_builds, monkeypatch):
    """avo, 5 Dec 2026 ("P-E evet", #1413 P-E): a CRSP factor step the served bars do not show is a cross-check with
    nothing to do -- 615 stood open on 5 Dec as noise -- so the note counts it and no issue is raised."""
    data = _split_unknown_to_compustat(_data())
    for r in data["comp.secd"]:                       # Compustat's closes run on: no split in the served bars
        if r["gvkey"] == "001690" and r["datadate"] in JUNE[:2]:
            r["prccd"] = r["prcod"] = r["prccd"] / 2
    note = _serve_note(monkeypatch, data)
    assert not _crsp_only_details(), "a CRSP step the served bars do not show raises no issue"
    assert "split_only_crsp: 0 applied as wrds/crsp" in note
    assert "1 counted with no jump in the served bars (a cross-check, not an issue: #1413 P-E)" in note
    assert not _q("SELECT 1 FROM corporate_action WHERE source = ?", [wrds_history.CRSP]), \
        "a CRSP factor step the served bars do not show is never applied"


def test_a_dividend_before_the_first_served_bar_is_counted_and_one_inside_the_history_is_named(monkeypatch):
    """Review D6 of #420: on homesrv's build 4, 7,497 of 7,514 ``dividend_not_applied`` issues were "no close before
    the ex-date", most of them a dividend that went ex before the security's first served bar: it adjusts no served
    bar, so it is no defect, and it buried the 17 that are. Such a dividend is counted in the note and not named; one
    inside the served history with no close in the week before it is still named."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    data = _data()
    data["comp.sec_divid"] += [{"gvkey": "001690", "iid": "01", "datadate": d, "div": 0.5, "divd": 0.5,
                                "curcddv": "USD"}
                               for d in ("2025-05-15", "2025-07-01")]   # before AAPL's first bar; a gap of 25 days
    note = _serve_note(monkeypatch, data)
    named = {i["key"]: i["detail"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
             if i["kind"] == "dividend_not_applied"}
    assert list(named) == ["wrds:div:001690:01:2025-07-01"], named
    assert "no close before the ex-date" in named["wrds:div:001690:01:2025-07-01"]
    assert ("dividend_not_applied: 1 named, 1 more that went ex on or before its security's first served bar "
            "(it adjusts no served bar), not named") in note
    assert _q("SELECT applied FROM corporate_action WHERE source_id = 'wrds:div:001690:01:2025-05-15'") \
        == [{"applied": False}], "the table still records it, unapplied"


def test_only_a_cash_dividend_ex_on_or_before_the_first_served_bar_is_counted():
    """Review D7 of #420: the edges of the D6 rule, on the query itself. A cash dividend ex ON the first served bar is
    counted (no bar before it to adjust); a security with no served bar is named (nothing says the dividend is before
    its history); a spin-off before the history is named (only cash dividends are counted); an action not yet ex is
    no row."""
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    con = duckdb.connect()
    con.execute("CREATE TABLE price_bar_daily (security_id TEXT, session_date DATE)")
    con.execute("INSERT INTO price_bar_daily VALUES ('S', DATE '2025-06-02'), ('S', DATE '2025-06-03')")
    con.execute("CREATE TABLE corporate_action (source_id TEXT, action TEXT, security_id TEXT, "
                "not_applied_why TEXT, ex_date DATE, applied BOOLEAN)")
    con.execute("""INSERT INTO corporate_action VALUES
        ('before', 'cash_dividend', 'S', 'no close before the ex-date', DATE '2025-05-15', false),
        ('on_first', 'cash_dividend', 'S', 'no close before the ex-date', DATE '2025-06-02', false),
        ('inside', 'cash_dividend', 'S', 'no close before the ex-date', DATE '2025-06-03', false),
        ('no_bars', 'cash_dividend', 'X', 'no close before the ex-date', DATE '2025-05-15', false),
        ('spin', 'spin_off', 'S', 'spin_off', DATE '2025-05-15', false),
        ('later', 'cash_dividend', 'S', 'not yet ex (2026-12-01)', DATE '2026-12-01', false),
        ('done', 'cash_dividend', 'S', NULL, DATE '2025-06-03', true)""")
    rows = {r[0]: r[4] for r in con.execute(prices_serving.UNAPPLIED_SQL).fetchall()}
    assert rows == {"before": True, "on_first": True, "inside": False, "no_bars": False, "spin": False}, rows


def test_a_split_compustat_and_crsp_both_carry_is_one_action(built):
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    splits = _q("SELECT source_id FROM corporate_action WHERE security_id = ? AND action = 'split'", [AAPL])
    assert [s["source_id"] for s in splits] == ["wrds:split:001690:01:2025-06-04"]
    assert f"{AAPL}:{JUNE[2]}" not in _gap_issues()
    assert not [i for i in ops.open_issues(prices_serving.NAME, limit=500)[1] if i["kind"] == "split_only_crsp"]


def test_a_crsp_factor_step_between_two_answers_or_by_a_ticker_link_is_no_split():
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_dsf (permno TEXT, dlycaldt DATE, dlycumfacpr DOUBLE, source_as_of DATE, "
                "fetched_at DOUBLE, run_id TEXT)")
    con.executemany("INSERT INTO stg_wrds_dsf VALUES (?, ?, ?, NULL, NULL, ?)", [
        ("1", "2024-12-31", 4.0, "old"), ("1", "2025-01-02", 2.0, "new"), ("1", "2025-01-03", 1.0, "new"),
        ("2", "2025-01-02", 2.0, "new"), ("2", "2025-01-03", 1.0, "new")])
    con.execute("CREATE TABLE _permno_link AS SELECT * FROM (VALUES ('1', 'a:01', 'hdrcusip'), "
                "('2', 'b:01', 'ticker')) t(permno, security_id, how)")
    got = con.execute(f"SELECT security_id, ex_date, new_rate FROM ({wrds_history.CRSP_SPLITS})").fetchall()
    assert got == [("a:01", date(2025, 1, 3), 2.0)]


# ── Step 5: the backfill of the new range, and its dry run ─────────────────────────────────────────────────────

def test_no_wrds_price_query_selects_every_column():
    for table, spec in wrds_history.TABLES.items():
        assert "SELECT *" not in spec["sql"].upper(), table
    assert wrds_history.ASKED_COLUMNS["sec_divid"] == [c for c, _ in wrds_history.DIVID]


def _asked_tables(conn):
    import re
    return [f"{re.search(r'FROM (\w+\.\w+)', q).group(1)} {y.group(1) if (y := re.search(r'BETWEEN .(\d{4})', q)) else ''}".strip()
            for q in conn.queries]


def _old_filter(year):
    """Rewrite the newest raw sidecar of a secd year as the old exchange filter asked it."""
    from revenuechaser.rcdata.build import base
    meta = sorted(wrds_history.raw_dir("secd", year).glob("*.meta.json"))[-1]
    m = base.read_raw_json(meta)
    m["query"] = m["query"].replace("exchg IN (11, 12, 14, 17, 21)", "exchg IN (11, 12, 14)")
    base.write_raw_json(meta, m)


def test_a_secd_year_asked_with_the_old_exchange_filter_is_asked_again(fake):
    conn, _ = fake
    assert _backfill()["result"] == "changed"
    _old_filter(2024)
    conn.queries.clear()
    _backfill()
    assert _asked_tables(conn) == ["comp.secd 2024"]           # the columns were read today already
    kept = list(wrds_history.raw_dir("secd", 2024).glob("*.superseded-*"))
    assert len(kept) == 2, "the old answer and its sidecar are kept aside under the run's id (review NIT of #382)"
    conn.queries.clear()
    _backfill()
    assert conn.queries == []                                  # asked with today's filter: current again


def test_the_dry_run_prints_the_queries_and_expected_rows_and_asks_nothing(fake, capsys, monkeypatch):
    from revenuechaser.rcdata.build import __main__ as cli
    conn, _ = fake
    assert _backfill()["result"] == "changed"
    monkeypatch.setattr(wrds_history, "START_YEAR", 2008)        # so 2008-2023 are missing
    _old_filter(2024)
    wrds_history.partition_path("sec_divid", 2025).unlink()
    for raw in wrds_history.raw_dir("sec_divid", 2025).glob("*"):
        raw.unlink()
    conn.queries.clear()
    assert cli.main(["backfill", "wrds/prices", "--to", "2026-10-27", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert conn.queries == []
    assert "comp.secd 2024: asked with an older query (exchange filter or columns)" in out
    assert "comp.sec_divid 2025: missing" in out
    assert "wrds/prices dry run: 51 queries" in out   # the columns, 16 missing years of 3 tables, the two partitions
    assert "through 2009-12-31: 6 queries" in out                 # 2008 and 2009, three tables each
    assert "exchg 17 (NYSE Arca) 7,500,000 and 21 (BATS BZX) 1,700,000" in out
    assert "expected rows" in out


def test_a_trfd_day_after_a_day_without_trfd_is_read_without_trfd():
    """trfd on one side only is no ratio of two factors: the day is read as price (plus its distribution)."""
    got = _div_con([("2025-06-02", 100.0, 1.0, None, None, None, None),
                    ("2025-06-03", 101.0, 1.0, 1.5, None, None, None)])
    assert got[1][0] == pytest.approx(101.0 / 100.0 - 1) and got[1][1] == "price_only"


# ── Step 10: a day is listed by the exchange it had that day (comp.sec_idhist), not by today's code ───────────
# homesrv, 3 Nov 2026 (read-only): secd.exchg is the security's current code (0 of 18,024 securities carry two), so a
# name that moved to OTC lost all its listed years. avo, 3 Nov ~09:50 Amsterdam: "Evet kurali uygula".

def _listed(secd, idhist):
    """``wrds_history.SECD_LISTED`` over ``secd`` ``(gvkey, day, current exchg)`` and EXCHG history ``idhist``
    ``(gvkey, exchg, efffrom, effthru)``: {(gvkey, day): listed}."""
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, exchg INTEGER)")
    con.executemany("INSERT INTO stg_wrds_secd VALUES (?, '01', ?, ?)", secd)
    con.execute("CREATE TABLE stg_wrds_exchg (gvkey TEXT, iid TEXT, exchg INTEGER, efffrom DATE, effthru DATE)")
    con.executemany("INSERT INTO stg_wrds_exchg VALUES (?, '01', ?, ?, ?)", idhist)
    con.execute("ALTER TABLE stg_wrds_secd ADD COLUMN div DOUBLE; ALTER TABLE stg_wrds_secd ADD COLUMN divd DOUBLE; "
                "ALTER TABLE stg_wrds_secd ADD COLUMN divsp DOUBLE")
    con.execute("CREATE TABLE stg_wrds_divid (gvkey TEXT, iid TEXT, datadate DATE, div DOUBLE, divd DOUBLE, "
                "divsp DOUBLE)")
    return {(g, str(d)): bool(x) for g, d, x in con.execute(
        f"SELECT gvkey, datadate, listed FROM ({wrds_history.SECD_LISTED})").fetchall()}


SECD_CASES = [
    # A: on NYSE (11) to 2019-12-31, OTC (19) since; today's code 19
    ("A", "1990-06-01", 19), ("A", "2019-12-31", 19), ("A", "2020-01-01", 19), ("A", "2020-06-01", 19),
    # B: OTC to 2014-12-31, Nasdaq (14) since; today's code 14
    ("B", "1995-06-01", 14), ("B", "2014-12-31", 14), ("B", "2015-01-01", 14),
    # C: no exchange history; today's code 14
    ("C", "1990-06-01", 14), ("C", "2020-06-01", 14),
    # D: on NYSE 2000-2005 in the history, nothing after; today's code 11
    ("D", "2010-06-01", 11),
    # E: Nasdaq to 2009-12-31, NYSE from 2010-01-04 with no end; today's code 19 (secd and sec_idhist disagree)
    ("E", "2010-01-04", 19), ("E", "2012-06-01", 19),
    # G: OTC to 2004-12-31, a gap, NYSE from 2005-03-01; today's code 14
    ("G", "2005-01-10", 14),
]
IDHIST_CASES = [("A", 11, "1998-01-02", "2019-12-31"), ("A", 19, "2020-01-01", None),
                ("B", 19, "1998-01-02", "2014-12-31"), ("B", 14, "2015-01-01", None),
                ("D", 11, "2000-01-03", "2005-12-30"),
                ("E", 14, "1998-01-02", "2009-12-31"), ("E", 11, "2010-01-04", None),
                ("G", 19, "1998-01-02", "2004-12-31"), ("G", 11, "2005-03-01", None)]


def test_a_day_is_listed_by_its_own_exchange_and_before_1998_by_the_first_known_one():
    got = _listed(SECD_CASES, IDHIST_CASES)
    assert got == {
        ("A", "1990-06-01"): True,      # before sec_idhist starts: its first known exchange, NYSE
        ("A", "2019-12-31"): True,      # the last day of its NYSE period
        ("A", "2020-01-01"): False,     # the first day on OTC
        ("A", "2020-06-01"): False,
        ("B", "1995-06-01"): False,     # first known exchange OTC
        ("B", "2014-12-31"): False,
        ("B", "2015-01-01"): True,      # the first day on Nasdaq
        ("C", "1990-06-01"): True, ("C", "2020-06-01"): True,     # no history: today's code
        ("D", "2010-06-01"): True,      # after its history ends: today's code
        ("E", "2010-01-04"): True,      # the first day of its NYSE period, not the day after
        ("E", "2012-06-01"): True,      # an open-ended period holds every day after it starts
        ("G", "2005-01-10"): False,     # a gap between two periods: the previous period's exchange (OTC), not today's
    }


def test_the_rule_against_todays_code_on_the_fixture():
    """The measurement asked for (fixture only, not real data): today's-code filter versus the dated rule."""
    got = _listed(SECD_CASES, IDHIST_CASES)
    today = {(g, d): x in wrds_history.COMPUSTAT_EXCHG for g, d, x in SECD_CASES}
    added = sorted(k for k in got if got[k] and not today[k])
    dropped = sorted(k for k in got if today[k] and not got[k])
    assert added == [("A", "1990-06-01"), ("A", "2019-12-31"),                     # 2 securities, 4 rows gained
                     ("E", "2010-01-04"), ("E", "2012-06-01")]
    assert dropped == [("B", "1995-06-01"), ("B", "2014-12-31"), ("G", "2005-01-10")]   # 2 securities, 3 rows lost


def test_a_move_to_nyse_texas_keeps_the_bars_after_the_move():
    """Review of the prices day, 24 Nov 2026: DDS moved from NYSE (11) to 24 (NYSE Texas) on 5 Oct 2026 and had no
    served bar since; nine more Texas names the same. A day on 24 is listed; OTC (19) still is not."""
    got = _listed([("T", "2026-10-02", 24), ("T", "2026-10-05", 24), ("T", "2026-11-19", 24),
                   ("O", "2026-11-19", 19)],
                  [("T", 11, "1998-04-01", "2026-10-04"), ("T", 24, "2026-10-05", None), ("O", 19, "1998-04-01", None)])
    assert got == {("T", "2026-10-02"): True, ("T", "2026-10-05"): True, ("T", "2026-11-19"): True,
                   ("O", "2026-11-19"): False}


def test_the_secd_pull_reaches_securities_listed_once_whatever_their_code_today():
    sql = wrds_history.year_sql("secd", 2025)
    assert "exchg IN (11, 12, 14, 17, 21) OR (gvkey, iid) IN (SELECT gvkey, iid FROM comp.sec_idhist" in sql
    assert "item = 'EXCHG'" in sql and "itemvalue IN ('11', '12', '14', '17', '21')" in sql


def test_a_security_on_otc_today_keeps_the_bars_of_its_listed_days(monkeypatch):
    from revenuechaser.rcdata.build.prices import stage
    from revenuechaser.rcdata.build.spine import wrds as spine_wrds
    from .test_prices_wrds import _secd
    from revenuechaser.rcdata import serving as rc_serving

    from .prices_fixture import SPINE, write_spine
    data = _data()
    data["comp.secd"] += [_secd("055555", "01", d, "WENT", 3.0, exchg=19, cusip="55555X109")
                          for d in ("2024-03-01", "2024-03-04", "2024-03-05")]
    # The store keeps today's universe (``prices.universe``), so the name needs a spine row to have any bar at all;
    # the rule under test is which of its days count as listed.
    rc_serving.live_path("spine").unlink()                 # the autouse fixture wrote the plain spine
    write_spine(SPINE + [{"ticker": "WENT", "cik": "4000009", "name": "WENT TO OTC INC", "exchange": "Nasdaq",
                          "tier": "A", "security_type": "common", "gvkey": "055555", "iid": "01",
                          "composite_figi": None, "cusip": "55555X109"}])
    stage.write_rows([{"gvkey": "055555", "iid": "01", "item": "EXCHG", "itemvalue": "11", "efffrom": date(1998, 1, 2),
                       "effthru": date(2024, 3, 4), "source_as_of": date(2026, 10, 27), "fetched_at": 1.0,
                       "run_id": "s"},
                      {"gvkey": "055555", "iid": "01", "item": "EXCHG", "itemvalue": "19", "efffrom": date(2024, 3, 5),
                       "effthru": None, "source_as_of": date(2026, 10, 27), "fetched_at": 1.0, "run_id": "s"}],
                     spine_wrds.IDHIST + spine_wrds.PROVENANCE,
                     spine_wrds.parquet_dir("wrds/sec_idhist") / "snapshot=2026-10-27" / "sec_idhist.parquet")
    # A newer delta of the spine's sec_idhist ends the NYSE period a day earlier: the newest row of a period wins.
    stage.write_rows([{"gvkey": "055555", "iid": "01", "item": "EXCHG", "itemvalue": "11", "efffrom": date(1998, 1, 2),
                       "effthru": date(2024, 3, 3), "source_as_of": date(2026, 10, 28), "fetched_at": 2.0,
                       "run_id": "d"}], spine_wrds.IDHIST + spine_wrds.PROVENANCE,
                     spine_wrds.parquet_dir("wrds/sec_idhist") / "delta=2026-10-28" / "sec_idhist.parquet")
    _serve(monkeypatch, data)
    got = [str(r["session_date"]) for r in _q("SELECT session_date FROM price_bar_daily "
                                              "WHERE security_id = '055555:01' ORDER BY 1")]
    # on NYSE to 3 Mar (the delta's end), OTC from 5 Mar; 4 Mar, a gap, keeps the previous period's NYSE
    assert got == ["2024-03-01", "2024-03-04"]


def test_a_stock_dividend_alpaca_knows_and_compustats_ajexdi_step_the_same_day_apply_once(monkeypatch, http_mock):
    """Review SHOULD 3 of #382: an ajexdi step is written as a split, an Alpaca stock dividend that day as a
    stock_dividend; as two kinds both were applied, the day's shares adjusted twice."""
    data = _data()
    # Compustat's step on the 22nd: a 2-for-1, written on the rows from the 22nd on, so the series steps once.
    # Raising the 21st's ajexdi alone stepped against the June rows as well and AJEXDI_SPLITS derived a second,
    # invented split on the 21st, which #268's SPLIT_SAME_DAYS tolerance now reads as this same event.
    for r in data["comp.secd"]:
        if r["gvkey"] == "001690" and r["datadate"] >= "2026-10-22":
            r["ajexdi"] = 0.5
    http_mock.routes.insert(0, ("/v1/corporate-actions", {"corporate_actions": {
        "cash_dividends": [{"id": "cd-1", "symbol": "AAPL", "rate": 0.26, "special": False, "foreign": False,
                            "process_date": "2026-10-24", "ex_date": "2026-10-23", "currency": "USD"}],
        "stock_dividends": [{"id": "sd-1", "symbol": "AAPL", "rate": 1.0, "process_date": "2026-10-22",
                             "ex_date": "2026-10-22"}]}, "next_page_token": None}, 200, {}))
    _serve(monkeypatch, data)
    applied = _q("SELECT source_id, action FROM corporate_action WHERE security_id = ? AND ex_date = '2026-10-22' "
                 "AND applied", [AAPL])
    assert len(applied) == 1, applied


def _listed_returns(secd, divid):
    """COMP_RETURN and COMP_RETURN_BASIS over ``SECD_LISTED`` (the build's ``_secd_listed``): ``secd`` rows
    ``(day, prccd, trfd)`` of one security and answer, ``divid`` its comp.sec_divid rows ``(day, dividend)``."""
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, prccd DOUBLE, ajexdi DOUBLE, "
                "trfd DOUBLE, div DOUBLE, divd DOUBLE, divsp DOUBLE, exchg INTEGER, run_id TEXT)")
    con.executemany("INSERT INTO stg_wrds_secd VALUES ('001690', '01', ?, ?, 1.0, ?, NULL, NULL, NULL, 14, 'r')", secd)
    con.execute("CREATE TABLE stg_wrds_exchg (gvkey TEXT, iid TEXT, exchg INTEGER, efffrom DATE, effthru DATE)")
    con.execute("CREATE TABLE stg_wrds_divid (gvkey TEXT, iid TEXT, datadate DATE, div DOUBLE, divd DOUBLE, "
                "divsp DOUBLE)")
    con.executemany("INSERT INTO stg_wrds_divid VALUES ('001690', '01', ?, ?, ?, NULL)",
                    [(day, amount, amount) for day, amount in divid])
    return con.execute(f"SELECT {wrds_history.COMP_RETURN}, {wrds_history.COMP_RETURN_BASIS} "
                       f"FROM ({wrds_history.SECD_LISTED}) WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate) "
                       "ORDER BY datadate").fetchall()


def test_a_dividend_only_sec_divid_holds_flags_its_day_and_is_in_its_return():
    """Review SHOULD 4 of #382: the flag and the return read the secd row's dividend only; sec_divid's, its fallback,
    left a dividend day without trfd counted as price_only. The first row, with no return, has no basis either."""
    got = _listed_returns([("2025-06-02", 100.0, None), ("2025-06-03", 99.0, None)], [("2025-06-03", 0.5)])
    assert got[0] == (None, None)
    assert got[1][0] == pytest.approx((99.0 + 0.5) / 100.0 - 1) and got[1][1] == "price_dividend"


def test_a_sec_split_on_the_previous_session_is_its_own_split_not_the_ajexdi_step():
    """Review of #382 (a surviving mutant): the dedupe window is (previous session, the day]; a comp.sec_split of the
    previous session is that day's own split, so the next day's ajexdi step is still one."""
    con = _secd_con([("2025-01-02", 100.0, 2.0, "r"), ("2025-01-03", 51.0, 1.0, "r")])
    con.execute("INSERT INTO stg_wrds_split VALUES ('001690', '01', '2025-01-02', 2.0)")
    got = con.execute(f"SELECT ex_date FROM ({wrds_history.AJEXDI_SPLITS})").fetchall()
    assert got == [(date(2025, 1, 3),)]


@pytest.mark.parametrize("comp_day, crsp_only", [("2025-06-07", False), ("2025-06-08", True)])
def test_a_crsp_split_within_split_same_days_of_compustats_is_the_same_split(monkeypatch, comp_day, crsp_only):
    """Review of #382 (a surviving mutant, SPLIT_SAME_DAYS 3 -> 0): Compustat dates the split 3 days after CRSP's
    step, and the day rule pairs them, so CRSP's row raises no issue at all; 4 days is outside that rule and CRSP's
    row becomes a candidate, so an issue names it. Which issue is the ratio rule's answer -- at the same ratio it is
    ``split_crsp_restated``, still one split (#661) -- and this test only asks whether the day rule paired them."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.prices import serving as prices_serving
    data = _split_unknown_to_compustat(_data())
    data["comp.sec_split"] = [{"gvkey": "001690", "iid": "01", "datadate": comp_day, "split": 2.0}]
    _serve(monkeypatch, data)
    kinds = {i["key"] for i in ops.open_issues(prices_serving.NAME, limit=500)[1]
             if i["kind"] in ("split_only_crsp", "split_applied_crsp", "split_crsp_restated")}
    assert (f"{AAPL}:{JUNE[2]}" in kinds) is crsp_only


# ── avo's decisions on docs/compustat_primary_switch.md, 3 Nov 2026 ~11:20 Amsterdam ─────────────────────────────
# "1 evet, 2 evet, 3-Alpaca test eşikleri: bunu acikla nerede kullaniyoruz? 4 CRSP ver"

def test_decision_1_compustat_is_asked_daily():
    """With Alpaca no longer served, the newest served session is Compustat's: wrds/prices runs daily (its refresh of
    the last two years, six queries a day)."""
    assert wrds_history.DATASET.cadence == "daily"


def test_decision_2_the_served_bars_status_follows_compustat():
    from revenuechaser.rcdata import read
    assert read.DATASET_OF_TABLE["price_bar_daily"] == wrds_history.NAME


def test_a_secd_partition_in_the_old_format_without_its_raw_file_is_asked_again(fake):
    """Coordinator B's dry run on homesrv's scratch copy (3 Nov 2026 12:26 Amsterdam): the 2010-2026 secd partitions
    copied from live carry neither the new exchanges nor the seven dividend columns, and no raw file beside them, so
    the backfill took them as present (``_stale`` read only the raw sidecar). The partition's own columns now say it."""
    import duckdb as _duckdb

    from revenuechaser.rcdata.build import base
    conn, _ = fake
    assert _backfill()["result"] == "changed"
    part = wrds_history.partition_path("secd", 2025)
    old = [c for c, _ in wrds_history.SECD + wrds_history.PROVENANCE if c not in wrds_history.SECD_ADDED]
    con = _duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT {', '.join(old)} FROM read_parquet({base.sql_path(part)})")
    base.write_parquet(con, "SELECT * FROM t", part)                    # the old format, in place
    con.close()
    for raw in wrds_history.raw_dir("secd", 2025).glob("*"):
        raw.unlink()                                                    # and no raw answer beside it
    conn.queries.clear()
    _backfill()
    assert _asked_tables(conn) == ["comp.secd 2025"]


def test_the_daily_refresh_asks_no_crsp_year_that_cannot_change():
    """Delta review SHOULD 1 of #382: CRSP is annual (CRSP_LAST_YEAR); its years are final until the next release, so
    the daily refresh asks only Compustat's last two years: the columns plus four queries, not six. A CRSP year whose
    partition is missing is still asked (a new release)."""
    for y in (2024, 2025):
        wrds_history.partition_path("dsf", y).parent.mkdir(parents=True, exist_ok=True)
        wrds_history.partition_path("dsf", y).write_bytes(b"")
    plan = wrds_history.WrdsPrices._plan(date(2026, 11, 3), None, refresh=True)
    assert plan == [("secd", 2026), ("sec_divid", 2026), ("secd", 2025), ("sec_divid", 2025)]
    wrds_history.partition_path("dsf", 2025).unlink()
    assert ("dsf", 2025) in wrds_history.WrdsPrices._plan(date(2026, 11, 3), None, refresh=True)


def test_the_daily_refresh_asks_last_year_only_when_its_partition_is_old_or_in_january():
    """#1413 P-B: two whole years asked every day was a 31.5-minute median pull. Last year's partition is asked again
    once it is ``OLDER_YEAR_REFRESH_DAYS`` old (monthly), when it is missing, and every day of January, while the
    last December sessions still land in it. The current year is asked every day."""
    import os
    as_of = date(2026, 11, 3)

    def touch(table: str, year: int, days_old: int, ref: date = as_of) -> None:
        path = wrds_history.partition_path(table, year)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        when = datetime.combine(ref - timedelta(days=days_old), datetime.min.time()).timestamp()
        os.utime(path, (when, when))
    for table in ("secd", "sec_divid"):
        touch(table, 2025, 3)
        touch(table, 2026, 0)
    for y in (2024, 2025):
        touch("dsf", y, 3)
    assert wrds_history.WrdsPrices._plan(as_of, None, refresh=True) == [("secd", 2026), ("sec_divid", 2026)]
    touch("secd", 2025, wrds_history.OLDER_YEAR_REFRESH_DAYS)
    assert wrds_history.WrdsPrices._plan(as_of, None, refresh=True) == [
        ("secd", 2026), ("sec_divid", 2026), ("secd", 2025)]
    january = date(2027, 1, 5)
    for table in ("secd", "sec_divid"):
        touch(table, 2026, 1, ref=january)                   # fresh, and still asked: December's last sessions
        touch(table, 2027, 0, ref=january)
    assert ("secd", 2026) in wrds_history.WrdsPrices._plan(january, None, refresh=True)


def test_a_crsp_only_securitys_split_alpaca_also_knows_applies_once(monkeypatch, http_mock):
    """Delta review SHOULD 2 of #382 (a surviving mutant): BRK-B is CRSP's alone here, so CRSP's own 2-for-1 of
    4 Jun 2025 is its split, but Alpaca knows the same split; one of them is applied, never both."""
    from .prices_fixture import BarsAnswer, bar
    from .test_prices_wrds import OCT, _crsp_rows
    monkeypatch.setattr("revenuechaser.rcdata.build.prices.tester.select", lambda names, as_of: (names, "every name"))
    data = _data()
    data["crsp.dsf_v2"] += [{**r, "permno": "88888", "hdrcusip": "88888888", "cusip": "88888888", "ticker": "BRK-B"}
                            for r in _crsp_rows()]                       # dlycumfacpr 2.0 -> 1.0 on 4 Jun
    http_mock.routes.insert(0, ("/v2/stocks/bars", BarsAnswer({"raw": {"BRK.B": [bar(d, 480.0) for d in OCT]},
                                                               "all": {"BRK.B": [bar(d, 480.0) for d in OCT]}}),
                                200, {}))
    http_mock.routes.insert(0, ("/v1/corporate-actions", {"corporate_actions": {"forward_splits": [
        {"id": "fs-brk", "symbol": "BRK.B", "old_rate": 1, "new_rate": 2, "process_date": JUNE[2],
         "ex_date": JUNE[2]}]}, "next_page_token": None}, 200, {}))
    _serve(monkeypatch, data)
    applied = _q("SELECT source_id FROM corporate_action WHERE security_id = '072726:02' AND action = 'split' "
                 "AND applied")
    assert [a["source_id"] for a in applied] == ["fs-brk"]
