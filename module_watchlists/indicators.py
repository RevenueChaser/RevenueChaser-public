"""The watch-list columns a daily bar series can answer: performance, risk and the technical ratings (#786).

avo, 12 Nov 2026, on TradingView's Tech / MA / Os Rating: "turetemez misin?" — yes, and this is where. The method
is TradingView's published one: fifteen moving averages vote, eleven oscillators vote, each vote is buy (+1),
sell (-1) or neutral (0), a rating is the mean of its votes, and the technical rating is the mean of the two.
The bands are TradingView's:

    <= -0.5 strong sell · <= -0.1 sell · < 0.1 neutral · < 0.5 buy · >= 0.5 strong buy

**Our numbers will not match TradingView's exactly**, and avo said that is fine ("sorun degil", 12 Nov 15:30): the
bars come from our own prices store and a different session, and TradingView smooths some of these on its own
data. What is promised here is the method, not the digits.

Everything in this module is a pure function over a bar series — no store, no network, no clock — so it is read the
same way in a test and on the board. A series too short for an indicator gives ``None``, never a guess: a name
that listed last month must show "—" for its 5-year performance, not a number computed from six weeks.

A ``Bar`` is one complete session, oldest first, with ``close`` always set and ``high`` / ``low`` / ``volume``
set where the source has them.
"""
from __future__ import annotations

import math
from typing import NamedTuple, Sequence

# ── the bands ────────────────────────────────────────────────────────────────

STRONG_SELL, SELL, NEUTRAL, BUY, STRONG_BUY = "strong_sell", "sell", "neutral", "buy", "strong_buy"
#: The lower edge of each label, as TradingView draws them. The edges are symmetric around zero: a score of
#: +0.1 is already a buy and -0.1 is already a sell, so only the two buy edges include their own value.
BANDS = ((0.5, STRONG_BUY, True), (0.1, BUY, True), (-0.1, NEUTRAL, False), (-0.5, SELL, False))

#: Sessions in a trading week, month, quarter and year — the windows the Performance tab uses. A year is 252
#: sessions, the usual count of US trading days.
WINDOWS = {"1W": 5, "1M": 21, "3M": 63, "1Y": 252, "5Y": 1260}

MA_PERIODS = (10, 20, 30, 50, 100, 200)


class Bar(NamedTuple):
    close: float
    high: float | None = None
    low: float | None = None
    volume: float | None = None


def label(score: float | None) -> str | None:
    """The word for a rating between -1 and 1."""
    if score is None:
        return None
    for edge, name, closed in BANDS:
        if (score >= edge) if closed else (score > edge):
            return name
    return STRONG_SELL


# ── small helpers ────────────────────────────────────────────────────────────

def _closes(bars: Sequence[Bar]) -> list[float]:
    return [b.close for b in bars]


def _vote(value: float | None, reference: float | None) -> int | None:
    """A moving average votes buy when the price is above it and sell when below."""
    if value is None or reference is None:
        return None
    if math.isclose(reference, value):
        return 0
    return 1 if reference > value else -1


def _mean(values: list[int]) -> float | None:
    return sum(values) / len(values) if values else None


def sma(values: Sequence[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def ema(values: Sequence[float], period: int) -> float | None:
    """Seeded with the first ``period`` values' mean, as every charting package does."""
    if period <= 0 or len(values) < period:
        return None
    k = 2 / (period + 1)
    out = sum(values[:period]) / period
    for value in values[period:]:
        out = value * k + out * (1 - k)
    return out


def wma(values: Sequence[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    window = values[-period:]
    weights = range(1, period + 1)
    return sum(v * w for v, w in zip(window, weights)) / sum(weights)


def hull(values: Sequence[float], period: int = 9) -> float | None:
    """Hull MA: ``WMA(2*WMA(n/2) - WMA(n), sqrt(n))``."""
    half, root = period // 2, max(1, int(round(math.sqrt(period))))
    if len(values) < period + root:
        return None
    raw = []
    for end in range(len(values) - root + 1, len(values) + 1):
        window = values[:end]
        fast, slow = wma(window, half), wma(window, period)
        if fast is None or slow is None:
            return None
        raw.append(2 * fast - slow)
    return wma(raw, root)


def vwma(bars: Sequence[Bar], period: int = 20) -> float | None:
    if len(bars) < period:
        return None
    window = bars[-period:]
    if any(b.volume is None for b in window):
        return None
    total = sum(b.volume for b in window)
    if total <= 0:
        return None
    return sum(b.close * b.volume for b in window) / total


def ichimoku_base(bars: Sequence[Bar], period: int = 26) -> float | None:
    """The Kijun-sen: the midpoint of the last ``period`` sessions' range."""
    if len(bars) < period:
        return None
    window = bars[-period:]
    highs = [b.high for b in window if b.high is not None]
    lows = [b.low for b in window if b.low is not None]
    if len(highs) < period or len(lows) < period:
        return None
    return (max(highs) + min(lows)) / 2


# ── oscillators ──────────────────────────────────────────────────────────────

def _rsi_series(values: Sequence[float], period: int = 14) -> list[float]:
    """Wilder's RSI of every session from the first that has one."""
    if len(values) < period + 1:
        return []

    def level() -> float:
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        return 100 - 100 / (1 + gain / loss)

    gains = losses = 0.0
    for a, b in zip(values[1:period + 1], values[:period]):
        change = a - b
        gains += max(change, 0.0)
        losses += max(-change, 0.0)
    gain, loss = gains / period, losses / period
    out = [level()]
    for a, b in zip(values[period + 1:], values[period:]):
        change = a - b
        gain = (gain * (period - 1) + max(change, 0.0)) / period
        loss = (loss * (period - 1) + max(-change, 0.0)) / period
        out.append(level())
    return out


def rsi(values: Sequence[float], period: int = 14) -> float | None:
    """Wilder's RSI."""
    series = _rsi_series(values, period)
    return series[-1] if series else None


def momentum(values: Sequence[float], period: int = 10) -> float | None:
    if len(values) < period + 1:
        return None
    return values[-1] - values[-1 - period]


def cci(bars: Sequence[Bar], period: int = 20) -> float | None:
    if len(bars) < period or any(b.high is None or b.low is None for b in bars[-period:]):
        return None
    typical = [(b.high + b.low + b.close) / 3 for b in bars[-period:]]
    mean = sum(typical) / period
    deviation = sum(abs(t - mean) for t in typical) / period
    if deviation == 0:
        return 0.0
    return (typical[-1] - mean) / (0.015 * deviation)


def awesome(bars: Sequence[Bar]) -> float | None:
    """AO: SMA 5 minus SMA 34 of the session midpoints."""
    if len(bars) < 34 or any(b.high is None or b.low is None for b in bars[-34:]):
        return None
    mids = [(b.high + b.low) / 2 for b in bars[-34:]]
    fast, slow = sma(mids, 5), sma(mids, 34)
    return None if fast is None or slow is None else fast - slow


def stochastic(bars: Sequence[Bar], period: int = 14, smooth: int = 3) -> float | None:
    """%K, smoothed over ``smooth`` sessions."""
    if len(bars) < period + smooth - 1 or any(b.high is None or b.low is None for b in bars[-(period + smooth):]):
        return None
    raw = []
    for end in range(len(bars) - smooth + 1, len(bars) + 1):
        window = bars[end - period:end]
        high, low = max(b.high for b in window), min(b.low for b in window)
        raw.append(50.0 if high == low else (window[-1].close - low) / (high - low) * 100)
    return sum(raw) / len(raw)


def stoch_rsi(values: Sequence[float], period: int = 14, smooth: int = 3) -> float | None:
    """%K of the stochastic of the RSI series, smoothed over ``smooth`` sessions."""
    series = _rsi_series(values, period)
    if len(series) < period + smooth - 1:
        return None
    raw = []
    for end in range(len(series) - smooth + 1, len(series) + 1):
        window = series[end - period:end]
        high, low = max(window), min(window)
        raw.append(50.0 if high == low else (window[-1] - low) / (high - low) * 100)
    return sum(raw) / len(raw)


def williams_r(bars: Sequence[Bar], period: int = 14) -> float | None:
    if len(bars) < period or any(b.high is None or b.low is None for b in bars[-period:]):
        return None
    window = bars[-period:]
    high, low = max(b.high for b in window), min(b.low for b in window)
    if high == low:
        return -50.0
    return (high - window[-1].close) / (high - low) * -100


def macd_histogram(values: Sequence[float]) -> float | None:
    """The MACD line (EMA 12 - EMA 26, seeded with each period's first mean) against its EMA 9 signal; the vote is
    on their difference over one running pass through the series."""
    if len(values) < 26 + 9:
        return None
    k12, k26 = 2 / 13, 2 / 27
    fast = sum(values[:12]) / 12
    slow = sum(values[:26]) / 26
    line = []
    for index in range(12, len(values)):
        fast = values[index] * k12 + fast * (1 - k12)
        if index >= 26:
            slow = values[index] * k26 + slow * (1 - k26)
        if index >= 25:
            line.append(fast - slow)
    signal = ema(line, 9)
    return line[-1] - signal


def bull_bear_power(bars: Sequence[Bar], period: int = 13) -> tuple[float, float] | None:
    """Bull power and bear power: how far the session's high and its low stand from the EMA."""
    if len(bars) < period or bars[-1].high is None or bars[-1].low is None:
        return None
    base = ema(_closes(bars), period)
    return bars[-1].high - base, bars[-1].low - base


def adx(bars: Sequence[Bar], period: int = 14) -> tuple[float, float, float, float] | None:
    """Wilder's +DI, -DI and ADX, and the ADX of the session before."""
    if len(bars) <= period * 2 or any(b.high is None or b.low is None for b in bars):
        return None
    plus = minus = ranges = strength = before = 0.0      # the first three are Wilder means times ``period``
    for index, (previous, bar) in enumerate(zip(bars, bars[1:]), start=1):
        up, down = bar.high - previous.high, previous.low - bar.low
        keep = 1.0 if index <= period else 1 - 1 / period
        plus = plus * keep + (up if up > down and up > 0 else 0.0)
        minus = minus * keep + (down if down > up and down > 0 else 0.0)
        ranges = ranges * keep + max(bar.high, previous.close) - min(bar.low, previous.close)
        if index < period:
            continue
        value = 100 * abs(plus - minus) / (plus + minus) if plus + minus else 0.0
        before = strength
        if index < period * 2:                           # the first ADX is the mean of its first ``period`` values
            strength += value / period
        else:
            strength += (value - strength) / period
    if ranges == 0:
        return 0.0, 0.0, strength, before
    return 100 * plus / ranges, 100 * minus / ranges, strength, before


def ultimate(bars: Sequence[Bar], short: int = 7, middle: int = 14, long: int = 28) -> float | None:
    if len(bars) < long + 1 or any(b.high is None or b.low is None for b in bars[-(long + 1):]):
        return None
    buying, ranges = [], []
    for previous, bar in zip(bars[-(long + 1):-1], bars[-long:]):
        true_low = min(bar.low, previous.close)
        true_high = max(bar.high, previous.close)
        buying.append(bar.close - true_low)
        ranges.append(true_high - true_low)

    def average(n: int) -> float | None:
        total = sum(ranges[-n:])
        return None if total == 0 else sum(buying[-n:]) / total

    a, b, c = average(short), average(middle), average(long)
    if a is None or b is None or c is None:
        return None
    return 100 * (4 * a + 2 * b + c) / 7


# ── the three ratings ────────────────────────────────────────────────────────

def ma_votes(bars: Sequence[Bar]) -> list[int]:
    """The fifteen moving-average votes TradingView counts: SMA and EMA over six periods, the Ichimoku base
    line, VWMA 20 and Hull MA 9. An average the series is too short for simply does not vote."""
    closes = _closes(bars)
    price = closes[-1] if closes else None
    values = [f(closes, period) for period in MA_PERIODS for f in (sma, ema)]
    values += [ichimoku_base(bars), vwma(bars, 20), hull(closes, 9)]
    return [v for v in (_vote(value, price) for value in values) if v is not None]


def _turning(value: float | None, previous: float | None, low: float, high: float) -> int | None:
    """Oversold and rising is a buy, overbought and falling a sell."""
    if value is None or previous is None:
        return None
    return 1 if value < low and value > previous else -1 if value > high and value < previous else 0


def _percent_d(percent_k, series: Sequence) -> float | None:
    """%D: the mean of %K over the last three sessions."""
    lines = [percent_k(series[:len(series) - back]) for back in range(3)]
    return None if None in lines else sum(lines) / 3


def os_votes(bars: Sequence[Bar]) -> list[int]:
    """The eleven oscillator votes, each on its own rule. An oscillator the series is too short for does not
    vote. The rules are TradingView's: an overbought reading alone is not a sell — it must also be turning.

    From its support article 43000614331 and its Pine library ``TechnicalRating`` v3 (29 Nov 2024). The article does
    not define a trend: the library's is the close against its EMA 50. The two differ on ADX's sell; the library's
    rule stands here (a falling name whose ADX rises), because the article's would call a fading fall a sell."""
    closes = _closes(bars)
    before, closes_before = bars[:-1], closes[:-1]

    votes = [_turning(rsi(closes), rsi(closes_before), 30, 70),
             _turning(cci(bars), cci(before), -100, 100),
             _turning(williams_r(bars), williams_r(before), -80, -20)]

    k, d = stochastic(bars), _percent_d(stochastic, bars)
    if k is not None and d is not None:
        votes.append(1 if max(k, d) < 20 and k > d else -1 if min(k, d) > 80 and k < d else 0)

    a, a1, a2 = awesome(bars), awesome(before), awesome(bars[:-2])
    if a is not None and a1 is not None and a2 is not None:
        votes.append(1 if a > 0 and (a1 <= 0 or a2 > a1 < a) else -1 if a < 0 and (a1 >= 0 or a2 < a1 > a) else 0)

    votes.append(_vote(momentum(closes_before), momentum(closes)))

    h = macd_histogram(closes)
    if h is not None:
        votes.append(1 if h > 0 else -1 if h < 0 else 0)

    trend = _vote(ema(closes, 50), closes[-1] if closes else None)
    k, d = stoch_rsi(closes), _percent_d(stoch_rsi, closes)
    if trend is not None and k is not None and d is not None:
        votes.append(1 if trend < 0 and max(k, d) < 20 and k > d
                     else -1 if trend > 0 and min(k, d) > 80 and k < d else 0)

    power, power_before = bull_bear_power(bars), bull_bear_power(before)
    if trend is not None and power is not None and power_before is not None:
        (bull, bear), (bull_before, bear_before) = power, power_before
        votes.append(1 if trend > 0 and bear_before < bear < 0
                     else -1 if trend < 0 and 0 < bull < bull_before else 0)

    trending = adx(bars)
    if trending is not None:
        plus, minus, strength, strength_before = trending
        votes.append(_vote(minus, plus) if strength > 20 and strength > strength_before else 0)

    u = ultimate(bars)
    if u is not None:
        votes.append(1 if u > 70 else -1 if u < 30 else 0)
    return [v for v in votes if v is not None]


def ratings(bars: Sequence[Bar]) -> dict[str, float | str | None]:
    """The three ratings as the Technicals tab shows them: a score between -1 and 1 and its word."""
    ma, os = _mean(ma_votes(bars)), _mean(os_votes(bars))
    tech = None if ma is None and os is None else _mean_of(ma, os)
    return {
        "ma": ma, "ma_label": label(ma),
        "os": os, "os_label": label(os),
        "tech": tech, "tech_label": label(tech),
    }


def _mean_of(*values: float | None) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None


# ── performance and risk ─────────────────────────────────────────────────────

def performance(bars: Sequence[Bar], sessions: int) -> float | None:
    """The percent change over the last ``sessions`` complete sessions. ``None`` when the series is shorter —
    a name that listed last month has no 5-year number, and must not be given one."""
    if sessions <= 0 or len(bars) < sessions + 1:
        return None
    start, end = bars[-1 - sessions].close, bars[-1].close
    return None if start == 0 else (end - start) / start * 100


def performance_all_time(bars: Sequence[Bar]) -> float | None:
    if len(bars) < 2 or bars[0].close == 0:
        return None
    return (bars[-1].close - bars[0].close) / bars[0].close * 100


def performance_ytd(bars: Sequence[Bar], sessions_this_year: int) -> float | None:
    return performance(bars, sessions_this_year)


def volatility(bars: Sequence[Bar], sessions: int = 1) -> float | None:
    """The average session range as a percent of its low, over the last ``sessions`` sessions — TradingView's
    Volatility 1D / 1W / 1M. A session with no high or low does not count."""
    if sessions <= 0 or len(bars) < sessions:
        return None
    ranges = [(b.high - b.low) / b.low * 100
              for b in bars[-sessions:] if b.high is not None and b.low is not None and b.low > 0]
    return sum(ranges) / len(ranges) if len(ranges) == sessions else None


def returns(bars: Sequence[Bar]) -> list[float]:
    """Session-to-session simple returns; a session at or below zero is skipped rather than made infinite."""
    out = []
    for previous, bar in zip(bars[:-1], bars[1:]):
        if previous.close > 0:
            out.append((bar.close - previous.close) / previous.close)
    return out


def beta(bars: Sequence[Bar], market: Sequence[Bar], sessions: int) -> float | None:
    """The slope of the name's returns against the market's over the last ``sessions`` sessions. Both series must
    reach that far and be aligned session for session by the caller."""
    if sessions <= 1:
        return None
    mine, theirs = returns(bars)[-sessions:], returns(market)[-sessions:]
    if len(mine) < sessions or len(theirs) < sessions:
        return None
    mean_mine = sum(mine) / sessions
    mean_theirs = sum(theirs) / sessions
    variance = sum((t - mean_theirs) ** 2 for t in theirs)
    if variance == 0:
        return None
    covariance = sum((m - mean_mine) * (t - mean_theirs) for m, t in zip(mine, theirs))
    return covariance / variance
