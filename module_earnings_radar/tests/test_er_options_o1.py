"""O1 = A (avo, 10 Nov 2026): R4's GEX levels, spot exposures by strike and term structure come from the options
store's earnings set (``store_reads.earnings_options``) when it holds the evening for the card's report. Since #1860
nothing is asked of a provider: a name without that evening, or a part it holds empty, has no such input."""
import json
from datetime import date

import pytest

from revenuechaser.module_earnings_radar import store_reads
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline

REPORT = "2026-08-14"
CAL = {"AAPL": {"earnings_date": REPORT, "full_name": "Apple", "expected_move_perc": 0.05}}
STRIKES = [{"strike": k, "call_gamma_oi": 1000.0, "put_gamma_oi": -900.0, "call_gamma_vol": 10.0,
            "put_gamma_vol": -9.0} for k in (95.0, 100.0, 105.0)]
TERM = [{"dte": 3, "volatility": 0.6}, {"dte": 45, "volatility": 0.3}]


@pytest.fixture(autouse=True)
def _isolate(rawstore_tmp_db):
    return rawstore_tmp_db


def _pipeline(monkeypatch, stored: dict):
    monkeypatch.setattr(store_reads, "earnings_options", lambda tickers, latest=None: (stored, {"label": "x"}))
    p = EarningsPipeline(["AAPL"], cal_meta=CAL)
    p._screener_cache = {"AAPL": {"close": 100.0}}
    p._warm_er_options(["AAPL"])
    return p


def _row(report=REPORT, **over):
    return {"session_date": date(2026, 8, 13), "report_date": date.fromisoformat(report),
            "gex_levels": {"call_wall": 110.0, "gamma_flip": 102.5, "gamma_magnet": 105.0, "put_wall": 95.0},
            "strikes": STRIKES, "term": TERM, **over}


def test_a_stored_evening_for_this_report_serves_r4(monkeypatch):
    p = _pipeline(monkeypatch, {"AAPL": _row()})
    card = p._score("AAPL")
    assert card.gex_gamma_flip == "$102.50"
    assert p._options_stored == {"AAPL"} and p._options_missing == set()
    assert json.loads(card.raw_packet_json)["term_structure"] == TERM


def test_no_stored_evening_leaves_r4_without_options(monkeypatch):
    p = _pipeline(monkeypatch, {})
    card = p._score("AAPL")
    assert p._options_missing == {"AAPL"}
    assert card.gex_gamma_flip == ""
    packet = json.loads(card.raw_packet_json)
    assert packet["options_source"] == "none" and packet["term_structure"] is None


def test_an_evening_fetched_for_another_report_is_not_used(monkeypatch):
    p = _pipeline(monkeypatch, {"AAPL": _row(report="2026-05-14")})
    card = p._score("AAPL")
    assert p._options_missing == {"AAPL"}
    assert card.gex_gamma_flip == ""


def test_a_part_the_evening_holds_empty_stays_empty(monkeypatch):
    p = _pipeline(monkeypatch, {"AAPL": _row(strikes=[], term=[],
                                            gex_levels={"call_wall": None, "gamma_flip": None,
                                                        "gamma_magnet": None, "put_wall": None})})
    card = p._score("AAPL")
    assert card.gex_gamma_flip == ""
    assert json.loads(card.raw_packet_json)["term_structure"] is None
