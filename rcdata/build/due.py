"""What is due: ``run`` without ``--dataset`` queues every due dataset before it drains the queue.

A dataset is due (``is_due``) when nothing holds it and its last run is old enough:

- an attended dataset is never due: it runs only from the CLI (PR 5). Since #1361 no WRDS dataset is one -- that
  login asks for no Duo push here -- so they follow their cadence; what is left is ``delisted/serving``, which
  declares it to stay off the hourly pass (#1219). A WRDS dataset whose
  last run failed **today** (New York) is not due again before the next day (#344: no hourly login retries; #1115:
  not for ever either, because a failure after the WRDS calls -- a refused serving swap -- would otherwise stop a
  daily dataset writing any check row at all until a person noticed). So at most one retry a day, and a run by a
  person (Fetch or CLI) that does not fail clears it at once;
- a dataset that ``starts_by_hand`` (every spine dataset) is not due until it has built once (a ``changed`` or
  ``unchanged`` check from a CLI run or a Fetch), so the first hourly pass after a deploy does not start it before
  the attended steps, and a first attempt that failed is not retried every hour before a person has seen it work;
- a pause in ``dataset_schedule`` holds it: its request is not queued; ``base.run_request`` skips a request of a
  paused dataset that was queued anyway (a Fetch, the CLI's), with a ``skipped: paused`` check row (PR #222);
- so does ``dataset_schedule.next_due`` while it is later than today in New York (a hold until that day);
- so does ``EARLIEST_NY_HOUR`` before its hour in New York (``wrds/prices``: the Compustat snapshot holds the
  session's bar only from the early morning there, and the dataset runs once a New York day);
- never built (no ``dataset_check`` row), or a last check that ``failed`` or was ``skipped`` (the day cap writes one,
  and so does the pause skip): due; except a failure of a ``DAY_CAPPED`` provider's dataset (Alpha Vantage) that
  holds no raw file for the day yet, due again only on the next New York day (with the day's raw file held a rerun
  costs no call, so a failed build or swap retries on the next pass);
- ``daily`` (the default, and what an unknown cadence reads as): due once the dataset's own ``default_as_of()`` has
  reached the last check's ``next_check_due`` (the next session after the as-of it ran for), so the SPX slice and the
  market series (as-of: the latest complete session, #643 F4) run on the first pass after each session completes.
  ``wrds/prices`` does not wait for that session while it lacks the newest one (``_lacks_session``): its source gives
  a session's bar the morning after, which can be a Saturday or a holiday. It then runs once each New York day;
  A check with no ``next_check_due`` (past the calendar's table) is due once the as-of is newer than the one it ran
  for, so a calendar run out does not make a dataset due every hour;
- its kind's automation (``ops.kind_automation``, set on the Settings page), or the dataset's own when it has one
  (``ops.dataset_automation``, #527: the source's Automated select; "as the file" is no row), decides what the hourly pass queues:
  ``off`` (the default) queues nothing for the kind, ``raw`` / ``parquet`` queue the same partial run a Fetch's ▾
  asks for, ``full`` the whole run. Under a partial mode a check the partial run itself wrote (a ``skipped`` with
  its stage note) counts as the run for the cadence, so the hourly pass does not queue the dataset again every
  hour; under ``full`` it stays due, so the next pass builds the rest. A person's Fetch is not touched by any of it;
- ``hourly`` (#643 F1, for the hourly economic calendar and headlines, and group 3's Earnings refresh): due once the
  run that wrote the last check started ``HOURLY_MIN`` minutes ago or more (``job_runs2.started_at`` through the
  check's ``run_id``; ``dataset_check`` holds only a day). Start, not finish: a run that took ten minutes would
  otherwise miss every second hourly pass. A check with no run behind it is due;
- a dataset in ``CHECK_DATES`` (``(month, day)`` pairs in New York) ignores its cadence: it is due once the newest
  of those dates has passed and no check since then succeeded, and only in ``NIGHT_HOURS`` (New York, = 02-05 in
  Amsterdam), so a heavy quarterly source (N-PORT) runs at night a few days after its release; a check that failed
  waits for the next night;
- ``weekly`` / ``monthly`` / ``quarterly``: due 7 / 30 / 91 days after the last check's ``checked_on``. The cadence is the
  ``dataset_schedule`` row's, else the dataset's own ``cadence`` attribute (the spine's weekly sources), else daily.
- a dataset with a ``rules_state()`` whose rules are no longer the ones its live file was built by (``rules_moved``):
  the build pass queues its build although no stage waits, because no Parquet file marks such a change;
- a start time (``ops.dataset_slot``, avo 24 Nov 2026: "daily ise ne zaman başlayacağını, weekly ise gün ve saat"):
  a daily or weekly dataset with one waits until its newest start (Amsterdam) has passed with no run since it. A
  weekly one is then due; a daily one still needs its next session as above. A start that passed before it was set
  is not owed, so setting Monday 22:00 on a Tuesday waits for the next Monday.

The request goes in through ``ops.enqueue_once`` (check and insert in one ``BEGIN IMMEDIATE``), so a dataset that
already has a request queued or running gets no second one, whoever queued the first.
"""
from __future__ import annotations

import inspect
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ...core import calendar
from .. import ops
from . import base

CADENCES = ("hourly", "daily", "weekly", "monthly", "quarterly")
DEFAULT_CADENCE = "daily"
#: ``quarterly`` (#775, for the 13F institution map): 91 days, the shortest calendar quarter, so a
#: dataset that ran on the first day of a quarter is due again inside the next one.
CYCLE_DAYS = {"weekly": 7, "monthly": 30, "quarterly": 91}
#: Under 60 so a pass that starts a few minutes early (timer jitter, a long pass before it) still finds it due.
HOURLY_MIN = 55
REQUESTED_BY = "schedule"
#: The kinds with a build timer of their own: the night chain's (core/automations.py NIGHT_BUILD_CHAIN), each waiting for
#: the kind before it, and options, which waits for the evening ThetaData chain (#2333). The hourly build pass leaves
#: them to that timer, so a chained kind never builds ahead of its predecessor (fundamentals at 02:16 before the 05:05
#: spine, #2267 NC2-F2 NC1-M2); a press still runs from the queue.
CHAINED_KINDS = ("options", "spine", "fundamentals", "ownership", "sec_forms")
#: A start time is an Amsterdam clock (avo's), for these cadences only; a weekly one names its day too.
AMS = ZoneInfo("Europe/Amsterdam")
SLOT_CADENCES = ("daily", "weekly")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ATTENDED_WHY = "attended: run from the CLI on the server (a person logs in; WRDS_USERNAME must be set)"
WRDS_FAILED_WHY = ("the last WRDS run failed today: again on the next New York day (no hourly retry, so no hourly "
                   "login; the last snapshot stays); a run by a person (Fetch or CLI) that does not fail clears it")
#: Providers whose day is too small to retry a failure every hourly pass (Alpha Vantage: 25 calls a day, shared by
#: the earnings calendar and the listing status): a failed check is due again on the next New York day (#349 S6).
DAY_CAPPED = frozenset({"alphavantage"})
#: Datasets checked on fixed days, not on a cadence. Kept here, not on the dataset: a change to the dataset's own
#: module is a rule change and restates what that dataset serves (``dirty.dataset_fingerprint``). N-PORT: the SEC posts a quarter's set on the
#: 3rd-9th of Jan/Apr/Jul/Oct (2024-2026; 2025q3 came 18 Nov, a shutdown), so the night of the 15th (avo, 17 Nov 2026:
#: "Senede 4 defa baksın").
CHECK_DATES = {"sec/nport": ((1, 15), (4, 15), (7, 15), (10, 15))}
#: The last day a dataset's provider answers; past it the dataset is never due again and the rows it last read
#: stand, instead of a dead endpoint being called on every pass (a failed check is due again at once) and the Settings
#: row reading "stale" for ever (#1432). Kept here rather than on the dataset for the reason :data:`CHECK_DATES` is.
#: No Unusual Whales dataset is here: it stays open through a weekly free account (avo, 4 Dec 2026, "haftada bir
#: free account alacağım"); ``uw/institutions`` is gone since F31 (its last snapshots are frozen Parquet) and
#: ``uw/screener_analysts`` was removed with the rest of UW's fundamentals code (avo 5 Dec 2026) --
#: avo swaps the key each week -- and a refused key is a failed check, not an end.
#: ``yfinance/float``: avo, 28 Dec 2026 ("Yahoo yu takipten cikalim", #3182). It was only the check of TradingView's
#: float and took 39 of a pass's 72 minutes. Its stored rows stay served; Yahoo's bars, estimates and earnings go on.
SOURCE_ENDS: dict[str, date] = {"yfinance/float": date(2026, 12, 28)}
#: Why such a dataset is not due, and why its Settings row is not stale. One sentence, one home.
SOURCE_ENDED_WHY = "not followed after {day}: the rows it last read stand (a run a person starts still reads it)"
#: The New York hours a ``CHECK_DATES`` dataset may start in: 20:00-22:59, 02:00-04:59 in Amsterdam.
NIGHT_HOURS = range(20, 23)
#: The earliest New York hour a dataset may be due in, where its source publishes on its own clock. Compustat's
#: daily security file gets a session's bar in the early morning New York -- WRDS stamps the product
#: "Data Last Updated: Nov. 19, 2026, 3:40 a.m.", and the snapshots this box holds agree: 01:23 NY was byte for byte
#: the one before it, while 07:15, 08:17 and 15:20 NY each held the previous session. ``wrds/prices`` runs once a
#: New York day (as-of today, next check the next session), so a pass at 00:05 would spend that day's run on a
#: snapshot one session short and leave the boards' Fetch without the bar it freezes on (avo, 19 Nov 2026).
EARLIEST_NY_HOUR = {"wrds/prices": 5}
#: Providers whose client names a refused key (``base.KEY_REFUSED``); add one when its client says it.
KEY_PROVIDERS = frozenset({"uw", "finnhub"})
#: Why a dataset waits after its provider refused the key today (``_key_refused``).
KEY_REFUSED_WHY = ("the {provider} key was refused today ({dataset}): again on the next New York day, or after a "
                   "person's run that works")
BY_HAND_WHY = "starts by hand: not due until a first run from the CLI or a Fetch has built it"
#: The stage notes a partial run leaves (``base.skip_note``), by the modes whose run they complete: a raw + Parquet
#: run also completes a raw-only mode, a raw-only run does not complete a raw + Parquet one.
STAGE_DONE = {"raw": (base.NO_PARQUET_NOTE, base.NO_DUCKDB_NOTE), "parquet": (base.NO_DUCKDB_NOTE,)}
# shortcut: a stage older than this many check rows no longer counts as the first run; at one skip an hour that is
# over a week of skips, so upgrade to an "ever staged" ops query only if a source sits skipped that long.
STAGE_LOOKBACK = 200
#: The longest a dataset's data stays collected but not built (avo, 25 Nov 2026, the build-lock split, option A,
#: Q1: "24 saat"). Past it ``stage_overdue`` holds, and the pass queues the build of what was staged whatever the
#: source's automation mode says -- without the ceiling a source under ``raw`` or ``parquet`` automation staged
#: every hour and was never built at all, because its own stage note counted as the mode's finished run (#1532).
STAGE_GAP_MAX_H = 24.0
#: The note of a build the ceiling asked for.
STAGE_OVERDUE_WHY = "staged more than {h:.0f} h ago ({age:.0f} h): the gap ceiling asks for its build"


#: The note of a build that :func:`rules_moved` asked for.
RULES_WHY = "its rules changed since the live file was built"


def last_slot(slot: dict | None, cadence: str, now: datetime) -> datetime | None:
    """The newest start of ``slot`` (an ``ops.dataset_slot`` row) at or before ``now``, in Amsterdam; None without a
    slot or for a cadence that has none. Day arithmetic on the local clock, so 22:00 stays 22:00 across a DST change."""
    if not slot or not slot.get("at") or cadence not in SLOT_CADENCES:
        return None
    hour, minute = (int(x) for x in str(slot["at"]).split(":"))
    local = now.astimezone(AMS)
    at = datetime.combine(local.date(), time(hour, minute), tzinfo=AMS)
    step = 7 if cadence == "weekly" else 1
    if cadence == "weekly":
        at -= timedelta(days=(local.weekday() - int(slot.get("weekday") or 0)) % 7)
    return at if at <= now else at - timedelta(days=step)


def first_slot(slot: dict | None, cadence: str, after: datetime) -> datetime | None:
    """The first start of ``slot`` at or after ``after``; None as ``last_slot``."""
    last = last_slot(slot, cadence, after)
    if last is None or last == after:
        return last
    return last + timedelta(days=7 if cadence == "weekly" else 1)


def slot_words(slot: dict, cadence: str) -> str:
    """``Mon 22:00`` for a weekly start, ``22:00`` for a daily one (Amsterdam)."""
    return (f"{DAYS[int(slot.get('weekday') or 0)]} " if cadence == "weekly" else "") + f"{slot['at']} Amsterdam"


def _slot_waits(ds, check: dict, cadence: str) -> tuple[bool, str] | None:
    """``is_due``'s answer from the start time: ``(False, why)`` before it, ``(True, why)`` for a weekly dataset
    whose start passed with no run since; None when no start applies (or a daily one's passed: the session rule)."""
    slot = ops.slot_get(ds.name) if cadence in SLOT_CADENCES else None
    start = last_slot(slot, cadence, calendar._now())
    if start is None:
        return None
    words = slot_words(slot, cadence)
    if start.timestamp() < float(slot.get("set_at") or 0):
        return False, f"starts {words}: set after the last one"
    started = ops.run_started_at(check["run_id"]) if check.get("run_id") else None
    ran = (float(started) >= start.timestamp() if started is not None
           else str(check.get("checked_on"))[:10] >= start.astimezone(calendar.NY).date().isoformat())
    if ran:
        return False, f"starts {words}: ran since the last one"
    return (True, f"{words} passed") if cadence == "weekly" else None


def _stage_done(check: dict, mode: str) -> bool:
    return check["result"] == "skipped" and str(check.get("note") or "").startswith(STAGE_DONE.get(mode, ()))


def _staged(check: dict | None) -> bool:
    """Whether ``check`` is a stage of any kind: a skip whose note is one of the two "do not build" switches'."""
    return bool(check) and check.get("result") == "skipped" and str(check.get("note") or "").startswith(
        (base.NO_PARQUET_NOTE, base.NO_DUCKDB_NOTE))


def stage_age_h(check: dict) -> float:
    """How many hours ago the run behind ``check`` started. A check whose run row is gone is aged by its own New
    York day, which can only make it look older, never younger, so the ceiling never fires early."""
    started = ops.run_started_at(check["run_id"]) if check.get("run_id") else None
    if started is not None:
        return max(0.0, (calendar._now().timestamp() - float(started)) / 3600.0)
    day = date.fromisoformat(str(check["checked_on"])[:10])
    return max(0.0, (calendar.today_ny() - day).days * 24.0)


def _first_stage(check: dict) -> dict:
    """The oldest stage since the last build (a ``changed`` or ``unchanged`` check); a failed run, a pause or a
    day-cap skip between two stages builds nothing, so it does not end the wait."""
    first = check
    for row in ops.recent_checks(check["dataset"], 400) if check.get("dataset") else ():
        if int(row["id"]) >= int(check["id"]):
            continue                  # the check itself, or a row written after it was read
        if row["result"] in ("changed", "unchanged"):
            break
        if _staged(row):
            first = row
    return first


def stage_overdue(check: dict | None) -> float | None:
    """The age in hours of the oldest stage that has waited longer than :data:`STAGE_GAP_MAX_H` for its build, else
    None.

    This is the one place the gap ceiling is decided (#1532). A ``--no-duckdb`` run leaves the data in Parquet and
    the serving file as it was; the build that follows is seconds long and needs no provider call. The age runs from
    the first stage since the last build, not the newest, because the fetch pass keeps staging (avo, 28 Nov 2026:
    "fetch her zaman devam etmeli build acik olmasa bile"): a newer stage must not make the waiting data look young.
    """
    if not _staged(check):
        return None
    age = stage_age_h(_first_stage(check))
    return age if age >= STAGE_GAP_MAX_H else None


def _day_raw_held(ds) -> bool:
    """True when ``ds`` already holds its raw file for ``default_as_of()``: a rerun reuses it at no call, so a failed
    build or swap may retry on the next hourly pass (review S6a of #349). A dataset with no ``raw_path`` holds none,
    and neither does one that keeps a file per company (``raw_path(ticker, quarter)``): no file stands for its day."""
    raw_path = getattr(sys.modules[type(ds).__module__], "raw_path", None)
    if raw_path is None or len(inspect.signature(raw_path).parameters) != 1:
        return False
    return raw_path(ds.default_as_of()).exists()


def _dated(ds, check: dict | None) -> tuple[bool, str]:
    """``is_due`` for a ``CHECK_DATES`` dataset: the newest date passed, nothing checked since, at night."""
    today = calendar.today_ny()
    last = max(date(y, m, d) for y in (today.year - 1, today.year) for m, d in CHECK_DATES[ds.name]
               if date(y, m, d) <= today).isoformat()
    on = str(check["checked_on"])[:10] if check else ""
    if on >= last and check["result"] != "failed":
        return False, f"checked on {on}, after its check date {last}"
    if check and check["result"] == "failed" and on >= today.isoformat():
        return False, "failed today: again the next night"
    if calendar._now().astimezone(calendar.NY).hour not in NIGHT_HOURS:
        return False, f"check date {last} passed: waits for the night"
    return True, f"check date {last} passed"


def _key_refused(ds, today: str) -> tuple[str, str] | None:
    """``(provider, dataset)`` when the newest check of any dataset of ``ds``'s keyed providers is a key refusal from
    ``today`` (New York): one refused call holds the whole provider for the day, instead of each of its datasets
    spending a call an hour on a dead key. A later check that works (a person's run) is the newest and clears it."""
    from . import DATASETS                    # late: the package imports this module
    for provider in KEY_PROVIDERS & set(getattr(ds, "providers", ())):
        rows = [ops.latest_check(n) for n, d in DATASETS.items() if provider in getattr(d, "providers", ())]
        newest = max((r for r in rows if r), key=lambda r: r["id"], default=None)
        if newest and base.key_refused(newest) and str(newest.get("checked_on"))[:10] >= today:
            return provider, newest["dataset"]
    return None


def _lacks_session(ds, check: dict) -> date | None:
    """The newest session, when ``wrds/prices`` does not hold its bars and has not run today, else None. The run of
    24 Dec 2026 held the 23rd and waited for "the next session", 28 December, for the bars of the 24th. Kept here for
    the reason :data:`CHECK_DATES` is: a change to the dataset's own module asks for a whole prices build."""
    today = calendar.today_ny()
    session = base.session_date_of(today)
    if ds.name != "wrds/prices" or session is None or str(check.get("checked_on"))[:10] >= today.isoformat():
        return None
    from . import secd                        # late: it reads the spine package, which imports this one
    held = secd.last_session(today)
    return session if held is not None and held < session else None


def is_due(ds, mode: str = "full") -> tuple[bool, str]:
    """``(due, why)`` for dataset ``ds``, from its ``dataset_schedule`` row and its newest ``dataset_check`` row;
    ``mode`` is its kind's automation (``ops.KIND_MODES``)."""
    if getattr(ds, "attended", False):
        return False, ATTENDED_WHY
    if mode == "off":                       # after attended: the Settings row reads "by hand only" first too
        return False, f"automation off for {ds.kind}"
    ended = SOURCE_ENDS.get(ds.name)
    if ended is not None and calendar.today_ny() > ended:
        return False, SOURCE_ENDED_WHY.format(day=ended.isoformat())
    if getattr(ds, "starts_by_hand", False) and not ops.ever_built(ds.name) \
            and not (mode in STAGE_DONE and any(_stage_done(c, mode)
                                                for c in ops.recent_checks(ds.name, STAGE_LOOKBACK))):
        # Under a partial mode a person's first staged run is its first run: the storage fetch builds nothing, so
        # waiting for a build would keep the source off the hourly fetch for good (avo, 24 Nov 2026). Any stage in
        # the recent rows, not only the newest: a later Fetch that met the day cap writes a ``skipped`` row of its
        # own, which hid the 5 Dec stage of ``alphavantage/earnings_transcripts`` and held it off the pass (#1323).
        return False, BY_HAND_WHY
    schedule = ops.schedule_get(ds.name) or {}
    if schedule.get("paused_at") is not None:
        return False, f"paused by {schedule.get('paused_by') or '?'}"
    today = calendar.today_ny().isoformat()
    hold = schedule.get("next_due")
    if hold and str(hold) > today:
        return False, f"held until {hold}"
    hour = EARLIEST_NY_HOUR.get(ds.name)
    if hour is not None and calendar._now().astimezone(calendar.NY).hour < hour:
        return False, f"waits for {hour:02d}:00 New York (the source publishes a session's bar in the morning)"
    check = ops.latest_check(ds.name)
    if ds.name in CHECK_DATES:
        return _dated(ds, check)
    refused = _key_refused(ds, today)
    if refused is not None:
        return False, KEY_REFUSED_WHY.format(provider=refused[0], dataset=refused[1])
    if check is None:
        return True, "never built"
    if "wrds" in getattr(ds, "providers", ()) and check["result"] == "failed" \
            and str(check.get("checked_on"))[:10] >= today:
        # One failure never becomes an hourly login, but it does not hold a daily dataset for
        # ever either (#1115: a transient serving-swap refusal on 17 Nov 2026 left ``wrds/prices`` writing no check
        # row at all on 18 and 19 Nov, so the served bars stopped at 16 Nov). One retry a New York day.
        return False, WRDS_FAILED_WHY
    if check["result"] == "failed" and DAY_CAPPED & set(getattr(ds, "providers", ())) \
            and str(check.get("checked_on"))[:10] >= today and not _day_raw_held(ds):
        return False, "failed today: again on the next New York day (the provider allows 25 calls a day)"
    if check["result"] in ("failed", "skipped") and not _stage_done(check, mode):
        return True, f"the last check {'failed' if check['result'] == 'failed' else 'was skipped'}"
    cadence = schedule.get("cadence") if schedule.get("cadence") in CADENCES else getattr(ds, "cadence", None)
    cadence = cadence if cadence in CADENCES else DEFAULT_CADENCE
    waits = _slot_waits(ds, check, cadence)
    if waits is not None:
        return waits
    if cadence == "daily":
        if mode in STAGE_DONE and not _stage_done(check, mode):
            # Under a partial mode the day is the fetch's: the nightly build of what was staged writes its own check
            # with the next day's due date, and read as the day's run it held the morning fetch until tomorrow,
            # every day (#1323: the 06:35 fundamentals build, then the 06:45 fetch skipped transcripts on 7 Dec).
            staged = next((c for c in ops.recent_checks(ds.name, STAGE_LOOKBACK) if _stage_done(c, mode)), None)
            if staged is None:
                return True, "daily: the newest check is a build and no fetch is staged since"
            check = staged
        nxt = check.get("next_check_due")
        as_of = ds.default_as_of().isoformat()
        if not nxt:
            # No next session (past the calendar's table, base.next_due): once per newer as-of, never every hour.
            ran = check.get("source_as_of")
            if not ran:
                return True, "the last check names no as-of"
            ran = str(ran)[:10]
            if as_of > ran:
                return True, f"no next session known; as-of {as_of} is newer"
            return False, f"no next session known; ran for {ran}"
        if as_of >= nxt:
            return True, f"next check {nxt} reached"
        lacks = _lacks_session(ds, check)
        return (True, f"the bars of {lacks} are not in yet") if lacks else (False, f"next check {nxt}")
    if cadence == "hourly":
        if mode in STAGE_DONE and not _stage_done(check, mode):
            # Under a partial mode the hour is the fetch's: a build of what it staged (the storage build at :05) is
            # no fetch, and counting from it made the :45 fetch skip every second hour (review of #1483)
            return True, "hourly: the newest check is a build, not a fetch"
        started = ops.run_started_at(check["run_id"]) if check.get("run_id") else None
        if started is None:
            return True, "hourly: the last check names no run"
        minutes = round(calendar._now().timestamp() - float(started)) // 60   # whole seconds first: float noise
        return minutes >= HOURLY_MIN, f"hourly: last run started {minutes} min ago"
    age = (calendar.today_ny() - date.fromisoformat(str(check["checked_on"])[:10])).days
    if age >= CYCLE_DAYS[cadence]:
        return True, f"{cadence}: last checked {age} days ago"
    return False, f"{cadence}: last checked {age} days ago"


#: The minute of the storage fetch timer (home-server ``life-rc-store-fetch.timer``, ``*:45`` Europe/Amsterdam).
#: Which of those ticks take a kind's sources is the kind's own row in ``ops.kind_fetch_hours``, set from Grafana
#: (avo, 24 Nov 2026: "fetch timer duckdb bazli olmali"); a kind with no row is fetched every hour at this minute.
#: There is no second, code-side table of hours: market's ``(7, 22)`` lived in a ``FETCH_HOURS`` constant here until
#: its row was seeded live on 25 Nov 2026, and a kind's hours now have one home. A fetch that failed tries once more
#: an hour after its slot, before that kind's build. A slot no pass started at is taken by the next one (``_missed_slot``).
FETCH_MINUTE = 45
#: The quarter hours a row may name (G1, avo 7 Dec 2026: "hourly, daily, weekly ... saatine ve dk sina"). The timer
#: ticks at each of them once home-server's ``life-rc-store-fetch.timer`` is ``*:00/15``; until then only :45 fires,
#: and a row at another minute is never taken (``next_fetch`` still says when it would be).
FETCH_MINUTES = (0, 15, 30, 45)
#: The tick a kind with no row is fetched at. With home-server's quarter-hour timer every tick took such a kind, four
#: fetches an hour (Brain's read of #1876 and home-server #784, 7 Dec 2026), so it keeps the old timer's :45. None
#: takes every tick: rcdata/tests/conftest.py sets that for the tests that do not pin the clock.
NO_ROW_MINUTE: int | None = FETCH_MINUTE
_FORM = re.compile(r"(?:hourly :(\d\d)|daily (\d\d):(\d\d)|weekly (Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d\d):(\d\d))",
                   re.ASCII)


@dataclass(frozen=True)
class FetchSlot:
    """When the storage fetch takes a kind: ``hours`` None is every hour, ``day`` None is every day. ``minute`` None
    is a kind with no row: every tick takes it, as every :45 did, and ``is_due`` decides."""
    minute: int | None = None
    hours: tuple[int, ...] | None = None
    day: int | None = None

    def takes(self, tick: datetime) -> bool:
        return ((self.minute is None or tick.minute == self.minute) and (self.hours is None or tick.hour in self.hours)
                and (self.day is None or tick.weekday() == self.day))

    def words(self) -> str:
        """The row's own text form, as Grafana shows and sets it."""
        if self.minute is None:
            return "every hour"
        if self.hours is None:
            return f"hourly :{self.minute:02d}"
        if len(self.hours) > 1:
            return ",".join(str(h) for h in self.hours)
        at = f"{self.hours[0]:02d}:{self.minute:02d}"
        return f"weekly {DAYS[self.day]} {at}" if self.day is not None else f"daily {at}"


def parse_hours(text) -> tuple[int, ...]:
    """``"7,22"`` (or a list of ints) as sorted Amsterdam hours; ValueError for anything else, including no hour or
    all 24 (that is "every hour", which is no row)."""
    items = text.split(",") if isinstance(text, str) else list(text or ())
    hours = []
    for item in items:
        if isinstance(item, bool) or not isinstance(item, (int, str)) or not str(item).strip().isdigit():
            raise ValueError(f"hour {item!r} is not a whole number 0-23")
        hours.append(int(str(item).strip()))
    if not hours or any(h > 23 for h in hours) or len(set(hours)) == 24:
        raise ValueError(f"hours {text!r}: one or more of 0-23, and not all 24 (every hour is no row)")
    return tuple(sorted(set(hours)))


def parse_slot(text) -> FetchSlot:
    """A row's text: the hours form (``"7,22"``, at :45) or one of three forms matched whole, ``hourly :MM``,
    ``daily HH:MM``, ``weekly Ddd HH:MM``, with MM one of ``FETCH_MINUTES``. ValueError for anything else."""
    if isinstance(text, str):
        m = _FORM.fullmatch(text)
        if m:
            g = m.groups()
            minute, hour = (int(g[0]), None) if g[0] else (int(g[2]), int(g[1])) if g[1] else (int(g[5]), int(g[4]))
            if minute not in FETCH_MINUTES or (hour is not None and hour > 23):
                raise ValueError(f"{text!r}: the minute is one of "
                                 + ", ".join(f":{x:02d}" for x in FETCH_MINUTES) + " and the hour 00-23")
            return FetchSlot(minute, None if hour is None else (hour,), DAYS.index(g[3]) if g[3] else None)
        if text[:1].isalpha():
            raise ValueError(f"{text!r}: one of hourly :MM, daily HH:MM, weekly Ddd HH:MM, or hours like 7,22")
    return FetchSlot(FETCH_MINUTE, parse_hours(text))


def fetch_slot(kind: str) -> tuple[FetchSlot, str]:
    """``(slot, source)``: the kind's row, else every hour at ``NO_ROW_MINUTE``. A row that does not parse raises: a fetch must never
    fall back to every hour because its row was unreadable."""
    row = ops.fetch_hours_get(kind)
    if row is not None:
        return parse_slot(row["hours"]), "kind_fetch_hours"
    return FetchSlot(NO_ROW_MINUTE), "every hour"


def fetch_hours(kind: str) -> tuple[tuple[int, ...] | None, str]:
    """``(hours, source)``: the hours of the kind's row (None: every hour), else ``(None, "every hour")``."""
    slot, source = fetch_slot(kind)
    return slot.hours, source


def _tick(at: datetime) -> datetime:
    """The quarter hour ``at`` falls in, on the Amsterdam clock."""
    at = at.astimezone(AMS)
    return at.replace(minute=at.minute - at.minute % 15, second=0, microsecond=0)


def next_fetch(kind: str, now: datetime | None = None) -> datetime:
    """The next storage fetch tick at or after ``now`` that takes ``kind``, by ``fetch_slot``.
    shortcut: the one retry the hour after a failed fetch is a dataset's, not shown here; add it if the board needs it."""
    slot, _ = fetch_slot(kind)
    # shortcut: a kind with no row shows the next :45, the old timer's only tick; show the timer's own next tick
    # once home-server's fetch timer ticks every quarter hour
    slot = FetchSlot(FETCH_MINUTE) if slot.minute is None else slot
    at = (now or calendar._now()).astimezone(AMS)
    p = _tick(at)
    p = p if p >= at else p + timedelta(minutes=15)
    for _ in range(8 * 24 * 4):                  # a weekly slot is at most 7 days away
        if slot.takes(p):
            return p
        p = (p + timedelta(minutes=15)).astimezone(AMS)
    raise ValueError(f"{kind}: no fetch tick within 8 days")


#: The storage fetch's name in ``core/automations``, under which its passes stand in ``ops.job_runs2``.
FETCH_JOB = "RC-Store-Fetch"


def _missed_slot(slot: FetchSlot, tick: datetime, skip: str | None = None) -> datetime | None:
    """The newest tick of ``slot`` before ``tick`` that no pass started at, or None: it lies after the last pass
    (``skip`` is the asking pass's own run). A pass that ran 90 minutes held the timer over 07:45 on 28 Dec 2026, and
    the market file's sources waited for 22:45 (#3182); a pass the memory gate stopped, or a server that was off,
    leaves the same hole. No pass on record is no hole."""
    last = ops.last_job_run(FETCH_JOB, skip=skip)
    if last is None:
        return None
    since = _tick(datetime.fromtimestamp(float(last["started_at"]), AMS))
    for _ in range(8 * 24 * 4):                  # a weekly slot is at most 7 days away
        tick = (tick - timedelta(minutes=15)).astimezone(AMS)
        if tick <= since:
            return None
        if slot.takes(tick):
            return tick
    return None


def missed_slots(datasets: dict | None = None) -> list[dict]:
    """``{kind, slot}`` of every serving kind whose fetch slot has passed and that no pass has taken yet, for Home
    (#3182). A kind with no source on a timer, or held by a switch, misses nothing."""
    if datasets is None:
        from . import DATASETS as datasets
    tick, out = _tick(calendar._now()), []
    for kind in sorted({ds.kind for ds in datasets.values()}):
        slot, _ = fetch_slot(kind)
        at = None if slot.minute is None else _missed_slot(slot, tick)
        if at is not None and any(ops.dataset_mode(n, kind) != "off" and base.held_by_switch(n) is None
                                  for n, ds in datasets.items() if ds.kind == kind):
            out.append({"kind": kind, "slot": at.isoformat()})
    return out


def _fetch_hour(ds) -> str | None:
    """Why the storage fetch leaves ``ds`` for a later tick, or None."""
    slot, source = fetch_slot(ds.kind)
    tick = _tick(calendar._now())
    if slot.minute is None or slot.takes(tick) or _missed_slot(slot, tick, ops.chain_id()):
        return None
    check = ops.latest_check(ds.name)
    if slot.takes(_tick(tick - timedelta(hours=1))) and check is not None and check["result"] == "failed":
        return None                           # the one retry of a failed fetch, an hour after its slot
    if slot.hours is not None and slot.day is None:
        return f"{ds.kind} is fetched at " + " and ".join(f"{h:02d}:{slot.minute:02d}" for h in slot.hours) + f" ({source})"
    return f"{ds.kind} is fetched {slot.words()} ({source})"


def _hour_gate_words(ds, stage: str | None) -> str:
    """What let ``ds`` through the fetch's gate, for its due line ("" when no row applies): the source is named, so
    a live 07:45 tick shows whether the row or the code's table let market in (review of the per-DuckDB fetch plan)."""
    if stage != "fetch":
        return ""
    slot, source = fetch_slot(ds.kind)
    tick = _tick(calendar._now())
    missed = None if slot.minute is None or slot.takes(tick) else _missed_slot(slot, tick, ops.chain_id())
    if missed is not None:
        return f"; its {missed:%H:%M} slot had no pass, taken now"
    if source != "kind_fetch_hours":
        return ""
    if slot.hours is not None and slot.day is None and slot.minute == FETCH_MINUTE:
        return f"; hour gate {source} " + ",".join(f"{h:02d}" for h in slot.hours)
    return f"; gate {source} {slot.words()}"


def rules_moved(ds) -> bool:
    """Whether the live file was built by other rules than ``ds`` has now, for a dataset that names rules from outside
    its files (``rules_state()``, the predecessor pairs of ``sec/companyfacts`` and ``sec/forms``).

    The build restates such a dataset by itself (``dirty.plan``), but the build pass started one only for a staged
    Parquet, and a new pair stages none: on 27 Dec 2026 the ``sec_forms`` build ended after 4 s with "no staged Parquet
    waiting for a build" and SYY's annual-report text stayed under its old CIK. The fingerprint also holds the
    dataset's code, so a change to that asks for its build too. A dataset without the hook waits for its next stage,
    as before: its rules move only with a deploy, and a whole restatement of every kind after each is what #814 ended.
    A live file without fingerprints is trusted, as ``dirty.plan`` trusts it.
    """
    if getattr(ds, "rules_state", None) is None:
        return False
    from . import dirty                       # late, as the registry: only the build pass needs it
    held = dirty.live_rules(ds.kind)
    return held is not None and held.get(ds.name) != dirty.dataset_fingerprint(ds)


def _rules_due(ds) -> bool:
    """:func:`rules_moved`, for a dataset a pass may start: not one a person starts, pauses or holds."""
    schedule = ops.schedule_get(ds.name) or {}
    hold = schedule.get("next_due")
    if getattr(ds, "attended", False) or schedule.get("paused_at") is not None \
            or (hold and str(hold) > calendar.today_ny().isoformat()):
        return False
    if getattr(ds, "starts_by_hand", False) and not ops.ever_built(ds.name):
        return False
    return rules_moved(ds)


def _pass_mode(ds, mode: str, stage: str | None) -> tuple[str, str | None]:
    """``(mode, why not)`` for the split passes (avo, 24 Nov 2026: a storage fetch timer always on, a storage build
    timer he switches). ``fetch``: a ``full`` source is queued as ``parquet``, so the pass never builds DuckDB.
    ``build``: only a ``full`` source whose newest check is a Parquet stage is queued, and as ``full``: the build of
    what the fetch timer staged, at no provider call (the raw file is the resume marker). ``enqueue_due`` adds the one
    build that waits for no stage (:func:`rules_moved`).

    The gap ceiling (#1532) reaches only the build pass: it takes an overdue stage whatever the mode says. The fetch
    pass never waits for a build (avo, 28 Nov 2026: "fetch her zaman devam etmeli build acik olmasa bile"); it
    stages on, and ``stage_overdue`` ages the waiting data from its first stage, so the ceiling still fires.
    """
    if stage == "fetch":
        return ("parquet" if mode == "full" else mode), _fetch_hour(ds)
    if stage == "build":
        check = ops.latest_check(ds.name)
        if stage_overdue(check) is not None:
            # The gap ceiling (#1532): a stage this old is built whatever the source's automation says, because
            # under a partial mode nothing else ever would.
            return "full", None
        if base.long_read(ds) and _staged(check):
            return "full", None       # option A: the short build of what a long model read staged
        if mode != "full":
            return mode, f"automation {mode}: the build pass builds only full sources"
        if not (check and _stage_done(check, "parquet")):
            return mode, "no staged Parquet waiting for a build"
        return mode, None
    if base.long_read(ds) and mode == "full":
        # Option A (#1532): a whole pass stages a long model read and never builds it in the same turn; the build
        # of what it staged is the next turn's ``build_only`` request (``enqueue_due``).
        return "parquet", None
    return mode, None


def enqueue_due(datasets: dict | None = None, stage: str | None = None,
                kinds: tuple[str, ...] = ()) -> list[tuple[str, str, int | None, bool]]:
    """Queue every due dataset once; ``(name, why, request id or None, error)`` per dataset, in registry order.

    No id: not due, already queued or running, or an error (``why`` says which). ``error`` is True when the due check
    raised or ``ops.sqlite`` stayed locked past its busy timeout; one dataset's error does not stop the others.
    ``stage`` is the split pass (``run --fetch-only`` / ``--build-only``, ``_pass_mode``); None is the old whole pass.
    ``kinds``, when given, leaves every other kind's dataset out (``run --build-only --kind market``). The hourly
    build pass (``stage`` build, no ``kinds``) leaves out the night chain's ``CHAINED_KINDS``.
    """
    if datasets is None:
        from . import DATASETS as datasets
    out = []
    for name in datasets:                     # registry order: sources before the kind's derived datasets (PR A)
        if kinds and datasets[name].kind not in kinds:
            continue
        if stage == "build" and not kinds and datasets[name].kind in CHAINED_KINDS:
            out.append((name, f"not due (the {datasets[name].kind} build has its own timer)", None, False))
            continue
        try:
            # avo, 10 Nov 2026 ("burada yaptigim her ayarin uygulanabilir oldugundan emin ol"): a dataset the fetch
            # switch or its file's switch holds is not queued at all, so a held file leaves no hourly skipped rows
            held = base.held_by_switch(name)
            if held is not None:
                out.append((name, f"not due (held: {ops.switch_words(*held)})", None, False))
                continue
            mode = ops.dataset_mode(name, datasets[name].kind)   # #527: a source's own mode wins over its kind's
            # Two reasons a pass builds what is waiting instead of fetching (#1532, avo 25 Nov 2026): the gap
            # ceiling (staged more than STAGE_GAP_MAX_H hours ago), and a long model read's own stage, which this
            # pass staged rather than build in one turn. A ``--no-duckdb`` run leaves the serving file as it was,
            # so only a build ends the gap. ``off`` is left alone: that switch is avo's word that this source is
            # built by hand, and the file switch above holds the same way.
            check = None if mode == "off" or stage == "fetch" else ops.latest_check(name)
            overdue = stage_overdue(check) if check else None
            long_waiting = check is not None and base.long_read(datasets[name]) and _staged(check)
            if overdue is not None or long_waiting:
                mode, not_now = "full", None
                due = True
                why = (STAGE_OVERDUE_WHY.format(h=STAGE_GAP_MAX_H, age=overdue) if overdue is not None
                       else "a long model read's stage waits for its short build")
            else:
                mode, not_now = _pass_mode(datasets[name], mode, stage)
                due, why = (False, not_now) if not_now else is_due(datasets[name], mode)
                why += _hour_gate_words(datasets[name], stage) if due else ""
                if not due and stage == "build" and mode == "full" and _rules_due(datasets[name]):
                    due, why = True, RULES_WHY
        except Exception as e:  # noqa: BLE001 - a calendar past its table for one dataset must not stop the rest
            out.append((name, f"due check failed: {type(e).__name__}: {e}"[:300], None, True))
            continue
        if not due:
            out.append((name, f"not due ({why})", None, False))
            continue
        try:
            params = ({"build_only": True} if stage == "build" or overdue is not None or long_waiting
                      else base.STAGE_PARAMS[mode] or None)
            rid = ops.enqueue_once(name, params, by=REQUESTED_BY)
        except ops.BUSY_ERRORS as e:
            # ops.sqlite held past busy_timeout, or Redis not answering (as in _run_queue): this dataset waits for
            # the next pass.
            out.append((name, f"due ({why}), not queued: ops store busy: {e}"[:300], None, True))
            continue
        out.append((name, f"due ({why}), " + (f"queued as request {rid}" if rid else "already queued or running"),
                    rid, False))
    return out
