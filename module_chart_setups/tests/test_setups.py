"""The three chart rules on made-up bars (#68): values worked out by hand or by a second, slower way."""
from __future__ import annotations

import math
import statistics

import numpy as np
import pandas as pd
import pytest
from talipp.indicators import EMA

from revenuechaser.module_chart_setups import setups


def _bars(rows) -> pd.DataFrame:
    """``rows`` with the volume in thousands of shares: a quiet day at 100 trades the floor's $100M."""
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"]).astype(float).assign(volume=lambda b: b["volume"] * 1000)


def _flat(n, close=100.0):
    return [(close, close + 1, close - 1, close, 1000)] * n


def _hits(setup, bars) -> list[int]:
    return [int(i) for i in np.flatnonzero(setups.meets(setup, setups.columns(bars)))]


def test_a_pivot_day_worked_out_by_hand():
    bars = _bars(_flat(30) + [(111, 125, 110, 120, 3000)])
    day = setups.columns(bars).iloc[-1]
    assert day["gap"] == pytest.approx(0.11) and day["r1"] == pytest.approx(0.20)
    assert day["volx"] == pytest.approx(3.6)                 # 120 x 3,000 against 100 x 1,000 a day
    assert day["in_range"] == pytest.approx(10 / 15) and day["r5"] == pytest.approx(0.20)
    assert day["atr14"] == pytest.approx((13 * 2 + 25) / 14 / 120)      # 13 days of 2, then 125 - 100
    assert day["traded"] == pytest.approx(120 * (9 * 1e6 + 3e6) / 10)
    assert _hits("episodic_pivot", bars) == [30]
    assert _hits("episodic_pivot", _bars(_flat(30) + [(120, 125, 110, 120, 3000)])) == [30], "a close at the open holds the gap"


@pytest.mark.parametrize("day", [
    (109, 125, 108, 120, 3000),       # opens 9 % up
    (111, 125, 108, 109, 4000),       # gives the gap back: 9 % up at the close
    (121, 125, 110, 120, 3000),       # 20 % up, and under its open
    (111, 125, 110, 120, 2400),       # 2.88 times the usual dollars
    (None, 125, 110, 120, 3000),      # no open
])
def test_a_day_that_misses_one_condition_is_no_pivot(day):
    assert _hits("episodic_pivot", _bars(_flat(30) + [day])) == []


def test_a_previous_close_of_zero_is_no_rise():
    assert _hits("episodic_pivot", _bars(_flat(30) + [(0, 0, 0, 0, 0), (111, 125, 110, 120, 9000)])) == []


def test_a_low_of_zero_is_a_missing_low():
    got = setups.columns(_touch(0)).iloc[-1]
    assert got[["le200", "in_range", "atr14"]].isna().all() and 501 not in _hits("ema200_touch", _touch(0))


def test_the_day_itself_is_not_in_its_usual_volume():
    """Twenty days before are needed, and today's volume must not raise the average it is compared with."""
    pivot = (111, 125, 110, 120, 3000)
    assert _hits("episodic_pivot", _bars(_flat(20) + [pivot])) == [20]
    assert _hits("episodic_pivot", _bars(_flat(19) + [pivot])) == []


def _rise_then_rest(rise=500, rest=40):
    up = [(100 + i, 100 + i, 100 + i, 100 + i, 1000) for i in range(rise)]
    top = 100.0 + rise - 1
    return up + [(top, top + 1, top - 1, top, 1000)] * rest


def _squeeze_by_hand(bars) -> list[int]:
    """Sessions in a row in a squeeze, with loops and the standard library only."""
    c, h, l = (bars[k].tolist() for k in ("close", "high", "low"))
    tr = [math.nan] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out, run = [], 0
    for i in range(20, len(c)):
        run = run + 1 if 2 * statistics.pstdev(c[i - 19:i + 1]) < 1.5 * statistics.fmean(tr[i - 19:i + 1]) else 0
        out.append(run)
    return out


def test_a_squeeze_counts_its_days_and_only_the_first_is_listed():
    bars = _bars(_rise_then_rest())
    got = setups.columns(bars)
    want = _squeeze_by_hand(bars)
    assert got["sqz"].iloc[20:].tolist() == want and got["sqz"].iloc[:20].isna().all()
    assert want[-3:] == [want[-1] - 2, want[-1] - 1, want[-1]] and want[-1] > 3
    assert got["stack"].iloc[-1] == 1
    assert _hits("squeeze", bars) == [20 + want.index(1)]


def test_a_squeeze_without_the_averages_in_order_is_not_listed():
    falling = [(700 - i, 700 - i, 700 - i, 700 - i, 1000) for i in range(500)]
    bars = _bars(falling + [(201, 202, 200, 201, 1000)] * 40)
    assert 1 in setups.columns(bars)["sqz"].tolist() and _hits("squeeze", bars) == []


def test_a_missing_bar_value_does_not_start_a_squeeze_again():
    """After the gap in the data the run goes on, and nobody knows since when: no count, so no second first day."""
    rows = _rise_then_rest(rest=80)
    assert len(_hits("squeeze", _bars(rows))) == 1
    rows[545] = (*rows[545][:1], None, *rows[545][2:])
    got = setups.columns(_bars(rows))
    assert got["sqz"].iloc[545:].isna().all() and got["sqz"].iloc[544] > 1
    assert len(_hits("squeeze", _bars(rows))) == 1


def _touch(low, day_before=110):
    """500 closes at 100, one other day, then a day with ``low`` and a close of 105. With 2 / 201 the average is
    100 + 10 x 2 / 201 = 100.0995 and then 100.1483."""
    return _bars(_flat(500) + [(day_before, day_before, day_before, day_before, 1000), (106, 107, low, 105, 1000)])


def test_a_fall_to_the_200_day_average_worked_out_by_hand():
    day = setups.columns(_touch(101)).iloc[-1]
    average = 100 + 20 / 201
    average += (105 - average) * 2 / 201
    assert day["le200"] == pytest.approx(101 / average - 1) and day["over200"] == pytest.approx(105 / average - 1)
    assert day["e200p"] == pytest.approx(110 / (100 + 20 / 201) - 1)
    assert 501 in _hits("ema200_touch", _touch(101))
    assert 501 in _hits("ema200_touch", _touch(95)), "a low under the average counts"
    assert 501 in _hits("ema200_touch", _touch(90.2)), "9.9 % under"
    assert 501 not in _hits("ema200_touch", _touch(90)), "10.1 % under: it fell through"
    assert 501 not in _hits("ema200_touch", _touch(102)), "1.8 % above"
    assert 501 not in _hits("ema200_touch", _touch(100, day_before=99)), "it came from below"


def test_a_day_without_a_close_and_the_day_after_it_meet_no_touch():
    bars = _touch(101)
    assert 501 not in _hits("ema200_touch", bars.assign(close=bars["close"].mask(bars.index == 501)))
    assert 501 not in _hits("ema200_touch", bars.assign(close=bars["close"].mask(bars.index == 500)))


@pytest.mark.parametrize("setup, bars", [
    ("episodic_pivot", _bars(_flat(30) + [(111, 125, 110, 120, 3000)])), ("squeeze", _bars(_rise_then_rest())), ("ema200_touch", _touch(101))])
def test_a_company_that_trades_under_the_floor_stands_in_no_list(setup, bars):
    assert _hits(setup, bars) and _hits(setup, bars.assign(volume=bars["volume"] / 10)) == []


def test_too_little_history_has_no_200_day_average():
    rows = _rise_then_rest(rise=setups.SETTLED_ROW, rest=0)
    got = setups.columns(_bars(rows))
    assert got[["stack", "le200", "over200", "over21"]].iloc[:-1].isna().all(axis=None)
    assert got[["stack", "le200", "over200", "over21"]].iloc[-1].notna().all()
    short = _bars(_rise_then_rest(rise=300))
    assert 1 in setups.columns(short)["sqz"].tolist()
    assert _hits("squeeze", short) == [] and _hits("ema200_touch", short) == []


def _wave(n):
    rng = np.random.default_rng(68)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    spread = close * rng.uniform(0.005, 0.02, n)
    return _bars(np.column_stack([close - spread / 2, close + spread, close - spread, close, rng.uniform(1e5, 1e6, n)]))


def test_no_value_of_a_day_changes_when_every_bar_after_it_changes():
    bars, cut = _wave(700), 600
    later = bars.copy()
    later.iloc[cut:] = later.iloc[cut:] * 3 + 7
    pd.testing.assert_frame_equal(setups.columns(bars).iloc[:cut], setups.columns(later).iloc[:cut])


def test_the_averages_agree_with_talipp():
    """talipp starts on the plain mean of the first n closes, ours on the first close; after 2,500 bars that start
    weighs nothing."""
    bars = _wave(2500)
    last, close = setups.columns(bars).iloc[-1], bars["close"].tolist()
    ema = {n: EMA(n, input_values=close)[-1] for n in setups.EMAS}
    assert last["over200"] == pytest.approx(close[-1] / ema[200] - 1, abs=1e-8)
    assert last["over21"] == pytest.approx(close[-1] / ema[21] - 1, abs=1e-8)
    assert last["stack"] == float(ema[8] > ema[21] > ema[50] > ema[200])
