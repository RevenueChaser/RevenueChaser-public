"""#3046, #3010: a week whose Friday is a market holiday (25 December 2026, 1 January 2027, 26 March 2027).

The board has one target day, the last session of the week, and everything that looks at the week reads it: the priced
structures, the target walls, the week's gamma, the header, the score, the week's close mark. The rows are invented.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_spx_gamma import brier, chain_day, hourly, render, run as spx_run, store, v2_split
from revenuechaser.module_spx_gamma.engines.prediction_engine import scenario_extraction
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot
from revenuechaser.module_spx_gamma.summary import build_summary

SPOT = 6800.0
LISTED = [date(2026, 12, d) for d in (18, 21, 22, 23, 24, 28, 29, 30, 31)] + [date(2027, 1, 4), date(2027, 1, 8)]
BANDS = {"consolidation": (7300.0, 7400.0), "upside": (7400.0, 7500.0), "downside": (7200.0, 7300.0)}
P = {"Consolidation": 0.35, "Upside": 0.30, "Downside": 0.35}


def _rows(session: date, expiries=LISTED) -> list[dict]:
    """A chain with the same book on every expiry after ``session``: puts heavy below spot, calls above."""
    out = []
    for e in (e for e in expiries if e > session):
        for i in range(-20, 21):
            strike = SPOT + 25 * i
            call, put = (400 if i > 0 else 50) + (900 if i == 4 else 0), (400 if i < 0 else 50) + (900 if i == -4 else 0)
            out.append({"session_date": session, "expiry": e, "strike": strike, "dte": 1, "dte_days": (e - session).days,
                        "spot": SPOT, "call_oi": call, "put_oi": put, "call_volume": 1, "put_volume": 1,
                        "call_iv": 0.2, "put_iv": 0.2, "call_gamma_oi": call * 1e6, "put_gamma_oi": -put * 1e6,
                        "call_gex": call * 1.0, "put_gex": -put * 1.0, "call_delta": 50.0 * call, "put_delta": -50.0 * put,
                        "call_charm": 1.0, "put_charm": 1.0, "call_vanna": 1.0, "put_vanna": 1.0})
    return out


def _snapshot(session: date, expiries=LISTED) -> dict:
    raw = chain_day.raw(session, _rows(session, expiries))
    raw["economic_calendar"] = {"data": [{"type": "report", "time": f"{e}T13:30:00Z", "event": f"Report {e}"}
                                         for e in LISTED]}
    raw["_meta"] = {"effective_date": session.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(session)}
    return normalize_snapshot(raw, session.isoformat())


@pytest.mark.parametrize("session, target", [
    (date(2026, 12, 14), "2026-12-18"),      # a normal week
    (date(2026, 12, 18), "2026-12-24"),      # its last session looks at the week of the holiday
    (date(2026, 12, 21), "2026-12-24"),
    (date(2026, 12, 23), "2026-12-24"),
    (date(2026, 12, 24), "2026-12-31"),      # the holiday week's last session, and the next holiday week
    (date(2026, 12, 30), "2026-12-31"),
    (date(2026, 12, 31), "2027-01-08"),
])
def test_every_part_of_the_page_reads_the_same_target_day(session, target):
    snap = _snapshot(session)
    page = render.build_context(snap)
    brier.record_probs(session.isoformat(), P, bands=BANDS)
    read = {"structures": page["structures"]["expiry"], "walls": snap["target_expiry_walls"]["expiry"],
            "week gamma": snap["week_gamma"]["target"], "score": brier.load_scores()["records"][0]["target"],
            "session flow": snap["session_flow"][-1]["expiry"],
            "calendar": snap["vol_calendar"][-1]["event"].removeprefix("Report "),
            "header": next(c["text"] for c in page["chips"] if c["text"].startswith("Target expiry"))[-10:]}
    assert read == dict.fromkeys(read, target)
    assert {r["expiry"] for r in snap["target_chain_rows"]} == {target}
    assert snap["week_gamma"]["expiries"][-1] == target


@pytest.mark.parametrize("asof, target", [
    ("2027-03-22", "2027-03-25"),            # Good Friday
    ("2027-03-25", "2027-04-02"),
    ("2026-12-26", "2026-12-31"),            # a Saturday looks at the week ahead
    ("2028-12-29", "2029-01-05"),            # past the calendar table only weekends are known
])
def test_target_day(asof, target):
    assert brier.target_day(asof) == target


def test_a_chain_without_the_target_day_says_so_and_prices_no_later_week():
    snap = _snapshot(date(2026, 12, 23), [date(2026, 12, 28), date(2027, 1, 8)])
    words = "the stored chain has no option with a volatility that expires on 2026-12-24"
    assert render.build_context(snap)["structures"] is None
    assert words in render.render_html(snap) and words in render.render_markdown(snap)
    assert words in str(v2_split._structures(render.build_context(snap)))


def test_a_scenario_stored_with_the_holiday_as_its_target_is_scored():
    """#3010: 24 December was stored with target 25 December, and no session lies between the two."""
    store.put_brier([{"date": "2026-12-24", "scenario_probs": P, "outcome": None, "brier": None,
                      "rule": brier.current_rule(), "target": "2026-12-25",
                      "bands": {k: list(v) for k, v in BANDS.items()}}])
    closes = {"2026-12-24": 7430.0, "2026-12-28": 7440.0, "2026-12-30": 7450.0}
    assert brier.score_pending(closes)["scored"] == [], "its week is still open"
    assert brier.score_pending({**closes, "2026-12-31": 7350.0})["scored"] == ["2026-12-24"]
    record = brier.load_scores()["records"][0]
    assert (record["target"], record["resolved_on"], record["outcome"]) == ("2026-12-31", "2026-12-31", "Consolidation")


@pytest.mark.parametrize("day, last", [("2026-12-18", True), ("2026-12-23", False), ("2026-12-24", True),
                                       ("2026-12-30", False), ("2026-12-31", True)])
def test_the_weeks_close_is_marked_on_its_last_session(day, last):
    assert spx_run.gex_record({}, day)["is_friday_close"] is last


def test_a_row_stored_without_the_mark_counts_as_the_weeks_close():
    """24 December was stored before #3046, with the mark off."""
    store.put_gex("2026-12-23", {"is_friday_close": False, "net_gex_oi": 1.0})
    store.put_gex("2026-12-24", {"is_friday_close": False, "net_gex_oi": 2.0})
    history = spx_run._load_history()
    assert [d for d, r in history.items() if r["is_friday_close"]] == ["2026-12-24"]


def test_a_recompute_reports_no_drift_for_that_mark(monkeypatch):
    store.put_gex("2026-12-24", {"is_friday_close": False, "net_gex_oi": 2.0, "source": "uw"})
    new = {**dict.fromkeys(store.GEX_FIELDS), "is_friday_close": True, "net_gex_oi": 2.0, "source": "uw"}
    monkeypatch.setattr(spx_run, "_rebuilt", lambda day, ticker: (day, {}, new))
    assert spx_run.recompute_gex(days=["2026-12-24"])["drift"] == {}


@pytest.mark.parametrize("session, by", [
    (date(2026, 12, 16), date(2026, 12, 17)),       # a normal Wednesday
    (date(2026, 12, 18), date(2026, 12, 21)),       # over a weekend
    (date(2026, 12, 24), date(2026, 12, 28)),       # over a holiday and a weekend
])
def test_what_rolls_off_is_everything_that_expires_by_the_next_session(session, by):
    snap = _snapshot(session, [by, date(2027, 1, 8)])
    snap["expiry_distribution"] = [{**r, "net_gex": 7000.0 if r["expiry"] == by.isoformat() else 1.0}
                                   for r in snap["expiry_distribution"]]
    gamma = next(c for c in build_summary(snap) if c["title"] == "Gamma")
    assert next(r for r in gamma["rows"] if r[0] == "0–1d rolls off")[1:] == ("+7.0K", "by the next session")


@pytest.mark.parametrize("session, by", [
    (date(2026, 12, 16), date(2026, 12, 17)),       # a normal Wednesday
    (date(2026, 12, 18), date(2026, 12, 21)),       # a Friday
    (date(2026, 12, 24), date(2026, 12, 28)),       # the day before a Friday holiday
])
def test_the_prediction_reads_what_expires_by_the_next_session(session, by):
    """#3106: counted in calendar days, a Friday had no 0-1 DTE row, so no pin and no triggers."""
    later = date(2027, 1, 8)
    seen = _snapshot(session, [by, later])["prediction"]
    assert (seen["active_pin"], seen["downside_trigger"]) == (6825.0, 6750.0)
    assert _snapshot(session, [later])["prediction"]["active_pin"] is None, "a later expiry is no 0-1 DTE row"


@pytest.mark.parametrize("asof", ["2026-12-18", "2099-12-18"])       # the second has no known next session: the ``dte`` decides
def test_a_row_that_expired_before_the_day_is_no_pin(asof):
    """#3150: every expiry before the next session counted, so one of yesterday's could become the pin."""
    rows = [{"expiry": f"{asof[:8]}17", "dte": -1, "strike": SPOT, "net_gamma": 5.0}]
    assert scenario_extraction({"asof_date": asof, "current_level": SPOT, "strike_expiry_rows": rows})["active_pin"] is None


@pytest.mark.parametrize("next_net, after_net, flips", [(-2.0, 9.0, True), (2.0, -9.0, False)])
def test_the_pin_flips_on_the_next_sessions_expiry(next_net, after_net, flips):
    rows = [{"expiry": e, "dte": d, "strike": SPOT, "net_gamma": n}
            for e, d, n in (("2026-12-18", 0, 5.0), ("2026-12-21", 3, next_net), ("2026-12-22", 4, after_net))]
    out = scenario_extraction({"asof_date": "2026-12-18", "current_level": SPOT, "strike_expiry_rows": rows})
    assert (out["active_pin"], out["expiring_pin_flip"]) == (SPOT, flips)


def test_the_hourly_closes_of_a_holiday_week_start_on_its_monday():
    bars = [{"end_time": f"2026-12-{d}T21:00:00Z", "close": 680.0, "market_time": "r"} for d in (18, 21, 22)]
    out = hourly.hourly_closes({"data": bars}, "2026-12-23", [{"date": "2026-12-22", "close": 6800.0}])
    assert out["week_start"] == "2026-12-21"
    assert [r["time"][:10] for r in out["rows"]] == ["2026-12-21", "2026-12-22"]
