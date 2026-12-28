"""The watch-list columns computed from daily bars: performance, risk and the three ratings (#786).

Each test either checks a value that can be worked out by hand, or checks the rule the column promises — that a
series too short gives ``None`` rather than a number made from the wrong window.
"""
from __future__ import annotations

import math

import pytest

from revenuechaser.module_watchlists import indicators as ind
from revenuechaser.module_watchlists.indicators import Bar


def bars(closes, *, spread: float = 0.0, volume: float | None = 1_000.0):
    """A bar per close; ``spread`` puts a high and a low that far either side of it."""
    return [Bar(close=c,
                high=c * (1 + spread) if spread else c,
                low=c * (1 - spread) if spread else c,
                volume=volume) for c in closes]


def rising(n: int, start: float = 100.0, step: float = 1.0):
    return bars([start + step * i for i in range(n)], spread=0.01)


def falling(n: int, start: float = 300.0, step: float = 1.0):
    return bars([start - step * i for i in range(n)], spread=0.01)


# ── the bands ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("score, word", [
    (1.0, "strong_buy"), (0.5, "strong_buy"), (0.49, "buy"), (0.1, "buy"), (0.09, "neutral"),
    (0.0, "neutral"), (-0.09, "neutral"), (-0.1, "sell"), (-0.49, "sell"), (-0.5, "strong_sell"),
    (-1.0, "strong_sell"),
])
def test_a_score_gets_tradingviews_word(score, word):
    assert ind.label(score) == word


def test_no_score_is_no_word():
    assert ind.label(None) is None


# ── moving averages ──────────────────────────────────────────────────────────

def test_the_simple_average_is_the_mean_of_the_window():
    assert ind.sma([1, 2, 3, 4, 5], 5) == 3
    assert ind.sma([1, 2, 3, 4, 5], 2) == 4.5


def test_the_weighted_average_leans_on_the_newest_value():
    # (1*1 + 2*2 + 3*3) / 6
    assert ind.wma([1, 2, 3], 3) == pytest.approx(14 / 6)


def test_an_average_of_a_flat_series_is_that_value():
    flat = [7.0] * 60
    assert ind.sma(flat, 50) == 7
    assert ind.ema(flat, 50) == pytest.approx(7)
    assert ind.hull(flat, 9) == pytest.approx(7)


@pytest.mark.parametrize("fn, period", [(ind.sma, 200), (ind.ema, 200), (ind.wma, 200), (ind.hull, 9)])
def test_an_average_of_a_series_too_short_is_none(fn, period):
    assert fn([1.0, 2.0], period) is None


def test_the_volume_weighted_average_follows_the_heavier_sessions():
    rows = [Bar(close=10, volume=1), Bar(close=20, volume=3)]
    assert ind.vwma(rows, 2) == pytest.approx((10 * 1 + 20 * 3) / 4)


def test_the_volume_weighted_average_needs_volume_on_every_session():
    assert ind.vwma([Bar(close=10, volume=1), Bar(close=20, volume=None)], 2) is None


# ── oscillators ──────────────────────────────────────────────────────────────

def test_rsi_of_an_unbroken_rise_is_a_hundred_and_of_an_unbroken_fall_is_zero():
    assert ind.rsi([float(i) for i in range(1, 40)]) == 100
    assert ind.rsi([float(i) for i in range(40, 1, -1)]) == 0


def test_rsi_of_a_flat_series_sits_in_the_middle():
    assert ind.rsi([5.0] * 40) == 50


def test_rsi_needs_one_more_session_than_its_period():
    assert ind.rsi([1.0] * 14) is None
    assert ind.rsi([1.0] * 15) is not None


def test_momentum_is_the_change_over_its_period():
    assert ind.momentum([float(i) for i in range(20)], 10) == 10


def test_cci_of_a_flat_series_is_zero():
    assert ind.cci(bars([3.0] * 25, spread=0.01), 20) == 0


def test_cci_is_positive_on_a_rise_and_negative_on_a_fall():
    assert ind.cci(rising(40)) > 0
    assert ind.cci(falling(40)) < 0


def test_the_awesome_oscillator_is_positive_on_a_rise():
    assert ind.awesome(rising(60)) > 0
    assert ind.awesome(falling(60)) < 0


def test_stochastic_is_high_at_the_top_of_the_range_and_low_at_the_bottom():
    assert ind.stochastic(rising(40)) > 85
    assert ind.stochastic(falling(40)) < 20


def test_williams_r_runs_from_minus_hundred_to_zero():
    assert -20 < ind.williams_r(rising(40)) <= 0
    assert -100 <= ind.williams_r(falling(40)) < -80


def test_the_ultimate_oscillator_stays_inside_its_range():
    value = ind.ultimate(rising(60))
    assert 0 <= value <= 100


def test_bull_bear_power_is_positive_when_the_session_sits_above_the_average():
    bull, bear = ind.bull_bear_power(rising(40))
    assert bull > bear > 0
    bull, bear = ind.bull_bear_power(falling(40))
    assert bear < bull < 0


def test_adx_is_full_on_an_unbroken_trend_and_nothing_on_a_flat_series():
    plus, minus, strength, before = ind.adx(rising(60))
    assert plus > 0 and minus == 0 and (strength, before) == pytest.approx((100, 100))
    plus, minus, strength, before = ind.adx(falling(60))
    assert plus == 0 and minus > 0 and (strength, before) == pytest.approx((100, 100))
    assert ind.adx(bars([5.0] * 60, spread=0.01)) == (0, 0, 0, 0)
    assert ind.adx(rising(28)) is None


def test_adx_is_wilders_smoothing_of_the_directional_index():
    """Against the written-out method: means over 14 sessions first, then 13 parts old and one part new."""
    rows = bars([100 + 10 * math.sin(i / 3) + i / 5 for i in range(60)], spread=0.01)
    moves = []
    for a, b in zip(rows, rows[1:]):
        up, down = b.high - a.high, a.low - b.low
        moves.append((up if up > max(down, 0) else 0, down if down > max(up, 0) else 0,
                      max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close))))
    means = [sum(m[i] for m in moves[:14]) / 14 for i in range(3)]
    dx = [100 * abs(means[0] - means[1]) / (means[0] + means[1])]
    for move in moves[14:]:
        means = [(mean * 13 + new) / 14 for mean, new in zip(means, move)]
        dx.append(100 * abs(means[0] - means[1]) / (means[0] + means[1]))
    line = [sum(dx[:14]) / 14]
    for value in dx[14:]:
        line.append((line[-1] * 13 + value) / 14)
    assert ind.adx(rows) == pytest.approx((100 * means[0] / means[2], 100 * means[1] / means[2], line[-1], line[-2]))


def test_the_macd_histogram_is_positive_while_the_rise_is_quickening():
    assert ind.macd_histogram([100 * 1.01 ** i for i in range(80)]) > 0


def test_the_macd_histogram_uses_one_running_line_and_its_ema_signal():
    values = [100.0 + i for i in range(30)] + [129.0 - i for i in range(30)]

    def running_ema(period):
        k = 2 / (period + 1)
        value = sum(values[:period]) / period
        out = {period - 1: value}
        for i in range(period, len(values)):
            value = values[i] * k + value * (1 - k)
            out[i] = value
        return out

    fast, slow = running_ema(12), running_ema(26)
    line = [fast[i] - slow[i] for i in range(25, len(values))]
    signal = sum(line[:9]) / 9
    for value in line[9:]:
        signal = value * 2 / 10 + signal * 8 / 10
    expected = line[-1] - signal
    assert ind.macd_histogram(values) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize("fn", [ind.cci, ind.awesome, ind.stochastic, ind.williams_r, ind.ultimate,
                                ind.bull_bear_power, ind.adx])
def test_an_oscillator_without_highs_and_lows_is_none(fn):
    assert fn([Bar(close=float(i)) for i in range(60)]) is None


# ── the ratings ──────────────────────────────────────────────────────────────

def test_the_moving_averages_vote_buy_on_a_long_rise():
    votes = ind.ma_votes(rising(400))
    assert len(votes) == 15
    assert -1 not in votes
    # Hull MA has no lag on a straight line, so it sits on the price and abstains; the cloud is always neutral.
    assert votes.count(1) >= 13


def test_the_moving_averages_vote_sell_on_a_long_fall():
    votes = ind.ma_votes(falling(400, start=600.0))
    assert 1 not in votes
    assert votes.count(-1) >= 13


def test_the_ichimoku_cloud_counts_as_a_neutral_vote_from_its_52nd_session(monkeypatch):
    """#3165: neutral for every stock, as on TradingView's own screen. The other averages are left out here."""
    for name in ("sma", "ema", "vwma", "hull"):
        monkeypatch.setattr(ind, name, lambda *a: None)
    assert ind.ma_votes(rising(52)) == ind.ma_votes(falling(52)) == [0]
    assert ind.ma_votes(rising(51)) == []


def test_an_average_the_series_is_too_short_for_does_not_vote():
    assert len(ind.ma_votes(rising(40))) < 15


def test_a_long_rise_rates_a_strong_buy_and_a_long_fall_a_strong_sell():
    up = ind.ratings(rising(400))
    assert up["ma"] >= 0.8
    assert up["ma_label"] == "strong_buy"
    assert up["tech"] > 0
    down = ind.ratings(falling(400, start=600.0))
    assert down["ma"] <= -0.8
    assert down["ma_label"] == "strong_sell"
    assert down["tech"] < 0


def test_the_technical_rating_is_the_mean_of_the_other_two():
    out = ind.ratings(rising(400))
    assert out["tech"] == pytest.approx((out["ma"] + out["os"]) / 2)


def test_a_rating_of_an_empty_series_is_none_not_a_guess():
    out = ind.ratings([])
    assert out == {"ma": None, "ma_label": None, "os": None, "os_label": None,
                   "tech": None, "tech_label": None}


def test_the_oscillators_never_cast_more_than_eleven_votes():
    assert len(ind.os_votes(rising(400))) == 11


OSCILLATORS = ("rsi", "cci", "williams_r", "stochastic", "awesome", "momentum", "macd_histogram", "stoch_rsi",
               "bull_bear_power", "adx", "ultimate")


@pytest.mark.parametrize("name, trend, readings, vote", [
    # #3057: overbought and still rising is no sell (CSCO, 24 Dec 2026: RSI 74.9, then 76.5), falling is one
    ("rsi", rising, [74.9, 76.5], 0), ("rsi", rising, [76.5, 74.9], -1),
    ("rsi", falling, [25.0, 27.0], 1), ("rsi", falling, [27.0, 25.0], 0),
    ("cci", rising, [120.0, 150.0], 0), ("cci", rising, [150.0, 120.0], -1),
    ("cci", falling, [-150.0, -120.0], 1), ("cci", falling, [-120.0, -150.0], 0),
    ("williams_r", rising, [-15.0, -5.0], 0), ("williams_r", rising, [-5.0, -15.0], -1),
    ("williams_r", falling, [-95.0, -85.0], 1), ("williams_r", falling, [-85.0, -95.0], 0),
    # %K against its three-session mean, both beyond the edge
    ("stochastic", rising, [95.0, 90.0, 85.0], -1), ("stochastic", rising, [82.0, 85.0, 95.0], 0),
    ("stochastic", rising, [81.0, 60.0, 85.0], 0),
    ("stochastic", falling, [5.0, 10.0, 15.0], 1), ("stochastic", falling, [15.0, 10.0, 5.0], 0),
    # the same, and only against the trend
    ("stoch_rsi", rising, [95.0, 90.0, 85.0], -1), ("stoch_rsi", falling, [95.0, 90.0, 85.0], 0),
    ("stoch_rsi", falling, [5.0, 10.0, 15.0], 1), ("stoch_rsi", rising, [5.0, 10.0, 15.0], 0),
    # a cross of zero, or a turn on its own side of it
    ("awesome", rising, [-2.0, -1.0, 0.5], 1), ("awesome", rising, [3.0, 2.0, 2.5], 1),
    ("awesome", rising, [1.0, 2.0, 3.0], 0), ("awesome", falling, [2.0, 1.0, -0.5], -1),
    ("awesome", falling, [-3.0, -2.0, -2.5], -1), ("awesome", falling, [-1.0, -2.0, -3.0], 0),
    ("momentum", rising, [3.0, 2.0], -1), ("momentum", falling, [-3.0, -2.0], 1), ("momentum", rising, [2.0, 2.0], 0),
    # (bull, bear)
    ("bull_bear_power", rising, [(5.0, -2.0), (5.0, -1.0)], 1),
    ("bull_bear_power", rising, [(5.0, -1.0), (5.0, -2.0)], 0),
    ("bull_bear_power", falling, [(2.0, -5.0), (1.0, -5.0)], -1),
    ("bull_bear_power", rising, [(2.0, -5.0), (1.0, -5.0)], 0),
    # (+DI, -DI, ADX, ADX before): the direction counts while the trend is there and growing
    ("adx", rising, [(30.0, 10.0, 25.0, 22.0)], 1), ("adx", falling, [(10.0, 30.0, 25.0, 22.0)], -1),
    ("adx", falling, [(10.0, 30.0, 22.0, 25.0)], 0), ("adx", rising, [(30.0, 10.0, 18.0, 15.0)], 0),
])
def test_each_oscillator_votes_by_tradingviews_rule(monkeypatch, name, trend, readings, vote):
    """One oscillator reads ``readings`` on the last sessions, the newest last; the others do not vote."""
    rows = trend(60)
    for other in OSCILLATORS:
        monkeypatch.setattr(ind, other, lambda series: None, raising=False)
    monkeypatch.setattr(ind, name, lambda series: readings[len(series) - len(rows) - 1])
    assert ind.os_votes(rows) == [vote]


def test_an_oscillator_without_its_session_before_does_not_vote():
    assert len(ind.os_votes(rising(15))) < len(ind.os_votes(rising(16)))


# ── performance ──────────────────────────────────────────────────────────────

def test_performance_is_the_percent_change_over_the_window():
    rows = bars([100.0] * 10 + [110.0])
    assert ind.performance(rows, 5) == pytest.approx(10.0)


def test_performance_over_a_window_longer_than_the_series_is_none():
    assert ind.performance(bars([1.0] * 10), 252) is None
    assert ind.performance(bars([1.0] * 10), 0) is None


def test_all_time_performance_runs_from_the_first_stored_session():
    assert ind.performance_all_time(bars([50.0, 75.0, 100.0])) == pytest.approx(100.0)
    assert ind.performance_all_time(bars([50.0])) is None


def test_the_windows_are_the_session_counts_the_tab_shows():
    assert ind.WINDOWS == {"1W": 5, "1M": 21, "3M": 63, "1Y": 252, "5Y": 1260}


# ── risk ─────────────────────────────────────────────────────────────────────

def test_volatility_is_the_session_range_as_a_percent_of_its_low():
    rows = [Bar(close=105, high=110, low=100)]
    assert ind.volatility(rows, 1) == pytest.approx(10.0)


def test_volatility_over_several_sessions_is_their_average_range():
    rows = [Bar(close=105, high=110, low=100), Bar(close=102, high=104, low=100)]
    assert ind.volatility(rows, 2) == pytest.approx((10.0 + 4.0) / 2)


def test_volatility_needs_a_high_and_a_low_on_every_session_of_the_window():
    assert ind.volatility([Bar(close=105, high=110, low=100), Bar(close=102)], 2) is None


def test_a_name_that_moves_with_the_market_has_a_beta_of_one():
    market = bars([100 * 1.01 ** i for i in range(300)])
    assert ind.beta(market, market, 250) == pytest.approx(1.0)


def test_a_name_that_moves_twice_as_hard_has_a_beta_of_two():
    market_closes = [100.0]
    mine_closes = [100.0]
    for i in range(300):
        step = 0.01 if i % 2 else -0.005
        market_closes.append(market_closes[-1] * (1 + step))
        mine_closes.append(mine_closes[-1] * (1 + 2 * step))
    assert ind.beta(bars(mine_closes), bars(market_closes), 250) == pytest.approx(2.0, rel=0.02)


def test_beta_against_a_market_that_never_moves_is_none():
    assert ind.beta(bars([100 + i for i in range(300)]), bars([100.0] * 300), 250) is None


def test_beta_over_a_window_longer_than_the_series_is_none():
    assert ind.beta(bars([1.0] * 10), bars([1.0] * 10), 1260) is None


def test_a_session_at_zero_never_makes_an_infinite_return():
    values = ind.returns(bars([10.0, 0.0, 5.0]))
    assert all(math.isfinite(v) for v in values)
