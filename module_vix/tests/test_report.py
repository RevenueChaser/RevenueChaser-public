"""Unit tests for the v2 VIX board payload builder: positioning, term structure, history, empty table."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from revenuechaser.core import calendar
from revenuechaser.module_oipd.opd_math import black76_price
from revenuechaser.module_vix import report

SESSION = date(2026, 12, 18)
PRIOR = date(2026, 12, 17)
GREEKS_NOTE_TEXT = ("Greeks are indicative: ThetaData computes VIX option greeks on the VIX spot, not on each "
                    "expiry's VIX future.")


def _row(expiry: date, strike: float, *, call_oi: int = 0, put_oi: int = 0, call_iv=None, put_iv=None,
         dte_days: int | None = None, session: date = SESSION, spot: float | None = 18.5) -> dict:
    return {
        "session_date": session,
        "expiry": expiry,
        "strike": float(strike),
        "dte_days": (expiry - session).days if dte_days is None else dte_days,
        "spot": spot,
        "call_oi": call_oi,
        "put_oi": put_oi,
        "call_iv": call_iv,
        "put_iv": put_iv,
    }


def test_positioning_keeps_the_three_nearest_expiries_and_positive_strikes_only():
    expiries = [SESSION + timedelta(days=n) for n in (5, 12, 19, 40)]
    session_rows = [
        _row(expiries[0], 15, call_oi=10, put_oi=1),
        _row(expiries[0], 17.5, call_oi=0, put_oi=0),                 # zero on both sides: dropped
        _row(expiries[0], 20, call_oi=4, put_oi=5),
        _row(expiries[1], 18, call_oi=1, put_oi=0),
        _row(expiries[2], 19, call_oi=0, put_oi=2),
        _row(expiries[3], 16, call_oi=100, put_oi=0),                 # fourth expiry: outside the three
        _row(SESSION, 15, call_oi=100, put_oi=0),                     # expiry not strictly after the session
        _row(SESSION - timedelta(days=1), 15, call_oi=100, put_oi=0), # already expired
    ]
    prior_rows = [
        _row(expiries[0], 15, call_oi=7, put_oi=2, session=PRIOR),
        _row(expiries[0], 12.5, call_oi=0, put_oi=0, session=PRIOR),   # zero prior: not kept
        _row(expiries[0], 22, call_oi=3, put_oi=0, session=PRIOR),     # prior-only positive strike
    ]
    out = report.positioning_expiries(session_rows, prior_rows, SESSION)
    assert [e["expiry"] for e in out] == [e.isoformat() for e in expiries[:3]]
    assert [e["dte_days"] for e in out] == [5, 12, 19]

    assert [e["new_expiry"] for e in out] == [False, True, True]

    first = out[0]
    assert first["strikes"] == [15.0, 20.0, 22.0]
    assert first["call_oi"] == [10, 4, 0] and first["put_oi"] == [1, 5, 0]
    assert first["call_oi_change"] == [3, 4, -3] and first["put_oi_change"] == [-1, 5, 0]
    assert first["call_oi_total"] == 14 and first["put_oi_total"] == 6
    assert all(isinstance(v, int) for v in first["call_oi"] + first["put_oi"]
               + first["call_oi_change"] + first["put_oi_change"])
    assert all(isinstance(s, float) for s in first["strikes"])

    # A prior-only positive strike stays with current open interest zero and a negative change.
    assert first["strikes"][-1] == 22.0 and first["call_oi"][-1] == 0 and first["call_oi_change"][-1] == -3
    # A strike missing from a known prior expiry counts as zero there: its change is the whole current open interest.
    assert first["call_oi_change"][1] == first["call_oi"][1]
    assert first["put_oi_change"][1] == first["put_oi"][1]


def test_positioning_change_is_null_for_every_strike_of_a_new_expiry():
    new_expiry = SESSION + timedelta(days=30)
    out = report.positioning_expiries(
        [_row(new_expiry, 15, call_oi=9, put_oi=4), _row(new_expiry, 20, call_oi=1, put_oi=2)],
        [_row(SESSION + timedelta(days=7), 15, call_oi=5, put_oi=5, session=PRIOR)],
        SESSION,
    )
    assert [e["expiry"] for e in out] == [new_expiry.isoformat()]
    assert out[0]["call_oi_change"] == [None, None] and out[0]["put_oi_change"] == [None, None]
    assert out[0]["call_oi_total"] == 10 and out[0]["put_oi_total"] == 6


def test_an_expiry_with_no_open_interest_on_either_session_is_not_new():
    """#2568: it keeps no strike, so its change lists are empty; only ``new_expiry`` tells it from a new one."""
    held, listed_today = SESSION + timedelta(days=5), SESSION + timedelta(days=12)
    out = report.positioning_expiries([_row(held, 15), _row(listed_today, 15)], [_row(held, 15, session=PRIOR)], SESSION)
    assert [(e["strikes"], e["call_oi_change"], e["new_expiry"]) for e in out] == [([], [], False), ([], [], True)]


def test_positioning_returns_fewer_than_three_expiries_when_the_chain_has_fewer():
    first, second = SESSION + timedelta(days=4), SESSION + timedelta(days=11)
    out = report.positioning_expiries(
        [_row(second, 16, call_oi=2), _row(first, 15, call_oi=1)], [], SESSION)
    assert [e["expiry"] for e in out] == [first.isoformat(), second.isoformat()]
    assert out[0]["call_oi_change"] == [None] and out[1]["put_oi_change"] == [None]
    assert report.positioning_expiries([], [], SESSION) == []


def _quotes(expiry: date, forward: float, volatility: float, strikes, *, only: str = "CP") -> list[dict]:
    """The contracts of one expiry, each quoted 0.02 around its Black-76 price on ``forward``."""
    settles = datetime(expiry.year, expiry.month, expiry.day, 9, 30, tzinfo=calendar.NY)
    years = (settles - calendar.session_close(SESSION)).total_seconds() / (365 * 86400)
    out = []
    for strike in strikes:
        for right in only:
            price = float(black76_price(forward, strike, years, report.RATE, volatility, right))
            out.append({"expiry": expiry, "strike": float(strike), "right": right,
                        "bid": price - 0.01, "ask": price + 0.01})
    return out


def test_term_takes_the_volatility_at_the_strike_nearest_the_expirys_own_forward():
    """#3002: the VIX stood at 14.82 and its options were priced off futures of 17 and more. The stored call
    volatility at 15 was 2.375, solved on the index; the board showed it as 237.5 %."""
    front, far = SESSION + timedelta(days=5), SESSION + timedelta(days=61)
    rows = [_row(front, 15, call_oi=3, put_oi=1, call_iv=2.375, spot=14.82),
            _row(front, 17, call_oi=4, put_oi=5, call_iv=1.9, spot=14.82),
            _row(far, 15, call_oi=2, put_oi=6, call_iv=2.095, put_iv=0.012, spot=14.82),
            _row(SESSION, 15, call_oi=100, put_oi=100, call_iv=0.1, put_iv=0.1, spot=14.82)]
    strikes = (14, 15, 16, 17, 18, 19, 20)
    quotes = _quotes(front, 17.1, 0.80, strikes) + _quotes(far, 18.8, 0.60, strikes)
    out = report.term_expiries(rows, SESSION, quotes)
    assert [(e["expiry"], e["dte_days"]) for e in out] == [(front.isoformat(), 5), (far.isoformat(), 61)]
    assert [e["atm_strike"] for e in out] == [17.0, 19.0]
    assert abs(out[0]["atm_iv"] - 0.80) < 0.01 and abs(out[1]["atm_iv"] - 0.60) < 0.01
    assert (out[0]["call_oi"], out[0]["put_oi"]) == (7, 6)
    assert all(isinstance(e["call_oi"], int) and isinstance(e["put_oi"], int) for e in out)


def test_term_has_no_volatility_where_no_strike_is_quoted_on_both_sides():
    """#3002: a volatility from the call alone was shown as the expiry's."""
    expiry = SESSION + timedelta(days=12)
    rows = [_row(expiry, 17, call_oi=5, put_oi=5, call_iv=0.8, put_iv=0.9)]
    calls_only = _quotes(expiry, 17.0, 0.8, (16, 17, 18), only="C")
    no_bid = [dict(q, bid=None) for q in _quotes(expiry, 17.0, 0.8, (17,), only="P")]      # stored as NULL
    crossed = [dict(q, bid=9.0) for q in _quotes(expiry, 17.0, 0.8, (18,), only="P")]
    for quotes in ([], calls_only, calls_only + no_bid + crossed):
        [got] = report.term_expiries(rows, SESSION, quotes)
        assert got["atm_strike"] is None and got["atm_iv"] is None and got["call_oi"] == 5
    assert report.term_expiries([], SESSION, calls_only) == []


def test_term_takes_no_price_from_an_empty_market():
    """Two quotes as wide as the market allows have the same mid at any strike, so strike 85 looks at the money with the
    VIX at 15 (seen on 28 May 2026). The expiry's real quotes are used; without any it has no volatility."""
    expiry = SESSION + timedelta(days=33)
    rows = [_row(expiry, 17, call_oi=5, put_oi=5)]
    empty_market = [
        {"expiry": expiry, "strike": 85.0, "right": right, "bid": 0.05, "ask": 40.0} for right in "CP"
    ]
    [got] = report.term_expiries(rows, SESSION, empty_market + _quotes(expiry, 17.3, 0.8, (15, 16, 17, 18)))
    assert got["atm_strike"] == 17.0 and abs(got["atm_iv"] - 0.8) < 0.01
    [got] = report.term_expiries(rows, SESSION, empty_market)
    assert got["atm_strike"] is None and got["atm_iv"] is None
    # Only strikes far from the forward have a real quote on both sides: not at the money, so no value either.
    no_bid = [dict(q, bid=None) for q in _quotes(expiry, 17.3, 0.8, (15, 16, 17, 18, 19))]
    [got] = report.term_expiries(rows, SESSION, no_bid + _quotes(expiry, 17.3, 0.8, (13, 25)))
    assert got["atm_strike"] is None and got["atm_iv"] is None


def test_term_takes_a_wide_quote_only_where_no_tight_one_is_at_the_money():
    """A call at 0.44 / 0.96 and a put at 0.60 / 0.85 have nearly the same mid, but both say little."""
    expiry = SESSION + timedelta(days=5)
    rows = [_row(expiry, 17, call_oi=5, put_oi=5)]
    wide = [{"expiry": expiry, "strike": 17.5, "right": "C", "bid": 0.44, "ask": 0.96},
            {"expiry": expiry, "strike": 17.5, "right": "P", "bid": 0.60, "ask": 0.85}]
    [got] = report.term_expiries(rows, SESSION, wide + _quotes(expiry, 17.1, 0.8, (15, 16, 17, 18, 19)))
    assert got["atm_strike"] == 17.0 and abs(got["atm_iv"] - 0.8) < 0.01
    [got] = report.term_expiries(rows, SESSION, wide)
    assert got["atm_strike"] == 17.5 and got["atm_iv"] is not None
    [got] = report.term_expiries(rows, SESSION, [dict(q, ask=q["ask"] * 1.2) for q in wide])
    assert got["atm_iv"] is None, "over 0.75 of the mid"


def test_term_counts_the_time_from_the_early_close_of_a_half_day():
    half_day, expiry = date(2026, 12, 24), date(2026, 12, 28)
    settles = datetime(2026, 12, 28, 9, 30, tzinfo=calendar.NY)
    years = (settles - datetime(2026, 12, 24, 13, 0, tzinfo=calendar.NY)).total_seconds() / (365 * 86400)
    quotes = [{"strike": 17.0, "right": r, "bid": p - 0.001, "ask": p + 0.001}
              for r in "CP" for p in [float(black76_price(17.1, 17.0, years, report.RATE, 0.8, r))]]
    strike, volatility = report.atm_volatility(quotes, half_day, expiry)
    assert strike == 17.0 and abs(volatility - 0.8) < 0.001


def test_term_keeps_the_nearest_strike_when_the_call_costs_several_times_the_put():
    """One day before settlement the strikes lie far apart against the expected move (10 Mar 2026 and 22 Dec 2026)."""
    expiry = SESSION + timedelta(days=1)
    quotes = _quotes(expiry, 17.4, 0.8, (15, 16, 17, 18, 19))
    call, put = (next(q["bid"] for q in quotes if q["strike"] == 17.0 and q["right"] == right) for right in "CP")
    assert call > 4 * put
    [got] = report.term_expiries([_row(expiry, 17, call_oi=5, put_oi=5)], SESSION, quotes)
    assert got["atm_strike"] == 17.0 and abs(got["atm_iv"] - 0.8) < 0.02


def test_history_keeps_the_last_365_calendar_days_of_front_rows_oldest_first():
    rows = [
        {"session_date": SESSION - timedelta(days=366), "call_oi": 99, "spot": 10.0},
        {"session_date": SESSION - timedelta(days=365), "call_oi": 5, "spot": 15.0},
        {"session_date": SESSION - timedelta(days=10), "call_oi": 20, "spot": 20.0},
        {"session_date": SESSION, "call_oi": 25, "spot": 21.5},
    ]
    out = report.history_series(rows, SESSION)
    assert out["sessions"] == [d.isoformat() for d in (
        SESSION - timedelta(days=365), SESSION - timedelta(days=10), SESSION)]
    assert out["front_call_oi"] == [5, 20, 25]
    assert out["vix_close"] == [15.0, 20.0, 21.5]
    assert all(isinstance(v, int) for v in out["front_call_oi"])

    # A reference later than the rows moves the 365-day window with it.
    late = report.history_series(rows, SESSION + timedelta(days=10))
    assert late["sessions"] == [d.isoformat() for d in (SESSION - timedelta(days=10), SESSION)]
    assert report.history_series([], SESSION) == {"sessions": [], "front_call_oi": [], "vix_close": []}


def test_an_empty_table_is_an_empty_payload_with_null_sessions():
    payload = report.board_payload([], [], [], [])
    assert payload == {
        "session": None,
        "prior_session": None,
        "oi_date": None,
        "prior_oi_date": None,
        "spot": None,
        "greeks_note": report.GREEKS_NOTE,
        "positioning": {"expiries": []},
        "term": {"expiries": []},
        "history": {"sessions": [], "front_call_oi": [], "vix_close": []},
    }
    assert payload["greeks_note"] == GREEKS_NOTE_TEXT
    json.dumps(payload, allow_nan=False)


def test_board_payload_is_plain_json_with_sessions_spot_and_history():
    expiry = SESSION + timedelta(days=30)
    session_rows = [
        _row(expiry, 15, call_oi=10, put_oi=2, call_iv=0.3, put_iv=0.4, dte_days=30),
        _row(expiry, 20, call_oi=1, put_oi=1, call_iv=float("nan"), put_iv=0.35, dte_days=30),
    ]
    prior_rows = [_row(expiry, 15, call_oi=6, put_oi=1, session=PRIOR, dte_days=31)]
    history_rows = [
        {"session_date": PRIOR, "call_oi": 7, "spot": 17.9},
        {"session_date": SESSION, "call_oi": 11, "spot": float("nan")},
    ]
    quotes = _quotes(expiry, 17.6, 0.7, (15, 17, 18, 20))
    payload = report.board_payload(session_rows, prior_rows, history_rows, [SESSION, PRIOR], quotes)
    assert payload["session"] == SESSION.isoformat()
    assert payload["prior_session"] == PRIOR.isoformat()
    assert payload["spot"] == 18.5 and isinstance(payload["spot"], float)
    assert payload["greeks_note"] == GREEKS_NOTE_TEXT
    assert payload["history"] == {
        "sessions": [PRIOR.isoformat(), SESSION.isoformat()],
        "front_call_oi": [7, 11],
        "vix_close": [17.9, None],          # NaN is never written to JSON
    }
    assert payload["term"]["expiries"][0]["expiry"] == expiry.isoformat()
    assert payload["term"]["expiries"][0]["call_oi"] == 11
    assert payload["term"]["expiries"][0]["atm_strike"] == 18.0
    assert abs(payload["term"]["expiries"][0]["atm_iv"] - 0.7) < 0.01
    text = json.dumps(payload, allow_nan=False)
    assert "NaN" not in text and "Infinity" not in text
    # One session only: no prior session.
    single = report.board_payload(session_rows, [], [], [SESSION])
    assert single["session"] == SESSION.isoformat() and single["prior_session"] is None


def test_open_interest_is_dated_by_its_own_close_not_by_the_session():
    """ThetaData reports a session's open interest as of the trading day before (M47): the payload carries that day."""
    expiry = SESSION + timedelta(days=30)
    today = [dict(_row(expiry, 15, call_oi=3), oi_date=PRIOR)]
    before = [dict(_row(expiry, 15, call_oi=2, session=PRIOR), oi_date=PRIOR - timedelta(days=1))]
    payload = report.board_payload(today, before, [], [SESSION, PRIOR])
    assert payload["oi_date"] == PRIOR.isoformat()
    assert payload["prior_oi_date"] == (PRIOR - timedelta(days=1)).isoformat()
    assert report.board_payload(today, [], [], [SESSION])["prior_oi_date"] is None
