"""``python -m revenuechaser.rcdata.build`` — the builder CLI.

    run [--once] [--fetch-only | --build-only]
        [--dataset X [--as-of YYYY-MM-DD] [--allow-shrink] [--reread [Q ...]] [--no-duckdb] [--no-parquet]
                  [--tiers A,B] [--names KO,MSFT]]
                                        --fetch-only / --build-only (no --dataset): the two hourly timers (avo, 24
                                        Nov 2026), the storage fetch (raw and Parquet, never DuckDB) and the
                                        storage build (what the fetch staged, then the queue); ``due._pass_mode``
                                        take queued requests in order (FIFO) and run each; without --dataset, every
                                        dataset that is due (``due.py``) is queued first (by "schedule", once);
                                        with --dataset, a dataset with nothing queued (or any, with --as-of) is
                                        queued first (by "cli"); --once stops when the queue is empty, and
                                        so does a run with --dataset, --once or not: a person's run ends with
                                        its own dataset's requests and gives the builder lock back (#2572).
                                        A pass runs at most ONE heavy dataset (``base.heavy``, #812): the others
                                        stay queued for the next pass, which starts with the memory back
    backfill <dataset> [<dataset> ...] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--allow-shrink]
             [--no-duckdb] [--no-parquet]
             [--tiers A,B] [--names KO,MSFT]
                                        queue one backfill request per dataset and run them now, in the order given,
                                        in this one process (so the WRDS datasets share one login); names may be
                                        separated by commas too; --from is required by a dataset that has no start
                                        of its own (the market datasets); the spine's start at their source's
                                        beginning
    --tiers / --names / --include       what the request asks for instead of the dataset's own set: the spine's
                                        tiers (A,B,C,D), an explicit ticker list, and the extra groups
                                        (anchors = the benchmarks and rotation ETFs, watchlist, cover_classes).
                                        A narrowed request gets only what it names (Karar 82); a dataset that
                                        cannot narrow its fetch takes the request and says so on its check row

    --no-duckdb                         fetch and stage Parquet, but do not build the serving DuckDB: the request
                                        ends ``skipped``, the serving file is untouched, and the dataset stays due,
                                        so the next ordinary pass builds it (the raw file it staged is the resume
                                        marker, so that pass sends no call). For staging days of data without
                                        holding the builder lock through a build each time. A person's switch: the
                                        hourly pass never sets it (``due.enqueue_due`` queues no params)
    --no-parquet                        raw only: fetch the provider's answers into the raw store and stop, with
                                        no Parquet partition and no serving file. It implies --no-duckdb, because
                                        Parquet is the only input a build reads. For a long fetch campaign, where
                                        the conversion is run once at the end. A dataset that writes a day's
                                        "finished" marker in its conversion step (the EDGAR feeds, the 13F data
                                        sets) skips that whole step, so no day is marked unconverted; the two
                                        WRDS datasets resume from Parquet, so a raw-only run of those re-asks
                                        their snapshot query (docs/data_retrieval.md)
    --no-build                          the old name of --no-duckdb, kept so that a queued request and a runbook
                                        line keep working (#498). Deprecated; it does the same thing

    attended [--dataset X]              drain the queued requests of the attended datasets
                                        (``delisted/serving`` and ``thetadata/report_option_days``, off the hourly
                                        pass by their own declaration, #1219, #2963) and stop. The only runner that may take someone
                                        else's request for one of them, so a Fetch press waits in the queue for
                                        this terminal instead of being refused; --dataset limits it to one of them
    --wait SECONDS                      how long to wait for the store's writer turn when a job lock is held or
                                        another builder runs, instead of giving up at once. A person's commands
                                        (``backfill``, ``attended``, ``run --dataset X``) wait ``DEFAULT_WAIT_S``
                                        by default and the hourly pass (``run`` with no dataset) waits none,
                                        because its timer brings the next pass anyway

The store takes one writer at a time, so the start waits that long for the job locks in the store directory, for
another builder, and for the builder lock itself; it exits 3 only when the wait runs out. It prints one line per
dataset run: the ``dataset_check`` fields. Exit 0 when every run it made ended ok or skipped, 1 when one failed or
a dataset's due step failed (its due check raised, or ops.sqlite stayed locked while queueing it).

A non-zero exit prints one last line, ``pass failed: <reason>; <reason>``, naming every reason it has: each failed
dataset with the step that raised and its exception, the due step's failures, a store that stayed busy, and
``not started: <holder>`` for an exit 3. It is the last line on purpose (#1119): under the hourly unit this
process's whole stream goes to ``RC-Build.log``, and the only line a job record keeps is the last one printed.
"""
from __future__ import annotations

import argparse
import contextlib
import logging
import signal
import sys
import time
from pathlib import Path

from ...core import config, job_lock, rawstore
from .. import ops, serving, session_names
from . import DATASETS, base, due

POLL_S = 30.0
# How often the start asks again whose turn it is, and how long a person's command waits for it by default. A
# backfill is started by hand and the hourly pass is minutes at most, so waiting beats exit 3 and a second attempt.
WAIT_POLL_S = 5.0
DEFAULT_WAIT_S = 1800.0
# The commands a person runs at a terminal, ``run --dataset X`` among them: they wait their turn, where the hourly
# pass (``run`` with no dataset) leaves it to its timer.
PERSON_COMMANDS = ("backfill", "attended")


def at_a_terminal() -> bool:
    """True when a person could answer a prompt here (the WRDS login and the Duo push)."""
    return sys.stdin is not None and sys.stdin.isatty()


def default_wait_s(cmd: str, dataset: str | None = None) -> float:
    """How long ``cmd`` waits for the writer turn when ``--wait`` was not given."""
    return DEFAULT_WAIT_S if cmd in PERSON_COMMANDS or dataset else 0.0


def _own_requests_only(dataset: str) -> str | None:
    """``base.ATTENDED_BY`` for an attended dataset, else None: what a CLI run passes as ``ops``' ``by``.

    A person's own ``backfill`` / ``run --dataset`` runs their own request, not one a page left for the attended
    runner, which would spend their WRDS login and the day cap on somebody else's params (review SHOULD-2).
    Elsewhere the older request still goes first, as it always has.
    """
    from . import DATASETS
    ds = DATASETS.get(dataset)
    return base.ATTENDED_BY if ds is not None and base.attended(ds) else None


def _attended_queued(dataset: str | None) -> bool:
    """True while an attended request waits (of ``dataset``, when given)."""
    names = base.attended_names() if dataset is None else {dataset}
    return any(r["status"] == "queued" and r["dataset"] in names
               for r in ops.queue_view(finished=0)["active"])


def _say_waiting(problem: str, said: list) -> None:
    """Name what the turn is waiting for, and say it again whenever that changes (N7). ``said`` is the one-cell
    memory of what was printed last, shared by the gate and the lock so neither repeats the other."""
    if problem != said[0]:
        print(f"waiting for the writer turn: {problem}", file=sys.stderr, flush=True)
        said[0] = problem


def _wait_for_turn(wait: float, said: list | None = None) -> str | None:
    """None once nothing else holds the store, or the problem that still stands when ``wait`` seconds are up.

    The problem is read again every ``WAIT_POLL_S`` and printed through ``_say_waiting``, so a waiting terminal
    always names the holder it is actually waiting for. Nothing is queued or run before it clears.
    """
    deadline = time.monotonic() + max(0.0, wait)
    said = said if said is not None else [None]
    while True:
        problem = base.idle_problem()
        if problem is None:
            return None
        if time.monotonic() >= deadline:
            return problem
        _say_waiting(problem, said)
        time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.monotonic())))


def _fetch_lock_names(args) -> list[str]:
    """The ``rcdata_fetch_<dataset>`` locks a fetch-only command (``--no-duckdb`` / ``--no-parquet``) needs, one
    per dataset it names.

    Empty for the hourly ``--fetch-only`` pass, which takes no ``--dataset`` and does not know its datasets until
    ``due.enqueue_due`` has run: that pass locks per batch instead, inside the drain (``_run_queue``'s
    ``lock_fetch``, #1541).

    The ``/`` of a dataset name becomes ``_``: ``job_lock._lock_path`` puts the name straight into a path, so
    ``sec/companyfacts`` would open a ``rcdata_fetch_sec/`` directory inside the store dir and hide the lock
    inside it, where ``holders()`` -- which globs ``*.lock`` one level deep -- can never name it.
    """
    names = list(getattr(args, "datasets", None) or ([args.dataset] if getattr(args, "dataset", None) else []))
    return [base.fetch_lock_name(n) for n in names]


def _fetching_now() -> set[str]:
    """The datasets a fetch-only run holds the lock of right now, by ``rcdata_fetch_<dataset>`` (#1541).

    Read before a claim, so the hourly fetch pass leaves such a dataset's request **queued** for the next tick
    instead of claiming it and then having to give it back: ``ops.next_request`` marks a request running, and
    there is no un-claim.
    """
    from . import DATASETS as registry
    held = {name for name, _ in job_lock.holders()}
    return {name for name in registry if base.fetch_lock_name(name) in held}


def _take_fetch_locks(stack: contextlib.ExitStack, locks: list[str], wait: float) -> tuple[bool, str | None]:
    """Hold one lock per dataset for a fetch-only run: ``(True, None)``, or ``(False, why)``.

    No start gate and no builder lock, because this run writes raw files and Parquet partitions and opens no
    serving file -- the one thing ``base.idle_problem`` and ``BUILDER_LOCK`` exist to keep to a single writer. So
    two datasets fetch side by side, and beside a running builder; only a second run of the *same* dataset waits,
    which is what each lock's own name holds off.
    """
    deadline = time.monotonic() + max(0.0, wait)
    said: list = [None]
    while True:
        taken = [name for name in locks if stack.enter_context(job_lock.acquire(name, wait=0))]
        if len(taken) == len(locks):
            return True, None
        stack.close()                           # drop the ones taken before the next try
        held = ", ".join(sorted(set(locks) - set(taken)))
        if time.monotonic() >= deadline:
            return False, f"another fetch holds {held}"
        _say_waiting(f"another fetch holds {held}", said)
        time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.monotonic())))


def _take_the_turn(stack: contextlib.ExitStack, wait: float) -> tuple[bool, str | None]:
    """Hold the builder lock with nothing else on the store: ``(True, None)``, or ``(False, why)`` when the wait
    ran out.

    The gate (``base.idle_problem``) and the lock are one loop, so a job lock taken while the lock was being
    waited for is seen before the builder starts, and the window between them stays as short as it was when
    neither waited (N1). A lock another builder holds is named while waiting too, like a gate holder.

    ``ops.ensure`` is inside, after the gate, as the first write of the ``run`` and ``backfill`` paths — but it is
    no longer the first touch of ``ops.sqlite`` for ``attended``, whose queue check runs before the turn
    (``ops._open`` ensures the file on a process's first use). That file is not the DuckDB writer this gate
    protects, and the dashboard ensures it on every request.
    """
    deadline = time.monotonic() + max(0.0, wait)
    said: list = [None]
    while True:
        problem = _wait_for_turn(max(0.0, deadline - time.monotonic()), said)
        if problem is None:
            ops.ensure()
            if stack.enter_context(job_lock.acquire(base.BUILDER_LOCK, wait=0)):
                return True, None
            stack.close()                       # drop that failed acquire before the next try
            problem = "another builder holds the lock"
        if time.monotonic() >= deadline:
            return False, problem
        _say_waiting(problem, said)
        time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.monotonic())))


def _claim_kind(req: dict, *, skip=(), only=None, by=None, fetch_only: bool = False,
                or_by: str | None = None) -> list[dict]:
    """``req`` and every other request of its kind queued now, in registry order (PR A): the pass builds the
    kind's file once for all of them. A request queued after this moment waits for the next turn of its kind.

    At most one heavy dataset is claimed (#812): a batch is fetched member by member in one process, so two heavy
    members added their gigabytes together — on homesrv that was the global OOM kill. The heavy one left behind
    stays queued for the next pass, which starts with the memory back.
    """
    from . import DATASETS
    ds = DATASETS.get(req["dataset"])
    if ds is None:
        return [req]
    allowed = set(only) if only is not None else None
    names = [d.name for d in base.kind_datasets(ds.kind)
             if d.name != req["dataset"] and d.name not in skip and (allowed is None or d.name in allowed)]
    if base.heavy(ds):
        names = [n for n in names if not base.heavy(DATASETS.get(n))]
    batch = [req]
    try:
        while names:
            try:
                more = ops.next_request(only=names, by=by, fetch_only=fetch_only, or_by=or_by)
            except ops.BUSY_ERRORS as e:
                # a locked ops store while claiming: run what is claimed; the rest waits for the next turn
                print(f"{ds.kind}: ops store busy while claiming: {e}", file=sys.stderr, flush=True)
                break
            if more is None:
                break
            batch.append(more)
            names.remove(more["dataset"])       # one request per dataset: the batch keys by dataset
            if base.heavy(DATASETS.get(more["dataset"])):
                names = [n for n in names if not base.heavy(DATASETS.get(n))]
    except BaseException as e:
        for r in batch:                         # a kill while claiming ends what was claimed (as B7)
            base._abort(None, r, e)
        raise
    order = {name: i for i, name in enumerate(DATASETS)}
    return sorted(batch, key=lambda r: order.get(r["dataset"], len(order)))


def _build_line(batch: list[dict], rows: list[dict], seconds: float) -> str | None:
    """``build kind=<kind> datasets=<built>/<of the kind> duration=<s>s swap=<size>`` for a batch whose kind's file
    was written, None otherwise (nothing built: every row skipped or failed)."""
    from . import DATASETS
    ds = DATASETS.get(batch[0]["dataset"])
    built = [r for r in rows if r["result"] in ("changed", "unchanged")]
    if ds is None or not built:
        return None
    try:
        size = serving.live_path(ds.kind).stat().st_size
    except (OSError, ValueError):
        size = None
    swap = f"{size / 1e9:.2f}GB" if size is not None else "?"
    return (f"build kind={ds.kind} datasets={len(built)}/{len(base.kind_datasets(ds.kind))} "
            f"duration={seconds:.0f}s swap={swap}")


def _run_queue(dataset: str | None, once: bool, *, skip=(), only=None, by=None,
               attended_ok: bool = False, fetch_only: bool = False, lock_fetch: bool = False,
               or_by: str | None = None, reasons: list[str] | None = None, own_timer: bool = False,
               ran_heavy: list[str] | None = None) -> int:
    """Drain the queue: one batch per turn, and **one heavy dataset per process** (#812).

    ``lock_fetch`` is the hourly ``--fetch-only`` pass, which holds no builder lock: each batch is run under one
    ``rcdata_fetch_<dataset>`` lock per member, taken here because the pass does not know its datasets until
    ``due.enqueue_due`` has run (#1541). A batch whose locks are not free is left queued for the next tick, so a
    slow fetch is never run twice over.

    After a batch that ran a heavy dataset (``base.heavy``), the rest of this process leaves every heavy request
    in the queue and goes on with the others, so the next heavy one runs in the next pass with this process's
    gigabytes given back. A dataset named on the command line (``run --dataset X``, ``backfill``) is a person's own
    run and keeps its turn. A kind's own timer (``only=`` the kind's datasets) keeps the rule too (#2273 item 20):
    its second heavy dataset waits for the kind's later slot; the attended runner is untouched: nothing attended
    is heavy.

    ``own_timer`` is a kind's own daily build (``--build-only --kind``): ``base.run_batch`` then lets a whole build
    of that kind run, which the hourly pass leaves for a person (#1413 P-A). ``ran_heavy`` is an empty list this
    drain puts the heavy datasets it ran in, for a caller that drains again.
    """
    worst = 0
    said = reasons if reasons is not None else []     # what the pass says it failed on (#1119)
    ran_heavy = [] if ran_heavy is None else ran_heavy    # the heavy datasets this drain has run (#812)
    while True:
        # ``next_request`` takes skip or only, never both. A kind's own timer (``--kind``) claims with ``only``, so
        # the heavy datasets leave that list instead (#2273 item 20): the second heavy dataset of the kind waits for
        # the kind's later slot the same night, in a fresh process (avo, 20 Dec 2026). Nothing attended is heavy.
        heavy_now = base.heavy_names() if ran_heavy and dataset is None else frozenset()
        skip_now = tuple({*skip, *heavy_now}) if only is None else skip
        only_now = None if only is None else [n for n in only if n not in heavy_now]
        if lock_fetch:
            # A dataset another fetch holds: its request waits for the next tick, queued (#1541).
            skip_now = tuple({*skip_now, *_fetching_now()})
        try:
            req = ops.next_request(dataset, skip=skip_now, only=only_now, by=by, fetch_only=fetch_only, or_by=or_by)
        except ops.BUSY_ERRORS as e:
            # ops.sqlite held past busy_timeout (a long backup, a stuck writer), or Redis not answering: wait and ask
            # again, never die.
            print(f"ops store busy: {e}; retrying", file=sys.stderr, flush=True)
            said.append(f"queue: ops store busy: {e}")
            worst = 1
            time.sleep(POLL_S)
            continue
        if req is None:
            # #2572: ``run --dataset X`` without --once stayed in this loop after its build, holding the builder
            # lock and blocking every other build until it was killed; a named dataset ends here too.
            if once or dataset is not None:
                return worst
            time.sleep(POLL_S)
            continue
        batch = [req] if dataset is not None else _claim_kind(req, skip=skip_now, only=only_now, by=by,
                                                              fetch_only=fetch_only, or_by=or_by)
        from . import DATASETS as registry          # read here, so a test's registry is this loop's too
        mine = [r["dataset"] for r in batch if base.heavy(registry.get(r["dataset"]))]
        if mine and not ran_heavy:
            # The memory is spent whatever this batch ends as, so the rule is set before the run, not after it.
            ran_heavy += mine
            print(f"one heavy dataset per pass (#812): running {', '.join(mine)}; another heavy dataset's "
                  "request stays queued for the next pass", file=sys.stderr, flush=True)
        with contextlib.ExitStack() as fetch_stack:
            # #1541: the hourly ``--fetch-only`` pass holds no builder lock, so one ``rcdata_fetch_<dataset>``
            # lock per member is what keeps a dataset to a single fetch and what lets ``base.heavy_fetch_problem``
            # see a scheduled heavy fetch. The skip above keeps a held dataset's request queued; this closes the
            # race between that read and the claim, and a request whose lock went in between is left skipped for
            # the next tick rather than fetched twice over.
            lost = [r for r in batch if lock_fetch
                    and not fetch_stack.enter_context(job_lock.acquire(base.fetch_lock_name(r["dataset"]), wait=0))]
            for r in lost:
                print(f"{r['dataset']}: another fetch holds {base.fetch_lock_name(r['dataset'])}; left for the "
                      "next tick", file=sys.stderr, flush=True)
                try:
                    ops.finish_request(r["id"], "skipped", note="another fetch holds this dataset's lock")
                except ops.BUSY_ERRORS as e:
                    # still running in the file; the next builder start fails it (S2, #2432). Said, not silent.
                    print(f"{r['dataset']}: ops store busy writing off the lost lock: {e}", file=sys.stderr, flush=True)
                    said.append(f"{r['dataset']}: ops store busy writing off the lost lock: {e}")
            batch = [r for r in batch if r not in lost]
            if not batch:
                continue
            started = time.monotonic()
            try:
                rows = base.run_batch(batch, attended_ok=attended_ok, own_timer=own_timer)
            except ops.BUSY_ERRORS as e:
                # The run could not write its rows (ops.sqlite locked past busy_timeout, Redis not answering): the
                # requests are failed when the store lets us, and the loop goes on with the next one.
                print(f"{req['dataset']}: ops store busy during the run: {e}", file=sys.stderr, flush=True)
                said.append(f"{req['dataset']}: ops store busy during the run: {e}")
                worst = 1
                ended = getattr(e, "rc_ended", frozenset())    # what the batch had already ended stays as it is
                for r in batch:
                    if r["id"] in ended:
                        continue
                    try:
                        ops.finish_request(r["id"], "failed", note=f"ops store busy: {e}"[:300])
                    except ops.BUSY_ERRORS:
                        pass                 # still running in the file; the next builder start fails it (S2)
                time.sleep(POLL_S)
                continue
            for row in rows:
                print(base.format_check(row), flush=True)
                # The hourly pass (no dataset named) does not exit 1 on a refused key: the row stays red (base.KEY_REFUSED).
                if row["result"] == "failed" and not (dataset is None and base.key_refused(row)):
                    said.append(f"{row['dataset']}: {row.get('note') or 'failed'}")
                    worst = 1
            line = _build_line(batch, rows, time.monotonic() - started)
            if line:
                print(line, flush=True)
                session_names.after_build(registry[batch[0]["dataset"]].kind)       # #3168: never raises


def _queue_due(reasons: list[str], **step) -> tuple[set[str], int]:
    """``due.enqueue_due``, its lines printed: the datasets it queued, and 1 when one could not be asked."""
    queued, failed = set(), 0
    for name, why, rid, error in due.enqueue_due(**step):
        print(f"{name}: {why}", file=sys.stderr, flush=True)
        if error:
            # The one reason that can fail the pass on its own, with every dataset run ok (#1119).
            reasons.append(f"due {name}: {why}")
            failed = 1
        if rid:
            queued.add(name)
    return queued, failed


#: How much of the summary line a failed pass prints. ``homeops/runs.py`` keeps a job's last line as its
#: ``job_runs.message`` and cuts it at 500 characters, so a longer line would only be cut there instead.
REASON_LINE_MAX = 500


def _say_failed(reasons: list[str]) -> None:
    """One last **stdout** line naming why the pass exits 1 (#1119).

    The hourly unit runs this CLI under ``core.automations run RC-Build``, which sends this process's output to
    ``RC-Build.log`` and prints nothing of its own, so the one line ``jobrun`` and ops.db keep of a job is the last
    line printed above it. Every reason this pass collected goes on that line: the failed datasets with their step,
    the due step's own failures, and a store that stayed busy. Without reasons (a dataset run whose row was
    printed by another path) the line still says the pass failed, because an exit 1 with nothing said is what
    sent us looking in three empty places.
    """
    print(f"pass failed: {'; '.join(reasons) if reasons else 'no reason recorded'}"[:REASON_LINE_MAX], flush=True)


def _terminate(signum, frame) -> None:
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m revenuechaser.rcdata.build")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--once", action="store_true")
    run.add_argument("--dataset", choices=sorted(DATASETS))
    run.add_argument("--as-of", dest="as_of", help="with --dataset: the as-of date to queue (default: the dataset's own, for "
                     "uw/spot_expiry_strike the latest complete session; a later day is refused)")
    shrink_help = ("let this build swap in a smaller table of this dataset's own (a source removed on purpose); "
                   "without it a table that empties or loses more than 1%% of its rows refuses the swap, and "
                   "another dataset's table keeps that guard even with it")
    run.add_argument("--allow-shrink", action="store_true", help="with --dataset: " + shrink_help)
    run.add_argument("--allow-shrink-table", dest="shrink_tables", action="append", metavar="TABLE",
                     help="with --dataset: let only this table of the dataset's shrink (repeatable); every other "
                          "guard stays on, unlike --allow-shrink")
    run.add_argument("--reread", nargs="*", metavar="QUESTION", default=None,
                     help="with --dataset sec/reads: the owner's word for a mass re-read. Without it a run asks only "
                          "new filings and retries, up to the day cap; with it every stale company is asked. Named "
                          "questions (--reread debt.note) limit the word to those; the others run as usual")
    scope_help = ("with --dataset: ask only these spine tiers (A,B,C,D) / only these tickers, instead of the "
                  "dataset's own set; a dataset that cannot narrow its fetch says so on its check row (#265)")
    group_help = ("the extra groups to ask besides the tiers and names: anchors (the benchmarks and rotation "
                  "ETFs), watchlist, cover_classes. A narrowed request gets only what it names; a request that "
                  "names nothing is the daily run and gets all three (Karar 82)")
    no_duckdb_help = '("stage only": fetch and write Parquet, leave the serving DuckDB as it is; the request ends "skipped" and the dataset stays due, so the next ordinary pass builds it)'
    no_parquet_help = ('("raw only": fetch into the raw store and stop, with no Parquet partition; it implies '
                       "--no-duckdb, because Parquet is the only input a build reads)")
    deprecated_help = "the old name of --no-duckdb, kept for queued requests and runbooks (#498); deprecated"
    run.add_argument("--no-duckdb", dest="no_duckdb", action="store_true",
                     help="with --dataset: " + no_duckdb_help)
    run.add_argument("--no-parquet", dest="no_parquet", action="store_true",
                     help="with --dataset: " + no_parquet_help)
    run.add_argument("--no-build", dest="no_build", action="store_true", help=deprecated_help)
    run.add_argument("--tiers", help=scope_help)
    run.add_argument("--names", help=scope_help)
    run.add_argument("--include", help=group_help)
    # avo, 24 Nov 2026: two timers, a storage fetch always on and a storage build he switches (due._pass_mode).
    split = run.add_mutually_exclusive_group()
    split.add_argument("--fetch-only", dest="stage", action="store_const", const="fetch",
                       help="without --dataset: the hourly storage fetch: every due source to raw and Parquet "
                            "(a full source as parquet), never a DuckDB build")
    split.add_argument("--build-only", dest="stage", action="store_const", const="build",
                       help="without --dataset: the storage build: the full sources whose newest check is a "
                            "Parquet stage, built into their serving DuckDB, then the queue")
    run.add_argument("--kind", dest="kinds", action="append", default=[], choices=sorted(serving.KINDS),
                     help="with --build-only: only this serving kind's datasets, queued and drained (repeatable; "
                          "avo, 24 Nov 2026: market builds twice a day on a timer of its own)")
    at = sub.add_parser("attended")
    at.add_argument("--dataset", choices=sorted(base.attended_names()),
                    help="only this attended dataset")
    bf = sub.add_parser("backfill")
    bf.add_argument("datasets", nargs="+", metavar="dataset")
    bf.add_argument("--from", dest="start")
    bf.add_argument("--to", dest="end")
    bf.add_argument("--allow-shrink", action="store_true", help=shrink_help)
    bf.add_argument("--no-duckdb", dest="no_duckdb", action="store_true", help=no_duckdb_help)
    bf.add_argument("--no-parquet", dest="no_parquet", action="store_true", help=no_parquet_help)
    bf.add_argument("--no-build", dest="no_build", action="store_true", help=deprecated_help)
    bf.add_argument("--tiers", help=scope_help)
    bf.add_argument("--names", help=scope_help)
    bf.add_argument("--include", help=group_help)
    bf.add_argument("--dry-run", action="store_true",
                    help="print what the backfill would ask (a dataset that has a dry run: wrds/prices) and stop: "
                         "no login, no query, no write")
    for sp in (run, at, bf):
        sp.add_argument("--wait", type=float, default=None, metavar="SECONDS",
                        help="how long to wait for the store's writer turn before exit 3 (default: "
                             f"{DEFAULT_WAIT_S:.0f} for a person's command, 0 for the hourly run)")
    args = p.parse_args(argv)
    # --no-build is the deprecated alias of --no-duckdb: translate it once here, so every check below sees one
    # name (#498). --no-parquet implies --no-duckdb (Parquet is a build's only input). A queued request still
    # carries ``no_build`` as well as ``no_duckdb``: ops.sqlite outlives a rollback, and a builder from before the
    # rename would otherwise read neither name and build the serving file the person asked it not to touch.
    if getattr(args, "no_build", False) or getattr(args, "no_parquet", False):
        args.no_duckdb = True
    if getattr(args, "no_build", False):
        print("--no-build is deprecated: it is --no-duckdb (fetch and Parquet, no serving build). "
              "--no-parquet is the raw-only mode.", file=sys.stderr)
    if args.cmd == "run" and not args.dataset and (args.as_of or args.allow_shrink or args.shrink_tables
                                                   or args.reread is not None or args.no_duckdb or args.tiers
                                                   or args.names or args.include):
        # They only shape the request queued for --dataset; without it they would be dropped silently (F5).
        p.error("--as-of, --allow-shrink, --allow-shrink-table, --reread, --no-duckdb, --no-parquet (and the deprecated --no-build), --tiers, "
                "--names and --include need --dataset")
    stage = getattr(args, "stage", None)
    if stage and args.dataset:
        p.error("--fetch-only and --build-only are the hourly passes: they take no --dataset")
    kinds = tuple(getattr(args, "kinds", None) or ())
    if kinds and stage != "build":
        p.error("--kind goes with --build-only")
    scope = {k: [n.strip() for n in v.split(",") if n.strip()]
             for k, v in (("tiers", getattr(args, "tiers", None)), ("names", getattr(args, "names", None)),
                          ("include", getattr(args, "include", None))) if v}
    try:
        asked = base.parse_scope(scope)                 # the builder's own reader, so the CLI cannot differ from it
    except ValueError as e:
        p.error(str(e))
    scope = {k: list(v) for k, v in (("tiers", asked.tiers), ("names", asked.names),
                                     ("include", asked.include)) if v}
    if args.cmd == "backfill":
        args.datasets = [n.strip() for a in args.datasets for n in a.split(",") if n.strip()]
        unknown = [n for n in args.datasets if n not in DATASETS]
        if unknown or not args.datasets:
            p.error(f"unknown dataset(s) {unknown}; known: {', '.join(sorted(DATASETS))}")
        need = [n for n in args.datasets if getattr(DATASETS[n], "backfill_needs_from", True)]
        if need and not args.start:
            p.error(f"--from is required for {', '.join(need)}")

    if args.cmd == "backfill" and args.dry_run:
        from datetime import date
        for name in args.datasets:
            ds = DATASETS[name]
            if not hasattr(ds, "dry_run"):
                print(f"{name}: no dry run", file=sys.stderr)
                continue
            end = date.fromisoformat(args.end) if args.end else ds.default_as_of()
            print("\n".join(ds.dry_run(date.fromisoformat(args.start) if args.start else None, end)), flush=True)
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs every request URL at INFO, query string included, and FRED's key is in the query.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    # systemd stops the unit with SIGTERM: as SystemExit it unwinds through the run's finally, which writes the call
    # counter, instead of ending the process where it stands.
    signal.signal(signal.SIGTERM, _terminate)
    if args.cmd == "attended":
        names = base.attended_names()
        if not names:
            # #1361: no WRDS dataset is attended any more. An empty set means nothing can ever be drained here,
            # so say so instead of waiting for a terminal that would have nothing to do.
            print("nothing to do: no dataset declares attended", file=sys.stderr)
            return 0
        if not at_a_terminal():
            # N4: a dataset is attended because it must not start on its own (``delisted/serving``, #1219).
            # Refusing a runner with no terminal turns that convention into a guard, so a mis-wired timer cannot
            # reach them; the requests stay queued for a person.
            print(f"builder not started: attended needs a terminal (a person runs {', '.join(sorted(names))})",
                  file=sys.stderr)
            return 3
        # #321: a request a killed run left `running` would hide here and keep the Fetch button at 409. Closing it
        # needs no lock (#602: only a run whose own pid is gone), and the person is told to queue it again.
        closed = ops.fail_dead_requests()[0]
        if closed:
            print(f"closed {closed} request(s) whose run was killed; press Fetch to queue it again",
                  file=sys.stderr, flush=True)
        if not _attended_queued(args.dataset):
            # N2: otherwise it would sit on the writer turn for the whole wait and then exit without a word.
            print("no attended request queued", file=sys.stderr)
            return 0
    # Every reason this pass has for exiting 1, printed as its last line (``_say_failed``, #1119).
    reasons: list[str] = []
    wait = default_wait_s(args.cmd, getattr(args, "dataset", None)) if args.wait is None else max(0.0, args.wait)
    fetch_pass = stage == "fetch"
    # #1541: ``--fetch-only`` and ``--no-duckdb`` write the same files -- raw and Parquet, no serving file -- so
    # they take the same locks. Reading only ``args.no_duckdb`` here made the hourly pass a builder: it took the
    # build gate, held ``BUILDER_LOCK`` through its whole fetch, and took no dataset lock, which left
    # ``base.heavy_fetch_problem`` (avo's one condition for option A) unable to see a scheduled heavy fetch.
    fetch_only = bool(getattr(args, "no_duckdb", False)) or fetch_pass
    with contextlib.ExitStack() as stack:
        base.FETCH_ONLY_PASS = fetch_pass       # the guard under the queue's own: no request of this pass builds
        stack.callback(setattr, base, "FETCH_ONLY_PASS", False)
        if fetch_only:
            got, problem = _take_fetch_locks(stack, _fetch_lock_names(args), wait)
        else:
            # avo's rule (#212): a live write needs a fresh verified backup. Checked before the turn, because no
            # wait makes a stale copy fresh. Only a run that replaces a served file reaches this branch: a
            # fetch-only run, the hourly ``--fetch-only`` pass included, writes raw files and Parquet partitions,
            # which the next build reads again.
            stale = base.backup_problem()
            got, problem = (False, stale) if stale else _take_the_turn(stack, wait)
        if not got:
            # Exit 3 is "nothing was done", but it is still a red job row with no reason anywhere, so it says
            # which holder it waited for on stdout too (#1119).
            print(f"builder not started: {problem}", file=sys.stderr)
            _say_failed([f"not started: {problem}"])
            return 3
        if not fetch_only:
            # A fetch-only run is not a builder: it must not mark a builder's presence (that would stop the real
            # one from starting), it leaves no build file to sweep, and another builder's orphans are not its own.
            rawstore._register_presence(Path(config.MARKET_DIR) / ops.FILE_NAME)
            for kind in serving.KINDS:
                for stale in serving.sweep_builds(kind):
                    print(f"removed the stale build file {stale.name}", file=sys.stderr, flush=True)
            orphans = ops.fail_orphans()
            if any(orphans):
                print(f"failed {orphans[0]} request(s) and {orphans[1]} run(s) a dead builder left running",
                      file=sys.stderr, flush=True)
        if args.cmd == "attended":
            # A person is at this terminal (the WRDS login and Duo), so this runner may run what others queued.
            code = _run_queue(args.dataset, once=True, only=base.attended_names(), attended_ok=True,
                              reasons=reasons)
            if code:
                _say_failed(reasons)
            return code
        if args.cmd == "backfill":
            params = {"mode": "backfill", **({"from": args.start} if args.start else {}),
                      **({"to": args.end} if args.end else {}),
                      **({"allow_shrink": True} if args.allow_shrink else {}),
                      **({"no_duckdb": True, "no_build": True} if args.no_duckdb else {}),
                      **({"no_parquet": True} if args.no_parquet else {}), **scope}
            worst = 0
            for name in args.datasets:
                mine = _own_requests_only(name)
                rid = ops.enqueue(name, params, by="cli")
                # #502: a fetch-only run holds no builder lock, so it drains only fetch-only requests.
                req = ops.next_request(name, by=mine, fetch_only=fetch_only)
                while req is not None and req["id"] != rid:      # an older request of this dataset goes first
                    print(base.format_check(base.run_request(req)), flush=True)
                    req = ops.next_request(name, by=mine, fetch_only=fetch_only)
                row = base.run_request(req)
                print(base.format_check(row), flush=True)
                if row["result"] == "failed":
                    reasons.append(f"{row['dataset']}: {row.get('note') or 'failed'}")
                worst = max(worst, int(row["result"] == "failed"))
            if worst:
                _say_failed(reasons)
            return worst
        mine = _own_requests_only(args.dataset) if args.dataset else None
        tables = getattr(args, "shrink_tables", None)
        if args.dataset and (args.as_of or args.allow_shrink or tables or args.reread is not None or args.no_duckdb
                             or scope or not ops.queued(args.dataset, by=mine)):
            params = {**({"as_of": args.as_of} if args.as_of else {}),
                      **({"allow_shrink": True} if args.allow_shrink else {}),
                      **({"allow_shrink_tables": tables} if tables else {}),
                      **({"reread": args.reread or True} if args.reread is not None else {}),
                      **({"no_duckdb": True, "no_build": True} if args.no_duckdb else {}),
                      **({"no_parquet": True} if args.no_parquet else {}), **scope}
            ops.enqueue(args.dataset, params or None, by="cli")
        due_failed = 0
        if not args.dataset:
            _, due_failed = _queue_due(reasons, stage=stage, kinds=kinds)
            # The prunes delete ops rows, so only the pass that checked the backup runs them (not --fetch-only).
            if not fetch_pass:
                try:
                    pruned = ops.prune_issues()
                except ops.BUSY_ERRORS as e:                 # best effort: the next hour prunes, the queue still drains
                    print(f"build_issues: prune skipped, ops store busy: {e}", file=sys.stderr, flush=True)
                else:
                    if pruned:
                        print(f"build_issues: {pruned} resolved row(s) pruned", file=sys.stderr, flush=True)
                # The run rows keep a year (avo, 20 Nov 2026), and this pass is their deleter: it is the writer of this
                # store, so there is no second writer and no new timer. Best effort, like the issues above.
                try:
                    gone = ops.prune_runs()
                except ops.BUSY_ERRORS as e:
                    print(f"run rows: prune skipped, ops store busy: {e}", file=sys.stderr, flush=True)
                else:
                    if any(gone.values()):
                        print("run rows pruned past " + f"{ops.RUN_ROWS_DAYS} days: "
                              + ", ".join(f"{t} {n}" for t, n in sorted(gone.items()) if n),
                              file=sys.stderr, flush=True)
        # A due step that failed still drains the queue, then fails the pass, so an hourly error is not an exit 0.
        # Without --dataset this is the hourly pass, which leaves the attended requests queued for the terminal
        # that may run them.
        skip = () if args.dataset else base.attended_names()
        # a kind's own build drains only that kind's requests (next_request takes skip or only, never both)
        only = ([n for n, d in DATASETS.items() if d.kind in kinds and n not in skip] if kinds else None)
        skip = () if kinds else skip
        # The storage fetch also takes the schedule's own requests (a full one from before the split included) and
        # stages them only; a person's full Fetch waits for the storage build (avo, 24 Nov 2026)
        def drain(only=only, skip=skip, ran_heavy=None) -> int:
            return _run_queue(args.dataset, args.once, skip=skip, only=only, by=mine,
                              fetch_only=fetch_only, lock_fetch=fetch_pass,
                              or_by=due.REQUESTED_BY if fetch_pass else None, reasons=reasons,
                              own_timer=bool(kinds), ran_heavy=ran_heavy)
        heavy_run: list[str] = []
        code = max(drain(ran_heavy=heavy_run), due_failed)
        if stage == "build" and not args.dataset:
            # #3197: a fetch request still in the queue is drained here, after the due step had found nothing staged
            # (sec/forms, 28 Dec 2026), so what this drain staged is asked for once more. The second drain takes
            # only that, and after a heavy dataset no other heavy one: that waits for a fresh process (#812), also when
            # a fetch beside this build staged it meanwhile.
            wait = base.heavy_names() - set(heavy_run) if heavy_run else ()
            try:
                staged = {n: d for n, d in DATASETS.items() if (not kinds or d.kind in kinds) and n not in wait
                          and due._staged(ops.read_latest_check(n))}
            except ops.BUSY_ERRORS as e:                 # what was built stands; the next pass finds the stage
                print(f"second look skipped, ops store busy: {e}", file=sys.stderr, flush=True)
                staged = {}
            again, failed = _queue_due(reasons, datasets=staged, stage=stage, kinds=kinds) if staged else (set(), 0)
            code = max(code, failed, drain(sorted(again), ()) if again else 0)
        if code:
            _say_failed(reasons)
        return code


if __name__ == "__main__":
    sys.exit(main())
