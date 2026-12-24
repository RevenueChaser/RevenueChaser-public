"""The card's price, quarter history, "Return since print", Edge and GEX without Unusual Whales (#2819): what the store holds
is shown, and no rule reads it. Offline; every name and figure is invented."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import pipeline, shown, store_reads, stored_inputs
from revenuechaser.module_earnings_radar.models import TradeCard
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline, nrc_from_card
from revenuechaser.module_earnings_radar.report import _edge_cell, _gamma_regime_tip, _gex_profile_cell, _price_cell
from revenuechaser.core.tests.d01_seed import write_d01

LATEST = date(2026, 12, 23)                                        # Wednesday
NOW = datetime(2026, 12, 24, 11, 35, tzinfo=timezone.utc)          # 06:35 New York, before the open
REPORTS = {"2025-12-18": 8.0, "2026-03-19": -6.0, "2026-06-18": 4.0, "2026-09-17": 10.0}      # report day -> its move, %


@pytest.fixture(autouse=True)
def _store_and_clock(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    return rawstore_tmp_db


def _sessions(first=date(2025, 11, 3), last=LATEST) -> list[date]:
    out, d = [], calendar.next_trading_day(first)
    while d <= last:
        out.append(d)
        d = calendar.next_trading_day(d)
    return out


def _bars(after_close=True, last=LATEST) -> list[dict]:
    """Flat closes with one jump per report, on the session the time of day moves."""
    out, close, due = [], 100.0, None
    for d in _sessions(last=last):
        jump = REPORTS.get(d.isoformat())
        move, due = (due, jump) if after_close else (jump, None)
        close *= 1 + (move or 0) / 100
        out.append({"date": d.isoformat(), "open": close, "high": close, "low": close, "close": close, "volume": 1e6})
    return out


ROWS = [{"cik": "1", "ticker": "ZQAA", "period_end": date.fromisoformat(d) - timedelta(days=48), "report_date": date.fromisoformat(d),
         "eps_reported": 1.1, "eps_estimate": 1.0, "surprise_pct": 10.0, "source": "invented"} for d in REPORTS]
LEVELS = {"call_wall": 130.0, "gamma_flip": 110.0, "gamma_magnet": None, "put_wall": 90.0}


def _pipeline(report="2026-12-28", time="AMC", rows=ROWS, bars=None, evening=None) -> EarningsPipeline:
    p = EarningsPipeline(["ZQAA"], cal_meta={"ZQAA": {"earnings_date": report, "report_time": time, "full_name": "Aster", "expected_move_perc": 0.05}})
    p._screener_cache = {"ZQAA": {"call_volume": 5000, "put_volume": 5000, "total_open_interest": 9000}}   # the stored row has no close
    bars = _bars() if bars is None else bars
    p._ohlc_bars = {"ZQAA": bars}
    p._past_closes = {"ZQAA": [{"date": b["date"], "close": b["close"]} for b in bars]}
    p._reported = {"ZQAA": rows}
    p._dgs10_cache = {}
    p._evenings_before = {} if evening is None else {"ZQAA": {"session_date": evening, "gex_levels": LEVELS}}
    return p


# ── the card shows what the store holds ──────────────────────────────────────

def test_the_price_is_the_last_stored_close():
    card = _pipeline()._score("ZQAA")
    assert card.current_price == f"${_bars()[-1]['close']:.2f}" and card.price_as_of == ""


def test_an_old_close_is_shown_with_its_day():
    card = _pipeline(bars=_bars(last=date(2026, 12, 4)))._score("ZQAA")
    assert card.current_price and card.price_as_of == "2026-12-04"
    assert "close 12/04" in _price_cell(card.current_price, card.price_as_of)


def test_no_stored_bar_is_no_price():
    card = _pipeline(bars=[])._score("ZQAA")
    assert (card.current_price, card.price_as_of) == ("", "")


@pytest.mark.parametrize(("time", "after_close"), [("AMC", True), ("BMO", False), ("post-market", True), ("pre-market", False)])
def test_the_past_quarters_and_their_moves_are_worked_out_from_the_store(time, after_close):
    card = _pipeline(time=time, bars=_bars(after_close))._score("ZQAA")
    quarters = json.loads(card.detail_json)
    assert [q["date"] for q in quarters] == sorted(REPORTS)
    assert [q["actual"] for q in quarters] == pytest.approx([REPORTS[d] for d in sorted(REPORTS)])
    assert all(q["assumed"] for q in quarters) and "is assumed" in _edge_cell(card)
    assert all(q["implied"] is None and (q["eps_actual"], q["eps_est"]) == (1.1, 1.0) for q in quarters)
    assert card.edge_median_realized == 7.0 and card.edge_ratio == 1.4            # median of 4, 6, 8, 10 over the 5 % implied
    assert (card.earn_m1_pct, card.earn_m2_pct) == ("+0.0%", "+10.0%")            # since the print: after its own reaction


def test_without_a_time_of_day_there_is_no_one_day_move_and_the_return_starts_after_the_reaction():
    card = _pipeline(time="")._score("ZQAA")
    assert [q["actual"] for q in json.loads(card.detail_json)] == [None] * 4 and '"assumed": true' not in card.detail_json
    assert card.edge_ratio == 0.0 and "Fewer than three past" in _edge_cell(card)
    assert card.earn_m1_pct == "+0.0%" and card.earn_m1_eps == "+10.0%"


def test_a_report_that_has_passed_has_its_own_move_and_no_edge():
    """The newest evening's straddle is from after the report, so it is not the move the options expected of it."""
    own = {**ROWS[0], "report_date": date(2026, 12, 21), "period_end": date(2026, 11, 30)}
    bars = _bars()
    bars[-2]["close"], bars[-1]["close"] = bars[-3]["close"] * 1.5, bars[-3]["close"] * 1.5
    card = _pipeline(report="2026-12-21", rows=[*ROWS, own], bars=bars)._score("ZQAA")
    assert json.loads(card.detail_json)[-1]["actual"] == 50.0
    assert (card.edge_ratio, card.edge_median_realized) == (0.0, 0.0) and "report has passed" in _edge_cell(card)


def test_a_past_report_shows_the_evening_before_it_against_that_evenings_close():
    bars = _bars()
    bars[-1]["close"] = 200.0                                        # after the report: never beside the older levels
    card = _pipeline(report="2026-12-22", bars=bars, evening=date(2026, 12, 21))._score("ZQAA")
    close = next(b["close"] for b in bars if b["date"] == "2026-12-21")
    assert (card.gex_gamma_flip, card.gex_call_wall, card.gex_as_of, card.gex_spot) == ("$110.00", "$130.00", "2026-12-21", f"${close:.2f}")
    assert card.current_price == "$200.00" and "levels of the evening of 2026-12-21" in card.gex_structure
    cell = _gex_profile_cell(card)
    assert f"{close:.2f}" in cell and "200.00" not in cell and "vs flip · 12/21" in cell


def test_tonights_levels_are_not_compared_with_an_old_close():
    card = _pipeline(report="2026-12-24", bars=_bars(last=date(2026, 12, 4)), evening=LATEST)._score("ZQAA")
    assert (card.gex_gamma_flip, card.gex_spot, card.price_as_of) == ("$110.00", "", "2026-12-04")
    assert card.gex_structure.startswith("GEX unavailable: no stored close") and "unknown" in _gamma_regime_tip(card)
    assert "flip N/A" in _gex_profile_cell(card)


def test_a_name_without_options_says_so_beside_its_price():
    card = _pipeline()._score("ZQAA")
    assert card.current_price and card.gex_structure == "GEX unavailable: no stored options for this report"
    assert "No stored options" in _gex_profile_cell(card) and "gex-track" not in _gex_profile_cell(card)


# ── no rule reads it ─────────────────────────────────────────────────────────

SHOWN = {"current_price", "price_as_of", "shown_price", "detail_json", "badges_json", "edge_ratio", "edge_median_realized", "edge_note", "gex_call_wall",
         "gex_put_wall", "gex_gamma_flip", "gex_gamma_magnet", "gex_structure", "gex_spot", "gex_as_of", "last_beat"} | {
    f"earn_m{i}_{k}" for i in range(1, 5) for k in ("pct", "eps")}


@pytest.mark.parametrize("report", ["2026-12-28", "2026-12-22"])
def test_the_rules_score_the_same_with_and_without_the_shown_values(monkeypatch, report):
    """The same inputs with the shown values and with none: every other field of the card, and its NRC tier, is equal."""
    seen = []
    real = pipeline.rule4_volatility.score
    monkeypatch.setattr(pipeline.rule4_volatility, "score", lambda opt: seen.append(opt) or real(opt))
    with_them = _pipeline(report=report, evening=date(2026, 12, 21))._score("ZQAA")
    monkeypatch.setattr(shown, "past_reports", lambda *a: [])
    monkeypatch.setattr(shown, "last_close", lambda bars: None)
    without = _pipeline(report=report)._score("ZQAA")
    a, b = vars(with_them), vars(without)
    assert {k for k in a if a[k] != b[k]} <= SHOWN and a["current_price"] != b["current_price"]
    assert nrc_from_card(with_them, set()) == nrc_from_card(without, set())
    assert seen[0] == seen[1]
    assert all(seen[0][k] is None for k in ("underlying_price", "gamma_flip", "hist_move_ratio", "straddle_payoff_median"))


def test_the_rate_beta_drops_no_session_the_rules_did_not_know(monkeypatch):
    seen = []
    real = pipeline._gap_sessions
    monkeypatch.setattr(pipeline, "_gap_sessions", lambda hist, bars: seen.append(hist) or real(hist, bars))
    _pipeline()._score("ZQAA")
    assert seen == [[]]


# ── the readers ──────────────────────────────────────────────────────────────

def _evening(ticker, day, report=None, **levels):
    return {"ticker": ticker, "session_date": date.fromisoformat(day), "report_date": report, **{**LEVELS, **levels}}


def test_the_evening_is_the_newest_strictly_before_the_report(monkeypatch):
    asked = {}
    rows = [_evening("ZQAA", "2026-12-18"), _evening("ZQAA", "2026-12-21", put_wall=91.0), _evening("ZQAA", "2026-12-22", put_wall=99.0),
            _evening("ZQBB", "2026-12-11"), _evening("ZQCC", "2026-12-21", call_wall=None, gamma_flip=None, put_wall=None)]

    def served(start=None, end=None, tickers=None):
        asked.update(start=start, end=end, tickers=list(tickers))
        return [r for r in rows if start <= r["session_date"] <= end and r["ticker"] in tickers]
    monkeypatch.setattr(store_reads.read, "earnings_options", served)
    days = {"ZQAA": date(2026, 12, 22), "ZQBB": date(2026, 12, 23), "ZQCC": date(2026, 12, 22), "ZQDD": date(2026, 12, 28), "ZQEE": None}
    got = store_reads.evenings_before(days, today=date(2026, 12, 24))
    assert asked["tickers"] == ["ZQAA", "ZQBB", "ZQCC"]              # a coming report is R4's reader's
    assert set(got) == {"ZQAA"}                                      # ZQBB's is too old, ZQCC's has no level
    assert got["ZQAA"]["session_date"] == date(2026, 12, 21) and got["ZQAA"]["gex_levels"]["put_wall"] == 91.0


def test_a_failed_evening_read_leaves_the_cards_standing(monkeypatch):
    def broken(**_):
        raise OSError("store file missing")
    monkeypatch.setattr(store_reads.read, "earnings_options", broken)
    assert store_reads.evenings_before({"ZQAA": date(2026, 12, 22)}, today=date(2026, 12, 24)) == {}


def test_past_closes_reach_further_back_than_the_rules_bars():
    days = [d for d in _sessions(first=date(2025, 1, 2))]
    write_d01([{"ticker": "ZQAA", "session_date": d, "open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "volume": 1.0, "source": "uw", "fetched_at": 0.0}
               for d in days])
    closes, bars = stored_inputs.past_closes(["ZQAA"])["ZQAA"], stored_inputs.ohlc_bars(["ZQAA"])["ZQAA"]
    assert len(closes) == len(days) > len(bars) == 270 and closes[-1] == {"date": LATEST.isoformat(), "close": 9.0}
    assert stored_inputs.past_closes([]) == {}


def test_the_run_log_says_no_provider_is_asked(caplog):
    stored_inputs._LOGGED.discard("zq_table")
    with caplog.at_level("INFO"):
        stored_inputs._note_once("zq_table")
    assert "provider" not in caplog.text and "goes on without it" in caplog.text


@pytest.mark.parametrize(("day", "timing", "move"), [
    ("2026-12-18", "AMC", 0.10), ("2026-12-21", "BMO", 0.10), ("2026-12-21", "AMC", 0.0),     # a Friday report after the close moves Monday
    ("2026-12-18", "", None), ("2026-12-23", "AMC", None), ("2026-12-17", "BMO", None)])       # no time, no session yet, no close before it
def test_the_one_day_move(day, timing, move):
    closes = [{"date": d, "close": c} for d, c in (("2026-12-17", 50.0), ("2026-12-18", 50.0), ("2026-12-21", 55.0), ("2026-12-22", 55.0), ("2026-12-23", 60.0))]
    assert shown.move_1d(closes, day, timing) == (None if move is None else pytest.approx(move))


@pytest.mark.parametrize("missing", ["2026-12-15", "2026-12-14"])
def test_a_missing_session_is_no_one_day_move(missing):
    """The report day's bar, or the one before it: the next stored close would be a two-session move."""
    closes = [{"date": d, "close": c} for d, c in (("2026-12-11", 50.0), ("2026-12-14", 50.0), ("2026-12-15", 55.0), ("2026-12-16", 55.0)) if d != missing]
    assert shown.move_1d(closes, "2026-12-15", "BMO") is None


def test_a_long_hole_in_the_bars_is_no_one_day_move():
    closes = [{"date": d, "close": c} for d, c in (("2026-11-02", 50.0), ("2026-12-21", 55.0))]
    assert shown.move_1d(closes, "2026-12-21", "BMO") is None and shown.move_1d(closes, "2026-11-20", "AMC") is None


def test_the_empty_cells_say_what_is_missing():
    assert "No stored price" in _price_cell("")
    assert "No expected move is stored" in _edge_cell(TradeCard())
