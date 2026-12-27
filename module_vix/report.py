"""Payload builder for the v2 VIX board: pure functions over row dicts, no I/O.

The rows are what ``rcdata.read`` returns: ``vix_chain_expiry_strike`` for the current and prior session, and
``vix_front_history`` for the history series; and the session's contracts with their closing quotes
(``thetadata_vix_chain.closing_quotes``) for the at-the-money volatility. Everything here is plain JSON — finite
floats or ``None``, integers for open interest, ISO date strings — so the envelope and the Android contract can carry
it without a custom encoder.

Four pieces, each its own function so tests and later renderers can ask for one:

- :func:`positioning_expiries`: the three nearest expiries with per-strike open interest and its day-over-day
  change (``None`` for an expiry the prior session did not hold);
- :func:`term_expiries`: every expiry's totals and at-the-money implied volatility, on that expiry's own forward
  (:func:`atm_volatility`);
- :func:`history_series`: the front MONTHLY expiry's call open interest and VIX close over the last 365 calendar days;
- :func:`board_payload`: the whole payload ``module_vix/build.py`` writes.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

from revenuechaser.core import calendar
from revenuechaser.module_oipd.opd_math import implied_vol_black76

#: Shown on the board: ThetaData prices the VIX option greeks on the VIX spot, not on each expiry's future.
GREEKS_NOTE = ("Greeks are indicative: ThetaData computes VIX option greeks on the VIX spot, not on each "
               "expiry's VIX future.")

#: At most this many nearest expiries carry the positioning detail.
POSITIONING_EXPIRIES = 3

#: The history window: the last 365 calendar days of sessions up to and including the reference session.
HISTORY_DAYS = 365

#: A VIX option stops with the opening auction of its expiry morning, not at that day's close.
SETTLES_AT = time(9, 30)

#: The rate of our other option maths (``alpaca_chain.R``). It hardly matters here: the forward comes from the quotes.
RATE = 0.04

#: The widest quote taken, as a share of its mid; the second only where the first finds nothing. Measured on 80
#: sessions of 2026 at the 16:14 quote (#3002): 0.5 alone left the front expiry empty on 3 of them, 0.75 on none.
MAX_REL_SPREADS = (0.5, 0.75)


def _as_day(value: Any) -> date | None:
    """A row's date column (a ``date`` or ISO string) as a ``date``; ``None`` for a missing or unreadable value."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _iso(value: Any) -> str | None:
    day = _as_day(value)
    return day.isoformat() if day is not None else None


def _to_float(value: Any) -> float | None:
    """A finite float or ``None`` (NaN and infinity are never written to JSON)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _oi(value: Any) -> int:
    """Open interest as a plain integer; a missing or null count is zero."""
    if value is None or isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _dte_days(rows: Iterable[dict], expiry: str, session: str | None) -> int:
    """The rows' own ``dte_days`` (all rows of one chain share it), else the calendar gap between the two dates."""
    for row in rows:
        value = row.get("dte_days")
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                pass
    expiry_day, session_day = _as_day(expiry), _as_day(session)
    if expiry_day is not None and session_day is not None:
        return (expiry_day - session_day).days
    return 0


def _session_of(rows: Iterable[dict], sessions: Iterable[Any] | None = None) -> tuple[str | None, str | None]:
    """``(session, prior_session)`` ISO strings from ``vix_sessions(2)``, falling back to the rows' newest session."""
    listed = list(sessions or [])
    session = _as_day(listed[0]) if listed else None
    prior = _as_day(listed[1]) if len(listed) > 1 else None
    if session is None:
        days = [d for d in (_as_day(r.get("session_date")) for r in rows) if d is not None]
        if days:
            session = max(days)
    return (_iso(session), _iso(prior))


def _oi_date_of(rows: Iterable[dict]) -> str | None:
    """The session whose close the open interest is: ThetaData reports a session's open interest as of the trading day
    before it (``thetadata_spx_chain.oi_date_of``, M47), so the board dates its open interest by this, not by the
    session."""
    days = [d for d in (_as_day(r.get("oi_date")) for r in rows) if d is not None]
    return max(days).isoformat() if days else None


def _spot_of(rows: Iterable[dict]) -> float | None:
    """The session's VIX spot from the chain rows, as a finite float; ``None`` when no row carries one."""
    for row in rows:
        spot = _to_float(row.get("spot"))
        if spot is not None:
            return spot
    return None


def positioning_expiries(session_rows: Iterable[dict], prior_rows: Iterable[dict],
                         session: Any) -> list[dict]:
    """Up to three nearest expiries strictly after ``session`` with per-strike open interest and its change.

    Each expiry is ``{expiry, dte_days, new_expiry, call_oi_total, put_oi_total, strikes, call_oi, put_oi,
    call_oi_change, put_oi_change}``; ``new_expiry`` is true when the prior session did not hold it. Strikes ascend
    and a strike stays only while its call or put open interest is positive on the session or the prior session. The
    change is the current session minus the prior session at the same expiry and strike; it is ``None`` on every
    strike of a new expiry, and a strike the prior session's chain did not list counts as zero there, so its change
    is the whole current open interest.
    """
    session_iso = _iso(session)
    if session_iso is None:
        return []

    current: dict[str, list[dict]] = {}
    for row in session_rows or []:
        expiry = _iso(row.get("expiry"))
        if expiry is None or expiry <= session_iso:
            continue
        current.setdefault(expiry, []).append(row)

    prior: dict[str, dict[float, dict]] = {}
    for row in prior_rows or []:
        expiry = _iso(row.get("expiry"))
        strike = _to_float(row.get("strike"))
        if expiry is None or strike is None:
            continue
        prior.setdefault(expiry, {})[strike] = row

    out: list[dict] = []
    for expiry in sorted(current)[:POSITIONING_EXPIRIES]:
        rows = current[expiry]
        at_strike: dict[float, list[dict]] = {}
        for row in rows:
            strike = _to_float(row.get("strike"))
            if strike is None:
                continue
            at_strike.setdefault(strike, []).append(row)
        prior_at_strike = prior.get(expiry)
        prior_known = prior_at_strike is not None
        if prior_at_strike is None:
            prior_at_strike = {}

        strikes: list[float] = []
        call_oi: list[int] = []
        put_oi: list[int] = []
        call_change: list[int | None] = []
        put_change: list[int | None] = []
        for strike in sorted(set(at_strike) | set(prior_at_strike)):
            cur_rows = at_strike.get(strike, [])
            cur_call = sum(_oi(r.get("call_oi")) for r in cur_rows)
            cur_put = sum(_oi(r.get("put_oi")) for r in cur_rows)
            before = prior_at_strike.get(strike)
            old_call = _oi(before.get("call_oi")) if before is not None else 0
            old_put = _oi(before.get("put_oi")) if before is not None else 0
            if not (cur_call > 0 or cur_put > 0 or old_call > 0 or old_put > 0):
                continue
            strikes.append(float(strike))
            call_oi.append(int(cur_call))
            put_oi.append(int(cur_put))
            call_change.append(int(cur_call - old_call) if prior_known else None)
            put_change.append(int(cur_put - old_put) if prior_known else None)

        out.append({
            "expiry": expiry,
            "dte_days": _dte_days(rows, expiry, session_iso),
            "new_expiry": not prior_known,
            "call_oi_total": int(sum(_oi(r.get("call_oi")) for r in rows)),
            "put_oi_total": int(sum(_oi(r.get("put_oi")) for r in rows)),
            "strikes": strikes,
            "call_oi": call_oi,
            "put_oi": put_oi,
            "call_oi_change": call_change,
            "put_oi_change": put_change,
        })
    return out


def atm_volatility(quotes: Iterable[dict], session: Any, expiry: Any) -> tuple[float | None, float | None]:
    """``(strike, volatility)`` at the money for one expiry's contracts, or ``(None, None)``.

    A VIX option is priced off the VIX future of its own expiry, so neither the strike nearest the VIX index nor a
    volatility solved on the index says anything (#3002: 237.5 % shown where VVIX was 79). The quotes carry the
    forward themselves: ``C - P = e^{-rT} (F - K)``, so the strike whose call and put mids lie closest together is
    the one nearest the forward, and the two mids give ``F``. The volatility is Black-76 on that ``F``; by the same
    parity the call and the put have the same one.

    A strike takes part only with a quote on both sides, each no wider than ``MAX_REL_SPREADS``: the mid of an empty
    market (0.05 bid, 40 asked) is no price, and two of them side by side look at the money at any strike. The one
    taken must be at the money too: its forward lies within one listed strike of it. Where only a far strike is quoted
    (28 May 2026: 85 with the VIX at 15.74), the expiry has no value.
    """
    session_day, expiry_day = _as_day(session), _as_day(expiry)
    if session_day is None or expiry_day is None or not calendar.is_trading_day(session_day):
        return None, None
    listed: set[float] = set()
    legs: dict[float, dict[str, tuple[float, float]]] = {}          # strike -> right -> (mid, width over mid)
    for row in quotes:
        strike, bid, ask = (_to_float(row.get(k)) for k in ("strike", "bid", "ask"))
        if strike is None:
            continue
        listed.add(strike)
        if bid is not None and ask is not None and 0 < bid <= ask:
            mid = (bid + ask) / 2.0
            legs.setdefault(strike, {})[row["right"]] = (mid, (ask - bid) / mid)
    settles = datetime.combine(expiry_day, SETTLES_AT, tzinfo=calendar.NY)
    years = (settles - calendar.market_close(session_day)).total_seconds() / (365 * 86400)
    for cap in MAX_REL_SPREADS:
        pairs = [(strike, m["C"][0], m["P"][0]) for strike, m in legs.items()
                 if len(m) == 2 and max(m["C"][1], m["P"][1]) <= cap]
        if not pairs:
            continue
        strike, call, put = min(pairs, key=lambda p: (abs(p[1] - p[2]), p[0]))
        forward = strike + math.exp(RATE * years) * (call - put)
        if any(strike < other < forward or forward < other < strike for other in listed):
            continue
        volatility = implied_vol_black76(forward, strike, years, RATE, call, "C")
        if volatility:
            return strike, volatility
    return None, None


def term_expiries(session_rows: Iterable[dict], session: Any, quotes: Iterable[dict]) -> list[dict]:
    """Every expiry strictly after ``session`` with totals and at-the-money implied volatility.

    Each expiry is ``{expiry, dte_days, atm_strike, atm_iv, call_oi, put_oi}``; ``atm_strike`` and ``atm_iv`` (a
    fraction) are :func:`atm_volatility` of its contracts in ``quotes``, both ``None`` where that has no answer.
    """
    session_iso = _iso(session)
    if session_iso is None:
        return []

    grouped: dict[str, list[dict]] = {}
    for row in session_rows or []:
        expiry = _iso(row.get("expiry"))
        if expiry is None or expiry <= session_iso:
            continue
        grouped.setdefault(expiry, []).append(row)
    quoted: dict[str | None, list[dict]] = {}
    for row in quotes or []:
        quoted.setdefault(_iso(row.get("expiry")), []).append(row)

    out: list[dict] = []
    for expiry in sorted(grouped):
        rows = grouped[expiry]
        atm_strike, atm_iv = atm_volatility(quoted.get(expiry, []), session_iso, expiry)
        out.append({
            "expiry": expiry,
            "dte_days": _dte_days(rows, expiry, session_iso),
            "atm_strike": atm_strike,
            "atm_iv": atm_iv,
            "call_oi": int(sum(_oi(r.get("call_oi")) for r in rows)),
            "put_oi": int(sum(_oi(r.get("put_oi")) for r in rows)),
        })
    return out


def history_series(history_rows: Iterable[dict], latest: Any = None) -> dict:
    """The last 365 calendar days of front-expiry call open interest and VIX close.

    Returns ``{"sessions": [...], "front_call_oi": [...], "vix_close": [...]}``, oldest session first, from the rows
    ``vix_front_history`` returns (``session_date``, ``call_oi``, ``spot``). The window ends at ``latest`` when it is
    later than every row's session, else at the newest row's session; the first day kept is ``end - 365 days``.
    """
    rows = [(d, r) for r in (history_rows or []) if (d := _as_day(r.get("session_date"))) is not None]
    end = _as_day(latest)
    if rows:
        newest = max(d for d, _ in rows)
        end = max(end, newest) if end is not None else newest
    if end is None:
        return {"sessions": [], "front_call_oi": [], "vix_close": []}
    start = end - timedelta(days=HISTORY_DAYS)
    kept = sorted(((d, r) for d, r in rows if start <= d <= end), key=lambda pair: pair[0])
    return {
        "sessions": [d.isoformat() for d, _ in kept],
        "front_call_oi": [int(_oi(r.get("call_oi"))) for _, r in kept],
        "vix_close": [_to_float(r.get("spot")) for _, r in kept],
    }


def board_payload(session_rows: Iterable[dict], prior_rows: Iterable[dict],
                  history_rows: Iterable[dict], sessions: Iterable[Any] | None,
                  quotes: Iterable[dict] = ()) -> dict:
    """The v2 VIX board's payload, plain JSON: session, positioning, term structure and history.

    ``sessions`` is what ``rcdata.read.vix_sessions(2)`` returned (newest first; a second session is the prior one), and
    ``quotes`` the session's contracts with their closing quotes; without them no expiry has an at-the-money volatility.
    An empty table yields null sessions and spot, empty expiry lists and empty history series.
    """
    session_rows = list(session_rows or [])
    prior_rows = list(prior_rows or [])
    history_rows = list(history_rows or [])
    session, prior_session = _session_of(session_rows, sessions)
    spot = _spot_of(session_rows)
    return {
        "session": session,
        "prior_session": prior_session,
        "oi_date": _oi_date_of(session_rows),
        "prior_oi_date": _oi_date_of(prior_rows),
        "spot": spot,
        "greeks_note": GREEKS_NOTE,
        "positioning": {"expiries": positioning_expiries(session_rows, prior_rows, session)},
        "term": {"expiries": term_expiries(session_rows, session, quotes)},
        "history": history_series(history_rows, session),
    }
