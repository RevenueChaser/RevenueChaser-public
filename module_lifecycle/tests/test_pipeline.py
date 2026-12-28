"""One Lifecycle scan over a served prices store (#65): the funnel adds up and nothing after the session counts."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.core import calendar, funnel, fundamentals_layer
from revenuechaser.core import universe as core_universe
from revenuechaser.module_lifecycle import pipeline
from revenuechaser.rcdata.tests import prices_store

N = 620
DAYS = []
_d = date(2026, 12, 23)
while len(DAYS) < N:
    if calendar.is_trading_day(_d):
        DAYS.insert(0, _d)
    _d -= timedelta(days=1)
FALLEN = [100.0] * 20 + [20.0] * 100 + [20 + k * 15 / (N - 120) for k in range(1, N - 119)]      # up from 20 to 35


def _bars(ticker, closes, days=DAYS):
    return [{"ticker": ticker, "session_date": d, "close": c, "volume": 100.0} for d, c in zip(days, closes)]


def _name(ticker, **kw):
    return {"ticker": ticker, "name": f"{ticker} Inc", "sector": "Technology", "industry": "Software",
            "market_cap": 2e9, "security_type": "common", **kw}


def _annual(shares):
    def year(fy, n):
        ends = {k: f"{fy}-12-31" for k in ("net_income", "revenue", "diluted_shares")}
        return {"fiscal_year": str(fy), "net_income": 5.0, "revenue": 50.0, "diluted_shares": n, "period_ends": ends,
                "accn": dict.fromkeys(ends, "A"), "filed": dict.fromkeys(ends, "2026-02-20")}
    return [year(2024, 100.0), year(2025, shares)]


@pytest.fixture
def market(monkeypatch):
    names = [_name("GOOD"), _name("GOODB"), _name("HIGH"), _name("LOW"), _name("HALT"), _name("BANK", sector="Financial Services"),
             _name("TINY", market_cap=1e8), _name("NOCAP", market_cap=None),
             _name("ADR", market_cap=None, security_type="adr"), _name("FUND", security_type="etp"), _name("BLANK", sector="")]
    monkeypatch.setattr(core_universe, "universe_with_stats", lambda *a, **k: (names, {}))
    monkeypatch.setattr(core_universe, "excluded_tickers", lambda: {"FUND"})
    monkeypatch.setattr(fundamentals_layer, "records_many", lambda tickers, *a, **k: {
        t: (_annual(90.0), [], {"cik": "0000000001"}) for t in tickers})
    monkeypatch.setattr(pipeline.read, "identity", lambda tickers: [
        {"ticker": t, "cik": "0000000001"} for t in tickers if t in ("GOOD", "GOODB")])
    monkeypatch.setattr(pipeline.config, "OUTAGE_SHARE", 0.5)
    prices_store.put_bars(
        _bars("SPY", [500.0] * N) + _bars("GOOD", FALLEN) + _bars("HIGH", [100.0] * N)
        + [{**b, "volume": 1.0} for b in _bars("GOODB", FALLEN)]
        + _bars("LOW", [100.0] * (N - 50) + [20.0] * 50) + _bars("HALT", FALLEN[:-3], DAYS[:-3]))
    return names


def _scan():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return pipeline.run_scan(datetime(2026, 12, 23, 20, 0, tzinfo=ZoneInfo("America/New_York")))


def test_one_row_with_its_figures(market):
    p = _scan()
    assert p["data_as_of"] == "2026-12-23" and not p["no_data"] and not p["prices_outage"]
    (row,) = p["rows"]
    assert (row["ticker"], row["column"], row["chart"], row["stage"]) == ("GOOD", "aligned", "breakout", "confirmed")
    assert row["fall_now"] == pytest.approx(-0.65) and row["fall_trough"] == pytest.approx(-0.8)
    assert row["x_trough"] == pytest.approx(1.75) and row["base_months"] >= 12
    assert row["security_id"] == "sym:GOOD" and row["cik"] == "0000000001"
    assert p["counts"] == {"aligned": 1, "turning": 0, "desert": 0}


def test_a_company_without_statements_keeps_the_spines_cik(market, monkeypatch):
    """The names most likely to vanish have no statements; without a CIK a frozen one could not be found again."""
    monkeypatch.setattr(fundamentals_layer, "records_many", lambda *a, **k: {})
    monkeypatch.setattr(pipeline.read, "identity", lambda tickers: [
        {"ticker": t, "cik": "0000000009"} for t in tickers if t in ("GOOD", "GOODB")])
    (row,) = _scan()["rows"]
    assert (row["stage"], row["cik"]) == ("no_data", "0000000009")


def test_every_other_name_leaves_under_one_reason(market):
    steps = _scan()["funnel_steps"]
    assert funnel.validate(steps) == []
    assert {s["key"]: s["tickers"] for s in steps if s["kind"] == "drop"} == {
        "excluded_types": ["FUND"], "sector_excluded": ["BANK"], "sector_unknown": ["BLANK"], "adr_no_cap": ["ADR"],
        "no_cap": ["NOCAP"], "cap_range": ["TINY"], "stale_bars": ["HALT"], "not_fallen": ["HIGH"], "new_low": ["LOW"],
        "second_class": ["GOODB"]}


def test_a_small_class_never_stands_in_for_a_main_class_that_fails_the_price_rule(market):
    """#3077: LBTYB, 320 shares that day, was a breakout while LBTYA, 1,004,928 shares, had a new low."""
    prices_store.put_bars(_bars("GOOD", [100.0] * (N - 50) + [20.0] * 50))
    p = _scan()
    assert p["rows"] == []
    drops = {s["key"]: s["tickers"] for s in p["funnel_steps"] if s["kind"] == "drop"}
    assert drops["second_class"] == ["GOODB"] and drops["new_low"] == ["GOOD", "LOW"]


def test_a_day_with_many_missing_prices_is_marked(market, monkeypatch):
    monkeypatch.setattr(pipeline.config, "OUTAGE_SHARE", 0.05)
    assert _scan()["prices_outage"] is True


def test_the_board_stands_on_the_newest_stored_session(market):
    """The nightly build has not brought the last session yet: the day before is shown, under its own date."""
    prices_store.delete_bars(None, session=DAYS[-1])
    p = _scan()
    assert p["data_as_of"] == DAYS[-2].isoformat() and [r["ticker"] for r in p["rows"]] == ["GOOD"]


def test_without_a_universe_or_prices_the_board_says_so(monkeypatch):
    monkeypatch.setattr(core_universe, "universe_with_stats", lambda *a, **k: ([], {}))
    assert _scan()["no_data_reason"] == "no_universe_stored"
    monkeypatch.setattr(core_universe, "universe_with_stats", lambda *a, **k: ([_name("GOOD")], {}))
    p = _scan()
    assert p["no_data_reason"] == "no_prices_stored" and p["rows"] == []
