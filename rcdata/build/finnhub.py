"""Finnhub provider client (``finnhub.io/api/v1``): key header, cross-process file pacer, and hard stops (#1854).

**Terms (N1).** Personal use only. No Finnhub row, value, response body or screenshot may appear in this public
repository's issues, PRs, fixtures or logs; any real-data check runs on the server and its summary goes to the owner
in chat only.

**Identity rule (N3).** Every per-ticker dataset asks the spine's ticker of the fetch day
(``fundamentals.estimates.companies()``: the shortest ticker per CIK), stamps ``cik``, the asked ``ticker`` and
``source_as_of`` on every row, and never keys a row by a ``symbol`` field of Finnhub's answer.

**Dataset contract.** Every Finnhub dataset declares ``providers = ("finnhub",)``, fetches only through
:func:`get`, writes each answer's raw file before the next call so a stop preserves what was staged, and never
catches ``BaseException`` or :class:`base.ProviderStop`.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from ...core import config, credentials
from .. import caps
from . import base

try:
    import fcntl
except ImportError:  # pragma: no cover - POSIX only
    fcntl = None  # type: ignore[assignment]

PROVIDER = "finnhub"
BASE = "https://finnhub.io/api/v1"
BASE_ENV = "RC_FINNHUB_BASE"
LOCK_FILE = "finnhub.pace.lock"
STATE_FILE = "finnhub.pace.json"
CORRUPT_AHEAD_S = 86400.0

#: HTTP status -> ``(stop_seconds, failed, message)``.
STOPS: dict[int, tuple[float, bool, str]] = {
    429: (60, False, "finnhub answered 429: no call for 60 s"),
    401: (900, True, f"{base.KEY_REFUSED} (finnhub HTTP 401)"),
    403: (900, True, "finnhub HTTP 403: this plan may not read the endpoint; no call for 900 s"),
}

#: No stop lasts longer; a ``stop_until`` further ahead was written under a wrong wall clock.
MAX_STOP_S = max(seconds for seconds, _, _ in STOPS.values())


def headers() -> dict[str, str]:
    """The one key header (``X-Finnhub-Token``); ``SourceError`` naming the variable, never a value, when unset."""
    key = credentials.key_for(PROVIDER)
    if not key:
        raise base.SourceError(credentials.missing_message(PROVIDER))
    return {"X-Finnhub-Token": key}


class FilePacer:
    """Cross-process pacer backed by ``finnhub.pace.lock`` (never renamed) and ``finnhub.pace.json`` (atomic replace).

    Uses a wall clock because separate OS processes share no monotonic clock. ``wait()`` re-reads the state after every
    sleep so a stop written by a peer holds sleeping callers too.
    """

    def __init__(self, folder: Path | str, spacing_s: float,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], Any] = time.sleep) -> None:
        self.folder = Path(folder)
        self.spacing_s = float(spacing_s)
        self.lock_path = self.folder / LOCK_FILE
        self.state_path = self.folder / STATE_FILE
        self._clock = clock
        self._sleep = sleep

    @contextlib.contextmanager
    def _lock(self):
        if fcntl is None:
            raise base.SourceError(f"finnhub pacer requires fcntl (POSIX) for {self.lock_path}")
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o666)
        except OSError as e:
            raise base.SourceError(f"finnhub pacer cannot open {self.lock_path}: {e}") from e
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError as e:
                raise base.SourceError(f"finnhub pacer cannot lock {self.lock_path}: {e}") from e
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _read(self) -> dict[str, Any]:
        try:
            raw = self.state_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"next": 0, "stop_until": 0, "stop_why": "", "stop_failed": False}
        except OSError as e:
            raise base.SourceError(f"finnhub pacer cannot read {self.state_path}: {e}") from e
        try:
            data = json.loads(raw)
        except ValueError as e:
            raise base.SourceError(f"finnhub pacer state is not valid JSON: {self.state_path}") from e
        if not isinstance(data, dict):
            raise base.SourceError(f"finnhub pacer state is not a JSON object: {self.state_path}")
        raw_next = data.get("next", 0)
        raw_stop = data.get("stop_until", 0)
        raw_why = data.get("stop_why", "")
        raw_failed = data.get("stop_failed", False)
        if isinstance(raw_next, bool) or not isinstance(raw_next, (int, float)) or not math.isfinite(raw_next):
            raise base.SourceError(f"finnhub pacer state has invalid 'next': {self.state_path}")
        if isinstance(raw_stop, bool) or not isinstance(raw_stop, (int, float)) or not math.isfinite(raw_stop):
            raise base.SourceError(f"finnhub pacer state has invalid 'stop_until': {self.state_path}")
        if not isinstance(raw_why, str):
            raise base.SourceError(f"finnhub pacer state has invalid 'stop_why': {self.state_path}")
        if not isinstance(raw_failed, bool):
            raise base.SourceError(f"finnhub pacer state has invalid 'stop_failed': {self.state_path}")
        return {
            "next": float(raw_next) if raw_next else 0,
            "stop_until": float(raw_stop) if raw_stop else 0,
            "stop_why": raw_why,
            "stop_failed": raw_failed,
        }

    def _write(self, state: dict[str, Any]) -> None:
        payload = json.dumps(
            {
                "next": state["next"],
                "stop_until": state["stop_until"],
                "stop_why": state["stop_why"],
                "stop_failed": bool(state["stop_failed"]),
            },
            sort_keys=True,
        )
        tmp = self.state_path.with_name(f"{self.state_path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError as e:
            raise base.SourceError(f"finnhub pacer cannot write {self.state_path}: {e}") from e

    def wait(self) -> float:
        """Wait until the next slot is due and no stop is live, advance ``next``, and return the send timestamp."""
        while True:
            with self._lock():
                state = self._read()
                now = self._clock()
                if state["next"] > now + CORRUPT_AHEAD_S:
                    raise base.SourceError(f"finnhub pacer state 'next' is more than a day ahead: {self.state_path}")
                if state["stop_until"] > now + MAX_STOP_S:
                    raise base.SourceError(f"finnhub pacer state 'stop_until' is further ahead than any stop "
                                           f"lasts: {self.state_path}")
                if now < state["stop_until"]:
                    raise base.ProviderStop(state["stop_why"], failed=state["stop_failed"])
                if state["next"] > now + self.spacing_s:
                    # Wall clock stepped back: clamp the file's next slot to one spacing from now so we sleep once.
                    state["next"] = now + self.spacing_s
                    self._write(state)
                next_ = state["next"]
                if now >= next_:
                    state["next"] = now + self.spacing_s
                    self._write(state)
                    return now
            self._sleep(next_ - now)

    def stop(self, seconds: float, why: str, failed: bool) -> None:
        """Record a shared stop across all processes on this pace file, preserving ``next``."""
        with self._lock():
            state = self._read()
            now = self._clock()
            until = now + seconds
            live = now < state["stop_until"]
            if live and base.KEY_REFUSED in state["stop_why"] and base.KEY_REFUSED not in why:
                return
            if until <= state["stop_until"]:
                return
            state["stop_until"] = until
            state["stop_why"] = why
            state["stop_failed"] = bool(failed)
            self._write(state)


def pacer(ctx: base.RunContext) -> FilePacer:
    """The run's shared :class:`FilePacer` under ``config.MARKET_DIR``, paced from ``caps.WINDOWS``."""
    key = f"_pacer_{PROVIDER}"
    if key not in ctx.pending:
        requests, seconds = caps.WINDOWS[PROVIDER]
        ctx.pending[key] = FilePacer(Path(config.MARKET_DIR), 1.1 * seconds / requests)
    return ctx.pending[key]


def get(ctx: base.RunContext, path: str, params: dict | None = None) -> httpx.Response:
    """GET ``BASE + path`` through the shared file pacer, with hard stops on 401/403/429 and 5xx/transport retries."""
    if params and any(str(k).lower() == "token" for k in params):
        raise ValueError("finnhub.get: do not pass 'token' in params; the key is sent in X-Finnhub-Token")
    auth = headers()
    pace = pacer(ctx)
    url = (os.getenv(BASE_ENV) or BASE).strip().rstrip("/") + path
    for attempt in range(1, 4):
        try:
            # no redirect is followed: it would carry the key header to the new host and skip the pacer
            r = base.http_get(ctx, PROVIDER, url, params, headers=auth, keyed=True, attempts=1, pacer=pace,
                              follow_redirects=False)
            if 300 <= r.status_code < 400:
                raise base.SourceError(f"{PROVIDER} {path}: HTTP {r.status_code}, a redirect, not followed",
                                       status=r.status_code)
            return r
        except base.SourceError as e:
            if e.status in STOPS:
                seconds, failed, why = STOPS[e.status]
                pace.stop(seconds, why, failed)
                raise base.ProviderStop(why, failed=failed) from None
            if not (e.transport or (e.status or 0) >= 500) or attempt == 3:
                raise
            ctx.sleep(base.HTTP_BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("unreachable")  # pragma: no cover
