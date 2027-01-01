"""#3015: on the eve of a third Friday the range and the prices read SPXW, which settles at the close. The rows are invented:
on every strike SPX (settled at the open) holds most of the open interest at half of SPXW's volatility."""
from __future__ import annotations

import math
from datetime import date

import pytest

from revenuechaser.module_spx_gamma import chain_day
from revenuechaser.module_spx_gamma.chains import delta25_skew, normalize_option_chain
from revenuechaser.module_spx_gamma.dealer_book import bs_greeks
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot
from revenuechaser.module_spx_gamma.structures import build_structures
from revenuechaser.rcdata.build.options import ibkr_spx_chain

EVE, FRIDAY = date(2026, 12, 17), date(2026, 12, 18)
SPOT, WEIGHTED, PM = 6800.0, 0.12, 0.20


def _rows(pm: float | None) -> list[dict]:
    return [{"session_date": EVE, "expiry": FRIDAY, "strike": SPOT + 25 * i, "dte": 1, "dte_days": 1, "spot": SPOT,
             "call_oi": 2500 + 100 * i, "put_oi": 2500 - 100 * i, "call_volume": 1, "put_volume": 1, "call_iv": WEIGHTED, "put_iv": WEIGHTED,
             "call_pm_iv": pm, "put_pm_iv": pm, "call_gamma_oi": 1e9, "put_gamma_oi": -1e9, "call_gex": 1.0,
             "put_gex": -1.0, "call_delta": 5e4, "put_delta": -5e4, "call_charm": 1.0, "put_charm": 1.0,
             "call_vanna": 1.0, "put_vanna": 1.0} for i in range(-20, 21)]


def _snapshot(pm: float | None) -> dict:
    raw = chain_day.raw(EVE, _rows(pm))
    raw["_meta"] = {"effective_date": EVE.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(EVE)}
    return normalize_snapshot(raw, EVE.isoformat())


@pytest.mark.parametrize("pm, iv", [(PM, PM), (None, WEIGHTED)])    # None: a row typed before options 9
def test_the_one_day_volatility_is_spxws_own(pm, iv):
    raw = chain_day.raw(EVE, _rows(pm))
    assert raw["vol_term_structure"]["data"][0]["volatility"] == pytest.approx(iv)
    assert raw["interpolated_iv"]["data"][0]["volatility"] == pytest.approx(iv * math.sqrt(252 / 365))


def test_a_strike_without_spxw_does_not_give_the_range_its_volatility():
    rows = _rows(PM)
    for r in rows:
        if r["strike"] == SPOT:
            r["call_pm_iv"] = r["put_pm_iv"] = None
    assert chain_day.raw(EVE, rows)["vol_term_structure"]["data"][0]["volatility"] == pytest.approx(PM)


def test_a_far_spxw_strike_does_not_replace_the_volatility_at_the_money():
    rows = _rows(None)
    rows[0]["call_pm_iv"] = 0.4                  # 500 points below spot, the only SPXW listed
    assert chain_day.raw(EVE, rows)["vol_term_structure"]["data"][0]["volatility"] == pytest.approx(WEIGHTED)


def test_the_skew_on_a_shared_expiry_is_the_one_of_spxw_alone():
    """The strike at 25 delta moves with the volatility: the mean delta of both classes picks it too near the spot."""
    def chain(shared: bool) -> list[dict]:
        rows = _rows(PM)
        for r in rows:
            smile = 0.0001 * (SPOT - r["strike"])
            years = 1 / 365
            for side, right in (("call", "C"), ("put", "P")):
                own = PM + smile
                iv = WEIGHTED + smile if shared else own
                r[f"{side}_iv"], r[f"{side}_pm_iv"] = iv, own
                forward = SPOT * math.exp(ibkr_spx_chain.R * years)
                r[f"{side}_delta"] = bs_greeks(forward, r["strike"], years, iv, right)["delta"] * r[f"{side}_oi"] * 100
        return rows
    shared, alone = (delta25_skew(normalize_option_chain(chain_day.raw(EVE, chain(s))["option_chain"]))
                     for s in (True, False))
    assert (shared["put_strike"], shared["call_strike"]) == (alone["put_strike"], alone["call_strike"])
    assert shared["skew"] == pytest.approx(alone["skew"]) and shared["skew"] > 0


def _without(oi, iv) -> dict:
    rows = _rows(PM)
    rows[16]["put_oi"], rows[16]["put_iv"] = oi, iv         # the put 100 points below spot
    raw = chain_day.raw(EVE, rows)
    raw["_meta"] = {"effective_date": EVE.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(EVE)}
    return normalize_snapshot(raw, EVE.isoformat())


@pytest.mark.parametrize("oi, iv", [(None, None), (0, None), (300, None)])
def test_a_strike_spxw_prices_is_a_leg_without_open_interest_and_not_in_the_dealer_book(oi, iv):
    """#3402: such a strike was missing, and every structure with a leg on it had no price."""
    snap, strike = _without(oi, iv), SPOT - 100
    leg = next(r for r in snap["target_chain_rows"] if r["strike"] == strike and r["type"] == "P")
    assert leg["iv"] == PM and leg["mid"] > 0 and leg["open_interest"] in (None, 0)
    whole = _snapshot(PM)["dealer_book"]
    assert snap["dealer_book"]["contracts"] == whole["contracts"] - 1
    spread = build_structures({"consolidation": (strike, SPOT + 100), "downside": (SPOT - 400, SPOT - 300), "upside": (None, None)},
                              snap["target_chain_rows"], "2026-12-18")["structures"][0]
    assert spread["name"] == "Iron condor" and not spread["missing"] and spread["net"] is not None


def test_a_contract_whose_own_delta_cannot_be_solved_is_no_25_delta_strike():
    """#3402: a volatility of 500 % or more has no delta of ours; the mean of SPX's and SPXW's stood in for it."""
    rows = _rows(PM)
    rows[3]["put_pm_iv"] = 5.0
    data = {d["option_symbol"]: d["delta"] for d in chain_day.raw(EVE, rows)["option_chain"]["data"]}
    put = ibkr_spx_chain.occ_symbol("SPXW", "20261218", "P", rows[3]["strike"])
    assert data.pop(put) is None and None not in data.values()


def test_the_delta_of_a_half_days_contract_counts_the_hours_to_its_expirys_close():
    """#3402: 24 December closed at 13:00, so the 28th's 16:00 close is 4 days and 3 hours away."""
    half, monday = date(2026, 12, 24), date(2026, 12, 28)
    rows = [{**r, "session_date": half, "expiry": monday, "dte_days": 4} for r in _rows(PM)]
    data = {d["option_symbol"]: d["delta"] for d in chain_day.raw(half, rows)["option_chain"]["data"]}
    years, strike = 4.125 / 365, SPOT + 100
    own = bs_greeks(SPOT * math.exp(ibkr_spx_chain.R * years), strike, years, PM, "C")["delta"]
    assert data[ibkr_spx_chain.occ_symbol("SPXW", "20261228", "C", strike)] == pytest.approx(own, rel=1e-9)


def test_the_structures_are_priced_on_spxw_and_the_book_keeps_the_weighted_volatility():
    now, before = _snapshot(PM), _snapshot(None)
    assert {r["iv"] for r in now["target_chain_rows"]} == {PM}
    atm = [next(r["mid"] for r in s["target_chain_rows"] if r["strike"] == SPOT and r["type"] == "C")
           for s in (now, before)]
    assert atm[0] / atm[1] == pytest.approx(PM / WEIGHTED, rel=0.02)
    assert now["dealer_book"] == before["dealer_book"] and now["dealer_book"] is not None
    assert now["levels"]["gamma_flip_all"] is not None
    assert now["levels"]["gamma_flip_all"] == before["levels"]["gamma_flip_all"], "the zero-gamma level is the whole book's"
