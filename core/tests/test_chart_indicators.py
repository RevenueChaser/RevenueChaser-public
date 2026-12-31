"""#1684: the live chart's indicators and bar sizes. talipp is the oracle where it has the same rule, never the
implementation; it reads no days and no NaN, so VWAP and the fold are checked against numbers worked out by hand."""
from __future__ import annotations

import ast
import json
import math
from datetime import datetime
from pathlib import Path

import pytest
from talipp.indicators import BB, EMA, MACD, RSI, SMA

from revenuechaser.core import calendar, chart_indicators as ci


def at(*moment) -> int:
    """A New York wall-clock time in epoch seconds."""
    return int(datetime(*moment, tzinfo=calendar.NY).timestamp())


def session(first: int, closes: list[float], *, volume: float = 100.0) -> list[tuple]:
    return [(first + 60 * i, c, c + 1, c - 1, c, volume) for i, c in enumerate(closes)]


def doc(rows: list[tuple], ts: float = 1.0) -> dict:
    return {**{k: [r[i] for r in rows] for i, k in enumerate("tohlcv")}, "ts": ts}


def answer(rows: list[tuple], ind: str = "", minutes: int = 1, *, full: bool = False) -> dict:
    return ci.answer(doc(rows), minutes, ci.parse(ind), full=full)


def line(got: dict, i: int = 0) -> list:
    return got["ind"][0]["series"][i]["v"]


WAVE = [50 + 0.05 * i + 3 * math.sin(i / 4) for i in range(390)]
SAW = [5000 + (i * 37 % 101) - 0.3 * i for i in range(390)]
DAY = (2026, 12, 22)                                        # a full Tuesday
HALF = (2026, 12, 24)


# ── The formulas ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("closes", [WAVE, SAW], ids=["wave", "saw"])
@pytest.mark.parametrize("key, oracle", [
    ("sma:30", lambda c: [list(SMA(30, input_values=c))]),
    ("ema:30", lambda c: [list(EMA(30, input_values=c))]),
    ("rsi:9", lambda c: [list(RSI(9, input_values=c))]),
    ("bb:15:2.5", lambda c: [[x and getattr(x, k) for x in BB(15, 2.5, input_values=c)] for k in ("cb", "ub", "lb")]),
    ("macd:8:21:5", lambda c: [[x and getattr(x, k) for x in MACD(8, 21, 5, input_values=c)]
                               for k in ("macd", "signal", "histogram")]),
])
def test_each_function_equals_talipp(closes, key, oracle):
    choice, = ci.parse(key)
    lines, _ = choice.indicator.calculate(ci.read(doc(session(at(*DAY, 9, 30), closes))), False, *choice.values)
    for ours, theirs in zip(lines, oracle(closes), strict=True):
        assert len(ours) == len(closes)
        assert [x is None for x in ours] == [x is None for x in theirs]
        assert [x for x in ours if x is not None] == pytest.approx([x for x in theirs if x is not None], abs=1e-9)


@pytest.mark.parametrize("key, first, settled", [
    ("sma:20", 19, 19), ("bb:20:2", 19, 19), ("vwap", 0, 0),
    ("ema:20", 19, 66), ("ema:200", 199, 660), ("rsi:14", 14, 77), ("macd:12:26:9", 25, 106),
    ("macd:2:3:100", 2, 332)])
def test_a_line_starts_when_it_can_and_says_from_where_it_is_settled(key, first, settled):
    got = answer(session(at(*DAY, 9, 30), WAVE), key)
    assert [x is not None for x in line(got)].index(True) == first
    assert got["ind"][0]["from"] == settled


@pytest.mark.parametrize("n, settled", [(20, 66), (200, 660)])
def test_settled_means_the_seed_weighs_under_one_percent(n, settled):
    """Two histories that differ only in their first n closes, by 100: from ``settled`` on they are under 1 apart."""
    a, b = [100.0] * 780, [200.0] * n + [100.0] * (780 - n)
    x, y = (ci._smooth(c, n, 2 / (n + 1)) for c in (a, b))
    assert y[settled] - x[settled] < 1 <= y[settled - 1] - x[settled - 1]


def test_a_series_too_short_for_the_length_has_no_value():
    for key in ("sma:20", "ema:20", "bb:20:2", "rsi:14", "macd:12:26:9"):
        for n in (0, 1, 12):
            got = answer(session(at(*DAY, 9, 30), WAVE[:n]), key)
            assert all(s["v"] == [None] * n for s in got["ind"][0]["series"]), (key, n)


def test_rsi_by_hand():
    rows = session(at(*DAY, 9, 30), [10, 11, 10, 12, 12, 11])
    # moves +1 -1 +2 0 -1; n = 2: gains .5, then 1.25, .625, .3125; losses .5, then .25, .125, .5625
    assert line(answer(rows, "rsi:2")) == [None, None, 50.0, 83.3333, 83.3333, 35.7143]
    assert line(answer(session(at(*DAY, 9, 30), [10.0] * 5), "rsi:2")) == [None, None, 100.0, 100.0, 100.0]


def test_the_width_of_bollinger_on_a_flat_price_is_zero_after_a_big_move():
    got = answer(session(at(*DAY, 9, 30), SAW[:100] + [4000.1] * 30), "bb:20:2")
    assert [s["v"][-1] for s in got["ind"][0]["series"]] == [4000.1] * 3


def test_macd_keeps_six_decimals_for_a_cheap_stock():
    got = answer(session(at(*DAY, 9, 30), [0.2 + 0.0001 * (i % 7) for i in range(60)]), "macd:12:26:9")
    assert 0 < abs(line(got)[-1]) < 0.00005


# ── VWAP and days ────────────────────────────────────────────────────────────────────────────────────────────

def test_vwap_by_hand_starts_again_each_day_and_waits_for_volume():
    first, second = at(2026, 12, 21, 9, 30), at(*DAY, 9, 30)
    rows = [(first, 10, 12, 9, 9, 100.0), (first + 60, 10, 14, 10, 12, 300.0),
            (second, 20, 20, 20, 20, 0.0), (second + 60, 20, 22, 20, 21, 50.0), (second + 120, 21, 21, 21, 21, 0.0)]
    assert line(answer(rows, "vwap")) == [10.0, 11.5, None, 21.0, 21.0]     # (10 x 100 + 12 x 300) / 400


def cut_day() -> list[tuple]:
    """A first day whose bars before 09:41 are gone, and a whole second one."""
    return (session(at(2026, 12, 21, 9, 41), [10.0 + i for i in range(20)])
            + session(at(*DAY, 9, 30), [50.0 + i for i in range(10)]))


def test_a_first_day_that_lost_its_start_has_no_vwap_and_no_part_of_a_candle():
    got = answer(cut_day(), "vwap", 5, full=True)
    assert got["t"] == [at(2026, 12, 21, 9, m) for m in (45, 50, 55)] + [at(2026, 12, 21, 10, 0)] \
        + [at(*DAY, 9, 30), at(*DAY, 9, 35)]
    assert got["o"][0] == 14.0                              # 09:45 is the fifth bar held
    assert [x is None for x in line(got)] == [True] * 4 + [False] * 2


@pytest.mark.parametrize("minutes", [1, 5, 15])
def test_the_day_after_a_cut_day_without_a_whole_candle_keeps_its_vwap(minutes):
    rows = session(at(2026, 12, 21, 15, 57), [10.0, 11.0, 12.0]) + session(at(*DAY, 9, 30), WAVE)
    got = answer(rows, "vwap", minutes, full=True)
    whole = [x for t, x in zip(got["t"], line(got)) if t >= at(*DAY, 9, 30)]
    assert len(whole) == 390 // minutes and None not in whole


def test_a_first_day_that_only_traded_late_keeps_both():
    got = answer(cut_day(), "vwap", 5, full=False)
    assert got["t"][0] == at(2026, 12, 21, 9, 40) and got["o"][0] == 10.0
    assert None not in line(got)


def test_a_full_store_that_starts_at_the_bell_or_on_a_candle_loses_nothing():
    whole = session(at(*DAY, 9, 30), WAVE[:10])
    assert None not in line(answer(whole, "vwap", 5, full=True))
    on_a_candle = answer(session(at(*DAY, 9, 40), WAVE[:10]), "vwap", 5, full=True)
    assert on_a_candle["t"][0] == at(*DAY, 9, 40) and line(on_a_candle) == [None, None]


# ── Bar sizes ────────────────────────────────────────────────────────────────────────────────────────────────

def test_two_days_fold_to_first_max_min_last_and_sum():
    rows = session(at(2026, 12, 21, 9, 30), WAVE) + session(at(*DAY, 9, 30), SAW)
    got = answer(rows, minutes=5)
    assert len(got["t"]) == 156 and len(answer(rows, minutes=15)["t"]) == 52
    for i in (0, 77, 78, 155):
        five = rows[5 * i:5 * i + 5]
        assert (got["t"][i], got["o"][i], got["c"][i]) == (five[0][0], five[0][1], five[-1][4])
        assert (got["h"][i], got["l"][i]) == (max(r[2] for r in five), min(r[3] for r in five))
        assert got["v"][i] == 500.0


def ten_days() -> list[tuple]:
    """The ten sessions up to 22 Dec 2026."""
    days = [(2026, 12, d) for d in (9, 10, 11, 14, 15, 16, 17, 18, 21, 22)]
    return [row for n, day in enumerate(days) for row in session(at(*day, 9, 30), [c + n for c in WAVE])]


def test_ten_days_of_minutes_are_calculated_over_1500_and_800_are_sent():
    rows = ten_days()
    got = answer(rows, "ema:200,vwap,sma:400", full=True)
    assert got["t"] == [r[0] for r in rows[-800:]] and got["c"] == [r[4] for r in rows[-800:]]
    ema, vwap, sma = got["ind"]
    assert [i["from"] for i in got["ind"]] == [0, 0, 0]
    assert all(len(i["series"][0]["v"]) == 800 and None not in i["series"][0]["v"] for i in got["ind"])
    whole = list(EMA(200, input_values=[r[4] for r in rows]))[-800:]
    assert max(abs(a - b) for a, b in zip(ema["series"][0]["v"], whole)) < 0.02     # against all 3,900
    assert sma["series"][0]["v"][-1] == pytest.approx(sum(r[4] for r in rows[-400:]) / 400, abs=1e-4)
    today = answer(rows[-390:], "vwap")
    assert vwap["series"][0]["v"][-390:] == today["ind"][0]["series"][0]["v"]


def test_what_is_settled_is_counted_from_the_first_candle_sent():
    assert answer(ten_days(), "macd:12:200:200")["ind"][0]["from"] == 421      # settled at 1121 of the 1500


def test_a_missing_minute_moves_no_candle():
    rows = session(at(*DAY, 9, 30), WAVE[:20])
    del rows[10], rows[7]                                   # 09:40, a candle's own first minute, and 09:37
    got = answer(rows, minutes=5)
    assert got["t"] == [at(*DAY, 9, m) for m in (30, 35, 40, 45)]
    assert got["v"] == [500.0, 400.0, 400.0, 500.0] and got["o"][2] == WAVE[11]


@pytest.mark.parametrize("day", [(2026, 10, 30), (2026, 11, 2), (2026, 3, 6), (2026, 3, 9)])
def test_candles_count_from_the_new_york_open_across_a_clock_change(day):
    got = answer(session(at(*day, 9, 30), WAVE), minutes=15)
    assert got["t"][0] == at(*day, 9, 30) and got["t"][-1] == at(*day, 15, 45)


def test_a_half_day_ends_its_candles_early():
    got = answer(session(at(*HALF, 9, 30), WAVE[:210]), minutes=15)
    assert got["t"][-1] == at(*HALF, 12, 45) and got["end"] == at(*HALF, 13, 0)


@pytest.mark.parametrize("day, minutes, last, end", [
    (DAY, 1, (10, 7), (10, 8)), (DAY, 5, (10, 7), (10, 10)), (DAY, 60, (15, 40), (16, 0)),
    (HALF, 60, (12, 40), (13, 0)), ((2031, 3, 4), 60, (15, 40), (16, 30)),
    (HALF, 5, (13, 7), (13, 10))])
def test_the_answer_says_when_its_last_candle_ends(day, minutes, last, end):
    """The session's end comes first; in a year the calendar does not hold, only the candle's own length counts."""
    assert answer(session(at(*day, *last), [1.0]), minutes=minutes)["end"] == at(*day, *end)


def test_a_bar_that_is_not_a_number_is_left_out_and_the_answer_is_json():
    rows = session(at(*DAY, 9, 30), WAVE[:40])
    rows[5] = (*rows[5][:4], math.nan, 1.0)
    rows[6] = (*rows[6][:5], None)
    got = answer(rows, "ema:9,vwap,rsi:5")
    json.dumps(got, allow_nan=False)
    assert len(got["t"]) == 38 and got == answer(rows[:5] + rows[7:], "ema:9,vwap,rsi:5")


def test_no_bars_is_an_answer_too_and_an_error_stays_in_it():
    got = ci.answer({**doc([]), "error": "no permission"}, 5, ci.parse("ema:9,vwap,bb:20:2,macd:12:26:9,rsi:14"), full=False)
    assert got["error"] == "no permission" and got["t"] == [] and got["end"] is None and got["ts"] == 1.0
    assert all(s["v"] == [] for i in got["ind"] for s in i["series"])


# ── What can be asked ────────────────────────────────────────────────────────────────────────────────────────

ALL = "sma:20,ema:50,vwap,bb:20:2,rsi:14,macd:12:26:9"


def prepared(rows: list[tuple], minutes: int, *, ind: str = ALL, full: bool = False, **extra) -> ci.Chart:
    held = {k: column for k, column in doc(rows[:-1]).items() if k != "ts"}
    return ci.Chart(held, list(rows[-1]) if rows else [], minutes, ci.parse(ind), full=full, **extra)


@pytest.mark.parametrize("minutes", ci.SIZES)
@pytest.mark.parametrize("bars", [1, 2, 6, 40, 391, 1700])
@pytest.mark.parametrize("lost", [0, 7])
def test_a_prepared_chart_with_another_newest_bar_is_the_answer_of_all_bars(minutes, bars, lost):
    """What the door sends within a minute is, letter for letter, what it would send if it calculated everything."""
    days = [at(2026, 12, d, 9, 30) for d in (15, 16, 17, 18, 21)]
    rows = [row for k, day in enumerate(days) for row in session(day, [c + k for c in WAVE])][lost:lost + bars]
    for ind in (ALL, "sma:7,bb:9:2.5,rsi:3,macd:3:5:2"):
        chart = prepared(rows, minutes, ind=ind, full=True)
        for ts, move in ((2.0, 0.0), (3.5, 4.25), (4.0, -60.0)):
            t, o, h, l, c, _ = rows[-1]
            newest = (t, o + move / 8, max(h, c + move), min(l, c + move), c + move, 0.0 if move else 250.0)
            whole = ci.answer(doc([*rows[:-1], newest], ts), minutes, ci.parse(ind), full=True)
            assert chart.text(list(newest), ts) == json.dumps(whole, separators=(",", ":"))
        assert bool(chart.parts) == bool(whole["t"])
    assert {c.indicator.id for c in ci.parse(ALL)} == set(ci.INDICATORS)


def test_daily_candles_are_taken_as_they_are_and_keep_the_place_of_what_starts_again_each_day():
    days = [1_700_006_400 + 86_400 * i for i in range(1200)]                        # midnights in UTC
    rows = [(t, c, c + 1, c - 1, c, 10.0) for t, c in zip(days, WAVE * 4)]
    got = ci.daily(doc(rows), ci.parse("ema:200,vwap,sma:20"))
    assert got["tf"] == 1440 and got["end"] is None
    assert got["t"] == days[-800:] and got["c"] == [c for c in (WAVE * 4)[:1200]][-800:]
    ema, vwap, sma = got["ind"]
    assert sma["series"][0]["v"][-1] == pytest.approx(sum(got["c"][-20:]) / 20, abs=1e-4)
    assert ema["from"] == 199 + 461 - 400 and None not in ema["series"][0]["v"]     # 461 = ln 0.01 / ln (1 - 2 / 201)
    assert vwap["series"][0]["v"] == [None] * 800 and vwap["note"] == "only within a day"
    assert "note" not in ema and "note" not in sma


def test_a_prepared_chart_calculates_the_settled_part_once(monkeypatch):
    chart = prepared(session(at(*DAY, 9, 30), WAVE), 5)
    monkeypatch.setattr(ci, "answer", None)
    got = json.loads(chart.text([at(*DAY, 15, 59), 1.0, 99.0, 1.0, 2.0, 5.0], 9.0))
    assert got["h"][-1] == 99.0 and got["c"][-1] == 2.0 and got["ts"] == 9.0 and len(got["t"]) == 78


def test_a_newest_bar_that_is_not_a_number_is_left_out_of_a_prepared_chart_too():
    rows = session(at(*DAY, 9, 30), WAVE[:12])
    bad = [rows[-1][0], 1.0, 2.0, float("nan"), 1.0, 1.0]
    alone = ci.answer(doc(rows[:-1], 2.0), 5, ci.parse(ALL), full=False)
    assert json.loads(prepared(rows, 5).text(bad, 2.0)) == alone
    later = prepared([*rows[:-1], tuple(bad)], 5)
    assert json.loads(later.text(list(rows[-1]), 2.0)) == ci.answer(doc(rows, 2.0), 5, ci.parse(ALL), full=False)


def test_a_prepared_chart_without_bars_and_one_with_an_error():
    assert json.loads(prepared([], 5, error="162").text([], 3.0)) == ci.answer({**doc([], 3.0), "error": "162"}, 5, ci.parse(ALL), full=False)
    rows = session(at(*DAY, 9, 30), WAVE[:9])
    assert json.loads(prepared(rows, 1, error="162").text(list(rows[-1]), 3.0))["error"] == "162"


@pytest.mark.parametrize("bad, says", [
    ("foo:3", "no indicator"), ("ema", "ema:length"), ("ema:20:3", "ema:length"), ("vwap:1", "written as vwap"),
    ("ema:1", "2 to 400"), ("sma:401", "2 to 400"), ("ema:20.5", "steps of 1"), ("ema:020", "2 to 400"),
    ("ema:2.0", "2 to 400"), ("ema:٢٠", "2 to 400"), ("ema:-5", "2 to 400"), ("bb:20:2.3", "steps of 0.5"),
    ("macd:26:12:9", "under slow"), ("ema:20,ema:20", "twice"),
    ("sma:5,sma:6,sma:7,sma:8,sma:9", "at most 4"), ("rsi:2,rsi:3,rsi:4", "at most 2")])
def test_a_bad_choice_is_refused_in_words(bad, says):
    with pytest.raises(ValueError, match=says):
        ci.parse(bad)


def test_the_registry_describes_what_is_calculated():
    said = ci.registry()
    assert [i["id"] for i in said["indicators"]] == ["sma", "ema", "vwap", "bb", "rsi", "macd"]
    assert said["sizes"] == [1, 5, 15, 60] and said["day"] == 1440 and said["limits"] == {"price": 4, "own": 2}
    rows = session(at(*DAY, 9, 30), WAVE)
    for row in said["indicators"]:
        assert row["label"] and row["rule"] and row["presets"]
        for preset in row["presets"]:
            key = ":".join([row["id"], *(f"{v:g}" for v in preset)])
            entry, = answer(rows, key)["ind"]
            assert entry["key"] == key and entry["pane"] == row["pane"]
            assert [{"name": s["name"], "kind": s["kind"]} for s in entry["series"]] == row["series"]
            assert all(len(s["v"]) == len(rows) for s in entry["series"])


def test_the_module_needs_the_standard_library_and_the_calendar_only():
    """The door's image has no pandas."""
    import sys
    tree = ast.parse(Path(ci.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {f"{n.module}.{a.name}" if n.module == "revenuechaser.core" else n.module
              for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert {n for n in names if n.split(".")[0] not in sys.stdlib_module_names} == {"revenuechaser.core.calendar"}


def test_the_sample_the_web_and_the_phone_read_is_the_calculators_own():
    sample = json.loads((Path(__file__).resolve().parents[2] / "v2/web/src/live/bars.sample.json").read_text(encoding="utf-8"))
    asked = sample["request"]
    assert ci.answer(sample["document"], asked["tf"], ci.parse(asked["ind"]), full=False) == sample["answer"]
