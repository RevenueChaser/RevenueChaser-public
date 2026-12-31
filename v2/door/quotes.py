"""``GET /api/v1/quotes?since=<seq>`` (#1764, plan section 4 rules 4-6, 10): the live quotes the ingest (#1763) keeps
in Redis, as one frame of the quotes that moved since the client's ``seq``.

A frame is ``{seq, feed, quotes: {sym: {last, bid, ask, vol, ts, seq}}}``. ``seq`` is the newest quote number; the
client sends it back as ``since``. Only symbols in the client's set whose quote moved after ``since`` are in
``quotes``; a client that was away gets the current values, never a queue. ``None`` (the route answers 204) when
nothing moved and the feed is live; a feed that is not live always answers 200, so the "feed down since HH:MM"
banner reaches every client (A8, A14).

The symbol set is the ingest's (Brain, 6 Dec 2026 18:56 Amsterdam): it reads the watch lists and writes the symbols
on a line to ``<p>:symbols``. The door reads Redis only: no ``?symbols=``, no call to the dashboard, and no write but
the marks of what a screen needs live and the time the phone last asked for alerts (``<p>:alerts:phone``).

``GET /api/v1/quotes/stream`` sends the same frames as server-sent events, so a move reaches the screen without a poll.
``GET /api/v1/alerts`` is avo's price alerts as the live lane sees them (#1238 step 17), the phone's way to a message.
``GET /api/v1/bars/<sym>`` is the chart of a ticker a screen opened with ``sym=`` (#1684): the newest candles of the
ingest's ten days, folded to ``tf=`` minutes, with the indicators of ``ind=`` (``core/chart_indicators.py``);
``GET /api/v1/indicators`` says which there are.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from fastapi import Depends, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from revenuechaser.core import calendar, chart_indicators

from ..live.wants import KEY as WANT_KEY, mark as mark_want
from ..live.ingest import MAX_BARS, feed_status

FEED_FIELDS = ("since", "lines_used", "last_error")
STREAM_EVERY_S = 0.5         # how often a stream looks for moved quotes
STREAM_BEAT_S = 10           # a frame at least this often, so a dead connection is noticed on both ends
STREAM_MARK_S = 5            # renews the marks inside wants.WANT_TTL_S
STREAM_MAX_S = 300           # then the browser's EventSource reconnects with Last-Event-ID and misses nothing
ALERTS_WAIT_MAX_S = 25       # how long the alerts route holds an answer until something new fired
ALERTS_LATE_S = 60           # the live lane reads the alerts every 15 s; older than this it is not watching
MAX_STREAMS = 8              # one reader with a few tabs; each open stream asks Redis twice a second
PREFIX = "rc"                # the ingest's key prefix; tests point it at their own
KEPT_CHARTS = 16             # calculated charts held for a second reader: 4 open tickers, a few choices each


def _numbers(q: dict) -> dict:
    return {k: int(v) if k == "seq" else float(v) for k, v in q.items()}


def trading_day(now: float) -> dict:
    """What a screen's clock cannot know: whether New York trades today, and ``closes``, when today's session ends in
    epoch seconds (13:00 on a half day; None without a session). ``prior`` holds the two sessions before
    today, the newest first: a day's change is measured from the one before it. All None past the calendar's tables, never a guess."""
    day = datetime.fromtimestamp(now, timezone.utc).astimezone(calendar.NY).date()
    try:
        trades = calendar.is_trading_day(day)
        last = calendar.previous_trading_day(day - timedelta(days=1))
        before = calendar.previous_trading_day(last - timedelta(days=1))
        return {"trading_day": trades, "closes": int(calendar.market_close(day).timestamp()) if trades else None,
                "prior": [last.isoformat(), before.isoformat()]}
    except ValueError:
        return {"trading_day": None, "closes": None, "prior": None}


def frame(r, since: int, now: float, *, prefix: str = "rc", beat: bool = False) -> dict | None:
    syms = r.smembers(f"{prefix}:symbols")
    raw = r.hgetall(f"{prefix}:feed")
    feed = {"state": feed_status(raw, now), **{k: raw.get(k, "") for k in FEED_FIELDS},
            "not_live": json.loads(raw.get("not_live") or "{}"), **trading_day(now)}
    seq = int(r.get(f"{prefix}:quote:seq") or 0)
    if since > seq:              # Redis was emptied: the client's number means nothing any more
        since = 0
    news = r.zrangebyscore(f"{prefix}:quote:changed", f"({since}", "+inf", withscores=True)
    # The newest number seen here, not the counter: the ingest raises that before the quote itself is written.
    seq = max((int(score) for _, score in news), default=since)
    moved = [s for s, _ in news if s in syms]
    pipe = r.pipeline()
    for s in moved:
        pipe.hgetall(f"{prefix}:quote:{s}")
    quotes = {s: _numbers(q) for s, q in zip(moved, pipe.execute()) if q}   # an expired quote is simply not there
    if not quotes and feed["state"] == "live" and since and not beat:
        return None
    return {"seq": seq, "feed": feed, "quotes": quotes}


def alerts(r, now: float, *, prefix: str = "rc") -> dict | None:
    """The live lane's copy of the alerts (``v2/live/alerts.py``) with what the screens ask beside it: whether prices are
    watched now and why not, the last quote of each armed ticker, and when the phone last asked. None without a copy."""
    raw = r.get(f"{prefix}:alerts")
    if raw is None:
        return None
    doc = json.loads(raw)
    feed = r.hgetall(f"{prefix}:feed")
    state, late = feed_status(feed, now), now - doc["at"] > ALERTS_LATE_S
    not_live = json.loads(feed.get("not_live") or "{}")
    pipe = r.pipeline()
    for sym in doc["tickers"]:
        pipe.hgetall(f"{prefix}:quote:{sym}")
    quotes = {s: _numbers(q) for s, q in zip(doc["tickers"], pipe.execute()) if q}
    asked = r.get(f"{prefix}:alerts:phone")
    why = "the live lane has stopped reading the alerts" if late else feed.get("last_error") or "live prices are late"
    return {**doc, "watched": state == "live" and not late, "quotes": quotes,
            "why": "" if state == "live" and not late else why,
            "not_live": {s: not_live[s] for s in doc["tickers"] if s in not_live},
            "phone_asked": float(asked) if asked else None}


_CLIENT: dict[str, object] = {}


def _redis(url: str):
    """One client per URL for the door's life; the import is here so a door without a live lane needs no redis."""
    if url not in _CLIENT:
        import redis
        _CLIENT[url] = redis.Redis.from_url(url, decode_responses=True, socket_timeout=1.0, socket_connect_timeout=1.0)
    return _CLIENT[url]


def now() -> float:
    """The door's clock for the feed's staleness; a seam so a test can set it."""
    return time.time()


_STREAMS: dict[object, float] = {}       # open stream -> when it started; an entry past the cap no longer counts


async def events(gone, r, since: int, needs: list[tuple[str, str]], *, slot: object = None):
    """The stream's body: a frame when a quote moved or the feed's state changed, else one every ``STREAM_BEAT_S``."""
    def look(mark: bool, beat: bool) -> dict | None:
        if mark:
            for kind, key in needs:
                mark_want(r, kind, key, prefix=PREFIX)
        return frame(r, since, now(), prefix=PREFIX, beat=beat)

    started = marked = sent = time.monotonic()
    state = None
    try:
        while (t := time.monotonic()) - started < STREAM_MAX_S and not await gone():
            mark, beat = t - marked >= STREAM_MARK_S, state is None or t - sent >= STREAM_BEAT_S
            try:
                got = await run_in_threadpool(look, mark, beat)
            except Exception:       # Redis away: end here, and the reconnect gets the route's 503
                return
            marked = t if mark else marked
            if got and (got["quotes"] or got["feed"]["state"] != state or beat):
                since, state, sent = got["seq"], got["feed"]["state"], t
                yield f"id: {since}\ndata: {json.dumps(got)}\n\n"
            await asyncio.sleep(STREAM_EVERY_S)
    finally:
        _STREAMS.pop(slot, None)


class Kept(NamedTuple):
    of: tuple                # the ``at`` and ``error`` it was prepared for
    chart: chart_indicators.Chart
    said: list               # its last answer: [(newest, ts), body], so a second reader costs no calculation


_CHARTS: dict[tuple, Kept] = {}          # (prefix, ticker, bar size, indicators) -> its chart
_CHARTS_LOCK = threading.Lock()          # the routes run in a thread pool


def chart(r, key: str, slot: tuple, minutes: int, chosen: list, since: float) -> bytes | None:
    """The answer for the chart the ingest keeps under ``key``; None when no bar came after ``since``. The settled bars
    are read and prepared once for each ``at``, so once a minute; between two of them only the newest bar is read. Raises
    ``KeyError`` when there is no chart."""
    def stored(*more: str) -> list:                # one command, so all of one moment
        got = r.hmget(key, "at", "error", "newest", "ts", *more)
        if got[0] is None:
            raise KeyError(key)
        return got

    at, error, newest, ts = stored()
    if float(ts) <= since:
        return None
    kept, bars = _CHARTS.get(slot), None
    if kept is None or kept.of != (at, error):     # before the lock: a slow Redis holds up this chart alone
        at, error, newest, ts, held = stored("held")
        bars = json.loads(held)
    with _CHARTS_LOCK:
        if bars is not None and ((kept := _CHARTS.get(slot)) is None or kept.of != (at, error)):
            kept = Kept((at, error), chart_indicators.Chart(
                bars, json.loads(newest), minutes, chosen, full=len(bars["t"]) + 1 >= MAX_BARS,
                **({"error": error} if error else {})), [None, b""])
            _CHARTS.pop(slot, None)
            _CHARTS[slot] = kept
            while len(_CHARTS) > KEPT_CHARTS:
                _CHARTS.pop(next(iter(_CHARTS)))
        if kept.said[0] != (newest, ts):
            kept.said[:] = (newest, ts), kept.chart.text(json.loads(newest), float(ts)).encode()
        return kept.said[1]


def register(app, api: str) -> None:
    """The live lane's reads. Each answers 503 when there is no live lane, and nothing is ever cached."""
    from . import config

    from revenuechaser.core import v2_envelope

    headers = {"Cache-Control": "no-store"}

    def refuse(status: int, detail: str) -> JSONResponse:
        return JSONResponse({"detail": detail}, status_code=status, headers=headers)

    def lane(read, needs=()):
        """``read(redis)`` after marking ``needs``, or the refusal that says why there is no answer."""
        for kind, key in needs:
            if kind == "board" and key not in v2_envelope.BOARDS:
                return refuse(404, f"unknown board: {key}")
        url = config.redis_url()
        if not url:
            return refuse(503, "no live lane: RC_REDIS_URL is not set")
        try:
            r = _redis(url)
            for kind, key in needs:
                mark_want(r, kind, key, prefix=PREFIX)
            return read(r)
        except Exception as e:  # Redis away is the feed being down for the client, not a door crash
            return refuse(503, f"live lane unreachable: {type(e).__name__}")

    def wanted(list_id: str | None = Query(None, alias="list", pattern=WANT_KEY.pattern),
               board: str | None = Query(None, pattern=WANT_KEY.pattern),
               sym: str | None = Query(None, pattern=WANT_KEY.pattern),
               flow: str | None = Query(None, pattern=WANT_KEY.pattern)) -> list[tuple[str, str]]:
        """What this screen needs live (Brain 19:15): the open list, the board, the ticker opened on its own and
        the one whose option flow is open."""
        named = (("list", list_id), ("board", board), ("sym", sym and sym.upper()),
                 ("flow", flow and flow.upper()))
        return [(kind, key) for kind, key in named if key is not None]

    @app.get(f"{api}/quotes")
    def get_quotes(since: int = Query(0, ge=0), needs: list = Depends(wanted)) -> Response:
        """200 with a frame, 204 when nothing moved."""
        def read(r):
            got = frame(r, since, now(), prefix=PREFIX)
            return Response(status_code=204, headers=headers) if got is None else JSONResponse(got, headers=headers)
        return lane(read, needs)

    @app.get(f"{api}/quotes/stream")
    def stream_quotes(request: Request, since: int = Query(0, ge=0), needs: list = Depends(wanted),
                      last_event_id: str | None = Header(None)) -> Response:
        """The same frames as server-sent events. A reconnecting ``EventSource`` names the last one it got."""
        start = int(last_event_id) if (last_event_id or "").isdecimal() else since

        def read(r):
            r.ping()
            t = time.monotonic()
            for old in [s for s, began in list(_STREAMS.items()) if t - began > STREAM_MAX_S + STREAM_BEAT_S]:
                _STREAMS.pop(old, None)
            if len(_STREAMS) >= MAX_STREAMS:
                return refuse(503, f"{MAX_STREAMS} live streams are open already")
            slot = object()
            _STREAMS[slot] = t
            return StreamingResponse(events(request.is_disconnected, r, start, needs, slot=slot),
                                     media_type="text/event-stream", headers={**headers, "X-Accel-Buffering": "no"})
        return lane(read, needs)

    @app.get(f"{api}/indicators")
    def get_indicators() -> Response:
        """The bar sizes and indicators ``/bars`` can be asked for. It needs no live lane."""
        return JSONResponse(chart_indicators.registry(), headers=headers)

    @app.get(f"{api}/alerts")
    async def get_alerts(request: Request, seen: str | None = Query(None, pattern=r"^\d{1,9}$"),
                         wait: int = Query(0, ge=0, le=ALERTS_WAIT_MAX_S), phone: bool = False) -> Response:
        """The newest messages. With ``seen`` (the ``version`` the caller has) and ``wait`` the answer is held until the
        version changes, so a message reaches the phone within a second; ``phone`` notes when the phone last asked."""
        def look() -> tuple[bool, Response]:
            said = {}

            def read(r):
                if phone:
                    r.set(f"{PREFIX}:alerts:phone", now())
                said["doc"] = doc = alerts(r, now(), prefix=PREFIX)
                return refuse(404, "the live lane has not read the alerts yet") if doc is None else JSONResponse(doc, headers=headers)
            answer = lane(read)
            return bool(said.get("doc")) and said["doc"]["version"] == seen, answer

        until = time.monotonic() + wait
        while True:
            same, answer = await run_in_threadpool(look)
            if not same or time.monotonic() >= until or await request.is_disconnected():
                return answer
            await asyncio.sleep(1)

    @app.get(f"{api}/bars/{{sym}}")
    def get_bars(request: Request, sym: str = Path(pattern=WANT_KEY.pattern), since: float = Query(0, ge=0),
                 tf: str | None = Query(None, pattern=f"^({'|'.join(map(str, chart_indicators.SIZES))})$"),
                 ind: str | None = Query(None, max_length=200)) -> Response:
        """The candles of a ticker opened with ``sym=``, 204 when none changed after ``since`` (their ``ts``), 404 when
        there are none: it was not opened, or its first answer is still on its way. A bad ``ind`` is 400 before
        anything is read."""
        try:
            chosen = chart_indicators.parse(ind or "")
        except ValueError as e:
            return refuse(400, str(e))
        minutes = int(tf or 1)

        def read(r):
            slot = (PREFIX, sym.upper(), minutes, tuple(c.key for c in chosen))
            try:
                body = chart(r, f"{PREFIX}:chart:{sym.upper()}", slot, minutes, chosen, since)
            except KeyError:
                return refuse(404, f"no bars for {sym.upper()}")
            if body is None:
                return Response(status_code=204, headers=headers)
            said = {**headers, "Vary": "Accept-Encoding"}
            if "gzip" not in request.headers.get("accept-encoding", ""):
                return Response(body, media_type="application/json", headers=said)
            return Response(gzip.compress(body, 1), media_type="application/json",
                            headers={**said, "Content-Encoding": "gzip"})
        return lane(read)

    @app.get(f"{api}/flow/{{sym}}")
    def get_flow(sym: str = Path(pattern=WANT_KEY.pattern), since: float = Query(0, ge=0)) -> Response:
        """The option flow of the ticker opened with ``flow=`` (``v2/live/flow.py``), with the answers of ``/bars``."""
        def read(r):
            raw = r.get(f"{PREFIX}:flow:{sym.upper()}")
            if raw is None:
                return refuse(404, f"no flow for {sym.upper()}")
            if json.loads(raw)["ts"] <= since:
                return Response(status_code=204, headers=headers)
            return Response(raw, media_type="application/json", headers=headers)
        return lane(read)
