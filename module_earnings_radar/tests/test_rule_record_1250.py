"""The Earnings Radar rule record (#1250, plan 2026-12-04_0914 step 1). Offline; the store is a temp DuckDB.

Every card the ledger freezes leaves 11 ``earnings_rule_record`` rows (8 rules, 3 results) carrying its
``rule_audit``; a day the ledger refuses or has already frozen leaves none.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar as cal
from revenuechaser.core import ledger, rawstore
from revenuechaser.module_earnings_radar import freeze
from revenuechaser.module_earnings_radar.models import TradeCard

D = date(2026, 10, 2)                                               # a Friday
POST_CLOSE = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)      # 17:00 ET
INTRADAY = datetime(2026, 10, 2, 16, 0, tzinfo=timezone.utc)        # 12:00 ET
AHEAD = date(2026, 10, 7)

AUDIT = {
    "rule2_guidance": {"score": 40.0, "weight": 0.20, "coverage": 1.0, "available": True, "contribution": 12.3,
                       "reasons": ["guide raised"], "flags": [], "metrics": {"guide_delta": 0.04}},
    "rule6_macro": {"score": -30.0, "weight": 0.0, "coverage": 1.0, "available": True, "contribution": None,
                    "reasons": ["rate beta"], "flags": ["NO_TRADE"], "metrics": {"beta_tstat": 2.4}},
    "rule8_sentiment": {"score": None, "weight": 0.10, "coverage": 0, "available": False, "contribution": None,
                        "reasons": ["no sentiment data available"], "flags": [], "metrics": {}},
}


def _card(ticker, *, earnings_date=AHEAD, audit=AUDIT, direction=24.5) -> TradeCard:
    return TradeCard(ticker=ticker, confidence_score=70.0, pre_score=5.0, final_action="OPTIONS_BULL",
                     conviction="HIGH", earnings_date=earnings_date, earnings_time="postmarket",
                     rule_audit=audit, direction_score=direction, volatility_edge_score=61.0)


def _spy_bar(minutes=45):
    from revenuechaser.core.tests.d01_seed import seed_d01
    from revenuechaser.rcdata.tests import prices_store
    at = (cal.session_close(D) + timedelta(minutes=minutes)).timestamp()
    seed_d01("SPY", [D], at)
    prices_store.set_built_at(at)


def _record(subject=None):
    sql = "SELECT * FROM earnings_rule_record"
    params = []
    if subject:
        sql += " WHERE subject = ?"
        params = [subject]
    return {(r["subject"], r["component"]): r for r in rawstore.query(sql, params, db="forecast")}


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


@pytest.fixture
def store(rawstore_tmp_db):
    ledger.take_notes()
    _spy_bar()
    return rawstore_tmp_db


def test_one_frozen_card_gives_eleven_rows_with_its_rule_audit(store):
    assert freeze.freeze_cards([_card("AAA")], run_id="job1", now=POST_CLOSE).frozen == 1
    rows = _record()
    assert sorted(c for _s, c in rows) == sorted(freeze.RECORD_COMPONENTS) and len(rows) == 11

    r2 = rows[("AAA", "rule2_guidance")]
    assert (r2["forecast_date"], r2["earnings_date"], r2["earnings_time"]) == (D, AHEAD, "postmarket")
    assert (r2["score"], r2["weight"], r2["coverage"], r2["available"], r2["contribution"]) == \
           (40.0, 0.20, 1.0, True, 12.3)
    assert _json(r2["metrics"]) == {"guide_delta": 0.04} and _json(r2["reasons"]) == ["guide raised"]
    assert _json(rows[("AAA", "rule6_macro")]["flags"]) == ["NO_TRADE"]

    # A rule with no data is a row too, and so is a rule the card's audit does not carry at all.
    r8 = rows[("AAA", "rule8_sentiment")]
    assert (r8["available"], r8["score"]) == (False, None)
    r3 = rows[("AAA", "rule3_financial")]
    assert (r3["available"], r3["score"], r3["metrics"]) == (False, None, None)

    assert rows[("AAA", "direction")]["score"] == 24.5
    assert rows[("AAA", "volatility_edge")]["score"] == 61.0
    assert rows[("AAA", "confidence")]["score"] == 70.0


def test_the_record_carries_the_ledger_rows_own_stamp(store):
    freeze.freeze_cards([_card("AAA")], run_id="job1", now=POST_CLOSE)
    (led,) = rawstore.query("SELECT * FROM forecast_ledger WHERE source = 'earnings_radar'", db="forecast")
    stamps = {(r["run_id"], r["frozen_at"], r["model_version"]) for r in _record().values()}
    assert stamps == {(led["run_id"], led["frozen_at"], led["model_version"])}
    assert led["run_id"] == "job1"


def test_a_day_the_ledger_refuses_gives_no_record(store):
    assert freeze.freeze_cards([_card("AAA")], run_id="x", now=INTRADAY).frozen == 0
    assert rawstore.count("earnings_rule_record") == 0


def test_a_second_freeze_of_the_day_adds_nothing(store):
    freeze.freeze_cards([_card("AAA")], run_id="one", now=POST_CLOSE)
    before = _record()
    assert len(before) == 11
    out = freeze.freeze_cards([_card("AAA", direction=-50.0), _card("BBB")], run_id="two", now=POST_CLOSE)
    assert out.frozen == 0
    assert _record() == before


def test_only_the_cards_the_ledger_froze_are_recorded_and_the_first_copy_wins(store):
    cards = [_card("AAA"), _card("PAST", earnings_date=D), _card("AAA", direction=-50.0), _card("BBB")]
    assert freeze.freeze_cards(cards, run_id="x", now=POST_CLOSE).frozen == 2
    rows = _record()
    assert {s for s, _c in rows} == {"AAA", "BBB"} and len(rows) == 22
    assert rows[("AAA", "direction")]["score"] == 24.5


def test_a_past_report_copy_first_does_not_take_the_frozen_copys_record(store):
    """The ledger freezes the later AAA (report ahead); the record must carry that card's audit, not the first AAA's
    whose report is already out (PR 2185 review: Grok, Fable, Muse)."""
    cards = [_card("AAA", earnings_date=D, direction=-50.0), _card("AAA")]
    assert freeze.freeze_cards(cards, run_id="x", now=POST_CLOSE).frozen == 1
    rows = _record()
    assert len(rows) == 11 and rows[("AAA", "direction")]["score"] == 24.5


def test_the_record_cannot_be_rewritten(store):
    freeze.freeze_cards([_card("AAA")], run_id="x", now=POST_CLOSE)
    with pytest.raises(rawstore.RawStoreError, match="history table"):
        rawstore.delete("earnings_rule_record", {"subject": "AAA"})
    assert rawstore.count("earnings_rule_record") == 11


# ── #2129: the ledger rows and the record land in one transaction ───────────

def _no_record_built(card, frozen):
    raise RuntimeError("the rule record could not be built")


def _a_record_the_table_refuses(card, frozen):
    return [{"forecast_date": frozen["forecast_date"], "subject": None, "component": "rule1_drivers"}]


def test_a_failed_record_leaves_the_ledger_day_unfrozen_too(store, monkeypatch):
    """Before #2129 the ledger committed first: a record that failed to build or to write left the day frozen in the
    ledger with no record, and every later Fetch of the session said "already frozen"."""
    for broken in (_no_record_built, _a_record_the_table_refuses):   # fails before the write / inside it
        monkeypatch.setattr(freeze, "record_rows", broken)
        with pytest.raises(Exception):
            freeze.freeze_cards([_card("AAA")], run_id="job1", now=POST_CLOSE)
        assert rawstore.count("forecast_ledger") == 0
        assert rawstore.count("earnings_rule_record") == 0


def test_the_next_fetch_of_the_session_freezes_the_day_with_its_record(store, monkeypatch):
    real = freeze.record_rows
    monkeypatch.setattr(freeze, "record_rows", _no_record_built)
    with pytest.raises(RuntimeError):
        freeze.freeze_cards([_card("AAA")], run_id="job1", now=POST_CLOSE)
    monkeypatch.setattr(freeze, "record_rows", real)      # the fault is gone (not ``undo``: the store is patched too)

    assert freeze.freeze_cards([_card("AAA")], run_id="job2", now=POST_CLOSE).frozen == 1
    (led,) = rawstore.query("SELECT * FROM forecast_ledger WHERE source = 'earnings_radar'", db="forecast")
    rows = _record("AAA")
    assert len(rows) == 11
    assert {(r["run_id"], r["frozen_at"], r["model_version"]) for r in rows.values()} == \
           {(led["run_id"], led["frozen_at"], led["model_version"])}
    assert led["run_id"] == "job2"
