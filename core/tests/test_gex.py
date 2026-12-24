"""Tests for core/gex — the chain-based exposure profile and its three levels (lane A of #1431)."""
import random

import pytest

from revenuechaser.core import gex
from revenuechaser.core.gex import FLIP_RANGE, FLIP_STEPS, bs_gamma, chain_profile, strike_exposure, zero_gamma

SPOT = 100.0


def _row(strike, option_type, gamma, oi, expiry="2026-12-18"):
    return {"strike": strike, "option_type": option_type, "gamma": gamma,
            "open_interest": oi, "expiry": expiry}


def _chain():
    """Two expiries at 105, one strike a side elsewhere, plus three rows that must be skipped."""
    return [
        _row(105, "call", 0.02, 300),                       # 60,000
        _row(105, "call", 0.01, 100, "2027-01-15"),          # 10,000
        _row(110, "call", 0.03, 100),                        # 30,000
        _row(95, "put", 0.04, 200),                          # -80,000
        _row(90, "put", 0.01, 100),                          # -10,000
        _row(100, "call", None, 500),                        # no gamma
        _row(100, "put", 0.05, None),                        # no open interest
        _row(100, "future", 0.05, 500),                      # not an option side
    ]


class TestStrikeExposure:
    def test_uw_formula_and_signs(self):
        rows = strike_exposure([_row(105, "call", 0.02, 300), _row(95, "put", 0.04, 200)], SPOT)
        assert rows[0] == {"strike": 95.0, "call": 0.0, "put": -0.04 * 200 * SPOT ** 2,
                           "net": -0.04 * 200 * SPOT ** 2}
        assert rows[1]["call"] == 0.02 * 300 * SPOT ** 2

    def test_sums_expiries_and_skips_unusable_rows(self):
        rows = strike_exposure(_chain(), SPOT)
        assert [r["strike"] for r in rows] == [90.0, 95.0, 105.0, 110.0]
        assert rows[2]["call"] == 70_000.0

    def test_no_spot_and_no_rows(self):
        assert strike_exposure(_chain(), None) == []
        assert strike_exposure([], SPOT) == []


class TestChainProfile:
    def test_levels(self):
        prof = chain_profile(_chain(), SPOT)
        assert prof["call_wall"] == 105.0            # 70,000 beats 110's 30,000
        assert prof["put_wall"] == 95.0              # -80,000 beats 90's -10,000
        # cumulative net: -10,000 / -90,000 / -20,000 / +10,000 -> the one crossing sits in 105..110
        assert round(prof["flip"], 2) == 108.33

    def test_level_with_no_strike_on_its_side_stays_none(self):
        prof = chain_profile([_row(105, "call", 0.02, 300)], SPOT)
        assert prof["call_wall"] == 105.0
        assert prof["put_wall"] is None
        assert prof["flip"] is None

    def test_empty_without_usable_rows(self):
        assert chain_profile(_chain(), None) == {}
        assert chain_profile([_row(100, "call", None, 500)], SPOT) == {}


class TestRepricedFlip:
    """#2445 (avo "A"): with ``iv`` and ``years`` the flip is the re-priced zero-gamma level, as UW's sits."""

    def _r(self, strike, side, oi, iv=0.3, years=0.1):
        return {**_row(strike, side, 0.02, oi), "iv": iv, "years": years}

    def test_zero_between_put_and_call_books(self):
        prof = chain_profile([self._r(105, "call", 300), self._r(95, "put", 200)], SPOT)
        assert prof["flip_method"] == "repriced"
        assert prof["flip"] == zero_gamma([(105.0, 0.1, 0.3, 300.0), (95.0, 0.1, 0.3, -200.0)], SPOT)[0]
        assert 95.0 < prof["flip"] < 105.0

    def test_short_gamma_everywhere_has_no_flip_not_the_far_crossing(self):
        prof = chain_profile([self._r(60, "put", 900), self._r(95, "put", 200)], SPOT)
        assert prof["flip_method"] == "repriced" and prof["flip"] is None

    def test_rows_without_iv_keep_the_cumulative_crossing(self):
        prof = chain_profile(_chain(), SPOT)
        assert prof["flip_method"] == "cumulative" and round(prof["flip"], 2) == 108.33

    def test_bad_rows_stay_out_of_the_book(self):
        good = [self._r(105, "call", 300), self._r(95, "put", 200)]
        bad = [self._r(100, "put", 900, iv=0), self._r(100, "put", 900, iv=None), self._r(100, "put", None),
               self._r(100, "put", 900, years=None), {**self._r(0, "put", 900), "strike": 0}]
        assert chain_profile(good + bad, SPOT)["flip"] == chain_profile(good, SPOT)["flip"]

    def test_the_nearest_zero_wins(self):
        zeros = zero_gamma([(92.0, 0.1, 0.2, -300.0), (99.0, 0.1, 0.2, 500.0), (108.0, 0.1, 0.2, -400.0)], SPOT)
        assert len(zeros) == 2 and abs(zeros[0] - SPOT) < abs(zeros[1] - SPOT)
        assert 100.0 < zeros[0] < 108.0 and 92.0 < zeros[1] < 99.0

    def test_gamma_that_underflows_everywhere_has_no_zero(self):
        assert zero_gamma([(20.0, 0.002, 0.3, 100.0), (400.0, 0.002, 0.3, -100.0)], SPOT) == []

    def test_the_whole_book_is_priced_at_once_and_gives_the_sum_of_each_contracts_gamma(self, monkeypatch):
        """20,000 contracts at 81 spots were 1.6 million Python calls, a good part of the SPX Gamma day's rebuild. The
        profile stays ``bs_gamma`` summed contract by contract."""
        rng, cases = random.Random(2445), []
        grid = [SPOT * (1 - FLIP_RANGE + 2 * FLIP_RANGE * i / FLIP_STEPS) for i in range(FLIP_STEPS + 1)]
        for _ in range(20):
            book = [(rng.uniform(60, 140), rng.choice((0.0007, 0.02, 0.1, 1.5)), rng.uniform(0.05, 0.9), rng.uniform(-900, 900))
                    for _ in range(60)]
            prof = [(s, sum(w * bs_gamma(s, k, t, iv) for k, t, iv, w in book) * s * s) for s in grid]
            zeros = [s0 + (s1 - s0) * -g0 / (g1 - g0) for (s0, g0), (s1, g1) in zip(prof, prof[1:]) if (g0 < 0) != (g1 < 0)]
            cases.append((book, sorted(zeros, key=lambda x: abs(x - SPOT))))
        assert any(zeros for _, zeros in cases)
        monkeypatch.setattr(gex, "bs_gamma", lambda *a: pytest.fail("one Python call per contract and spot"))
        for book, zeros in cases:
            assert zero_gamma(book, SPOT) == pytest.approx(zeros, rel=1e-9)
