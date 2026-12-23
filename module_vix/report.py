"""Payload builder for the v2 VIX board: pure functions over row dicts, no I/O.

The rows are what ``rcdata.read`` returns: ``vix_chain_expiry_strike`` for the current and prior session, and
``vix_front_history`` for the history series. Everything here is plain JSON — finite floats or ``None``, integers for
open interest, ISO date strings — so the envelope and the Android contract can carry it without a custom encoder.

Four pieces, each its own function so tests and later renderers can ask for one:

- :func:`positioning_expiries`: the three nearest expiries with per-strike open interest and its day-over-day
  change (``None`` for an expiry the prior session did not hold);
- :func:`term_expiries`: every expiry's totals and at-the-money implied volatility (the strike nearest spot, the
  mean of its call and put IVs where both exist);
- :func:`history_series`: the front MONTHLY expiry's call open interest and VIX close over the last 365 calendar days;
- :func:`board_payload`: the whole payload ``module_vix/build.py`` writes.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Iterable

#: Shown on the board: ThetaData prices the VIX option greeks on the VIX spot, not on each expiry's future.
GREEKS_NOTE = ("Greeks are indicative: ThetaData computes VIX option greeks on the VIX spot, not on each "
               "expiry's VIX future.")

#: At most this many nearest expiries carry the positioning detail.
POSITIONING_EXPIRIES = 3

#: The history window: the last 365 calendar days of sessions up to and including the reference session.
HISTORY_DAYS = 365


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


def term_expiries(session_rows: Iterable[dict], session: Any, spot: Any) -> list[dict]:
    """Every expiry strictly after ``session`` with totals and at-the-money implied volatility.

    Each expiry is ``{expiry, dte_days, atm_strike, atm_iv, call_oi, put_oi}``. ``atm_strike`` is the strike nearest
    the session spot (lower strike on a tie); its ``atm_iv`` is a fraction, the mean of the call and put IVs at that
    strike where both exist, the one that exists when only one is present, else ``None``. Without a spot there is no
    at-the-money strike or IV.
    """
    session_iso = _iso(session)
    if session_iso is None:
        return []
    spot_value = _to_float(spot)

    grouped: dict[str, list[dict]] = {}
    for row in session_rows or []:
        expiry = _iso(row.get("expiry"))
        if expiry is None or expiry <= session_iso:
            continue
        grouped.setdefault(expiry, []).append(row)

    out: list[dict] = []
    for expiry in sorted(grouped):
        rows = grouped[expiry]
        atm_strike: float | None = None
        atm_iv: float | None = None
        if spot_value is not None:
            # Only strikes that carry an IV: a listed strike with no open interest has none, and taking it would leave
            # a gap where the next strike has the number (review of #2562).
            candidates = []
            for row in rows:
                strike = _to_float(row.get("strike"))
                if strike is not None and (_to_float(row.get("call_iv")) is not None
                                           or _to_float(row.get("put_iv")) is not None):
                    candidates.append((strike, row))
            if candidates:
                strike, row = min(candidates, key=lambda pair: (abs(pair[0] - spot_value), pair[0]))
                atm_strike = float(strike)
                call_iv = _to_float(row.get("call_iv"))
                put_iv = _to_float(row.get("put_iv"))
                if call_iv is not None and put_iv is not None:
                    atm_iv = (call_iv + put_iv) / 2.0
                elif call_iv is not None:
                    atm_iv = call_iv
                elif put_iv is not None:
                    atm_iv = put_iv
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
                  history_rows: Iterable[dict], sessions: Iterable[Any] | None) -> dict:
    """The v2 VIX board's payload, plain JSON: session, positioning, term structure and history.

    ``sessions`` is what ``rcdata.read.vix_sessions(2)`` returned (newest first; a second session is the prior one).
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
        "term": {"expiries": term_expiries(session_rows, session, spot)},
        "history": history_series(history_rows, session),
    }
