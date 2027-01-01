"""The nightly Fetch of one board (avo 17 Nov 2026, choice a): ``python -m revenuechaser.scripts.board_fetch <board>``.

One RC-Fetch-<Board> registry row per board, each its own server timer, installed disabled: a board's timer is switched
on only once its review and rule decisions are done. The task runs after the nightly prices build and asks nothing until
the dashboard reports nothing writing a store (``/api/idle``: no dashboard job, no job lock such as the hourly
builder's ``rcdata_build``, no other store process; a lock that writes no store does not count, ``jobs.in_the_way``),
waiting for that up to the task's deadline, and until that build
holds SPY's complete bar of the latest complete New York session (``ledger.d01_has_session``, the freeze's own
anchor), so the Fetch scores on the same session the forecast ledger freezes; otherwise it exits ``EXIT_NOT_READY``.
The Fetch runs in the dashboard, the one writer: the task posts ``/run/<route>`` with the ``X-RC-Panel`` header and
polls ``/api/job/<id>``, as the Value Chain and SPX Gamma night tasks do. It prints one JSON line with the job's notes
(the freeze outcome, ``core.ledger``) and exits 0 only when the job is done. A News Fetch that is done with gaps (IBKR
headlines it could not read) exits ``EXIT_GAPS``, which the Jobs board shows amber.

Five boards are not nightly and have no session to wait for: ``news`` (the News board's own Fetch, hourly, #1836),
``news-reading`` (hourly, #1234), ``news-sentiment`` (hourly, plan v5), ``portfolio`` (hourly,
#1818) and ``relatedness`` (the weekly Sunday profiling pass, #1255, whose timer keeps its own ``life-rc-relatedness``
name). They run as
soon as the store is idle. The idle wait is what #1255 is about: the profiling run used to open the board file in
a writer process of its own and exit 1 on ``StoreLockedError`` ~29 s later, losing the week's run; here a busy
store postpones it inside the window, and only a store still busy at the deadline ends the run -- with
``EXIT_NOT_READY``, which the Jobs board reads as "nothing written", not as a failure.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date

import httpx

from revenuechaser.app.jobs import GAPS, in_the_way
from revenuechaser.core import calendar, job_lock, ledger, llm_backup
from revenuechaser.core.providers import evren

EXIT_NOT_READY = 3
EXIT_GAPS = 4                           # done, but a part of the data is missing (home-server jobs.toml nonzero_means)
DASHBOARD = "http://127.0.0.1:8000"     # app.dashboard.main's port
_HEADERS = {"X-RC-Panel": "cli"}        # every non-GET request needs it (CLAUDE.md)
_POLL_S = 20.0
_AGAIN = 30                              # polls (ten minutes) before a refused or failed job is asked for again
_WAIT_S = 100 * 60                      # how long a run waits for the store to go idle
#: Boards whose unit allows a longer wait than ``_WAIT_S``. The weekly Relatedness run has a 4 h unit limit
#: (``life-rc-relatedness.service``), and waiting is the whole point of #1255: a busy store must postpone the run,
#: not end the week's one chance at it.
#: The hourly News Fetch (#1836) the other way: it gives up inside its own hour, so a busy store skips one hour
#: instead of running into the next tick (``life-rc-fetch-news.service`` has a 50 min limit).
#: News reading (hourly, #1234) has a 30 min unit limit (#1888): its wait ends at
#: 19 min, so a busy store ends the run with exit 3 instead of systemd killing it.
#: News sentiment (hourly, plan v5) has a 15 min unit limit and its pass took 108 to 261 s (26 Dec 2026): 6 min of wait, because the
#: store is looked at again with EVREN's turn in hand (#3150).
_BOARD_WAIT_S = {"relatedness": 230 * 60, "news": 40 * 60, "news-reading": 19 * 60,
                 "news-sentiment": 6 * 60,
                 # Portfolio (hourly, #1818) has a 30 min unit limit: the rest is for a report IBKR is still making.
                 "portfolio": 20 * 60,
                 # The Earnings Radar's record keeps asking to New York's open (15:30 Amsterdam) also from 12:38 on: the timer
                 # starts no second call while this one runs, so a wait that ended earlier would lose the day.
                 "earnings-record": 170 * 60}
#: What a job gets at least from the press on, however late the store went idle (#3062: a reading that started at the end of
#: the wait was reported as failed 47 s before it finished). For a board of ``_BOARD_WAIT_S`` wait and job together end inside the unit's limit,
#: so the time counts from before the press: its answer alone can take a minute (#3150).
_JOB_S = 8 * 60
_BOARD_JOB_S = {"news-sentiment": 6 * 60}

# board -> the dashboard's job route (app/dashboard.py ``jobs.register``)
ROUTES = {
    "ag": "module_asymmetric_growth",
    "swing": "swing",
    "fundamentals": "module_fundamentals",
    "comovement": "module_comovement",
    # avo 18 Nov 2026 ("Zamanlayiciyi kur"): the two boards that only had a dashboard button. /run/rotation also
    # queues the Money flow refresh; /run/earnings with no dates fetches the server's today (Amsterdam), which at
    # the timer's hour is the coming New York session.
    "rotation": "rotation",
    "earnings": "earnings",
    # Lifecycle (#65, avo 25 Dec 2026): one scan of the stored prices and statements; its one press also freezes the day.
    "lifecycle": "module_lifecycle",
    # Chart Setups (#68): one scan of the stored daily bars, no provider.
    "chart-setups": "module_chart_setups",
    # The Earnings Radar's daily record (#3125): the board's scoring, written down and not shown.
    "earnings-record": "earnings_record",
    # The News board's own Fetch (#1836): the calendar build Welcome's macro calendar reads, next week's watch-list
    # earnings, the IBKR headlines and the page; hourly at :15, before Welcome's :35 rebuild.
    "news": "module_news",
    # News reading (#1234): the EVREN reading of the finished hour's stored headlines, hourly at :20.
    "news-reading": "news_reading",
    # News sentiment (plan v5, 12 Dec 2026): the TF-IDF classifier scores the stored headlines, hourly at :50.
    "news-sentiment": "news_sentiment",
    # Portfolio (#1818): IBKR's Flex report of the owner's positions, asked hourly at :55 and only while one is due.
    "portfolio": "portfolio",
    # Relatedness profiling, weekly Sunday 22:15 (#1255). Its own unit pair is life-rc-relatedness, not
    # life-rc-fetch-relatedness: the timer predates this task and keeps its name.
    "relatedness": "module_relatedness",
}

#: Extra form fields one board's route takes, beside the ``mode=fetch`` every press here says (#2770). The weekly Relatedness run's spend ceiling is avo's 10 USD
#: (2 Nov 2026) and counts only when the board's writer is DeepSeek; the module's own default is 25, so the task
#: has to say it, exactly as the ``--cap 10`` of the registry row it replaces did.
#: ``scheduled`` is what tells the Portfolio job to ask IBKR nothing when the day's report is already stored (#1818).
FORM: dict[str, dict[str, str]] = {"relatedness": {"usd_cap": "10"}, "portfolio": {"scheduled": "1"}}

#: The boards whose Fetch scores against a session and so waits for its SPY bar. The others run as soon as the
#: store is idle, whatever day it is: the News calendar holds days still to come (#1836), the hourly
#: reading reads the hour that has just finished (#1234), the sentiment pass scores stored headlines (plan v5), the
#: Portfolio report is IBKR's own (#1818), and the Relatedness profiling pass scores profiles against each other, not against a session (#1255).
NEEDS_SESSION = frozenset(ROUTES) - {"news", "news-reading", "news-sentiment", "portfolio",
                                     "relatedness"}

#: The boards that look for that bar again until their deadline or New York's open, and ask again for a job that was refused
#: or failed, where the others do either once: nothing else is this job's work, and a session without a record stays empty.
#: shortcut: Asymmetric Growth, Swing, Fundamentals and Chart Setups record their day too (``core/board_record.py``) and ask
#: once; after a refusal a Fetch by hand before the next session's close still writes it (after an outage only once the
#: prices are built again). Add them when days go missing.
KEEPS_ASKING = frozenset({"earnings-record"})


#: The boards whose job asks EVREN, which takes one request at a time, and that LLM job (``core.llm_jobs``): the run holds EVREN's
#: turn, and the SEC reader waits with its next request until the job is done.
LLM_JOB = {"news-reading": "news.reading", "news-sentiment": "news.sentiment"}
TAKES_A_TURN = frozenset(LLM_JOB)
#: How long a job with a ready backup writer waits for that turn before it runs on the backup.
BACKUP_WAIT_S = 60.0

#: board -> the locks (by prefix) it waits for although they write no store. The Relatedness Fetch holds the ``relatedness`` lock, which stops an SEC reads round
#: (``sec_reads.asker.busy_problem``, ``wait_for_stores``), and that round holds ``rcdata_fetch_sec_reads`` before it asks. The Earnings Radar's record waits for every lock (``""``) but a running SEC reader's, because
#: its route refuses beside any of those (``dashboard.run_earnings_record``) and a refused job counts as a failed one here.
WAIT_FOR: dict[str, tuple[str, ...]] = {"relatedness": ("sec_reads_ask", "rcdata_fetch_sec_reads"), "earnings-record": ("",)}


def _wait_idle(deadline: float, wait_for: tuple[str, ...] = (), look_once: bool = False) -> list[str]:
    """Poll ``/api/idle`` until it says idle (``[]``) or ``deadline`` passes (the last reasons). The builder runs
    hourly, not after a fixed nightly step, so a timer alone cannot order a Fetch after it (17 Nov 2026).

    A lost connection, or a page that is not JSON, is a dashboard being restarted, most often by a deploy, so it is waited
    out like a busy store: on 22 Dec 2026 it ended all five daily Fetches. Only a dashboard still away at ``deadline``
    raises. ``wait_for``: see ``jobs.in_the_way``. ``look_once``: neither a busy store nor a lost dashboard is waited out."""
    while True:
        try:
            body = httpx.get(f"{DASHBOARD}/api/idle", timeout=30).json()
        except (httpx.TransportError, ValueError):       # ValueError: an HTML page where JSON was asked (#2127)
            if look_once or time.monotonic() > deadline:
                raise
        else:
            reasons = body.get("reasons") or ([] if body.get("idle") else ["not idle"])
            # A reader ``beside`` runs for days, so only a board that names its lock waits for it.
            busy = in_the_way(reasons, wait_for) + in_the_way(body.get("beside") or [], tuple(w for w in wait_for if w))
            if not busy or look_once or time.monotonic() > deadline:
                return busy
        time.sleep(_POLL_S)


def _wait_ready(board: str, deadline: float) -> tuple[date, str | None]:
    """The latest complete session, and why ``board`` cannot run on it (``None``: it can)."""
    while True:
        busy = _wait_idle(deadline, WAIT_FOR.get(board, ()))
        session = calendar.latest_complete_session()
        if busy:
            return session, "store busy: " + "; ".join(busy)
        if board in KEEPS_ASKING and calendar.in_us_session_window():
            return session, "the New York session is open"
        if board not in NEEDS_SESSION or ledger.d01_has_session(session, "SPY"):
            return session, None
        if board not in KEEPS_ASKING or time.monotonic() > deadline:
            return session, f"the prices store has no complete SPY bar for {session}"
        time.sleep(3 * _POLL_S)


def _ask_in_turn(board: str, deadline: float) -> dict:
    """:func:`_ask`, for a board of :data:`TAKES_A_TURN` while it holds EVREN's turn. The wait for the turn can outlast an idle
    store, so the store is looked at again with the turn in hand; a busy one, or a dashboard that is away, is waited for without
    it, because a reader inside that build may need the turn. A job that will not ask EVREN takes no turn. ``not_ready``: no turn,
    or no idle store, before ``deadline``; a dashboard still away at the last look is ``dashboard_down``. A job whose backup writer is ready
    (``core.llm_backup``) waits :data:`BACKUP_WAIT_S` for the turn and then runs on the backup without it. The job holds a lock
    of its own while it runs (``evren.NEWS_LOCK``), so one that outlasts this run is still alone at EVREN."""
    if board not in TAKES_A_TURN or not llm_backup.may_ask_evren(LLM_JOB[board]):
        return _ask(board, deadline)
    away = ""
    while True:
        backup = llm_backup.instead_of_evren(LLM_JOB[board])
        wait = max(0.0, deadline - time.monotonic())
        with job_lock.acquire(evren.TURN_LOCK, wait=min(wait, BACKUP_WAIT_S) if backup else wait) as got:
            if not got and not backup:
                try:
                    if away:                            # it may be back since: only the last look says what stood in the way
                        _wait_idle(deadline, look_once=True)
                except (httpx.HTTPError, ValueError) as exc:
                    return {"status": "dashboard_down", "error": str(exc) or type(exc).__name__}
                return {"status": "not_ready", "reason": "EVREN is asked by another run"}
            try:
                busy = _wait_idle(deadline, look_once=True)
            except (httpx.HTTPError, ValueError) as exc:
                busy, away = [], str(exc) or type(exc).__name__
            else:
                away = ""
            if not busy and not away:
                return _ask(board, deadline, {} if got else {"evren_busy": "1"})
        if time.monotonic() > deadline:
            return {"status": "dashboard_down", "error": away} if away else {"status": "not_ready", "reason": "store busy: " + "; ".join(busy)}
        time.sleep(_POLL_S)


def _ask(board: str, deadline: float, form: dict[str, str] | None = None) -> dict:
    """Post ``board``'s job once and follow it to its end, to ``deadline`` or for the job's own time; its ``status`` is "done" only for a job done.
    A look that fails is tried again until then; a dashboard that no longer knows the job was restarted, and the job is gone."""
    asked = time.monotonic()
    try:
        r = httpx.post(f"{DASHBOARD}/run/{ROUTES[board]}", headers=_HEADERS, timeout=60,
                       data={"mode": "fetch", **FORM.get(board, {}), **(form or {})})
        try:
            body = r.json()
        except ValueError:                              # a 404 or proxy page answers HTML, not JSON (#2124)
            body = {"error": r.text[:200]}
        if r.status_code != 202:
            return {"status": "refused", "http": r.status_code, "error": body.get("error")}
        end = max(deadline, asked + _BOARD_JOB_S.get(board, _JOB_S))
        lost = ""
        while time.monotonic() <= end:
            try:
                r = httpx.get(f"{DASHBOARD}/api/job/{body['job_id']}", timeout=30)
                job, lost = r.json().get("job") or {}, ""
            except (httpx.HTTPError, ValueError) as exc:     # ValueError: HTML, not JSON (#2127)
                job, lost = {}, str(exc) or type(exc).__name__
            else:
                if r.status_code == 404:
                    return {"status": "lost", "job_id": body["job_id"], "error": "the dashboard was restarted during the job"}
            if job.get("status") in ("done", "error", "cancelled"):
                return {"status": job["status"], "job_id": body["job_id"],
                        "message": job.get("message") or job.get("error"), "notes": job.get("notes") or []}
            time.sleep(_POLL_S)
        return {"status": "dashboard_down" if lost else "timeout", "job_id": body["job_id"], **({"error": lost} if lost else {})}
    except (httpx.HTTPError, ValueError) as exc:
        return {"status": "dashboard_down", "error": str(exc)}


def run(board: str) -> int:
    deadline, failed = time.monotonic() + _BOARD_WAIT_S.get(board, _WAIT_S), False
    while True:
        try:
            session, reason = _wait_ready(board, deadline)
        except (httpx.HTTPError, ValueError) as exc:
            print(json.dumps({"board": board, "status": "dashboard_down", "error": str(exc)}))
            return 1
        if reason:
            print(json.dumps({"board": board, "status": "not_ready", "reason": reason}))
            return 1 if failed else EXIT_NOT_READY      # a job that failed before stays a failure
        out = _ask_in_turn(board, deadline)
        # The portfolio's 400: no IBKR key yet; the board says so, no run failed.
        if out["status"] == "not_ready" or board == "portfolio" and out.get("http") == 400:
            print(json.dumps({"board": board, **out}))
            return EXIT_NOT_READY
        print(json.dumps({"board": board, "session": session.isoformat(), **out}, ensure_ascii=False), flush=True)
        if out["status"] == "done":
            # News only: a task chained on another board's Fetch (Earnings on Sector Rotation) waits for its exit 0.
            return EXIT_GAPS if board == "news" and (out.get("message") or "").startswith(GAPS) else 0
        if board not in KEEPS_ASKING or out["status"] == "cancelled" or time.monotonic() + _AGAIN * _POLL_S > deadline:
            return 1
        failed = True
        time.sleep(_AGAIN * _POLL_S)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("board", choices=sorted(ROUTES))
    return run(p.parse_args(argv).board)


if __name__ == "__main__":
    raise SystemExit(main())
