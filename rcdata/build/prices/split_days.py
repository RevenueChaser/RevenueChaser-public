"""Which recorded splits the closes show on another day than their ex-date, or on none (#2648).

A source can date a split the exchange postponed, or list one split under two days. Applied as recorded, every
split-adjusted close, market cap and share count before that day is then off by the ratio (BOLD's 1-for-30, POLA's
1-for-15 and IMTE's 1-for-6 on 22 Dec 2026; GFAI's and GMEX's on two days). ``serving._actions`` asks
:func:`decide` about each split it would apply, moves an Alpaca row to the session the closes show and holds back one
they never show.

The rule was the boards' own (``core.ownership.misdated_splits``, #2399), read by three numbers only."""
from __future__ import annotations

import math
from datetime import date, timedelta

#: The first ex-date that is checked. Fixed, never "the last year": a held-back split would be applied again on the day
#: it left a rolling window.
CHECK_FROM = date(2025, 12, 22)
CHECK_RATIO = 2.5      # checked when it moves the price at least this much; a smaller one is lost in a bad day
SLIP_DAYS = 30         # the price may move this many days after the ex-date (IMTE: 12) or before it (INLF: 27)
#: Held back only when the ex-date's move is under this share of the ratio's log. The live store, 23 Dec 2026: the eight
#: Alpaca splits no close showed moved 0.02 of it or less, OIO's real 1-for-3 (its 6-K: 24 Apr 2026) 0.20, on a day it
#: lost over half. A quarter, the boards' share, held OIO's back.
SHOWN_SHARE = 0.1
HALT_DAYS = 365        # a name with no close in the slip before the ex-date is read from its last one this far back
#: ``corporate_action.not_applied_why`` of a held-back split.
UNSHOWN_WHY = f"the closes do not show this split within {SLIP_DAYS} days of its ex-date (#2648)"


def _less_cash(close: float, was: date, day: date, move: float, cash: list[tuple[date, float]]) -> float:
    amount = max((a for d, a in cash if was < d <= day), default=0.0)
    if amount >= close:
        amount /= move                        # over the whole close: it is per share after the split
    return close - amount if amount < close else close


def decide(units: list[tuple[str, date, float]], closes: dict[str, list[tuple[date, float]]],
           cash: dict[str, list[tuple[date, float]]],
           others: list[tuple[str, date, float]] = ()) -> dict[tuple[str, date], date | None]:
    """The ``units`` the closes do not show on their ex-date: ``{(security_id, ex-date): session}``, the session they
    do show it on, or None.

    ``units``: ``(security_id, ex-date, move)``, one per security and day, ``move`` the factor the close is expected
    to move by (30 for a 1-for-30, 0.1 for a 10-for-1: one over ``corporate_action.ratio``). ``closes``: each
    security's raw closes by day, oldest first. ``cash``: the dividends that may come off the close before. ``others``:
    the applied splits that are not judged (before ``CHECK_FROM``, or under ``CHECK_RATIO``), as ``units``: one whose
    ex-date shows its ratio has taken that move, so a second record of it on another day is not moved there.

    The record stands when the move into the ex-date, over a gap in the closes too (PMI: none for weeks, then 58x at
    a 1-for-50), is nearer to the ratio than to no move. Else the split traded on the session within ``SLIP_DAYS``
    whose move is nearest to the ratio, off it by under a quarter of its log: a wider match is news (SVRE 2.1x, CHGA
    1.9x for a recorded 3). That match also wins over a half-way move into the ex-date: a jump of the ratio itself is
    rarer as news than a 45 % fall. Else the closes say "never", but only when the ex-date's move is under ``SHOWN_SHARE``
    of the way: more can be the split on a bad day. A cash dividend comes off the close before it first (FULC paid 3.61 of
    3.87 on its split day). One move shows one split, the record nearest to it. A unit without a close on both sides
    of the ex-date, or with a gap there and no matching move, stands."""
    slip = timedelta(days=SLIP_DAYS)
    shown: list[tuple] = []             # (days off the record, security, ex-date, day, the session of the move)
    taken: set[tuple[str, date]] = set()
    for sid, ex, factor, judged in [(*u, True) for u in units] + [(*u, False) for u in others]:
        known = closes.get(sid, [])
        near = [c for c in known if ex - slip <= c[0] <= ex + slip]
        gap = not near or near[0][0] >= ex
        if gap:
            near = [c for c in known if ex - slip - timedelta(days=HALT_DAYS) <= c[0] < ex - slip][-1:] + near
        if not near or not near[0][0] < ex <= near[-1][0]:
            continue
        want = math.log(factor)
        moves = [(was, day, math.log(c / _less_cash(p, was, day, factor, cash.get(sid, []))))
                 for (was, p), (day, c) in zip(near, near[1:])]
        move, size = next((day, m) for was, day, m in moves if was < ex <= day)     # into the ex-date
        if not judged:
            if abs(size - want) < abs(want) / 4:
                taken.add((sid, move))
            continue
        day: date | None = ex
        if abs(size - want) >= abs(size):
            other = [(abs(m - want), d) for _, d, m in moves if abs(m - want) < abs(want) / 4]
            if not other and (gap or size / want >= SHOWN_SHARE):
                continue
            day = move = min(other)[1] if other else None
        shown.append((abs((day - ex).days) if day else 0, sid, ex, day, move))
    out: dict[tuple[str, date], date | None] = {}
    for _, sid, ex, day, move in sorted(shown, key=lambda r: r[:3]):
        if move and (sid, move) in taken:
            day = None
        elif move:
            taken.add((sid, move))
        if day != ex:
            out[(sid, ex)] = day
    return out
