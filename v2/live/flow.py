"""Live option flow of the ticker avo opened (#1684; claude-coordinator
``repos/revenuechaser/_V2plan/plans/2026-12-22_2200_claude-b_live-option-flow-plan.md``).

Per contract: the day's volume and premium and those of this minute and the four before it, with the part that traded above and
below the bid/ask midpoint. The day's premium is IBKR's volume x VWAP; ``seen`` is the part that traded since the panel
was opened, for a contract without a VWAP. It is **not a tape**: one RTVolume update folds the trades of about 100 ms, so there are no
single prints, sweeps or blocks, and the side is an estimate (the midpoint rule agreed with UW's tag on 96 % of matched
prints, Test 8, 2 Dec 2026).

One ticker at a time, ``MAX_FLOW`` contracts near the money, chosen from the stored contract list: IBKR is never asked
for a chain here. An index (``ibkr_tws.INDEXES``) has no live price on this account (354), so its first strikes come from
the price IBKR sends 15 minutes late and the later ones from the options themselves (``_level``). The last level stands
before the late price while it is the newer of the two. The ingest gives the lines and passes the ticks; this module opens
no socket and no store.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from statistics import median
from typing import Callable

from revenuechaser.core.providers import ibkr_tws as tws

EXPIRIES, STRIKES = 4, 10    # the nearest of each, calls and puts
MAX_FLOW = EXPIRIES * STRIKES * 2
RECENTER_STRIKES, RECENTER_S = 2, 60   # a new choice only when the price moved this far, and not more often
LATE_RETRY_S, LATE_RETRY_MAX_S = 5, 60  # an index's late price refused once (354, 26 Dec 2026) came on a later try
LATE_BY_S = 15 * 60          # how old the late price is when it comes
WINDOW_MIN = 5
WRITE_EVERY_S = 1
FLOW_TTL_S = 4 * 24 * 3600


def listed(sym: str) -> list[tws.OptionContract]:
    """Every contract of ``sym`` in the stored list. An adjusted class is left out: a digit in its name
    (2NVDA, B1SPY; IBKR gives most of them the multiplier 100 too) or another multiplier."""
    name = tws.contract_for(sym).symbol
    with open(tws.contracts_file(), newline="") as f:
        return [tws.OptionContract(int(r["conId"]), r["symbol"], r["expiry"], float(r["strike"]), r["right"],
                                   r.get("tradingClass") or "")
                for r in csv.DictReader(f) if r["symbol"] == name and (r.get("multiplier") or "100") == "100"
                and not any(ch.isdigit() for ch in r.get("tradingClass") or "")]


def _nearest(strikes: list[float], spot: float) -> int:
    return min(range(len(strikes)), key=lambda i: abs(strikes[i] - spot))


def pick(rows: list[tws.OptionContract], spot: float, today: date, strikes: int = STRIKES) -> dict[int, tws.OptionContract]:
    """The ``strikes`` strikes nearest ``spot`` of the ``EXPIRIES`` nearest expiries that have not passed."""
    by_expiry: dict[str, list[tws.OptionContract]] = {}
    for c in rows:
        if c.expiry >= today.strftime("%Y%m%d"):
            by_expiry.setdefault(c.expiry, []).append(c)
    out = {}
    for expiry in sorted(by_expiry)[:EXPIRIES]:
        near = sorted({c.strike for c in by_expiry[expiry]}, key=lambda k: (abs(k - spot), k))[:strikes]
        # SPX lists a monthly and a weekly class on one day. A strike is shown once, from the weekly (SPXW): the
        # monthly settles in the morning.
        for c in sorted(by_expiry[expiry], key=lambda c: c.trading_class):
            if c.strike in near:
                out[(expiry, c.strike, c.right)] = c
    return {c.con_id: c for _, c in sorted(out.items())}


class _Contract:
    """One contract's figures. ``minutes``: minute -> [volume, premium, premium above, premium below the midpoint]."""

    def __init__(self) -> None:
        self.quote: dict[str, float] = {}
        self.total: float | None = None
        self.premium: float | None = None
        self.seen = 0.0
        self.minutes: dict[int, list[float]] = {}

    def trade(self, price: float | None, size: float | None, at_ms: int, total: float, vwap: float | None) -> None:
        if total == self.total:
            return                           # sent again; a lower total is a new day's or a cancelled trade's: counted
        self.total = total
        if vwap:
            self.premium = total * vwap * 100
        if not price or not size:
            return
        self.quote["last"] = price
        row = self.minutes.setdefault(at_ms // 60_000, [0.0, 0.0, 0.0, 0.0])
        premium = price * size * 100
        row[0] += size
        row[1] += premium
        self.seen += premium
        bid, ask = self.quote.get("bid"), self.quote.get("ask")
        if bid and ask:
            middle = (bid + ask) / 2
            row[2] += premium if price > middle else 0
            row[3] += premium if price < middle else 0

    def row(self, now: float) -> dict:
        first = int(now // 60) - WINDOW_MIN + 1
        self.minutes = {m: v for m, v in self.minutes.items() if m >= first}
        volume, premium, above, below = (sum(v[i] for v in self.minutes.values()) for i in range(4))
        return {**{k: self.quote.get(k) for k in ("bid", "ask", "last")},
                "vol": self.total if self.total is not None else self.quote.get("vol"), "prem": self.premium, "seen": self.seen,
                "vol5": volume, "prem5": premium, "above5": above, "below5": below}


class OptionFlow:
    """What the ingest asks: ``choose`` the contracts to hold, take a ``tick`` or a ``refuse``, ``write`` the figures."""

    def __init__(self, want: Callable[[], str | None], is_open: Callable[[], bool], today: Callable[[], date],
                 contracts: Callable[[str], list[tws.OptionContract]] = listed):
        self.want, self.is_open, self.today, self.contracts = want, is_open, today, contracts
        self.shown: str | None = None      # whose key is in Redis
        self.swept = False
        self._start(None, None)

    def _start(self, sym: str | None, day: date | None) -> None:
        self.sym, self.day = sym, day
        self.rows: list[tws.OptionContract] = []
        self.chosen: dict[int, tws.OptionContract] = {}
        self.figures: dict[int, _Contract] = {}
        self.refused: dict[int, str] = {}
        self.delayed: set[int] = set()     # IBKR has only delayed figures for these, and they are not read
        self.strikes = STRIKES
        self.centre = self.chosen_at = 0.0
        self.spot: float | None = None
        self.late_price: dict[str, float] = {}   # an index's "last" and "close", 15 minutes late
        self.level: float | None = None    # where the index's options last put it, and when
        self.level_at = 0.0
        self.no_index = ""                 # why IBKR refused even that, and when it is asked again
        self.ask_index_at, self.index_wait = 0.0, LATE_RETRY_S
        self.since: float | None = None
        self.error = ""
        self.open = False
        self.written = float("-inf")
        self.closed_written = False

    def choose(self, now: float, quotes: dict[str, dict], room: int = MAX_FLOW) -> dict[int, tws.OptionContract]:
        """The contracts that should be on a line now, none while the option market is closed. ``room`` is how many lines
        they may take: under ``MAX_FLOW`` (price alerts hold the rest) every expiry shows fewer strikes."""
        sym, day = self.want(), self.today()
        if (sym, day) != (self.sym, self.day):
            self._start(sym, day)
            if sym is not None:
                try:
                    self.rows = self.contracts(sym)
                    self.error = "" if self.rows else f"no option list for {sym}"
                except Exception as e:  # a broken file closes the panel, never the lane
                    self.error = f"option list unreadable: {type(e).__name__}"
        if sym is None:
            return {}
        self.open = self.is_open()
        q = quotes.get(sym, {})
        if level := self._level():
            self.level, self.level_at = level, now
        elif now - self.level_at > LATE_BY_S:
            self.level = None
        self.spot = (q.get("last") or q.get("bid") or self.level or self.late_price.get("last") or self.late_price.get("close")
                     or self.spot)
        strikes = max(1, min(STRIKES, room // (EXPIRIES * 2)))
        if self.open and self.rows and self.spot and (not self.chosen or strikes != self.strikes or self._moved(now)):
            self.strikes = strikes
            self.chosen = pick(self.rows, self.spot, day, strikes)
            self.error = "" if self.chosen else f"the option list of {sym} has no expiry left"
            self.centre, self.chosen_at = self.spot, now
            self.since = self.since or now
            self.figures = {i: self.figures.get(i) or _Contract() for i in self.chosen}
            self.refused = {i: why for i, why in self.refused.items() if i in self.chosen}
            self.delayed &= self.chosen.keys()
        return {i: c for i, c in self.chosen.items() if i not in self.refused} if self.open else {}

    def index(self, now: float) -> str | None:
        """The opened ticker when it is an index whose late price is needed now."""
        return self.sym if self.sym in tws.INDEXES and self.open and self.rows and now >= self.ask_index_at else None

    def index_price(self, fields: dict[str, float]) -> None:
        self.late_price.update(fields)
        self.no_index, self.index_wait = "", LATE_RETRY_S      # answered: a later refusal starts from the short wait

    def refuse_index(self, why: str, now: float) -> None:
        self.no_index, self.ask_index_at = why, now + self.index_wait
        self.index_wait = min(self.index_wait * 2, LATE_RETRY_MAX_S)

    def _level(self) -> float | None:
        """Where an index's own live options put it: strike + call - put, the middle one of the nearest expiry. Index
        options are European, so the two sides differ by that alone. VIX options follow its future: their level, not VIX's."""
        if self.sym not in tws.INDEXES or not self.chosen:
            return None
        first = min(c.expiry for c in self.chosen.values())
        mids = {(c.strike, c.right): (q["bid"] + q["ask"]) / 2 for i, c in self.chosen.items()
                if c.expiry == first and (q := self.figures[i].quote).get("bid") and q.get("ask")}
        levels = [k + mid - mids[k, "P"] for (k, right), mid in mids.items() if right == "C" and (k, "P") in mids]
        return median(levels) if levels else None

    def _moved(self, now: float) -> bool:
        if now - self.chosen_at < RECENTER_S:
            return False
        first = min(c.expiry for c in self.chosen.values())
        strikes = sorted({c.strike for c in self.rows if c.expiry == first})
        return abs(_nearest(strikes, self.spot) - _nearest(strikes, self.centre)) >= RECENTER_STRIKES

    def tick(self, con_id: int, fields: dict) -> None:
        got = self.figures.get(con_id)
        if got is None:
            return
        if any(v is not None for v in fields.values()):      # "no buyer" also comes as a tick, without a value
            self.delayed.discard(con_id)
        if "trade" in fields:
            got.trade(*fields["trade"])
        else:
            got.quote.update(fields)

    def refuse(self, con_id: int, why: str) -> None:
        """Not asked again while this ticker's flow is open (A15), except on a new session (``new_session``)."""
        if con_id in self.chosen:
            self.refused[con_id] = why
            self.delayed.discard(con_id)

    def late(self, con_id: int) -> None:
        """IBKR answers with delayed figures only, until a live tick comes."""
        if con_id in self.chosen and con_id not in self.refused:
            self.delayed.add(con_id)

    def new_session(self) -> None:
        self.refused.clear()
        self.delayed.clear()
        self.no_index, self.ask_index_at, self.index_wait = "", 0.0, LATE_RETRY_S
        self.level, self.late_price = None, {}     # from before the outage, like the quotes: they place no strike any more
        for figures in self.figures.values():
            figures.quote.pop("bid", None)
            figures.quote.pop("ask", None)

    def write(self, r, prefix: str, now: float, *, live: bool) -> None:
        """``<p>:flow:<SYM>``, at most once a second while open and once more at the close; gone with the panel.
        Nothing while the feed is down (``live``): its ``ts`` then says how old the figures are.
        ``refused`` and ``delayed`` count contracts: the refused are not in ``contracts``, the delayed are, without
        figures."""
        if not self.swept:                 # an earlier process's figures would stay "open" for days
            self.swept = True
            for key in list(r.scan_iter(f"{prefix}:flow:*", count=5000)):
                r.delete(key)
        if self.shown not in (None, self.sym):
            r.delete(f"{prefix}:flow:{self.shown}")
        self.shown = self.sym
        if self.sym is None or not live or now - self.written < WRITE_EVERY_S:
            return
        if not self.open and self.closed_written:
            return
        self.written, self.closed_written = now, not self.open
        waiting = "" if self.spot or not self.open else self.no_index or f"no price for {self.sym} yet"
        all_refused = self.chosen and len(self.refused) == len(self.chosen)
        why = self.error or waiting or (next(iter(self.refused.values())) if all_refused else "")
        doc = {"ts": now, "spot": self.spot, "since": self.since, "open": self.open,
               "refused": len(self.refused), "delayed": len(self.delayed), "contracts": [
            {"id": i, "exp": c.expiry, "strike": c.strike, "right": c.right, **self.figures[i].row(now)}
            for i, c in self.chosen.items() if i not in self.refused], **({"error": why} if why else {})}
        r.set(f"{prefix}:flow:{self.sym}", json.dumps(doc), ex=FLOW_TTL_S)
