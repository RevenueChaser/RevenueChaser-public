"""Which day a card's report has once the calendar's day has come (#2990). The one place that decides it.

The calendar can name a day the company did not report on. The report's own signs decide then: the time at which EDGAR accepted
the 8-K with results (item 2.02), else the day its 10-Q or 10-K was filed. An 8-K before the calendar's day moves nothing, because
it can be an early estimate (avo, 24 Dec 2026, #2830; ``stored_inputs.reports_already_filed`` reads the 10-Q for that side).
Pure: ``stored_inputs.report_evidence`` reads the store.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from revenuechaser.core import calendar

from .shown import OWN_REPORT_DAYS

#: States of a decided card: the report is out, it is still to come on a later day, or nothing says that it is out.
OUT, COMING, UNCONFIRMED = "out", "coming", "unconfirmed"
#: A sign this many days before the calendar's day can belong to the awaited report, and a second calendar's day this many days
#: after it still names the same one: the reports of two quarters lie about 90 days apart.
SAME_REPORT_DAYS = 45


class Evidence(NamedTuple):
    """What the store holds about one calendar row whose day has come."""
    accepted: tuple[datetime, ...] = ()       # New York times of the company's 8-Ks with results, oldest first
    periodic: tuple[tuple[date, str], ...] = ()     # (filing day, form) of its 10-Q or 10-K of the awaited period, oldest first
    results: tuple[date, ...] = ()            # the days of its stored results
    listed: date | None = None                # the day its list of filings was last read
    later: tuple[date, str | None] | None = None    # the day and session a second calendar names


class Decided(NamedTuple):
    day: date
    session: str | None                       # "premarket", "afterhours", or None when nothing says it
    state: str
    note: str = ""                            # why it is not the calendar's day; empty where that day stands


def traded(moment: datetime) -> tuple[date, bool]:
    """``(the first session that could trade it, True when it came during that session)`` of a New York time."""
    day = moment.date()
    if not calendar.is_trading_day(day) or moment.time() >= calendar.SESSION_CLOSE:
        return calendar.next_trading_day(day), False
    return day, moment.time() >= time(9, 30)


def _said(moment: datetime) -> str:
    return f"{moment:%Y-%m-%d} at {moment:%H:%M} New York time"


def decide(day: date, session: str | None, seen: Evidence, today: date, source: str = "The calendar") -> Decided | None:
    """The card's day, or None where the calendar's row stands as it is: a coming day, a company that files no 8-K with results,
    or a list of filings too old to say anything."""
    if day > today:
        return None
    named = f"{source} named {day}."
    first = day if calendar.is_trading_day(day) and session != "afterhours" else calendar.next_trading_day(day)
    after = calendar.next_trading_day(first)
    last = day + timedelta(days=OWN_REPORT_DAYS)
    late = next((a for a in seen.accepted if day <= a.date() <= last), None)
    if late is not None:
        trades, during = traded(late)
        if trades <= first or during and trades <= after:           # the calendar's day, or its 8-K filed a session late
            return Decided(day, session, OUT)
        filed = f"{named} The 8-K with results was accepted on {_said(late)}."
        if not calendar.is_trading_day(late.date()):
            return Decided(trades, "premarket", OUT, filed)
        return Decided(late.date(), None if during else "premarket" if trades == late.date() else "afterhours", OUT, filed)
    near = [r for r in seen.results if day - timedelta(days=SAME_REPORT_DAYS) <= r <= last]
    if near:
        return None
    if own := next(((filed, form) for filed, form in seen.periodic if filed > day), None):
        return Decided(own[0], None, OUT, f"{named} The {own[1]} was filed on {own[0]}, and no 8-K with results is stored.")
    if (not seen.accepted or seen.periodic or seen.listed is None or seen.listed <= after
            or any(a.date() >= day - timedelta(days=SAME_REPORT_DAYS) for a in seen.accepted)):
        return None
    none = f"{named} No 8-K with results, no 10-Q or 10-K and no result is stored since, so nothing says that this report is out."
    if seen.later and today <= seen.later[0] <= day + timedelta(days=SAME_REPORT_DAYS):
        return Decided(*seen.later, COMING, f"{none} The second calendar names {seen.later[0]}.")
    return Decided(day, session, UNCONFIRMED, none)
