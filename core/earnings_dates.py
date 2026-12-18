"""The next earnings date a screener card shows: UW's calendar on the options layer, Yahoo's own value otherwise
(#304, G6).

The cards (Asymmetric Growth, Swing, Fundamentals) and their week filter read ``quote["earningsTimestampStart"]``
(epoch seconds). The source is ``options.duckdb``'s ``option_screener_daily`` (``uw/option_screener``, G8), asked
through ``needs.ask("earnings.next")``; a name the layer does not hold keeps Yahoo's value. The stored D26 calendar
(``earnings_calendar`` in the old ``raw.duckdb``) was the second source until #860 removed the old store.

Freshness is the catalog's and only the catalog's (avo, 29 Oct 2026): ``earnings.next``'s ``max_lag``, with the unit
it is counted in (one session). A session older than that, or later than ``today``, is not read.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from revenuechaser.core import calendar

logger = logging.getLogger(__name__)

#: The need the layer's calendar is asked for; its ``max_lag`` is the one freshness constant.
NEED = "earnings.next"


def next_dates_answer(today: date | None = None):
    """The ``earnings.next`` answer. ``rows`` are the layer's screener rows as the store holds them; the
    ``{ticker: date}`` map a card wants is ``stored_next_dates``. This keeps the envelope, for the cards that show how
    fresh the calendar is.
    """
    from revenuechaser.rcdata import needs

    today = today or calendar.today_ny()
    need = needs.catalog.NEEDS[NEED]
    try:
        ans = needs.ask(NEED)
    except Exception as exc:  # noqa: BLE001 - an unreadable layer reads as missing
        logger.warning("the options layer's earnings calendar could not be read (%s)", exc)
        ans = needs.Answer(need=NEED, rows=[], state="missing", status="unreadable",
                         freshness={"as_of_session": None, "lag_sessions": None,
                                    "max_lag": need.max_lag, "unit": need.max_lag_unit},
                         coverage={"asked": 0, "served": 0, "missing": [], "from_fallback": 0}, provenance=[])
    return ans


def stored_next_dates(today: date | None = None) -> dict[str, date]:
    """``{ticker: next earnings date on or after today}``: the layer's calendar. ``{}`` when it does not answer;
    never an error."""
    today = today or calendar.today_ny()      # the New York date: after midnight in Amsterdam it is still yesterday there
    from revenuechaser.rcdata import needs

    need = needs.catalog.NEEDS[NEED]
    try:
        return _layer_dates(needs.ask(NEED), today, need)
    except Exception as exc:  # noqa: BLE001 - a card keeps Yahoo's date
        logger.warning("the options layer's earnings calendar could not be read (%s)", exc)
        return {}


def _layer_dates(ans, today: date, need) -> dict[str, date]:
    """``{ticker: coming report date}`` from the layer's answer, or ``{}`` when its session is too old or not yet
    reached. A session later than ``today`` is a calendar from a run that has not happened for this day yet."""
    session = ans.freshness["as_of_session"]
    if session is None or session > today:
        return {}
    from revenuechaser.rcdata import needs

    # The lag is counted against the day the API counts it against, not against ``today``: on a trading day whose
    # session is not over yet those differ by one, and the card and the filter would disagree (review I1).
    if needs.lag_in(need.max_lag_unit, session, max(needs.reference_session(), session)) > need.max_lag:
        return {}
    # One row per session and ticker (the table's key), so a name has one report date in the session.
    return {str(r["ticker"]).strip().upper(): r["report_date"] for r in ans.rows
            if r.get("session_date") == session and r.get("ticker") and r.get("report_date")
            and r["report_date"] >= today}


def epoch(day: date) -> float:
    """Noon UTC of ``day``: the same calendar date in every timezone the week filter can run in."""
    return datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp()


def with_stored_date(row: dict, stored: dict[str, date]) -> dict:
    """``row`` with the stored date in its quote, or ``row`` itself when the store has none for the ticker."""
    day = stored.get(str(row.get("ticker") or "").strip().upper())
    if day is None:
        return row
    return {**row, "quote": {**(row.get("quote") or {}), "earningsTimestampStart": epoch(day)}}


# ── #1860: the served calendars of ``fundamentals.earnings_event``, Finnhub first ──────────────────────────────────

FINNHUB_CALENDAR_SOURCE = "finnhub/earnings_calendar"     # ``rcdata/build/fundamentals/finnhub_earnings.NAME``
AV_CALENDAR_SOURCE = "alphavantage/earnings_calendar"     # ``rcdata/build/fundamentals/earnings.NAME``
#: Source -> (the label an event carries, the oldest snapshot read, in days), in the order a name is taken. Finnhub's
#: is the served day since #1860 (avo, 9 Dec 2026) and is fetched daily: a missed weekend still reads, a missed week
#: does not. Alpha Vantage's is fetched weekly (avo, 21 Nov 2026): one missed week still reads, two do not.
CALENDAR_SOURCES = ((FINNHUB_CALENDAR_SOURCE, "Finnhub", 4), (AV_CALENDAR_SOURCE, "AV", 14))
#: Days ahead ``calendar_next_dates`` asks the served calendar for.
CALENDAR_DAYS = 120


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


SERVED_HORIZON_DAYS = 100     # the forward window the served calendars are read over (#2260 BC-SWING-F4)


def served_next_dates(today: date | None = None) -> dict[str, date]:
    """``{TICKER: earliest report date on or after today}`` from the served earnings calendars
    (``fundamentals.earnings_event``, the same source ``module_welcome/build.py`` ``_calendar`` reads;
    #2260 BC-SWING-F4). ``{}`` when the read fails; never an error."""
    today = today or calendar.today_ny()
    from revenuechaser.rcdata import needs

    try:
        ans = needs.ask("fundamentals.earnings_event", as_of=today, start=today,
                        end=today + timedelta(days=SERVED_HORIZON_DAYS))
        # A past row never claims a name, so Alpha Vantage's coming date still counts where Finnhub's is old.
        rows = [r for r in ans.rows if (_day(r.get("report_date")) or today) >= today]
        used, _ = calendar_rows(rows, today)
        out: dict[str, date] = {}
        for row, _ in used:
            day = _day(row.get("report_date"))
            ticker = str(row.get("ticker") or "").strip().upper()
            if day is None or day < today or not ticker:
                continue
            if ticker not in out or day < out[ticker]:
                out[ticker] = day
        return out
    except Exception as exc:  # noqa: BLE001 - a missing calendar leaves the quote's date
        logger.warning("the served earnings calendar could not be read (%s)", exc)
        return {}


def calendar_rows(rows, today: date) -> tuple[list[tuple[dict, str]], date | None]:
    """``([(row, label), ...], newest snapshot day used)`` from ``earnings_event`` rows: every row of Finnhub's
    calendar, then Alpha Vantage's rows of the names Finnhub does not list. A source whose newest snapshot is older
    than its max age is skipped; an 8-K row is never a calendar row. ``([], None)`` when no source is fresh."""
    used: list[tuple[dict, str]] = []
    taken: set[str] = set()
    stamps: list[date] = []
    for source, label, max_age in CALENDAR_SOURCES:
        mine = [r for r in rows or () if r.get("source") == source and r.get("ticker")
                and _day(r.get("report_date")) is not None]
        seen = [s for s in (_day(r.get("source_as_of")) for r in mine) if s is not None]
        if not seen or (today - max(seen)).days > max_age:
            continue
        stamps.append(max(seen))
        used += [(r, label) for r in mine if str(r["ticker"]).upper() not in taken]
        taken |= {str(r["ticker"]).upper() for r in mine}
    return used, (max(stamps) if stamps else None)


def calendar_next_dates(today: date | None = None, days: int = CALENDAR_DAYS) -> dict[str, date]:
    """``{ticker: next earnings date on or after today}`` from the served calendars
    (``fundamentals.earnings_event``, Finnhub then Alpha Vantage, #1860): for each ticker the rows of its newest
    snapshot only, the earliest coming report kept. A report dated today is kept. ``{}`` when the calendar cannot be
    read; never an error (#2338)."""
    today = today or calendar.today_ny()
    from revenuechaser.rcdata import needs

    try:
        ans = needs.ask("fundamentals.earnings_event", as_of=today, start=today,
                        end=today + timedelta(days=days))
        max_age = {source: age for source, _label, age in CALENDAR_SOURCES}
        # A row's own snapshot must be fresh, and before the Finnhub-first pick: a name only a stale Finnhub
        # snapshot lists is not read and does not hide a fresh Alpha Vantage row.
        fresh = [r for r in ans.rows or () if r.get("source") in max_age and _day(r.get("source_as_of")) is not None
                 and (today - _day(r.get("source_as_of"))).days <= max_age[r.get("source")]]
        used, _as_of = calendar_rows(fresh, today)
    except Exception as exc:  # noqa: BLE001 - a card keeps the stored date (or none)
        logger.warning("the served earnings calendar could not be read (%s)", exc)
        return {}
    by_ticker: dict[str, list[dict]] = {}
    for row, _label in used:
        ticker = str(row.get("ticker") or "").strip().upper()
        if ticker:
            by_ticker.setdefault(ticker, []).append(row)
    out: dict[str, date] = {}
    for ticker, rows in by_ticker.items():
        stamps = [_day(r.get("source_as_of")) for r in rows]
        newest = max((s for s in stamps if s is not None), default=None)
        coming = [_day(r.get("report_date")) for r in rows if _day(r.get("source_as_of")) == newest]
        coming = [d for d in coming if d is not None and d >= today]
        if coming:
            out[ticker] = min(coming)
    return out
