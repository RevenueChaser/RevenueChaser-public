"""What the screens want live (Brain, 6 Dec 2026 19:15 Amsterdam; avo's Q1 = A: the open watch list and the board on
screen, at most 90 lines).

The door marks a need and nothing else: a client's ``GET
/api/v1/quotes?list=<id>&board=<key>&sym=<ticker>&flow=<ticker>`` sets ``<p>:want:list:<id>``,
``<p>:want:board:<key>``, ``<p>:want:sym:<ticker>`` and ``<p>:want:flow:<ticker>`` with a short TTL, their names in
the set ``<p>:wants``, and every poll renews it. The ingest is the only one that turns needs into symbols and lines:
:class:`Wants` is its ``symbols`` callable. The ticker opened on its own (#1684: any ticker goes live when avo opens
it) comes first and also gets a chart (``Wants.opened``), then the lists, each in its own order, then boards; the
ingest cuts the result at 90, so an over-long list keeps its first 90 and names the rest "over the cap" in
``feed.not_live`` (never dropped silently). No screen open means no key, an empty set and no line. A need that stops
being renewed lapses after ``WANT_TTL_S``; the ingest then frees its lines ``RELEASE_S`` later.

stdlib and the redis client only: the door image copies this file.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from typing import Callable

WANT_TTL_S = 10           # a 1 s poll renews it; a closed screen lapses within 10 s, then RELEASE_S frees the lines
KINDS = ("sym", "flow", "list", "board")  # the order the set is built in: the opened tickers first
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # anchored: the door also hands it to FastAPI
LISTS_EVERY_S = 60         # how often the watch lists are read from the dashboard
RETRY_S = 30               # after a failed read; what was read before stays in use meanwhile
READ_TIMEOUT_S = 3         # these reads run inside the ingest's step, whose heartbeat may be 5 s old at most
BOARD_EVERY_S = 300        # how often a board's tickers are read from its envelope (a board run is hours apart)
WATCHLISTS_URL = "http://127.0.0.1:8000/api/watchlists"
BOARD_URL = "http://127.0.0.1:8100/api/v1/boards/{}"


def mark(r, kind: str, key: str, *, prefix: str = "rc") -> None:
    """The door's one write: this screen needs ``kind`` ``key`` live for the next ``WANT_TTL_S`` seconds."""
    if kind not in KINDS or not KEY.fullmatch(key):
        raise ValueError(f"bad want: {kind}:{key}")
    pipe = r.pipeline()
    pipe.set(f"{prefix}:want:{kind}:{key}", 1, ex=WANT_TTL_S)
    pipe.sadd(f"{prefix}:wants", f"{kind}:{key}")
    pipe.execute()


def lists_by_id(payload: dict) -> dict[str, list[str]]:
    """The dashboard's ``/api/watchlists`` payload as ``{list id: tickers in the list's order}``."""
    out = {}
    for row in payload.get("lists") or []:
        seen = dict.fromkeys(str(t).strip().upper() for t in row.get("tickers") or [])
        out[str(row.get("id"))] = [t for t in seen if t]
    return out


def tickers_in(data) -> list[str]:
    """Every ``ticker`` of a board envelope's rows, in row order, each once."""
    out: dict[str, None] = {}

    def walk(o) -> None:
        if isinstance(o, dict):
            t = o.get("ticker")
            if isinstance(t, str) and t.strip():
                out.setdefault(t.strip().upper())
            for v in o.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    return list(out)


def dashboard_lists(url: str = WATCHLISTS_URL) -> dict[str, list[str]]:
    with urllib.request.urlopen(url, timeout=READ_TIMEOUT_S) as resp:
        return lists_by_id(json.load(resp))


def door_board(key: str, url: str = BOARD_URL) -> list[str]:
    with urllib.request.urlopen(url.format(key), timeout=READ_TIMEOUT_S) as resp:
        return tickers_in(json.load(resp).get("data"))


class Wants:
    """The ingest's ``symbols`` callable: the tickers of every live need, the opened ticker first, then lists, each in its own order."""

    def __init__(self, r, *, prefix: str = "rc", lists: Callable[[], dict] = dashboard_lists,
                 board: Callable[[str], list] = door_board, clock: Callable[[], float] = time.monotonic):
        self.r, self.p, self.lists, self.board, self.clock = r, prefix, lists, board, clock
        self._lists: dict[str, list[str]] = {}
        self._lists_at = float("-inf")
        self._boards: dict[str, tuple[float, list[str]]] = {}
        self.opened: list[str] = []      # the tickers opened on their own at the last read, the last opened first
        self._seen: list[tuple[str, str]] = []
        self.flow: str | None = None     # the last one whose option flow was opened: it takes most of the lines

    def needs(self) -> list[tuple[str, str]]:
        """Every live need in the order the set is built in; the tickers opened on their own, the last opened first."""
        # Read by name from ``<p>:wants``, never by a SCAN: Redis also holds the ops state, 199,761 keys on 22 Dec 2026,
        # and scanning them took 4.6 s a read.
        names = sorted(k.decode() if isinstance(k, bytes) else k for k in self.r.smembers(f"{self.p}:wants"))
        pipe = self.r.pipeline()
        for name in names:
            pipe.pttl(f"{self.p}:want:{name}")
        left = dict(zip(names, pipe.execute()))
        if lapsed := [name for name in names if left[name] < 0]:
            self.r.srem(f"{self.p}:wants", *lapsed)      # a mark made just now puts it back at its next renewal
        found = [tuple(name.split(":", 1)) for name in names if left[name] >= 0]
        # The order they were first seen in, not their TTL: two open screens renew theirs in turn. New at the same
        # read (a restart): the shorter TTL is the older one.
        held = [need for need in self._seen if need in found]
        new = [need for need in found if need not in held]
        new.sort(key=lambda need: left[":".join(need)])
        self._seen = held + new
        opened = sorted((n for n in reversed(self._seen) if n[0] in ("sym", "flow")), key=lambda n: KINDS.index(n[0]))
        return opened + sorted((n for n in found if n not in opened), key=lambda n: (KINDS.index(n[0]), n[1]))

    def __call__(self) -> list[str]:
        now, out = self.clock(), {}
        needs = self.needs()
        self.opened = [key.upper() for kind, key in needs if kind == "sym"]
        self.flow = next((key.upper() for kind, key in needs if kind == "flow"), None)
        if any(kind == "list" for kind, _ in needs) and now - self._lists_at >= LISTS_EVERY_S:
            self._lists_at = now - LISTS_EVERY_S + RETRY_S      # holds if the read below fails
            self._lists, self._lists_at = self.lists(), now
        for kind, key in needs:
            if kind in ("sym", "flow"):       # flow needs the ticker's own price too, to choose its strikes
                tickers = [key.upper()]
            elif kind == "list":
                tickers = self._lists.get(key, [])
            else:
                at, tickers = self._boards.get(key, (float("-inf"), []))
                if now - at >= BOARD_EVERY_S:
                    self._boards[key] = (now - BOARD_EVERY_S + RETRY_S, tickers)
                    tickers = self.board(key)
                    self._boards[key] = (now, tickers)
            out.update(dict.fromkeys(tickers))
        return list(out)
