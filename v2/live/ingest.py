"""``rc-live-ingest`` (#1763, plan section 4 rules 1-3, 6, 9): one process owns the market-data lines and keeps the
latest quote per symbol in Redis.

The loop calls ``Ingest.step(now)`` about once a second. Each step:

1. **Connection.** While the source is down it tries again with a doubling backoff (1, 2, 4 ... 60 s), so the
   Gateway's daily restart is survived without a manual step and the whole set is re-subscribed within 5 min (A14).
   Meanwhile ``feed.state`` is ``down`` and ``feed.since`` says since when.
2. **Symbol set.** The wanted symbols are the members of ``<p>:want`` (a sorted set, symbol -> last time a client
   needed it; the door writes it, #1764) seen in the last ``RELEASE_S``. A symbol is released 60 s after nothing needs
   it; the set changes only when a list or a board is opened, never per scrolled row. At most ``MAX_LINES``; the rest
   are named in ``feed.not_live`` as over the cap and get a line when one frees up.
3. **Errors.** A line-limit (101) or pacing (100) error, or any other refusal of one symbol, is recorded in
   ``feed.last_error`` and ``feed.not_live`` and is **not retried** while the symbol stays wanted (A15): no loop.
   1100 / 2103 (connectivity or market-data farm lost) mark the feed down; 1101 (restored, data lost) re-subscribes
   every line; 1102 / 2104 mark it up again.
4. **Quotes.** Only a value that moved is written: ``<p>:quote:<sym>`` = ``{last, bid, ask, vol, ts, seq}`` with a
   TTL, ``seq`` from ``<p>:quote:seq``, and ``<p>:quote:changed`` (symbol -> seq) so the door can answer
   ``?since=<seq>`` with the changed quotes only. ``ts`` is the ingest's receipt time (IBKR gives no exchange time for
   a snapshot; A6 measures from it).
5. **Heartbeat.** ``feed.heartbeat`` = now. Stale comes from the feed, never from a quiet symbol (A8): see
   ``feed_status``.

Nothing is written to a store. Redis keeps latest values only, no history and no pub/sub.
"""
from __future__ import annotations

import json
from typing import Protocol

MAX_LINES = 90               # of IBKR's 100 default lines; 10 stay for TWS (avo's answer Q1 = A)
RELEASE_S = 60               # a symbol nobody needed for this long gives its line back
STALE_S = 5                  # a heartbeat older than this means the ingest itself stopped (A8)
BACKOFF_MAX_S = 60           # 1+2+4+...+60 keeps a reconnect well inside A14's 5 min once the Gateway is back
QUOTE_TTL_S = 4 * 24 * 3600  # long enough to show Friday's last quote, marked closed, on Monday morning
QUOTE_FIELDS = ("last", "bid", "ask", "vol")
LIMIT_CODES = {100, 101}     # pacing, max number of tickers
DOWN_CODES = {1100, 2103}    # connectivity lost, market data farm broken
UP_CODES = {1102, 2104}      # restored with data kept, market data farm OK
DATA_LOST = 1101             # restored, but the Gateway forgot every subscription


class Source(Protocol):
    def connect(self) -> None: ...
    def close(self) -> None: ...
    def subscribe(self, sym: str) -> None: ...
    def unsubscribe(self, sym: str) -> None: ...
    def poll(self) -> list[tuple]: ...


def feed_status(feed: dict, now: float) -> str:
    """``live``, ``down`` or ``stale`` for a ``<p>:feed`` hash. A quiet symbol never makes the feed stale."""
    if not feed or feed.get("state") != "up":
        return "down"
    if now - float(feed.get("heartbeat") or 0) > STALE_S:
        return "stale"
    return "live"


class Ingest:
    def __init__(self, source: Source, r, *, prefix: str = "rc"):
        self.source, self.r, self.p = source, r, prefix
        self.connected = False
        self.state, self.since = "down", None
        self.last_error = ""
        self.next_try, self.backoff = 0.0, 1.0
        self.subscribed: set[str] = set()
        self.refused: dict[str, str] = {}
        self.over_cap: list[str] = []
        self.last: dict[str, dict] = {}

    # ── state ──
    def _down(self, now: float, why: str) -> None:
        if self.state != "down":
            self.state, self.since = "down", now
        self.last_error = why

    def _up(self, now: float) -> None:
        if self.state != "up":
            self.state, self.since = "up", now

    def _lost(self, now: float, why: str) -> None:
        self.connected = False
        self.subscribed.clear()
        self._down(now, why)
        self.next_try = now + self.backoff
        self.backoff = min(self.backoff * 2, BACKOFF_MAX_S)

    # ── one step ──
    def step(self, now: float) -> None:
        if not self.connected and now >= self.next_try:
            try:
                self.source.connect()
            except Exception as e:  # any failure to connect is the same "down, try later"
                self._lost(now, f"connect: {e}")
            else:
                self.connected, self.backoff = True, 1.0
                self._up(now)
        if self.connected:
            self._sync(now)
            self._events(now)
        self._write_feed(now)

    def _wanted(self, now: float) -> set[str]:
        key = f"{self.p}:want"
        self.r.zremrangebyscore(key, "-inf", f"({now - RELEASE_S}")
        return set(self.r.zrangebyscore(key, now - RELEASE_S, "+inf"))

    def _sync(self, now: float) -> None:
        wanted = self._wanted(now)
        for sym in sorted(self.subscribed - wanted):
            self.source.unsubscribe(sym)
            self.subscribed.discard(sym)
        self.refused = {s: why for s, why in self.refused.items() if s in wanted}
        new = sorted(wanted - self.subscribed - self.refused.keys())
        room = max(MAX_LINES - len(self.subscribed), 0)
        for sym in new[:room]:
            self.source.subscribe(sym)
            self.subscribed.add(sym)
        self.over_cap = new[room:]

    def _events(self, now: float) -> None:
        for ev in self.source.poll():
            kind = ev[0]
            if kind == "dropped":
                self._lost(now, f"dropped: {ev[1]}")
                return
            if kind == "quote":
                _, sym, fields = ev
                if sym in self.subscribed:
                    self._quote(sym, fields, now)
            elif kind == "error":
                _, sym, code, text = ev
                if code in DOWN_CODES:
                    self._down(now, f"{code} {text}")
                elif code in UP_CODES:
                    self._up(now)
                elif code == DATA_LOST:
                    for s in sorted(self.subscribed):
                        self.source.subscribe(s)
                    self._up(now)
                elif sym:
                    self.subscribed.discard(sym)
                    self.refused[sym] = f"{code} {text}"
                    self.last_error = f"{sym}: {code} {text}"
                elif not 2100 <= code < 2200:  # farm notices other than 2103/2104 are not errors
                    self.last_error = f"{code} {text}"

    def _quote(self, sym: str, fields: dict, now: float) -> None:
        old = self.last.get(sym, {})
        moved = {k: v for k, v in fields.items() if k in QUOTE_FIELDS and old.get(k) != v}
        if not moved:
            return
        self.last[sym] = {**old, **moved}
        seq = self.r.incr(f"{self.p}:quote:seq")
        key = f"{self.p}:quote:{sym}"
        pipe = self.r.pipeline()
        pipe.hset(key, mapping={**self.last[sym], "ts": now, "seq": seq})
        pipe.expire(key, QUOTE_TTL_S)
        pipe.zadd(f"{self.p}:quote:changed", {sym: seq})
        pipe.expire(f"{self.p}:quote:changed", QUOTE_TTL_S)
        pipe.execute()

    def _write_feed(self, now: float) -> None:
        not_live = {**self.refused, **{s: f"over the {MAX_LINES}-line cap" for s in self.over_cap}}
        self.r.hset(f"{self.p}:feed", mapping={
            "state": self.state, "since": self.since if self.since is not None else "",
            "lines_used": len(self.subscribed), "last_error": self.last_error,
            "heartbeat": now, "not_live": json.dumps(not_live, sort_keys=True)})
