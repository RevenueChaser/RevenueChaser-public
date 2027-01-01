"""What an Earnings Radar card shows and no rule reads (#2819).

Unusual Whales' screener and tape gave the card its price, its past quarters, "Return since print" and Edge until 9 Dec 2026
(#1860). The store holds enough to show them again: the daily closes, ``earnings_reported`` and the option evenings. The
rules never scored those sources, so ``pipeline`` keeps them apart: no value from here is an input of a rule, a gate or the
order of the cards. ``reaction_session`` alone serves a rule too: R6's beta leaves the days it settles out.
"""
from __future__ import annotations

import statistics
from datetime import date, datetime, time, timedelta, timezone

from revenuechaser.core import calendar
from revenuechaser.core.reaction_anchor import session_closes, timing_kind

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


def _close(day: date) -> datetime:
    """When the exchange closed on the session ``day``. The half-day table starts in 2025: 16:00 for an older one."""
    return calendar.market_close(day) if day.year in calendar.EARLY_CLOSES else calendar.session_close(day)


def reaction_session(report_date: str, accepted) -> str | None:
    """The first session that could trade the report of ``report_date``, from the times (UTC, oldest first) at which EDGAR
    accepted the company's 8-Ks with results; None when they do not decide it (#2825).

    The 8-K is the first one accepted from the close (16:00 New York, 13:00 on a half day, #3159) of the session before the report
    day to the end of the session after it. Accepted before 09:30 it was traded that day, after the close or on a closed day the next
    session; in between nothing says when the release came out. Right for 949 of 955 decided reports of the frozen option tape (24 Dec 2026)."""
    day = date.fromisoformat(report_date)
    after = calendar.next_trading_day(day)
    start = _close(calendar.previous_trading_day(day - timedelta(days=1)))
    end = datetime.combine(after + timedelta(days=1), time(0), calendar.NY)
    filed = next((t for t in (a.replace(tzinfo=timezone.utc).astimezone(calendar.NY) for a in accepted) if start <= t < end), None)
    if filed is None:
        return None
    if calendar.is_trading_day(filed.date()) and filed < _close(filed.date()):
        if filed.time() >= time(9, 30):
            return None
        session = filed.date()
    else:
        session = calendar.next_trading_day(filed.date())
    first = day if calendar.is_trading_day(day) else after
    return session.isoformat() if session in (first, after) else None


#: The return since a report whose time nobody states is measured as if it came after the close; the cell says so.
TIME_NOT_KNOWN = ("Report time not known: measured from the close of the report day. If the report came before the open, "
                  "that close already holds the first reaction.")


def release_time(report_date: str, timing, accepted, filed_at=None) -> str:
    """The calendar's time of the report, corrected by its 8-K: "bmo", "amc", or "" when neither says it (#2990).

    A company files its 8-K with the release or after it, never before it. So an 8-K accepted before the open of the first
    session that could trade the report settles "before the open", also against the calendar; a later one says "after the
    close" only where the calendar says nothing. An 8-K of the evening before the report day counts as before the open.

    A report known from its 10-Q or 10-K (``filed_at``, UTC) is read by that filing's time, when no 8-K with results came in the
    ``OWN_REPORT_DAYS`` before it: the filing is then the first thing that holds the results. ``accepted`` None says that the
    company files no such 8-K, an empty list that its times are not known."""
    kind = timing_kind(timing) or ""
    if filed_at and (accepted is None or accepted and not any(
            filed_at - timedelta(days=OWN_REPORT_DAYS) <= a <= filed_at for a in accepted)):
        accepted = sorted([*(accepted or ()), filed_at])
    session = reaction_session(report_date, accepted or []) if report_date else None
    if session is None:
        return kind
    day = date.fromisoformat(report_date)
    first = day if calendar.is_trading_day(day) else calendar.next_trading_day(day)
    return "bmo" if session == first.isoformat() else kind or "amc"


def move_1d(bars, session: str | None) -> float | None:
    """The close of ``session`` over the close of the session before it, as a ratio; None without either."""
    if session is None:
        return None
    closes = session_closes(bars)[1]
    before = closes.get(calendar.previous_trading_day(date.fromisoformat(session) - timedelta(days=1)).isoformat())
    return closes[session] / before - 1 if closes.get(session) and before else None


#: Edge reads the last four reports before the card's own and needs an exact 1-day move of three of them.
EDGE_REPORTS, EDGE_NEEDS = 4, 3
#: Why a company without an 8-K with results has no Edge; the cell says it in short.
NO_RELEASE_TIME = ("Report time not known: no 8-K with results is stored for this company (most often a foreign company, which files "
                   "none), so nothing says whether a past report came before the open or after the close.")


def edge(past: list[dict], bars, accepted, em_pct: float, report_date: str, today: date) -> tuple[float | None, float | None, str]:
    """``(median 1-day move in %, that median over the expected move, note)`` of a card whose report is still to come or is
    today's (#2825; avo, 25 Dec 2026: only for companies that file an 8-K). ``past`` is ``past_reports``, ``accepted`` the
    times of the company's 8-Ks with results, None when it filed none. The note names the moves, or says why there is no Edge.
    Shown only: R4's own field for past moves stays empty."""
    if not report_date:
        return None, None, "Edge needs the day of the coming report."
    own = (date.fromisoformat(report_date) - timedelta(days=OWN_REPORT_DAYS)).isoformat()
    if report_date < today.isoformat() or any(own <= h["report_date"] < today.isoformat() for h in past):
        return None, None, "Edge is shown for a coming report only. This one is out."
    last = [h["report_date"] for h in past if h["report_date"] < own][:EDGE_REPORTS]
    if len(last) < EDGE_NEEDS:
        return None, None, f"Edge needs three past reports. Stored: {len(last)}."
    if accepted is None:
        return None, None, NO_RELEASE_TIME
    decided = [(d, s) for d in last if (s := reaction_session(d, accepted))]
    if len(decided) < EDGE_NEEDS:
        return None, None, (f"Edge needs the trading day of three of the last {len(last)} reports. The filing times of the 8-Ks "
                            f"decide {len(decided)}.")
    moves = [(d, m) for d, s in decided if (m := move_1d(bars, s)) is not None]
    if len(moves) < EDGE_NEEDS:
        return None, None, f"Edge needs three past 1-day moves. The stored closes give {len(moves)}."
    if not em_pct or em_pct <= 0:
        return None, None, "No expected move is stored for this report."
    median = statistics.median(abs(m) * 100 for _, m in moves)
    return median, median / em_pct, "1-day moves: " + ", ".join(f"{d} {m * 100:+.1f}%" for d, m in moves) + "."


def past_reports(rows, bars, today: date) -> list[dict]:
    """The company's ``earnings_reported`` rows reported by ``today``, newest first, in the field names the card's quarter
    history reads.

    ``earnings_reported`` has no time of day for a past report, and the company's present one was wrong for 7.3 % of 1,491 past reports
    (24 Dec 2026, against the frozen option tape). So the move is the two-day one, under its own name: the 1-day readers
    do not see it, and Edge works out its own moves (:func:`edge`). ``expected_move_perc`` is absent: no option price from before a past report is stored."""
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
