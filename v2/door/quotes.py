"""``GET /api/v1/quotes?since=<seq>`` (#1764, plan section 4 rules 4-6, 10): the live quotes the ingest (#1763) keeps
in Redis, as one frame of the quotes that moved since the client's ``seq``.

A frame is ``{seq, feed, quotes: {sym: {last, bid, ask, vol, ts, seq}}}``. ``seq`` is the newest quote number; the
client sends it back as ``since``. Only symbols in the client's set whose quote moved after ``since`` are in
``quotes``; a client that was away gets the current values, never a queue. ``None`` (the route answers 204) when
nothing moved and the feed is live; a feed that is not live always answers 200, so the "feed down since HH:MM"
banner reaches every client (A8, A14).

The symbol set is the ingest's (Brain, 6 Dec 2026 18:56 Amsterdam): it reads the watch lists and writes the symbols
on a line to ``<p>:symbols``. The door reads Redis only: no ``?symbols=``, no call to the dashboard, no write.
"""
from __future__ import annotations

import json
import time

from ..live.wants import KEY as WANT_KEY, mark as mark_want
from ..live.ingest import feed_status

FEED_FIELDS = ("since", "lines_used", "last_error")
PREFIX = "rc"                # the ingest's key prefix; tests point it at their own


def _numbers(q: dict) -> dict:
    return {k: int(v) if k == "seq" else float(v) for k, v in q.items()}


def frame(r, since: int, now: float, *, prefix: str = "rc") -> dict | None:
    syms = r.smembers(f"{prefix}:symbols")
    raw = r.hgetall(f"{prefix}:feed")
    feed = {"state": feed_status(raw, now), **{k: raw.get(k, "") for k in FEED_FIELDS},
            "not_live": json.loads(raw.get("not_live") or "{}")}
    seq = int(r.get(f"{prefix}:quote:seq") or 0)
    moved = [s for s in r.zrangebyscore(f"{prefix}:quote:changed", f"({since}", "+inf") if s in syms]
    pipe = r.pipeline()
    for s in moved:
        pipe.hgetall(f"{prefix}:quote:{s}")
    quotes = {s: _numbers(q) for s, q in zip(moved, pipe.execute()) if q}   # an expired quote is simply not there
    if not quotes and feed["state"] == "live" and since:
        return None
    return {"seq": seq, "feed": feed, "quotes": quotes}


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


def register(app, api: str) -> None:
    """``GET {api}/quotes?since=<seq>&list=<id>&board=<key>``: 200 with a frame, 204 when nothing moved, 503 when there is no live lane."""
    from fastapi import Query, Response
    from fastapi.responses import JSONResponse

    from . import config

    from revenuechaser.core import v2_envelope

    @app.get(f"{api}/quotes")
    def get_quotes(since: int = Query(0, ge=0),
                   list_id: str | None = Query(None, alias="list", pattern=WANT_KEY.pattern),
                   board: str | None = Query(None, pattern=WANT_KEY.pattern)) -> Response:
        """``list`` and ``board`` mark what this screen needs live (Brain 19:15): the door's one Redis write."""
        headers = {"Cache-Control": "no-store"}
        if board is not None and board not in v2_envelope.BOARDS:
            return JSONResponse({"detail": f"unknown board: {board}"}, status_code=404, headers=headers)
        url = config.redis_url()
        if not url:
            return JSONResponse({"detail": "no live lane: RC_REDIS_URL is not set"}, status_code=503, headers=headers)
        try:
            r = _redis(url)
            for kind, key in (("list", list_id), ("board", board)):
                if key is not None:
                    mark_want(r, kind, key, prefix=PREFIX)
            got = frame(r, since, now(), prefix=PREFIX)
        except Exception as e:  # Redis away is the feed being down for the client, not a door crash
            return JSONResponse({"detail": f"live lane unreachable: {type(e).__name__}"}, status_code=503,
                                headers=headers)
        if got is None:
            return Response(status_code=204, headers=headers)
        return JSONResponse(got, headers=headers)
