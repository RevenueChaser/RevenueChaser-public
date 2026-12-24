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
    history and "Return since print" read.

    The store has no time of day for a past report, and the company's present one was wrong for 7.3 % of 1,491 past reports
    (24 Dec 2026, against the frozen option tape). So the move is the two-day one, under its own name: the 1-day readers
    (Edge) do not see it. "Return since print" starts at the first close after the report day, which holds the reaction
    either way. ``expected_move_perc`` is absent: no option price from before a past report is stored."""
    out = []
    for r in rows or ():
        day = str(r.get("report_date") or "")[:10]
        if not day or day > today.isoformat() or r.get("eps_reported") is None:
            continue
        out.append({"report_date": day, "ending_fiscal_quarter": str(r.get("period_end") or "")[:10],
                    "actual_eps": r["eps_reported"], "street_mean_est": r.get("eps_estimate"),
                    "report_time": "after", "post_earnings_move_2d": move_2d(bars, day)})
    return sorted(out, key=lambda h: h["report_date"], reverse=True)


def since_print_note(past: list[dict], bars) -> str:
    """Why the newest report has no "Return since print", "" when it has one."""
    if not past:
        return "No past report is stored for this company."
    newest, last = past[0]["report_date"], last_close(bars)
    if last is None:
        return "No price is stored for this company."
    if last[0] < calendar.latest_complete_session().isoformat():
        return f"The stored prices end on {last[0]}, before the latest session: no return is measured to an old close."
    if last[0] <= newest:
        return f"The stored prices end on {last[0]}: no close after the report of {newest} yet."
    first = session_closes(bars)[0][0]
    return f"The stored prices start on {first}, after the report of {newest}." if newest < first else ""
