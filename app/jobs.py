"""In-process job queue for the dashboard — sequential, non-blocking module runs.

Two lanes, one worker each: the **short** lane (every ordinary Fetch) and the
**long** lane (multi-minute to multi-hour jobs: 13F ingest, universe refresh,
EDGAR 10-K sync). Within a lane jobs run one at a time — no UW rate-limit
collisions — while a two-hour ingest can no longer hold every other Fetch
hostage. Jobs are tracked in an in-memory registry with a lock; statuses are
``queued -> running -> done|error|cancelled``, or ``queued -> cancelled``.

Cancel and deadline (#243, PL4) are cooperative. A queued job is cancelled at once. A running job gets its stop
token set (``core/job_control.py``) and ends ``cancelled`` at the runner's next checkpoint (a phase boundary, or the
next ticker in a scan pool). A job may carry a deadline (``register(deadline_s=...)``, overridable per ``submit``;
none by default); past it, the next checkpoint ends the job ``error`` with a message naming the deadline and the
phase. Nothing is interrupted mid-write, so the lane takes its next job once the runner has stopped.

The in-memory registry is cleared on server restart. The ``job_runs`` row each job left in the old raw.duckdb went
with that file (#860); since #136 a job's run is a row of ``ops.job_runs2`` instead (``job`` = the job's module,
``trigger`` = ``dashboard``), with what the run counted in ``counts``.
"""
import itertools
import logging
import queue
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from revenuechaser.core import credentials, job_control, ledger, rawstore
from revenuechaser.core.providers import evren
from revenuechaser.core.providers.unusual_whales import BREAKER_THRESHOLD, UWClient

logger = logging.getLogger(__name__)

MAX_HISTORY = 50
#: Opens the message of a "done" run whose provider calls partly failed; the Welcome freshness card reads it.
GAPS = "Finished with gaps"

_JOB_QUEUE = queue.Queue()
_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_RUNNERS: dict[str, Callable] = {}
_PRODUCES: dict[str, list[str]] = {}
_REQUIRES_UW: dict[str, bool] = {}
_REQUIRES: dict[str, tuple[str, ...]] = {}
_LANE: dict[str, str] = {}
_DEADLINE: dict[str, Optional[float]] = {}
_CANCELLABLE: dict[str, bool] = {}
_TOKENS: dict[str, job_control.StopToken] = {}   # the stop token of each running job
_WORKER_STARTED = False          # short-lane worker (name kept for callers/tests)
_LONG_QUEUE = queue.Queue()
_LONG_STARTED = False
LANES = ("short", "long")
_CURRENT = threading.local()     # the job this worker thread is executing, if any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobMessage(Exception):
    """A non-error completion signal — the job finishes "done" with an info message.

    ``counts`` (#136) is what the run did, for the Runs tab's column, and is stored exactly as
    :func:`_counts_of` stores a returned one. It is a keyword because most of the long writers end by raising
    this rather than returning: they have no return value to put counts in, and giving them one would change
    what every caller of the runner's path gets back.
    """

    def __init__(self, message: str, counts: dict | None = None):
        self.message = message
        self.counts = counts
        super().__init__(message)


def register(module: str, runner: Callable, produces: list[str], requires_uw: bool = True,
             lane: str = "short", deadline_s: Optional[float] = None, cancellable: bool = False,
             requires: tuple[str, ...] = ()) -> None:
    """Register a module runner. ``runner(uw, **params)`` returns a Path/None.

    ``requires_uw=False`` marks a module that does not need the Unusual Whales
    client; its runner receives ``uw=None`` and is not gated on an API key.
    ``lane="long"`` puts it on the long-jobs worker. ``deadline_s`` is the
    job's default deadline in seconds from its start (``None``: no deadline).
    ``cancellable=True`` marks a runner that reaches ``core.job_control``
    checkpoints, so it can stop early: only such a job accepts a cancel (or
    honours a deadline) while it runs. Any queued job can be cancelled.
    ``requires`` names the credentials the module cannot run without
    (:func:`credential_problem` checks them before a job is queued); a name
    outside ``credentials.requirement_names()`` raises, so a typo fails at
    import rather than at the first click.
    """
    if lane not in LANES:
        raise ValueError(f"unknown lane {lane!r}")
    if deadline_s is not None and not cancellable:
        raise ValueError(f"{module}: a deadline needs a runner with checkpoints (cancellable=True)")
    known = credentials.requirement_names()
    unknown = [name for name in requires if name not in known]
    if unknown:
        raise ValueError(f"{module}: unknown credential requirement(s) {', '.join(map(repr, unknown))}")
    _RUNNERS[module] = runner
    _PRODUCES[module] = produces
    _REQUIRES_UW[module] = requires_uw
    _REQUIRES[module] = tuple(requires)
    _LANE[module] = lane
    _DEADLINE[module] = deadline_s
    _CANCELLABLE[module] = cancellable


def credential_problem(module: str) -> Optional[str]:
    """The first declared requirement the module does not meet, or ``None``.

    Requirements are checked in the order the module declared them, so the message names the credential to fix
    first. Presence only (`credentials.problem`): no request, no key value.
    """
    for name in _REQUIRES.get(module, ()):
        message = credentials.problem(name)
        if message:
            return message
    return None


def current_job_id() -> Optional[str]:
    """Id of the job running on this thread, ``None`` outside a job.

    The forecast ledger stamps it as ``run_id``.
    """
    return getattr(_CURRENT, "job_id", None)


def _change_writer():
    """(job id, module) of the job on this worker thread, or None outside a job (the store's change capture)."""
    job_id = current_job_id()
    if not job_id:
        return None
    with _LOCK:
        job = _JOBS.get(job_id)
    return job_id, (job or {}).get("module")


rawstore.set_change_writer(_change_writer)


def run_id() -> str:
    """The ``run_id`` a writer stamps on its rows: the running job's id, else a fresh one.

    Inside a job it equals the job's id.
    The id is per thread: call it once on the runner thread and pass it down. A pool thread started by a runner
    gets a fresh, unrelated id.
    """
    return current_job_id() or ledger.new_run_id()


def active_id(modules: tuple[str, ...]) -> Optional[str]:
    """Id of a queued or running job of one of ``modules``, else ``None``."""
    with _LOCK:
        for j in _JOBS.values():
            if j.get("module") in modules and j.get("status") in ("queued", "running"):
                return j["id"]
    return None


def registered() -> tuple[str, ...]:
    """The module names a runner is registered under, in registration order."""
    return tuple(_RUNNERS)


def modules_of(tab: str) -> set[str]:
    """The registered jobs that write the board ``tab``."""
    return {module for module, tabs in _PRODUCES.items() if tab in tabs}


def active_job(modules: tuple[str, ...]) -> Optional[dict]:
    """The queued or running job of one of ``modules``, as a view, else ``None`` (#165).

    What the Settings panel needs to offer a Stop on a scheduled row: the id to cancel, and the ``status`` and
    ``cancellable`` that decide whether :func:`cancel` would take it.
    """
    with _LOCK:
        for j in _JOBS.values():
            if j.get("module") in modules and j.get("status") in ("queued", "running"):
                return _view(j)
    return None


def has_active(modules: tuple[str, ...]) -> bool:
    """True while a job of one of ``modules`` is queued or running."""
    return active_id(modules) is not None


def _view(job: dict) -> dict:
    """A copy of a job for callers; a running job also shows the phase it reached (caller holds _LOCK)."""
    out = dict(job)
    token = _TOKENS.get(job["id"])
    if token is not None:
        out["phase"] = token.phase
    return out


def _snapshot() -> list[dict]:
    with _LOCK:
        return [_view(j) for j in _JOBS.values()]


def submit(module: str, params: dict = None, deadline_s: Optional[float] = None) -> str:
    """Enqueue a job; returns its id. Status becomes 'queued'.

    ``deadline_s`` overrides the module's registered deadline for this job; only a cancellable module takes one.
    """
    if deadline_s is not None and not _CANCELLABLE.get(module, False):
        raise ValueError(f"{module}: a deadline needs a runner with checkpoints (cancellable=True)")
    global _WORKER_STARTED
    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "module": module,
        "params": params or {},
        "status": "queued",
        "produces": _PRODUCES.get(module, []),
        "queued_at": _utc_now(),
        "started_at": None,
        "finished_at": None,
        "error": None,
        "message": None,
        "notes": [],
        "lane": _LANE.get(module, "short"),
        "deadline_s": deadline_s if deadline_s is not None else _DEADLINE.get(module),
        "deadline_at": None,
        "cancellable": _CANCELLABLE.get(module, False),
        "cancel_requested": False,
        "phase": None,
    }
    with _LOCK:
        _JOBS[job_id] = job
        _SEQ[job_id] = next(_COUNTER)
        _trim_history()
    if job["lane"] == "long":
        _LONG_QUEUE.put(job_id)
        _ensure_long_worker()
    else:
        _JOB_QUEUE.put(job_id)
        _ensure_worker()
    return job_id


def cancel(job_id: str) -> bool:
    """Cancel a queued or running job; True when the cancel was accepted.

    A queued job ends ``cancelled`` now; the worker skips it when it reaches it. A running job is not
    interrupted (runners hold store transactions and partial files): when it was registered ``cancellable``,
    its stop token is set and it ends ``cancelled`` at its next checkpoint (``core/job_control.py``); any
    other running job refuses. A finished job cannot be cancelled.
    """
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return False
        if job["status"] == "running":
            token = _TOKENS.get(job_id)
            if token is None or not job.get("cancellable"):
                return False
            token.cancel()
            job["cancel_requested"] = True
            return True
        if job["status"] != "queued":
            return False
        job.update(status="cancelled", finished_at=_utc_now())
    return True


def _trim_history() -> None:
    """Keep at most MAX_HISTORY *finished* jobs (caller holds _LOCK).

    Queued and running jobs are never evicted: dropping one made the worker skip
    it silently and the UI poll a 404. Eviction order is submission order (a
    counter), not ``queued_at`` — that has one-second resolution.
    """
    finished = [k for k, j in _JOBS.items() if j["status"] in ("done", "error", "cancelled")]
    excess = len(finished) - MAX_HISTORY             # finished jobs only: a queued or running one is no history (#2415)
    # The listener's 5-minute News pass (#673) goes first, so it cannot push every other job out of the history.
    for k in sorted(finished, key=lambda k: (_JOBS[k].get("module") != "news_headlines", _SEQ.get(k, 0)))[:max(0, excess)]:
        _JOBS.pop(k, None)
        _SEQ.pop(k, None)


_SEQ: dict[str, int] = {}
_COUNTER = itertools.count()
_WORKER_LOCK = threading.Lock()


def _ensure_worker() -> None:
    global _WORKER_STARTED
    with _WORKER_LOCK:  # two concurrent first submits must not start two workers
        if _WORKER_STARTED:
            return
        _WORKER_STARTED = True
    t = threading.Thread(target=_worker_loop, daemon=True, name="rc-jobs")
    t.start()


def _ensure_long_worker() -> None:
    global _LONG_STARTED
    with _WORKER_LOCK:
        if _LONG_STARTED:
            return
        _LONG_STARTED = True
    t = threading.Thread(target=_worker_loop, args=(_LONG_QUEUE,), daemon=True, name="rc-jobs-long")
    t.start()


def _epoch(iso: Optional[str]) -> Optional[float]:
    return datetime.fromisoformat(iso).timestamp() if iso else None


def _pid_reused(pid: int, job_lock) -> bool:
    directory = Path(rawstore.STORE_DIR)
    if not directory.is_dir():
        return False
    reused = False
    for path in directory.glob("*.lock"):
        lock_pid, token, start = job_lock._read_owner(path)
        if lock_pid != pid or not start:
            continue
        if job_lock._holder_live(lock_pid, token, start):
            return False
        reused = True
    return reused


def _counts_of(result) -> dict | None:
    """Counts a runner already returned, or None.

    Runners return a path, None, or (rarely) a dict. Only a non-empty ``counts`` dict is
    stored: an empty one is the same as none, and a half-filled invention is worse.
    """
    if not isinstance(result, dict):
        return None
    counts = result.get("counts")
    if isinstance(counts, dict) and counts:
        return counts
    return None


#: ``column_fill.after_job``, set by ``app/dashboard.py``: that module imports the boards. Were it imported here, every board
#: change would reach the root conftest and each push would run the full suite (``scripts/select_tests.py``).
count_columns: Callable[[list[str]], dict] = lambda _boards: {}


def _with_fill(module: str, counts: dict | None) -> dict | None:
    """``counts`` with how many rows of each shown column have a value on the boards this job wrote, as ``fill``
    (``app/column_fill.py``, #2910). A fault there is logged and never fails the job."""
    try:
        fill = count_columns(_PRODUCES.get(module) or [])
    except Exception:  # noqa: BLE001 - the board is written; a count must not turn its job red
        logger.exception("column fill after %s", module)
        return counts
    return {**(counts or {}), "fill": fill} if fill else counts


#: The job statuses that end a run (``_run_log``).
_TERMINAL = ("done", "error", "cancelled")


def _run_log(job_id: str, fields: dict, counts: dict | None) -> None:
    """Keep the ops run log in step with a job's status change (#136).

    ``counts`` is not a job-JSON field — the dashboard poll reads that dict — so what a runner counted used to be
    dropped here, the ``job_runs`` row that kept it having gone with the old raw.duckdb (#860). It now goes to
    ``ops.job_runs2``: one row a job, opened when the job starts running and closed with its status and counts.

    Best-effort (#282): the ops store being busy or absent costs the row, never the job. The in-memory registry
    stays the dashboard's own answer, so a lost row changes nothing a page shows.
    """
    status = fields.get("status")
    if status is None and counts is None:
        return
    try:
        from revenuechaser.rcdata import ops
        with _LOCK:
            job = dict(_JOBS.get(job_id) or {})
        if status == "running":
            ops.start_run(job_id, None, "dashboard", params=job.get("params"), job=job.get("module"))
        elif status in _TERMINAL or counts is not None:
            ops.finish_run(job_id, status or "done", fields.get("error"), counts)
    except Exception:  # noqa: BLE001 — bookkeeping, never the reason a job fails
        logger.debug("could not write the run log row for job %s", job_id, exc_info=True)


def _set(job_id: str, **fields) -> None:
    """Update a job, and its row in the ops run log (``_run_log``). ``counts`` is not a job-JSON field: it goes to
    that row (#136), not into the dict the dashboard poll reads."""
    counts = fields.pop("counts", None)
    with _LOCK:
        if job_id in _JOBS:
            _JOBS[job_id].update(fields)
    _run_log(job_id, fields, counts)


def _gap_fields(uw) -> dict:
    """Job fields for a run whose provider calls partly failed (PL1 / ADR-1).

    The job still finishes "done" — the board has whatever did arrive — but the
    message (shown by the dashboard like any job message) says the board may be
    incomplete, so an outage cannot pass for a quiet market. ``{}`` when the
    client recorded no failures, or has no ``health()`` (test doubles).
    """
    health_fn = getattr(uw, "health", None)
    if not callable(health_fn):
        return {}
    try:
        health = health_fn() or {}
    except Exception:  # noqa: BLE001 - reporting must never fail the job
        return {}
    failed = int(health.get("failed") or 0)
    if failed <= 0:
        return {}
    example = ""
    first = (health.get("failures") or [None])[0]
    if first:
        why = first.get("status") or first.get("error") or "error"
        example = f" (e.g. {first.get('endpoint', '')}: {why})"
    calls = int(health.get("calls") or failed)
    stopped = ""
    if health.get("breaker_open"):
        skipped = int(health.get("skipped_calls") or 0)
        stopped = (f" The client stopped sending requests after {BREAKER_THRESHOLD} failures in a row"
                   f" ({skipped} calls were never sent).")
    message = (f"{GAPS}: {failed} of {calls} Unusual Whales calls failed{example}.{stopped} "
               "The board may be incomplete — run Fetch again later.")
    return {"message": message, "provider_health": health}


def _with_freeze_notes(fields: dict) -> dict:
    """Put this job's forecast-freeze notes (``core.ledger``) in the job's own ``notes`` list.

    A freeze reports through notes, not through ``JobMessage``: ``run_universe_refresh`` runs three
    boards in a row and an exception from the first would stop the others.

    Not in ``message``: the dashboard opens a modal ``alert()`` for every finished job that has one
    (``templates/dashboard.html``, ``poll``), so a "not frozen" sentence would pop up after every Fetch of
    Swing, Fundamentals, AG and the universe, which have no message on main. ``notes`` is served by
    ``/api/jobs`` and each note is also a ``forecast ledger:`` line in the Server log (Logs tab).
    """
    notes = ledger.take_notes()
    return {**fields, "notes": notes} if notes else fields


def execute(job_id: str) -> None:
    """Run one queued job to completion, recording its outcome.

    Split out of ``_worker_loop`` so a caller can drive a job synchronously —
    the end-to-end harness needs a deterministic "run this and tell me how it
    went" without racing a background thread. Behaviour is unchanged; the loop
    below is now just "take an id, execute it".
    """
    with _LOCK:
        job = _JOBS.get(job_id)
        job = dict(job) if job else None
    if job is None or job["status"] != "queued":
        return  # cancelled (or unknown) before it started
    runner = _RUNNERS.get(job["module"])
    if runner is None:
        _set(job_id, status="error", error=f"unknown module {job['module']}",
             started_at=_utc_now(), finished_at=_utc_now())
        return
    token = job_control.StopToken(job.get("deadline_s"))
    token.phase = job["module"]   # a runner with phases (the universe run) names its own as it enters them
    started_at = _utc_now()
    deadline_at = None
    if token.deadline_s is not None:
        deadline_at = datetime.fromtimestamp(_epoch(started_at) + token.deadline_s, timezone.utc)
        deadline_at = deadline_at.isoformat(timespec="seconds")
    running = {"status": "running", "started_at": started_at, "deadline_at": deadline_at}
    with _LOCK:
        # The status is checked again here, in the same lock that sets "running": a cancel that came after the
        # check above marked the job cancelled, and "running" must not overwrite that (05.2-F3).
        current = _JOBS.get(job_id)
        if current is None or current["status"] != "queued":
            return
        _TOKENS[job_id] = token   # before "running": a cancel that sees "running" must find the token
        current.update(running)
    _run_log(job_id, running, None)
    ledger.take_notes()           # a note a previous job left on this worker thread must not leak in
    _CURRENT.job_id = job_id
    uw = None
    outer_token = job_control.bind(token)
    try:
        # Only UW jobs get a client: building one costs ~0.4 s (a fresh HTTPS
        # pool), and its key check is cached across the submit-time probe.
        if _REQUIRES_UW.get(job["module"], True):
            uw = UWClient()
            ok, message = uw.verify()
            if not ok:
                _set(job_id, status="error", error=message, finished_at=_utc_now())
                return
        result = runner(uw, **job["params"])
        fields = _with_freeze_notes(_gap_fields(uw))
        if token.cancel_requested:  # the cancel came after the runner's last checkpoint: it ran to the end
            fields = {**fields, "notes": fields.get("notes", []) + [
                "The cancel came after the last safe stopping point; the run finished."]}
        counts = _with_fill(job["module"], _counts_of(result))
        if counts is not None:
            fields["counts"] = counts
        _set(job_id, status="done", finished_at=_utc_now(), **fields)
    except JobMessage as exc:
        gap = _gap_fields(uw)
        if gap:
            gap["message"] = f"{exc.message} {gap['message']}"
        fields = _with_freeze_notes(gap or {"message": exc.message})
        counts = _with_fill(job["module"], _counts_of({"counts": exc.counts}))
        if counts is not None:
            fields["counts"] = counts                   # #136: a runner that ends with a message, not a return
        _set(job_id, status="done", finished_at=_utc_now(), **fields)
    except job_control.JobStopped as exc:
        # Stopped at a checkpoint: a freeze that already ran stays visible, as for an error below.
        fields = _with_freeze_notes({})
        if isinstance(exc, job_control.JobCancelled):
            logger.info("job %s cancelled: %s", job_id, exc.message)
            _set(job_id, status="cancelled", message=exc.message, finished_at=_utc_now(), **fields)
        else:
            logger.warning("job %s stopped: %s", job_id, exc.message)
            error = exc.message
            if fields:
                error = f"{error} (before the stop: {' '.join(fields['notes'])})"
            _set(job_id, status="error", error=error, finished_at=_utc_now(), **fields)
    except Exception as exc:  # noqa: BLE001 — job boundary
        logger.exception(f"job {job_id} failed")
        # A freeze that already happened ("Froze 4,251 AG rows...") before a later step raised stays visible.
        # The dashboard shows a failed job's ``error`` and nothing else, so the notes go there as well.
        fields = _with_freeze_notes({})
        error = str(exc)
        if fields:
            error = f"{error} (before the error: {' '.join(fields['notes'])})".strip()
        _set(job_id, status="error", error=error, finished_at=_utc_now(), **fields)
    finally:
        job_control.bind(outer_token)
        with _LOCK:
            _TOKENS.pop(job_id, None)
            if job_id in _JOBS:
                _JOBS[job_id]["phase"] = token.phase   # the phase it reached stays in the job JSON
        _CURRENT.job_id = None
        if uw is not None:
            try:
                getattr(uw, "close", lambda: None)()
            except Exception:  # noqa: BLE001 — the job's outcome is already recorded
                logger.warning("job %s: closing the UW client failed", job_id, exc_info=True)


def _worker_loop(q: "queue.Queue | None" = None) -> None:
    q = q if q is not None else _JOB_QUEUE
    while True:
        job_id = q.get()
        try:
            execute(job_id)
        except Exception:  # noqa: BLE001 — one job's error must not end the lane (05.2-F4)
            # The worker is started once and never restarted (``_ensure_worker``): a raise here used to end the thread,
            # and every later job in this lane stayed queued until a restart.
            logger.exception("job %s: the worker caught an error outside the job's own handling", job_id)
            # A job left "running" here would hold its module (``active_id``) until a restart: it ends "error".
            with _LOCK:
                _TOKENS.pop(job_id, None)
                job = _JOBS.get(job_id)
                ended = job is None or job["status"] in _TERMINAL
            if not ended:
                _set(job_id, status="error", error="the job runner failed outside the job; see the server log",
                     finished_at=_utc_now())
        finally:
            q.task_done()


def get(job_id: str) -> Optional[dict]:
    with _LOCK:
        j = _JOBS.get(job_id)
        return _view(j) if j else None


def list_jobs() -> list[dict]:
    rows = _snapshot()
    rows.sort(key=lambda r: r.get("queued_at", ""))
    return rows


#: The locks of a run that asks the SEC reads' questions. It writes raw files and Parquet, no store, and takes hours.
_READER_LOCKS = frozenset(("rcdata_fetch_sec_reads", "sec_reads_ask"))


def in_the_way(reasons: list[str], wait_for: tuple[str, ...] = ()) -> list[str]:
    """The reasons of :func:`idle` that a Fetch waits for: all but the locks that write no store (``job_lock.WRITES``: an
    SEC reads round, a fetch-only run; #3138), which are held for hours. ``wait_for`` names the locks, by prefix, that the
    caller waits for all the same. A serving kind's lock counts always: its file is being replaced.

    The marker of a process that holds a lock is let by beside the board files: a fetch-only run leaves it there by reading
    the watch lists, and it stands until the process ends. What such a process writes is what its locks say."""
    from revenuechaser.core import job_lock

    locks = {r: m.groups() for r in reasons if (m := re.match(r"job lock (\S+) held by pid (\d+)", r))}
    holders = {pid for _, pid in locks.values()}

    def counts(reason: str) -> bool:
        if reason in locks:
            name = locks[reason][0]
            return bool(job_lock.writes_of(name)) or name.startswith(("rcdata_kind_", *wait_for))
        marker = re.match(r"process pid (\d+) uses .*[/\\]boards$", reason)
        return not (marker and marker[1] in holders)
    return [r for r in reasons if counts(r)]


def idle() -> tuple[bool, list[str]]:
    """``(True, [])`` when nothing writes a store now, else ``(False, reasons)``: the deploy gate's question (F8 A).
    A run of the SEC reader does not count; :func:`beside` names it.

    Three probes, all checks only: a dashboard job queued or running; every ``core/job_lock`` name held, by any
    process (``job_lock.holders()``, so a systemd writer the job list never sees counts); and a live
    ``.rc-proc-<pid>`` marker of another process in either store dir, the board files' and the market dir of
    ``rcdata``. A marker whose pid is gone (or reused) is a leftover and does not count.
    """
    reasons = _reasons()
    apart = set(_reader(reasons))
    reasons = [r for r in reasons if r not in apart]
    return not reasons, reasons


def beside() -> list[str]:
    """The locks and markers of a running SEC reader, which :func:`idle` leaves out. Before a deploy it is stopped by pausing
    its dataset (``POST /api/build/schedule/sec/reads/pause``): it stores what it has read and ends."""
    return _reader(_reasons())


def _reader(reasons: list[str]) -> list[str]:
    """Those of ``reasons`` that are the SEC reader's: its locks, EVREN's turn when it holds it (a News job may), and its
    process's marker beside the board files unless that process holds another lock as well (a round inside a store build)."""
    locks = {r: m.groups() for r in reasons if (m := re.match(r"job lock (\S+) held by pid (\d+)", r))}
    asks = {pid for name, pid in locks.values() if name in _READER_LOCKS}
    pids = asks - {pid for name, pid in locks.values() if name not in (*_READER_LOCKS, evren.TURN_LOCK)}
    return [r for r in reasons if (locks[r][0] in _READER_LOCKS or locks[r][0] == evren.TURN_LOCK and locks[r][1] in asks if r in locks else
                                   (m := re.match(r"process pid (\d+) uses .*[/\\]boards$", r)) is not None and m[1] in pids)]


def _reasons() -> list[str]:
    from revenuechaser.core import config, job_lock

    reasons = [f"job {j.get('module')} {j.get('status')} ({j.get('id')})" for j in list_jobs()
               if j.get("status") in ("queued", "running")]
    reasons += [f"job lock {name} held by pid {pid}" for name, pid in sorted(job_lock.holders())]
    for d in dict.fromkeys((Path(rawstore.STORE_DIR) / "boards", Path(config.MARKET_DIR))):
        reasons += [f"process pid {pid} uses {d}" for pid in rawstore._peer_pids(d / "any.duckdb")]
    return reasons
