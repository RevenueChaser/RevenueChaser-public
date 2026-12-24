"""What an Earnings Radar card shows and no rule reads (#2819).

Unusual Whales' screener and tape gave the card its price, its past quarters, "Return since print" and Edge until 9 Dec 2026
(#1860). The store holds enough to show them again: the daily closes, ``earnings_reported`` and the option evenings. The
rules never scored those sources, so ``pipeline`` keeps them apart: nothing from here is an input of a rule, a gate or the
order of the cards.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core.reaction_anchor import reaction_anchor, session_closes, timing_kind

#: Calendar days between two sessions that still count as next to each other: a weekend with a holiday is four.
NEXT_SESSION_DAYS = 5
#: A quarter reported this many days before the card's report day, or later, is the card's own report: the sources can
#: date one release a few days apart, and Edge compares the move the options priced with the reports *before* it.
OWN_REPORT_DAYS = 10


def last_close(bars) -> tuple[str, float] | None:
    """``(session day, close)`` of the newest stored bar, None without one."""
    dates, closes = session_closes(bars)
    return (dates[-1], closes[dates[-1]]) if dates else None


def close_on(bars, day: str) -> float | None:
    """The stored close of the session ``day`` (ISO), None when there is none."""
    return session_closes(bars)[1].get(day)


def move_1d(bars, report_date: str, timing) -> float | None:
    """The report's one-day move as a ratio: its reaction session's close over the close before it.

    A report before the open moves its own day, one after the close moves the next session. None for an unknown time of
    day, and when either session has no stored bar."""
    if timing_kind(timing) is None:
        return None
    anchor = reaction_anchor(bars, report_date, timing)
    if anchor is None:
        return None
    day, close = anchor
    before = [d for d in session_closes(bars)[0] if d < day]
    if not before or max(_days(before[-1], day), _days(report_date, day)) > NEXT_SESSION_DAYS:
        return None
    return close / close_on(bars, before[-1]) - 1


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def past_reports(rows, timing, bars, today: date) -> list[dict]:
    """The company's ``earnings_reported`` rows reported by ``today``, newest first, in the field names the card's quarter
    history, "Return since print" and Edge read.

    ``timing`` is the time of day of the card's own report. shortcut: the store has no time of day for a past report, so
    the company's present one stands for all of them; a company that moved its release has a wrong 1-day move there. Read
    ``earnings_event``'s own time once its calendar rows go back far enough (they start in December 2026).
    An unknown time gives no 1-day move, and "Return since print" then starts at the session after the report, whose close
    holds the reaction either way. ``expected_move_perc`` is absent: no option price from before a past report is stored."""
    known = timing_kind(timing) is not None
    out = []
    for r in rows or ():
        day = str(r.get("report_date") or "")[:10]
        if not day or day > today.isoformat() or r.get("eps_reported") is None:
            continue
        out.append({"report_date": day, "ending_fiscal_quarter": str(r.get("period_end") or "")[:10],
                    "actual_eps": r["eps_reported"], "street_mean_est": r.get("eps_estimate"),
                    "report_time": timing if known else "after", "post_earnings_move_1d": move_1d(bars, day, timing)})
    return sorted(out, key=lambda h: h["report_date"], reverse=True)


def before_report(reports: list[dict], report_date: str) -> list[dict]:
    """The reports that came before the card's own (``report_date``, ISO; "" keeps them all)."""
    if not report_date:
        return reports
    limit = (date.fromisoformat(report_date) - timedelta(days=OWN_REPORT_DAYS)).isoformat()
    return [h for h in reports if h["report_date"] < limit]
