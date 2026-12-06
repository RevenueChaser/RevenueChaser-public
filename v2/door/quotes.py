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

from ..live.ingest import feed_status

FEED_FIELDS = ("since", "lines_used", "last_error")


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
