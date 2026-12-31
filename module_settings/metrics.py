"""``GET /metrics``: the Data/Health numbers in Prometheus text format, for Grafana on homesrv (#527 plan B1).

The RC page stays the library (what data exists, settings, complex presses); the live view of health and fetch
moves to Grafana (avo, 6 Nov 2026: "health ve fetch takibi, datanin sagligi grafana da olur"). Prometheus scrapes
this every 60 s, so it reads only what is cheap:

- the ops store (``rcdata/ops.py``: checks, schedules, queue, runs, switches, provider calls), no other serving
  DuckDB files: no ``newdata.collect``, no ``_serving_facts``, no store session (``app/dashboard.py`` skips it for
  this route);
- the live spine file for one count (Tier A rows of type ``unknown``), opened read-only once per spine build and
  served from that reading until the file is swapped (``_SpineCount``);
- the live market file for the newest story of each news window, read the same way (``_NewsWindow``, #2600);
- the backup manifests (small JSON), the IBKR login check's own record (no socket), ``/proc`` for running jobs;
- the builder timer (``systemctl show``, up to 10 s), which is read in the background at most once a minute and
  served from the last reading, so a scrape never waits on systemd.

Every reader that fails leaves its family empty and counts one ``rc_metrics_read_errors_total{part}``; the page
never fails a scrape. Thresholds are exported from ``control.py`` (``rc_threshold``) so a Grafana rule reads the
same number the page does instead of a retyped copy.

Metric names are a contract with the Grafana boards (home-server ``grafana/make_dashboards.py``); renaming one is a
change on both sides.
"""
from __future__ import annotations

import re
from urllib.parse import quote

import threading
import time
from datetime import datetime, timezone
from typing import Callable

from revenuechaser.core.prometheus import label_value
from revenuechaser.module_settings import control

#: The result of a dataset's newest check, higher is worse (as homeops/metrics.py does for its jobs).
RESULT_CODE = {"changed": 0, "unchanged": 0, "skipped": 1, "failed": 2}
#: ``control.running_jobs``'s "who" words as a closed set, so a label can never carry free text.
WHO = ("systemd", "claude", "unknown", "lost")
STATES = ("fresh", "unchanged", "late", "stale", "never")
#: The IBKR gateway's login states (core/ibkr_login.py), as label values; anything else reads ``unknown``.
IBKR_STATES = ("up", "silent", "down", "unknown", "not_set")
#: An IBKR news feed's states (module_news/tape_state.py), as label values; anything else reads ``unknown``.
NEWS_STATES = ("refused", "live", "subscribed", "waiting", "unknown")
# a feed id is an env value: only a plain one becomes a label (IBKR's provider codes carry a hyphen or a dot: DJ-N)
_FEED_NAME = re.compile(r"[A-Za-z0-9_.-]{1,16}")
#: A need's name as a label value: the read log is a file, so other text is left out rather than exported.
_NEED_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
#: The parts ``collect`` reads one by one; each starts its error counter at 0 so a first failure is an increase.
PARTS = ("queue", "providers", "needs", "datasets", "builder", "timer", "backups", "switches", "ibkr", "news",
         "news_lanes", "news_window", "spine", "revisions")
TIMER_EVERY_S = 60.0

HELP = {
    "rc_queue_requests": ("gauge", "Build requests in the queue now, by status (queued, running)."),
    "rc_run_elapsed_seconds": ("gauge", "Seconds a running build request has run, by request id, dataset and who "
                               "started it."),
    "rc_run_limit_seconds": ("gauge", "The time limit of a running build request's unit, when it has one."),
    "rc_provider_calls_today": ("gauge", "Calls to a provider on the current New York day."),
    "rc_provider_day_cap": ("gauge", "Our own day cap for a provider (absent: no cap)."),
    "rc_provider_failures_today": ("gauge", "Failed calls to a provider on the current New York day."),
    "rc_provider_rate_limited_today": ("gauge", "HTTP 429 answers from a provider on the current New York day."),
    "rc_need_reads_today": ("gauge", "Requests answered for a need on the current New York day, every process "
                                     "together."),
    "rc_dataset_state": ("gauge", "1 for the dataset's current state (fresh, unchanged, late, stale, never)."),
    "rc_dataset_last_check_result": ("gauge", "The newest check's result: -1 never ran, 0 changed or unchanged, "
                                     "1 skipped, 2 failed (higher is worse)."),
    "rc_dataset_checked_timestamp_seconds": ("gauge", "When the dataset's newest check ran (its New York day, "
                                             "00:00 UTC), epoch seconds."),
    "rc_dataset_paused": ("gauge", "1 when the dataset's schedule is paused."),
    "rc_dataset_mode": ("gauge", "1 for the mode the hourly pass runs the dataset in (off, raw, parquet, full)."),
    "rc_dataset_open_issues": ("gauge", "Open build issues of the dataset."),
    "rc_dataset_coverage": ("gauge", "The share the dataset's newest check that built reported (spine/security: Tier "
                            "A with a CUSIP); absent when it reported none."),
    "rc_spine_tier_a_unknown_type": ("gauge", "Tier A rows of security type unknown in the live spine (absent: no "
                                     "spine file yet)."),
    "rc_price_revisions_30d": ("gauge", "Bars of the live prices file a later run replaced in the last 30 days, per "
                               "source (price_revision); absent: no prices file yet."),
    "rc_price_revisions_close_moved_30d": ("gauge", "Of those, the bars whose close moved more than 1 % against the "
                                           "served bar of the same id and day: a restated price (#1423)."),
    "rc_builder_last_run_timestamp_seconds": ("gauge", "When the builder last started a run, epoch seconds."),
    "rc_builder_timer_on": ("gauge", "1 when the hourly builder timer is on, 0 when off (absent: not known)."),
    "rc_backup_newest_timestamp_seconds": ("gauge", "The newest backup of a kind, epoch seconds."),
    "rc_switch_on": ("gauge", "1 when a switch (fetch, backup, file-<kind>) is on."),
    "rc_ibkr_state": ("gauge", "1 for the IBKR gateway's current login state (up, silent, down, unknown, "
                      "not_set)."),
    "rc_news_feed_state": ("gauge", "1 for an IBKR news feed's current state (refused, live, subscribed, waiting, "
                           "unknown), by feed, from the news listener's own record."),
    "rc_news_tape_written_timestamp_seconds": ("gauge", "When the news listener last wrote its record, epoch "
                                               "seconds (absent: no record yet)."),
    "rc_news_lane_fresh_timestamp_seconds": ("gauge", "When the newest headline of a News lane (market, stocks, x) "
                                             "was fetched, epoch seconds (absent: the lane has no row). One reading "
                                             "a lane, because the whole table's freshness cannot see a dead lane."),
    "rc_news_lane_ok_timestamp_seconds": ("gauge", "When a News lane last came back with nothing refused, epoch "
                                          "seconds, by lane (absent: it never has). The signal to alert on: it "
                                          "moves on a clean pass that brought no headline, which freshness does "
                                          "not. The market lane's is the listener's own last write."),
    "rc_news_lane_late_after_seconds": ("gauge", "How long a News lane may go without a clean fetch before it is "
                                        "late, by lane, from the lane's own cadence. The alert rule reads this "
                                        "instead of a limit of its own."),
    "rc_news_window_newest_timestamp_seconds": ("gauge", "The newest story of a served news window (market_news, "
                                                "company_news) in the live market file, epoch seconds, by table; 0 "
                                                "when the window is empty (absent: no market file or no table)."),
    "rc_threshold": ("gauge", "The thresholds the Data/Health page alarms at, from module_settings/control.py."),
    "rc_metrics_read_errors_total": ("counter", "Readers that failed since the dashboard started, by part."),
    "rc_metrics_build_seconds": ("gauge", "How long building this answer took."),
}

_errors: dict[str, int] = {p: 0 for p in PARTS}
_errors_lock = threading.Lock()


def _failed(part: str) -> None:
    with _errors_lock:
        _errors[part] = _errors.get(part, 0) + 1


class _Timer:
    """The builder timer, read in a background thread at most once per ``TIMER_EVERY_S``."""

    def __init__(self, reader: Callable[[], dict] | None = None, clock: Callable[[], float] = time.monotonic):
        self._reader = reader
        self._clock = clock
        self._value: dict | None = None
        self._read_at: float | None = None
        self._busy = False
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        try:
            value = control._timer(self._reader)
        except Exception:  # noqa: BLE001 - _timer already turns a failure into Nones; this is belt and braces
            value = dict(control.NO_TIMER)
        with self._lock:
            self._value, self._busy = value, False

    def get(self, wait: bool = False) -> dict | None:
        """The last reading (None before the first one finishes). Starts a refresh when the last is old."""
        with self._lock:
            due = not self._busy and (self._read_at is None or self._clock() - self._read_at >= TIMER_EVERY_S)
            if due:
                self._busy, self._read_at = True, self._clock()
        if due:
            worker = threading.Thread(target=self._refresh, name="rc-metrics-timer", daemon=True)
            worker.start()
            if wait:
                worker.join()
        with self._lock:
            return self._value


TIMER = _Timer()
#: The storage fetch timer (``RC-Store-Fetch``, ``*:45``): a dataset's next run is its, not the builder's (home-server
#: #649: the Jobs column read the old builder's :05)
FETCH_TIMER = _Timer(lambda: control.read_timer(entry=control.FETCH_ENTRY))


class _SpineCount:
    """The live spine's Tier A rows of type ``unknown``, read once per spine file: the count changes only when the
    builder swaps a new build in, which changes the file's mark (``serving._file_mark``), so a scrape a minute does
    not open the file a minute."""

    def __init__(self):
        self._mark, self._value = None, None

    def get(self) -> int | None:
        from revenuechaser.rcdata import serving
        mark = serving._file_mark(serving.live_path("spine"))
        if mark is None:
            return None                                     # no spine yet: no line, and no error
        if mark != self._mark:
            try:
                got = serving.read_live("spine", lambda con: con.execute(
                    "SELECT count(*) FROM security WHERE tier = 'A' AND security_type = 'unknown'").fetchone()[0])
            except serving.ServingFileMissing:
                return None
            self._mark, self._value = mark, int(got)
        return self._value


SPINE_COUNT = _SpineCount()

#: A revision whose close moved more than this share against the served bar is a restated price, the one number the
#: Data/Health board shows red (avo 2 Dec 2026, #1423: "kaynak başına tek satır").
REVISION_CLOSE_MOVE = 0.01
REVISION_DAYS = 30


class _PriceRevisions:
    """``{source: (revised, close_moved)}`` of the live prices file's ``price_revision`` rows revised in the last
    ``REVISION_DAYS`` days, read once per prices file and day: the rows change only when a build is swapped in, and the
    window moves once a day, so a scrape a minute does not open the file a minute."""

    def __init__(self):
        self._key, self._value = None, None

    def get(self, now: datetime) -> dict[str, tuple[int, int]] | None:
        from revenuechaser.rcdata import serving
        mark = serving._file_mark(serving.live_path("prices"))
        if mark is None:
            return None                                     # no prices file yet: no line, and no error
        key = (mark, now.date())
        if key != self._key:
            since = now.timestamp() - REVISION_DAYS * 86400
            try:
                got = serving.read_live("prices", lambda con: con.execute(
                    "SELECT r.source, count(*), count(*) FILTER (WHERE abs(b.close - r.close) > ? * abs(r.close)) "
                    "FROM price_revision r LEFT JOIN price_bar_daily b USING (security_id, session_date) "
                    "WHERE r.revised_at >= ? GROUP BY 1 ORDER BY 1", [REVISION_CLOSE_MOVE, since]).fetchall())
            except serving.ServingFileMissing:
                return None
            self._key, self._value = key, {str(s): (int(n), int(m)) for s, n, m in got}
        return self._value


PRICE_REVISIONS = _PriceRevisions()


class _NewsWindow:
    """``{table: newest published_at}`` of the live market file's news windows (#2600), read once per market file:
    the rows change only when a build is swapped in. An empty window reads 0, so the alert on its age fires."""

    def __init__(self):
        self._mark, self._value = None, None

    def get(self) -> dict[str, float] | None:
        from revenuechaser.rcdata import serving
        mark = serving._file_mark(serving.live_path("market"))
        if mark is None:
            return None                                     # no market file yet: no line, and no error
        if mark != self._mark:
            def newest(con) -> dict[str, float]:
                have = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
                return {t: float(con.execute(f'SELECT coalesce(max(published_at), 0) FROM "{t}"').fetchone()[0])
                        for t in serving.EMPTIES_BY_CHOICE if t in have}
            try:
                got = serving.read_live("market", newest)
            except serving.ServingFileMissing:
                return None
            self._mark, self._value = mark, got
        return self._value


NEWS_WINDOW = _NewsWindow()


def _who(words: str) -> str:
    if words.startswith("systemd"):
        return "systemd"
    if words == "Claude session":
        return "claude"
    if words.startswith("process gone"):
        return "lost"
    return "unknown"


def _day_epoch(value) -> float | None:
    day = control._day(value)
    return None if day is None else datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()


def _iso_epoch(value) -> float | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def _news_lanes(now: datetime) -> dict:
    """``{"fresh": the newest fetch a lane, "ok": when each lane last came back clean, "late_after": how long each
    may go without that}``, all three lanes of the News page.

    The ``market`` lane fetches nothing itself: its source is the listener, so its "ok" is when the listener last
    wrote its record and its limit the staleness the listener itself declares (``tape_state.STALE_MINUTES``).
    That way one Grafana rule covers every lane and holds no limit of its own.

    A function-level import, as ``_news_tape`` has it: no module-level dependency on a board package. It reads
    ``boards/news.duckdb`` (7 MB, the board's own file), never the serving store, so the scrape still takes no
    serving lock (``app/dashboard._NO_STORE_SESSION``)."""
    from revenuechaser.module_news import headlines, tape, tape_state
    ok, late = headlines.lane_ok(), headlines.lane_late_after()
    rec = tape_state.collect(names=tape.feeds(), now=now) or {}
    ok["market"] = _iso_epoch(rec.get("written_at"))
    late["market"] = float(tape_state.STALE_MINUTES * 60)
    return {"fresh": headlines.lane_freshness(), "ok": ok, "late_after": late}


def _news_tape(now: datetime) -> dict:
    """The IBKR news feeds as the listener's record has them. A function-level import, so Settings gains no
    module-level dependency on a board package."""
    from revenuechaser.module_news import tape, tape_state
    return tape_state.collect(names=tape.feeds(), now=now)


def collect(now: datetime | None = None, *, datasets: dict | None = None, timer: dict | None = None,
            ibkr: Callable[[], dict | None] | None = None, cgroup=None, alive=None,
            news: Callable[[], dict | None] | None = None,
            lanes: Callable[[], dict | None] | None = None,
            spine: Callable[[], int | None] | None = None,
            revisions: Callable[[], dict | None] | None = None,
            window: Callable[[], dict | None] | None = None) -> dict[str, list]:
    """``{family: [(labels, value), ...]}``. Each part is read on its own; a part that fails is left empty and
    counted, and a dataset that fails is left out of the dataset families and counted under ``datasets``.
    ``timer`` is the builder timer's reading (default: ``TIMER.get()``)."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import ops
    now = now or datetime.now(timezone.utc)
    out: dict[str, list] = {name: [] for name in HELP}

    def part(name: str, fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 - one unreadable part never fails the scrape
            _failed(name)

    def queue() -> None:
        q = ops.read_queue(finished=0)
        active = q.get("active") or []
        for status in ("queued", "running"):
            out["rc_queue_requests"].append(({"status": status}, sum(1 for r in active if r.get("status") == status)))
        from revenuechaser.core import procs
        for r in control.running_jobs(active, control._read_runs_now(), cgroup or control._read_cgroup,
                                      alive or procs.pid_alive, now):
            # The request id keeps two runs of one dataset two series (a duplicate sample would be dropped).
            ident = {"id": str(r.get("id")), "dataset": r["dataset"]}
            if r["elapsed_s"] is not None:
                out["rc_run_elapsed_seconds"].append(({**ident, "who": _who(r["who"])}, round(r["elapsed_s"], 1)))
            if r["limit_s"]:
                out["rc_run_limit_seconds"].append((ident, r["limit_s"]))

    def providers() -> None:
        for p in newdata._spend(now)["providers"]:
            name = {"provider": str(p["provider"])}
            out["rc_provider_calls_today"].append((name, p["today"]))
            out["rc_provider_failures_today"].append((name, p["failures_today"]))
            out["rc_provider_rate_limited_today"].append((name, p["http_429_today"]))
            if p.get("cap"):
                out["rc_provider_day_cap"].append((name, p["cap"]))

    def needs() -> None:
        # #715: the Logs tab's daily counters. The read log holds a day, a process and a need; no single request.
        day, total = ops._today(), {}
        for r in ops.need_reads(day):
            if r["day"] == day and _NEED_NAME.fullmatch(str(r["need"])):
                total[r["need"]] = total.get(r["need"], 0) + r["reads"]
        for need in sorted(total):
            out["rc_need_reads_today"].append(({"need": need}, total[need]))

    def dataset_states() -> None:
        for name, ds in (datasets if datasets is not None else newdata._datasets()).items():
            # A dataset that cannot be read is counted and left out whole; the ones after it still report.
            rows: dict[str, list] = {}
            try:
                one_dataset(name, ds, rows)
            except Exception:  # noqa: BLE001 - one dataset never drops the rest
                _failed("datasets")
                continue
            for family, got in rows.items():
                out[family].extend(got)

    def one_dataset(name, ds, out) -> None:
        """One dataset's rows into ``out`` (its own dict, merged only when the whole dataset read)."""
        for family in ("rc_dataset_state", "rc_dataset_last_check_result", "rc_dataset_checked_timestamp_seconds",
                       "rc_dataset_paused", "rc_dataset_mode", "rc_dataset_open_issues", "rc_dataset_coverage"):
            out[family] = []
        label = {"dataset": name, "kind": str(getattr(ds, "kind", "") or "")}
        recent = ops.recent_checks(name, limit=1)
        last = recent[0] if recent else None
        schedule = ops.read_schedule(name)
        state, _, base = newdata.status_of(name, last, ops.latest_unskipped_check(name),
                                           newdata._cadence(name, schedule), now)
        for s in STATES:
            out["rc_dataset_state"].append(({**label, "state": s}, 1 if s == state else 0))
        if last is not None:
            out["rc_dataset_last_check_result"].append((label, RESULT_CODE.get(last["result"], 2)))
            when = _day_epoch(last.get("checked_on"))
            if when is not None:
                out["rc_dataset_checked_timestamp_seconds"].append((label, when))
        else:   # avo, 15 Nov 2026: every dataset shows in Grafana, one that never ran too
            out["rc_dataset_last_check_result"].append((label, -1))
        paused = bool(schedule and schedule.get("paused_at") is not None)
        out["rc_dataset_paused"].append((label, 1 if paused else 0))
        mode = ops.dataset_mode(name, label["kind"])
        for m in ops.KIND_MODES:
            out["rc_dataset_mode"].append(({**label, "mode": m}, 1 if m == mode else 0))
        out["rc_dataset_open_issues"].append((label, ops.open_issues(name, limit=0)[0]))
        built = ops.latest_good_check(name)             # a later skipped run reports no share and must not blank it
        if built is not None and built.get("coverage") is not None:
            out["rc_dataset_coverage"].append((label, float(built["coverage"])))

    def builder() -> None:
        run = ops.last_builder_run()
        if run and run.get("started_at") is not None:
            out["rc_builder_last_run_timestamp_seconds"].append(({}, float(run["started_at"])))

    def timer_part() -> None:
        state = (timer if timer is not None else TIMER.get() or {}).get("state")
        if state in ("on", "off"):
            out["rc_builder_timer_on"].append(({}, 1 if state == "on" else 0))

    def backups() -> None:
        from revenuechaser.core import rawstore
        from revenuechaser.rcdata import backup
        # a name that two steps share (fundamentals: a builder DuckDB file and a board file) is told apart by its
        # step, a label of its own, so the board can list the served files and the board files apart and in order.
        # Copies of the old store files (#860) still in the backup folder are not shown (avo, 12 Nov 2026).
        for k in newdata._backups(now)["kinds"]:
            if k["step"] == backup.STEP_BOARDS and k["kind"] not in rawstore.BOARD_DBS:
                continue
            when = _iso_epoch(k.get("newest"))
            if when is not None:
                out["rc_backup_newest_timestamp_seconds"].append(({"kind": k["kind"], "step": k["step"]}, when))

    def switches() -> None:
        rows = control._read_switches()
        for name, view in control.switches_view(rows, now).items():
            if view["on"] is not None:
                out["rc_switch_on"].append(({"name": name}, 1 if view["on"] else 0))
        # timer plan (avo 16 Nov 2026, Q11): the eight file switches too, so RC Health draws every switch; no row
        # is on, as board_head reads them
        for name in ops.FILE_SWITCHES:
            out["rc_switch_on"].append(({"name": name}, 1 if (rows.get(name) or {}).get("off_at") is None else 0))

    def gateway() -> None:
        if ibkr is not None:
            got = ibkr()
        else:
            from revenuechaser.core import ibkr_login
            got = ibkr_login.collect(now=now)
        state = str((got or {}).get("state") or "unknown").replace(" ", "_").replace("-", "_")
        if state not in IBKR_STATES:          # the record is a file: any other text is "unknown", never a label
            state = "unknown"
        for s in IBKR_STATES:
            out["rc_ibkr_state"].append(({"state": s}, 1 if s == state else 0))

    def news_feeds() -> None:
        # #727: the listener's record (module_news/tape_state.py), read as the Settings page read it: no socket
        got = (news() if news is not None else _news_tape(now)) or {}
        if got.get("unreadable"):             # a file that is there and cannot be read is a failed read, not "no record"
            raise ValueError("the news listener's record cannot be read")
        for f in got.get("feeds") or []:
            name = str(f.get("feed") or "")
            if not _FEED_NAME.fullmatch(name):
                continue
            # a record the listener stopped writing (tape_state.STALE_MINUTES) is what it last knew, not the present:
            # a feed must not stay "live" for as long as the listener is dead
            state = f.get("state") if f.get("state") in NEWS_STATES and not got.get("stale") else "unknown"
            for s in NEWS_STATES:
                out["rc_news_feed_state"].append(({"feed": name, "state": s}, 1 if s == state else 0))
        written = _iso_epoch(got.get("written_at"))
        if written is not None:
            out["rc_news_tape_written_timestamp_seconds"].append(({}, written))

    def news_lanes() -> None:
        # Review F2 (18 Nov 2026): the dataset's one freshness stays "fresh" on the hourly X load while the
        # per-ticker IBKR fetch is dead, so each lane is read on its own. Its own part: a store read that fails
        # must not take the listener's feed states with it.
        got = (lanes() if lanes is not None else _news_lanes(now)) or {}
        for family, key in (("rc_news_lane_fresh_timestamp_seconds", "fresh"),
                            ("rc_news_lane_ok_timestamp_seconds", "ok"),
                            ("rc_news_lane_late_after_seconds", "late_after")):
            for name, at in sorted((got.get(key) or {}).items()):   # a fixed order, whoever filled the dict
                if at is not None:
                    out[family].append(({"lane": str(name)}, float(at)))

    def news_window() -> None:
        got = window() if window is not None else NEWS_WINDOW.get()
        for table, at in sorted((got or {}).items()):
            out["rc_news_window_newest_timestamp_seconds"].append(({"table": table}, float(at)))

    def spine_count() -> None:
        got = spine() if spine is not None else SPINE_COUNT.get()
        if got is not None:
            out["rc_spine_tier_a_unknown_type"].append(({}, int(got)))

    def price_revisions() -> None:
        got = revisions() if revisions is not None else PRICE_REVISIONS.get(now)
        for source, (revised, moved) in sorted((got or {}).items()):
            out["rc_price_revisions_30d"].append(({"source": source}, int(revised)))
            out["rc_price_revisions_close_moved_30d"].append(({"source": source}, int(moved)))

    parts = {"queue": queue, "providers": providers, "needs": needs, "datasets": dataset_states, "builder": builder,
             "timer": timer_part, "backups": backups, "switches": switches, "ibkr": gateway, "news": news_feeds,
             "news_lanes": news_lanes, "news_window": news_window, "spine": spine_count, "revisions": price_revisions}
    for name in PARTS:
        part(name, parts[name])
    for key, value in (("run_alert_share", control.RUN_ALERT), ("cap_alert_share", control.CAP_ALERT),
                       ("builder_silent_minutes", control.BUILDER_SILENT_MINUTES),
                       ("backup_alert_days", control.BACKUP_ALERT_DAYS),
                       ("claude_session_limit_seconds", control.CLAUDE_SESSION_LIMIT_S),
                       ("spine_coverage_min", newdata.COVERAGE_TARGET.get("spine/security")),
                       ("spine_tier_a_unknown_max", control.SPINE_UNKNOWN_ALERT),
                       ("spine_issues_rise_share", control.SPINE_ISSUES_RISE_ALERT),
                       ("news_window_alert_days", control.NEWS_WINDOW_ALERT_DAYS)):
        if value is None:                               # a target the screen dropped is no line, never a 0
            continue
        out["rc_threshold"].append(({"name": key}, value))
    with _errors_lock:
        out["rc_metrics_read_errors_total"] = [({"part": p}, n) for p, n in sorted(_errors.items())]
    return out


def _number(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    return repr(float(value))


def render(families: dict[str, list], build_seconds: float | None = None) -> str:
    """Prometheus text exposition (version 0.0.4): ``# HELP`` and ``# TYPE`` for every family, even an empty one."""
    if build_seconds is not None:
        families = {**families, "rc_metrics_build_seconds": [({}, round(build_seconds, 4))]}
    lines = []
    for name, (kind, words) in HELP.items():
        lines.append(f"# HELP {name} {words}")
        lines.append(f"# TYPE {name} {kind}")
        for labels, value in families.get(name) or []:
            inner = ",".join(f'{k}="{label_value(v)}"' for k, v in labels.items())
            lines.append(f"{name}{{{inner}}} {_number(value)}" if inner else f"{name} {_number(value)}")
    return "\n".join(lines) + "\n"


def exposition(now: datetime | None = None) -> str:
    started = time.monotonic()
    families = collect(now)
    return render(families, time.monotonic() - started)


#: How many of a dataset's newest checks ``datasets_detail`` hands over: enough for the Jobs-style week grid.
DETAIL_RUNS = 14


def _fetch_hours(ds) -> tuple[int, ...] | None:
    """The Amsterdam hours the storage fetch takes ``ds``'s file at (``due.fetch_hours``); None for every hour, and for
    a row that does not parse (the due check names that error itself)."""
    from revenuechaser.rcdata.build import due
    try:
        return due.fetch_hours(ds.kind)[0]
    except ValueError:
        return None


def datasets_detail(now: datetime | None = None, *, datasets: dict | None = None, timer: dict | None = None,
                    span: tuple[float, float] | None = None, providers: list[dict] | None = None) -> list[dict]:
    """``GET /api/build/datasets?detail=1``: ``datasets_list``'s rows, each with its health and fetch settings, for the
    Grafana RC Fetch board (avo, 10 Nov 2026: one category a DuckDB file, as the Jobs board shows its jobs). Reads the
    ops store only, as the scrape does. A dataset that cannot be read carries ``error`` and keeps its place.

    Each row also carries ``badges``, its providers as the RC page draws them (name, Tabler icon, colour), and, with
    ``span`` (epoch seconds, the Grafana picker's range), ``history``: its builder runs started in it,
    ``[started_at, status]`` oldest first, for the board's heatmap.

    For the Grafana Jobs board's rows (avo, 23 Nov 2026, the spine mock): ``about`` (one line of what it fetches;
    its card's label when it has none), ``group`` and ``order`` (its place in its kind's flow, ``_flow``),
    ``took_s`` (the own seconds of its last run that was not skipped, ``base.own_seconds``: the time a pass spent
    on the other members' fetches and builds left out; None before step times were recorded), ``rows``,
    ``coverage`` and ``coverage_target`` (that run's), ``checks`` and ``recent`` (Settings' checks list and last
    three checks, each with ``at``, its run's start), ``label`` (its short name on the board, ``DatasetCard.short``,
    else its card's label) and
    ``issue_kinds``: its open build issues by kind, the most first, each ``{kind, count, rows, issues_url}`` with the
    newest ``ISSUE_ROWS`` as ``{key, detail, found_on}`` and the route of the kind's whole list (``issue_list``).
    And what Settings' card shows beside them (avo, 23 Nov 2026 18:14): ``wrds`` (the WRDS difference of a check
    dataset, ``_wrds_difference``; None for the rest), ``attended_command``, ``backfill`` (``BACKFILL``'s view) and
    ``cost`` (``_cost``, against the calls the providers already made today)."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import ops
    now = now or datetime.now(timezone.utc)
    datasets = datasets if datasets is not None else newdata._datasets()
    timer = timer if timer is not None else (FETCH_TIMER.get() or {})
    spend = None
    if providers is None:
        try:
            spend = newdata._spend(now)
            providers = control._providers({"spend": spend})
        except Exception:  # noqa: BLE001 - a badge without its colour still names its provider
            providers = []
    # each dataset's cost line, from the spend already read, as Settings' collect does
    used_today = {str(p["provider"]): int(p["today"] or 0) for p in (spend or {}).get("providers", [])}
    colour = {p["id"]: control.SOURCE_COLORS[i % len(control.SOURCE_COLORS)] for i, p in enumerate(providers)}
    names = {p["id"]: p["name"] for p in providers}
    from revenuechaser.rcdata.build import base, due
    from revenuechaser.rcdata.needs import screen
    paid = {pid for pid, w in screen.PROVIDERS.items() if w.paid}
    history: dict[str, list] = {}
    if span:
        for r in ops.runs_between(*span):
            history.setdefault(r["dataset"], []).append([r["started_at"], r["status"]])
    out = []
    for row in datasets_list(datasets):
        name, ds = row["name"], datasets[row["name"]]
        card = screen.DATASETS.get(name)
        row["label"] = (card.short or card.label) if card else name
        row["about"] = (card.about or card.label) if card else name
        row["badges"] = [{"id": p, "name": names.get(p, p), "icon": control.ICONS.get(p, ""),
                          "color": colour.get(p, control.SOURCE_COLORS[0]), "paid": p in paid}
                         for p in row.get("providers") or []]
        if span:
            row["history"] = history.get(name, [])
        try:
            recent = ops.recent_checks(name, limit=DETAIL_RUNS)
            last = recent[0] if recent else None
            raw = ops.read_schedule(name) or {}
            slot = ops.slot_get(name)
            cadence = newdata._cadence(name, raw)
            state, reason, base_check = newdata.status_of(name, last, ops.latest_unskipped_check(name), cadence, now)
            own = ops.dataset_mode_get(name)
            mode = ops.dataset_mode(name, row["kind"])
            schedule = {"paused": raw.get("paused_at") is not None, "next_due": raw.get("next_due")}
            n_issues = ops.open_issues(name, limit=0)[0]
            missed = newdata._missed(cadence, base_check, now, name) if base_check else None
            ran = base_check or {}
            backfill = newdata.BACKFILL[name](now) if name in newdata.BACKFILL else None
            row.update({
                # Settings' card's parts (``newdata._card``), from its own functions
                "wrds": newdata._wrds_difference(name) if name in newdata.WRDS_DIFFERENCE else None,
                "attended_command": (newdata.ATTENDED_COMMANDS.get(name) or newdata.attended_command(ds.kind))
                                    if getattr(ds, "attended", False) else None,
                "backfill": backfill, "cost": newdata._cost(name, backfill, used_today),
                "group": "build" if card and card.role == "build" else cadence,
                "took_s": base.own_seconds(ops.run_steps(ran["run_id"])) if ran.get("run_id") else None,
                "rows": ran.get("rows"), "coverage": ran.get("coverage"),
                "coverage_target": newdata.COVERAGE_TARGET.get(name),
                "checks": newdata._checks_list(name, base_check, last, missed, n_issues, newdata._held(name, ds)),
                "recent": newdata.recent_checks(recent),
                "issue_kinds": [{**k, "rows": [{f: i[f] for f in ("key", "detail", "found_on")}
                                               for i in ops.open_issues_of_kind(name, k["kind"], ISSUE_ROWS)],
                                 "issues_url": f"/api/build/issues/{name}?kind={quote(k['kind'])}"}
                                for k in ops.open_issue_kinds(name)],
                "state": state, "reason": reason, "cadence": cadence, "cadence_own": raw.get("cadence"),
                "next_due": str(raw.get("next_due") or "")[:10] or None, "paused": schedule["paused"],
                "paused_by": raw.get("paused_by"), "mode": mode, "mode_own": (own or {}).get("mode"),
                # avo, 24 Nov 2026: the start time (Amsterdam) and a weekly one's day, None while any time
                "start_at": (slot or {}).get("at"),
                "start_day": due.DAYS[int(slot.get("weekday") or 0)] if slot and cadence == "weekly" else None,
                "next": control.next_run_words(schedule, last, control.as_of_kind(ds), cadence,
                                               attended=row["attended"],
                                               starts_by_hand=bool(getattr(ds, "starts_by_hand", False)),
                                               timer=timer, now=now, mode=mode, hours=_fetch_hours(ds),
                                               starts=getattr(ds, "due_from_ny", None), slot=slot,
                                               ended=due.SOURCE_ENDS.get(name)),
                "limits": getattr(ds, "limits", None),
                "last": ({k: last.get(k) for k in ("checked_on", "result", "rows", "added", "removed", "note")}
                         if last else None),
                "runs": [[r.get("checked_on"), r.get("result")] for r in recent],
                "open_issues": n_issues,
            })
        except Exception as e:  # noqa: BLE001 - one dataset never drops the rest
            row["error"] = f"{type(e).__name__}: {e}"[:200]
        out.append(row)
    _flow(out, list(datasets))
    return out


#: How many of each kind's open build issues a dataset's detail row lists (the Jobs board's problem bars).
ISSUE_ROWS = 10
#: The most rows ``issue_list`` answers: the spine's whole list was 886 on 23 Nov 2026.
ISSUE_LIST_MAX = 5000


def issue_list(dataset: str, kind: str | None = None) -> dict:
    """``GET /api/build/issues/<dataset>?kind=<kind>``: the open build issues of ``dataset`` (of one kind, or all),
    newest first, at most ``ISSUE_LIST_MAX``; ``count`` is how many are open. The Jobs board's "all N" link."""
    from revenuechaser.rcdata import ops
    if kind:
        count = next((k["count"] for k in ops.open_issue_kinds(dataset) if k["kind"] == kind), 0)
        rows = ops.open_issues_of_kind(dataset, kind, ISSUE_LIST_MAX)
    else:
        count, rows = ops.open_issues(dataset, limit=ISSUE_LIST_MAX)
    return {"dataset": dataset, "kind": kind or None, "count": count,
            "issues": [{f: i[f] for f in ("kind", "key", "detail", "found_on")} for i in rows]}


def _flow(rows: list[dict], registry: list[str]) -> None:
    """Number each kind's rows in the order its flow runs (``order``, from 0): the sources first, the slowest
    cadence first (the weekly chain feeds the daily files), each in registry order -- the order a pass fetches them
    (``build.__main__._claim_kind``) -- and the dataset that builds the served tables (``group`` "build") last.
    Nothing here names a dataset: a new one, or a cadence set on Settings, moves its row by itself."""
    from revenuechaser.module_settings import newdata
    slow_first = {c: -i for i, c in enumerate(newdata.CARD_CADENCES)}
    at = {name: i for i, name in enumerate(registry)}
    kinds: dict[str, list[dict]] = {}
    for r in rows:
        kinds.setdefault(r["kind"], []).append(r)
    for members in kinds.values():
        members = sorted(members, key=lambda r: (r.get("group") == "build", slow_first.get(r.get("group"), 1),
                                                 at.get(r["name"], len(at))))
        for i, r in enumerate(members):
            r["order"] = i


def board_head(now: datetime | None = None, *, ibkr: Callable[[], dict] | None = None,
               news: Callable[[], dict | None] | None = None) -> dict:
    """The Grafana RC Fetch board's head strip (avo, 10 Nov 2026: "bu main switchlerde icinde olsun"): the Fetch and
    Backup switches (on, off, or None when not known), the builder timer's state and the IBKR gateway as the RC page's
    top bar shows it, with its login address when ``RC_IBKR_LOGIN_URL`` holds a valid one. Never raises."""
    from revenuechaser.module_settings import inventory, report
    now = now or datetime.now(timezone.utc)
    try:
        switches = {k: v["on"] for k, v in control.switches_view(control._read_switches(), now).items()}
    except Exception:  # noqa: BLE001 - a switch not known is drawn as such, never guessed
        switches = {}
    try:
        if ibkr is not None:
            got = ibkr()
        else:
            from revenuechaser.core import ibkr_login
            got = ibkr_login.collect(now=now)
    except Exception:  # noqa: BLE001
        got = None
    cls, n, label = control._gateway(got)
    timer = TIMER.get() or {}
    # avo, 10 Nov 2026: "builder timer (icine yaz ne zaman fire ettigini)": its last and next pass, as the page says them
    fired = {"last": control._clock(timer.get("last")) if timer.get("last") else None,
             "next": control._clock(timer.get("next")) if timer.get("next") else None}
    try:
        rows = control._read_switches()
        from revenuechaser.rcdata import ops
        files = {k: (rows.get(f"file-{k}") or {}).get("off_at") is None for k in ops.FILE_KINDS}
    except Exception:  # noqa: BLE001 - files not known: the board draws no file switch rather than a guessed one
        files = None
    # #727 (avo, 12 Nov 2026: status lives on the Grafana board): the news feeds in the listener's own words, so the
    # board can say "2 of 2 feeds refused" with IBKR's code beside the gateway. None when it cannot be read.
    try:
        feeds = news() if news is not None else _news_tape(now)
    except Exception:  # noqa: BLE001 - not known is drawn as not known
        feeds = None
    return {"switches": switches, "timer": timer.get("state"), "timer_fired": fired, "files": files, "news": feeds,
            "last": _last_done(now),
            "gateway": {"cls": cls, "n": n, "label": label.replace("IBKR gateway · ", ""),
                        "login": report._ibkr_login_href(inventory._ibkr_login_url())}}


def _last_done(now: datetime) -> dict:
    """When the work behind the board's Fetch & Build and Backup switches was last done (avo, 12 Nov 2026: "onlarin
    en son ne zaman oldugunu tam duzgun bir sekilde yaz"): the builder's newest run (its dataset and status) and the
    newest good step of the weekly backup, each as ``12 Nov 23:46`` on the page's clock, or None when not known.
    The ops store and the backup manifests only; no served DuckDB file is opened."""
    def stamp(when: datetime) -> str:
        when = control._local(when)
        return f"{when.day} {when:%b %H:%M}"

    out = {"fetch": None, "backup": None}
    try:
        from revenuechaser.rcdata import ops
        run = ops.last_builder_run()
        at = (run or {}).get("finished_at") or (run or {}).get("started_at")
        if at:
            out["fetch"] = {"at": stamp(datetime.fromtimestamp(float(at), timezone.utc)),
                            "dataset": run.get("dataset"), "status": run.get("status")}
    except Exception:  # noqa: BLE001 - not known is drawn as not known
        pass
    try:
        from revenuechaser.module_settings import newdata
        from revenuechaser.rcdata import backup
        done = [datetime.fromisoformat(s["last_ok"]) for s in newdata._backups(now)["steps"]
                if s.get("last_ok") and s["step"] in backup.STEPS]       # the weekly run, not the daily copy
        if done:
            out["backup"] = {"at": stamp(max(done))}
    except Exception:  # noqa: BLE001
        pass
    return out


def board_status(now: datetime | None = None, *, spend: Callable[[], dict] | None = None,
                 cross: Callable[[dict], dict] | None = None, boards: Callable[[], dict] | None = None) -> dict:
    """``GET /api/settings/status``: the status the Settings page used to draw as HTML cards, for the Grafana
    Fetch/Health board (#715 decision 8; avo, 12 Nov 2026: status lives in Grafana, the page explains the data).

    Three parts, each read on its own, each ``{"error": ...}`` when it cannot be read, never a raise:
    ``providers`` (calls, failures and HTTP 429 today, the week, our day cap, the newest UW sample), ``cross_check``
    (the stored second-source report per field) and ``boards`` (each board's newest run against the files live now).

    Unlike the scrape this opens served DuckDB files (the stored cross-check report, the run history), so it is a
    route a panel asks when it is looked at, and not part of ``/metrics``."""
    from revenuechaser.module_settings import newdata
    now = now or datetime.now(timezone.utc)

    def read(fn):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one unreadable part is one line on the board
            return {"error": f"{type(exc).__name__}: {exc}"[:300]}

    providers = read(spend if spend is not None else lambda: newdata._spend(now))
    rows = providers.get("providers") if isinstance(providers, dict) else None
    used = {str(p["provider"]): int(p.get("today") or 0) for p in rows or []}
    # avo, 12 Nov 2026: "Bunu DuckDB'lerin lojistik sirasina gore ayir": each provider names the served files its
    # datasets build (from the registry, no store is read), so the board can list it under its file
    try:
        feeds: dict[str, set] = {}
        for ds in newdata._datasets().values():
            for name in getattr(ds, "providers", ()) or ():
                feeds.setdefault(str(name), set()).add(str(getattr(ds, "kind", "") or ""))
        for p in rows or []:
            p["files"] = sorted(feeds.get(str(p["provider"]), set()) - {""})
    except Exception:  # noqa: BLE001 - without it the board lists the providers ungrouped
        pass

    def freshness() -> dict:
        from revenuechaser.module_settings import freshness_tab
        return freshness_tab.collect()

    return {"read_at": now.isoformat(timespec="seconds"), "providers": providers,
            "cross_check": read((lambda: cross(used)) if cross is not None
                                else lambda: newdata.cross_check(now, {}, used)),
            "boards": read(boards if boards is not None else freshness)}


#: The most rows one ``/api/settings/requests`` answer carries.
REQUESTS_MAX = 1000


def request_rows(limit=200) -> dict:
    """``GET /api/settings/requests``: the newest rows of the per-request log (#715), newest first by the time the
    request was made, for the Grafana Logs board.

    This process's own unwritten rows are written first (the one write this route makes), so the dashboard's reads
    are there at once; another process (the builder) writes its rows at most a minute after it made them, which is
    why the answer is sorted by time and takes no "after this id". Ops store only.
    """
    from revenuechaser.rcdata import ops
    try:
        limit = min(REQUESTS_MAX, max(1, int(limit or 200)))
    except (TypeError, ValueError):
        raise ValueError("limit is a whole number") from None
    try:
        ops.read_log.requests.flush()
    except Exception:  # noqa: BLE001 - the rows wait for the next flush; what is stored is still answered
        pass
    rows = sorted(ops.recent_requests(0, limit), key=lambda r: (r["at"], r["id"]), reverse=True)
    for r in rows:
        r["time"] = datetime.fromtimestamp(r["at"], timezone.utc).isoformat(timespec="milliseconds")
    return {"rows": rows, "keep": ops.REQUEST_LOG_KEEP, "on": ops.request_log_on(),
            "dropped": ops.read_log.requests.dropped}


def datasets_list(datasets: dict | None = None) -> list[dict]:
    """``GET /api/build/datasets``: every dataset the builder knows, for an allow-list (Grafana buttons, B3)."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata.build import base
    out = []
    for name, ds in sorted((datasets if datasets is not None else newdata._datasets()).items()):
        out.append({"name": name, "kind": str(getattr(ds, "kind", "") or ""), "attended": base.attended(ds),
                    "providers": list(getattr(ds, "providers", ()) or ())})
    return out
