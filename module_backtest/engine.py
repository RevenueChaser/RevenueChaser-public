"""Try rules on the panel (#2325): what they bought, day by day, against the whole list bought on the same days.

A signal at the close of day d is bought at the close of d+1 and held a fixed number of sessions. The purchases of one
day are a cohort with equal stakes; its comparison is a cohort of every company on the list that day, held as long. A
company whose conditions still hold the day before its sale is kept for another round: it is brought back to one stake
and only that difference is a trade. Inside a round nothing is rebalanced. Prices run on through days without a trade, and a company whose closes stop stays as cash.

Three versions run side by side on the same purchases: ``main``; ``raw``, with the unmirrored price steps left in; and
``harsh``, with :data:`HARSH` for each company whose ending nobody knows.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from pathlib import Path

import duckdb
import numpy as np

from . import panel as _panel
from . import rules as _rules
from .costs import EDGES

HARSH = -0.30                      # Shumway (1997), the mean return on a delisting for cause
MAIN, RAW, LOSS = 0, 1, 2
VERSION = 3                        # 3: a sale pays what a trade in the company costs on that day

#: (the evening before's columns, companies of its list that can be bought today, today's session) -> companies to buy
Picker = Callable[[dict, np.ndarray, int], np.ndarray]
#: (company values, whether the day is in the first half of the years) -> cost of one trade as a share of the stake
Costs = Callable[[np.ndarray, bool], np.ndarray]


class Panel:
    """The files ``panel.write`` made. Refuses another version and any day of the closed years."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.facts = json.loads((self.folder / "panel.json").read_text(encoding="utf-8"))
        if self.facts["version"] != _panel.VERSION:
            raise _panel.PanelError(f"panel version {self.facts['version']}, this code reads {_panel.VERSION}")
        self.con = duckdb.connect()
        self.con.execute("SET memory_limit = '1GB'; SET threads = 2")
        days = self.con.execute(f"SELECT d FROM '{self.folder / 'sessions.parquet'}' ORDER BY pos").fetchall()
        self.days: list[date] = [d for (d,) in days]
        if self.days[-1].year > _panel.LAST_YEAR:
            raise _panel.PanelError(f"the panel holds {self.days[-1]}, a day our own tests keep closed")
        self.size = self.con.execute(f"SELECT count(*) FROM '{self.folder / 'ids.parquet'}'").fetchone()[0]
        self.endings = self.con.execute(f"SELECT sid, pos, delret, delactiontype FROM '{self.folder / 'endings.parquet'}'").fetchnumpy()
        years = np.array([d.year for d in self.days])
        self.span = {y: (int(np.argmax(years == y)), int((years == y).sum())) for y in range(_panel.FIRST_RULE_YEAR, _panel.LAST_YEAR + 1)
                     if (years == y).any()}

    def year(self, year: int, columns) -> dict[str, np.ndarray]:
        """Each column of a year as sessions x companies; NaN (False) where a company has no row."""
        first, n = self.span[year]
        got = self.con.execute(f"SELECT pos, sid, {', '.join(columns)} FROM '{self.folder / f'year={year}.parquet'}'").fetchnumpy()
        at = (np.asarray(got["pos"]) - first, np.asarray(got["sid"]))
        out = {}
        for c in columns:
            flag = c in ("listed", "traded")
            x = np.full((n, self.size), False if flag else np.nan, dtype=bool if flag else np.float32)
            x[at] = got[c] if flag else np.ma.filled(np.ma.asarray(got[c], dtype=np.float32), np.nan)
            out[c] = x
        return out


def _run_on(x: np.ndarray, before: np.ndarray) -> np.ndarray:
    """``x`` with each gap filled by the last value, starting from ``before``."""
    last = before
    for row in x:
        gap = np.isnan(row)
        row[gap] = last[gap]
        last = row
    return x


@dataclass
class Book:
    """One rule's purchases, added up by day."""
    pick: Picker
    days: int
    size: int
    gain: np.ndarray = field(init=False)
    base: np.ndarray = field(init=False)
    list_gain: np.ndarray = field(init=False)
    list_base: np.ndarray = field(init=False)
    cost: np.ndarray = field(init=False)
    held: np.ndarray = field(init=False)
    free_at: np.ndarray = field(init=False)
    worth: np.ndarray = field(init=False)
    rate: np.ndarray = field(init=False)
    counts_skipped: bool = True
    trades: int = 0
    rounds: int = 0
    small: int = 0                 # purchases in companies of the smallest size of the cost table, or of no known size
    skipped: int = 0               # chosen the evening before, no trade on the day
    left_out: int = 0              # company-days of the list whose window crosses a turn no split explains
    ended: int = 0
    ended_unknown: int = 0

    def __post_init__(self):
        for name in ("gain", "base", "list_gain", "list_base", "cost"):
            setattr(self, name, np.zeros((3, self.days)))
        self.held = np.zeros(self.days, dtype=np.int64)
        self.free_at = np.full(self.size, -1, dtype=np.int64)
        self.worth = np.zeros((3, self.size))             # what the running round is worth on the day it ends
        self.cash = np.zeros(self.size, dtype=bool)       # its closes stop before the round ends: nothing is left to sell
        self.seen = np.zeros(self.size, dtype=bool)

    def _settle(self, at: int, cost: Callable[[np.ndarray], np.ndarray], kept: np.ndarray) -> None:
        """The trades of the rounds that end on day ``at``: the whole sale, or for a company kept the way back to one stake,
        each at ``cost``, what a trade in the company costs that day."""
        due = np.flatnonzero(self.free_at == at)
        if len(due):
            trade = self.worth[:, due]
            stays = np.isin(due, kept)
            trade[:, stays] = np.abs(trade[:, stays] - 1)
            self.cost[:, at] += (trade * np.where(self.cash[due], 0.0, cost(due))).sum(axis=1)


def _cohort(book: Book, sids, at: int, hold: int, values, first: int, curve, cost, stop) -> None:
    """``sids`` bought at the close of session ``at``. ``values`` are the three price tables, their first row being
    session ``first``; ``curve`` is the list's cohort of the day, for one unit."""
    end = min(at + hold, book.days - 1)
    kept = book.free_at[sids] == at
    book._settle(at, cost, sids[kept])
    if not len(sids):
        return
    for v, table in enumerate(values):
        path = table[at - first:end - first + 1, sids] / table[at - first, sids]
        worth = path.sum(axis=1, dtype=np.float64)
        book.gain[v, at + 1:end + 1] += np.diff(worth)
        book.base[v, at + 1:end + 1] += worth[:-1]
        line = curve[v] * len(sids)
        book.list_gain[v, at + 1:end + 1] += np.diff(line)
        book.list_base[v, at + 1:end + 1] += line[:-1]
        book.cost[v, at + 1] += cost(sids[~kept]).sum()
        book.worth[v, sids] = path[-1]
    book.held[at + 1:end + 1] += len(sids)
    book.cash[sids] = stop[sids] < end
    book.free_at[sids] = end
    book.seen[sids] = True
    book.trades += int((~kept).sum())
    book.rounds += int(kept.sum())


def run(panel: Panel, pickers: list[Picker], hold: int, columns, costs: Costs) -> list[Book]:
    """Every picker's book for one holding time, in one pass over the years. The list's cohorts are worked out once a day
    and serve all of them."""
    books = [Book(p, len(panel.days), panel.size, counts_skipped=not getattr(p, "blind", False)) for p in pickers]
    ends, unknown = _ending_factors(panel)
    stop = np.full(panel.size, np.iinfo(np.int64).max)
    stop[panel.endings["sid"]] = panel.endings["pos"]
    prices, wanted = ("idx", "idx_raw", "bad"), sorted({"listed", "traded", "cap", *columns})
    years, last = sorted(panel.span), len(panel.days) - 1
    carry = {c: np.full(panel.size, np.nan, dtype=np.float32) for c in prices}
    ahead = panel.year(years[0], prices)
    evening: dict | None = None            # the last session's columns: the signals of the first purchase of a year
    size = np.full(panel.size, np.nan, dtype=np.float32)      # each company's value, the last one known the evening before
    for i, year in enumerate(years):
        first, n = panel.span[year]
        now, ahead = ahead, panel.year(years[i + 1], prices) if i + 1 < len(years) else None
        table = {c: _run_on(np.concatenate([now[c], ahead[c]]) if ahead else now[c], carry[c]) for c in prices}
        carry = {c: table[c][n - 1].copy() for c in prices}
        rows = panel.year(year, wanted)
        session = np.arange(first, first + len(table["idx"]))[:, None]
        after = session > stop
        main = np.where(after, table["idx"] * ends, table["idx"])
        values = (main, np.where(after, table["idx_raw"] * ends, table["idx_raw"]), np.where(after, main * unknown, main))
        for t in range(n):
            at = first + t
            if evening is not None and at < last:
                end = min(at + hold, last) - first
                trades = rows["traded"][t] & np.isfinite(table["idx"][t])
                can, cannot = evening["listed"] & trades, np.flatnonzero(evening["listed"] & ~trades)
                broken = can & (table["bad"][end] > table["bad"][t])
                can &= ~broken
                pool = np.flatnonzero(can)
                size = np.where(np.isfinite(evening["cap"]), evening["cap"], size)
                cost = partial(_cost, costs, size, year < _panel.HALF_YEAR)
                curve = None
                for book in books:
                    sids = book.pick(evening, pool, at)
                    busy = book.free_at[sids] > at
                    sids = sids[~busy]
                    if len(sids) and curve is None:
                        curve = [(v[t:end + 1, pool] / v[t, pool]).mean(axis=1, dtype=np.float64) for v in values]
                    book.small += int((~(size[sids] >= EDGES[0]) & (book.free_at[sids] != at)).sum())
                    _cohort(book, sids, at, hold, values, first, curve, cost, stop)
                    over = (stop[sids] >= at) & (stop[sids] < first + end)
                    book.ended += int(over.sum())
                    book.ended_unknown += int((over & (unknown[sids] != 1)).sum())
                    book.left_out += int(broken.sum())
                    if book.counts_skipped and len(cannot):
                        book.skipped += int((book.free_at[book.pick(evening, cannot, at)] <= at).sum())
            evening = {c: rows[c][t].copy() for c in wanted}
    size = np.where(np.isfinite(evening["cap"]), evening["cap"], size)
    for book in books:
        book._settle(last, partial(_cost, costs, size, years[-1] < _panel.HALF_YEAR), np.array([], dtype=np.int64))
    return books


def _cost(costs: Costs, size: np.ndarray, early: bool, sids: np.ndarray) -> np.ndarray:
    return costs(size[sids], early)


def _ending_factors(panel: Panel) -> tuple[np.ndarray, np.ndarray]:
    """What the last close is multiplied by when closes stop: CRSP's return, 1 where none is known; and the harsh
    version's extra factor where neither a return, a merger nor the same share on another line is known."""
    known, unknown = np.ones(panel.size, dtype=np.float32), np.ones(panel.size, dtype=np.float32)
    sid = np.asarray(panel.endings["sid"])
    ret = np.ma.filled(np.ma.asarray(panel.endings["delret"], dtype=np.float64), np.nan)
    why = np.ma.filled(np.ma.asarray(panel.endings["delactiontype"], dtype=object), None)
    has = np.isfinite(ret)
    known[sid[has]] = 1 + ret[has]
    unknown[sid[~has & (why != "MER") & (why != _panel.GOES_ON)]] = 1 + HARSH
    return known, unknown


def rule_picker(rule: _rules.Rule) -> Picker:
    def pick(evening, pool, at):
        ok = _rules.mask(rule, evening, evening["listed"])
        return pool[ok[pool]]
    return pick


def random_picker(per_day: int, seed: int) -> Picker:
    """``per_day`` companies of the list drawn without looking at anything: the self-check's useless rule."""
    rng = np.random.default_rng(seed)

    def pick(evening, pool, at):
        return np.sort(rng.choice(pool, min(per_day, len(pool)), replace=False))
    pick.blind = True              # a draw, not a condition: asking it twice would change it
    return pick


def monthly(book: Book, days: list[date], least: int = 10) -> dict:
    """Month by month: the rule after and before costs and the list, each version; only months in which every session has
    a holding and the mean number held is ``least`` or more."""
    month = np.array([d.year * 12 + d.month - 1 for d in days])
    with np.errstate(invalid="ignore", divide="ignore"):
        net = (book.gain - book.cost) / book.base
        gross = book.gain / book.base
        other = book.list_gain / book.list_base
    out: dict[str, list] = {"month": [], "net": [], "gross": [], "list": []}
    for m in np.unique(month):
        at = month == m
        if (book.held[at] > 0).all() and book.held[at].mean() >= least:
            out["month"].append(f"{m // 12}-{m % 12 + 1:02d}")
            for name, x in (("net", net), ("gross", gross), ("list", other)):
                out[name].append(np.prod(1 + x[:, at], axis=1) - 1)
    return {"month": out["month"], **{k: np.array(out[k]).reshape(-1, 3).T for k in ("net", "gross", "list")}}
