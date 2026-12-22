"""Swing board -> forecast ledger (#128). Offline; the store is a temp DuckDB."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar as cal
from revenuechaser.core import ledger, rawstore
from revenuechaser.core.tests.d01_seed import seed_d01
from revenuechaser.rcdata.tests import prices_store
from revenuechaser.module_swing_potential import config, freeze

D = date(2026, 10, 2)
POST_CLOSE = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)      # 17:00 ET
INTRADAY = datetime(2026, 10, 2, 16, 0, tzinfo=timezone.utc)        # 12:00 ET


def _cand(ticker, quality, bucket="minervini+weinstein", **kw):
    c = {"ticker": ticker, "price": 20.0, "market_cap": 3.0e9, "sector": "Industrials",
         "bucket": bucket, "quality": quality, "stop": 18.0, "target": 24.0}
    c.update(kw)
    return c


def _payload(candidates, **kw):
    p = {"is_fixture": False, "no_data": False, "data_quality": {"spy_stale": False},
         "candidates": candidates}
    p.update(kw)
    return p


def _close_plus(minutes):
    return cal.session_close(D).timestamp() + minutes * 60




def _stored():
    return rawstore.query("SELECT * FROM forecast_ledger WHERE source = 'swing' ORDER BY rank", db="forecast")




# ── the mapping ──────────────────────────────────────────────────────────────

def test_picks_map_the_shown_candidates_column_by_column():
    rows = freeze.picks([_cand("AAA", 91.5, "minervini+weinstein"),
                         _cand("BBB", None, "qullamaggie", stop=None, target=None)])
    assert rows[0] == {"subject": "AAA", "rank": 1, "score": 91.5, "bucket": "minervini+weinstein",
                       "market_cap": 3.0e9, "sector": "Industrials", "shown_price": 20.0, "stop": 18.0,
                       "target": 24.0}
    assert rows[1]["rank"] == 2 and rows[1]["score"] is None and rows[1]["bucket"] == "qullamaggie"
    assert rows[1]["stop"] is None and rows[1]["target"] is None


def test_rank_is_the_one_based_position_in_candidates():
    assert [r["rank"] for r in freeze.picks([_cand("A", 3), _cand("B", 2), _cand("C", 1)])] == [1, 2, 3]


# ── model version ────────────────────────────────────────────────────────────

# Spelled out on purpose: this is the config the board scores with today. Editing any threshold in
# config.py fails this test until ``SELECTION_VERSION`` is bumped and this block is updated with it.
GOLDEN_CONFIG = {
    "MIN_PRICE": 5.0, "MIN_DOLLAR_VOLUME": 250000, "RS_MIN": 70, "ABOVE_52W_LOW": 1.3, "WITHIN_52W_HIGH": 0.75, "VOL_CONFIRM": 1.5,
    "VOL_WINDOW": 5, "VOL_AVG_DAYS": 20, "BREAKOUT_HIGH_PCT": 0.98, "MOVE_MIN": 0.25, "TIGHT_RECENT": 10, "TIGHT_BEFORE": 20, "ADR_MIN": 0.03, "W_12_1": 0.5, "W_PROX": 0.25,
    "W_CONS": 0.25, "CONSISTENCY_LOOKBACK": 126, "STOP_ATR": 2.0, "TARGET_R": 2.0, "ATR_PERIOD": 14,
    "Q_WEIGHTS": {"minervini": 40, "weinstein": 30, "qullamaggie": 30},
    "Q_RULE_TOTALS": {"minervini": 8, "weinstein": 5, "qullamaggie": 7},
    "EMA_FAST": 10, "EMA_SLOW": 20, "EMA_PREV_SESSIONS": 5, "SMA_SHORT": 50, "SMA_MID": 150,
    "SMA_LONG": 200, "MA_PREV_SESSIONS": 21, "YEAR_SESSIONS": 252,
}
GOLDEN_VERSION = "8"                # 8: #2381 returns on SPY's sessions, #2401 rank population
GOLDEN_MODEL_VERSION = "8+a1203056"


def test_the_effective_config_is_the_golden_config():
    assert freeze.effective_config() == GOLDEN_CONFIG


def test_the_model_version_is_the_golden_version():
    assert config.SELECTION_VERSION == GOLDEN_VERSION
    assert freeze.model_version() == GOLDEN_MODEL_VERSION


# ── the whole freeze ─────────────────────────────────────────────────────────

# #2165: Compustat keeps a row for a name after its trading ended, the previous high, low and close carried with open
# and volume NULL. Such a row is not a session bar: the scan drops the name as stale and the freeze refuses it.

PREV = date(2026, 10, 1)


def _bar(ticker, day, close=20.0, **kw):
    return {"ticker": ticker, "session_date": day, "open": close, "high": close + 1, "low": close - 1,
            "close": close, "volume": 1000.0, "source": "wrds/compustat", **kw}


def _carried(ticker, day, prev):
    """``prev`` carried to ``day`` the way the Compustat row arrives: open and volume NULL, the rest repeated."""
    return {**prev, "session_date": day, "open": None, "volume": None}


def _seed(names, extra=()):
    """Real bars of PREV and D for ``names`` (SPY among them), then ``extra`` rows, in a file built after D's close."""
    rows = [_bar(t, d) for t in names for d in (PREV, D)]
    prices_store.put_bars([*rows, *extra], built_at=_close_plus(45))


def _halt_rows():
    prev = _bar("HALT", PREV, close=72.99)
    return [prev, _carried("HALT", D, prev)]


def test_a_carried_forward_row_is_not_the_names_newest_bar(rawstore_tmp_db):
    quiet_prev = _bar("QUIET", PREV, close=8.0)
    _seed(["SPY", "AAA"], [*_halt_rows(), quiet_prev, {**quiet_prev, "session_date": D, "open": None, "volume": 0.0}])
    got = ledger.d01_last_bars(["HALT", "AAA", "QUIET"], upto=D)
    assert got["HALT"][0] == PREV.isoformat()
    assert got["AAA"][0] == D.isoformat()
    assert got["QUIET"][0] == D.isoformat()       # an ordinary no-trade day (open NULL, volume 0) is still a bar
    assert ledger.d01_last_bars(["HALT"])["HALT"][0] == PREV.isoformat()      # the unbounded read too


def test_the_scan_drops_a_name_whose_d_row_is_carried_forward(rawstore_tmp_db):
    """20 names, so one stale name stays under ``STALE_DROP_MAX_SHARE`` and the drop applies."""
    from revenuechaser.core import screen_common
    names = [f"N{i:02d}" for i in range(1, 20)]
    _seed(["SPY", *names], _halt_rows())
    assert screen_common.stale_names([*names, "HALT"], D) == {"HALT"}


def test_the_freeze_refuses_a_pick_whose_d_row_is_carried_forward(rawstore_tmp_db):
    _seed(["SPY", "AAA"], _halt_rows())
    ledger.take_notes()
    out = freeze.freeze_payload(_payload([_cand("AAA", 90.0), _cand("HALT", 80.0, price=72.99)]),
                                run_id="r1", now=POST_CLOSE)
    assert out.frozen == 0 and rawstore.count("forecast_ledger") == 0
    (note,) = ledger.take_notes()
    assert "HALT" in note and "no 2026-10-02 bar after the close" in note and "AAA" not in note
