"""#3015: on the eve of a third Friday the range and the prices read SPXW, which settles at the close. The rows are invented:
on every strike SPX (settled at the open) holds most of the open interest at half of SPXW's volatility."""
from __future__ import annotations

import math
from datetime import date

import pytest

from revenuechaser.module_spx_gamma import chain_day
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot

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


def test_the_structures_are_priced_on_spxw_and_the_book_keeps_the_weighted_volatility():
    now, before = _snapshot(PM), _snapshot(None)
    assert {r["iv"] for r in now["target_chain_rows"]} == {PM}
    atm = [next(r["mid"] for r in s["target_chain_rows"] if r["strike"] == SPOT and r["type"] == "C")
           for s in (now, before)]
    assert atm[0] / atm[1] == pytest.approx(PM / WEIGHTED, rel=0.02)
    assert now["dealer_book"] == before["dealer_book"] and now["dealer_book"] is not None
    assert now["levels"]["gamma_flip_all"] is not None
    assert now["levels"]["gamma_flip_all"] == before["levels"]["gamma_flip_all"], "the zero-gamma level is the whole book's"
