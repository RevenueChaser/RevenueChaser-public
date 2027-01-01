"""``rc-live-ingest`` (#1763, plan section 4 rules 1-3, 6, 9): one process owns the market-data lines and keeps the
latest quote per symbol in Redis.

The loop calls ``Ingest.step(now)`` about once a second. Each step:

1. **Connection.** While the source is down it tries again with a doubling backoff (1, 2, 4 ... 60 s), so the
   Gateway's daily restart is survived without a manual step and the whole set is re-subscribed within 5 min (A14).
   Meanwhile ``feed.state`` is ``down`` and ``feed.since`` says since when.
2. **Symbol set** (Brain, 6 Dec 2026 19:15: what the screens want; nobody opens DuckDB). Every
   ``SYMBOLS_EVERY_S`` the ingest calls ``symbols`` — in the real ingest ``wants.Wants``: the open watch lists and
   boards the door marked as ``<p>:want:*``, lists first, each in its own order — keeps the first ``MAX_LINES`` and
   writes the symbols on a line to ``<p>:symbols``, the set the door serves. A symbol is released ``RELEASE_S``
   after the first read that no longer names it; a client never allocates or frees a line, so scrolling cannot. Over
   the cap, a symbol is named in ``feed.not_live`` and gets a line when one frees up. No screen open: empty set.
3. **Errors.** A line-limit (101) or pacing (100) error, or any other refusal of one symbol, is recorded in
   ``feed.last_error`` and ``feed.not_live`` and is **not retried** while the symbol stays wanted (A15): no loop; a
   new session asks once more. A fault of the whole feed is not a refusal: the lines stay and the feed is down while
   any fault stands. 1100 is ended by 1102 or 1101 (which also re-subscribes every line), 2103 by the 2104 of the same
   farm, 10197 (avo is logged in to IBKR himself) by the first quote after the whole set was asked for again, which
   happens every ``COMPETING_RETRY_S``. A notice that never comes does not hold the feed down: ``SETTLE_S`` after the
   last fault any quote ends 1100, and a farm's fault ends once every line it may have frozen has quoted again. Those
   are the lines that quoted in the ``ACTIVE_S`` before it or never yet, or every line when there are none; a quote of
   another line proves nothing. Only the farms of US stocks count (``STOCK_FARMS``).
4. **Quotes.** Only a value that moved is written: ``<p>:quote:<sym>`` = ``{last, bid, ask, vol, ts, seq}`` with a
   TTL, ``seq`` from ``<p>:quote:seq``, and ``<p>:quote:changed`` (symbol -> seq) so the door can answer
   ``?since=<seq>`` with the changed quotes only. ``ts`` is the ingest's receipt time (IBKR gives no exchange time for
   a snapshot; A6 measures from it).
5. **Charts** (#1684). A ticker opened on its own (``charts``, newest first, at most ``MAX_CHARTS``)
   also has a stream of 1-minute bars, counted inside the same 90 lines. The hash ``<p>:chart:<sym>``,
   with the quote's TTL, holds ``held`` (all bars but the newest as column arrays ``{t, o, h, l, c, v}``, ``t`` in epoch
   seconds, 0.2 MB), ``at`` (which ``held`` it is), ``newest`` (that bar as a row, ``[]`` without one), ``ts`` and
   ``error``. While only the newest bar moves, only that is written; ``held`` and ``at`` come with a new minute or an
   answer to a request. ``ts`` is when the last bar data came: an
   ``error`` written on a drawn chart does not move it, so its clock stays old. A refused stream writes ``error``
   there, leaves the quote alone and is asked again after ``CHART_RETRY_S``, and so is a stream IBKR has not answered
   by then. No chart is repeated within ``CHART_REPEAT_S`` for a fault's end. While its history farm is broken (2105) an empty chart says so; 2106, or an answer to a request, ends that
   and asks for every silent chart once more. The key goes when the ticker has been closed for ``RELEASE_S``.
6. **Option flow** (#1684, ``flow.py``). One ticker's contracts, up to 80 lines, taken before the lists: while the
   panel is open the list keeps its first rows live and the rest are named in ``not_live``. No hold after it closes. An
   index takes one line more, for its late price (``flow.index``); that price reaches the flow alone.
7. **Price alerts** (#1238 step 17, ``alerts.py``). The armed tickers hold a line while New York trades, before anything a
   screen wants, and the option flow leaves them room. A fault of the alerts is printed and never stops a price.
8. **Heartbeat.** ``feed.heartbeat`` = now. Stale comes from the feed, never from a quiet symbol (A8): see
   ``feed_status``.

No quote is written to a store: Redis keeps latest values only, no history and no pub/sub. The one exception is an alert
that fired, one row of the ops store, written by the alerts' own thread.
"""
from __future__ import annotations

import json
from typing import Callable, Protocol

MAX_LINES = 90               # of IBKR's 100 default lines; 10 stay for TWS (avo's answer Q1 = A)
MAX_CHARTS = 4               # bar streams at once; each counts as a line (whether IBKR counts it was not measurable)
CHART_REPEAT_S = 15          # IBKR refuses the same history request again sooner than this (162)
CHART_RETRY_S = 60           # a chart can fail for a passing reason (10182, 162), so it is asked again; a quote is not
SPARE_LINES = 2              # besides the charts: lines the option flow leaves for the opened tickers' own quotes
MAX_BARS = 3900              # ten regular sessions of minutes
RELEASE_S = 60               # a symbol no read named for this long gives its line back
SYMBOLS_EVERY_S = 2          # how often the wanted set is read (Redis keys; the HTTP reads are cached in wants)
STALE_S = 5                  # a heartbeat older than this means the ingest itself stopped (A8)
BACKOFF_MAX_S = 60           # 1+2+4+...+60 keeps a reconnect well inside A14's 5 min once the Gateway is back
QUOTE_TTL_S = 4 * 24 * 3600  # long enough to show Friday's last quote, marked closed, on Monday morning
QUOTE_FIELDS = ("last", "bid", "ask", "vol")
LINK_LOST, DATA_LOST, LINK_BACK = 1100, 1101, 1102   # IBKR unreachable; back, subscriptions forgotten; back, kept
NOTICE_CODES = range(2100, 2200)
FARM_BROKEN, FARM_OK = 2103, 2104                    # one market-data farm; its name ends the text
# shortcut: that US stocks come from these farms alone is not measured; the notices are printed to check it live.
STOCK_FARMS = "usfarm"       # usfarm, usfarm.nj ...; cashfarm and the rest carry none of our lines
OPTION_FARMS = "usopt"       # their fault stops the option flow alone; not measured either
HISTORY_BROKEN, HISTORY_BACK = 2105, (2106, 2107)   # 2107: idle, and it wakes on the next request
HISTORY_FARM = "ushmds"      # the farm the charts' bars come from
PART_MISSING, DELAYED = 10090, 10167                 # an option that still answers; one with delayed ticks only, not read
COMPETING = 10197            # no market data during a competing live session: avo is logged in himself
COMPETING_RETRY_S = 60
COMPETING_KEY, LINK_KEY = "session", "link"
ACTIVE_S = 60                # a line that quoted this recently is expected to quote again soon
SETTLE_S = 5                 # ticks already on their way when a fault is reported do not end it


class Source(Protocol):
    def connect(self) -> None: ...
    def close(self) -> None: ...
    def subscribe(self, sym: str) -> None: ...
    def unsubscribe(self, sym: str) -> None: ...
    def subscribe_bars(self, sym: str) -> None: ...
    def unsubscribe_bars(self, sym: str) -> None: ...
    def subscribe_option(self, contract) -> None: ...
    def unsubscribe_option(self, con_id: int) -> None: ...
    def subscribe_late(self, sym: str) -> None: ...
    def unsubscribe_late(self, sym: str) -> None: ...
    def poll(self) -> list[tuple]: ...


def feed_status(feed: dict, now: float) -> str:
    """``live``, ``down`` or ``stale`` for a ``<p>:feed`` hash. A quiet symbol never makes the feed stale."""
    if not feed or feed.get("state") != "up":
        return "down"
    if now - float(feed.get("heartbeat") or 0) > STALE_S:
        return "stale"
    return "live"


class Ingest:
    def __init__(self, source: Source, r, symbols: Callable[[], list[str]], *, prefix: str = "rc",
                 charts: Callable[[], list[str]] = list, flow=None, alerts=None):
        self.source, self.r, self.p, self.symbols, self.charts = source, r, prefix, symbols, charts
        self.flow = flow                       # a flow.OptionFlow; not imported here, because the door loads this file
        self.alerts = alerts                   # an alerts.PriceAlerts; not imported here either
        self.alerts_faults: set[str] = set()
        self.options: dict[int, object] = {}   # contract id -> the contract on a line
        self.late: str | None = None           # the index whose late price is on a line
        self.seen: dict[str, float] = {}       # symbol -> the last read that named it
        self.order: list[str] = []
        self.next_read = 0.0
        self.connected = False
        self.state, self.since = "down", None
        self.last_error = ""
        self.next_try, self.backoff = 0.0, 1.0
        self.subscribed: set[str] = set()
        self.refused: dict[str, str] = {}
        self.over_cap: list[str] = []
        self.last: dict[str, dict] = {}
        self.faults: dict[str, str] = {}       # what keeps a connected feed down -> its words
        self.fault_at = 0.0
        self.competing_retry = 0.0
        self.asked_again = False               # the whole set was asked for since the last 10197
        self.quoted: dict[str, float] = {}     # line -> its last quote
        self.options_fault_at: float | None = None     # the option farm is broken since
        self.frozen: dict[str, set[str]] = {}  # farm fault -> the lines that must quote again to end it
        self.opened: list[str] = []            # the charts wanted now
        self.charting: set[str] = set()        # the charts on a stream
        self.opened_seen: dict[str, float] = {}
        self.no_chart: dict[str, float] = {}   # refused chart -> when it may be asked again
        self.unanswered: dict[str, float] = {} # chart on a stream without a bar yet -> when it was asked for
        self.history_fault = ""                # IBKR's words while its history farm is broken
        self.history_fault_at = 0.0
        self.again = ""                        # what this step's events want asked for once more: "charts" or "all"
        self.bars: dict[str, dict[int, tuple]] = {}
        self.bars_ts: dict[str, float] = {}    # chart -> the ``ts`` last written: its last bar data, or an empty chart's error
        self.asked_at: dict[str, float] = {}   # chart -> its last request
        self.drawn: set[str] = set()           # the charts with a key in Redis, also a refused one

    # ── state ──
    def _down(self, now: float, why: str) -> None:
        if self.state != "down":
            self.state, self.since = "down", now
        self.last_error = why

    def _up(self, now: float) -> None:
        if self.state != "up":
            self.state, self.since, self.last_error = "up", now, ""

    def _lost(self, now: float, why: str) -> None:
        self.connected = False
        self.subscribed.clear()
        self.charting.clear()
        self.options.clear()
        self.late = None
        if self.flow is not None:
            self.flow.new_session()
        self.faults.clear()
        self.frozen.clear()
        self.options_fault_at = None
        self.quoted.clear()
        self.refused.clear()
        self.no_chart.clear()
        self.unanswered.clear()
        self.history_fault = ""
        self._down(now, why)
        self.next_try = now + self.backoff
        self.backoff = min(self.backoff * 2, BACKOFF_MAX_S)

    def _fault(self, now: float, key: str, why: str) -> None:
        self.faults[key], self.fault_at = why, now
        self._down(now, why)

    def _clear(self, now: float, *keys: str) -> None:
        for key in keys:
            self.faults.pop(key, None)
            self.frozen.pop(key, None)
        if not self.faults:
            self._up(now)
        else:
            self.last_error = next(iter(self.faults.values()))

    def _quote_ends(self, sym: str, now: float) -> None:
        """End the faults that a quote of ``sym`` proves to be over."""
        over = []
        for key in self.faults:
            if key == COMPETING_KEY:
                ended = self.asked_again
            elif now - self.fault_at <= SETTLE_S:
                ended = False
            elif key in self.frozen:
                self.frozen[key] = (self.frozen[key] & self.subscribed) - {sym}
                ended = not self.frozen[key]
            else:
                ended = True
            if ended:
                over.append(key)
        if over:
            self._clear(now, *over)

    def _ask_again(self, now: float) -> None:
        """Every line and chart once more on the same connection; the source replaces the request it holds."""
        self.asked_again = True
        if self.late:                                  # first, as in ``_sync``
            self.source.subscribe_late(self.late)
        for sym in sorted(self.subscribed):
            self.source.subscribe(sym)
        for sym in sorted(self.charting):
            self._ask_chart(sym, now)
        for contract in self.options.values():
            self.source.subscribe_option(contract)

    # ── one step ──
    def step(self, now: float) -> None:
        if not self.connected and now >= self.next_try:
            try:
                self.source.connect()
            except Exception as e:  # any failure to connect is the same "down, try later"
                self._lost(now, f"connect: {e}")
            else:
                self.connected = True
                self._up(now)
        if self.connected:
            self._sync(now)
            self._write_symbols()     # before the events: a client skips past a quote whose symbol is not in the set yet
            self._events(now)
            self._ask_silent_charts(now)
            if self.flow is not None:
                self.flow.write(self.r, self.p, now, live=self.state == "up" and self.options_fault_at is None)
        self._alerting("step", now, self.last, self.state == "up", self.last_error, self.refused)
        self._write_symbols()
        self._write_feed(now)

    def _alerting(self, what: str, *args):
        """One call of the alerts; what goes wrong there is printed once and costs no price."""
        if self.alerts is None:
            return None
        try:
            return getattr(self.alerts, what)(*args)
        except Exception as e:
            if (said := f"{what}: {type(e).__name__}: {e}") not in self.alerts_faults:
                self.alerts_faults.add(said)
                print(f"live alerts: {said}", flush=True)
            return None

    def _wanted(self, now: float) -> list[str]:
        """The symbols that want a line, in list order; a failed read keeps the last set and says why."""
        if now >= self.next_read:
            self.next_read = now + SYMBOLS_EVERY_S
            try:
                fresh, opened = self.symbols(), self.charts()
            except Exception as e:  # the dashboard restarting is not a reason to drop every line
                self.last_error = f"watch lists: {e}"
                self.seen.update(dict.fromkeys(self.order, now))
            else:
                if self.last_error.startswith("watch lists:"):
                    self.last_error = next(iter(self.faults.values()), "")
                self.seen.update(dict.fromkeys(fresh, now))
                self.order = list(dict.fromkeys(fresh + self.order))
                self.opened_seen.update(dict.fromkeys(opened, now))
                self.opened = list(dict.fromkeys(opened + self.opened))
        self.order = [s for s in self.order if now - self.seen[s] < RELEASE_S + SYMBOLS_EVERY_S]
        self.opened = [s for s in self.opened if now - self.opened_seen[s] < RELEASE_S + SYMBOLS_EVERY_S]
        return self.order

    def _sync(self, now: float) -> None:
        armed = self._alerting("symbols", now) or []
        order = list(dict.fromkeys(armed + self._wanted(now)))
        if COMPETING_KEY in self.faults and now >= self.competing_retry:
            self.competing_retry = now + COMPETING_RETRY_S
            self._ask_again(now)
        opened = self.opened[:MAX_CHARTS]
        self.no_chart = {s: until for s, until in self.no_chart.items() if s in opened and now < until}
        charts = {s for s in opened if s not in self.no_chart}
        for sym in sorted(self.charting - charts):
            self.source.unsubscribe_bars(sym)
        for sym in sorted(self.drawn.difference(opened)):
            self.bars.pop(sym, None)
            self.bars_ts.pop(sym, None)
            self.r.delete(f"{self.p}:chart:{sym}")    # reopened later, it must not start from an old chart
            self.drawn.discard(sym)
        self.refused = {s: why for s, why in self.refused.items() if s in order}
        # The first of the order hold the lines, so a ticker opened now gets one from the end of a full list.
        asked = [s for s in order if s not in self.refused]
        flow_room = MAX_LINES - MAX_CHARTS - SPARE_LINES - len(armed)
        options = self.flow.choose(now, self.last, flow_room) if self.flow is not None else {}
        for con_id in sorted(self.options.keys() - options):
            self.source.unsubscribe_option(con_id)
        late = self.flow.index(now) if self.flow is not None else None
        if self.late not in (None, late):
            self.source.unsubscribe_late(self.late)
        room = MAX_LINES - len(charts) - len(options) - (late is not None)
        keep, self.over_cap = asked[:room], asked[room:]
        for sym in sorted(self.subscribed.difference(keep)):
            self.source.unsubscribe(sym)
            self.quoted.pop(sym, None)
            self.last.pop(sym, None)     # back on a line later, its first quote is news to a client that polls since
        if late not in (None, self.late):              # before the new lines, so IBKR answers none of them while it gives late prices
            self.source.subscribe_late(late)
        self.late = late
        for sym in keep:
            if sym not in self.subscribed:
                self.source.subscribe(sym)
        self.subscribed = set(keep)
        self.unanswered = {s: at for s, at in self.unanswered.items() if s in charts}
        self.asked_at = {s: at for s, at in self.asked_at.items() if s in opened}
        for sym in sorted(charts - self.charting):
            self._ask_chart(sym, now)
            if self.history_fault:
                self._write_bars(sym, now, error=self.history_fault)
        self.charting = charts
        for con_id in options:
            if con_id not in self.options:
                self.source.subscribe_option(options[con_id])
        self.options = dict(options)

    def _ask_chart(self, sym: str, now: float) -> None:
        self.source.subscribe_bars(sym)
        self.unanswered[sym] = self.asked_at[sym] = now

    def _ask_silent_charts(self, now: float) -> None:
        """IBKR may leave a history request without any answer; the chart says so and is asked for again."""
        if self.faults:                      # the feed says why nothing comes, and 10197 has its own round of asking
            return
        if self.history_fault:               # a drawn chart gone silent: its answer may be all that ends the fault
            for sym in sorted(self.charting - self.unanswered.keys()):
                if now - max(self.bars_ts.get(sym, 0.0), self.history_fault_at) >= CHART_RETRY_S:
                    self._ask_chart(sym, now)
        for sym, at in list(self.unanswered.items()):
            if now - at >= CHART_RETRY_S:
                self._write_bars(sym, now, error=self.history_fault or f"no answer from IBKR in {CHART_RETRY_S} s")
                self._ask_chart(sym, now)

    def _write_symbols(self) -> None:
        """The set the door serves: the symbols on a line after this step's refusals, nothing else."""
        pipe = self.r.pipeline()
        pipe.delete(f"{self.p}:symbols")
        if self.subscribed:
            pipe.sadd(f"{self.p}:symbols", *sorted(self.subscribed))
        pipe.execute()

    def _events(self, now: float) -> None:
        self.again = ""
        for ev in self.source.poll():
            kind = ev[0]
            if kind == "dropped":
                self._lost(now, f"dropped: {ev[1]}")
                return
            if kind == "quote":
                _, sym, fields = ev
                if sym in self.subscribed:
                    self.backoff = 1.0       # not on connect: a session IBKR drops at once must not come back each second
                    self._quote(sym, fields, now)
                    self.quoted[sym] = now
                    self._quote_ends(sym, now)
            elif kind == "bars":
                _, sym, rows = ev
                if sym in self.charting:
                    answered = self.unanswered.pop(sym, None) is not None
                    self._bars(sym, rows, now)
                    if answered and self.history_fault and now - self.history_fault_at > SETTLE_S:
                        self._history_back()     # IBKR may never send the 2106
            elif kind == "option":
                _, con_id, fields = ev
                self.flow.tick(con_id, fields)
                if self.options_fault_at is not None and now - self.options_fault_at > SETTLE_S:
                    self.options_fault_at = None
            elif kind == "late":
                self.flow.index_price(ev[2])
            elif kind == "late_error":
                _, sym, code, text = ev
                if code == COMPETING:
                    self._error(None, code, text, now)
                elif sym == self.late and code not in (DELAYED, PART_MISSING, *NOTICE_CODES):
                    self.source.unsubscribe_late(sym)      # now: at a late next step ``index`` may already ask again
                    self.late = None
                    self.flow.refuse_index(f"{code} {text}", now)
            elif kind == "option_error":
                _, con_id, code, text = ev
                if code == COMPETING:
                    self._error(None, code, text, now)
                elif code == DELAYED:
                    self.flow.late(con_id)
                elif con_id in self.options and code != PART_MISSING and code not in NOTICE_CODES:
                    self.source.unsubscribe_option(con_id)
                    del self.options[con_id]
                    self.flow.refuse(con_id, f"{code} {text}")
            elif kind == "error":
                _, sym, code, text = ev
                self._error(sym, code, text, now)
            elif kind == "bar_error":
                _, sym, code, text = ev
                if code == COMPETING:
                    self._error(sym, code, text, now)
                elif sym in self.charting and code not in NOTICE_CODES:
                    self.source.unsubscribe_bars(sym)
                    self.charting.discard(sym)
                    self.unanswered.pop(sym, None)
                    self.no_chart[sym] = now + CHART_RETRY_S
                    self._write_bars(sym, now, error=f"{code} {text}")
        # Only now: an event later in this batch may still be the error of the request that is replaced here.
        if self.again:
            self.no_chart = {s: until for s, until in self.no_chart.items() if self._just_asked(s, now)}
        if self.again == "all":
            self._ask_again(now)
        elif self.again:
            for sym in sorted(self.charting):
                silent = sym in self.unanswered or self.bars_ts.get(sym, 0.0) < now
                if silent and self._just_asked(sym, now):
                    self.unanswered.setdefault(sym, self.asked_at[sym])      # answered, but maybe silent since: retried later
                elif silent:
                    self._ask_chart(sym, now)

    def _just_asked(self, sym: str, now: float) -> bool:
        return now - self.asked_at.get(sym, 0.0) < CHART_REPEAT_S

    def _error(self, sym: str | None, code: int, text: str, now: float) -> None:
        farm = text.rpartition(":")[2].strip()
        if code in (FARM_BROKEN, FARM_OK):
            print(f"live ingest: {code} {text}", flush=True)
            if farm.startswith(OPTION_FARMS):
                self.options_fault_at = now if code == FARM_BROKEN else None
            if not farm.startswith(STOCK_FARMS):
                return
        if code in (HISTORY_BROKEN, *HISTORY_BACK) and HISTORY_FARM in text:     # 2107 has no colon before the farm
            self._history(code, text, now)
        elif code == LINK_LOST:
            self._fault(now, LINK_KEY, f"{code} {text}")
        elif code == FARM_BROKEN:
            if farm not in self.faults:      # told twice, the lines it froze are no longer the recent ones
                recent = {s for s in self.subscribed if now - self.quoted.get(s, now) <= ACTIVE_S}
                self.frozen[farm] = recent or set(self.subscribed)
            self._fault(now, farm, f"{code} {text}")
        elif code == COMPETING:
            if COMPETING_KEY not in self.faults:
                self.competing_retry = now + COMPETING_RETRY_S
            self.asked_again = False
            self.again = ""                  # the pause has its own round of asking
            self._fault(now, COMPETING_KEY, "paused: IBKR is in use in another session")
        elif code == FARM_OK:
            self._clear(now, farm)
        elif code == LINK_BACK:
            self._clear(now, LINK_KEY)
        elif code == DATA_LOST:
            self.again = "all"
            self._clear(now, LINK_KEY)
        elif code in NOTICE_CODES:           # the other farm notices, and warnings on one request: not errors
            pass
        elif sym:
            if sym in self.subscribed:      # cancel what the Gateway may still hold, then never ask again
                self.source.unsubscribe(sym)
            self.subscribed.discard(sym)
            self.refused[sym] = f"{code} {text}"
            self.last_error = f"{sym}: {code} {text}"
        else:
            self.last_error = f"{code} {text}"

    def _history(self, code: int, text: str, now: float) -> None:
        """The history farm broke or came back. The prices do not come from it, so the feed stays up."""
        print(f"live ingest: {code} {text}", flush=True)
        if code == HISTORY_BROKEN:
            self.history_fault, self.history_fault_at = f"{code} {text}", now
            if self.again == "charts":
                self.again = ""
            for sym in self.unanswered:
                self._write_bars(sym, now, error=self.history_fault)
        elif self.history_fault:
            self._history_back()

    def _history_back(self) -> None:
        """Asks for the drawn charts too: a stream open through the fault may stay silent."""
        self.history_fault = ""
        self.again = self.again or "charts"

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
        self._alerting("tick", sym, self.last[sym], now)

    def _bars(self, sym: str, rows: list[tuple], now: float) -> None:
        """Merge ``(t, open, high, low, close, volume)`` rows by their minute; an update replaces the forming bar."""
        held = self.bars.setdefault(sym, {})
        forming = bool(rows) and {row[0] for row in rows} == {next(reversed(held), None)}
        held.update((row[0], row) for row in rows)
        if not forming:
            self.bars[sym] = {t: held[t] for t in sorted(held)[-MAX_BARS:]}
        if rows:
            self._stamp(sym, now)
        self._write_bars(sym, now, forming=forming)

    def _stamp(self, sym: str, now: float) -> None:
        """Always a later one: a client asks for what is newer than the ``ts`` it has."""
        self.bars_ts[sym] = max(now, self.bars_ts.get(sym, 0.0) + 0.001)

    def _write_bars(self, sym: str, now: float, *, error: str = "", forming: bool = False) -> None:
        """``forming``: only the newest bar moved, so the 0.2 MB of the others stay as they were written."""
        self.drawn.add(sym)
        bars = self.bars.get(sym, {})
        if not bars:
            self._stamp(sym, now)
        fields = {"newest": json.dumps(bars[next(reversed(bars))] if bars else []), "ts": self.bars_ts[sym], "error": error}
        if not forming:
            rows = list(bars.values())[:-1]
            fields.update(at=self.bars_ts[sym], held=json.dumps({k: [row[i] for row in rows] for i, k in enumerate("tohlcv")}))
        key = f"{self.p}:chart:{sym}"
        pipe = self.r.pipeline()
        pipe.hset(key, mapping=fields)
        pipe.expire(key, QUOTE_TTL_S)
        pipe.execute()

    def _write_feed(self, now: float) -> None:
        full = "options flow holds the lines" if self.options else f"over the {MAX_LINES}-line cap"
        not_live = {**self.refused, **dict.fromkeys(self.over_cap, full)}
        self.r.hset(f"{self.p}:feed", mapping={
            "state": self.state, "since": self.since if self.since is not None else "",
            "lines_used": len(self.subscribed) + len(self.charting) + len(self.options) + (self.late is not None), "last_error": self.last_error,
            "heartbeat": now, "not_live": json.dumps(not_live, sort_keys=True)})
