"""A scriptable stand-in for the IBKR Gateway: the ingest's tests drive it, so no socket is ever opened.

It speaks the same small interface the ingest needs from any source (``ingest.Source``): connect, subscribe,
unsubscribe, poll for events. A test pushes events with ``push``, kills the connection with ``drop``, keeps the
Gateway down with ``down = True`` (its daily restart), and caps the lines with ``max_lines`` (IBKR answers 101 past
the cap). The events are the ones ``ingest.Ingest.step`` reads: ``("quote", sym, fields)``, ``("error", sym | None,
code, text)`` and ``("dropped", text)``.
"""
from __future__ import annotations


class FakeSource:
    def __init__(self, *, max_lines: int = 100):
        self.max_lines = max_lines
        self.down = False             # the Gateway is restarting: connect() fails
        self.connected = False
        self.subscribed: set[str] = set()
        self.connects = 0
        self.subscribe_calls = 0
        self._events: list[tuple] = []

    def connect(self) -> None:
        if self.down:
            raise ConnectionError("gateway not listening")
        self.connected = True
        self.connects += 1
        self.subscribed.clear()       # a new session has no subscriptions, as on the Gateway

    def close(self) -> None:
        self.connected = False
        self.subscribed.clear()

    def subscribe(self, sym: str) -> None:
        self.subscribe_calls += 1
        if len(self.subscribed) >= self.max_lines:
            self._events.append(("error", sym, 101, "Max number of tickers has been reached"))
            return
        self.subscribed.add(sym)

    def unsubscribe(self, sym: str) -> None:
        self.subscribed.discard(sym)

    def poll(self) -> list[tuple]:
        out, self._events = self._events, []
        return out

    # The test's levers.
    def push(self, *events: tuple) -> None:
        self._events.extend(events)

    def drop(self, text: str = "connection reset") -> None:
        self.connected = False
        self.subscribed.clear()
        self._events.append(("dropped", text))
