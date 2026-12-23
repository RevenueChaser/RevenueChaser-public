"""Unit tests for the v2 VIX board payload builder: positioning, term structure, history, empty table."""
from __future__ import annotations

import json
from datetime import date, timedelta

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


def test_term_uses_the_strike_nearest_spot_and_combines_call_and_put_iv():
    near, put_only, call_only, no_iv = [SESSION + timedelta(days=n) for n in (7, 14, 21, 28)]
    rows = [
        _row(near, 15, call_oi=3, put_oi=1, call_iv=0.20, put_iv=0.30),
        _row(near, 20, call_oi=4, put_oi=5, call_iv=0.40, put_iv=0.60),
        _row(put_only, 18, call_oi=2, put_oi=6, call_iv=None, put_iv=0.35),
        _row(call_only, 19, call_oi=1, put_oi=7, call_iv=0.25, put_iv=None),
        _row(no_iv, 21, call_oi=8, put_oi=9, call_iv=None, put_iv=None),
        _row(SESSION, 18, call_oi=100, put_oi=100, call_iv=0.1, put_iv=0.1),
    ]
    out = report.term_expiries(rows, SESSION, 17.6)
    assert [e["expiry"] for e in out] == [e.isoformat() for e in (near, put_only, call_only, no_iv)]
    assert [e["dte_days"] for e in out] == [7, 14, 21, 28]

    assert out[0]["atm_strike"] == 20.0 and out[0]["atm_iv"] == 0.5       # nearest to 17.6; mean of .4 and .6
    assert out[0]["call_oi"] == 7 and out[0]["put_oi"] == 6
    assert out[1]["atm_strike"] == 18.0 and out[1]["atm_iv"] == 0.35     # only the put IV exists
    assert out[2]["atm_strike"] == 19.0 and out[2]["atm_iv"] == 0.25     # only the call IV exists
    assert out[3]["atm_strike"] is None and out[3]["atm_iv"] is None   # no strike of the expiry carries an IV
    assert all(isinstance(e["call_oi"], int) and isinstance(e["put_oi"], int) for e in out)

    # A nearer strike listed with no IV (no open interest) does not take the at-the-money place from one with an IV.
    gap = SESSION + timedelta(days=35)
    nearer_empty = [_row(gap, 17.5, call_oi=0, put_oi=0), _row(gap, 17, call_oi=5, put_oi=5, call_iv=0.8, put_iv=0.9)]
    picked = report.term_expiries(nearer_empty, SESSION, 17.39)[0]
    assert picked["atm_strike"] == 17.0 and abs(picked["atm_iv"] - 0.85) < 1e-12

    without_spot = report.term_expiries(rows, SESSION, None)
    assert all(e["atm_strike"] is None and e["atm_iv"] is None for e in without_spot)
    assert report.term_expiries([], SESSION, 18.0) == []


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
    payload = report.board_payload(session_rows, prior_rows, history_rows, [SESSION, PRIOR])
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
    assert payload["term"]["expiries"][0]["atm_iv"] == 0.35   # the NaN call IV is treated as absent, put IV remains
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
