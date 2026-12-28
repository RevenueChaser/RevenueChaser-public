"""E5/E6 (#372) through ``EarningsPipeline.run()``: with every nightly input stored and fresh, a run reads the year
of bars, the short interest (FINRA's settlement series, #287), the yields and the estimates from the store and scores
R1 from them (review S2). The pipeline has no provider client since #1860.

The slice tests call ``_score`` with the caches set by hand; this one pins that ``run()`` itself warms them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve as serve_market
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_economic, serve_estimates
from revenuechaser.module_earnings_radar.tests.test_rule1_drivers_e6 import FULL
from revenuechaser.module_earnings_radar.tests.test_stored_ohlc_e5e import _bars, _prints, _seed as _seed_bars
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_short_interest

NY = ZoneInfo("America/New_York")
SESSION = date(2026, 10, 14)
NOW = datetime(2026, 10, 14, 21, 0, tzinfo=timezone.utc)          # Wed 17:00 New York: 10-14 is complete
REPORT = "2026-10-20"                                               # Tue: window Mon 10-19 .. Wed 10-21


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


@pytest.fixture(autouse=True)
def _store(rawstore_tmp_db):
    return rawstore_tmp_db


def _seed_everything():
    _seed_bars(_bars(300))
    serve_short_interest([{"ticker": "AAPL", "settlement_date": date(2026, 9, 30), "current_short": 1_000_000,
                           "days_to_cover": 8.0}],
                         [{"ticker": "AAPL", "session_date": SESSION, "fee_rate": 10.0}])
    serve_estimates([{"ticker": "AAPL", "period": "0q", **FULL}])
    serve_market({(SESSION - timedelta(days=i)).isoformat(): 4.0 + i / 100 for i in range(1, 90)})
    serve_economic({SESSION: [
        {"event_ts": datetime(d.year, d.month, d.day, 8, 30, tzinfo=NY).timestamp(), "event": "GDP", "type": "report"}
        for d in (date(2026, 10, 15), date(2026, 10, 23))]})


def _pipeline():
    p = EarningsPipeline(["AAPL"], cal_meta={"AAPL": {
        "earnings_date": REPORT, "full_name": "Aple", "sector": "Technology", "expected_move_perc": 0.05}})
    p._earnings_tape = {"AAPL": [{"report_date": REPORT}, *_prints()]}
    return p


def test_a_run_with_every_input_stored_reads_them_all_from_the_store():
    _seed_everything()
    p = _pipeline()

    (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})

    assert card.rule_audit["rule1_drivers"]["available"] is True   # run() warmed the stored estimates
    assert p.input_sources["ohlc"] == {"stored": 1, "missing": 0}  # the year of bars came from D01
    assert p.input_sources["short_interest"] == {"stored": 1, "missing": 0, "source_as_of": "2026-09-30"}
    # read through the real ownership file: FINRA's row and IBKR's fee; no float in this store, so no si_pct
    assert p._shorts_cache["AAPL"] == {"si_pct": None, "si_basis": None, "days_to_cover": 8.0, "borrow_fee": 10.0,
                                       "settlement_date": "2026-09-30"}
    assert p.input_sources["estimates"] == {"stored": 1, "missing": 0}
    assert p.input_sources["dgs10"] == "stored"
    assert p.input_sources["rate_events"] == "stored"


def test_a_run_scores_no_estimate_of_another_quarter():
    """#3183: the run itself asks which quarter the stored row is about, after the report's day is known."""
    _seed_everything()
    serve_estimates([{"ticker": "AAPL", "period": "0q", **FULL, "payload": '{"period_end": {"endDate": "2026-12-31"}}'}])
    p = _pipeline()
    p.cal_meta["AAPL"]["earnings_date"] = ""                           # only the tape names the day

    (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})

    assert card.rule_audit["rule1_drivers"]["score"] is None
    assert p.input_sources["estimate_quarters"] == {"of another quarter": 1}


def test_the_same_run_with_an_empty_store_has_those_inputs_missing():
    """The reference: without the store the same run has no bars, no short interest, no yields and no estimates,
    so the counts above are the store's doing. Nothing is asked of a provider (#1860)."""
    p = _pipeline()

    (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})

    assert p.input_sources["ohlc"] == {"stored": 0, "missing": 1}
    assert p.input_sources["dgs10"] == "none"
    assert p.input_sources["short_interest"] == {"stored": 0, "missing": 1, "source_as_of": None}
    assert card.rule_audit["rule1_drivers"]["available"] is False


@pytest.mark.parametrize("read, on_card, source", [
    ({"AAPL": {"usd": 1.0}}, {"usd": 1.0}, {"with_buys": 1}), ({}, {}, {"with_buys": 0}), (None, None, "none")])
def test_the_insider_buys_reach_the_card(monkeypatch, read, on_card, source):
    """#1867: a buy, no buy and an unreadable store stay three different things on the card, and the run goes on."""
    from revenuechaser.module_earnings_radar import store_reads
    monkeypatch.setattr(store_reads, "insider_buys", lambda tickers: read)
    _seed_everything()
    p = _pipeline()
    (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})
    assert card.insider_buys == on_card and p.input_sources["insider_buys"] == source


def test_a_calendar_row_without_a_name_gets_the_stored_company_name(monkeypatch):
    """#2666: the stored calendar carries no name, so every row of the board read "—". A name the calendar does
    carry stays first, and a company without a stored name keeps its ticker."""
    from revenuechaser.rcdata import read
    _seed_everything()
    names = []
    for calendar_name, stored in (("", "Apple Inc."), ("Aple", "Apple Inc."), ("", None)):
        monkeypatch.setattr(read, "identity", lambda tickers=None, n=stored: [{"ticker": "AAPL", "name": n, "tier": "A"}])
        p = _pipeline()
        p.cal_meta["AAPL"]["full_name"] = calendar_name
        (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})
        names.append(card.name)
    assert names == ["Apple Inc.", "Aple", "AAPL"]


def test_an_unreadable_spine_leaves_the_names_out(monkeypatch):
    from revenuechaser.module_earnings_radar import store_reads
    from revenuechaser.rcdata import read

    def broken(*a, **k):
        raise RuntimeError("no spine")
    monkeypatch.setattr(read, "identity", broken)
    assert store_reads.company_names(["AAPL"]) == {}


@pytest.mark.parametrize("cap, shown", [
    (2_345_600_000_000.0, "$2.3T"), (71_250_000_000.0, "$71.2B"), (5_460_000.0, "$5.5M"), (812_345.0, "$812,345"), (None, "")])
def test_the_stored_market_cap_reaches_the_card(cap, shown):
    """#2915: MCap was "—" for every name after Unusual Whales ended. It is the issuer's cap from the prices store;
    the ledger keeps it unrounded, and a name without one stays empty."""
    from revenuechaser.rcdata.tests import universe_store
    _seed_everything()
    if cap is not None:
        universe_store.MARKET["AAPL"] = {"price": 100.0, "market_cap": cap}
    p = _pipeline()
    (card,) = p.run(use_preselect=False, watchlist={"ZZZZ"})
    assert (card.market_cap, card.market_cap_value) == (shown, cap)
    assert p.input_sources["market_cap"] == {"stored": int(cap is not None), "missing": int(cap is None)}


def test_an_unreadable_prices_store_leaves_the_market_cap_out(monkeypatch):
    from revenuechaser.core import spine_reads
    from revenuechaser.module_earnings_radar import store_reads

    def broken(tickers):
        raise RuntimeError("no prices")
    monkeypatch.setattr(spine_reads, "latest_market", broken)
    assert store_reads.market_caps(["AAPL"]) == {}
