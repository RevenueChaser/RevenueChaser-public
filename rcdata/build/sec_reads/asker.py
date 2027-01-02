"""The one asker: every question's calls go out here, with one pool per provider.

**Caps.** EVREN 1 request at a time (``evren.MAX_WORKERS``; the account takes one open request per model, avo 13 Dec 2026), the DeepSeek API 8
(avo 10:44; coordinator PR #716). On homesrv LiteLLM keeps the same limits for every caller together (plan §3.4);
these pools keep them without the gate too, so a run behaves the same either way. The gate is a unit setting, not
code: both clients read their base URL from the environment (``RC_EVREN_BASE``, ``RC_DEEPSEEK_BASE``).

**The HTTP clients** are ``core/providers``' own, called with ``use_cache=False``: the tool keeps the answer itself
(``read_answer``), so ``llm_cache`` gets no rows from it. DeepSeek's off-peak gate is in its client
(``deepseek.peak_blocked``) and is read here once before the first call.

**One model job at a time** (plan §4, risk R2): while the Relatedness board's own model job holds its lock, the tool
refuses to start, because two askers against EVREN's cap of 1 is the HTTP 429 seen on 15 Nov 10:41 and 11:15.

**The builder lock** (plan risk R1). A run asks for at most :data:`SLICE_S` seconds and leaves the rest stale for the
next run, so a queued pass never holds the builder lock for hours. A long read runs fetch-only instead
(``python -m revenuechaser.rcdata.build run --dataset sec/reads --no-duckdb``): that takes only its own
``rcdata_fetch_sec_reads`` lock, and the build proper is then seconds long. Such a run reads its slice from
:data:`SLICE_ENV` when it is set, because the reason for the 15-minute default is the lock it does not hold.
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from ....core import job_lock, offpeak
from ....core.providers import deepseek, evren, spend
from ... import ops
from .. import base
from .questions import Input, Question

#: Requests at a time, per provider.
POOLS = {"evren": evren.MAX_WORKERS, "deepseek": 8}
CLIENTS = {"evren": evren, "deepseek": deepseek}
#: The longest a run asks before it stops and leaves the rest for the next run (R1).
SLICE_S = 15 * 60.0
#: A fetch-only run may ask for longer, in seconds, from the environment. R1 is about the builder lock, and a
#: ``--no-duckdb`` pass never takes it, so there the 15-minute slice only makes a backlog take a hundred passes
#: (debt.note, 25 Nov 2026: ~316 companies, 3-4 per pass). A run that builds ignores the variable, and so does a
#: value that is not a positive number of seconds; either way the run's note says the slice stayed the default.
SLICE_ENV = "RC_SEC_READS_SLICE_S"
#: One worker reads its company's text at a time: the eight workers share one DuckDB instance and its read memory
#: limit, and eight text reads at once ran out of 1 GiB and 3 GiB (rc-sec-read, 16-17 Nov 2026). A read takes well
#: under a second; the model call it feeds takes tens of seconds, so the run is not slower.
FILL_LOCK = threading.Lock()
#: Companies whose reply was unusable, with no usable one yet in the run, before the run is called the endpoint's
#: fault and stopped with none of them stored (the Relatedness board's own rule, taken over here with its
#: writer in #1520).
UNUSABLE_STOP = 5
#: Companies a run gives up on for a transient error (a timeout, a 5xx, a 429 after its retries) before the run
#: itself stops: one slow company must not end every hourly run at the same place (the board's own five,
#: ``module_relatedness.engine``). A company given up on is no attempt and is asked again by the next run.
TRANSIENT_STOP = 5
#: A reply cut at ``max_tokens`` after it had begun its answer is asked once more with this many times the budget
#: (#2362). A cut with no content is not: hidden reasoning spent the budget, and 12,000 tokens did not help (17 Dec
#: 2026, 9 of 10 rows).
CUT_RETRY_TIMES = 2
#: How often a run hands its replies to ``keep`` while it still asks: about what a power cut can cost. A pass of the long call read takes
#: up to 21 hours, and the server lost power four times in nine days (December 2026).
KEEP_S = 10 * 60.0
#: The one lock every asking run holds, whoever started it (the builder's pass, the service's own unit, a Fetch
#: press, a command by hand): two askers would break EVREN's one request and rewrite one Parquet partition.
ASK_LOCK = "sec_reads_ask"
#: The Relatedness board's own model job (``module_relatedness.engine``); one model job at a time until it moves here.
RELATEDNESS_LOCK = "relatedness"
#: Between two requests the turn at EVREN is free for this long: a waiting job looks every 0.2 s (``job_lock.acquire``).
TURN_GAP_S = 1.0
#: How often a reader that waits for its turn, or for a store build, looks at the pause and at its slice.
TURN_LOOK_S = 10.0
#: How long a company that has begun waits for the turn between two requests: longer than most News jobs. After that it keeps what
#: it has, so a News job that hangs cannot hold a run, or the builder's lock, for good. A longer one costs the company's requests again.
AGAIN_S = 10 * 60.0
OK, PARTIAL, EMPTY, NO_TEXT = "ok", "partial", "empty", "no_text"
#: The errors that stop the whole run: the next call cannot do better.
#: ``BudgetSpentError`` is the paid writer's money gate (#166): nothing was sent and the next call cannot
#: do better until the New York day turns.
_STOP = (deepseek.PeakHoursError, deepseek.BudgetSpentError, deepseek.DeepSeekAuthError,
         deepseek.DeepSeekTransientError)


@dataclass
class Job:
    question: Question
    cik: str
    input: Input
    input_hash: str


@dataclass
class Reply:
    job: Job
    status: str
    answer: dict | None
    raws: list[str] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)
    #: The error that stopped the run during this company's chunks: the chunks before it are still stored.
    stop: BaseException | None = None
    #: Calls made and the provider's own token counts, summed over the chunks.
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    #: The model the provider's last reply names, which may differ from the one asked for; "" when it names none.
    model: str = ""
    #: Why the last unusable chunk was unusable (the error's name and words, or ``unusable reply``); "" when none.
    error: str = ""
    #: ``stop`` was a transient error the run tolerates: the company was cut short, the run goes on.
    go_on: bool = False


def busy_problem() -> str | None:
    """Why no model read may start now (another model job runs), or None."""
    held = [pid for name, pid in job_lock.holders() if name == RELATEDNESS_LOCK]
    if held:
        return f"a Relatedness model job runs (pid {held[0]}): one model job at a time"
    return None


def _why(e: BaseException) -> str:
    """An error as the request log keeps it: its class and its own words, cut short."""
    return f"{type(e).__name__}: {e}"[:300]


def _note_once(ctx: base.RunContext, note: str) -> None:
    """One question's note, written once per run: :func:`ask` is called per question (``reads._ask_all``)."""
    if note not in ctx.notes:
        ctx.notes.append(note)


def slice_s(ctx: base.RunContext) -> float:
    """This run's slice: :data:`SLICE_S`, or :data:`SLICE_ENV` when the run skips the build and the value is a
    positive number of seconds. Every other case is :data:`SLICE_S` with a note saying why."""
    raw = (os.environ.get(SLICE_ENV) or "").strip()
    if not raw:
        return SLICE_S
    try:
        want = float(raw)
    except ValueError:
        want = 0.0
    if want <= 0:
        _note_once(ctx, f"{SLICE_ENV}={raw!r} is not a positive number of seconds: "
                        f"the slice stays {SLICE_S:.0f} s")
        return SLICE_S
    if not ctx.skip_build:
        _note_once(ctx, f"{SLICE_ENV} is read by a fetch-only run only (--no-duckdb); this run builds, so the "
                        f"slice stays {SLICE_S:.0f} s")
        return SLICE_S
    _note_once(ctx, f"the slice is {want:.0f} s from {SLICE_ENV} (fetch-only run: no builder lock is held)")
    return want


def _parse(q: Question, reply: str, message: str = "") -> dict | None:
    """The reply as an answer, checked against ``message`` when the question has a ``check`` (#1915); None when it
    cannot be used."""
    try:
        parsed = q.parse(reply)
        return q.check(parsed, message) if parsed is not None and q.check is not None else parsed
    except Exception:  # noqa: BLE001 - a reply the parser cannot read is an unusable reply, not a failed run
        return None


def _store_is_written(ctx: base.RunContext) -> bool:
    """Whether a fetch-only run stands still because another process writes a store. A run that builds holds the builder's
    lock and is not asked; nor is this process's own lock, when the builder took the request."""
    return ctx.skip_build and any(pid != os.getpid() and job_lock.writes_of(name) for name, pid in job_lock.holders())


def wait_for_stores(ctx: base.RunContext, until: float) -> bool:
    """Wait until no other process writes a store; False when ``until`` (the run's clock) came first."""
    while _store_is_written(ctx):
        ctx.check_pause()
        if ctx.clock() > until:
            return False
        time.sleep(TURN_LOOK_S)
    return True


class _TurnLost(Exception):
    """The turn did not come back within :data:`AGAIN_S`: this company is cut short, no attempt is counted, the run goes on."""


class _Turn:
    """EVREN's turn (``evren.TURN_LOCK``) for one company. It is given away between two requests and while a full EVREN is
    waited out, so one slow company keeps an hourly News job waiting for one request at most, not for its whole read."""

    def __init__(self, ctx: base.RunContext, run: dict):
        self._ctx, self._run, self._held = ctx, run, None

    def take(self) -> bool:
        """One try of :data:`TURN_LOOK_S`. A News job that runs holds its own lock, so the turn is left alone also when
        nobody holds it (its timer ended early)."""
        time.sleep(max(0.0, self._run.get("turn_free_at", 0.0) + TURN_GAP_S - time.monotonic()))
        if self._news():
            time.sleep(TURN_LOOK_S)
            return False
        held = job_lock.acquire(evren.TURN_LOCK, wait=TURN_LOOK_S)
        if not held.__enter__():
            held.__exit__(None, None, None)
            return False
        self._held = held
        if self._news():                        # it started while this run waited for the turn
            self.give()
            return False
        return True

    def give(self) -> None:
        held, self._held = self._held, None
        if held is not None:
            held.__exit__(None, None, None)
            self._run["turn_free_at"] = time.monotonic()

    def again(self) -> None:
        """Between two requests of one company: the turn is given away and taken back. Raises ``Paused`` or :class:`_TurnLost`,
        the second after :data:`AGAIN_S` whatever is left of the slice, because the answers so far wait in memory. The pause is
        read anew with the turn in hand: a request may run for ten minutes."""
        self.give()
        self._ctx.check_pause()
        until = self._ctx.clock() + AGAIN_S
        while not self.take():
            self._ctx.check_pause()
            if self._ctx.clock() > until:
                raise _TurnLost("EVREN's turn did not come back")
        self._ctx.check_pause(force=True)

    def wait(self, seconds: float) -> None:
        """A full EVREN is waited out without the turn, and a pause ends the wait (``evren.complete``'s ``wait``)."""
        self.give()
        while seconds > 0:
            self._ctx.check_pause()
            evren._sleep(min(seconds, TURN_LOOK_S))
            seconds -= TURN_LOOK_S
        self.again()

    @staticmethod
    def _news() -> bool:
        return any(name == evren.NEWS_LOCK for name, _ in job_lock.holders())


def _in_turn(ctx: base.RunContext, job: Job, started: float, lock: threading.Lock, run: dict) -> Reply | None:
    """:func:`_ask_one` once no other process writes a store, whoever the writer is; an EVREN company is asked while this run
    holds EVREN's turn (:class:`_Turn`). Both the pause and the stores are looked at again with the turn in hand, because the
    wait for it can take minutes. The slice runs on meanwhile."""
    def over() -> bool:
        with lock:
            return run["halt"] or ctx.clock() - started > run["slice_s"]

    turn = _Turn(ctx, run) if job.question.provider == "evren" else None
    while not over():
        ctx.check_pause()
        if _store_is_written(ctx):
            time.sleep(TURN_LOOK_S)
            continue
        if turn is None:
            return _ask_one(ctx, job, started, lock, run)
        try:
            if not turn.take():
                continue
            ctx.check_pause(force=True)
            if not _store_is_written(ctx):
                return _ask_one(ctx, job, started, lock, run, turn)
        finally:
            turn.give()
    return None


def _or_halt(ctx: base.RunContext, job: Job, started: float, lock: threading.Lock, run: dict) -> Reply | None:
    """:func:`_in_turn`; an exception halts the run here, in the worker: cancelling the jobs that wait comes too late for
    the one it takes next (#3522)."""
    try:
        return _in_turn(ctx, job, started, lock, run)
    except BaseException:
        with lock:
            run["halt"] = True
        raise


def _ask_one(ctx: base.RunContext, job: Job, started: float, lock: threading.Lock, run: dict,
             turn: _Turn | None = None) -> Reply | None:
    """:func:`_ask_filled`, with the company's text read just before it is asked when the question has a ``fill``:
    the job holds that text only while its calls are out, so a run never holds every company's text."""
    q = job.question
    if q.fill is None:
        return _ask_filled(ctx, job, started, lock, run, turn)
    with lock:
        if run["halt"] or ctx.clock() - started > run["slice_s"]:
            return None
    kept = job.input
    with FILL_LOCK:
        try:
            job.input = q.fill(job.cik, kept)
        except base.SourceError as e:   # one company's text changed under the run: skip it, not the run (LA1-F3)
            with lock:
                run["skipped"] = run.get("skipped", 0) + 1
                if run["skipped"] >= TRANSIENT_STOP:
                    run["halt"] = True      # no further company is sent while the caller reads this stop
                    raise                   # that many is the source, not one company: stop as before
                _note_once(ctx, f"{q.id}: cik {job.cik} skipped this run: {e}")
            return None
    try:
        reply = _ask_filled(ctx, job, started, lock, run, turn)
        if q.finish is not None and reply is not None and reply.answer is not None:
            reply.answer = q.finish(job.cik, job.input, reply.answer)
        return reply
    finally:
        job.input = kept


def _ask_filled(ctx: base.RunContext, job: Job, started: float, lock: threading.Lock, run: dict,
                turn: _Turn | None = None) -> Reply | None:
    """One company's chunks, in order; None when the run's slice ran out, or the run was halted, before it started.

    ``run`` is the run's shared count of companies with and without a usable reply (read and written under
    ``lock``): the worker itself halts the run at :data:`UNUSABLE_STOP`, so no further company is sent while the
    caller is still reading the last reply.

    The pause and the day cap are read before every call, as ``base.Paused`` promises. A stop after some chunks
    were answered returns them with the stop (``Reply.stop``), so what was paid for is stored. The slice is read
    per company only: a company that started finishes its chunks.

    A transient error gives up on this company only (what it answered so far is kept, no attempt is counted) until
    :data:`TRANSIENT_STOP` companies of the run have had one; then the error stops the run as before. A question's
    ``max_calls`` is read here too: a company whose messages would pass it is left for the next run. A company that lost
    EVREN's turn (:class:`_TurnLost`) is cut short in the same way and counted against nobody.
    """
    q = job.question
    n = len(q.messages(job.input))
    with lock:
        if run["halt"] or ctx.clock() - started > run["slice_s"]:
            return None
        # Reserved before sending, so eight workers together never pass the cap.
        # shortcut: a company with more messages than max_calls is never asked, raise the cap when the note names it
        if q.max_calls is not None and run["calls"].get(q.id, 0) + n > q.max_calls:
            if q.id not in run["capped"]:
                run["capped"].add(q.id)
                ctx.notes.append(f"{q.id}: this run's cap of {q.max_calls} calls is reached "
                                 f"(cik {job.cik} needs {n}); the rest waits for the next run")
            return None
        run["calls"][q.id] = run["calls"].get(q.id, 0) + n
    try:
        reply = _ask_chunks(ctx, job, lock, run, turn)
    except _TurnLost:
        with lock:
            run["calls"][q.id] -= n
        return None
    except deepseek.DeepSeekTransientError as e:
        with lock:
            run["failed"].append(_why(e))
            run["calls"][q.id] -= n     # nothing was answered: the reservation goes back to the run
            run["transient"] += 1
            if run["transient"] >= TRANSIENT_STOP:
                run["halt"] = True      # no further company is sent while the caller reads this stop
                raise
        return None
    with lock:
        if isinstance(reply.stop, deepseek.DeepSeekTransientError):
            run["transient"] += 1
            reply.go_on = run["transient"] < TRANSIENT_STOP
            run["halt"] = run["halt"] or not reply.go_on
        reply.go_on = reply.go_on or isinstance(reply.stop, _TurnLost)
        run["halt"] = run["halt"] or (reply.stop is not None and not reply.go_on)
        run["usable" if reply.status != EMPTY else "unusable"] += 1
        run["halt"] = run["halt"] or (not run["usable"] and run["unusable"] >= UNUSABLE_STOP)
    return reply


def _ask_chunks(ctx: base.RunContext, job: Job, lock: threading.Lock, run: dict, turn: _Turn | None = None) -> Reply:
    """The company's chunks, in order. A chunk whose reply was cut after its answer began is asked once more
    (:data:`CUT_RETRY_TIMES`), inside the question's ``max_calls``; the first reply stands when that second call
    fails or may not be sent. One raw reply is kept per chunk (``reads.recheck`` pairs them)."""
    q = job.question
    client = CLIENTS[q.provider]
    refused: list[int] = []                 # the request that is out was refused by a full EVREN and is waited out

    def wait(seconds: float) -> None:
        refused.append(1)
        turn.wait(seconds)
    patient = {} if turn is None else {"wait": wait}
    parts: list[tuple[dict, int]] = []      # each usable answer with the length of the message it answered
    raws: list[str] = []
    missing: list[int] = []
    chunks = q.messages(job.input)
    sent = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "error": "", "model": ""}

    def log(i: int, result: str, t0: float) -> None:
        """One request-log row per call (avo, 15 Nov 2026: every failure is kept with how it failed)."""
        ops.log_call(q.provider, f"{q.id} cik {job.cik} chunk {i + 1}/{len(chunks)}", dataset=ctx.dataset,
                     result=result, ms=(time.monotonic() - t0) * 1000)
        if result != OK:
            sent["error"] = result

    def send(i: int, chunk: str, max_tokens: int) -> tuple[str, dict | None, bool]:
        """One call, booked and logged: ``(the reply, its answer or None, whether it was cut after it began)``."""
        failed, usage, t0 = 0, {}, time.monotonic()
        refused.clear()
        try:
            if turn is not None and sent["calls"]:      # one request at a time: a waiting News job gets in between
                turn.again()
                t0 = time.monotonic()
            with lock:
                ctx.check_cap(q.provider)
            with spend.owned_by_caller():       # this call is booked with ctx.count below: one row, once
                reply = client.complete(q.system, chunk, model=q.writer_model, max_tokens=max_tokens,
                                        use_cache=False, cik=job.cik, prompt_version=q.prompt_version, usage=usage,
                                        **patient)
        except (_TurnLost, base.Paused, base.CapReached, *_STOP) as e:
            if refused or not isinstance(e, (_TurnLost, base.Paused, base.CapReached, deepseek.PeakHoursError,
                                             deepseek.BudgetSpentError)):                   # these sent nothing
                with lock:
                    ctx.count(q.provider, calls=1, failures=1, logged=True)
                    log(i, _why(e), t0)
                sent["calls"] += 1
            raise
        except deepseek.DeepSeekError as e:     # EVREN's errors are its subclasses: no content, a bad status
            reply, failed = "", 1
            with lock:
                log(i, _why(e), t0)
        sent["calls"] += 1
        sent["tokens_in"] += int(usage.get("prompt_tokens") or 0)
        sent["tokens_out"] += int(usage.get("completion_tokens") or 0)
        sent["model"] = str(usage.get("model") or sent["model"])
        parsed = _parse(q, reply, chunk) if reply else None
        cut = bool(reply) and parsed is None and usage.get("finish_reason") == "length"
        with lock:
            ctx.count(q.provider, calls=1, failures=failed, logged=True)
            if not failed:
                log(i, OK if parsed is not None else
                    "unusable reply, cut at max_tokens" if cut else
                    "unusable reply", t0)
        return reply, parsed, cut

    def may_retry() -> bool:
        """Whether one more call fits the question's ``max_calls``; it is reserved when it does."""
        with lock:
            if q.max_calls is not None and run["calls"].get(q.id, 0) >= q.max_calls:
                return False
            run["calls"][q.id] = run["calls"].get(q.id, 0) + 1
        return True

    def cut_short(i: int, stop: BaseException) -> Reply:
        """What was answered before chunk ``i``, which a stop kept from its answer; no attempt is counted."""
        return Reply(job, PARTIAL, q.merge(parts), raws, missing + list(range(i, len(chunks))), stop=stop, **sent)

    for i, chunk in enumerate(chunks):
        before = sent["error"]
        try:
            reply, parsed, cut = send(i, chunk, q.max_tokens)
        except (_TurnLost, base.Paused, base.CapReached, *_STOP) as e:
            if not parts:
                raise
            return cut_short(i, e)
        if cut and may_retry():
            first = sent["error"]
            try:
                # The floor is what EVREN is really sent for a small budget, so the second call is always a larger one.
                again, parsed, _ = send(i, chunk, CUT_RETRY_TIMES * max(q.max_tokens, evren.MIN_OUTPUT_TOKENS))
                reply = again or reply
                if parsed is not None:
                    sent["error"] = before
            except (_TurnLost, base.Paused) as e:   # the wait for the turn came between: the chunk had no fair try
                if not parts:
                    raise
                return cut_short(i, e)
            except (base.CapReached, *_STOP) as e:
                sent["error"] = first           # the first reply stands; the next call meets the same stop
                if isinstance(e, deepseek.DeepSeekTransientError):
                    with lock:                  # counted like a first call's, so a writer that is down ends the run
                        run["transient"] += 1
                        if run["transient"] >= TRANSIENT_STOP and not run["halt"]:
                            run["halt"] = True
                            ctx.notes.append(f"{q.id}: {run['transient']} calls failed in this run (last: "
                                             f"{_why(e)}); the rest waits for the next run")
        raws.append(reply)
        if parsed is None:
            missing.append(i)
        else:
            parts.append((parsed, len(chunk)))
    if not parts:
        return Reply(job, EMPTY, None, raws, missing, **sent)
    return Reply(job, PARTIAL if missing else OK, q.merge(parts), raws, missing, **sent)


def ask(ctx: base.RunContext, jobs: list[Job], started: float | None = None,
        failed: list[str] | None = None,
        keep: Callable[[list[Reply]], None] | None = None) -> tuple[list[Reply], BaseException | None, int]:
    """Ask every job: ``(replies, the error that stopped the run or None, jobs left unasked)``.

    The replies that came back before a stop are returned with it, so the caller stores them before it raises: a
    paid answer is never thrown away. ``started`` is the clock the caller gives this question: the run's own
    when the slice still has room, else moved forward so the question keeps its share of it
    (``reads._share_started``), because the question registered last would otherwise be starved. ``failed`` takes the
    transient errors a run without a stop gave up companies for (fewer than :data:`TRANSIENT_STOP`).

    ``keep`` is given every reply so far each :data:`KEEP_S`, when one lands and a usable one is in. The list only grows and
    is the one returned, so the caller knows by its length what it has. A ``keep`` that fails is noted and called again
    with the next portion; the second failure in a row stops the run.

    **A wrong endpoint costs five calls and no attempt.** While no company has had a usable reply, the unusable
    ones are held back; :data:`UNUSABLE_STOP` of them stop the run as failed and none is stored, so a renamed
    model or a changed reply shape cannot count an attempt on every waiting company. A usable reply, or the end of
    a shorter run, stores them as the attempts they are.
    """
    if not jobs:
        return [], None, 0
    total = len(jobs)
    busy = busy_problem()
    if busy:
        raise base.SourceError(busy)
    if any(j.question.provider == "deepseek" for j in jobs) and deepseek.peak_blocked():
        # Only DeepSeek's questions wait for its window; the EVREN ones are asked now.
        ctx.notes.append(f"DeepSeek is off-peak only: its questions wait for "
                         f"{offpeak.next_off_peak():%Y-%m-%d %H:%M} UTC")
        jobs = [j for j in jobs if j.question.provider != "deepseek"]
    started = ctx.clock() if started is None else started
    lock = threading.Lock()
    replies: list[Reply] = []
    held_back: list[Reply] = []         # unusable, and no usable reply yet in this run
    kept, kept_at, not_kept = 0, ctx.clock(), 0
    usable = False
    gave_up = False                     # the five-unusable stop fired: its held-back replies are never stored
    stop: BaseException | None = None
    by_provider: dict[str, list[Job]] = {}
    for j in jobs:
        by_provider.setdefault(j.question.provider, []).append(j)
    pools = {p: ThreadPoolExecutor(max_workers=POOLS[p]) for p in by_provider}
    try:
        run = {"failed": [] if failed is None else failed, "usable": 0, "unusable": 0, "halt": False, "transient": 0,
               "calls": {}, "capped": set(), "slice_s": slice_s(ctx)}
        futs = [pools[p].submit(_or_halt, ctx, j, started, lock, run)
                for p, js in by_provider.items() for j in js]
        for f in as_completed(futs):
            try:
                r = f.result()
            except BaseException as e:  # noqa: BLE001 - Paused, CapReached and the provider stops end the run
                stop = stop or e
                for g in futs:
                    g.cancel()
                continue
            if r is None:
                continue
            if gave_up and r.status == EMPTY:
                continue                # in flight when the run gave up: dropped like the five, no attempt
            usable = usable or r.status != EMPTY
            if usable and not gave_up:      # the first usable reply: those before it go into the next portion too
                replies += held_back
                held_back.clear()
            (replies if usable else held_back).append(r)
            if r.stop is None and len(held_back) >= UNUSABLE_STOP and not usable and stop is None:
                gave_up = True
                r.stop = base.SourceError(
                    f"the first {UNUSABLE_STOP} replies of this run were all unusable (last: {r.error or '?'}); "
                    f"check the endpoint and the model ({r.job.question.writer_model}). None was stored")
            if r.stop is not None and not r.go_on:
                stop = stop or r.stop
                for g in futs:
                    g.cancel()
            if keep is not None and stop is None and len(replies) > kept and ctx.clock() - kept_at >= KEEP_S:
                kept = len(replies)
                try:
                    keep(replies)
                    not_kept = 0
                except Exception as e:  # noqa: BLE001 - once may pass; twice is a full disk: ask nothing more for it
                    not_kept += 1
                    _note_once(ctx, f"a portion of the answers was not written: {type(e).__name__}: {e}"[:200])
                    if not_kept > 1:
                        stop = e
                        with lock:
                            run["halt"] = True
                        for g in futs:
                            g.cancel()
                kept_at = ctx.clock()
    finally:
        for pool in pools.values():
            pool.shutdown(wait=True, cancel_futures=True)
    if not gave_up:                     # a usable reply landing after the stop (eight workers) does not store them
        replies += held_back
    return replies, stop, total - len(replies)
