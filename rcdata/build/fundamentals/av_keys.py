"""Alpha Vantage keys, each used from one fixed exit IP (avo, 7 Dec 2026 00:31-00:36 Amsterdam).

Alpha Vantage's customer service gave avo three more free keys beside ``ALPHAVANTAGE_API_KEY``. avo's words at
00:36 were "her key tek bir IP ile kullanılsın istiyorum": one key, one IP. Key 1 stays on the home IP. Keys 2-4
each go only through their own VPN container's proxy (home-server ``docs/vpn-containers.md``: ``life-vpn-av2..4``
on 127.0.0.1:8889-8891). A key whose proxy does not answer is left out of the run. It is never sent from another IP.

Each key has its own day counter (``ops.provider_calls_daily`` under ``alphavantage``, ``alphavantage-2`` ...) with the
free tier's 25 a day (``caps.KEY_COUNTERS``), and its own pacer (``transcripts.AV_PACE``, one call every 2 s).
"""
from __future__ import annotations

import os
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .. import base

#: ``(day counter, environment name, proxy)``. The first is the original key and counter, unchanged.
KEYS = (("alphavantage", "ALPHAVANTAGE_API_KEY", None),
        ("alphavantage-2", "ALPHAVANTAGE_API_KEY_2", "http://127.0.0.1:8889"),
        ("alphavantage-3", "ALPHAVANTAGE_API_KEY_3", "http://127.0.0.1:8890"),
        ("alphavantage-4", "ALPHAVANTAGE_API_KEY_4", "http://127.0.0.1:8891"))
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


def pool(ctx: base.RunContext) -> list[Key]:
    """The keys this run may use: set in the environment and, for a proxied key, its proxy up."""
    out = []
    for counter, env, proxy in KEYS:
        value = (os.getenv(env) or "").strip()
        if not value:
            continue
        if proxy is not None and not proxy_up(proxy):
            ctx.notes.append(f"{counter}: its proxy {proxy} is down, the key is not used today")
            continue
        out.append(Key(counter, value, proxy))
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
