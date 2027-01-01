"""The indicators of the v2 live chart (#1684, part three): bar sizes, formulas and the one registry of both.

The door (``v2/door/quotes.py``) calculates here and the web and the phone draw the numbers, so no client holds a
formula. The door's image has no pandas: this module needs the standard library and ``core.calendar`` only.
The rules in words, and how a Pine script becomes a row here: ``docs/v2/indicators.md``.

A bar document is a chart as the ingest knows it: columns ``t`` (the bar's start, epoch seconds), ``o h l c v``, plus
``ts``. ``answer`` calculates one; ``Chart`` gives the same answer again cheaply while only the newest bar moves.
"""
from __future__ import annotations

import json
import math
import re
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NamedTuple

from revenuechaser.core import calendar

SIZES = (1, 5, 15, 60)              # minutes a candle, folded from the stored 1-minute bars
DAY = 1440                          # a daily candle, read from the prices store by the dashboard (``app/daily_chart.py``)
WINDOW = 1500                       # stored bars a 1-minute chart is calculated over: EMA 200 is settled in all it sends
SENT = 800                          # the newest candles an answer carries; ten days of 5 minutes are 780
MAX_PER_PANE = {"price": 4, "own": 2}   # lines over the candles, and indicators in a pane of their own
SETTLED = 0.01                      # a recursive line is settled once its seed weighs less than this

Line = list[float | None]


class Bars(NamedTuple):
    t: list[int]
    o: list[float]
    h: list[float]
    l: list[float]
    c: list[float]
    v: list[float]


# ── Bars ─────────────────────────────────────────────────────────────────────────────────────────────────────

def read(doc: dict) -> Bars:
    """The document's bars. One with a number that is not finite is left out, like a minute that is not there."""
    columns = [doc[k] for k in "tohlcv"]
    if all(None not in column and math.isfinite(sum(column)) for column in columns):
        return Bars(*columns)
    kept = [row for row in zip(*columns) if all(x is not None and math.isfinite(x) for x in row)]
    return Bars(*map(list, zip(*kept))) if kept else Bars([], [], [], [], [], [])


def _opens(ts: list[int]) -> list[int]:
    """For each bar the 09:30 of its own New York day, so a clock change moves nothing."""
    out, start, end, opens = [], 0, 0, 0
    for t in ts:
        if not start <= t < end:
            day = datetime.fromtimestamp(t, calendar.NY).date()
            start, end, opens = (int(datetime.combine(d, at, tzinfo=calendar.NY).timestamp()) for d, at in (
                (day, datetime.min.time()), (day + timedelta(days=1), datetime.min.time()), (day, calendar.SESSION_OPEN)))
        out.append(opens)
    return out


def fold(bars: Bars, minutes: int, *, cut: bool = False) -> Bars:
    """Candles of ``minutes``, counted from 09:30; ``t`` is where a candle starts, also when its first minute is absent.

    ``cut``: the first day lost its first minutes, so a first candle that does not start with its own minute is dropped.
    """
    if minutes == 1:
        return bars
    size = minutes * 60
    starts = [opens + (t - opens) // size * size for t, opens in zip(bars.t, _opens(bars.t))]
    first = [i for i, start in enumerate(starts) if not i or start != starts[i - 1]]
    held = [slice(a, b) for a, b in zip(first, first[1:] + [len(starts)])]
    if cut and starts and bars.t[0] != starts[0]:
        del held[0]
    return Bars([starts[s.start] for s in held], [bars.o[s.start] for s in held], [max(bars.h[s]) for s in held],
                [min(bars.l[s]) for s in held], [bars.c[s.stop - 1] for s in held], [sum(bars.v[s]) for s in held])


def _end(t: int, minutes: int) -> int:
    """When the candle that starts at ``t`` ends: a last one ends with the session, at 13:00 on a half day."""
    end = t + minutes * 60
    try:
        close = int(calendar.market_close(datetime.fromtimestamp(t, calendar.NY).date()).timestamp())
    except ValueError:              # a day the calendar does not know: no guess
        return end
    return min(end, close) if t < close else end


# ── Formulas: each takes the candles, whether the first day is cut, and its parameters; it returns its lines and the
# index from which they are settled ───────────────────────────────────────────────────────────────────────────

def _settle(alpha: float) -> int:
    """Bars after the seed until the seed weighs less than ``SETTLED``."""
    return math.ceil(math.log(SETTLED) / math.log(1 - alpha))


def _mean(values: list[float], n: int) -> Line:
    return [None] * min(n - 1, len(values)) + [sum(values[i - n:i]) / n for i in range(n, len(values) + 1)]


def _smooth(values: list[float], n: int, alpha: float) -> Line:
    """Exponential: the first value is the mean of the first ``n``, then each step moves ``alpha`` of the way."""
    if len(values) < n:
        return [None] * len(values)
    last = sum(values[:n]) / n
    out: Line = [None] * (n - 1) + [last]
    for x in values[n:]:
        last += alpha * (x - last)
        out.append(last)
    return out


def _sma(bars: Bars, cut: bool, n: int) -> tuple[list[Line], int]:
    return [_mean(bars.c, n)], n - 1


def _ema(bars: Bars, cut: bool, n: int) -> tuple[list[Line], int]:
    alpha = 2 / (n + 1)
    return [_smooth(bars.c, n, alpha)], n - 1 + _settle(alpha)


def _vwap(bars: Bars, cut: bool) -> tuple[list[Line], int]:
    opens = _opens(bars.t)
    out, day, money, volume = [], 0, 0.0, 0.0
    for opened, h, l, c, v in zip(opens, bars.h, bars.l, bars.c, bars.v):
        if opened != day:
            day, money, volume = opened, 0.0, 0.0
        money += (h + l + c) / 3 * v
        volume += v
        out.append(money / volume if volume > 0 and not (cut and opened == opens[0]) else None)
    return [out], 0


def _bollinger(bars: Bars, cut: bool, n: int, k: float) -> tuple[list[Line], int]:
    basis = _mean(bars.c, n)
    # math.dist is the root of the summed squares, in C and without the cancellation of a running sum
    half = [None if m is None else k * math.dist(bars.c[i - n + 1:i + 1], [m] * n) / math.sqrt(n)
            for i, m in enumerate(basis)]
    return [basis, [None if m is None else m + d for m, d in zip(basis, half)],
            [None if m is None else m - d for m, d in zip(basis, half)]], n - 1


def _rsi(bars: Bars, cut: bool, n: int) -> tuple[list[Line], int]:
    moves = [b - a for a, b in zip(bars.c, bars.c[1:])]
    gains, losses = (_smooth([max(sign * m, 0.0) for m in moves], n, 1 / n) for sign in (1, -1))
    line = [None if g is None else 100.0 if x == 0 else 100 - 100 / (1 + g / x) for g, x in zip(gains, losses)]
    return [([None] + line)[:len(bars.c)]], n + _settle(1 / n)


def _macd(bars: Bars, cut: bool, fast: int, slow: int, signal: int) -> tuple[list[Line], int]:
    line = [None if b is None else a - b for a, b in zip(*(_ema(bars, cut, n)[0][0] for n in (fast, slow)))]
    known = [x for x in line if x is not None]
    average = [None] * (len(line) - len(known)) + _smooth(known, signal, 2 / (signal + 1))
    # the signal starts its own settling once the line has settled, or at its first value where that comes later
    settled = slow - 1 + max(_settle(2 / (slow + 1)), signal - 1) + _settle(2 / (signal + 1))
    return [line, average, [None if b is None else a - b for a, b in zip(line, average)]], settled


# ── Registry ─────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Param:
    name: str
    min: float
    max: float
    step: float = 1


@dataclass(frozen=True)
class Indicator:
    id: str
    label: str
    rule: str                                   # one sentence for the reader, shown under the chart
    calculate: Callable[..., tuple[list[Line], int]]
    presets: tuple[tuple[float, ...], ...]
    params: tuple[Param, ...] = ()
    pane: str = "price"                         # or "own"
    series: tuple[tuple[str, str], ...] = (("", "line"),)   # name, and "line", "dashed" or "hist"
    scale: tuple[float, float] | None = None    # a fixed range of its own pane
    guides: tuple[float, ...] = ()
    decimals: int = 4
    window: Callable[..., int] | None = None    # how many of the last candles decide its last value; None: all of them
    within_day: bool = False                    # starts again each day, so a daily candle has no value of it


_LENGTH = Param("length", 2, 400)
INDICATORS = {row.id: row for row in (
    Indicator("sma", "SMA", "mean of the last closes", _sma, ((20,), (50,), (200,)), (_LENGTH,), window=lambda n: n),
    Indicator("ema", "EMA", "exponential mean of the closes, seeded with their first mean", _ema,
              ((20,), (50,), (200,), (9,)), (_LENGTH,)),
    Indicator("vwap", "VWAP", "(high + low + close) / 3 of the candles shown, weighted by volume, from the start of each day", _vwap, ((),),
              within_day=True),
    Indicator("bb", "Bollinger", "mean of the last closes, and the deviation of the same closes above and below it",
              _bollinger, ((20, 2),), (_LENGTH, Param("deviations", 0.5, 4, 0.5)),
              series=(("basis", "dashed"), ("upper", "line"), ("lower", "line")), window=lambda n, k: n),
    Indicator("rsi", "RSI", "Wilder's mean gain against his mean loss, 0 to 100", _rsi, ((14,),),
              (Param("length", 2, 100),), pane="own", scale=(0, 100), guides=(30, 70)),
    Indicator("macd", "MACD", "fast EMA minus slow EMA, its own EMA as the signal, and their difference", _macd,
              ((12, 26, 9),), (Param("fast", 2, 200), Param("slow", 2, 200), Param("signal", 2, 200)), pane="own",
              series=(("MACD", "line"), ("signal", "dashed"), ("histogram", "hist")), guides=(0,), decimals=6),
)}


def registry() -> dict:
    """What a client builds its picker from, so a new row here needs no new client. ``day`` is a size too, and stands apart
    because it is asked elsewhere (``/api/live/v2/daily``): a client that does not know that would ask the door for it."""
    return {"sizes": list(SIZES), "day": DAY, "limits": MAX_PER_PANE, "indicators": [
        {"id": i.id, "label": i.label, "rule": i.rule, "pane": i.pane, "presets": [list(p) for p in i.presets],
         "params": [{"name": p.name, "min": p.min, "max": p.max, "step": p.step} for p in i.params],
         "series": [{"name": name, "kind": kind} for name, kind in i.series]} for i in INDICATORS.values()]}


class Choice(NamedTuple):
    key: str                    # as asked: "ema:20", "bb:20:2.5", "vwap"
    indicator: Indicator
    values: tuple[float, ...]


def parse(text: str) -> list[Choice]:
    """``ema:20,vwap,rsi:14``. Raises ``ValueError`` with the limit in words; never adjusts what was asked."""
    chosen: list[Choice] = []
    for key in filter(None, text.split(",")):
        name, *parts = key.split(":")
        row = INDICATORS.get(name)
        if row is None:
            raise ValueError(f"no indicator {name!r}: it is one of {', '.join(INDICATORS)}")
        if len(parts) != len(row.params):
            wants = ":".join([name, *(p.name for p in row.params)])
            raise ValueError(f"{key}: written as {wants}")
        for part, p in zip(parts, row.params):
            if not re.fullmatch(r"(0|[1-9][0-9]{0,3})(\.[1-9])?", part) or not p.min <= float(part) <= p.max \
                    or float(part) % p.step:
                raise ValueError(f"{key}: {p.name} is {p.min:g} to {p.max:g} in steps of {p.step:g}")
        values = tuple(float(x) if "." in x else int(x) for x in parts)
        if name == "macd" and values[0] >= values[1]:
            raise ValueError(f"{key}: fast must be under slow")
        if any(c.key == key for c in chosen):
            raise ValueError(f"{key} is asked twice")
        chosen.append(Choice(key, row, values))
    for pane, most in MAX_PER_PANE.items():
        if sum(c.indicator.pane == pane for c in chosen) > most:
            raise ValueError(f"at most {most} indicators in the {pane} pane" if pane == "price"
                             else f"at most {most} indicators with a pane of their own")
    return chosen


# ── The answer ───────────────────────────────────────────────────────────────────────────────────────────────

def _candles(doc: dict, minutes: int, full: bool) -> tuple[Bars, Bars, bool]:
    """The bars a chart is calculated over, their candles of ``minutes``, and whether the first day is cut."""
    if minutes == 1 and len(doc["t"]) > WINDOW:
        doc, full = {**doc, **{k: doc[k][-WINDOW:] for k in "tohlcv"}}, True
    stored = read(doc)
    cut = full and bool(stored.t) and stored.t[0] != _opens(stored.t[:1])[0]
    bars = fold(stored, minutes, cut=cut)
    # a cut day whose only candle was dropped is gone, and the day after it is whole
    return stored, bars, cut and bool(bars.t) and _opens(bars.t[:1]) == _opens(stored.t[:1])


def answer(doc: dict, minutes: int, chosen: list[Choice], *, full: bool) -> dict:
    """The document with its bars folded to ``minutes``, the newest ``SENT`` of them, and one entry per choice under ``ind``.

    ``full``: the ingest holds as many bars as it keeps, so older ones were dropped. Then a first day that does not
    start at 09:30 is a cut one: it has no VWAP and no part of a candle. Without it that day only traded late.
    """
    _, bars, cut = _candles(doc, minutes, full)
    early = max(0, len(bars.t) - SENT)          # calculated over, not sent
    out = {**doc, **{k: column[early:] for k, column in bars._asdict().items()}, "tf": minutes,
           "end": _end(bars.t[-1], minutes) if bars.t else None, "ind": []}
    for key, row, values in chosen:
        lines, settled = row.calculate(bars, cut, *values)
        entry = {"key": key, "label": " ".join([row.label, ", ".join(f"{v:g}" for v in values)]).strip(),
                 "pane": row.pane, "from": max(0, settled - early), "series": [
                     {"name": name, "kind": kind, "v": [None if x is None else round(x, row.decimals) for x in line[early:]]}
                     for (name, kind), line in zip(row.series, lines)]}
        if row.scale:
            entry["range"] = list(row.scale)
        if row.guides:
            entry["guides"] = list(row.guides)
        out["ind"].append(entry)
    return out


def daily(doc: dict, chosen: list[Choice]) -> dict:
    """``answer`` for candles that are whole sessions already. An indicator that starts again each day keeps its place, for
    the order is the colour, with no numbers and a ``note`` that says why."""
    out = answer(doc, 1, chosen, full=False) | {"tf": DAY, "end": None}
    for entry, choice in zip(out["ind"], chosen):
        if choice.indicator.within_day:
            entry["note"] = "only within a day"
            for series in entry["series"]:
                series["v"] = [None] * len(out["t"])
    return out


MARK = "\0"                                 # stands in a prepared text where a newest number goes


def _text(got: dict) -> str:
    return json.dumps(got, separators=(",", ":"), allow_nan=False)


class Chart:
    """The answer as JSON while only the newest bar moves, which is what happens within a minute.

    A formula looks back only, so another newest bar changes the last number of each column and nothing before it. The
    text of the rest is made once, here; ``text`` calculates the last numbers and puts them in their places. It
    changes nothing it holds, so two requests may use one chart at a time.
    """

    def __init__(self, held: dict, newest: list, minutes: int, chosen: list[Choice], *, full: bool, **extra: str):
        """``held``: the columns of all bars but the newest. ``newest``: that bar's t, o, h, l, c, v, or nothing."""
        self.held, self.extra, self.minutes, self.chosen, self.full = held, extra, minutes, chosen, full
        self.parts: list[str] = []
        doc = self._doc(newest, MARK)
        stored, bars, self.cut = _candles(doc, minutes, full)
        if not newest or stored.t[-1:] != newest[:1] or not bars.t:       # nothing to put a newest number in
            return
        self.running = Bars(*(column[bisect_left(stored.t, bars.t[-1]):-1] for column in stored))     # the last candle's
        self.before = Bars(*(column[:-1] for column in bars))
        out = answer(doc, minutes, chosen, full=full)
        for line in [out[k] for k in "tohlcv"] + [series["v"] for entry in out["ind"] for series in entry["series"]]:
            line[-1] = MARK
        self.parts = _text(out).split(_text(MARK))

    def _doc(self, newest: list, ts: float | str) -> dict:
        return {**{k: self.held[k] + newest[i:i + 1] for i, k in enumerate("tohlcv")}, "ts": ts, **self.extra}

    def text(self, newest: list, ts: float) -> str:
        """The answer with this newest bar, which starts at the same minute as the one the chart was made with."""
        if not self.parts or not all(x is not None and math.isfinite(x) for x in newest):
            return _text(answer(self._doc(newest, ts), self.minutes, self.chosen, full=self.full))
        candle = fold(Bars(*(column + [x] for column, x in zip(self.running, newest))), self.minutes)
        bars = Bars(*(column + x for column, x in zip(self.before, candle)))
        last = [x for x, in candle] + [ts]
        for _, row, values in self.chosen:
            seen = Bars(*(column[-row.window(*values):] for column in bars)) if row.window else bars
            last += [x if x is None else round(x, row.decimals) for *_, x in row.calculate(seen, self.cut, *values)[0]]
        return "".join(part + number for part, number in zip(self.parts, [*map(_text, last), ""], strict=True))
