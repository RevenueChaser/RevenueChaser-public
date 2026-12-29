"""The Welcome board's incremental build: stored inputs -> ``boards/welcome.duckdb`` (welcome plan §4, S16).

Three parts, each upserted from what changed since the **rows it already holds**; nothing is deleted.

There is no incremental mark (#643, found while building PR 5b/PR 6 in #1200). Comparing the stored rows is not a shortcut around a mark, it is the
stronger rule: a mark that drifts from the rows — a failed write after the mark moved, a row edited by hand, a
store restored from a backup — re-reads nothing and the drift is permanent, while a comparison converges on the
next pass. The ``welcome_meta`` table the plan designed for a mark is retired (``rawstore.RETIRED_TABLES``, #2395);
its old rows leave the live file with ``scripts/purge_welcome_legacy.py``, on avo's word only.

- **Snapshot**: the last stored close of SPX, VIX, MOVE and the US 10-year yield (and, for the Dashboard's macro
  widgets, the series of ``WIDGET_SERIES``, #1820), with the change on the session
  before and a 20-session line. A row is written only for a session newer than the series' stored one, or when the
  stored session's close changed. All four come from the builder's ``market.duckdb`` through their needs
  (#643 PR 5): the old ``prices.index_levels_daily``, ``raw.vol_index_daily`` and ``raw.macro_series`` reads are
  gone. A need that answers nothing writes no row, exactly as an empty old table did.
- **Earnings**: the names reporting today and on the next trading day, from the options builder's
  ``option_screener_daily`` through its needs (#643 PR 5b: ``earnings.next`` for the calendar row, and the spine's
  ``identity.security`` for a name the row does not carry). The old ``raw.earnings_calendar`` went with #860, which
  left this part writing nothing and the card showing the rows it last had. A name the newest built session no
  longer lists for one of the two days is **retired** (``retired_at``), never deleted.
- **Freshness**: one row per **builder file** (avo's D2 of 10 Nov 2026), rolled up from the builder's own run
  ledger ``job_runs2`` in ops (``rcdata.ops.builder_runs_since``), not from the dashboard's job rows: the old
  ``raw.job_runs`` went with #860 too. A file's row carries its last finished run, the last that ended well and the
  last that failed, so a file that has stopped building is on the card instead of missing from it.
- **Breadth** (#1820): per session, over the board universe's operating companies (``core.universe``), the names
  with a bar, how many rose and fell against their previous bar, how many closed above their 50-session average and
  within ``NEAR_HIGH`` of their 252-session high. Read from the prices store (``rcdata.read.ticker_bars``, split
  basis) in chunks; the newest ``SPARK_DAYS`` sessions are upserted on each pass, so a corrected bar converges.

- **Risk score** (#1820 step 6, ``risk.py``): the day's score and its five inputs, logged in the snapshot table under
  ``RISK_V1`` and ``RISK_V1:<input>`` as first computed; a later correction of an input never rewrites a logged day.

No network, no provider call. The calendar card reads ``boards/news.duckdb`` at render time and copies nothing.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from revenuechaser.core import calendar as mcal
from revenuechaser.core import earnings_dates
from revenuechaser.core import rawstore
from revenuechaser.core import reaction_anchor
from revenuechaser.rcdata import needs, ops

from . import risk
from . import store_reads as sr

logger = logging.getLogger(__name__)

NY = ZoneInfo("America/New_York")
#: The board's table names and every read of its file are the reader's (#217). They are re-exported here because
#: this module has been their home since S16 and ``report.py``, the tests and ``app/runners.py`` reach them
#: through it.
SNAPSHOT, EARNINGS, FRESHNESS, BREADTH = sr.SNAPSHOT, sr.EARNINGS, sr.FRESHNESS, sr.BREADTH
SPARK_DAYS = 20

#: series -> (need, its id in ``market_series``). The four share one table in ``market.duckdb``, so each is asked
#: for its own id: SPX and VIX are Cboe's, MOVE is Yahoo's ``^MOVE``, the 10-year yield FRED's ``DGS10``. MOVE has
#: no need of its own and goes through ``market.series``, which is why that need requires a named id.
SERIES = {
    "SPX": ("market.spx_close", "SPX"),
    "VIX": ("market.vix", "VIX"),
    "MOVE": ("market.series", "MOVE"),
    "US10Y": ("macro.dgs10", "DGS10"),
}
#: The Dashboard's macro widgets (#1820): more series of the same table, kept the same way (newest close, change,
#: 20-session line) under their own ``market_series`` id. The v1 page draws only ``SERIES``; these feed the parts in
#: ``widgets.py``. The curve is the Treasury's par curve (``UST_PAR_*``), the VIX family Cboe's index term structure
#: (not futures: no source), the rest FRED's and Yahoo's series the market store already fetches. No new fetch.
CURVE_TENORS = ("1M", "1.5M", "2M", "3M", "4M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y")
WIDGET_SERIES = {
    **{f"UST_PAR_{t}": ("market.series", f"UST_PAR_{t}") for t in CURVE_TENORS},
    "T10Y2Y": ("market.series", "T10Y2Y"),
    **{v: ("market.vix", v) for v in ("VIX9D", "VIX3M", "VIX6M", "VIX1Y", "VVIX")},
    **{f: ("market.series", f) for f in ("DGS2", "DGS30", "T10YIE", "BAMLH0A0HYM2", "BAMLC0A0CM", "MORTGAGE30US",
                                         "WALCL", "RRPONTSYD", "DCOILWTICO")},
}
#: The stored ``report_session`` of a screener row, from the one timing vocabulary the repository keeps
#: (``core.reaction_anchor.timing_kind``): a provider spelling we do not know is ``unknown``, never guessed.
SESSION_OF_KIND = {"bmo": "premarket", "amc": "afterhours"}
UNKNOWN_SESSION = "unknown"
#: What each builder file is called on the freshness card, in the build order the Data flow draws. Every serving
#: kind has an entry, and a test holds that, so a new file cannot reach the card unnamed.
FILE_LABELS = {
    "spine": "Identity and the universe",
    "prices": "Prices and shares",
    "delisted": "Delisted history (survivorship)",
    "fundamentals": "Statements, filings and earnings",
    "ownership": "Who owns it, who is short",
    "options": "Options",
    "market": "Market-wide series",
    "sec_forms": "SEC forms",
    "sec_reads": "SEC reading service",
}
#: How far back the freshness roll-up reads the run ledger. Wider than the card's own window (7 days), so a file
#: that has not built for a week is a row that says so rather than a row that is not there.
FRESHNESS_LOOKBACK_DAYS = 30

#: Calendar days read back to hold ``SPARK_DAYS`` observations. Sized for the weekly series (WALCL, MORTGAGE30US):
#: 20 weeks are 140 days, plus a margin for missed weeks (#2393). Daily series keep the newest 20.
SPARK_LOOKBACK_DAYS = 180

#: Breadth (#1820): the average and the high it is measured against, in sessions, and how close to the high counts
#: as "near". The read goes back far enough for the 252-session high of the oldest of the ``SPARK_DAYS`` sessions.
MA_SESSIONS = 50
HIGH_SESSIONS = 252
NEAR_HIGH = 0.05
BREADTH_LOOKBACK_DAYS = 420
BREADTH_CHUNK = 500


def ny_day(ts: float):
    return datetime.fromtimestamp(float(ts), NY).date()


def _value(row: dict) -> float | None:
    """The close of an OHLC row, else the one value column (Cboe's SPX and VIX, FRED's yields)."""
    v = row.get("close")
    return float(v) if v is not None else (float(row["value"]) if row.get("value") is not None else None)


def _observations(need: str, series_id: str, day: date) -> list[dict]:
    """The newest ``SPARK_DAYS`` observations of one series, newest first.

    An unreadable need is no rows, the way an empty old table was: the series keeps the row it already has and the
    next run tries again. ``needs.ask`` is the read, so a missing ``market.duckdb`` is a state and not an error.
    """
    try:
        ans = needs.ask(need, as_of=day, series_ids=[series_id], start=day - timedelta(days=SPARK_LOOKBACK_DAYS),
                        end=day)
    except Exception as exc:  # noqa: BLE001 - a need that cannot answer must not stop the other three
        logger.warning("welcome snapshot: %s (%s) could not be read: %s", need, series_id, exc)
        return []
    # One row per session: the table is keyed on the source as well, so a series served by two sources (or a
    # revision filed under a new one) would otherwise put two rows in the line and in the previous close.
    newest: dict[date, dict] = {}
    for r in ans.rows:
        if r.get("series_id") != series_id or _value(r) is None:
            continue
        obs = r["obs_date"]
        if (obs if isinstance(obs, date) else date.fromisoformat(str(obs)[:10])).weekday() >= 5:
            # a weekend row repeats Friday's close (#2268 F10); a weekday holiday stays, a FRED print can fall on one
            continue
        held = newest.get(r["obs_date"])
        if held is None or (float(r.get("fetched_at") or 0.0), str(r.get("source") or "")) >= (
                float(held.get("fetched_at") or 0.0), str(held.get("source") or "")):
            newest[r["obs_date"]] = r
    days = sorted(newest)[-SPARK_DAYS:]
    return [{"session_date": d, "close": _value(newest[d])} for d in reversed(days)]


def earnings_days(now: float) -> tuple:
    """Today's New York trading day (or the next one on a closed day) and the trading day after it."""
    d = ny_day(now)
    first = d if mcal.is_trading_day(d) else mcal.next_trading_day(d)
    return first, mcal.next_trading_day(first)


def _snapshot(now: float, run_id: str) -> int:
    stored = sr.stored_snapshot_closes()
    day = ny_day(now)
    rows = []
    for series, (need, series_id) in {**SERIES, **WIDGET_SERIES}.items():
        got = _observations(need, series_id, day)
        old = stored.get(series)
        # A newer session, or a corrected close for the session already held (a revision, a later fetch).
        if not got or (old is not None and (got[0]["session_date"] < old[0] or
                                            (got[0]["session_date"] == old[0] and float(got[0]["close"]) == old[1]))):
            continue
        close = float(got[0]["close"])
        prev = float(got[1]["close"]) if len(got) > 1 else None
        rows.append({"series": series, "session_date": got[0]["session_date"], "close": close, "prev_close": prev,
                     "change": None if prev is None else close - prev,
                     "change_pct": None if not prev else (close - prev) / prev,
                     "spark": json.dumps([float(r["close"]) for r in reversed(got)]),
                     "run_id": run_id, "run_at": now})
    rawstore.write_rows(SNAPSHOT, rows)
    return len(rows)


def _report_session(value) -> str:
    """The stored row's session name, from the one timing vocabulary (``core.reaction_anchor``)."""
    return SESSION_OF_KIND.get(reaction_anchor.timing_kind(value) or "", UNKNOWN_SESSION)


def _as_day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _screener(day: date) -> tuple[list[dict], date | None, bool]:
    """The newest built session of the options screener, the session it is, and whether the need calls it fresh.

    ``earnings.next`` answers the newest session only (``read.option_screener``), which is the one session UW's
    calendar was swept on. An unreadable need is no rows the way an empty old table was: the card keeps what it
    has and the next run tries again.
    """
    try:
        ans = needs.ask("earnings.next", as_of=day)
    except Exception as exc:  # noqa: BLE001 - a need that cannot answer must not stop the other parts
        logger.warning("welcome earnings: earnings.next could not be read: %s", exc)
        return [], None, False
    rows = list(ans.rows)
    session = max((d for d in (_as_day(r.get("session_date")) for r in rows) if d is not None), default=None)
    return rows, session, ans.state == "fresh"


def _names(tickers: set[str]) -> dict[str, str]:
    """The spine's company names of ``tickers`` (``identity.security``); an unreadable need is no names."""
    if not tickers:
        return {}
    try:
        ans = needs.ask("identity.security", tickers=sorted(tickers))
    except Exception as exc:  # noqa: BLE001 - a missing name is a ticker on its own, not a failed build
        logger.warning("welcome earnings: identity.security could not be read: %s", exc)
        return {}
    return {str(r["ticker"]): str(r["name"]) for r in ans.rows if r.get("ticker") and r.get("name")}


def _calendar(day: date, days: tuple) -> tuple[list[dict], date | None]:
    """The two days' rows of the served calendars (``fundamentals.earnings_event``): Finnhub's, then Alpha Vantage's
    for a name Finnhub does not list (#1860, ``core.earnings_dates.calendar_rows``), in the screener's row shape, and
    the newest snapshot day used. Four more weeks are asked for, because only a calendar's rows show its newest snapshot, and a
    row that one no longer lists is no report (#2830). ``([], None)`` when the need cannot answer or no calendar is fresh."""
    try:
        ans = needs.ask("fundamentals.earnings_event", as_of=day, start=min(days), end=max(days) + timedelta(days=28))
    except Exception as exc:  # noqa: BLE001 - a need that cannot answer must not stop the other parts
        logger.warning("welcome earnings: fundamentals.earnings_event could not be read: %s", exc)
        return [], None
    used, as_of = earnings_dates.calendar_rows(ans.rows, day)
    return [{"ticker": str(r["ticker"]).upper(), "report_date": r.get("report_date"),
             "report_session": r.get("report_time"), "report_time": r.get("report_time"), "full_name": None,
             "expected_move_perc": None, "implied_move_perc": None}
            for r, _ in used if _as_day(r.get("report_date")) in days], as_of


def _earnings(now: float, run_id: str) -> int:
    """The two days' names from the screener's newest session; a name it no longer lists is retired.

    The ± the card prints is the calendar's ``expected_move_perc``, the field the old table carried, and the
    screener's own ``implied_move_perc`` where the calendar has none: one number, with the same meaning as before.

    While the screener's session is not fresh (UW is off since 7 Dec 2026), the served calendar answers instead:
    Finnhub's, then Alpha Vantage's (#1860, avo 9 Dec 2026 "boardlar bos kalmasin"); it carries no expected move.
    """
    days = earnings_days(now)
    rows, session, fresh = _screener(ny_day(now))
    if not fresh:
        # Stale screener rows are never authoritative (#2394): the fresh calendar answers, or nothing is written
        # and nothing retired (session None returns below).
        rows, session = _calendar(ny_day(now), days)
    if session is None:
        return 0
    held = sr.earnings_held(days)
    out, seen = [], set()
    listed = [r for r in rows if _as_day(r.get("report_date")) in days and r.get("ticker")]
    missing_name = {str(r["ticker"]) for r in listed if not str(r.get("full_name") or "").strip()}
    names = _names(missing_name)
    for r in listed:
        ticker = str(r["ticker"])
        key = (_as_day(r.get("report_date")), ticker, _report_session(r.get("report_session")))
        if key in seen:
            continue
        seen.add(key)
        move = r.get("expected_move_perc")
        if move is None:
            move = r.get("implied_move_perc")
        # A stored move is a fraction; the screener holds rows above 1 (#2157). Out of range is no number.
        move = float(move) if move is not None and 0 < float(move) <= 1 else None
        before = held.get(key)
        out.append({"earnings_date": key[0], "ticker": ticker, "report_session": key[2],
                    "full_name": (str(r.get("full_name") or "").strip() or names.get(ticker) or None),
                    "expected_move_perc": move,
                    "report_time": r.get("report_time") or None, "source_session": session,
                    "first_seen": (before or {}).get("first_seen") or now, "last_seen": now,
                    "retired_at": None, "run_id": run_id, "run_at": now})
    for key, before in held.items():
        if key in seen or before.get("retired_at") is not None:
            continue
        out.append({**before, "retired_at": now, "run_id": run_id, "run_at": now})
    rawstore.write_rows(EARNINGS, out)
    return len(out)


def _file_of_dataset(name: str) -> str | None:
    """The serving file dataset ``name`` builds, from the builder's own registry (never a list kept here)."""
    try:
        from revenuechaser.rcdata.build import DATASETS
    except Exception:  # noqa: BLE001 - without the registry there is no roll-up, and no broken build
        return None
    ds = DATASETS.get(str(name))
    return getattr(ds, "kind", None) if ds is not None else None


#: How a run's message begins when it failed before its build (``rcdata/build/base.py`` ``_failed``). The dataset's next
#: collection mends only these: a failed build, a refused swap or a killed builder stands until the file is built.
COLLECT_ERRORS = ("fetch failed", "parquet failed", "backfill failed")


def by_hand_files() -> frozenset[str]:
    """The files no timer ever builds: every dataset of theirs is attended. The card does not judge their age (#3073)."""
    try:
        from revenuechaser.rcdata.build import DATASETS, base
    except Exception:  # noqa: BLE001 - as in :func:`_file_of_dataset`
        return frozenset()
    timed = {ds.kind for ds in DATASETS.values() if not base.attended(ds)}
    return frozenset(FILE_LABELS) - timed


def _freshness(now: float, run_id: str) -> int:
    """One row per builder file from the builder's run ledger in ops (avo's D2 of 10 Nov 2026).

    ``ok`` is a file that built. A ``skipped`` run left the file as it was: with a reason of its own (it only collected
    the data, it was paused, its source was down) it says nothing about the file and is passed over, so the time stays
    the last build's (#3073). One thing it can say: a run that collected its data ends the error of the same dataset's
    failed run, at no change of a time. Without a reason, nothing was due and the file is good. Anything else is an
    error, with the run's own message. A file with no finished run inside the window gets no row, and the card says so in its own
    words rather than claiming a state nothing recorded.

    The stored vocabulary is exactly ``ok`` and ``error`` (builder ``failed`` and ``killed`` are ``error``); the card
    reads no other word.
    """
    try:
        runs = ops.builder_runs_since(now - FRESHNESS_LOOKBACK_DAYS * 86400)
    except Exception as exc:  # noqa: BLE001 - the ops store not answering is not a failed board build
        logger.warning("welcome freshness: the run ledger could not be read: %s", exc)
        return 0
    from revenuechaser.rcdata.build import base
    per_file: dict[str, dict] = {}
    failed: dict[str, dict] = {}         # per file, the datasets whose failure stands, each with its message
    for run in runs:
        kind = _file_of_dataset(run.get("dataset"))
        if kind is None or kind not in FILE_LABELS:
            continue
        finished = float(run.get("finished_at") or 0.0)
        if not finished:
            continue
        status = str(run.get("status") or "")
        if status == "skipped" and run.get("note"):
            collected = str(run["note"]).startswith((base.NO_DUCKDB_NOTE, base.NO_PARQUET_NOTE))
            open_ = failed.get(kind, {})
            if collected and run["dataset"] in open_:
                if str(open_[run["dataset"]]).startswith(COLLECT_ERRORS):
                    del open_[run["dataset"]]
                per_file[kind].update(last_status="error" if open_ else "ok",
                                      last_error=next(reversed(open_.values()), None))
            continue
        good = status in ("ok", "skipped")
        row = per_file.setdefault(kind, {"job": kind, "last_status": None, "last_finished_at": 0.0,
                                         "last_ok_at": None, "last_failed_at": None, "last_error": None,
                                         "run_id": run_id, "run_at": now})
        if finished >= row["last_finished_at"]:
            row["last_finished_at"] = finished
            row["last_status"] = "ok" if good else "error"
            row["last_error"] = None if good else (str(run.get("error") or "")[:500] or None)
            if good:
                failed.pop(kind, None)
            else:
                open_ = failed.setdefault(kind, {})
                if str(open_.get(run["dataset"]) or "fetch failed").startswith(COLLECT_ERRORS):
                    open_.pop(run["dataset"], None)      # so the newest failure stands last
                    open_[run["dataset"]] = row["last_error"]
        if good:
            row["last_ok_at"] = max(row["last_ok_at"] or 0.0, finished)
        else:
            row["last_failed_at"] = max(row["last_failed_at"] or 0.0, finished)
    rows = [per_file[k] for k in FILE_LABELS if k in per_file]
    rawstore.write_rows(FRESHNESS, rows)
    return len(rows)


def breadth_counts(frame, universe: int, sessions: int = SPARK_DAYS) -> list[dict]:
    """The breadth rows of the newest ``sessions`` sessions of ``frame`` (``ticker``, ``session_date``, ``close``).

    A name counts on a session only where it has a bar that day; "above the average" and "near the high" count only
    names with the full ``MA_SESSIONS`` / ``HIGH_SESSIONS`` of bars, and each row says how many those were, so a
    percentage is never taken over names that could not qualify.
    """
    if frame is None or frame.empty:
        return []
    wide = frame.pivot_table(index="session_date", columns="ticker", values="close", aggfunc="last").sort_index()
    avg = wide.rolling(MA_SESSIONS, min_periods=MA_SESSIONS).mean()
    high = wide.rolling(HIGH_SESSIONS, min_periods=HIGH_SESSIONS).max()
    prev = wide.ffill().shift(1)      # the previous bar, not the previous union session (#2142)
    out = []
    for d in wide.index[-sessions:]:
        close, p, a, h = wide.loc[d], prev.loc[d], avg.loc[d], high.loc[d]
        has = close.notna()
        out.append({"session_date": d.date() if hasattr(d, "date") else d, "universe": int(universe),
                    "names": int(has.sum()), "advancers": int((close > p).sum()), "decliners": int((close < p).sum()),
                    "above_50d": int((close > a).sum()), "above_50d_of": int((has & a.notna()).sum()),
                    "near_high": int((close >= (1 - NEAR_HIGH) * h).sum()),
                    "near_high_of": int((has & h.notna()).sum())})
    return out


def _breadth(now: float, run_id: str) -> int:
    """The newest ``SPARK_DAYS`` sessions of breadth, upserted. An unreadable store writes nothing, as elsewhere."""
    try:
        import pandas as pd

        from revenuechaser.core import universe as universe_mod
        from revenuechaser.rcdata import read
        tickers = sorted(universe_mod.classification_universe(operating_only=True, board="welcome"))
        start = ny_day(now) - timedelta(days=BREADTH_LOOKBACK_DAYS)
        frames = [read.ticker_bars(tickers[i:i + BREADTH_CHUNK], start=start, basis="split")
                  for i in range(0, len(tickers), BREADTH_CHUNK)]
        frames = [f for f in frames if f is not None and not f.empty]
        frame = pd.concat(frames, ignore_index=True) if frames else None
    except Exception as exc:  # noqa: BLE001 - breadth not answering must not stop the other parts
        logger.warning("welcome breadth: the prices store could not be read: %s", exc)
        return 0
    rows = [{**r, "run_id": run_id, "run_at": now} for r in breadth_counts(frame, len(tickers))]
    rawstore.write_rows(BREADTH, rows)
    return len(rows)


def _risk(now: float, run_id: str) -> int:
    """Log the risk score of a day not logged yet (#1820): what the board said then, never recomputed. A withheld score
    logs nothing."""
    part = risk.part(ny_day(now))
    if part is None or part["composite"] is None:
        return 0
    name, day = f"RISK_{part['rules_version'].upper()}", date.fromisoformat(part["as_of"])
    stored = sr.stored_snapshot_closes().get(name)
    if stored is not None and _as_day(stored[0]) >= day:
        return 0
    row = {"session_date": day, "prev_close": None, "change": None, "change_pct": None, "run_id": run_id, "run_at": now}
    rows = [{**row, "series": name, "close": float(part["composite"]), "spark": json.dumps(part["line"])},
            *({**row, "series": f"{name}:{i['input']}", "close": i["value"], "spark": None} for i in part["inputs"])]
    rawstore.write_rows(SNAPSHOT, rows)
    return len(rows)


def build(now: float | None = None, run_id: str | None = None) -> dict:
    """One incremental pass. Returns counts: ``snapshot``, ``earnings``, ``freshness``, ``breadth``, ``risk``."""
    now = time.time() if now is None else now
    run_id = run_id or f"welcome-{int(now)}"
    snap = _snapshot(now, run_id)
    earn = _earnings(now, run_id)
    fresh = _freshness(now, run_id)
    breadth = _breadth(now, run_id)
    scored = _risk(now, run_id)
    return {"snapshot": snap, "earnings": earn, "freshness": fresh, "breadth": breadth, "risk": scored}
