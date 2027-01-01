"""``ibkr/spx_chain`` (A5/M35): the evening SPX and SPXW chain within +-10 % of the delayed spot, with IBKR's model
greeks, and the per-expiry, per-strike exposure rows the SPX Gamma board will read. The gateway is the fake socket
of ``ibkr_fixture``; no real socket is opened."""
from __future__ import annotations

import csv
import gzip
import json
import math
from datetime import date, datetime, timezone

import duckdb
import pytest
from revenuechaser.core import calendar
from revenuechaser.core.providers import ibkr_tws as ibkr
from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.options import ibkr_far_contracts as far
from revenuechaser.rcdata.build.options import ibkr_spx_chain as spx
from revenuechaser.rcdata.build.options import tables

from .ibkr_fixture import FakeGateway
from .options_fixture import SESSION

# SESSION is Monday 26 Oct 2026; New York is UTC-4 until 1 Nov 2026.
EVENING = datetime(2026, 10, 26, 21, 0, tzinfo=timezone.utc)          # 17:00 New York: the chain's evening
BEFORE = datetime(2026, 10, 26, 20, 10, tzinfo=timezone.utc)          # 16:10 New York: not yet
LATE = datetime(2026, 10, 26, 22, 30, tzinfo=timezone.utc)            # 18:30 New York: the chain's evening is over
SPOT = 6000.0
E0, E1 = "20261026", "20261027"           # the session's own SPXW expiry and the next one
THIRD_FRIDAY = "20261120"                 # SPX (AM) and SPXW (PM) share it
FAR_EXPIRY = "20280121"


def at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(calendar, "_now", lambda: when)


@pytest.fixture(autouse=True)
def evening(monkeypatch):
    at(monkeypatch, EVENING)


@pytest.fixture
def gateway(monkeypatch):
    gw = FakeGateway(last_bar=SESSION)
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    gw.delayed_only = {"SPX"}
    gw.stock_ticks = {"SPX": {"last": SPOT, "close": 5950.0}, "SPY": {"last": 598.2}}
    gw.sec_def = [
        {"exchange": "SMART", "trading_class": "SPX", "expirations": [THIRD_FRIDAY, "20251219"],
         "strikes": [5000.0, 6000.0, 7000.0]},
        {"exchange": "CBOE", "trading_class": "SPXW", "expirations": [E1, E0, THIRD_FRIDAY],
         "strikes": [5000.0, 6000.0, 7000.0]},
    ]
    return gw


def chain(gw: FakeGateway, strikes=(5000.0, 5500.0, 5950.0, 6000.0, 6050.0, 6500.0, 7000.0)) -> dict[int, tuple]:
    """Lists a call and a put at ``strikes`` on each expiry and class, and quotes every one; ``{conId: (class,
    expiry, strike, right)}``."""
    out, n = {}, 1000
    for tc, exps in (("SPXW", (E0, E1, THIRD_FRIDAY)), ("SPX", (THIRD_FRIDAY,))):
        for e in exps:
            rows = []
            for k in strikes:
                for r in ("C", "P"):
                    n += 1
                    rows.append((n, k, r))
                    out[n] = (tc, e, k, r)
                    gw.option_ticks[n] = {"bid": 1.0, "ask": 1.2, "last": 1.1, "close": 1.05, "volume": 10,
                                          "oi": 100, "iv": 0.2, "delta": 0.5 if r == "C" else -0.5,
                                          "gamma": 0.001, "vega": 1.0, "theta": -0.5, "price": 1.1}
            gw.chain[(tc, e)] = rows
    return out


def run(params=None):
    return base.run_request({"dataset": spx.NAME, "params": params or {}}, sleep=lambda s: None)


def parquet_rows(table: str) -> list[dict]:
    part = tables.partition_path(spx.SOURCE, table, SESSION)
    con = duckdb.connect()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet('{part}')")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()


# ── the client ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_client_reads_the_option_parameters_of_an_index(gateway):
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=spx.CLIENT_ID) as c:
        got = c.option_params(3, "SPX", "IND", 416904)
    assert [(p["trading_class"], p["exchange"]) for p in got] == [("SPX", "SMART"), ("SPXW", "CBOE")]
    assert got[1]["expirations"] == [E0, E1, THIRD_FRIDAY], "sorted, nearest first"
    assert got[0]["strikes"] == [5000.0, 6000.0, 7000.0]
    asked = next(f for f in gateway.sent if f[0] == "78")
    assert asked[1:] == ["3", "SPX", "", "IND", "416904"]


def test_the_client_lists_every_contract_of_one_expiry_and_class(gateway):
    gateway.chain[("SPXW", E1)] = [(11, 6000.0, "C"), (12, 6000.0, "P")]
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=spx.CLIENT_ID) as c:
        got = c.option_contracts(4, "SPX", E1, "SPXW")
        none = c.option_contracts(5, "SPX", "20991231", "SPXW")
    assert [(o.con_id, o.strike, o.right, o.expiry, o.trading_class) for o in got] == [
        (11, 6000.0, "C", E1, "SPXW"), (12, 6000.0, "P", E1, "SPXW")]
    assert none == [], "an expiry with no contract answers 200: an empty list, not an error"


def test_the_client_reads_the_model_greeks_and_maps_ibkrs_no_value(gateway):
    gateway.option_ticks = {11: {"bid": 1.0, "ask": 1.2, "oi": 7, "iv": 0.25, "delta": 0.4, "gamma": 0.002,
                                 "vega": 3.0, "theta": -1.0, "price": 1.1},
                            12: {"bid": 2.0, "ask": 2.2, "gamma": 0.001, "iv": -1, "delta": -2}}
    calls = [ibkr.OptionContract(11, "SPX", E1, 6000.0, "C", "SPXW"),
             ibkr.OptionContract(12, "SPX", E1, 6000.0, "P", "SPXW")]
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=spx.CLIENT_ID) as c:
        got = c.option_quotes(5, calls, 1.0, bid_ask=True, generic=spx.GENERIC, greeks=True)
    assert got[11]["iv"] == 0.25 and got[11]["delta"] == 0.4 and got[11]["gamma"] == 0.002
    assert got[11]["model_price"] == 1.1 and got[11]["und_price"] is None, "-1 is IBKR's no value"
    assert got[12]["iv"] is None and got[12]["delta"] is None and got[12]["gamma"] == 0.001
    assert {f[-4] for f in gateway.sent if f[0] == "1"} == {"100,101,106"}


def test_the_delayed_index_needs_market_data_type_3(gateway):
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=spx.CLIENT_ID) as c:
        live = c.stock_quote(1, ibkr.contract_for("SPX"), 1.0)
        c.market_data_type(ibkr.DELAYED)
        delayed = c.stock_quote(2, ibkr.contract_for("SPX"), 1.0)
    assert live["error"] == 354 and live["last"] is None
    assert delayed["last"] == SPOT and delayed["close"] == 5950.0, "ticks 68 and 75 are the delayed last and close"


def test_the_chain_has_a_client_id_no_other_ibkr_job_uses():
    from revenuechaser.rcdata.build.options import ibkr_earnings_straddle as straddle
    assert spx.CLIENT_ID not in (ibkr.CLIENT_ID, far.CLIENT_ID, straddle.CLIENT_ID, 74, 75, 76, 77, 92, 175)


# ── the evening ────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_evening_reads_both_classes_within_ten_percent_of_the_delayed_spot(gateway):
    ids = chain(gateway)
    row = run()
    assert row["result"] != "failed", row["note"]
    snap = spx.read_snapshot(SESSION)
    window = {c for c, (_, _, k, _) in ids.items() if abs(k / SPOT - 1) <= 0.10}
    assert set(snap) == window, "5000 and 7000 are outside +-10 % of 6000 and never asked"
    assert {f[3] for f in gateway.sent if f[0] == "1" and f[5] == "OPT"} == {str(c) for c in window}
    assert spx.done_path(SESSION).exists()
    spot = base.read_raw_json(spx.spot_path(SESSION))
    assert spot["spot"] == SPOT and spot["spy_x10"] == pytest.approx(5982.0)
    assert gateway.market_data_type == 1, "back to live data after the delayed spot"
    plan = base.read_raw_json(spx.plan_path(SESSION))
    assert plan["expiries"] == {"SPX": [THIRD_FRIDAY], "SPXW": [E0, E1, THIRD_FRIDAY]}, "no expiry before D"
    start_api = next(f for f in gateway.sent if f[0] == "71")
    assert start_api[2] == str(spx.CLIENT_ID)
    assert set(gateway.message_ids()) <= {"71", "59", "1", "2", "9", "78"}, "market data only"
    assert "SPY x 10" in row["note"] and "(done)" in row["note"]


def test_quotes_are_asked_eighty_at_a_time_nearest_expiry_first(gateway, monkeypatch):
    ids = chain(gateway, strikes=tuple(5500.0 + 5 * i for i in range(50)))
    run()
    asked = [int(f[3]) for f in gateway.sent if f[0] == "1" and f[5] == "OPT"]
    assert [ids[c][1] for c in asked] == sorted(ids[c][1] for c in asked), "nearest expiry first"
    assert spx.BATCH == 80 and spx.WAIT_S == 12.0, "M35's tempo"


def test_the_notice_10090_is_not_a_refusal(gateway):
    chain(gateway)
    gateway.option_notice = 10090
    run()
    snap = spx.read_snapshot(SESSION)
    assert snap and all(r["gamma"] == 0.001 and r["error"] == 10090 for r in snap.values())
    assert spx.done_path(SESSION).exists()


def test_nothing_is_read_outside_the_evening(gateway, monkeypatch):
    chain(gateway)
    for when in (BEFORE, LATE):
        at(monkeypatch, when)
        run()
        assert gateway.connects == 0 and not spx.snapshot_path(SESSION).exists(), when
        assert not spx.spot_path(SESSION).exists(), when


def test_no_spot_no_chain(gateway):
    chain(gateway)
    gateway.stock_ticks.pop("SPX")
    row = run()
    assert row["result"] == "failed" and "SPX" in row["note"]
    assert not spx.snapshot_path(SESSION).exists() and not spx.spot_path(SESSION).exists()


def test_a_gateway_wide_refusal_writes_nothing_and_the_evening_stays_due(gateway):
    ids = chain(gateway)
    gateway.option_refusals = {c: (10197, "No market data during competing live session") for c in ids}
    row = run()
    assert row["result"] == "skipped" and "10197" in row["note"]
    assert spx.read_snapshot(SESSION) == {} and not spx.done_path(SESSION).exists()
    gateway.option_refusals = {}
    run()
    assert spx.done_path(SESSION).exists()


def test_a_fetch_only_run_stopped_by_its_budget_goes_on_the_same_evening(gateway, monkeypatch):
    # The #1966 lesson: under --no-duckdb no check() runs, so the fetch itself keeps the evening due
    chain(gateway)
    monkeypatch.setattr(spx, "RUN_BUDGET_S", 0)
    row = run({"no_duckdb": True})
    assert not spx.done_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] == SESSION.isoformat()
    monkeypatch.setattr(spx, "RUN_BUDGET_S", 3600)
    row = run({"no_duckdb": True})
    assert spx.done_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] > SESSION.isoformat()


def test_a_resumed_run_asks_only_what_it_has_not_read(gateway):
    ids = chain(gateway)
    first = next(c for c, v in ids.items() if v[1] == E0 and v[2] == 6000.0)
    spx.session_root(SESSION).mkdir(parents=True, exist_ok=True)
    with gzip.open(spx.snapshot_path(SESSION), "wt") as f:
        f.write(json.dumps({"conId": first, "tradingClass": "SPXW", "expiry": E0, "right": ids[first][3],
                            "strike": 6000.0, "oi": 1, "gamma": 0.001}) + "\n")
    run()
    asked = [int(f[3]) for f in gateway.sent if f[0] == "1" and f[5] == "OPT"]
    assert first not in asked and len(asked) == len(spx.read_snapshot(SESSION)) - 1


def test_far_contracts_waits_while_the_chain_reads_then_goes(gateway, monkeypatch, tmp_path):
    chain(gateway)
    path = tmp_path / "contracts_all.csv"
    monkeypatch.setenv(far.CONTRACTS_ENV, str(path))
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["conId", "symbol", "expiry", "right", "strike", "tradingClass", "multiplier", "added"])
        w.writerow([77, "NVDA", FAR_EXPIRY, "C", 110, "NVDA", "100", "2026-12-03"])
    gateway.option_ticks[77] = {"volume": 5, "oi": 1}
    monkeypatch.setattr(spx, "RUN_BUDGET_S", 0)
    run({"no_duckdb": True})                                    # the chain has started and is not done
    row = base.run_request({"dataset": far.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert "77" not in {f[3] for f in gateway.sent if f[0] == "1"}, "no far quote while the chain reads"
    assert not far.snapshot_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] == SESSION.isoformat(), "the far evening stays due"
    at(monkeypatch, LATE)                                       # the chain's evening is over: far goes
    base.run_request({"dataset": far.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert set(far.read_snapshot(SESSION)) == {77}


def test_far_contracts_does_not_wait_for_a_chain_that_never_ran(gateway, monkeypatch, tmp_path):
    assert spx.holds_gateway(SESSION) is False


# ── the rows ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_contract_rows_carry_the_occ_symbol_the_spot_and_ibkrs_numbers(gateway):
    chain(gateway)
    run()
    rows = {r["contract"]: r for r in parquet_rows(spx.CHAIN_TABLE)}
    r = rows["SPXW261027C06000000"]
    assert r["trading_class"] == "SPXW" and r["expiry"] == date(2026, 10, 27) and r["spot"] == SPOT
    assert (r["bid"], r["ask"], r["mid"], r["open_interest"], r["gamma"]) == (1.0, 1.2, pytest.approx(1.1), 100, 0.001)
    assert "SPX261120P05950000" in rows and "SPXW261120P05950000" in rows, "both classes on a third Friday"


def test_the_strike_rows_use_uws_two_conventions_and_sum_the_classes(gateway):
    chain(gateway)
    run()
    rows = {(r["expiry"], r["strike"]): r for r in parquet_rows(spx.STRIKE_TABLE)}
    one = rows[(date(2026, 10, 27), 6000.0)]
    assert one["call_gamma_oi"] == pytest.approx(0.001 * 100 * SPOT ** 2), "gamma x OI x spot^2"
    assert one["put_gamma_oi"] == pytest.approx(-0.001 * 100 * SPOT ** 2), "puts negative"
    assert one["call_gex"] == pytest.approx(0.001 * 100 * 100) and one["put_gex"] == pytest.approx(-10.0)
    assert one["call_delta"] == pytest.approx(0.5 * 100 * 100) and one["put_delta"] == pytest.approx(-5000.0)
    assert (one["call_oi"], one["put_volume"], one["contracts"], one["with_greeks"]) == (100, 10, 2, 2)
    assert (one["dte"], one["dte_days"]) == (1, 1)
    assert one["call_iv"] == pytest.approx(0.2)
    friday = rows[(date(2026, 11, 20), 6000.0)]
    assert friday["call_oi"] == 200 and friday["contracts"] == 4, "SPX and SPXW summed on a shared strike"
    assert friday["call_gex"] == pytest.approx(2 * 10.0)
    assert (5000.0 not in {k for _, k in rows}) and (7000.0 not in {k for _, k in rows})


def test_a_shared_strike_keeps_spxws_own_iv_beside_the_weighted_one():
    """#3015: on the eve of a third Friday SPX (settled at the open) and SPXW (at the close) carry different IVs."""
    session, expiry = date(2026, 12, 17), date(2026, 12, 18)

    def contract(cls, right, strike, iv, oi):
        return {"trading_class": cls, "expiry": expiry, "right": right, "strike": strike, "iv": iv, "open_interest": oi,
                "volume": 1, "gamma": 0.001, "delta": 0.5}
    rows = {r["strike"]: r for r in spx.strike_rows(session, [
        contract("SPX", "C", 6000.0, 0.10, 800), contract("SPXW", "C", 6000.0, 0.20, 200),
        contract("SPXW", "P", 6000.0, 0.22, None), contract("SPX", "C", 6100.0, 0.11, 10)], SPOT, {})}
    assert rows[6000.0]["call_iv"] == pytest.approx(0.12) and rows[6000.0]["call_pm_iv"] == 0.20
    assert rows[6000.0]["put_pm_iv"] == 0.22, "an IV needs no open interest"
    assert rows[6100.0]["call_iv"] == pytest.approx(0.11) and rows[6100.0]["call_pm_iv"] is None, "SPX alone"


def test_a_contract_without_open_interest_adds_no_exposure(gateway):
    chain(gateway, strikes=(6000.0,))
    for t in gateway.option_ticks.values():
        t.pop("oi")
    run()
    rows = parquet_rows(spx.STRIKE_TABLE)
    assert rows and all(r["call_gex"] is None and r["put_gamma_oi"] is None and r["call_oi"] is None for r in rows)


# ── our charm and vanna ────────────────────────────────────────────────────────────────────────────────────────

def _delta(s, k, t, sig):
    d1 = (math.log(s / k) + (spx.R + 0.5 * sig * sig) * t) / (sig * math.sqrt(t))
    return 0.5 * (1 + math.erf(d1 / math.sqrt(2)))


@pytest.mark.parametrize("k,t,sig", [(6000.0, 30 / 365, 0.2), (5800.0, 7 / 365, 0.15), (6300.0, 0.5, 0.3)])
def test_charm_and_vanna_are_the_derivatives_of_delta(k, t, sig):
    charm, vanna = spx.charm_vanna(SPOT, k, t, sig, "C")
    h = 1e-5
    assert vanna == pytest.approx((_delta(SPOT, k, t, sig + h) - _delta(SPOT, k, t, sig - h)) / (2 * h), rel=1e-4)
    dt = 1e-6
    per_year = (_delta(SPOT, k, t - dt, sig) - _delta(SPOT, k, t + dt, sig)) / (2 * dt)
    assert charm == pytest.approx(per_year / 365, rel=1e-3), "the change of delta per calendar day of time passing"


def test_no_charm_or_vanna_without_time_or_volatility():
    assert spx.charm_vanna(SPOT, 6000.0, 0.0, 0.2, "C") is None
    assert spx.charm_vanna(SPOT, 6000.0, 0.1, 0.0, "P") is None


# ── the wiring ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_strike_rows_are_served_and_read_by_session_or_calendar_days(gateway):
    from revenuechaser.rcdata import read
    chain(gateway)
    row = run()
    assert row["result"] != "failed", row["note"]
    by_sessions = read.spx_chain_expiry_strike(SESSION, 0, 1)
    assert {r["expiry"] for r in by_sessions} == {date(2026, 10, 26), date(2026, 10, 27)}
    every = read.spx_chain_expiry_strike(SESSION, days=True)
    assert date(2026, 11, 20) in {r["expiry"] for r in every}
    friday = next(r for r in every if r["expiry"] == date(2026, 11, 20) and r["strike"] == 6000.0)
    assert friday["call_oi"] == 200 and friday["dte_days"] == 25
    assert read.spx_chain_expiry_strike(date(2026, 10, 23)) == [], "a session not read is no rows"
    assert "1 sessions served" in row["note"]


def test_the_dataset_is_registered_starts_by_hand_and_reads_before_far_contracts():
    ds = DATASETS[spx.NAME]
    assert ds.starts_by_hand is True and ds.kind == "options" and ds.providers == ("ibkr",)
    assert ds.tables == ("spx_chain_expiry_strike",) and ds.long_read is True
    names = list(DATASETS)
    assert names.index(spx.NAME) < names.index(far.NAME), "a pass queues the chain before the far snapshot"
    assert spx.READ_UNTIL < far.SNAP_UNTIL
