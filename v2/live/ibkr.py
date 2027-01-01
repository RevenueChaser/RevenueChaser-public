"""The real source of the live ingest (#1763): the IBKR Gateway through ``core/providers/ibkr_tws.py``'s client.

**Market data only**, like the client it uses: quotes (``reqMktData``) and 1-minute bars (``reqHistoricalData`` with
``keepUpToDate``), never an account, a position or an order.

- Every request is queued and sent from ``poll`` at most ``RATE`` a second after a burst of ``BURST``: IBKR allows 50
  messages a second and closes the session after three breaches, and a reconnect asks for 90 lines at once.
- ``poll`` reads for ``POLL_WINDOW_S`` by the clock, not until the socket is quiet: with 90 names it never is, and the
  ingest's heartbeat would go stale. A frame cut by the window stays in the client's buffer for the next poll.
- A price that is missing, negative or 0 is dropped, so "no bid now" never overwrites a real bid. Delayed ticks (66-68)
  are not read: a late price is never shown as live.
- The one place a late price is asked for is ``subscribe_late``: an index the account has no live price of. It comes as its
  own event, never as a quote. IBKR reads the market data type when it answers a request, not when it gets it: type 1
  sent right after the request gave 354 (26 Dec 2026). So nothing else is sent until that request is answered or cancelled.
- An answer for a request id no longer held (after a cancel) is dropped.

Framing read off ``ib_async`` 2.1.0: ``HISTORICAL_DATA`` (17) rows are ``date, open, high, low, close, volume, average,
count``; the live update of the newest bar (90, ``decoder.py`` ``historicalDataUpdate``) is ``[90, req id, count, date,
open, close, high, low, average, volume]``. ``formatDate`` 2 makes ``date`` epoch seconds. An option's trades come as a string tick
(46, ``wrapper.py`` ``_processRtVolumeTick``): ``[46, version, req id, 48, "price;size;ms;total;vwap;single"]``. Requests are not booked on the
spend ledger: that is a store write, and nothing here writes to a store (plan rule 9).
"""
from __future__ import annotations

import time
from collections import deque
from typing import Callable

from revenuechaser.core.providers import ibkr_tws as tws

CLIENT_ID = 96               # its own: 73-77 and 93-95 are other clients (326 refuses a repeat)
RATE, BURST = 30, 10         # at most 40 messages in any second, of IBKR's 50
POLL_WINDOW_S = 0.25
OPEN_TIMEOUT_S = 10.0
CANCEL_HISTORICAL_DATA, HISTORICAL_DATA_UPDATE = 25, "90"
TICK_STRING, TICK_RT_VOLUME, RT_VOLUME_GENERIC = "46", 48, "233"
ERRORS = {"quote": "error", "bars": "bar_error", "option": "option_error", "late": "late_error"}
PRICES = {tws.TICK_BID: "bid", tws.TICK_ASK: "ask", tws.TICK_LAST: "last"}
LATE_PRICES = {tws.TICK_LAST: "last", tws.TICK_CLOSE: "close", **tws.DELAYED_TICKS}
LATE_NOTICE = "10167"        # "Displaying delayed market data": it comes before the first late tick
LATE_ANSWER_S = 3.0          # the first late tick came 1.0 to 1.3 s after the request (26 Dec 2026)


class IbkrSource:
    def __init__(self, host: str, port: int, *, clock: Callable[[], float] = time.monotonic):
        self.host, self.port, self.clock = host, port, clock
        self.client: tws.TWSClient | None = None
        self.next_id = 1
        self._forget()

    def _forget(self) -> None:
        self.held: dict[int, tuple[str, str | int]] = {}      # request id -> (kind, symbol or contract id)
        self.ids: dict[tuple[str, str | int], int] = {}
        self.queue: deque[bytes | tuple[int, bytes, bytes]] = deque()   # a tuple is a late request, see ``subscribe_late``
        self.waiting: tuple[int, float] | None = None         # (request id, until when)
        self.tokens, self.refilled = float(BURST), self.clock()

    # ── ingest.Source ──
    def connect(self) -> None:
        self.close()
        client = tws.TWSClient(self.host, self.port, client_id=CLIENT_ID, timeout=OPEN_TIMEOUT_S)
        client.open()
        self.client = client

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        self._forget()

    def subscribe(self, sym: str) -> None:
        self._ask("quote", sym, tws.contract_for(sym), lambda rid, c: (tws.REQ_MKT_DATA, 11, rid, *c.fields(), False, "", False, False, ""))

    def unsubscribe(self, sym: str) -> None:
        self._cancel("quote", sym)

    def subscribe_late(self, sym: str) -> None:
        """The price 15 minutes late. ``_send_due`` goes back to live before it sends any other request. One entry of the
        queue holds the id, the change to late prices and the request: they are sent together or not at all."""
        self._ask("late", sym, tws.contract_for(sym), lambda rid, c: (tws.REQ_MKT_DATA, 11, rid, *c.fields(), False, "", False, False, ""))
        request = self.queue.pop()
        self.queue.append((self.ids[("late", sym)], tws.encode(tws.REQ_MARKET_DATA_TYPE, 1, tws.DELAYED), request))

    def unsubscribe_late(self, sym: str) -> None:
        self._cancel("late", sym)

    def subscribe_bars(self, sym: str) -> None:
        self._ask("bars", sym, tws.contract_for(sym), lambda rid, c: (
            tws.REQ_HISTORICAL_DATA, rid, *c.fields(), False, "", "1 min", "10 D", True, "TRADES", 2, True, ""))

    def unsubscribe_bars(self, sym: str) -> None:
        self._cancel("bars", sym)

    def subscribe_option(self, contract: tws.OptionContract) -> None:
        """Bid, ask and RTVolume of one contract on one line; its contract id is known, so nothing is looked up."""
        self._ask("option", contract.con_id, contract, lambda rid, c: (
            tws.REQ_MKT_DATA, 11, rid, *c.fields(), False, RT_VOLUME_GENERIC, False, False, ""))

    def unsubscribe_option(self, con_id: int) -> None:
        self._cancel("option", con_id)

    def poll(self) -> list[tuple]:
        opening, self.client.opening = self.client.opening, []     # a farm may be reported broken during connect
        out = [event for fields in opening if (event := self._event(fields)) is not None]
        end = self.clock() + POLL_WINDOW_S
        try:
            while (left := end - self.clock()) > 0:
                self._send_due()
                self.client._sock.settimeout(max(min(left, 1 / RATE) if self.queue else left, 0.001))
                try:
                    fields = self.client._read()
                except tws.TWSError as e:
                    if isinstance(e.__cause__, TimeoutError):      # quiet, not gone
                        continue
                    raise
                event = self._event(fields)
                if event is not None:
                    out.append(event)
        except tws.TWSError as e:
            self.close()
            out.append(("dropped", str(e)))
        return out

    # ── requests ──
    def _ask(self, kind: str, sym: str | int, contract, message: Callable[[int, object], tuple]) -> None:
        self._cancel(kind, sym)                          # asked again: the old request must not keep a second line
        rid, self.next_id = self.next_id, self.next_id + 1
        self.held[rid] = (kind, sym)
        self.ids[(kind, sym)] = rid
        self.queue.append(tws.encode(*message(rid, contract)))

    def _cancel(self, kind: str, sym: str | int) -> None:
        rid = self.ids.pop((kind, sym), None)
        if rid is None:
            return
        del self.held[rid]
        if kind == "late":
            unsent = next((m for m in self.queue if isinstance(m, tuple) and m[0] == rid), None)
            if unsent is not None:                       # IBKR never got it: nothing to cancel, nothing to wait for
                self.queue.remove(unsent)
                return
            if self.waiting is not None and self.waiting[0] == rid:
                self.waiting = (rid, 0.0)                # nobody wants the answer any more
        self.queue.append(tws.encode(CANCEL_HISTORICAL_DATA, 1, rid) if kind == "bars"
                          else tws.encode(tws.CANCEL_MKT_DATA, 2, rid))

    def _send_due(self) -> None:
        now = self.clock()
        if self.waiting is not None:
            if now < self.waiting[1]:
                return
            self.waiting = None
            self.queue.appendleft(tws.encode(tws.REQ_MARKET_DATA_TYPE, 1, tws.LIVE))
        self.tokens = min(BURST, self.tokens + (now - self.refilled) * RATE)
        self.refilled = now
        if self.queue and self.tokens >= 1:
            self.client._sock.settimeout(OPEN_TIMEOUT_S)     # the read's short timeout could cut a message in half
        while self.queue and self.tokens >= (2 if isinstance(self.queue[0], tuple) else 1):
            message = self.queue.popleft()
            if isinstance(message, tuple):
                rid, late_prices, request = message
                self.waiting = (rid, now + LATE_ANSWER_S)
                self.client._send(late_prices)
                self.client._send(request)
                self.tokens -= 2
                return
            self.client._send(message)
            self.tokens -= 1

    # ── answers ──
    def _event(self, f: list[str]) -> tuple | None:
        kind = f[0] if f else ""
        try:
            if self.waiting is not None and (kind == tws.TICK_PRICE or kind == tws.ERR_MSG and f[3] != LATE_NOTICE) \
                    and f[2] == str(self.waiting[0]):
                self.waiting = (self.waiting[0], 0.0)         # answered: ``_send_due`` goes back to live
            if kind == tws.ERR_MSG:
                code, text = int(f[3]), f[4]
                if f[2] in ("", "-1"):
                    return ("error", None, code, text)
                what, sym = self.held.get(int(f[2]), (None, ""))
                return what and (ERRORS[what], sym, code, text)
            if kind in (tws.TICK_PRICE, tws.TICK_SIZE):
                what, sym = self.held.get(int(f[2]), (None, ""))
                tick, value = int(f[3]), tws._number(f[4])
                if what == "option" and kind == tws.TICK_PRICE and tick in (tws.TICK_BID, tws.TICK_ASK) and not value:
                    return (what, sym, {PRICES[tick]: None})     # nobody bids: the old bid must not set a midpoint
                if not sym or value is None:
                    return None
                prices = LATE_PRICES if what == "late" else PRICES
                if kind == tws.TICK_PRICE and tick in prices and value > 0:
                    return (what, sym, {prices[tick]: value})
                if kind == tws.TICK_SIZE and tick == tws.TICK_VOLUME:
                    return (what, sym, {"vol": value})
            elif kind == TICK_STRING and int(f[2]) in self.held and int(f[3]) == TICK_RT_VOLUME:
                # price;size;time ms;day's volume;VWAP;one trade only. The price is empty after an off-market trade.
                price, size, at_ms, total, vwap, _single = f[4].split(";")
                if not total or not at_ms:
                    return None
                return ("option", self.held[int(f[2])][1], {"trade": (
                    tws._number(price), tws._number(size), int(at_ms), float(total), tws._number(vwap))})
            elif kind == tws.HISTORICAL_DATA and int(f[1]) in self.held:
                rows = [_row(*f[i:i + 6]) for i in range(5, 5 + 8 * int(f[4]), 8)]
                return ("bars", self.held[int(f[1])][1], rows)
            elif kind == HISTORICAL_DATA_UPDATE and int(f[1]) in self.held:
                t, o, c, h, lo, _average, v = f[3:10]
                return ("bars", self.held[int(f[1])][1], [_row(t, o, h, lo, c, v)])
        except (ValueError, IndexError, TypeError) as e:     # one odd message is not the end of the feed
            return ("error", None, 0, f"unread message {kind}: {type(e).__name__}")
        return None


def _row(t: str, o: str, h: str, lo: str, c: str, v: str) -> tuple:
    return (int(t), float(o), float(h), float(lo), float(c), max(float(v), 0.0))
