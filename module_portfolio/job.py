"""The run of the ``portfolio`` job: ask IBKR for the report, read it, check it, store it (#1818).

Whatever goes wrong, the caller sees :class:`PortfolioError` with a fixed sentence and nothing of the cause: the job runner
writes a failed job's traceback to the server log, and a database error quotes the row it refused.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from revenuechaser.core import calendar
from revenuechaser.module_portfolio import flex, store

LOCAL = ZoneInfo("Europe/Amsterdam")
#: The hours a scheduled run may ask IBKR in: from its nightly report on, until the US session.
ASK_FROM, ASK_UNTIL = 7, 15

UNREADABLE = "The report could not be read."
UNSTORED = "The report could not be stored."


class PortfolioError(Exception):
    """A run that stored nothing. ``str()`` is a fixed sentence that holds no private value."""

    def __init__(self, kind: str, said: str):
        self.kind, self.said = kind, said
        super().__init__(said)


def expected_day(now: datetime) -> date:
    """The day a report should exist for: the last US session before today in Amsterdam."""
    return calendar.previous_trading_day(now.astimezone(LOCAL).date() - timedelta(days=1))


def _local_day(at: float) -> date:
    return datetime.fromtimestamp(at, LOCAL).date()


def run(fetch: Callable[[], bytes], *, scheduled: bool = False, now: datetime | None = None) -> str:
    """One pass; returns its note: a day, counts and a state. ``fetch`` gives the report's XML.

    A scheduled run asks IBKR nothing outside :data:`ASK_FROM` to :data:`ASK_UNTIL`, or when the last session's report is
    already stored, or when IBKR refused the key or the query earlier that day (it blocks a key after too many refused
    requests). A run by hand always asks. A report of an earlier day is stored and is no error. ``now`` is when the run
    was asked for, so one that waited behind a long job still counts for its own hour."""
    now = now or datetime.now(LOCAL)
    want = expected_day(now)
    if scheduled:
        if not ASK_FROM <= now.astimezone(LOCAL).hour < ASK_UNTIL:
            return "Portfolio: outside the hours IBKR is asked in."
        have = _step(store.newest_day, "store", UNSTORED)
        if have is not None and have >= want:
            return f"Portfolio: the report of {have} is already stored."
        last = _step(store.last_run, "store", UNSTORED)
        if last and last["kind"] in ("key", "query") and _local_day(last["run_at"]) == now.astimezone(LOCAL).date():
            return f"Portfolio: {last['said']} Not asked again today."
    try:
        body = _step(fetch, "report", UNREADABLE)
        accounts = _step(lambda: flex.parse(body), "report", UNREADABLE)
        _step(lambda: store.save(accounts), "store", UNSTORED)
    except PortfolioError as exc:
        kind, said = exc.kind, exc.said
    else:
        kind, said = "ok", ""
    _step(lambda: store.note(kind, said), "store", UNSTORED)
    if scheduled and kind == "later" and now.astimezone(LOCAL).hour < ASK_UNTIL - 1:
        return f"Portfolio: {said}"             # the next hour asks again; only the day's last run is an error
    if kind != "ok":
        raise PortfolioError(kind, said)
    day = max(a["report"]["report_date"] for a in accounts)
    off = sum(not a["report"]["adds_up"] for a in accounts)
    return (f"Portfolio: report of {day}, {sum(len(a['positions']) for a in accounts)} positions, "
            f"{len(accounts)} account(s), {max(len(a['values']) for a in accounts)} days of account value"
            + ("" if day >= want else f"; the report of {want} is not out yet")
            + (f"; {off} account(s) do not add up" if off else "") + ".")


def _step(do: Callable, kind: str, said: str):
    """``do()``; any failure leaves as a :class:`PortfolioError` that carries no cause. An error that brings its own fixed
    sentence (``kind`` and ``said``: the client's and the parser's) keeps it."""
    try:
        return do()
    except Exception as exc:  # noqa: BLE001 - the boundary no private value crosses
        if isinstance(getattr(exc, "said", None), str):
            kind, said = getattr(exc, "kind", kind), exc.said
        else:
            said = f"{said} ({type(exc).__name__})"
    raise PortfolioError(kind, said)       # outside the except, so the cause is not chained to it
