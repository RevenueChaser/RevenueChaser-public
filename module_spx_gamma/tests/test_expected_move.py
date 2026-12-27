"""Tests for expected move + IV picking + sanity gate."""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from revenuechaser.module_spx_gamma import chain_day
from revenuechaser.module_spx_gamma.expected_move import expected_move, pick_iv
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot

SPOT = 7430.93


def _chain_day(session: date, ivs: dict[date, float]) -> dict:
    """The snapshot of a chain day with one at-the-money strike per expiry."""
    rows = [{"session_date": session, "expiry": e, "strike": 7430.0, "dte_days": (e - session).days, "spot": SPOT,
             "call_oi": 100, "put_oi": 100, "call_iv": iv, "put_iv": iv, "call_gamma_oi": 1e9, "put_gamma_oi": -1e9}
            for e, iv in ivs.items()]
    raw = chain_day.raw(session, rows)
    raw["ohlc"] = {"source": "Cboe SPX", "data": [
        {"date": (session - timedelta(days=n)).isoformat(), "open": None, "high": None, "low": None, "close": SPOT + n % 7}
        for n in range(27, -1, -1) if (session - timedelta(days=n)).weekday() < 5]}
    raw["_meta"] = {"effective_date": session.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(session)}
    return normalize_snapshot(raw, session.isoformat())


def test_expected_move_formula():
    em = expected_move(7900.0, 0.076)
    assert em is not None
    assert em["points"] == pytest.approx(7900.0 * 0.076 / math.sqrt(252))
    assert em["lower"] == pytest.approx(7900.0 - em["points"])
    assert em["upper"] == pytest.approx(7900.0 + em["points"])


def test_expected_move_none_when_missing():
    assert expected_move(None, 0.076) is None
    assert expected_move(7900.0, None) is None


def test_expected_move_unit_sanity_gate():
    assert expected_move(7900.0, 0.0) is None       # non-positive
    assert expected_move(7900.0, -0.1) is None      # negative
    assert expected_move(7900.0, 0.0005) is None    # below IV_MIN (0.001)
    assert expected_move(7900.0, 3.0) is None       # above IV_MAX (2.50)
    assert expected_move(7900.0, 2.5) is not None   # boundary is valid


def test_pick_iv_prefers_1_day():
    rows = [{"days": 7, "volatility": "0.12"}, {"days": 1, "volatility": "0.076"}]
    assert pick_iv(rows) == 0.076


def test_pick_iv_none_when_empty():
    assert pick_iv([]) is None
    assert pick_iv([{"days": 1, "volatility": None}]) is None


# ── a chain day's front expiry on its own clock (#2991) ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("session, front, days", [
    (date(2026, 12, 8), date(2026, 12, 9), 1),        # Tuesday to Wednesday
    (date(2026, 12, 11), date(2026, 12, 14), 3),      # Friday to Monday
    (date(2026, 12, 24), date(2026, 12, 28), 4),      # the day before Christmas and a weekend
    (date(2026, 12, 31), date(2027, 1, 4), 4),        # the day before New Year and a weekend
])
def test_one_session_ahead_takes_the_front_expirys_whole_move(session, front, days):
    snap = _chain_day(session, {front: 0.0556})
    assert snap["expected_move"]["points"] == pytest.approx(SPOT * 0.0556 * math.sqrt(days / 365))


def test_the_range_of_24_december_is_the_straddles():
    """24 December 2026: spot 7430.93, front expiry 28 December at 5.56 %, its 7430 straddle 34.65 points."""
    points = _chain_day(date(2026, 12, 24), {date(2026, 12, 28): 0.0556})["expected_move"]["points"]
    assert points == pytest.approx(43.2, abs=0.1)
    assert points == pytest.approx(34.65 * math.sqrt(math.pi / 2), rel=0.01)


def test_a_front_expiry_two_sessions_ahead_is_spread_over_both():
    points = _chain_day(date(2026, 12, 8), {date(2026, 12, 10): 0.10})["expected_move"]["points"]
    assert points == pytest.approx(SPOT * 0.10 * math.sqrt(2 / 365) / math.sqrt(2))


def test_the_tails_read_the_expiry_five_sessions_ahead():
    """Five sessions after 24 December end on 4 January: Christmas, New Year and two weekends lie between."""
    ivs = {date(2026, 12, 28): 0.0556, date(2026, 12, 31): 0.09, date(2027, 1, 4): 0.10, date(2027, 1, 15): 0.13}
    row = _chain_day(date(2026, 12, 24), ivs)["tails"][0]
    sigma = 0.10 * math.sqrt(11 / 365)
    assert row["move_pct"] == 2.0
    assert row["implied"] == pytest.approx(math.erfc(0.02 / sigma / math.sqrt(2)))
