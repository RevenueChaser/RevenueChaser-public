"""Alpha Vantage keys, each used from one fixed exit IP (avo, 7 Dec 2026 00:31-00:36 Amsterdam).

Alpha Vantage's customer service gave avo more free keys beside ``ALPHAVANTAGE_API_KEY``: 2-4 at 00:31, 5-10 at 02:30. avo's words at
00:36 were "her key tek bir IP ile kullanılsın istiyorum": one key, one IP. Key 1 stays on the home IP. Keys 2-10
each go only through their own VPN container's proxy (home-server ``docs/vpn-containers.md``: ``life-vpn-av2..10``
on 127.0.0.1:8889-8897). A key whose proxy does not answer is left out of the run. It is never sent from another IP.

Each key has its own day counter (``ops.provider_calls_daily`` under ``alphavantage``, ``alphavantage-2`` ...) with the
free tier's 25 a day (``caps.KEY_COUNTERS``), and its own pacer (``transcripts.AV_PACE``, one call every 2 s).

**A proxied key rests a full 24 hours after its last call** (``ready``). On 22 Dec 2026 most keys, opened again 22.9 to
23.99 hours after the day before, were refused, and the day brought 230 transcripts; on 23 Dec they had rested 24 hours
and the day was full. The marks ``raw/alphavantage/keys/<counter>.called`` and ``.refused`` hold the two times, so the
day counter holds only requests that were sent.
"""
from __future__ import annotations

import os
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ... import caps, ops
from .. import base
from . import common

#: ``(day counter, environment name, proxy)``. The first is the original key and counter, unchanged.
#: Key n (2-10) goes through ``life-vpn-av<n>`` on port 8887 + n (8889 ... 8897); keys 11-60 (avo, 7 Dec 2026 17:13,
#: 50 more keys, 25 a day each; 61-78: 18 more, avo 8 Dec 2026 02:13; 79-138: 60 more, avo 8 Dec 2026 21:37, sharing
#: the exits of keys 2-61 in home-server's rotation) through ``life-vpn-av<n>`` on port 8900 + n (8911 ... 9038; 8898
#: is ``life-vpn-uw``). 139-208 (70 more, avo, 24 Dec 2026 10:05) and 209-288 (40 and 40 more, avo, 26 Dec 2026)
#: on port 19000 + n (19139 ... 19288): 8900 + n would meet Prometheus (9090) and its node exporter (9100).
KEYS = (("alphavantage", "ALPHAVANTAGE_API_KEY", None),
        *((f"alphavantage-{n}", f"ALPHAVANTAGE_API_KEY_{n}",
           f"http://127.0.0.1:{(8887 if n <= 10 else 8900 if n <= 138 else 19000) + n}")
          for n in range(2, 289)))
COUNTERS = tuple(k[0] for k in KEYS)


@dataclass(frozen=True)
class Key:
    counter: str
    value: str
    proxy: str | None


def proxy_up(url: str) -> bool:
    """Whether the proxy's port takes a connection (the container is up); nothing is sent through it."""
    parts = urlsplit(url)
    try:
        with socket.create_connection((parts.hostname, parts.port), timeout=2.0):
            return True
    except OSError:
        return False


#: How long a key rests after its last call, and after a refusal. Alpha Vantage publishes "25 API requests per day" and
#: no reset time (its support page, read 24 Dec 2026); 24 hours is what the refusals of 21-23 Dec 2026 fit.
REST_S = 24 * 3600


def _mark_path(counter: str, what: str) -> Path:
    return common.raw_dir("alphavantage/keys") / f"{counter}.{what}"


def mark(counter: str, what: str) -> None:
    """Note that ``counter``'s key was ``called`` or ``refused`` now."""
    path = _mark_path(counter, what)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def _rested(counter: str, what: str) -> bool:
    try:
        return time.time() - _mark_path(counter, what).stat().st_mtime >= REST_S
    except OSError:
        return True                              # no mark: never called, or never refused


def ready(counter: str) -> bool:
    """Whether the key may be asked now: not refused in the last 24 hours, today's 25 not used up, and either in the
    middle of them or 24 hours past its last call."""
    # Mark before count: a run writes the count first, so a call landing between the two reads never looks like rest.
    rested = _rested(counter, "called")
    spent, calls, _ = caps.at_cap(counter)
    return _rested(counter, "refused") and not spent and (rested or calls > 0)


def rotation() -> dict[int, dict]:
    """``{n: {calls, ready, refused}}`` of keys 2-288, for home-server's ``life-av-rotate``: today's requests, whether
    the key may be open now, and whether Alpha Vantage refused it in the last 24 hours."""
    return {n: {"calls": ops.calls_today(c), "ready": ready(c), "refused": not _rested(c, "refused")}
            for n, (c, _, _) in enumerate(KEYS[1:], start=2)}


def pool(ctx: base.RunContext) -> list[Key]:
    """The keys this run may use: set in the environment and, for a proxied key, its rest over and its proxy up."""
    out, resting = [], 0
    for counter, env, proxy in KEYS:
        value = (os.getenv(env) or "").strip()
        if not value:
            continue
        # Rest first: the rotation closes the proxy of a key that is done for the day, and that is no fault (#3368).
        if proxy is not None and not ready(counter):
            resting += 1
            continue
        if proxy is not None and not proxy_up(proxy):
            ctx.notes.append(f"{counter}: its proxy {proxy} is down, the key is not used today")
            continue
        out.append(Key(counter, value, proxy))
    if resting:
        ctx.notes.append(f"{resting} key(s) not used: today's calls used up, or under 24 hours of rest")
    return out


def client(ctx: base.RunContext, key: Key) -> httpx.Client:
    """The run's HTTP client of ``key``: the run's own for the home IP, a client bound to the key's proxy otherwise."""
    if key.proxy is None:
        return ctx.http
    name = f"_av_client_{key.counter}"
    if name not in ctx.pending:
        ctx.pending[name] = httpx.Client(timeout=base.HTTP_TIMEOUT_S, follow_redirects=True, proxy=key.proxy,
                                         headers={"User-Agent": base.user_agent()})
    return ctx.pending[name]


def close(ctx: base.RunContext) -> None:
    for name in [n for n in ctx.pending if n.startswith("_av_client_")]:
        ctx.pending.pop(name).close()
