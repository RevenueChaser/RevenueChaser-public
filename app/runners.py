"""Runners — thin wrappers that run modules and write stable ``latest.html`` files.

These are the glue between the dashboard server and the existing engines/exporters.
Each runner returns the Path to the generated file (or None if nothing was produced).
"""
import json
import logging
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from revenuechaser.core.providers import evren
from revenuechaser.core.providers.unusual_whales import UWClient
from revenuechaser.core.config import OUTPUT_DIR
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.core import board_record, calendar, job_lock, ledger, v2_widget_parts
from . import board_alerts
from .jobs import GAPS, JobMessage, run_id

logger = logging.getLogger(__name__)


def _freeze_run_id() -> str:
    """``run_id`` for a forecast-ledger freeze: the running job's id, else a fresh one (#128)."""
    return run_id()


def _write_output(module: str, content: str, suffix: str, ext: str = "html") -> Path:
    """Write a stable ``{module}_latest.{ext}`` regenerable file under ``.cache/``.

    - HTML dashboards live under ``.cache/{module}_latest.{ext}``.
    - JSON lives under ``.cache/{module}/{module}_latest.json``.
    """
    if ext == "json":
        stable = OUTPUT_DIR / module / f"{module}_latest.json"
    else:
        stable = OUTPUT_DIR / f"{module}_latest.{ext}"
    stable.parent.mkdir(parents=True, exist_ok=True)
    from revenuechaser.core.reporting_common import write_artifact
    return write_artifact(stable, content)

def _write_to(path: Path, content: str) -> Path:
    """Write one regenerable artifact at ``path``: the board's own constant, so the writer and every reader of it
    name one file (#111: a second spelling built from OUTPUT_DIR drifted from the constant a test redirected)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    from revenuechaser.core.reporting_common import write_artifact
    return write_artifact(path, content)


def _run_asof(payload) -> str | None:
    """The board's own as-of word for its v2 envelope (#1241), read from the run payload.

    The K10 payload file carries the rows alone (``{"rows": ...}``, ``{"companies": ...}``), so the date the data
    speaks for is here, in the payload the renderer was given: ``v2_envelope.ASOF_KEYS`` in order.
    """
    from revenuechaser.core import v2_envelope
    return v2_envelope.data_asof(payload)


def _write_board(path: Path, html: str, data, asof=None, extras=None, parts=None, envelope_data=None,
                 layout=None, keep_v2=False) -> Path:
    """Write a board's HTML, its K10 payload file and its v2 envelope (``reporting_common.write_board``).

    ``data=None`` drops both files. ``asof`` is the board's own as-of word for the envelope (#1241): the K10
    payload holds the rows only, so the date lives in the run payload the caller still has in hand. ``extras`` are
    the board's v2 parts (``core/v2_parts``, #1788); ``parts`` is the board's ``core/v2_widget_parts`` function, the
    Dashboard widget's slice of ``data``, added to them. ``envelope_data`` is a default view for a board in
    ``v2_envelope.DEFAULT_VIEW_BOARDS`` (``write_board``, #1814). ``keep_v2`` leaves the envelope and the parts alone.
    """
    from revenuechaser.core.reporting_common import write_board
    if parts is not None and data is not None:
        extras = {**(extras or {}), **parts(data)}
    return write_board(path, html, data, asof=asof, extras=extras, envelope_data=envelope_data, layout=layout,
                       keep_v2=keep_v2)


def _price_parts() -> dict:
    """The watch lists' price-history parts (#1762) for the Swing envelope. A failure costs the charts, not the board."""
    from revenuechaser.module_watchlists import series
    try:
        return series.parts()
    except Exception:                     # noqa: BLE001 - the board is written without parts and says why in the log
        logger.exception("price-history parts (#1762) not built; the Swing board is written without them")
        return {}


def _write_empty_board(path: Path, title: str, message: str, hint: str = "") -> Path:
    """Write an explicit "nothing to show, and here is why" board.

    A run that produces no rows must still overwrite its artifact. Returning
    early instead left the previous (or missing) file in place, so the job
    reported success and the tab visibly did nothing — indistinguishable from a
    broken refresh.

    Markup lives in ``templates/empty_board.html.j2``. A plain Jinja environment
    rather than ``flask.render_template``: runners execute on the job-queue
    worker thread, which has no Flask app context.
    """
    from datetime import datetime, timezone
    from revenuechaser.core import templating
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    from revenuechaser.core.reporting_common import write_artifact
    return write_artifact(path, templating.render(
        "empty_board.html.j2", title=title, message=message, hint=hint, stamp=stamp))


def _uw_health(uw) -> dict | None:
    """``uw.health()`` for the board banner (MB3), or None without a real client
    (store-only renders and test doubles pass ``uw=None``)."""
    fn = getattr(uw, "health", None)
    if not callable(fn):
        return None
    try:
        return fn()
    except Exception:  # noqa: BLE001 - a banner must never break a render
        return None


def _provider_gap_text(uw) -> str | None:
    """Why an empty result is a provider failure, not "no data" (ER-1), or None."""
    auth = getattr(uw, "auth_error", None)
    if isinstance(auth, dict) and auth:
        return (f"Unusual Whales rejected the API key (HTTP {auth.get('status', '?')}). "
                "Check UNUSUAL_WHALES_API_KEY in .env.")
    health = _uw_health(uw) or {}
    if int(health.get("failed") or 0) > 0:
        return (f"{health['failed']} of {health.get('calls') or health['failed']} "
                "Unusual Whales calls failed.")
    return None


def _no_events_text(start: date, end: date) -> tuple[str, str]:
    """(message, hint) for an earnings range that returned no events."""
    same_day = start == end
    when = f"{start.isoformat()}" if same_day else f"{start.isoformat()} → {end.isoformat()}"
    weekend = same_day and start.weekday() >= 5
    message = f"No earnings events scheduled for {when}."
    if weekend:
        hint = ("That date is a weekend — US issuers do not report. Pick a "
                "weekday, or use the range picker to load the week ahead.")
    else:
        hint = ("The stored calendar (Finnhub, then Alpha Vantage) has no report in this range. Try a "
                "wider range, or check that the weekly calendar fetch ran.")
    return message, hint


def _coerce_earnings_days(start=None, end=None, dates=None) -> list[date]:
    """Resolve a discrete day list from ``dates=`` or a contiguous ``start``/``end``."""
    if dates:
        if isinstance(dates, str):
            parts = [p.strip() for p in dates.split(",") if p.strip()]
            return sorted({date.fromisoformat(p) for p in parts})
        out: list[date] = []
        for d in dates:
            out.append(d if isinstance(d, date) else date.fromisoformat(str(d)))
        return sorted(set(out))
    if start is None:
        return []
    if end is None:
        end = start
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)
    return days


def _no_events_text_days(days: list[date]) -> tuple[str, str]:
    if not days:
        return "No earnings events scheduled.", "Pick at least one weekday."
    if len(days) == 1 or days[-1] - days[0] == timedelta(days=len(days) - 1):
        return _no_events_text(days[0], days[-1])
    when = ", ".join(d.isoformat() for d in days)
    message = f"No earnings events scheduled for {when}."
    hint = ("The stored calendar (Finnhub, then Alpha Vantage) has no report on these days. Try other "
            "weekdays, or check that the weekly calendar fetch ran.")
    return message, hint


EARNINGS_LATEST = OUTPUT_DIR / "earnings_radar_latest.html"
NEWS_LATEST = OUTPUT_DIR / "news_latest.html"
WELCOME_LATEST = OUTPUT_DIR / "welcome_latest.html"
ROTATION_LATEST = OUTPUT_DIR / "sector_rotation_latest.html"
MONEY_FLOW_LATEST = OUTPUT_DIR / "sector_rotation" / "sector_rotation_latest.json"
ETF_HOLDINGS_CACHE = OUTPUT_DIR / "sector_rotation" / "etf_holdings.json"  # legacy path; store is raw.duckdb
SEC_13F_LATEST = OUTPUT_DIR / "sec_13f_latest.html"
QUICK_LATEST = OUTPUT_DIR / "financials_latest.html"
QUICK_STATE = OUTPUT_DIR / "financials" / "financials_latest.json"
ASYMMETRIC_GROWTH_LATEST = OUTPUT_DIR / "asymmetric_growth_latest.html"
ASYMMETRIC_GROWTH_JSON = OUTPUT_DIR / "asymmetric_growth" / "asymmetric_growth_latest.json"
SWING_LATEST = OUTPUT_DIR / "swing_potential_latest.html"
SWING_JSON = OUTPUT_DIR / "swing_potential" / "swing_potential_latest.json"
FUNDAMENTALS_LATEST = OUTPUT_DIR / "fundamentals_latest.html"
FUNDAMENTALS_JSON = OUTPUT_DIR / "fundamentals" / "fundamentals_latest.json"
COMOVEMENT_LATEST = OUTPUT_DIR / "comovement_latest.html"
COMOVEMENT_JSON = OUTPUT_DIR / "comovement" / "comovement_latest.json"
VALUE_CHAIN_LATEST = OUTPUT_DIR / "value_chain_latest.html"
VALUE_CHAIN_JSON = OUTPUT_DIR / "value_chain" / "value_chain_latest.json"
RELATEDNESS_LATEST = OUTPUT_DIR / "relatedness_latest.html"
RELATEDNESS_JSON = OUTPUT_DIR / "relatedness" / "relatedness_latest.json"
RELATEDNESS_PEERS_DIR = OUTPUT_DIR / "relatedness" / "peers"   # <TICKER>.json, served by /api/relatedness/peers/
OIPD_LATEST = OUTPUT_DIR / "oipd_latest.html"
OIPD_JSON = OUTPUT_DIR / "oipd" / "oipd_latest.json"
SETTINGS_LATEST = OUTPUT_DIR / "settings_latest.html"
VIX_LATEST = OUTPUT_DIR / "vix_latest.html"
LIFECYCLE_LATEST = OUTPUT_DIR / "lifecycle_latest.html"
CHART_SETUPS_LATEST = OUTPUT_DIR / "chart_setups_latest.html"

def _load_watchlist() -> set:
    """avo's picks (``rcdata.read.picked``: his own watch lists and the stock list): Earnings' and Welcome's watched
    names. An unreadable list is left out, as on a page."""
    from revenuechaser.rcdata import read
    return read.picked()


def _compute_nrc_results(cards) -> dict:
    from revenuechaser.module_earnings_radar.pipeline import nrc_from_card
    wl = _load_watchlist()
    return {card.ticker: nrc_from_card(card, wl) for card in cards}


def _calendar_event(item: dict, d: date, session: str) -> dict | None:
    """One served calendar row (``stored_inputs.av_calendar_items``) as the run's event dict, or None when the row
    names no ticker. ``source`` is the row's own: "Finnhub" first since #1860, else "AV"."""
    t = item.get("symbol") or item.get("ticker", "")
    if not t:
        return None
    return {
        "ticker": t, "earnings_date": item.get("report_day") or d,      # the report's own day where the calendar's is not it (#2830, #2990)
        "earnings_time": item.get("earnings_time") or ("BMO" if session == "premarket" else "AMC"),
        "sector": item.get("sector", ""),
        "full_name": item.get("full_name", ""),
        "marketcap": item.get("marketcap", ""),
        "expected_move_perc": item.get("expected_move_perc"),
        "street_mean_est": item.get("street_mean_est"),
        "pre_earnings_close": item.get("pre_earnings_close"),
        "post_earnings_close": item.get("post_earnings_close"),
        "report_time": item.get("report_time", ""),
        "source": item.get("source") or "AV",
        "calendar_date": item.get("calendar_date", ""),      # set where the calendar does not give the day (#2830, #2990)
        "filed_form": item.get("filed_form", ""),
        "filed_at": item.get("filed_at"),                 # when EDGAR accepted that filing, UTC (#2990)
        "results_date": item.get("results_date", ""),      # an 8-K with results long before that filing (#2890)
        "day_state": item.get("day_state", ""),      # what the store says of a day that has come, and why (#2990)
        "day_note": item.get("day_note", ""),
        "cik": item.get("cik"), "awaited_period": item.get("awaited_period"),      # which report this is (#3183)
    }


# The coverage of the run's last ``_fetch_calendar_days`` (E5a, #372), for the history's ``input_sources``. A
# module-level slot rather than a third return value: every caller and test fake unpacks two.
_CALENDAR_SOURCES: dict = {}


def _fetch_calendar_days(days: list[date]) -> tuple[list, dict]:
    """Calendar events for the given days (weekends skipped), premarket first so ``raw_cal``'s "premarket wins"
    rule holds.

    Only the served calendar answers (``stored_inputs.av_calendar_items``: Finnhub's, then Alpha Vantage's, #1860).
    No provider is asked (UW is off since 7 Dec 2026): a pair the store does not cover has no events and is counted
    as ``missing``.
    """
    from revenuechaser.module_earnings_radar.stored_inputs import av_calendar_items
    try:
        av, av_as_of = av_calendar_items(days)
    except Exception as e:  # noqa: BLE001 - a store error is "nothing stored", never a failed Fetch
        logger.warning(f"Stored calendar read failed: {e}")
        av, av_as_of = {}, None

    events, raw_cal, n_av, n_missing = _calendar_events(days, av)
    _CALENDAR_SOURCES.clear()
    _CALENDAR_SOURCES.update({"av": n_av, "missing": n_missing,
                              "av_as_of": av_as_of.isoformat() if av_as_of and n_av else None})
    return events, raw_cal


def _calendar_events(days: list[date], av: dict) -> tuple[list, dict, int, int]:
    """``(events, raw_cal, pairs served, pairs missing)`` of the served calendar rows ``av`` for ``days``."""
    events = []
    raw_cal = {}
    n_av = n_missing = 0
    for d in days:
        if d.weekday() >= 5:
            continue
        for sess in ("premarket", "afterhours"):
            if (d, sess) not in av:
                n_missing += 1
                continue
            n_av += 1
            for item in av[(d, sess)]:
                ev = _calendar_event(item, d, sess)
                if ev is None:
                    continue
                events.append(ev)
                t = ev["ticker"]
                if t not in raw_cal or sess == "premarket":
                    raw_cal[t] = ev
    return events, raw_cal, n_av, n_missing


def earnings_before_fetch(days: list[date]) -> dict:
    """What a Fetch of ``days`` would replace, and with how many companies at most (#2873; avo, 25 Dec 2026).

    The picked days' names are the stored calendar's, before the gates of the run take any out. Reads only, and leaves
    the record of a run that is going (``_CALENDAR_SOURCES``) alone.
    """
    from revenuechaser.module_earnings_radar import kept, stored_inputs
    served, _ = stored_inputs.av_calendar_items(days)
    _, raw_cal, _, missing = _calendar_events(days, served)
    return {"board": kept.said(EARNINGS_LATEST), "kept": kept.newest(EARNINGS_LATEST),
            "picked": {"days": len(days), "names": len(raw_cal), "days_not_covered": missing // 2}}


def put_back_earnings(uw=None, page: str = "") -> None:
    """Job ``earnings_put_back`` (#2873): the page the last Fetch replaced stands again."""
    from revenuechaser.module_earnings_radar import kept
    back = kept.put_back(EARNINGS_LATEST, page)
    if back is None:
        raise JobMessage(EARNINGS_KEPT_MOVED, counts={"put_back": False})
    raise JobMessage(f"The page of {back['last_sync'] or 'an earlier Fetch'} is back"
                     + (f", with {_companies(back['names'])}." if back["names"] else ".")
                     + (" The page it replaced is kept." if back["kept"] else ""), counts={"put_back": True})


def _companies(n: int) -> str:
    return "1 company" if n == 1 else f"{n} companies"


#: Why a kept page is not put back: another run kept or put back a page after the screen was read.
EARNINGS_KEPT_MOVED = "The kept pages changed since this screen was read, so nothing was put back. Open Fetch again."


def _fetch_calendar_range(start: date, end: date) -> tuple[list, dict]:
    """Served calendar events for [start, end], returning (events, raw_cal)."""
    return _fetch_calendar_days(_coerce_earnings_days(start, end))


def _no_cards_text(n_tickers: int, stats: dict | None) -> str:
    """Why a run with calendar events scored nothing (E23)."""
    stats = stats or {}
    if stats.get("filtered") and not stats.get("passed") and not stats.get("bypassed"):
        by_reason = stats.get("by_reason") or {}
        if set(by_reason) == {"no screener row"}:      # E2, #372: unknown liquidity, not a failed gate
            return f"No stored options liquidity row for any of the {n_tickers} calendar tickers; nothing was scored."
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(by_reason.items(), key=lambda kv: -kv[1]))
        return f"All {n_tickers} calendar tickers failed the filter gates ({reasons}); nothing was scored."
    return f"{n_tickers} calendar tickers could not be scored; see the dashboard log."


def _etf_quadrants() -> dict:
    """The sector funds' quadrants from the stored closes; ``{}`` when they cannot be read, and the cards stand without."""
    try:
        from revenuechaser.module_sector_rotation.engine import rotation_quadrant_map
        return rotation_quadrant_map()
    except Exception as e:
        logger.warning(f"Rotation engine failed: {e}")
        return {}


def run_earnings_range(uw=None, start: date | None = None, end: date | None = None,
                       dates=None) -> Path:
    """Run the earnings pipeline for a date range or a discrete day list, from the store only.

    Registered with ``requires_uw=False``: ``uw`` is the job queue's slot and is never used (#1860).
    """
    from revenuechaser.module_earnings_radar import kept
    days = _coerce_earnings_days(start, end, dates)
    run_at = time.time()   # one clock for the board stamp and the history header (ER-9, #372)
    _CALENDAR_SOURCES.clear()          # a patched calendar read leaves the slot empty, not the last run's
    if dates:
        events, raw_cal = _fetch_calendar_days(days)
        empty_msg = _no_events_text_days(days)
    else:
        events, raw_cal = _fetch_calendar_range(start, end if end is not None else start)
        empty_msg = _no_events_text(start, end if end is not None else start)
    calendar_sources = dict(_CALENDAR_SOURCES) or {"av": 0, "missing": 0, "av_as_of": None}
    if not events:
        message, hint = empty_msg
        standing = kept.said(EARNINGS_LATEST)["names"]
        if standing == 0:
            _write_empty_board(EARNINGS_LATEST, "Earnings Radar", message, hint)
        else:                          # a day without a report takes no company off the board (#2873)
            message += " The board was left as it was" + (f", with {_companies(standing)}." if standing else ".")
        raise JobMessage(message, counts=_earnings_counts(0, 0, {"calendar": calendar_sources}))

    tickers = list(dict.fromkeys(e["ticker"] for e in events))

    pipeline = EarningsPipeline(tickers, raw_cal, etf_quadrant_map=_etf_quadrants())
    # What the calendar read came from (E5a, #372): pairs the served calendar covers vs pairs it lacks.
    sources = getattr(pipeline, "input_sources", None)
    if isinstance(sources, dict):
        sources["calendar"] = calendar_sources
    cards = pipeline.run(use_preselect=True)

    from revenuechaser.module_earnings_radar.report import export_html

    nrc = _compute_nrc_results(cards)
    try:
        kept.keep(EARNINGS_LATEST)
    except OSError as exc:
        raise RuntimeError(f"The page on the board could not be kept ({exc}), so nothing was written.") from exc
    export_html(cards, events, nrc, filename=str(EARNINGS_LATEST.relative_to(OUTPUT_DIR)),
                filter_stats=pipeline._filter_stats, run_at=run_at, data_day=getattr(pipeline, "data_day", None))
    counts = _earnings_counts(len(tickers), len(cards), sources)
    if not cards:
        # E23: an empty table with a "done" job reads as a broken Fetch. Say why.
        raise JobMessage(_no_cards_text(len(tickers), pipeline._filter_stats), counts=counts)
    return {"path": EARNINGS_LATEST, "counts": counts}


def _earnings_record(session: date) -> tuple[dict, list[dict], dict, dict]:
    """``record.write``'s arguments for ``session``, scored and not written."""
    from revenuechaser.module_earnings_radar import record

    days, read_from = record.window(session), record.builds()
    _CALENDAR_SOURCES.clear()
    _, raw_cal = _fetch_calendar_days(days)
    calendar_sources = dict(_CALENDAR_SOURCES)
    if not raw_cal:
        raise RuntimeError(f"Nothing was recorded: the stored calendar has no report from {days[0]} to {days[-1]}.")
    # One pipeline a session of the window, plus one for the reports whose own day lies outside it: only one run's cards,
    # each with a year of bars, are held, and the gates' cap counts a day's names.
    groups: dict[str, list[str]] = {}
    for ticker, event in sorted(raw_cal.items()):
        groups.setdefault(event["earnings_date"].isoformat() if event["earnings_date"] in days else "other", []).append(ticker)
    quadrants, base, rows, runs = _etf_quadrants(), record.stamp(session, _freeze_run_id()), [], {}
    for day, tickers in sorted(groups.items()):
        pipeline = EarningsPipeline(tickers, raw_cal, etf_quadrant_map=quadrants)
        cards = pipeline.run(score_all=True)
        rows += record.rows_of_cards(cards, base)
        runs[day] = {"names": len(tickers), "not_scored": sorted(set(tickers) - {c.ticker for c in cards}),
                     "input_sources": pipeline.input_sources,
                     "filters": {k: v for k, v in pipeline._filter_stats.items() if k != "excluded"}}
    problem = record.problem(runs)
    if problem:
        raise RuntimeError(f"Nothing was recorded: {problem}.")
    return base, rows, {"window": [d.isoformat() for d in days], "calendar": calendar_sources, "days": runs}, read_from


def run_earnings_record(uw=None) -> dict:
    """The Earnings Radar's daily record (avo, 27 Dec 2026): the board's own scoring of the reports around the latest complete
    session, written to ``earnings_rule_record`` and nowhere else. The board's page is not read or written.

    Fails, and writes nothing, in the US session (a card then has no bars for a report of today), before the session's prices
    are stored, when a store answered for no company and when too many could not be scored; a later run completes the day. ``uw`` is unused: no provider is asked.
    """
    from revenuechaser.module_earnings_radar import record

    def gate() -> tuple[date | None, str | None]:
        session, problem = ledger.session_gate()
        if not problem and calendar.in_us_session_window():
            problem = "the New York session is open"
        return session, problem or ledger.spy_anchor_problem(session)

    session, problem = gate()
    if problem:
        raise RuntimeError(f"Nothing was recorded: {problem}.")
    if record.stands(session):
        raise JobMessage(f"The record of {session} stands already.", counts={"session": session.isoformat(), "recorded": 0})
    base, rows, about, read_from = _earnings_record(session)
    if gate() != (session, None):
        raise RuntimeError("Nothing was recorded: the New York session opened or closed during the run.")
    recorded = record.write(base, rows, about, read_from)
    ledger.add_note(f"Recorded {_companies(recorded)} for {session}.")
    return {"counts": {"session": session.isoformat(), "recorded": recorded,
                       "calendar_tickers": sum(run["names"] for run in about["days"].values())}}


def _earnings_counts(n_tickers: int, n_cards: int, sources) -> dict:
    """The Fetch's job-record counts (``ops.job_runs2.counts``): how many calendar names and cards, and the run's
    ``input_sources`` (calendar: served pairs / missing pairs, ``av_as_of``), which before this lived only on the pipeline
    object and were lost when the job ended (#1983 follow-up)."""
    return {"calendar_tickers": n_tickers, "cards": n_cards,
            "input_sources": dict(sources) if isinstance(sources, dict) else None}


def run_rotation_latest(uw: UWClient, benchmark: str = "SPY", start: str = None,
                        end: str = None) -> Path:
    from revenuechaser.module_sector_rotation.engine import (
        RotationEngine, fetch_all_holdings, sector_etf_trees,
    )
    from revenuechaser.module_sector_rotation.report import export_rotation_dashboard
    from revenuechaser.module_sector_rotation import engine as rotation_engine, store as rotation_store

    kept, notes = None, []
    short, stale = [], None
    if start or end:
        # Range fetch: reconstruct snapshots for every week in [start, end].
        from datetime import date as _date
        e = _date.fromisoformat(end) if end else calendar.today_ny()   # New York's date, not the box's (04.1-F4)
        if start:
            s = _date.fromisoformat(start)
            if e < s:  # picker sent the ends the other way round
                s, e = e, s
        else:
            # Open start: run from the earliest stored date. With an empty store
            # the fallback must not overshoot ``end`` (defaulting to today would
            # silently widen an end-bounded request past what was asked for).
            dates = rotation_store.list_snapshot_dates()
            s = _date.fromisoformat(dates[0]) if dates else e
            s = min(s, e)
        backfill = rotation_store.backfill_weekly(uw, s, e)
        # Days the backfill refused to write (D01 short of SPY for them) go in the
        # job message, so a gap in the trail is explained instead of looking like a quiet week.
        backfill_note = getattr(backfill, "message", lambda: "")()
        if backfill_note:
            notes.append(backfill_note)
        # Load only the requested window (loading every stored date made the range picker a no-op),
        # then keep each ticker's newest row in it: one map row per ETF, and the header shows the
        # newest date (DF66). The trail page shows the weeks.
        snapshots = _latest_per_ticker(_load_rotation_snapshots(s, e))
        if not snapshots:
            # Nothing stored in the window: as for an empty live pull (ROT-5), a board that exists keeps its last
            # render instead of an empty map, and the job says why (05.2-F2).
            if ROTATION_LATEST.exists():
                what = "the board was not rewritten (it keeps its last render)"
            else:
                export_rotation_dashboard([], filename=str(ROTATION_LATEST.relative_to(OUTPUT_DIR)), uw=uw,
                                          benchmark=benchmark, provider_health=_uw_health(uw))
                what = "the board shows its empty state"
            raise JobMessage(" ".join(notes + [
                f"No rotation snapshot is stored from {s.isoformat()} to {e.isoformat()}; {what}."]))
    else:
        backfill_note = ""
        # M-ROT-2: D01 weekly closes (no UW candle), dated by the session they end on (#283).
        engine = RotationEngine(uw, benchmark=benchmark)
        snapshots = engine.process_all()
        if not snapshots:
            return _rotation_empty_fetch(uw, benchmark)
        short = list(getattr(engine, "too_short", None) or [])
        stale = getattr(engine, "stale", None)
        early = stale or ("an intraday run (the US session is open)" if getattr(engine, "intraday", False) else None)
        # ROT-5: a symbol with no series is missing. A thinner pull must not replace a session snapshot that covers
        # more ETFs (since A1 the other points would not move, but the missing ETF's row would be lost). #283: a run that is not a
        # complete session (intraday, or D01 short of the session) never replaces a stored one at least as wide.
        # The stored rows are shown and kept; the job says why. Too-short symbols are a warning, never missing.
        missing = _rotation_missing(snapshots, short)
        stored = _stored_session_snapshot(snapshots, same_width=bool(early)) if (missing or early) else []
        if stored:
            why = "; ".join(filter(None, [
                f"{len(missing)} of {len(missing) + len(snapshots)} rotation ETFs are missing from the live RRG "
                f"pull (no stored series up to the session): {', '.join(missing)}" if missing else "",
                f"this run is not a complete session ({early})" if early else ""]))
            kept = (f"{why}; kept the stored snapshot of the {stored[0].as_of_date.isoformat()} session "
                    f"({len(stored)} ETFs)")
            notes.append(f"{kept}.")
            snapshots, stale = stored, None
        else:
            day = getattr(snapshots[0], "as_of_date", None)
            rotation_store.save_snapshot(snapshots, as_of=day, benchmark=benchmark)
            if missing:
                notes.append(f"{len(missing)} of {len(missing) + len(snapshots)} rotation ETFs are missing from the "
                             f"live RRG pull (no stored series up to the session): {', '.join(missing)}. Saved without "
                             "them.")
            if stale:
                notes.append(f"{stale}.")
        if short:
            notes.append(f"{len(short)} rotation symbol(s) have under {rotation_engine.MIN_WEEKS} weeks of stored "
                         f"daily bars and are left off the map until their history grows: {', '.join(short)}.")
    # Embed holdings so the served map is self-contained (expandable rows work
    # even if the holdings route is unavailable / server is stale). Theme rows
    # only (ROT-4): sector rows expand to the sector -> industry tree
    # (cap-weighted, from the shared universe) rather than a 10-name ETF snapshot.
    holdings = fetch_all_holdings(uw, snapshots) if snapshots else {}
    # The holdings view reads these RS rows (#642 PR 5: the Fetch stores them now that the holdings job is gone).
    # An ETF the Fetch priced none for keeps what it stored.
    for etf, rows in holdings.items():
        rotation_store.save_holdings_cache(etf, rows)
    sector_holdings = sector_etf_trees() if snapshots else {}
    health = _uw_health(uw)
    html_path = export_rotation_dashboard(snapshots, filename=str(ROTATION_LATEST.relative_to(OUTPUT_DIR)),
                                          uw=uw, benchmark=benchmark, holdings=holdings,
                                          sector_holdings=sector_holdings,
                                          provider_health=health)
    if notes:
        raise JobMessage(" ".join(notes))
    return html_path


def _rotation_missing(snapshots, short=()) -> list[str]:
    """Map ETFs the live pull did not return, in universe order; the too-short ones (a warning) are not, and neither are
    the macro series, which are never on the map (B1)."""
    from revenuechaser.module_sector_rotation.engine import rrg_tickers
    got = {s.ticker for s in snapshots}
    return [t for t in rrg_tickers() if t not in got and t not in short]


def _stored_session_snapshot(snapshots, same_width: bool = False) -> list:
    """The stored snapshot of the live pull's session when it holds every ETF the pull returned and more, else ``[]``.
    With ``same_width`` (a run that is not a complete session) one holding exactly the same ETFs qualifies too.

    A complete stored snapshot always qualifies. So does one that lacks only ETFs this pull lacks too: an ETF whose
    series is short on every run must not make every stored session replaceable by a thinner pull."""
    from revenuechaser.module_sector_rotation import store as rotation_store
    from revenuechaser.module_sector_rotation.report import _rows_to_snapshots
    day = getattr(snapshots[0], "as_of_date", None)
    if day is None:
        return []
    from revenuechaser.module_sector_rotation.universe import MACRO_SERIES
    # a row stored before B1 may hold a macro series, which a pull never returns any more: not an ETF the pull lacks
    rows = [r for r in (rotation_store.load_snapshot(day) or {}).get("etfs") or [] if r.get("ticker") not in MACRO_SERIES]
    stored, live = {r.get("ticker") for r in rows}, {s.ticker for s in snapshots}
    return _rows_to_snapshots(rows) if rows and (stored > live or (same_width and stored >= live)) else []


def _rotation_empty_fetch(uw, benchmark) -> Path:
    """A live Fetch whose RRG pull returned no ETF (ROT-5): the board is not blanked.

    The board file stays as it is; only a first run, with no board yet, writes the empty map. The job says so."""
    from revenuechaser.module_sector_rotation.report import export_rotation_dashboard
    health = _uw_health(uw)
    if ROTATION_LATEST.exists():
        what = "the board was not rewritten (it keeps its last render)"
    else:
        export_rotation_dashboard([], filename=str(ROTATION_LATEST.relative_to(OUTPUT_DIR)), uw=uw,
                                  benchmark=benchmark, provider_health=health)
        what = "the board shows its empty state"
    raise JobMessage(" ".join(filter(None, [
        _provider_gap_text(uw), f"The live RRG pull returned no ETF; {what}."])))


def _latest_per_ticker(snapshots) -> list:
    """Each ticker's newest snapshot, in first-seen order (DF66)."""
    newest: dict = {}
    for snap in snapshots:
        cur = newest.get(snap.ticker)
        if cur is None or snap.as_of_date >= cur.as_of_date:
            newest[snap.ticker] = snap
    return list(newest.values())


def _load_rotation_snapshots(start: date = None, end: date = None):
    """Stored rotation snapshots as ETFRotationSnapshot objects.

    With ``start``/``end`` only that window is loaded (one query), which is what
    the range picker asks for. Without them every stored date is returned.
    """
    from revenuechaser.module_sector_rotation import store as rotation_store
    from revenuechaser.module_sector_rotation.report import _rows_to_snapshots
    out = []
    if start is not None or end is not None:
        dates = rotation_store.list_snapshot_dates()
        lo = start.isoformat() if start else (dates[0] if dates else "")
        hi = end.isoformat() if end else (dates[-1] if dates else "")
        for _, rows in sorted(rotation_store.load_range(
                date.fromisoformat(lo), date.fromisoformat(hi)).items()):
            out.extend(_rows_to_snapshots(rows))
        return out
    for d in rotation_store.list_snapshot_dates():
        snap = rotation_store.load_snapshot(date.fromisoformat(d))
        if snap:
            out.extend(_rows_to_snapshots(snap.get("etfs", [])))
    return out


_MF_WINDOW, _MF_TOP_N = 21, 10           # the Money Flow leaderboard: 21-day window, top 10 per side


def run_money_flow_latest(uw: UWClient, days: int = 30) -> Path:
    """Compute the 21-day money-flow leaderboard (top 10) and cache to JSON."""
    import json
    from datetime import datetime
    from revenuechaser.module_sector_rotation.money_flow import compute_money_flow

    result = compute_money_flow(days=days, window=_MF_WINDOW, top_n=_MF_TOP_N)
    partial = bool(result.get("partial"))
    empty = not (result.get("inflows") or result.get("outflows"))
    try:
        prev = json.loads(MONEY_FLOW_LATEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    shown = bool(prev.get("inflows") or prev.get("outflows"))
    prev_when = prev.get("as_of") or prev.get("generated_at") or "the last run"
    missing = result.get("missing") or []
    why = ("Money flow came back empty (no stored daily bars to rank)" if empty else
           f"Money flow is partial ({len(missing)} ETF(s) with no stored daily bars up to the session: "
           f"{', '.join(missing)})")
    # An empty pull never replaces a board file with rows, and a partial one never replaces a whole one (PL2, #166).
    if (empty or partial) and shown and (empty or not prev.get("partial")):
        raise JobMessage(f"{why}; kept the stored leaderboard from {prev_when}.")
    result["generated_at"] = datetime.now().isoformat()
    _write_output("sector_rotation", json.dumps(result, indent=2), "latest", ext="json")
    if partial:
        raise JobMessage(f"{why}; saved flagged on the board.")
    return MONEY_FLOW_LATEST


def run_sec_13f_latest(uw: UWClient | None = None, notice: str | None = None,
                       provider_health: dict | None = None, capture: dict | None = None) -> Path:
    """Render the SEC 13F total-ownership dashboard from cached totals.

    No API calls — reads the board file's totals, the meta and the snapshot inputs from the stores: shares
    outstanding (the shared reader, #646), FINRA short interest (#576), quarter-end prices from D01, split factors
    and filer breaks (``enrich.load_inputs``). The Fetch renders through here too, so a Refresh shows the numbers
    the Fetch showed. The board banner comes from ``provider_health`` (or ``uw.health()`` when a client is
    passed), and ``notice`` adds a one-line note (e.g. "names were not refreshed"). ``capture`` (the Fetch only)
    receives the totals, meta and inputs (under ``enrichment``) the board was rendered from, for the result
    history (#375).
    """
    from revenuechaser.module_sec_13f import engine as sec_13f
    from revenuechaser.module_sec_13f.enrich import load_inputs
    from revenuechaser.module_sec_13f.report import export_sec13f_dashboard
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f import store as board_store

    stamp = None                                  # the build and day the totals below are of, when the file has them
    try:
        # The board's own file (#732): brought up to the live ownership build once a build or a day, then read.
        totals, breaks, written = board_store.sync()
        if written:
            logger.info("13F board file updated from the ownership build")
        stamp = board_store.stored_stamp()
    except Exception as exc:                      # noqa: BLE001 - the board still renders from the builder
        logger.exception("13F board file was not updated")
        notice = "; ".join(n for n in (notice, f"13F board file not updated: {type(exc).__name__}") if n)
        totals, breaks = sec_13f.load_totals(), None
    # The unmapped-CUSIP note is the store's (``_13f_coverage_note``), so a store-only Refresh says it too (#77).
    coverage = _13f_coverage_note()
    if coverage and coverage not in (notice or ""):
        notice = "; ".join(n for n in (notice, coverage) if n)
    if capture is not None:
        capture["totals"] = totals
    if not totals:
        # Say so on the board instead of leaving the old (or no) file behind.
        _write_empty_board(
            SEC_13F_LATEST, "SEC 13F", "No 13F ownership totals are stored yet.",
            "Press Fetch to download and ingest the newest SEC Form 13F data set.")
        from revenuechaser.core.reporting_common import drop_board_data
        # K10 + the v2 envelope: the rows go with the rows' file (#429), and so does the door's copy of them.
        drop_board_data(SEC_13F_LATEST)
        raise JobMessage("No 13F totals stored yet — press Fetch to ingest the SEC data set.")
    # What ``sync`` read is what the page shows: the totals and breaks are not read again (#2694).
    meta = sec_13f.load_sec13f_meta(totals)
    enrichment = load_inputs(totals, breaks)
    if capture is not None:
        capture.update(meta=meta, enrichment=enrichment)
    export_sec13f_dashboard(totals, meta, enrichment,
                            filename="sec_13f_latest.html",
                            provider_health=provider_health or _uw_health(uw) or _sec13f_health(),
                            notice=notice, stamp=stamp)
    if stamp is not None:
        try:
            board_store.mark_drawn(stamp)
        except Exception:                         # noqa: BLE001 - the page is written; the next load draws it once more
            logger.exception("13F board file: the page's stamp was not written")
    # The splits the Investors and ETFs tabs need, read here so the first one opened does not wait for them (#3036).
    settled = sorted({p for periods in totals.values() for p in periods} - ownership.sec13f_open_periods())
    ownership.keep_splits(settled[-2:])
    return SEC_13F_LATEST


#: One 13F draw at a time in this process, a job's or a page load's (``app/dashboard``): two at once ran the dashboard
#: out of memory on 23 Dec 2026, and would mix the files of two runs.
SEC13F_DRAW = threading.Lock()


def _sec13f_busy_message() -> str:
    """The message a refused 13F job ends with: another Fetch, rebuild or map holds the family's lock (#26)."""
    pid = dict(job_lock.holders()).get("sec_13f", 0)
    who = f" (pid {pid})" if pid else ""
    return f"A 13F job is already running{who}; nothing was written."


def build_sec13f(uw: UWClient | None = None) -> Path:
    """The 13F Fetch: render from the stores.

    The numbers themselves are the builder's since G9 (``rcdata/build/ownership``, read through
    ``engine.load_totals``), and the names and sectors the spine's (``engine.load_sec13f_meta``), so the Fetch asks
    no provider for anything.

    One 13F job at a time (#26): a second one refuses with a ``JobMessage`` and writes nothing.
    """
    with job_lock.acquire("sec_13f", wait=0) as got:
        if not got:
            raise JobMessage(_sec13f_busy_message())
        if not SEC13F_DRAW.acquire(blocking=False):
            raise JobMessage("A page load is drawing the 13F board already; this run wrote nothing.")
        try:
            return _build_sec13f(uw)
        finally:
            SEC13F_DRAW.release()


def _build_sec13f(uw: UWClient | None = None) -> Path:
    """The Fetch's work, once ``build_sec13f`` holds the ``"sec_13f"`` lock."""
    coverage = _13f_coverage_note()

    note = coverage
    path = _render_13f(None, note)

    if note:
        raise JobMessage(note)
    return path


def _13f_coverage_note() -> str | None:
    """One line on the CUSIPs the newest stored quarter could not name, or None; store read only.

    The builder records this per period (``sec13f_periods``: ``coverage``, the share of long-equity value it named
    a ticker, and ``unmapped_cusips``), so the board says the same thing it said when the retired derive counted
    them itself (DF89). None when the read fails: a coverage note must never fail the job.
    """
    from revenuechaser.rcdata import read as rcread
    try:
        periods = rcread.periods_13f()
    except Exception as exc:  # noqa: BLE001 - a coverage note must never fail the job
        logger.warning("13F coverage note failed: %s", exc)
        return None
    if not periods:
        return None
    last = periods[-1]
    unmapped, coverage = last.get("unmapped_cusips"), last.get("coverage")
    if not unmapped:
        return None
    note = (f"13F {last['period']}: {unmapped:,} CUSIP(s) have no ticker, "
            f"{(1 - coverage) * 100:.1f}% of the quarter's value is not on the board."
            if coverage is not None else
            f"13F {last['period']}: {unmapped:,} CUSIP(s) have no ticker.")
    logger.warning("13F coverage: %s", note)
    return note


#: The builder datasets that still call SEC EDGAR for the 13F board (since G9 the board itself calls nothing).
SEC13F_SOURCES = ("sec/13f", "sec/13f_sets_listed")


def _sec13f_health() -> dict | None:
    """The 13F board's SEC EDGAR banner (#299): the newest builder check of each source, one count each.

    A source whose newest check ``failed`` counts as a failed call, with its date and note as the example, so a
    failed SEC fetch shows on the board until a later run of that dataset succeeds. None when the ops state
    cannot be read: a banner must never break a render.
    """
    from revenuechaser.core.providers.result import ProviderHealth
    from revenuechaser.rcdata import ops
    health = ProviderHealth("SEC EDGAR")
    try:
        checks = [(ds, ops.read_latest_check(ds)) for ds in SEC13F_SOURCES]
    except Exception as exc:  # noqa: BLE001 - a banner must never break a render
        logger.warning("13F builder health not read: %s", exc)
        return None
    for ds, check in checks:
        if check:
            failed = check.get("result") == "failed"
            why = f"{check.get('checked_on')}: {(check.get('note') or 'build failed')[:200]}"
            health.call(why if failed else None, endpoint=ds)
    return health.health()


def _render_13f(health: dict | None, note: str | None, capture: dict | None = None) -> Path:
    """Render the board with the best-effort UW banner (``health``) and ``note``."""
    try:
        return run_sec_13f_latest(None, notice=note, provider_health=health, capture=capture)
    except JobMessage as exc:
        # No totals at all: the empty board was written, and the job keeps the reason (AGENTS.md "A run that finds
        # nothing must say so"; 04.1-F2). The coverage note, when there is one, follows it.
        raise JobMessage(" ".join(filter(None, [exc.message, note])), counts=exc.counts) from None


def spxgamma_latest() -> dict | None:
    """The SPX board's latest pointer: the manifest of the newest day it shows (``spx_meta``)."""
    from revenuechaser.module_spx_gamma import store as spx_store
    return spx_store.latest()


# The SPX report the last Fetch or calendar click built, so the board shows the clicked day. Kept in
# this process only: a restart, or a Refresh, puts the board back on the newest day (the latest pointer).
_SPX_VIEW: Path | None = None


def spxgamma_view_report() -> Path | None:
    """The report the board shows instead of ``latest.json``'s, or None for the newest day."""
    return _SPX_VIEW


# The builder datasets the SPX Gamma board reads (PR 3): its Fetch asks the builder for both and renders at once with
# what is stored (decision A4), never waiting on them.
SPX_BUILDER_DATASETS = ("thetadata/spx_chain", "market_series")   # #2014 step 1.9: the chain, not UW
#: The chain is asked for as the schedule asks (fetch and Parquet, no build), so the quarter-hour storage fetch takes
#: it. A whole request waits for the options build at 06:30 Amsterdam, blocks the evening's own request while it waits
#: (``enqueue_once``), and then asks at 00:30 New York, when ThetaData had "no data" for the day before (22, 23 and
#: 24 Dec 2026, #2811).
#: ``market_series`` stays whole: its builds of 00:25 and 09:25 take it.
SPX_BUILDER_PARAMS = {"thetadata/spx_chain": {"no_duckdb": True}}
SPX_REQUESTED_BY = "spx_gamma"


def spx_builder_request() -> dict:
    """Queue one build of each dataset the board reads (``ops.enqueue_once``: one already queued or running adds
    nothing); the first step of an accepted SPX Gamma Fetch's job, so a refused Fetch queues nothing and no route
    lock is held while ``ops.sqlite`` is written. What each got goes on the board. A locked or broken ``ops.sqlite``
    is a note, never a failed Fetch (D1: the board only puts requests into the queue)."""
    from revenuechaser.core.calendar import now_ny
    from revenuechaser.rcdata import ops

    datasets: dict[str, str] = {}
    for name in SPX_BUILDER_DATASETS:
        try:
            rid = ops.enqueue_once(name, SPX_BUILDER_PARAMS.get(name), by=SPX_REQUESTED_BY)
            datasets[name] = "queued" if rid is not None else "already queued"
        except Exception as exc:  # noqa: BLE001 - the board renders what is stored either way
            logger.warning("spx gamma: builder request for %s not queued: %s", name, exc)
            datasets[name] = f"not queued ({type(exc).__name__}: {exc})"[:200]
    return {"requested_at": f"{now_ny():%Y-%m-%d %H:%M} New York", "datasets": datasets}


def run_spxgamma(uw, asof_date: str, force: bool = False) -> Path | None:
    """Run the SPX Option Position Map for one as-of date, from the stored ThetaData chain (#2014 step 1.9).

    No provider is called (registered ``requires_uw=False``; ``uw`` is None).
    A stored past day is rebuilt from disk with no network; ``force`` refetches it (#179 D5).
    It first asks the builder for the board's two datasets (PR 3, :func:`spx_builder_request`); the board says so.
    """
    global _SPX_VIEW
    from revenuechaser.module_spx_gamma.run import run as spx_run

    out = spx_run(asof_date, uw=uw, force=force, builder_request=spx_builder_request())
    _SPX_VIEW = (out or {}).get("paths", {}).get("report_html")
    return _SPX_VIEW


def run_spxgamma_stored(uw, asof_date: str) -> Path:
    """Rebuild a stored past SPX day from disk (#179 D5): no UW client, so no auth probe either.

    Registered with ``requires_uw=False``; the route sends a date here only when
    ``serves_from_disk`` holds. ``refresh`` reads the stored day and never writes it.
    """
    global _SPX_VIEW
    from revenuechaser.module_spx_gamma.run import refresh

    out = refresh(asof_date, builder_request=spx_builder_request())
    _SPX_VIEW = out["paths"]["report_html"]
    return _SPX_VIEW


def run_spxgamma_history(uw, start: str, end: str, max_calls: int | None = None,
                         sleep_s: float | None = None) -> dict:
    """Pull past SPX Gamma sessions in ``[start, end]`` into the raw day folders (D1, the 2-year history pull).

    Only raw days are written (``origin: history_pull``); the board, the latest pointer, the GEX record and the Brier
    record are untouched. The returned ``counts`` (without the answer shapes, a few failures) go into the run's
    ``job_runs`` row; the run's file under ``history_pull/`` has them all.
    """
    from revenuechaser.module_spx_gamma import history_pull

    options = {k: v for k, v in (("max_calls", max_calls), ("sleep_s", sleep_s)) if v is not None}
    result = history_pull.pull_history(uw, start, end, **options)
    return {"counts": history_pull.row_counts(result["counts"])}


def run_spxgamma_cached() -> Path | None:
    """Refresh for SPX Gamma: rebuild the newest stored day from disk, zero network.

    Returns the rebuilt report, or None when no raw day is stored (a Fetch is needed first).
    """
    global _SPX_VIEW
    from revenuechaser.module_spx_gamma.run import refresh

    out = refresh()
    _SPX_VIEW = None
    return out["paths"]["report_html"] if out else None


def _remember_quick_ticker(ticker: str, generated_at: str | None = None) -> None:
    """Cache the ticker + render date for the Financials tab in .cache/.

    State is a per-module JSON file (clearable, regenerable) — the view
    recomputes from .store on Refresh (no network) whenever the raw payload
    for the ticker is there. ``generated_at`` is the UTC stamp of the render
    that produced the current artifact and is always surfaced in the UI.
    """
    from datetime import datetime, timezone
    if generated_at is None:
        generated_at = datetime.now(timezone.utc).isoformat()
    from revenuechaser.core.reporting_common import write_artifact
    write_artifact(QUICK_STATE, json.dumps({
        "ticker": ticker.upper(),
        "generated_at": generated_at,
    }))


def _last_quick_ticker() -> str:
    try:
        state = json.loads(QUICK_STATE.read_text(encoding="utf-8"))
        return state.get("ticker") or "AAPL"
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return "AAPL"


def _quick_state() -> dict:
    """Last rendered ticker + generated_at (UTC) — or empty dict when absent."""
    try:
        state = json.loads(QUICK_STATE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _copy_quick_artifact(html: str) -> bool:
    """Copy a freshly rendered report to the stable .cache artifact."""
    import shutil
    p = Path(html)
    if not p.exists():
        return False
    QUICK_LATEST.parent.mkdir(parents=True, exist_ok=True)
    if p.resolve() != QUICK_LATEST.resolve():
        shutil.copy(p, QUICK_LATEST)
    return True


def run_quick(uw, ticker: str) -> Path:
    """Run Fin Research for one ticker — Quick Remarks (ticker_scores) + Fin Model (DCF/3-stmt/comps/credit/sensitivity).

    No provider call at all since #645 (``uw`` ignored, no key of any kind required): the statements come from the
    fundamentals serving layer, the market figures from the prices store, the peers' multiples from both, and a
    name the layer holds no annual year with revenue for gets no model. Recomputes the report into .cache.
    """
    from revenuechaser.module_financials.run import run as fm_run

    # The dashboard keeps one report (financials_latest.html); per-ticker files are the CLI's (#173 D5).
    modules = ["dcf", "3stmt", "comps", "credit", "sensitivity"]
    # The page is overwritten in place, so the old ticker's state goes first: a crash before the new state is
    # written leaves no state, which a Refresh reads as nobody's page, never the old ticker's (#2432 P-app-B5).
    QUICK_STATE.unlink(missing_ok=True)
    res = fm_run(ticker, modules=modules, output="html", report_path=QUICK_LATEST)
    if _copy_quick_artifact(res["paths"].get("html") or ""):
        _remember_quick_ticker(ticker)
    return QUICK_LATEST


def run_quick_cached(uw=None, ticker: str | None = None) -> Path | None:
    """Store-only Financials render: the last report file, never a re-derive and never the network.

    The statements and the payload a re-derive read lived in the old store (``vendor_financials``,
    ``ticker_payload_cache``) and went with it (#860), so a Refresh serves the report the last Fetch wrote, or None
    (an empty state) when there is none or another ticker is asked for.
    """
    # No state file means no known ticker: the page on disk is nobody's, not AAPL's (#2432 P-app-B5).
    if ticker is not None and ticker.upper() != _quick_state().get("ticker"):
        QUICK_LATEST.unlink(missing_ok=True)
        return None
    return QUICK_LATEST if QUICK_LATEST.exists() else None


def _ag_header_path() -> Path:
    """The last AG Fetch's header (``engine.fetch_header``), beside the page; written only by a Fetch."""
    return Path(ASYMMETRIC_GROWTH_LATEST).with_name("asymmetric_growth_fetch_header.json")


def run_asymmetric_growth(uw, refresh_universe: bool = False, no_fetch: bool = False) -> Path:
    """Run the Asymmetric Growth Hunter scan (US-listed, all caps, stored SEC EDGAR figures and prices-store bars).

    ``refresh_universe=True`` re-fetches the shared ticker universe first;
    ``no_fetch=True`` (a Refresh) renders the last Fetch's stored cards (``engine.stored_result``), no scoring.
    """
    import json
    from revenuechaser.module_asymmetric_growth.engine import run_asymmetric_growth_hunter
    from revenuechaser.module_asymmetric_growth.report import (board_payload, payload_cards,
                                                                 render_asymmetric_growth_hunter_html)
    from revenuechaser.module_asymmetric_growth import v2_split
    from revenuechaser.module_asymmetric_growth.v2_layout import layout as ag_layout
    from revenuechaser.core import ticker_store
    from revenuechaser.core.reporting_common import write_board

    from revenuechaser.module_asymmetric_growth.engine import stored_result

    # One id per Fetch (jobs.py:97): its freeze.
    run = None if no_fetch else _freeze_run_id()
    # A Refresh shows the last Fetch read back from the store and never re-scores (S5, Common K4 #383 R1).
    # The Fetch's header (date, prices session, funnel) rides beside the stored rows, so a Refresh keeps it (F3).
    if no_fetch:
        try:
            header = json.loads(_ag_header_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            header = None
        result = stored_result(header)
    else:
        read_from = board_record.builds()
        result = run_asymmetric_growth_hunter(uw, refresh_universe=refresh_universe, no_fetch=False, run_id=run)
    _write_output("asymmetric_growth", json.dumps(result, ensure_ascii=False, default=str), "latest", ext="json")
    # The page and its cards (S7, K10 #383 C6a): the cards go to the gzip payload file next to the page.
    ag_payload = board_payload(result)
    # The payload is packed (#1815); the Dashboard widget's part (#1788) and the v2 view read the cards unpacked.
    cards = payload_cards(ag_payload)
    view, detail = v2_split.split(ag_payload, cards)    # the v2 envelope's default view; the payload file stays whole
    write_board(ASYMMETRIC_GROWTH_LATEST, render_asymmetric_growth_hunter_html(result),
                ag_payload, asof=_run_asof(result),
                extras={**v2_widget_parts.asymmetric_growth({"cards": cards}), **v2_split.head_part(result), **detail},
                envelope_data=view, layout=ag_layout())
    if not no_fetch:
        board_alerts.after_run("module_asymmetric_growth", result, cards, _run_asof(result))
        # Only a Fetch rewrites the durable per-ticker table; a Refresh renders and leaves it alone (#145 D5).
        ticker_store.write_from_cards(result["cards"], result.get("asof"))
        from revenuechaser.core.reporting_common import write_artifact
        from revenuechaser.module_asymmetric_growth.engine import fetch_header
        write_artifact(_ag_header_path(), json.dumps(fetch_header(result), ensure_ascii=False, default=str))
        # Last step of a Fetch, after the board files are written. A Refresh (no_fetch) never freezes.
        # The outcome is a job note (core.ledger), not a JobMessage: ``run_universe_refresh`` still has
        # two boards to run. A freeze *error* propagates, so the job shows it.
        from revenuechaser.module_asymmetric_growth import freeze as ag_freeze
        ag_freeze.freeze_result(result, run_id=run)
        _record_day("ag_record", "Asymmetric Growth daily record", ticker_store.rows_from_cards(result["cards"]), result,
                    ag_freeze.model_version(), read_from)
    return ASYMMETRIC_GROWTH_LATEST


def _record_day(table: str, label: str, rows: list[dict] | None, payload: dict, rule_version: str, read_from: dict) -> None:
    """The board's own figures of the session, in its own file (#3019). A refused day is a job note, like a freeze's."""
    dropped = (payload.get("data_quality") or {}).get("dropped") or {}
    failed = sum(int(n or 0) for n in (dropped.get("compute_error"), dropped.get("edgar_fetch_failed"),
                                       (payload.get("summary") or {}).get("score_errors"),
                                       *(s["count"] for s in payload.get("funnel_steps") or () if s.get("key") == "fetch_failed")))
    board_record.write(table, label, rows or [], payload, failed=failed, rule_version=rule_version, read_from=read_from,
                       run_id=_freeze_run_id())


def _end_empty_fetch(payload: dict, no_fetch: bool) -> None:
    """A Fetch that scored nothing says why (AGENTS.md §2) instead of ending "done" without a word (#145).

    Only a Fetch is a job. A Refresh is a GET with no job to carry a message; its board already shows the reason.
    The board is written before this raises, so the empty state is on disk either way.
    """
    if payload.get("no_data") and not no_fetch:
        raise JobMessage(str(payload.get("no_data_message") or "No data."))


def run_swing(uw, refresh_universe: bool = False, no_fetch: bool = False) -> Path:
    """Run the Swing Screener (broad US scan, Minervini/Weinstein/Qullamaggie).

    Reads the prices store's daily bars and the spine's names; no yfinance call at all (#645, Swing review F1), and
    ``uw`` is unused here (options flow is manual-review). Writes the
    structured JSON payload, the HTML board and its rows file (K10, #383 R3).
    ``refresh_universe=True`` re-fetches the shared ticker universe first;
    ``no_fetch=True`` (model-only) runs purely from cached per-ticker data.
    """
    from revenuechaser.module_swing_potential.pipeline import run_scan, save_payload
    from revenuechaser.module_swing_potential import v2_split
    from revenuechaser.module_swing_potential.report import render_swing_board
    from revenuechaser.module_swing_potential.v2_layout import layout as swing_layout

    scored: dict = {}                     # the rows a Fetch stored, for the day's record
    read_from = {} if no_fetch else board_record.builds()
    payload = run_scan(uw, refresh_universe=refresh_universe, no_fetch=no_fetch, rows_sink=scored)
    save_payload(payload)
    html, data = render_swing_board(payload)
    view, rules = v2_split.split(data, payload.get(v2_split.RECLAIMS))   # v2's default view; v1's file stays whole
    _write_board(SWING_LATEST, html, data, asof=_run_asof(payload), parts=v2_widget_parts.swing,
                 extras={**_price_parts(), **v2_split.head_part(payload), **rules}, envelope_data=view,
                 layout=swing_layout(v2_split.RECLAIMS in payload))
    if not no_fetch:                      # last step of a Fetch; a Refresh never freezes (see AG above)
        board_alerts.after_run("module_swing_potential", payload, (data or {}).get("rows"), _run_asof(payload))
        from revenuechaser.module_swing_potential import freeze as swing_freeze
        swing_freeze.freeze_payload(payload, run_id=_freeze_run_id())
        _record_day("swing_record", "Swing daily record", scored.get("scores"), payload, swing_freeze.model_version(payload),
                    read_from)
    _end_empty_fetch(payload, no_fetch)
    return SWING_LATEST


PRICES_OUTAGE = "Many names have no price on this session, so the list is short. Run it again after the next prices build."


def run_lifecycle(uw=None) -> Path:
    """The Lifecycle board (#65): one scan of the stored prices and statements. ``uw`` is unused: no provider is asked."""
    from revenuechaser.module_lifecycle import build, freeze

    path, payload = build.run()
    freeze.freeze_payload(payload, run_id=_freeze_run_id())       # every press scans the store anew, so each may freeze
    _end_empty_fetch(payload, no_fetch=False)
    if payload["prices_outage"]:
        raise JobMessage(PRICES_OUTAGE)
    return path


def run_chart_setups(uw=None) -> Path:
    """The Chart Setups board (#68): one scan of the stored daily bars. ``uw`` is unused: no provider is asked."""
    from revenuechaser.module_chart_setups import build, record

    read_from = board_record.builds()
    path, payload = build.run()
    _end_empty_fetch(payload, no_fetch=False)
    if payload["prices_outage"]:
        raise JobMessage(PRICES_OUTAGE)           # a short list is not the session's record: the next run writes it (#3019)
    record.write(payload, read_from=read_from, run_id=_freeze_run_id())
    return path


def run_fundamentals(uw, refresh_universe: bool = False, no_fetch: bool = False) -> Path:
    """Run the Fundamental Analysis scan (Rule of 40 / Quality / Momentum).

    SEC EDGAR + yfinance only (``uw`` unused; options flow is manual-review).
    Writes the JSON payload, the HTML board and its rows file (K10, #383 R3).
    ``refresh_universe=True`` re-fetches the shared ticker universe first;
    ``no_fetch=True`` (model-only) runs purely from cached per-ticker data.
    """
    from revenuechaser.module_fundamentals.pipeline import run_scan, save_payload
    from revenuechaser.module_fundamentals.report import (render_fundamental_board, v2_head_part, v2_matrix_part,
                                                          v2_split)

    scored: dict = {}                     # the rows a Fetch stored, for the day's record
    read_from = {} if no_fetch else board_record.builds()
    payload = run_scan(uw, refresh_universe=refresh_universe, no_fetch=no_fetch, rows_sink=scored)
    save_payload(payload)
    html, data = render_fundamental_board(payload)
    view, detail = v2_split(data)         # the v2 envelope's default view; the payload file keeps every key
    from revenuechaser.module_fundamentals.v2_layout import layout as fund_layout
    _write_board(FUNDAMENTALS_LATEST, html, data, asof=_run_asof(payload), parts=v2_widget_parts.fundamentals,
                 extras={**v2_head_part(payload), **v2_matrix_part(payload), **detail}, envelope_data=view,
                 layout=fund_layout())
    if not no_fetch:                      # last step of a Fetch; a Refresh never freezes (see AG above)
        board_alerts.after_run("module_fundamentals", payload, (data or {}).get("rows"), _run_asof(payload))
        from revenuechaser.module_fundamentals import freeze as fundamentals_freeze
        fundamentals_freeze.freeze_payload(payload, run_id=_freeze_run_id())
        fundamentals_freeze.freeze_turnaround(payload, run_id=_freeze_run_id())     # #67, its own source
        fundamentals_freeze.freeze_long_term(payload, run_id=_freeze_run_id())      # #61, its own source
        _record_day("fundamentals_record", "Fundamentals daily record", scored.get("scores"), payload,
                    fundamentals_freeze.model_version(payload.get("setting_overrides")), read_from)
    _end_empty_fetch(payload, no_fetch)
    return FUNDAMENTALS_LATEST


def run_comovement(uw=None, no_fetch: bool = False,
                   horizon: int | None = None,
                   benchmark: str | None = None,
                   window: int | None = None,
                   view: str | None = None,
                   keep_v2: bool = False) -> Path:
    """Run the Co-movement board (return-correlation clusters).

    Fetch fills daily OHLC for the liquid universe then clusters; the
    ``no_fetch`` (model-only) path reads the cached store and re-renders with
    zero network. ``horizon`` (1/3/5/10) and ``benchmark`` (off/spy/dia/qqq)
    come from the board's Remove-market / Horizon controls and drive the
    residual clustering; ``window`` (sessions) is the board's window control,
    ``None`` meaning the Settings default; ``view`` (stock/all/etf) is the
    board's Universe control, ``None`` meaning the default view. Writes the JSON
    payload, the HTML board and its K10 payload file (#584).

    After a Fetch's board is written, the popular windows
    (``config.PRECOMPUTE_WINDOWS``) are computed and stored so switching to them
    serves a stored run (#95). A precompute failure is logged; it never fails
    the Fetch or touches the board just written.

    A Fetch's runs share its ``run_id``.

    ``keep_v2`` (a v1 page load, at whatever setting its controls ask for) writes the page and its payload file only:
    v2's envelope is always the default setting of a dashboard job, and another setting is a part of its own
    (:func:`run_comovement_variant`). A run that clusters nothing still writes the envelope: v2 says why, and its
    controls can ask for another setting.
    """
    from revenuechaser.module_comovement import engine, report, v2_split

    run = None if no_fetch else _freeze_run_id()       # a store-only run stores nothing, so it has no id
    payload = engine.run(no_fetch=no_fetch, horizon=horizon, benchmark=benchmark,
                         window=window, view=view,
                         **({} if no_fetch else {"run_id": run}))
    _write_to(COMOVEMENT_JSON, json.dumps(payload, ensure_ascii=False, default=str))
    page, data = report.render_comovement_board(payload)
    _write_board(COMOVEMENT_LATEST, page, data, asof=_run_asof(payload), parts=v2_widget_parts.comovement,
                 envelope_data=None if keep_v2 else v2_split.view(payload, data),
                 keep_v2=keep_v2)
    if no_fetch:
        return COMOVEMENT_LATEST
    if not payload.get("clusters"):
        # #392 (3): a Fetch that clustered nothing says why instead of ending "done" without a word. The empty board
        # is already written; there is nothing to precompute.
        raise JobMessage(f"No groups: {int(payload.get('eligible') or 0)} names had enough daily prices in the "
                         f"window to cluster (3 needed). The prices build fills them after each close.")
    as_ofs: dict[tuple[str, int], str] = {}
    done: dict[tuple[str, int], str] = {}
    warnings: list[str] = []
    if payload.get("config_hash"):
        try:
            done = engine.precompute(horizon=horizon, benchmark=benchmark, run_id=run,
                                     as_ofs=as_ofs)
            logger.info("comovement precompute: %s", done)
        except Exception as exc:  # noqa: BLE001 - optional speed-up, never fatal
            logger.warning("comovement precompute failed: %s", exc, exc_info=True)
            warnings.append(f"precompute failed: {type(exc).__name__}: {exc}")
    if warnings:
        ledger.add_note(" ".join(warnings))
    return COMOVEMENT_LATEST


def run_comovement_variant(uw=None, *, view: str, benchmark: str, horizon: int, window: int) -> dict:
    """v2's press on a Co-movement control: cluster the stored prices at that setting and write it as one part beside
    the envelope. The page, its payload file, the envelope and the store are not touched."""
    from revenuechaser.core import v2_envelope
    from revenuechaser.core.reporting_common import write_part
    from revenuechaser.module_comovement import engine, report, v2_split

    if not v2_envelope.envelope_path(COMOVEMENT_LATEST).exists():
        raise RuntimeError("The board has no run yet: press REFRESH first.")
    payload = engine.run(no_fetch=True, horizon=horizon, benchmark=benchmark, window=window, view=view)
    key = v2_split.part_key(view, benchmark, horizon, window)
    # The store may hold a newer session than the board's run clustered: the part says its own day.
    write_part(COMOVEMENT_LATEST, key, v2_split.view(payload, report.board_data(payload), filters=False),
               asof=_run_asof(payload))
    return {"counts": {"names": int(payload.get("eligible") or 0)}}


def run_comovement_recompute(uw=None) -> None:
    """Store-only recompute of Co-movement after a Settings save or reset (#40).

    ``requires_uw=False``, short lane, zero network: re-clusters the stored prices
    at the new effective settings (``run_comovement(no_fetch=True)``), then
    re-renders the Settings board so its card funnel follows. Always ends with a
    ``JobMessage`` so the UI reports the run.
    """
    run_comovement(None, no_fetch=True)
    try:
        payload = json.loads(COMOVEMENT_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    run_settings(uw)
    st = payload.get("settings") or {}
    message = (f"Co-movement recomputed: {payload.get('eligible', 0):,} clustered, "
               f"{payload.get('window') or st.get('window')}-session window")
    if st.get("custom"):
        message += " (custom settings)"
    raise JobMessage(message)


def run_value_chain(uw=None, no_fetch: bool = False) -> Path:
    """Run the Value Chain board (supplier/customer links from each company's latest annual report).

    On the SEC layer a Fetch downloads nothing: it reads the filings the SEC service stores, rebuilds the links and
    says what it read. Off the layer it pulls the latest 10-K/20-F and slices Item 1/4. The ``no_fetch`` path
    re-renders the stored links with zero network.
    """
    from revenuechaser.module_value_chain import engine, record, report

    read_from = {} if no_fetch else board_record.builds()
    payload = engine.run(no_fetch=no_fetch, run_id=None if no_fetch else _freeze_run_id())
    _write_to(VALUE_CHAIN_JSON, json.dumps(payload, ensure_ascii=False, default=str))
    # v2 (#1796, #1769): the page, the board envelope (the company list) and one part per shard of companies, each
    # graph with its preset positions, plus ``vc-head`` (#2094: tiles, notes, help, filter meta); the v1 page still
    # embeds its own list and fetches a graph per pick.
    from revenuechaser.module_value_chain import layout
    _write_board(VALUE_CHAIN_LATEST, report.render_value_chain_dashboard(payload), report.board_payload(payload),
                 asof=_run_asof(payload), extras={**layout.graph_parts(payload), **report.v2_head_part(payload)})
    if not no_fetch:
        record.write(read_from=read_from, run_id=_freeze_run_id())        # which links this Fetch changed (#3019)
    fetch = payload.get("fetch") or {}
    if not no_fetch and fetch.get("corpus") == "layer":
        raise JobMessage(_value_chain_layer_message(payload))
    if not no_fetch and not fetch.get("fetched"):
        # A Fetch that wrote nothing says why instead of looking like a silent no-op.
        message = f"No new filings fetched ({fetch.get('cached', 0)} already cached"
        for key, label in (("kept", "kept"), ("form_40f", "40-F, read from the SEC layer only"),
                           ("no_filing", "no 10-K/20-F"), ("known_miss", "recorded misses"),
                           ("no_cik", "no CIK"), ("failed", "failed")):
            if fetch.get(key):
                message += f", {fetch[key]} {label}"
        raise JobMessage(message + ")")
    return VALUE_CHAIN_LATEST


def _value_chain_layer_message(payload: dict) -> str:
    """What a layer Fetch did, in counts (V2): it reads and rebuilds, so "no new filings fetched" was always true and
    never the news."""
    fetch = payload.get("fetch") or {}
    edges = payload.get("edges") or []
    msg = (f"Read {fetch.get('cached', 0):,} filings from the SEC layer; "
           f"{len(edges):,} supplier / customer links on the board")
    if payload.get("profile_hidden"):
        msg += f", {payload['profile_hidden']:,} profile links held back"
    if payload.get("kept"):
        msg += " (this run found none, so the stored links stay)"
    pending = payload.get("pending")
    if pending:
        msg += f"; {pending:,} companies not in the SEC layer yet"
    msg += "."
    # #2334 NC2-D8: the sync names how new the filings it read are, so a sync of old filings does not read as fresh.
    inp = payload.get("input") or {}
    if "input" in payload and not inp:
        msg += " The age of the SEC business sections it read could not be read."
    if inp:
        msg += f" Newest filing read: {inp.get('newest') or 'none'}"
        if inp.get("lag_days") is not None:
            msg += f", {inp['lag_days']} days old"
        if inp.get("state") in ("stale", "missing"):
            msg += f"; the SEC business sections are {inp['state']} (bound {inp.get('max_lag_days')} days)"
        msg += "."
    # #2273 item 5: profile links kept from an earlier read because this run read no profile for the filer.
    if payload.get("no_profile"):
        msg += f" {payload['no_profile']:,} companies had no profile this run; their stored profile links stay."
    if payload.get("outside_universe"):
        msg += f" {payload['outside_universe']:,} stored links of companies outside the universe are not shown."
    return msg


def _write_relatedness_peers(peers: dict) -> None:
    """One ``{"peers": [...]}`` file per focal ticker: the board fetches only the one it shows (a whole-board
    list inlined was 32 of the page's 35 MB). Built in a sibling folder and swapped in, so no stale ticker stays."""
    import shutil
    new, old = RELATEDNESS_PEERS_DIR.with_name("peers.new"), RELATEDNESS_PEERS_DIR.with_name("peers.old")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    for ticker, rows in peers.items():
        (new / f"{ticker}.json").write_text(
            json.dumps({"ticker": ticker, "peers": rows}, ensure_ascii=False, default=str, separators=(",", ":")),
            encoding="utf-8")
    shutil.rmtree(old, ignore_errors=True)
    if RELATEDNESS_PEERS_DIR.exists():
        RELATEDNESS_PEERS_DIR.rename(old)
    new.rename(RELATEDNESS_PEERS_DIR)
    shutil.rmtree(old, ignore_errors=True)


def run_relatedness(uw=None, no_fetch: bool = False, usd_cap: float | None = None, keep_v2: bool = False) -> Path:
    """Run the Relatedness board (business-profile similarity).

    The board calls no model since #1520 (#2257 F7): a Fetch reads the SEC reading service's profiles for the pilot
    universe and scores them; the ``no_fetch`` path re-renders from the same answers with zero network.

    ``usd_cap`` is still passed through (the weekly task sends avo's 10 USD of 2 Nov 2026) but reaches no model.

    ``keep_v2``: v1's page draws itself inside a GET. That writes the page alone; v2's files are a dashboard job's.
    """
    from revenuechaser.module_relatedness import engine, report, v2_split
    from revenuechaser.module_relatedness import settings as rel_settings

    # The model is a parameter (PR 362 review S1): a Refresh and a Save beside a Fetch never change a module default.
    provider, model = rel_settings.writer()[0], rel_settings.chosen_model()
    try:
        # One id per Fetch (jobs.py:97), also its record's (#3019). A Refresh records nothing.
        payload = engine.run(no_fetch=no_fetch, run_id=None if no_fetch else _freeze_run_id(),
                             provider=provider, model=model, usd_cap=usd_cap)
    except engine.AlreadyRunning as exc:
        raise JobMessage(str(exc)) from exc
    failed = payload.pop("record_error", None)
    _write_to(RELATEDNESS_JSON, json.dumps(payload, ensure_ascii=False, default=str))
    # Peers first, so a page loaded from the new HTML never asks for a list that is not written yet.
    _write_relatedness_peers(payload.get("peers") or {})
    _write_board(RELATEDNESS_LATEST, *report.render_relatedness_board(payload), asof=_run_asof(payload),
                 # #1760: the board's detail parts, beside its default view; #1788: the Dashboard widget's themes,
                 # counted from the run's companies (the default view no longer carries their themes).
                 # ``rel-head``: what v1's page shows around the rows.
                 extras=None if keep_v2 else {**report.detail_parts(payload), **v2_widget_parts.relatedness(payload),
                                              **v2_split.head_part(payload)}, keep_v2=keep_v2)
    if failed:                            # the record's (#3019): the board stands, the job is red
        raise failed
    # A Fetch that left work pending is not a silent success: say what is done and what waits.
    # A Refresh (v1's GET, v2's job) stores nothing in the board's database and must never raise (C-F6), so the
    # job message is Fetch-only.
    pending = payload.get("pending") or 0
    if not no_fetch and pending > 0:
        raise JobMessage(f"{payload.get('n') or 0} profiled, {pending} pending")
    return RELATEDNESS_LATEST


def run_oipd(uw=None, ticker: str | None = None, no_fetch: bool = False) -> Path:
    """Render the Implied Probability (OIPD) board for one ticker from the nightly options build.

    Store-only (decision B, avo 10 Nov 2026): ``engine.build`` reads the stored chain and fits it; no provider call,
    no write but the payload and the board. A Fetch and a Refresh do the same thing. A run that fits no expiry still
    writes the board (with its error state) and raises ``JobMessage`` so the UI explains itself.
    """
    from revenuechaser.module_oipd import engine

    payload = engine.build(ticker=ticker)
    path = _render_oipd(payload)
    if not payload.get("expiries"):
        msg = payload.get("error")
        if not msg:
            warns = [w for w in (payload.get("warnings") or []) if w]
            msg = (" ".join(warns) if warns else
                   f"No expiry could be fitted for {payload.get('ticker')}.")
        raise JobMessage(msg)
    return path


def run_news(uw=None) -> Path:
    """The News board's Fetch: the incremental calendar build into ``boards/news.duckdb``, the Dow Jones headlines from
    the IBKR Gateway (every name of avo's own, the stock and the News watch lists), then the page.

    The calendar reads ``market.economic_event`` and ``market.fda_event`` (the builder's hourly
    ``public/economic_calendar`` and ``public/fda_calendar``; UW's calendars removed 5 Dec 2026). The headlines are
    two gateway requests a name and no UW call; a gateway that is down is a job note, never a failed Fetch.
    Queued hourly at :15 by ``RC-News-Fetch-Hourly`` (#1836), so Welcome's :35 rebuild reads a fresh calendar.
    """
    from revenuechaser.module_news import calendar, earnings, report
    rid = run_id()
    out = calendar.build(run_id=rid)
    weeks = earnings.build(run_id=rid)       # the tab week's watch-list earnings too (this week on weekdays, avo 7 Dec 2026)
    ledger.add_note("News earnings: the watch lists or the store could not be read; the stored week is kept"
                    if weeks.get("kept") else
                    f"News earnings: {weeks['names']} watch-list names report in the week of {weeks['week_start']}")
    ledger.add_note(f"News calendar: {out['read']} raw rows read, {out['upserted']} events upserted, "
                    f"{out['retired']} retired, {out['highlights']} day highlights")
    if out.get("fda_read"):
        ledger.add_note(f"News FDA calendar: {out['fda_read']} raw rows read, {out['fda_upserted']} catalysts "
                        f"upserted, {out['fda_retired']} retired")
    health = _news_headlines_pass(rid)
    path = report.render(provider_health=health)
    if health:
        # The job too, so the Welcome freshness card does not show a ✓ for a Fetch that got no headlines.
        raise JobMessage(health["message"])
    return path


def _news_headlines_pass(rid: str) -> dict | None:
    """The tape lines the listener appended (#673), then the per-ticker Dow Jones headlines. ``None``, or the
    provider health of a gateway that did not answer (with the job message in ``message``).

    The Grok mail load stood between the two until 21 Nov 2026, when avo had the Grok lane removed; the X lane's
    posts now come only from RC's own reader (job ``news_x_follow``)."""
    from revenuechaser.module_news import headlines
    tape = headlines.load_tape(run_id=rid)
    if tape["read"]:
        ledger.add_note(f"News tape: {tape['stored']} market headlines from {tape['read']} new lines")
    finnhub = headlines.load_finnhub(run_id=rid)
    if finnhub["read"]:
        ledger.add_note(f"Finnhub: {finnhub['stored']} market headlines from {finnhub['read']} new stories")
    # The X option check (``module_news.x_check``) asked Unusual Whales; it stopped with the subscription (6 Dec 2026)
    # until the options lane has a prints source. Stored checks still render; new posts carry the X id badge.
    from revenuechaser.rcdata import read
    lists, unread = [], []
    for kind in headlines.LISTS:                      # strict: an unreadable list is not an empty one (F6)
        try:
            lists.append(read.job_list(kind))
        except read.JobListUnreadable as e:
            unread.append(f"{kind or 'own'} watch lists ({e})")
            ledger.add_note(f"News headlines: the {kind or 'own'} watch lists could not be read ({e})")
    names = headlines.tickers(*lists)
    got = headlines.fetch(names, run_id=rid)
    health = None
    if got["error"] and headlines.ibkr.in_daily_reset():
        # Nothing is wrong: the servers are back within the window, so no gap is shown and the last clean mark stands (#3470).
        ledger.add_note("News headlines: Interactive Brokers resets its servers now, the next pass fetches them "
                        f"({got['error']}; {got['stored']} new stored before that)")
        return None
    if got["error"]:
        kept = f" ({got['stored']} new stored before that)" if got["stored"] else ""
        ledger.add_note(f"News headlines not fetched: {got['error']}{kept}")
        # The board says so too, or a down gateway would pass for a quiet news day. A name IBKR does not know is
        # only a note: it is the same names every run, and a banner on every Fetch would be noise.
        asked = max(1, got["tickers"])
        lost = max(1, asked - got.get("answered", 0))        # a pass that stopped half way kept what had answered
        health = {"provider": "ibkr", "calls": asked, "failed": lost,
                  "auth_error": None,
                  "failures": [{"endpoint": "headlines", "error": got["error"]}],
                  "message": f"{GAPS}: {lost} of {asked} Interactive Brokers calls failed "
                             f"(headlines: {got['error']}). The board may be incomplete — run Fetch again later."}
    else:
        skipped = f"; not known to IBKR: {', '.join(got['skipped'])}" if got["skipped"] else ""
        of = got.get("of", got["tickers"])
        ledger.add_note(f"News headlines: {got['stored']} new from {got['tickers']} of {of} names "
                        f"(IBKR, Dow Jones; the rest in later passes){skipped}")
        failed = got.get("failed", [])
        problems = failed + unread
        if not problems:
            # A clean pass, with or without a new headline: the mark Grafana alerts on (review F2, plan step 6).
            headlines.mark_lane_ok("stocks")
        if problems:
            # A refused request other than "unknown name" (a lapsed feed, pacing) or an unread list: the board shows
            # it, or the lane would only look quieter (review F1/F6, avo's D5 18 Nov 2026: "Panoda bant").
            # An unread list counts as one failed read, so the banner shows even when every name answered.
            health = {"provider": "ibkr", "calls": got["tickers"] + len(unread), "failed": len(problems),
                      "auth_error": None,
                      "failures": [{"endpoint": "headlines", "error": p} for p in problems],
                      "message": f"{GAPS}: {len(problems)} of {got['tickers'] + len(unread)} Interactive Brokers reads "
                                 f"failed ({'; '.join(problems[:3])}). The board may be incomplete."}
    headlines.keep_health("stocks", health)
    return health


def run_news_headlines(uw=None) -> Path:
    """The live listener's 5-minute job (#673): new tape lines and the per-ticker headlines into
    ``boards/news.duckdb``, then the page. No calendar build, no UW call. A down gateway is the page's banner and a job
    note, not a job message: the shell alerts every message, and this job runs 288 times a day."""
    from revenuechaser.module_news import report
    return report.render(provider_health=_news_headlines_pass(run_id()))


def run_news_ticker(uw=None, ticker: str = "") -> None:
    """One name's headlines on demand (the News page's ticker box): one IBKR request, stored like a pass. The answer,
    an error included, is kept for the page (``headlines.ticker_rows``); a job message would alert the shell."""
    from revenuechaser.module_news import headlines
    ask = headlines.fetch_ticker(ticker)
    ledger.add_note(f"News {ticker}: {ask['found']} headlines from IBKR, {ask['stored']} new"
                    + (f" ({ask['error']})" if ask["error"] else ""))
    return None


def run_news_x_follow(uw=None) -> dict | None:
    """The X lane's own reader (plan step 5): the Following timeline of RC's X account into ``boards/news.duckdb``,
    then the page. The timer queues it every 30 minutes; ``x_reader.due`` thins that to every 4 hours outside the US
    session. A refused read is a job note and the page's banner, not a job message (the shell alerts every message).

    The job's ``counts`` carry ``refused`` (#1542): a refused read still ends ``done``, so the timer's wrapper reads
    ``refused`` to tell it from a clean pass, which may well read nothing new."""
    from revenuechaser.module_news import headlines, report, x_reader
    try:
        got = x_reader.run(run_id=run_id())
    except x_reader.ReadFailed as e:
        ledger.add_note(f"News X reader: nothing read ({e})")
        health = {"provider": "X", "calls": 1, "failed": 1, "auth_error": None,
                  "failures": [{"endpoint": "following", "error": str(e)}],
                  "message": f"{GAPS}: RC's X reader could not read the Following timeline ({e})."}
        headlines.keep_health("x", health)
        report.render(provider_health=health)
        return {"counts": {"read": 0, "stored": 0, "refused": 1}}
    if got["skipped"]:
        return None
    ledger.add_note(f"News X reader: {got['stored']} new posts stored of {got['read']} read")
    headlines.mark_lane_ok("x")
    headlines.keep_health("x", None)
    report.render()
    return {"counts": {"read": got["read"], "stored": got["stored"], "refused": 0}}


#: How long a News job that was started without its timer waits for EVREN's turn. The SEC reader gives it away between two
#: requests; the job stands in the short lane, so it does not wait for longer.
NEWS_TURN_S = 120.0


@contextmanager
def _news_at_evren(job_id: str, evren_busy: bool):
    """EVREN for one News job, from its start to its end: yields whether EVREN is another run's, so the job may not ask it.

    The job holds ``evren.NEWS_LOCK`` itself. Its timer (``scripts/board_fetch.py``) holds the turn, but it may end first (its
    time is up, the dashboard did not answer, it was stopped), and a job a person starts has no timer: that one waits for the
    turn here. A job that will not ask EVREN holds neither lock: ``evren_busy`` is the timer's word that it got no turn, and
    EVREN may be neither of the job's writers."""
    from revenuechaser.core import llm_backup
    if evren_busy or not llm_backup.may_ask_evren(job_id):
        yield evren_busy
        return
    with job_lock.acquire(evren.NEWS_LOCK, wait=NEWS_TURN_S) as alone:
        held = job_lock.holders()
        readers = {pid for name, pid in held if name == "sec_reads_ask"}
        if alone and any(name == evren.TURN_LOCK and pid not in readers for name, pid in held):
            yield False                          # the timer's, held for this job
            return
        with job_lock.acquire(evren.TURN_LOCK, wait=NEWS_TURN_S if alone else 0) as got:
            if alone and got:
                yield False
                return
    yield True                                   # with neither lock: the reader goes on beside the backup


def run_news_sentiment(uw=None, evren_busy: bool = False) -> None:
    """The News board's sentiment pass (avo 13 Dec 2026): the job ``news.sentiment``'s writer (Settings; EVREN by
    default) reads the non-X headlines that have no label under the current prompt and the labels are stored in
    ``news_sentiment``. Queued by ``RC-News-Sentiment-Hourly`` every hour at :50.

    A writer that refuses (peak hours, the day cap, the gate) is a note, never a failed job, like the hourly
    reading: the headlines wait for the next hour. ``evren_busy``: the timer found EVREN's turn taken and the job has a
    backup writer that is ready (``scripts/board_fetch.py``).
    """
    from revenuechaser.module_news import sentiment_llm
    with _news_at_evren(sentiment_llm.JOB, bool(evren_busy)) as busy:
        out = sentiment_llm.run(run_id=run_id(), evren_busy=busy)
    note = (f"News sentiment: {out['scored']} headlines labelled by {out['provider']} {out['model']}"
            f" ({out['asked']} asked, {out['unusable']} unusable)")
    if out["moved"]:
        note += f"; the backup writer, because {out['moved']}"
    if out["spent_usd"] is not None:
        note += f"; {out['provider']} spend today {out['spent_usd']:.4f} USD"
    if out["stopped"]:
        note += f"; stopped: {out['stopped']}"
    if out["waiting_left"]:
        note += f"; more wait for the next run (at most {sentiment_llm.max_rows_for(out['provider'])} a run)"
    ledger.add_note(note)
    return None


def run_news_reading(uw=None, allow_paid: bool = False, evren_busy: bool = False) -> None:
    """The News board's hourly reading pass (#1234): EVREN reads the hour's stored headlines and the reading is
    stored as fixed-schema fields, each carrying the sentence it came from (``news_reading``).

    Store-only apart from the one model call: the headlines are already in ``boards/news.duckdb`` and no provider
    is fetched. Queued by ``RC-News-Reading-Hourly`` every hour at :20, past the 5-minute headline pass of the
    hour's turn. An hour that got enough late headlines is read a second time, beside its first reading (#3044).
    Nothing here is a failed job — an hour with no headline, a paid writer and a gate that did not
    answer are each a note, because the pass runs 24 times a day and the shell alerts every job message.
    """
    from revenuechaser.module_news import reading
    with _news_at_evren(reading.JOB, bool(evren_busy)) as busy:
        return _read_the_news(allow_paid, busy)


def _read_the_news(allow_paid: bool, evren_busy: bool) -> None:
    from revenuechaser.core import llm_backup
    from revenuechaser.module_news import reading
    hours = reading.pending()
    writer = llm_backup.Writer(reading.JOB, evren_busy=evren_busy)     # one for the pass: see ``reading.run``
    cut = 0
    for start, end in hours:                 # oldest first; all but the last are hours an earlier pass missed (#1969)
        late = end != hours[-1][1]
        said = "News reading" + (time.strftime(" (missed hour to %H:00 UTC)", time.gmtime(end)) if late else "")
        # A paid run is avo's word for one call: the hour that has just finished, never the missed ones.
        out = reading.run(run_id=run_id(), allow_paid=bool(allow_paid) and not late, window_end=end, writer=writer)
        if out["skipped"]:
            if not late:                     # a missed hour with no headline or a paid writer is no job message
                ledger.add_note(f"{said}: nothing stored ({out['skipped']})")
            continue
        if out["error"]:
            # The writer is down for every hour alike, and one call can wait 10 minutes: say it once and stop,
            # so the job does not hold the dashboard busy. The next pass finds the same hours pending.
            # An hour too long for one reply is no reason to leave the hours after it: the pass goes on, once (#3377).
            ledger.add_note(f"{said}: the writer did not answer ({out['error']})")
            cut += 1
            if out.get("cut") and cut == 1:
                continue
            return None
        if late and not out["stored"]:       # asked, nothing sourced: it may be asked again, so no message each time
            continue
        note = (f"{said}: {out['stored']} of {len(reading.FIELDS)} fields stored from {out['headlines']} "
                f"headlines, written by {out['provider']} {out['model']}")
        if out.get("parts", 1) > 1:
            note += f", asked in {out['parts']} parts"
        if writer.moved:
            note += f"; the backup writer, because {writer.moved}"
        if out["unsourced"]:
            note += f"; {len(out['unsourced'])} dropped for want of a source sentence: " + "; ".join(out["unsourced"])
        ledger.add_note(note)
    cut = 0                                          # a cut hour above says nothing of these (#3389)
    for _start, end in reading.second_pending():     # after the first readings, so they never wait for it (#3044)
        said = "News reading, second" + time.strftime(" (hour to %H:00 UTC)", time.gmtime(end))
        out = reading.run(run_id=run_id(), window_end=end, second=True, writer=writer)      # never on a paid main writer
        if out["error"]:
            ledger.add_note(f"{said}: the writer did not answer ({out['error']})")
            cut += 1
            if out.get("cut") and cut == 1:
                continue
            return None
        if not out["skipped"]:               # an answer without a field to store says so too, once and why (#3198)
            why = "" if out["stored"] else "; " + "; ".join(out["unsourced"])
            split = f", asked in {out['parts']} parts" if out.get("parts", 1) > 1 else ""
            ledger.add_note(f"{said}: {out['stored']} of {len(reading.FIELDS)} fields stored from {out['headlines']} "
                            f"headlines{split}{why}")
    return None


def run_news_cached(uw=None) -> Path:
    """Store-only News render (Refresh, first load): reads ``boards/news.duckdb``, writes nothing to the store."""
    from revenuechaser.module_news import report
    return report.render()


# ``welcome_job_labels`` went with #643 PR 6: the freshness card is one row per **builder file** now (avo's D2 of
# 10 Nov 2026), named by ``module_welcome.build.FILE_LABELS``, so the page needs no map of dashboard job labels.


def run_welcome(uw=None) -> Path:
    """The Welcome board's Fetch: the incremental build into ``boards/welcome.duckdb``, then the page. No network."""
    from revenuechaser.module_welcome import build
    out = build.build(run_id=run_id())
    ledger.add_note(f"Welcome: {out['snapshot']} closes, {out['earnings']} earnings rows, "
                    f"{out['freshness']} builder files")
    return run_welcome_cached()


def run_welcome_cached(uw=None) -> Path:
    """Store-only Welcome render (Refresh, first load): reads the board files, writes nothing to the store."""
    from revenuechaser.module_welcome import report
    return report.render(watchlist=_load_watchlist())


def run_oipd_cached(uw=None, ticker: str | None = None) -> Path:
    """Store-only Implied Probability render — no network, no credentials.

    Runs in the ``/view`` path, not the job queue, so it never raises: an empty
    store still writes an error board and returns it.
    """
    from revenuechaser.module_oipd import engine
    return _render_oipd(engine.build(ticker=ticker))


def _render_oipd(payload: dict) -> Path:
    from revenuechaser.module_oipd import report

    _write_to(OIPD_JSON, json.dumps(payload, ensure_ascii=False, default=str))
    _write_to(OIPD_LATEST, report.render_oipd_dashboard(payload))
    return OIPD_LATEST


def run_settings(uw=None) -> Path:
    """Render the Settings / Data health board from the store — no network.

    Store-only (``requires_uw=False``): the inventory reads ``raw.duckdb`` /
    ``edgar.duckdb`` and needs no credentials. An empty store still writes the
    artifact with its explicit empty state.

    It runs in the ``/view`` path (Refresh or first load), as the
    ``settings_refresh`` job, and from the runners that re-render the board
    after their own work (``run_comovement_recompute``,
    ``run_universe_caps_backfill``, ``run_storage_picture``). ``collect`` and
    the control view carry their own errors, but the render itself does not, so
    a caller that must not lose its own work does it before calling this.
    """
    from revenuechaser.module_settings import inventory, report

    payload = inventory.collect()
    return _write_output(
        "settings", report.render_settings_dashboard(payload), "latest")


def run_storage_picture(uw=None) -> Path:
    """Walk the HDD raw and Parquet trees and store what is there, for the Settings board's journey table.

    Store-only and disk-only (``requires_uw=False``): no network, no store write, nothing but ``readdir`` and
    ``stat`` over regenerable trees. It runs on the long-jobs worker because that is off the request thread: the
    walk was in the page render until #434, where the first ``readdir`` of the folders that exist measured 26 s on
    the HDD and the whole walk ran past rc-warmup's 600 s ceiling, holding the single-threaded dashboard for all
    of it. The board reads the file this writes and shows when it was walked.
    """
    from revenuechaser.module_settings import newdata

    picture = newdata.walk_storage()
    _write_to(newdata.STORAGE_PICTURE, json.dumps(picture, indent=1, sort_keys=True))
    # Re-render the board, or the new picture would wait for the next Refresh: the shell reloads this job's
    # ``produces`` tab with a cache-buster, which serves the stored artifact rather than recomputing it. Written
    # first, so a render that fails still leaves the picture on disk.
    run_settings()
    folders = [side for roots in picture["datasets"].values() for side in roots.values()]
    walked = [f for f in folders if f.get("files") is not None]
    capped = [f for f in walked if f.get("capped")]
    # A run that finds nothing, or finds it only in part, says so (AGENTS.md): a capped folder's count is a floor,
    # and that is the one failure that quietly falsifies the journey table.
    raise JobMessage(
        f"{len(walked)} folders walked, {sum(f['files'] for f in walked):,} files"
        + (f" \u2014 {len(capped)} folders ran out of time, so their counts are a floor" if capped else ""))


def run_portfolio(uw=None, scheduled: bool = False, asked_at: float | None = None) -> None:
    """The Portfolio board's run (#1818): IBKR's Flex report into ``boards/portfolio.duckdb``.

    The note is a day, counts and a state. A failure is one fixed sentence with no cause behind it: this job's error and
    its traceback are read by anyone who opens the log.
    """
    from revenuechaser.core.providers import ibkr_flex
    from revenuechaser.module_portfolio import job
    asked = None if asked_at is None else datetime.fromtimestamp(asked_at, job.LOCAL)
    ledger.add_note(job.run(ibkr_flex.fetch, scheduled=scheduled, now=asked))


def run_credit_report(uw=None) -> None:
    """The Credit report board's Fetch (#63): EVREN reads the waiting weekly PDFs and the pass checks them.

    The reading is EVREN's now (job ``credit_report.reading``, :mod:`module_credit_report.reader`); a reading written
    by hand still works. It reads ``<RC_STORE_DIR>/inbox/credit_report/01_kredi_haftalik/`` and writes
    ``boards/credit_report.duckdb`` with every cell checked against the PDF; the board's pages still only read the
    board file. The page is rendered on each load, so this writes no artifact.
    """
    from revenuechaser.module_credit_report import ingest, reader
    try:
        out = reader.run()
    except Exception as exc:  # noqa: BLE001 -- the reader never costs a hand reading its check
        out = {"stopped": f"the reader failed: {exc}"}
    counts = ingest.ingest(fresh=set(out.get("written_files") or []))
    reading_said = (f"Credit report reading: {out.get('written', 0)} written by {out.get('provider', '')} "
                    f"{out.get('model', '')}, {out.get('failed', 0)} failed, {out.get('waiting_left', 0)} still waiting")
    if out.get("left"):
        reading_said += f"; {out['left']} left after repeated failures (delete its .reader.json to retry)"
    if out.get("stopped"):
        reading_said += f"; stopped: {out['stopped']}"
    said = ", ".join(f"{k} {v}" for k, v in counts.items() if v)
    ledger.add_note(f"{reading_said}. Credit report: {said or 'no report files in the inbox'}")


def run_backtest(uw=None, *, rule: dict) -> None:
    """RUN on the Backtest board (#2325): one rule on the past in a child process, its numbers into ``boards/backtest.duckdb``.
    The child writes nothing, so a run that fails or is cancelled leaves no row and is no try."""
    from revenuechaser.app import jobs
    from revenuechaser.module_backtest import rules, run, store
    parsed = rules.parse(rule)
    out = run.start(parsed)
    store.save(parsed, out, jobs.run_id())
    ledger.add_note(f"Backtest: {rules.sentence(parsed)} {out['seconds']:.0f} s, at most {out['peak_mb']} MB")
