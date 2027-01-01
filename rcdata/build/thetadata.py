"""ThetaData provider client: the local Theta Terminal v3, four shared call slots, and the Terminal's own codes.

Step 0 of the ThetaData adaptation plan (claude-coordinator
``repos/revenuechaser/store_options/plans/2026-12-09_2117_claude-a_thetadata-adaptation-plan.md``, v3.2).

**Terms.** Individual use (decision F38): no ThetaData row, body or screenshot in this public repository. The test
fixtures are invented.

**The Terminal holds the key.** It runs on the box as its own unit (``life-with-keys thetadata -- java -jar ...``);
this client sends no key and talks to ``RC_THETADATA_URL`` (default ``http://127.0.0.1:25503/v3``). Never use the
``thetadata`` Python library beside it: its login takes the Terminal's session (M46).

**One door, one limit.** The account allows 4 calls in flight for every process together. Each call holds one of
four ``flock`` slot files in ``RC_THETADATA_SLOTS`` (default ``/run/lock/rc-thetadata``) for its whole length; the
research gate on the box takes the same files. A caller that cannot open the slot folder makes no call (fails closed).
A run's slot waits add up; past ``SLOT_RUN_BUDGET_S`` the run stops as a skip and gives the build lock back (#2084).

**Answers.** 200 = rows. 472 = no data: an empty answer, returned to the caller. 474 / 571 (Terminal disconnected or
restarting) and a transport error are retried after 5, 15 and 45 s; once one call spent that ladder the circuit is
open, the next call is a single probe, and a failed probe stops the pass. 429 = the Terminal's queue is full: wait and
retry. 570 = too large: raised as :class:`TooLarge` so the caller splits. 471, 476, 478 stop the pass.
Codes: claude-coordinator ``_V2plan/providers/thetadata/README.md``.

Counting and logging go through :func:`base.http_get`: one ``request_log`` row and one ``provider_calls_daily``
count per call.
"""
from __future__ import annotations

import contextlib
import csv
import io
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

import httpx

from ...core.config import to_float
from . import base

try:
    import fcntl
except ImportError:  # pragma: no cover - POSIX only
    fcntl = None  # type: ignore[assignment]

PROVIDER = "thetadata"
BASE = "http://127.0.0.1:25503/v3"
BASE_ENV = "RC_THETADATA_URL"
SLOT_DIR = "/run/lock/rc-thetadata"
SLOT_ENV = "RC_THETADATA_SLOTS"
SLOTS = 4
SLOT_POLL_S = 0.05
SLOT_WAIT_S = 1800.0
#: Seconds one run may spend waiting for slots, all its calls together (#2084): past it another job holds the
#: Terminal, and the run stops as a skip (its files stay, the next pass resumes) instead of holding the build lock.
SLOT_RUN_BUDGET_S = 600.0
_SLOT_WAITED = "_thetadata_slot_waited_s"

NO_DATA = 472
TOO_LARGE = 570
RETRY_CODES = frozenset({474, 571})
STOP_CODES = {471: "no permission for this request", 476: "wrong host string",
              478: "the Terminal's session is not valid (another login took it?)"}
QUEUE_FULL = 429
RETRY_WAITS_S = (5.0, 15.0, 45.0)
AGAIN_S = 5 * 60.0
QUEUE_WAIT_S = 2.0
QUEUE_TRIES = 30
_ACCEPT = (NO_DATA, TOO_LARGE, QUEUE_FULL, *RETRY_CODES, *STOP_CODES)
_CIRCUIT = "_thetadata_circuit_open"

NY = ZoneInfo("America/New_York")
_RIGHTS = {"C": "C", "CALL": "C", "P": "P", "PUT": "P"}


class TooLarge(base.SourceError):
    """570: the Terminal refuses the request as too large; the caller splits it (``trade_quote`` only)."""


def base_url() -> str:
    return (os.getenv(BASE_ENV) or BASE).strip().rstrip("/")


def slot_dir() -> Path:
    return Path(os.getenv(SLOT_ENV) or SLOT_DIR)


class NoSlot(base.SourceError):
    """No slot came free within the wait: no call was made."""


@contextlib.contextmanager
def slot(folder: Path | None = None, *, wait_s: float = SLOT_WAIT_S, clock=time.monotonic,
         sleep=time.sleep) -> Iterator[int]:
    """Hold one of the ``SLOTS`` lock files for the length of the block; yields its number.

    Raises ``SourceError`` without a call when the folder or a slot file cannot be opened, or when no slot came free
    within ``wait_s``.
    """
    if fcntl is None:  # pragma: no cover
        raise base.SourceError("thetadata slots need fcntl (POSIX)")
    folder = folder or slot_dir()
    if not folder.is_dir():
        raise base.SourceError(f"thetadata: slot folder {folder} missing; no call made (the Terminal unit makes it)")
    fds = []
    try:
        for n in range(SLOTS):
            try:
                fds.append(os.open(folder / f"slot-{n}.lock", os.O_CREAT | os.O_RDWR, 0o664))
            except OSError as e:
                raise base.SourceError(f"thetadata: cannot open slot {n} in {folder}: {e}; no call made") from e
        deadline = clock() + wait_s
        while True:
            for n, fd in enumerate(fds):
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                try:
                    yield n
                finally:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                return
            if clock() >= deadline:
                raise NoSlot(f"thetadata: no free slot in {folder} for {wait_s:.0f} s; no call made")
            sleep(SLOT_POLL_S)
    finally:
        for fd in fds:
            os.close(fd)


def _once(ctx: base.RunContext, url: str, params: dict) -> httpx.Response | None:
    """One call under one slot; ``None`` for a transport error (logged and counted by ``http_get``).

    The slot waits of a run add up against ``SLOT_RUN_BUDGET_S``; when it is spent the run stops (a skip).
    """
    waited = ctx.pending.get(_SLOT_WAITED, 0.0)
    left = SLOT_RUN_BUDGET_S - waited
    stop = (f"thetadata: this run waited {SLOT_RUN_BUDGET_S:.0f} s for a free slot; another job holds the "
            "Terminal. Stopped; the files so far stay and the next pass resumes")
    if left <= 0:
        raise base.ProviderStop(stop, failed=False)
    t0 = time.monotonic()
    try:
        with slot(wait_s=left):
            # shortcut: worker threads add to this total unguarded; a lost add lets a run wait a little longer.
            ctx.pending[_SLOT_WAITED] = waited + (time.monotonic() - t0)
            try:
                return base.http_get(ctx, PROVIDER, url, params, attempts=1, accept=_ACCEPT, follow_redirects=False)
            except base.SourceError as e:
                if e.transport:
                    return None
                raise
    except NoSlot:
        ctx.pending[_SLOT_WAITED] = SLOT_RUN_BUDGET_S
        raise base.ProviderStop(stop, failed=False) from None


def get(ctx: base.RunContext, path: str, params: dict | None = None) -> httpx.Response:
    """GET ``<base>/<path>`` as CSV. Returns a 200 or a 472 (no data); raises as the module docstring says."""
    url = f"{base_url()}/{path.lstrip('/')}"
    params = {**(params or {}), "format": "csv"}
    if path.rstrip("/").endswith("trade_quote"):
        params["exclusive"] = "true"   # M45: the NBBO strictly before the trade
    probe = bool(ctx.pending.get(_CIRCUIT))
    waits = () if probe else RETRY_WAITS_S
    last = "no answer"
    queued = 0
    attempt = 0
    while True:
        r = _once(ctx, url, params)
        status = None if r is None else r.status_code
        if status is not None and (status < 300 or status == NO_DATA):
            ctx.pending[_CIRCUIT] = False
            return r
        if status in STOP_CODES:
            raise base.ProviderStop(f"thetadata HTTP {status}: {STOP_CODES[status]}", failed=True)
        if status == TOO_LARGE:
            raise TooLarge(f"thetadata {path}: HTTP 570, too large; split it", status=status)
        if status == QUEUE_FULL and queued < QUEUE_TRIES:
            queued += 1
            ctx.sleep(QUEUE_WAIT_S)
            continue
        if status is None or status in RETRY_CODES:
            last = "transport error" if status is None else f"HTTP {status}"
            if attempt < len(waits):
                ctx.sleep(waits[attempt])
                attempt += 1
                continue
            ctx.count(PROVIDER, failures=1, logged=True)
            if probe:
                raise base.ProviderStop(f"thetadata: the Terminal still answers {last} after the retries; "
                                        "pass stopped", failed=True)
            ctx.pending[_CIRCUIT] = True
            raise base.SourceError(f"thetadata {path}: {last} after {len(waits)} retries", status=status,
                                   transport=status is None)
        raise base.SourceError(f"thetadata {path}: HTTP {status}", status=status)


def ask_again(ctx: base.RunContext, ask, failed: dict) -> dict:
    """The few ``failed`` jobs of a pass (``{job: error}``) once more after a pause, through ``ask(job)`` (an error or
    None); those that failed again. One at a time and with the circuit closed: the other jobs answered, so a job that
    fails says nothing about the Terminal. Past ``AGAIN_S`` the rest keep their first error."""
    ctx.sleep(RETRY_WAITS_S[-1])
    start, still = ctx.clock(), {}
    for job, error in failed.items():
        ctx.pending[_CIRCUIT] = False
        if ctx.clock() - start < AGAIN_S:
            error = ask(job)
        if error:
            still[job] = error
    ctx.pending[_CIRCUIT] = False
    return still


def rows(r: httpx.Response) -> list[dict[str, str]]:
    """The CSV rows of an answer; a 472 is no rows, and the trailing blank line is dropped (M46)."""
    if r.status_code == NO_DATA:
        return []
    return _parsed(r.text)


def _parsed(text: str) -> list[dict[str, str]]:
    return [row for row in csv.DictReader(io.StringIO(text)) if any(row.values())]


def stored_rows(path: Path) -> list[dict[str, str]]:
    """``rows`` of an answer kept as a raw file, none without the file."""
    return _parsed(base.read_raw(path).decode("utf-8")) if path.exists() else []


def positive(v) -> float | None:
    """A number above 0, else None: ThetaData writes 0 for a price or a volatility it does not have."""
    x = to_float(v)
    return x if x is not None and x > 0 else None


def right(token: str) -> str:
    """``C`` or ``P`` from any spelling the Terminal sends (``PUT`` measured in M44)."""
    try:
        return _RIGHTS[str(token).strip().upper()]
    except KeyError:
        raise base.SourceError(f"thetadata: unknown right {token!r}") from None


def ny_time(stamp: str) -> datetime:
    """A Terminal timestamp (New York wall time, no offset; M45) as an aware datetime. Never read as UTC."""
    t = datetime.fromisoformat(stamp)
    if t.tzinfo is not None:
        raise base.SourceError(f"thetadata: timestamp {stamp!r} carries an offset; New York wall time expected")
    return t.replace(tzinfo=NY)
