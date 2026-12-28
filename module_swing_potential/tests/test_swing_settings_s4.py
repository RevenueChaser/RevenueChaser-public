"""Swing thresholds as editable board settings (#384 SW-S4).

The defaults stay ``module_swing_potential/config.py``'s and are read at call time; only a value a user saved
lives in ``board_settings``, and Reset deletes it. The defaults-vs-golden pin and its golden file are gone (#2248
xs3-30-I3): nothing read the golden after the test was removed.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import board_settings as bs
from revenuechaser.module_swing_potential import config, freeze

B = "module_swing_potential"


def _settings():
    from revenuechaser.module_swing_potential import settings
    return settings


# The keys the SPEC registers, in the order the Settings card shows them.
_KEYS = ("MIN_PRICE", "MIN_DOLLAR_VOLUME", "RS_MIN", "VOL_CONFIRM", "BREAKOUT_HIGH_PCT",
         "MOVE_MIN", "ADR_MIN", "W_PROX", "W_CONS", "STOP_ATR", "TARGET_R",
         "OPERATING_ONLY")                                  # PR 2: the type filter


# ── the SPEC ────────────────────────────────────────────────────────────────
def test_the_spec_registers_exactly_the_editable_thresholds(rawstore_tmp_db):
    assert B in bs.boards()
    rows = {r["key"]: r for r in bs.describe(B)}
    assert set(rows) == set(_KEYS)
    assert bs.defaults(B) == {k: getattr(config, k) for k in _KEYS}   # a default is config's, not a copy
    assert rows["MIN_PRICE"]["lo"] == config.MIN_PRICE_LO
    assert rows["MIN_PRICE"]["hi"] == config.MIN_PRICE_HI
    assert rows["TARGET_R"]["label"]
    for key, r in rows.items():
        if key == "OPERATING_ONLY":                 # PR 2: the type filter is a closed 0/1 choice
            assert r["choices"] == [0, 1] and r["lo"] is None and r["hi"] is None
            continue
        assert r["choices"] is None and r["lo"] is not None and r["hi"] is not None


def test_a_default_is_read_from_config_at_call_time(rawstore_tmp_db, monkeypatch):
    assert bs.get(B, "RS_MIN") == config.RS_MIN
    monkeypatch.setattr(config, "RS_MIN", 82)
    assert bs.get(B, "RS_MIN") == 82                       # not copied at import or on first read
    assert bs.values(B)["overridden"] == []


# ── effective(): the one resolver ───────────────────────────────────────────
def test_effective_at_defaults_is_the_config(rawstore_tmp_db):
    e = _settings().effective()
    assert (e.min_price, e.min_dollar_volume) == (config.MIN_PRICE, config.MIN_DOLLAR_VOLUME)
    assert (e.rs_min, e.vol_confirm, e.breakout_high_pct) == (
        config.RS_MIN, config.VOL_CONFIRM, config.BREAKOUT_HIGH_PCT)
    assert (e.move_min, e.adr_min) == (config.MOVE_MIN, config.ADR_MIN)
    assert (e.w_prox, e.w_cons) == (config.W_PROX, config.W_CONS)
    assert (e.stop_atr, e.target_r) == (config.STOP_ATR, config.TARGET_R)
    assert e.custom is False and e.overridden == ()


def test_a_store_error_falls_back_to_the_defaults(rawstore_tmp_db, monkeypatch):
    def broken(board):
        raise RuntimeError("store locked")
    monkeypatch.setattr(bs, "values", broken)
    e = _settings().effective()
    assert (e.min_price, e.rs_min, e.stop_atr) == (config.MIN_PRICE, config.RS_MIN, config.STOP_ATR)
    assert e.custom is False and e.overridden == ()
    assert freeze.effective_config()["RS_MIN"] == config.RS_MIN      # the freeze reads defaults, never raises


# ── bounds and cross-rules ──────────────────────────────────────────────────
@pytest.mark.parametrize("change,needle", [
    ({"MIN_PRICE": 0.4}, "MIN_PRICE must be between 0.5 and 100"),
    ({"MIN_PRICE": 101}, "MIN_PRICE must be between 0.5 and 100"),
    ({"MIN_DOLLAR_VOLUME": -1}, "MIN_DOLLAR_VOLUME must be between 0 and 50000000"),
    ({"MIN_DOLLAR_VOLUME": 50_000_001}, "MIN_DOLLAR_VOLUME must be between 0 and 50000000"),
    ({"RS_MIN": 101}, "RS_MIN must be between 0 and 100"),
    ({"VOL_CONFIRM": 0.4}, "VOL_CONFIRM must be between 0.5 and 10"),
    ({"BREAKOUT_HIGH_PCT": 1.01}, "BREAKOUT_HIGH_PCT must be between 0.5 and 1"),
    ({"MOVE_MIN": 3.5}, "MOVE_MIN must be between 0 and 3"),
    ({"ADR_MIN": 0.3}, "ADR_MIN must be between 0 and 0.25"),
    ({"W_PROX": 1.1}, "W_PROX must be between 0 and 1"),
    ({"W_CONS": -0.1}, "W_CONS must be between 0 and 1"),
    ({"STOP_ATR": 0.4}, "STOP_ATR must be between 0.5 and 10"),
    ({"TARGET_R": 25}, "TARGET_R must be between 0.5 and 20"),
    ({"RS_MIN": "abc"}, "RS_MIN must be a number"),
    ({"NOPE": 1}, "unknown setting 'NOPE'"),
])
def test_validate_every_bound_names_its_rule(rawstore_tmp_db, change, needle):
    msgs = bs.validate(B, change)
    assert any(needle in m for m in msgs), msgs


def test_cross_rule_the_weights_leave_momentum_the_largest_tilt(rawstore_tmp_db):
    msgs = bs.validate(B, {"W_PROX": 0.8, "W_CONS": 0.4})
    assert any("W_PROX + W_CONS must not exceed 1" in m for m in msgs), msgs
    assert bs.validate(B, {"W_PROX": 0.5, "W_CONS": 0.5}) == []
    assert bs.validate(B, {"W_PROX": 0.0, "W_CONS": 0.0}) == []
    # TARGET_R < STOP_ATR is allowed: a sub-1R target is a choice, not an error
    assert bs.validate(B, {"STOP_ATR": 4.0, "TARGET_R": 1.0}) == []


# ── the model version ───────────────────────────────────────────────────────
def test_model_version_is_unchanged_at_defaults(rawstore_tmp_db):
    """The literal from before this slice: an unconfigured board versions exactly what it did (the version, 8
    since #2381 and #2401, moved with the model; the settings slice still moves nothing)."""
    assert freeze.model_version() == "8+a1203056"


def test_the_model_version_still_hashes_the_non_editable_thresholds(rawstore_tmp_db, monkeypatch):
    before = freeze.model_version()
    monkeypatch.setattr(config, "ABOVE_52W_LOW", 1.4)
    assert freeze.effective_config()["ABOVE_52W_LOW"] == 1.4
    assert freeze.model_version() != before
