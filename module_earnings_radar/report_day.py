"""Which day a card's report has once the calendar's day has come (#2990). The one place that decides it.

The calendar can name a day the company did not report on. The report's own signs decide then: the day of its stored result
(for a company that files 10-Qs only one with a filing near it, #3330), else the time at
which EDGAR accepted the 8-K with results (item 2.02), else the day its 10-Q or 10-K was filed. An 8-K before the calendar's day moves nothing, because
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
    periodic: tuple[tuple[date, str, datetime | None], ...] = ()   # (filing day, form, UTC time accepted) of its 10-Q or 10-K of
                                                                   # the awaited period, oldest first
    results: tuple[date, ...] = ()            # the days of its stored results
    listed: date | None = None                # the day up to which its list of filings is complete
    later: tuple[date, str | None] | None = None    # the day and session a second calendar names
    unfiled: tuple[date, ...] = ()            # the days of stored results that no filing of the company stands by


class Decided(NamedTuple):
    day: date
    session: str | None                       # "premarket", "afterhours", or None when nothing says it
    state: str
    note: str = ""                            # why the day is not the calendar's, or what speaks against it
    filed_at: datetime | None = None          # when EDGAR accepted the 10-Q or 10-K that gives the day, UTC


def traded(moment: datetime) -> tuple[date, bool]:
    """``(the first session that could trade it, True when it came during that session)`` of a New York time."""
    day = moment.date()
    if not calendar.is_trading_day(day) or moment >= calendar.market_close(day):
        return calendar.next_trading_day(day), False
    return day, moment.time() >= time(9, 30)


def _session(moment: datetime) -> str | None:
    trades, during = traded(moment)
    return None if during else "afterhours" if trades > moment.date() and calendar.is_trading_day(moment.date()) else "premarket"


def _said(moment: datetime) -> str:
    return f"{moment:%Y-%m-%d} at {moment:%H:%M} New York time"


def decide(day: date, session: str | None, seen: Evidence, today: date, source: str = "The calendar") -> Decided | None:
    """The card's day, or None where the calendar's row stands as it is: a coming day, a company that files no 8-K with results,
    or a list of filings too old to say anything.

    A stored result near the calendar's day says the day, also against a later 8-K: of 749 reports of 2024 to 2026 whose 8-K came
    two or more sessions after the stored day, the stored day's session moved more in 497 (27 Dec 2026). Without one a later 8-K
    does, because the calendar's day is only a forecast."""
    if day > today:
        return None
    named = f"{source} named {day}."
    first = day if calendar.is_trading_day(day) and session != "afterhours" else calendar.next_trading_day(day)
    after = calendar.next_trading_day(first)
    last = day + timedelta(days=OWN_REPORT_DAYS)
    late = next((a for a in seen.accepted if day <= a.date() <= last), None)
    filed = f"The 8-K with results was accepted on {_said(late)}." if late else ""
    near = [r for r in seen.results if day - timedelta(days=SAME_REPORT_DAYS) <= r <= last]
    result = min(near, key=lambda r: abs(r - day), default=None)
    if result is not None and result < day:
        return None                                                # it was out before the calendar's day: ``shown.own_report``
    trades, during = traded(late) if late else (None, False)
    if late and (late.date() == day or trades <= first and result != late.date()):   # both agree, also against a later stored day
        return Decided(day, session, OUT, f"{filed} The result is stored for {result}." if result and result > day else "")
    if result is not None and result > day:
        own = result if calendar.is_trading_day(result) else calendar.next_trading_day(result)
        when = _session(late) if late and own == late.date() else "premarket" if own == trades else None
        return Decided(own, when, OUT, f"{named} The result is stored for {result}.")
    if late is not None:
        if during and trades <= after:                             # its 8-K was filed a session late
            return Decided(day, session, OUT)
        if result is not None:
            return Decided(day, session, OUT, f"The result is stored for {day}, as the calendar said. {filed}")
        own = late.date() if calendar.is_trading_day(late.date()) else trades
        return Decided(own, _session(late), OUT, f"{named} {filed}")
    if result is not None or any(a.date() >= day - timedelta(days=SAME_REPORT_DAYS) for a in seen.accepted):
        return None
    if own := next((f for f in seen.periodic if f[0] > day), None):
        return Decided(own[0], None, OUT, f"{named} The {own[1]} was filed on {own[0]}, and no 8-K with results is stored.", own[2])
    if not seen.accepted or seen.periodic or seen.listed is None or seen.listed <= after:
        return None
    result = "no result with a filing near it" if any(r >= day for r in seen.unfiled) else "no result"
    none = f"{named} No 8-K with results, no 10-Q or 10-K and {result} is stored since, so nothing says that this report is out."
    if seen.later and today <= seen.later[0] <= day + timedelta(days=SAME_REPORT_DAYS):
        return Decided(*seen.later, COMING, f"{none} The second calendar names {seen.later[0]}.")
    return Decided(day, session, UNCONFIRMED, none)
