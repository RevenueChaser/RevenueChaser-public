"""What an Earnings Radar card shows and no rule reads (#2819).

Unusual Whales' screener and tape gave the card its price, its past quarters, "Return since print" and Edge until 9 Dec 2026
(#1860). The store holds enough to show them again: the daily closes, ``earnings_reported`` and the option evenings. The
rules never scored those sources, so ``pipeline`` keeps them apart: nothing from here is an input of a rule, a gate or the
order of the cards.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import calendar
from revenuechaser.core.reaction_anchor import session_closes

#: A result this many days from the card's day is the card's own report: the calendar's day can be a guess, and the next
#: report is a quarter away.
OWN_REPORT_DAYS = 10
#: Alpha Vantage's EPS numbers, reported and estimate, change once, for reports from this day on (#2777, counted 24 Dec
#: 2026). Both numbers equal Nasdaq's page in 34 % of the quarters reported before July 2026 and in 97 % after. The older
#: quarters were not rewritten by December 2026, so a company's last eight reports stand on two bases until spring 2028.
EPS_BASIS_BREAK = "2026-06-22"


def eps_basis(row) -> str:
    """Which EPS numbers an ``earnings_reported`` row holds: ``"yahoo"``, or Alpha Vantage's ``"before"`` or ``"after"``
    ``EPS_BASIS_BREAK``. The frozen Unusual Whales rows hold Alpha Vantage's numbers on both sides of it. A row without a
    report day (the build serves none) is ``"before"``."""
    if row.get("source") == "yfinance/earnings":
        return "yahoo"
    return "after" if str(row.get("report_date") or "")[:10] >= EPS_BASIS_BREAK else "before"


def last_close(bars) -> tuple[str, float] | None:
    """``(session day, close)`` of the newest stored bar, None without one."""
    dates, closes = session_closes(bars)
    return (dates[-1], closes[dates[-1]]) if dates else None


def close_on(bars, day: str) -> float | None:
    """The stored close of the session ``day`` (ISO), None when there is none."""
    return session_closes(bars)[1].get(day)


def move_2d(bars, report_date: str) -> float | None:
    """The move over both sessions a report can move, as a ratio: the close of the first session after the report day over
    the close of the last one before it. It holds the reaction whether the report came before the open or after the close.
    None when either session has no stored bar."""
    day, closes = date.fromisoformat(report_date), session_closes(bars)[1]
    after = closes.get(calendar.next_trading_day(day).isoformat())
    before = closes.get(calendar.previous_trading_day(day - timedelta(days=1)).isoformat())
    return after / before - 1 if after and before else None


def past_reports(rows, bars, today: date) -> list[dict]:
    """The company's ``earnings_reported`` rows reported by ``today``, newest first, in the field names the card's quarter
    history reads.

    The store has no time of day for a past report, and the company's present one was wrong for 7.3 % of 1,491 past reports
    (24 Dec 2026, against the frozen option tape). So the move is the two-day one, under its own name: the 1-day readers
    (Edge) do not see it. ``expected_move_perc`` is absent: no option price from before a past report is stored."""
    out = []
    for r in rows or ():
        day = str(r.get("report_date") or "")[:10]
        if not day or day > today.isoformat() or r.get("eps_reported") is None:
            continue
        out.append({"report_date": day, "ending_fiscal_quarter": str(r.get("period_end") or "")[:10],
                    "actual_eps": r["eps_reported"], "street_mean_est": r.get("eps_estimate"), "eps_basis": eps_basis(r),
                    "post_earnings_move_2d": move_2d(bars, day)})
    return sorted(out, key=lambda h: h["report_date"], reverse=True)


def own_report(report_date: str, past: list[dict], confirmed=()) -> tuple[str | None, bool]:
    """``(day, stored)`` of the report the card is about, once it has happened: the day of its row in ``past`` (``stored``
    True), else the filing day of the 8-K with results nearest to the card's day (``confirmed``, ISO days). A company files it
    up to a session late, so one filed on the session after the card's day confirms that day. ``(None, False)``: neither lies
    within ``OWN_REPORT_DAYS`` of the card's day, which is then a calendar's guess."""
    def gap(day: str) -> int:
        return abs((date.fromisoformat(day) - date.fromisoformat(report_date)).days)
    if not report_date:
        return None, False
    for days, stored in (([h["report_date"] for h in past], True), (confirmed, False)):
        near = min(days, key=gap, default=None)
        if near and gap(near) <= OWN_REPORT_DAYS:
            late = not stored and near == calendar.next_trading_day(date.fromisoformat(report_date)).isoformat()
            return (report_date if late else near), stored
    return None, False


def print_days(report_date: str, past: list[dict], confirmed, today: date) -> list[str]:
    """The report days of -1E, -2E, -3E and -4E. Once the card's day has passed, -1E is the card's own report and never an
    older one: ``""`` when no result of it is known. For a coming report -1E is the newest past one."""
    days, (own, stored) = [h["report_date"] for h in past], own_report(report_date, past, confirmed)
    if report_date and report_date < today.isoformat() and not stored:
        days = [own or ""] + days
    return (days + [""] * 4)[:4]


def since_prints(days: list[str], bars) -> list[str]:
    """"Return since print" of each of ``days``: the last stored close over the first one after the report day, which holds the
    reaction whatever its time of day. ``""`` without such a close, and for all of them when the last close is not the latest
    session's (#1860)."""
    dates, closes = session_closes(bars)
    if not dates or dates[-1] < calendar.latest_complete_session().isoformat():
        return [""] * len(days)
    starts = [next((d for d in dates if d > day), None) if day and day >= dates[0] else None for day in days]
    return [f"{(closes[dates[-1]] / closes[s] - 1) * 100:+.1f}%" if s else "" for s in starts]


def since_print_note(report_date: str, days: list[str], bars) -> str:
    """Why -1E has no "Return since print", ``""`` when it has one."""
    dates, own = session_closes(bars)[0], days[0]
    if not dates:
        return "No price is stored for this company."
    old = (f"The stored prices end on {dates[-1]}, before the latest session: no return is measured to an old close."
           if dates[-1] < calendar.latest_complete_session().isoformat() else "")
    if not own:
        if not (report_date and report_date < calendar.today_ny().isoformat()):
            return "No past report is stored for this company."
        return f"The calendar put this report on {report_date}, and no result of it is stored yet. {old}".strip()
    if old:
        return old
    if dates[-1] <= own:
        return f"The stored prices end on {dates[-1]}: no close after the report of {own} yet."
    return f"The stored prices start on {dates[0]}, after the report of {own}." if own < dates[0] else ""
