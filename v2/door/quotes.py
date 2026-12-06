"""``GET /api/v1/quotes?since=<seq>`` (#1764, plan section 4 rules 4-6, 10): the live quotes the ingest (#1763) keeps
in Redis, as one frame of the quotes that moved since the client's ``seq``.

A frame is ``{seq, feed, quotes: {sym: {last, bid, ask, vol, ts, seq}}}``. ``seq`` is the newest quote number; the
client sends it back as ``since``. Only symbols in the client's set whose quote moved after ``since`` are in
``quotes``; a client that was away gets the current values, never a queue. ``None`` (the route answers 204) when
nothing moved and the feed is live; a feed that is not live always answers 200, so the "feed down since HH:MM"
banner reaches every client (A8, A14).

Asking for a symbol is also what keeps it on a line: every call stamps it in ``<p>:want``, and the ingest gives a
line back 60 s after the last stamp (rule 1). Reads and that one stamp only: nothing else is written.
"""
from __future__ import annotations

import json

from ..live.ingest import MAX_LINES, feed_status

FEED_FIELDS = ("since", "lines_used", "last_error")


def _numbers(q: dict) -> dict:
    return {k: int(v) if k == "seq" else float(v) for k, v in q.items()}


def frame(r, symbols: list[str], since: int, now: float, *, prefix: str = "rc") -> dict | None:
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))[:MAX_LINES]
    if syms:
        r.zadd(f"{prefix}:want", {s: now for s in syms})
    raw = r.hgetall(f"{prefix}:feed")
    feed = {"state": feed_status(raw, now), **{k: raw.get(k, "") for k in FEED_FIELDS},
            "not_live": {s: why for s, why in json.loads(raw.get("not_live") or "{}").items() if s in syms}}
    seq = int(r.get(f"{prefix}:quote:seq") or 0)
    moved = [s for s in r.zrangebyscore(f"{prefix}:quote:changed", f"({since}", "+inf") if s in set(syms)]
    pipe = r.pipeline()
    for s in moved:
        pipe.hgetall(f"{prefix}:quote:{s}")
    quotes = {s: _numbers(q) for s, q in zip(moved, pipe.execute()) if q}   # an expired quote is simply not there
    if not quotes and feed["state"] == "live" and since:
        return None
    return {"seq": seq, "feed": feed, "quotes": quotes}
