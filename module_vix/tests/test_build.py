"""Unit tests for ``module_vix/build.py``: reading the two sessions, the history window and the written payload."""
from __future__ import annotations

import json
from datetime import date, timedelta

from revenuechaser.module_vix import build, report

SESSION = date(2026, 12, 18)
PRIOR = date(2026, 12, 17)
EXPIRY = date(2027, 1, 20)


def _row(session: date, expiry: date, strike: float, *, call_oi=0, put_oi=0, call_iv=None, put_iv=None) -> dict:
    return {"session_date": session, "expiry": expiry, "strike": strike,
            "dte_days": (expiry - session).days, "spot": 18.5,
            "call_oi": call_oi, "put_oi": put_oi, "call_iv": call_iv, "put_iv": put_iv}


def test_placeholder_html_is_a_minimal_english_signpost():
    html = build.placeholder_html()
    assert build.PLACEHOLDER_SENTENCE == "The VIX board is a v2 board: open it on the v2 door."
    assert build.PLACEHOLDER_SENTENCE in html
    assert html.startswith("<!doctype html>") and "<html" in html and "</html>" in html
    assert "<script" not in html


def test_run_reads_two_sessions_and_writes_the_bespoke_payload_with_the_session_as_asof(monkeypatch):
    calls = {}

    def sessions(limit=None):
        calls["sessions"] = limit
        return [SESSION, PRIOR]

    monkeypatch.setattr(build.read, "vix_sessions", sessions)

    def chain(session, *args, **kwargs):
        calls.setdefault("chain", []).append(session)
        return ([_row(SESSION, EXPIRY, 15.0, call_oi=10, put_oi=2, call_iv=0.3, put_iv=0.4),
                 _row(SESSION, EXPIRY, 20.0, call_oi=4, put_oi=1)]
                if session == SESSION else
                [_row(PRIOR, EXPIRY, 15.0, call_oi=6, put_oi=1, call_iv=0.2, put_iv=0.3)])

    monkeypatch.setattr(build.read, "vix_chain_expiry_strike", chain)

    def history(start):
        calls["history_start"] = start
        return [{"session_date": SESSION, "call_oi": 14, "spot": 18.5}]

    monkeypatch.setattr(build.read, "vix_front_history", history)
    monkeypatch.setattr(build, "closing_quotes", lambda session: calls.update(quotes=session) or [
        {"expiry": EXPIRY, "strike": 18.0, "right": right, "eod_bid": 1.4, "eod_ask": 1.6} for right in "CP"])
    captured = {}

    def fake_write(path, html, payload, **kwargs):
        captured.update(path=path, html=html, payload=payload, **kwargs)
        return path

    monkeypatch.setattr(build.reporting_common, "write_board", fake_write)
    got = build.run()
    assert got == build.runners.VIX_LATEST
    assert calls["sessions"] == 2
    assert calls["chain"] == [SESSION, PRIOR] and calls["quotes"] == SESSION
    assert calls["history_start"] == SESSION - timedelta(days=report.HISTORY_DAYS)
    assert captured["path"] == build.runners.VIX_LATEST
    assert captured["board"] == "module_vix"
    assert captured["renderer"] == build.v2_envelope.BESPOKE
    assert captured["asof"] == SESSION
    assert build.PLACEHOLDER_SENTENCE in captured["html"]
    payload = captured["payload"]
    assert payload["session"] == SESSION.isoformat()
    assert payload["prior_session"] == PRIOR.isoformat()
    assert payload["spot"] == 18.5
    assert payload["positioning"]["expiries"][0]["call_oi_change"] == [4, 4]
    assert payload["term"]["expiries"][0]["atm_strike"] == 18.0 and 0.5 < payload["term"]["expiries"][0]["atm_iv"] < 1.0
    assert payload["history"] == {"sessions": [SESSION.isoformat()], "front_call_oi": [14], "vix_close": [18.5]}
    json.dumps(payload, allow_nan=False)


def test_run_with_an_empty_table_still_writes_an_empty_payload_board(monkeypatch):
    calls = []

    def sessions(limit=None):
        calls.append(("sessions", limit))
        return []

    monkeypatch.setattr(build.read, "vix_sessions", sessions)
    monkeypatch.setattr(build.read, "vix_chain_expiry_strike",
                        lambda *a, **k: calls.append(("chain", a)) or [])
    monkeypatch.setattr(build.read, "vix_front_history", lambda *a, **k: calls.append(("history", a)) or [])
    captured = {}

    def fake_write(path, html, payload, **kwargs):
        captured.update(path=path, html=html, payload=payload, **kwargs)
        return path

    monkeypatch.setattr(build.reporting_common, "write_board", fake_write)
    assert build.run() == build.runners.VIX_LATEST
    assert calls == [("sessions", 2)]
    assert captured["asof"] is None
    assert captured["payload"] == report.board_payload([], [], [], [])
    assert build.PLACEHOLDER_SENTENCE in captured["html"]
