"""The frozen UW tables derived from the typed ThetaData chain (#2017/#2019; every number invented)."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core import gex
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import chain_derived as cd
from revenuechaser.rcdata.build.options import names, tables
from revenuechaser.rcdata.build.options import thetadata_option_chain as oc

D = date(2026, 12, 9)
EXP1 = date(2027, 1, 15)
EXP2 = date(2027, 2, 19)
PROV = {"source": "thetadata", "source_as_of": D, "fetched_at": 12.5, "run_id": "run-1", "observed": True}
CUTOFF = "2026-12-09T16:00:00-05:00"


def _row(**kw) -> dict:
    base_row = {
        "session_date": D, "ticker": "AAA", "contract": "AAA270115C00100000",
        "expiry": EXP1, "right": "C", "strike": 100.0, "spot": 100.0,
        "bid": 2.4, "ask": 2.6, "mid": 2.5, "quote_cutoff": CUTOFF,
        "day_high": 3.0, "day_low": 2.0, "day_close": 2.5, "day_volume": 10, "day_trades": 3,
        "open_interest": 100, "iv": 0.30, "delta": 0.40, "gamma": 0.02,
        **PROV,
    }
    base_row.update(kw)
    return base_row


def _contract(right: str, strike: float, expiry: date = EXP1, **kw) -> dict:
    cp = "C" if right == "C" else "P"
    contract = f"AAA{expiry.strftime('%y%m%d')}{cp}{int(round(strike * 1000)):08d}"
    return _row(contract=contract, expiry=expiry, right=right, strike=float(strike), **kw)


def _zero(rows: list[dict], spot: float = 100.0) -> float:
    """The re-priced zero-gamma level of ``rows`` by hand: ``(strike, years, iv, signed OI)`` (#2445)."""
    book = [(r["strike"], (r["expiry"] - r["session_date"]).days / 365.0, r["iv"],
             r["open_interest"] * (1 if r["right"] == "C" else -1)) for r in rows]
    return gex.zero_gamma(book, spot)[0]


def test_strike_rows_parity_exposure_and_absent_columns():
    spot = 100.0
    rows = [
        _contract("C", 100, spot=spot, gamma=0.04, open_interest=120, day_volume=10, day_close=2.5),
        _contract("P", 100, spot=spot, gamma=0.03, open_interest=80, day_volume=4, day_close=1.0),
        _contract("C", 100, expiry=EXP2, spot=spot, gamma=0.02, open_interest=50, day_volume=6, day_close=3.0),
    ]
    out = cd.strike_rows(rows, tables.SET_LIST)
    assert len(out) == 1
    r = out[0]
    call = 0.04 * 120 * spot * spot + 0.02 * 50 * spot * spot
    put = -0.03 * 80 * spot * spot
    assert (r["session_date"], r["ticker"], r["set_name"], r["strike"], r["price"]) == (
        D, "AAA", "list", 100.0, spot)
    assert r["call_gamma_oi"] == pytest.approx(call) and r["put_gamma_oi"] == pytest.approx(put)
    assert r["call_gex"] is None and r["put_gex"] is None      # UW's own convention, not gamma x OI x spot^2
    assert r["snapshot_time"] == CUTOFF
    assert {k: r[k] for k in PROV} == PROV
    assert set(r) <= set(tables.OPTION_STRIKE.columns)
    absent = (set(tables.SPOT_FIELDS) - {"call_gamma_oi", "put_gamma_oi"}) | (
        set(tables.EXPOSURE_FIELDS) - {"call_gex", "put_gex"})
    assert not (set(r) & absent)
    assert cd.strike_rows([{**rows[0], "spot": None}], tables.SET_LIST) == []


def test_strike_rows_skip_a_contract_without_gamma_or_open_interest():
    rows = [
        _contract("C", 100, gamma=None, open_interest=100),
        _contract("P", 100, gamma=0.04, open_interest=None),
        _contract("C", 105, gamma=0.01, open_interest=10, spot=100.0),
    ]
    out = cd.strike_rows(rows, tables.SET_EARNINGS)
    assert [r["strike"] for r in out] == [105.0], "a missing gamma or OI is skipped, never counted as 0"
    assert out[0]["call_gamma_oi"] == pytest.approx(0.01 * 10 * 100.0 * 100.0)
    assert out[0]["put_gamma_oi"] == 0


def test_expiry_rows_sums_exposure_flow_volatility_and_implied_move():
    spot = 101.0
    rows = [
        _contract("C", 100, spot=spot, gamma=0.04, open_interest=120, mid=2.5, iv=0.25,
                  day_volume=10, day_close=2.5, day_trades=3),
        _contract("P", 100, spot=spot, gamma=0.03, open_interest=80, mid=2.0, iv=0.35,
                  day_volume=4, day_close=1.2, day_trades=2),
        _contract("C", 105, spot=spot, gamma=0.02, open_interest=50, mid=1.5, iv=0.40,
                  day_volume=6, day_close=1.5, day_trades=5),
        _contract("C", 100, expiry=EXP2, spot=spot, gamma=0.02, open_interest=50, mid=3.0, iv=0.30,
                  day_volume=2, day_close=3.0, day_trades=1),
        _contract("P", 100, expiry=EXP2, spot=spot, gamma=0.01, open_interest=40, mid=2.5, iv=0.32,
                  day_volume=1, day_close=2.5, day_trades=1),
    ]
    out = cd.expiry_rows(rows, tables.SET_LIST)
    assert [r["expiry"] for r in out] == [EXP1, EXP2]
    first = out[0]
    assert first["days_to_expiry"] == (EXP1 - D).days
    assert (first["chains"], first["open_interest"], first["volume"]) == (3, 250, 20)
    assert first["call_gex"] is None and first["put_gex"] is None
    assert first["call_premium"] == pytest.approx((10 * 2.5 + 6 * 1.5) * 100)
    assert first["put_premium"] == pytest.approx(4 * 1.2 * 100)
    assert (first["call_volume"], first["put_volume"]) == (16, 4)
    assert (first["call_trades"], first["put_trades"]) == (8, 2)
    assert first["volatility"] == pytest.approx(0.30)
    assert first["implied_move"] == pytest.approx(4.5)
    assert first["implied_move_perc"] == pytest.approx(4.5 / spot)
    second = out[1]
    assert second["days_to_expiry"] == (EXP2 - D).days
    assert (second["chains"], second["open_interest"], second["volume"]) == (2, 90, 3)
    assert second["call_gex"] is None and second["put_gex"] is None
    assert (second["call_premium"], second["put_premium"]) == pytest.approx((600.0, 250.0))
    assert second["volatility"] == pytest.approx(0.31)
    assert second["implied_move"] == pytest.approx(5.5)
    assert second["implied_move_perc"] == pytest.approx(5.5 / spot)
    for r in out:
        assert r["set_name"] == "list" and r["ticker"] == "AAA"
        assert {k: r[k] for k in PROV} == PROV
        assert set(r) <= set(tables.OPTION_EXPIRY.columns)
    absent = (set(tables.FLOW_EXPIRY_DOUBLES) - {"call_premium", "put_premium"}) | (
        set(tables.FLOW_EXPIRY_COUNTS) - {"call_trades", "put_trades", "call_volume", "put_volume"})
    assert not (set(first) & absent)


def test_expiry_rows_leave_open_interest_and_implied_move_none_without_values():
    rows = [
        _contract("C", 100, open_interest=None, mid=2.0, iv=0.30),
        _contract("P", 100, open_interest=None, mid=None, iv=None),
    ]
    (r,) = cd.expiry_rows(rows, tables.SET_EARNINGS)
    assert r["open_interest"] is None
    assert r["implied_move"] is None and r["implied_move_perc"] is None


def test_daily_row_takes_chain_profile_levels_flow_and_close():
    rows = [
        _contract("C", 95, expiry=EXP1, gamma=0.01, open_interest=10, day_volume=5, day_close=1.0),
        _contract("P", 95, expiry=EXP1, gamma=0.05, open_interest=100, day_volume=8, day_close=0.5),
        _contract("C", 105, expiry=EXP2, gamma=0.05, open_interest=120, day_volume=6, day_close=2.0),
        _contract("P", 105, expiry=EXP2, gamma=0.01, open_interest=10, day_volume=2, day_close=0.2),
    ]
    r = cd.daily_row(rows)
    assert r is not None
    assert (r["session_date"], r["ticker"], r["expiries"], r["contracts"]) == (D, "AAA", 2, 4)
    assert (r["call_wall"], r["put_wall"]) == (105.0, 95.0)
    assert r["gamma_flip"] == pytest.approx(_zero(rows)) and 95.0 < r["gamma_flip"] < 105.0
    assert (r["call_volume"], r["put_volume"]) == (11, 10)
    assert (r["call_open_interest"], r["put_open_interest"]) == (130, 110)
    assert r["call_premium"] == pytest.approx((5 * 1.0 + 6 * 2.0) * 100)
    assert r["put_premium"] == pytest.approx((8 * 0.5 + 2 * 0.2) * 100)
    assert r["close"] == 100.0
    assert {k: r[k] for k in PROV} == PROV
    assert set(r) <= set(tables.OPTION_DAILY.columns)
    assert "gamma_magnet" not in r and "bullish_premium" not in r
    assert cd.daily_row([]) is None


def test_eod_rows_project_one_contract_per_row_and_premium():
    rows = [
        _contract("C", 100, day_volume=10, day_close=2.5, bid=2.4, ask=2.6, day_high=3.0, day_low=2.0,
                  iv=0.25, delta=0.4, gamma=0.04, open_interest=120, day_trades=3),
        _contract("P", 100, day_volume=5, day_close=None, ask=1.1, iv=0.33, delta=-0.45,
                  gamma=0.05, open_interest=None, day_trades=1),
    ]
    rows[1].pop("bid")
    out = cd.eod_rows(rows)
    assert len(out) == 2
    call, put = out
    assert (call["session_date"], call["ticker"], call["option_symbol"], call["option_type"]) == (
        D, "AAA", rows[0]["contract"], "call")
    assert (call["expiry"], call["strike"], call["days_to_expiry"]) == (EXP1, 100.0, (EXP1 - D).days)
    assert (call["nbbo_bid"], call["nbbo_ask"], call["last_price"]) == (2.4, 2.6, 2.5)
    assert (call["high_price"], call["low_price"]) == (3.0, 2.0)
    assert call["total_premium"] == pytest.approx(10 * 2.5 * 100)
    assert (call["implied_volatility"], call["delta"], call["gamma"]) == (0.25, 0.4, 0.04)
    assert (call["open_interest"], call["volume"]) == (120, 10)
    assert put["option_type"] == "put" and put["nbbo_bid"] is None
    assert put["last_price"] is None and put["total_premium"] == 0
    assert put["open_interest"] is None
    for r in out:
        assert {k: r[k] for k in PROV} == PROV
        assert set(r) <= set(tables.OPTION_EOD.columns)
        assert "theta" not in r and "avg_price" not in r and "cross_volume" not in r and "charm" not in r
    assert cd.eod_rows([]) == []


def test_er_row_sums_the_earnings_chain_without_prints():
    rows = [
        _contract("C", 95, expiry=EXP1, gamma=0.01, open_interest=10, day_volume=5, day_close=1.0),
        _contract("P", 95, expiry=EXP1, gamma=0.05, open_interest=100, day_volume=8, day_close=0.5),
        _contract("C", 105, expiry=EXP2, gamma=0.05, open_interest=120, day_volume=6, day_close=2.0),
        _contract("P", 105, expiry=EXP2, gamma=0.01, open_interest=10, day_volume=2, day_close=0.2),
    ]
    report_date, report_session = date(2026, 12, 11), "post-market"
    r = cd.er_row(rows, report_date, report_session)
    assert r is not None
    assert (r["session_date"], r["ticker"], r["report_date"], r["report_session"]) == (
        D, "AAA", report_date, report_session)
    assert (r["option_volume"], r["total_open_interest"]) == (21, 240)
    assert r["dollar_option_volume"] == pytest.approx((5 * 1.0 + 8 * 0.5 + 6 * 2.0 + 2 * 0.2) * 100)
    assert (r["strikes"], r["expiries"]) == (2, 2)
    assert (r["call_wall"], r["put_wall"]) == (105.0, 95.0)
    assert r["gamma_flip"] == pytest.approx(_zero(rows)) and 95.0 < r["gamma_flip"] < 105.0
    assert (r["call_volume"], r["put_volume"]) == (11, 10)
    assert (r["call_open_interest"], r["put_open_interest"]) == (130, 110)
    assert (r["call_premium"], r["put_premium"]) == pytest.approx((1700.0, 440.0))
    assert "prints" not in r
    assert {k: r[k] for k in PROV} == PROV
    assert set(r) <= set(tables.ER_OPTIONS.columns)
    assert cd.er_row([], report_date, report_session) is None


def test_coming_reports_reads_the_next_two_sessions_including_confirmed(monkeypatch):
    first, second = date(2026, 12, 10), date(2026, 12, 11)
    seen = {}

    def events(cik=None, start=None, end=None):
        seen["bounds"] = (start, end)
        return [
            {"ticker": "aaa", "report_date": second, "report_time": "pre-market", "confirmed": False},
            {"ticker": "AAA", "report_date": first, "report_time": "post-market", "confirmed": False},
            {"ticker": "bbb", "report_date": second, "report_time": "pre-market", "confirmed": True},
            {"ticker": "ccc", "report_date": date(2026, 12, 14), "report_time": "pre-market", "confirmed": False},
            {"ticker": "DDD", "report_date": first, "report_time": None, "confirmed": False},
            {"ticker": " eee ", "report_date": first, "report_time": "post-market", "confirmed": True},
            {"ticker": "", "report_date": first, "report_time": "pre-market", "confirmed": False},
        ]

    monkeypatch.setattr(read, "earnings_events", events)
    assert names.coming_reports(D) == {
        "AAA": (first, "afterhours"),
        "BBB": (second, "premarket"),
        "DDD": (first, None),
        "EEE": (first, "afterhours"),
    }
    assert seen["bounds"] == (first, second)


def _write_chain(session: date, root: str, rows: list[dict]) -> None:
    base.upsert_partition(rows, oc.THETADATA_OPTION_CHAIN.schema, list(oc.THETADATA_OPTION_CHAIN.key),
                          oc.parquet_path(session, root))


def _read_table(table: str, session: date = D) -> list[dict]:
    t = tables.TABLES[table]
    part = tables.partition_path(oc.SOURCE, table, session)
    assert part.exists(), table
    cols = ", ".join(f'"{c}"' for c in t.columns)
    con = duckdb.connect()
    try:
        cur = con.execute(f"SELECT {cols} FROM read_parquet({base.sql_path(part)}) ORDER BY 1, 2")
        rows = [dict(zip(t.columns, row)) for row in cur.fetchall()]
    finally:
        con.close()
    return rows


def test_derive_session_writes_list_and_earnings_sets_once_with_typed_columns():
    aaa = [
        _contract("C", 100, spot=101.0, gamma=0.04, open_interest=120, day_volume=10, day_close=2.5),
        _contract("P", 100, spot=101.0, gamma=0.03, open_interest=80, day_volume=4, day_close=1.2),
    ]
    eee = [
        _contract("C", 100, spot=100.5, gamma=0.05, open_interest=60, day_volume=6, day_close=2.0),
        _contract("P", 100, spot=100.5, gamma=0.02, open_interest=40, day_volume=2, day_close=1.0),
    ]
    eee = [{**r, "ticker": "EEE", "contract": r["contract"].replace("AAA", "EEE", 1)} for r in eee]
    bbb = [{**_contract("C", 100), "ticker": "BBB", "contract": "BBB270115C00100000"}]
    _write_chain(D, "AAA", aaa)
    _write_chain(D, "EEE", eee)
    _write_chain(D, "BBB", bbb)

    paths = cd.derive_session(D, {"list": {"AAA"}},
                              {"EEE": (date(2026, 12, 11), "post-market"), "MISSING": (date(2026, 12, 10), None)})
    assert len(paths) == 5 and {p.parent.parent.name for p in paths} == {
        "option_strike", "option_expiry", "option_daily", "option_eod", "er_options"}

    strike = _read_table("option_strike")
    assert {(r["ticker"], r["set_name"]) for r in strike} == {("AAA", "list"), ("EEE", "earnings")}
    for r in strike:
        assert {k: r[k] for k in PROV} == PROV
        assert r["call_gamma_oi"] > 0 and r["put_gamma_oi"] < 0
        assert r["call_delta_oi"] is None and r["call_delta"] is None
        assert isinstance(r["session_date"], date) and isinstance(r["strike"], float)
        assert isinstance(r["source_as_of"], date) and isinstance(r["fetched_at"], float)
        assert isinstance(r["observed"], bool) and isinstance(r["run_id"], str)

    expiry = _read_table("option_expiry")
    assert {(r["ticker"], r["set_name"]) for r in expiry} == {("AAA", "list"), ("EEE", "earnings")}
    for r in expiry:
        assert {k: r[k] for k in PROV} == PROV
        assert r["call_premium_ask_side"] is None and r["call_otm_premium"] is None
        assert isinstance(r["expiry"], date) and isinstance(r["days_to_expiry"], int)
        assert isinstance(r["volume"], int)

    daily = _read_table("option_daily")
    assert [r["ticker"] for r in daily] == ["AAA"], "only the list set writes option_daily"
    assert daily[0]["gamma_magnet"] is None and daily[0]["close"] == 101.0
    assert daily[0]["contracts"] == 2 and daily[0]["expiries"] == 1
    assert {k: daily[0][k] for k in PROV} == PROV

    eod = _read_table("option_eod")
    assert {r["ticker"] for r in eod} == {"AAA", "EEE"}, "a chain-only name is not derived; BBB is absent"
    assert len(eod) == 4 and {r["option_type"] for r in eod} == {"call", "put"}
    for r in eod:
        assert {k: r[k] for k in PROV} == PROV
        assert r["theta"] is None and r["oi_change"] is None
        assert isinstance(r["option_symbol"], str) and isinstance(r["total_premium"], float)

    er = _read_table("er_options")
    assert len(er) == 1 and er[0]["ticker"] == "EEE"
    assert er[0]["report_date"] == date(2026, 12, 11) and er[0]["report_session"] == "post-market"
    assert er[0]["prints"] is None and er[0]["option_volume"] == 8 and er[0]["total_open_interest"] == 100
    assert {k: er[0][k] for k in PROV} == PROV
    assert cd.derive_session(D, {"list": set()}, {}) == []


def test_derive_session_writes_no_earnings_partition_without_a_report_ticker():
    session = date(2026, 12, 8)
    expiry = date(2027, 1, 15)
    rows = [_contract("C", 100, session_date=session, expiry=expiry, source_as_of=session)]
    _write_chain(session, "AAA", rows)
    paths = cd.derive_session(session, {"list": {"AAA"}}, {})
    assert {p.parent.parent.name for p in paths} == {
        "option_strike", "option_expiry", "option_daily", "option_eod"}
    assert not tables.partition_path(oc.SOURCE, "er_options", session).exists()


def test_a_stale_quote_is_not_the_sessions_price():
    spot = 100.0
    rows = [
        _contract("C", 100, spot=spot, mid=2.0, bid=1.9, ask=2.1, quote_stale=True),
        _contract("P", 100, spot=spot, mid=1.0, bid=0.9, ask=1.1, quote_stale=True),
        _contract("C", 105, spot=spot, mid=0.6, bid=0.5, ask=0.7, quote_stale=False),
        _contract("P", 105, spot=spot, mid=5.4, bid=5.3, ask=5.5, quote_stale=False),
    ]
    (exp,) = cd.expiry_rows(rows, tables.SET_LIST)
    assert exp["implied_move"] == pytest.approx(6.0)       # the 105 pair; the stale 100 pair is skipped
    eod = {r["option_symbol"]: r for r in cd.eod_rows(rows)}
    assert [(r["nbbo_bid"], r["nbbo_ask"]) for r in eod.values() if r["strike"] == 100] == [(None, None)] * 2
    assert {(r["nbbo_bid"], r["nbbo_ask"]) for r in eod.values() if r["strike"] == 105} == {(0.5, 0.7), (5.3, 5.5)}


def test_the_flip_is_the_repriced_zero_gamma_and_never_the_far_crossing():
    far = [_contract("C", 50, gamma=0.02, open_interest=3000), _contract("P", 95, gamma=0.05, open_interest=2000),
           _contract("P", 105, gamma=0.05, open_interest=100)]
    assert gex.chain_profile([{k: r[k] for k in ("strike", "gamma", "open_interest")} | {"option_type": cd._side(r)}
                              for r in far], 100.0)["flip"] < 90.0, "the cumulative walk crosses far from spot"
    assert cd.daily_row(far)["gamma_flip"] is None, "short gamma across the sweep: no flip, not the far crossing"
    no_iv = [_contract("C", 105, gamma=0.05, open_interest=120, iv=None),
             _contract("P", 95, gamma=0.05, open_interest=100, iv=None)]
    assert cd.daily_row(no_iv)["gamma_flip"] is None, "no IV: the cumulative crossing is not stored"
    rows = [_contract("C", 105, gamma=0.05, open_interest=120), _contract("P", 95, gamma=0.05, open_interest=100)]
    today = _contract("P", 99, expiry=D, gamma=0.5, open_interest=10_000)
    with_today = cd.daily_row(rows + [today])
    assert with_today["gamma_flip"] == pytest.approx(_zero(rows)), "a contract expiring on the session is left out"
    assert with_today["put_wall"] == 99.0, "it still counts for the walls"
