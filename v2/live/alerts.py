"""avo's price alerts, checked on every live tick (RC-public #1238 step 17; the alerts themselves: ``core/alert_store.py``).

The ingest calls three things, each wrapped there so that a fault here never stops a price: ``symbols`` (the armed
tickers, wanted while New York trades even with no screen open), ``tick`` (a quote that moved) and ``step`` (once a loop).
None of them touches the store: one thread (``run``) reads the alerts every ``READ_EVERY_S`` and writes what fired,
because one store read may take seconds and the feed counts as stale after five.

- **When it fires.** Regular session only, once. ``last`` must be at or through the level, and one odd print is not
  enough: the bid (for "above"; the ask for "below") is within ``NEAR`` of the level, or a second trade agrees (a wide
  market), or there is no bid or ask at all and ``last`` stays there ``STANDS_S``.
- **After a pause** (the open, a restart, the feed back) nothing is judged on a held quote: the ticker must tick again first.
  Its first price then counts too, and the message says so.
- **Late source.** No live prices for ``LATE_S`` in the session with an alert armed: one message, and one when they are back.
  A ticker IBKR refuses gets one message as well.
- ``<p>:alerts`` is the copy the door serves: the newest messages, how many alerts are armed on which tickers, the session, and when it
  was written. The ops store is the truth; the copy is written again at every read.
"""
from __future__ import annotations

import json
import queue
import time
from datetime import datetime
from typing import Callable

from revenuechaser.core import alert_store, calendar

READ_EVERY_S = 15
RETRY_S = 5
NEAR = 0.005
STANDS_S = 10
LATE_S = 300
FAR = 0.4                # this far past the level at the firing: a split is likelier than the move
LINES_BEFORE_S = 60      # the lines are asked for a minute before the open
BY = "live prices"


def session(now: float) -> tuple[float, float]:
    """The regular session that is on or comes next, ``(open, close)`` in epoch seconds."""
    day = datetime.fromtimestamp(now, calendar.NY).date()
    if not calendar.is_trading_day(day) or now >= calendar.market_close(day).timestamp():
        day = calendar.next_trading_day(day)
    return datetime.combine(day, calendar.SESSION_OPEN, tzinfo=calendar.NY).timestamp(), calendar.market_close(day).timestamp()


class PriceAlerts:
    def __init__(self, r, *, prefix: str = "rc", session: Callable[[float], tuple[float, float]] = session):
        self.r, self.p, self.session = r, prefix, session
        self.armed: dict[str, list[dict]] = {}      # ticker -> its armed alerts; replaced whole by ``sync``
        self.out: queue.SimpleQueue = queue.SimpleQueue()
        self.sent: set[str] = set()                 # keys handed to the thread: never handed over twice
        self.unwritten: list[tuple[str, dict]] = []
        self.on = False                             # the session is on and prices come in
        self.closes = 0.0
        self.ticked: set[str] = set()               # tickers with a tick since prices (re)started
        self.unmet: set[str] = set()                # alerts seen not yet true since prices (re)started
        self.hits: dict[str, tuple[float, set]] = {}    # alert -> when ``last`` got to its level, the volumes seen since
        self.down_since: float | None = None
        self.outage: str | None = None              # the key of the "not watched" message that is still open
        self.loaded = False

    # ── called by the ingest ──
    def symbols(self, now: float) -> list[str]:
        if not self.armed:
            return []
        opens, closes = self.session(now)
        return list(self.armed) if opens - LINES_BEFORE_S <= now < closes else []

    def tick(self, sym: str, quote: dict, now: float) -> None:
        if not self.on or now >= self.closes:
            return
        self.ticked.add(sym)
        for alert in self.armed.get(sym, ()):
            self._look(alert, quote, now)

    def step(self, now: float, quotes: dict[str, dict], up: bool, why: str, refused: dict[str, str]) -> None:
        opens, closes = self.session(now)
        trading = opens <= now < closes
        self.on, self.closes = trading and up, closes
        if not self.on:
            self.ticked.clear()
            self.unmet.clear()
            self.hits.clear()
        if not trading:
            self.down_since = None
            return
        for sym, alerts in self.armed.items():
            if sym in refused:
                self._send(f"refused:{alert_store.fire_key(alerts[0])}", now, f"{sym} is not watched", refused[sym])
            elif sym in self.ticked and sym in quotes:
                for alert in alerts:
                    self._look(alert, quotes[sym], now)
        self._late(now, up, why)

    def _look(self, alert: dict, quote: dict, now: float) -> None:
        key, last, level, above = alert_store.fire_key(alert), quote.get("last"), alert["price"], alert["op"] == "above"
        if key in self.sent or not last:
            return
        if not alert_store.met(alert["op"], level, last):
            self.unmet.add(key)
            self.hits.pop(key, None)
            return
        (since, volumes), side = self.hits.setdefault(key, (now, set())), quote.get("bid" if above else "ask")
        volumes.add(quote.get("vol"))
        if side is None or side <= 0:
            sure = now - since >= STANDS_S
        else:       # three volumes: before the print, with it, and with the next trade, which would have moved ``last`` away
            sure = (side >= level * (1 - NEAR) if above else side <= level * (1 + NEAR)) or len(volumes) >= 3
        if not sure:
            return
        text = f"Last price {alert_store.money(last)}"
        if key not in self.unmet:
            text += ", already there at the first price after a pause"
        if abs(last / level - 1) > FAR:
            text += ". Far past your price: check for a split"
        self._send(key, now, alert_store.words(alert), text, alert=alert["id"], ticker=alert["ticker"], price=last,
                   note=alert.get("note", ""))

    def _late(self, now: float, up: bool, why: str) -> None:
        if up:
            self.down_since = None
            if self.outage:
                self._send(f"{self.outage}:back", now, "Price alerts are watched again", "Live prices are back")
                self.outage = None
        elif self.armed and self.loaded:
            self.down_since = self.down_since or now
            if self.outage is None and now - self.down_since >= LATE_S:
                self.outage = f"feed:{int(self.down_since)}"
                self._send(self.outage, now, "Price alerts are not watched",
                           f"No live prices for {LATE_S // 60} minutes: {why or 'no reason given'}")

    def _send(self, key: str, now: float, title: str, text: str, **more) -> None:
        if key not in self.sent:
            self.sent.add(key)
            self.out.put((key, {"title": title, "text": text, "at": now, **more}))

    # ── the thread ──
    def sync(self, now: float) -> None:
        """Write what fired, read the alerts, write the door's copy. What cannot be written stays for the next call."""
        while not self.out.empty():
            self.unwritten.append(self.out.get())
        firings = alert_store.fired()
        known = {f["key"] for f in firings}
        while self.unwritten:
            key, body = self.unwritten[0]
            if key not in known:
                alert_store.record(key, body, by=BY)
                firings.append({**body, "key": key})
            self.unwritten.pop(0)
        self.sent |= known                          # after a restart: what was said before is not said again
        if not self.loaded:
            feed = [f["key"] for f in firings if f["key"].startswith("feed:")]
            self.outage = feed[-1] if feed and not feed[-1].endswith(":back") else None
        armed: dict[str, list[dict]] = {}
        for alert in alert_store.alerts(firings):
            if alert["armed"]:
                armed.setdefault(alert["ticker"], []).append(alert)
        self.armed, self.loaded = armed, True
        opens, closes = self.session(now)
        self.r.set(f"{self.p}:alerts", json.dumps({
            "at": now, "armed": sum(map(len, armed.values())), "tickers": sorted(armed), "version": str(len(firings)), "open": opens, "close": closes,
            "events": alert_store.newest(firings)}, ensure_ascii=False))

    def run(self) -> None:
        """The thread's loop: at once when something fires, else every ``READ_EVERY_S``. It never ends."""
        said, wait = None, 0.0
        while True:
            try:
                self.unwritten.append(self.out.get(timeout=wait) if wait else self.out.get_nowait())
            except queue.Empty:
                pass
            try:
                self.sync(time.time())
                now_says, wait = "ok", READ_EVERY_S
            except Exception as e:       # the store away for a moment: the armed alerts stay in use
                now_says, wait = f"{type(e).__name__}: {e}", RETRY_S
            if now_says != said:
                said = now_says
                print(f"live alerts: {now_says}, {sum(map(len, self.armed.values()))} armed", flush=True)
