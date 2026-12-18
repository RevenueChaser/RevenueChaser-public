"""Schema 8 (#164): ``forecast_ledger``, forecast-only and append-only, keeps the first write for a key.

The v7 -> v8 migration this file once tested left with its tables (``edgar_financials``, ``price_bars_daily``, the
catalyst and orphan tables are no longer MANIFEST tables, #860); the ledger is what is left of it (#2248 xs3-35-I8).
"""
from __future__ import annotations

import datetime as _dt

from revenuechaser.core import rawstore


# ── forecast_ledger (#164d): forecast-only, append-only, first write wins ────
def _forecast(**kw):
    row = {"source": "spx_gamma", "forecast_date": "2026-10-01", "subject": "SPX",
           "target_type": "pin_prob", "target_date": "2026-10-02", "frozen_at": 1.0,
           "run_id": None, "model_version": "v1", "rank": None, "score": 0.42,
           "bucket": None, "probs": {"5700": 0.3, "5750": 0.5}, "market_cap": None,
           "sector": None, "shown_price": 5730.5, "stop": None, "target": None}
    row.update(kw)
    return row


_FORECAST_KEY = ("spx_gamma", "2026-10-01", "SPX", "pin_prob", "2026-10-02")


def test_forecast_ledger_keeps_the_first_write_for_a_key(rawstore_tmp_db):
    rawstore.write_rows("forecast_ledger", [_forecast()])
    rawstore.write_rows("forecast_ledger", [_forecast(model_version="v2", score=0.9)])
    assert rawstore.count("forecast_ledger") == 1
    row = rawstore.get("forecast_ledger", _FORECAST_KEY)
    assert row["model_version"] == "v1" and row["score"] == 0.42


def test_forecast_ledger_first_write_wins_within_one_bulk_batch(rawstore_tmp_db):
    # 70 rows take the bulk path; the duplicate of row 0 comes last.
    rows = [_forecast(subject=f"T{i:03d}", target_type="pick", target_date="2026-10-01")
            for i in range(70)]
    rows.append({**rows[0], "score": 99.0})
    rawstore.write_rows("forecast_ledger", rows)
    assert rawstore.count("forecast_ledger") == 70
    first = rawstore.get("forecast_ledger", ("spx_gamma", "2026-10-01", "T000", "pick", "2026-10-01"))
    assert first["score"] == 0.42


def test_forecasts_differing_only_in_target_date_both_persist(rawstore_tmp_db):
    rawstore.write_rows("forecast_ledger", [_forecast(), _forecast(target_date="2026-10-03")])
    assert rawstore.count("forecast_ledger") == 2


def test_forecast_round_trips_probs_and_dates(rawstore_tmp_db):
    rawstore.write_rows("forecast_ledger", [_forecast(stop=5600.0, target=5800.0)])
    row = rawstore.get("forecast_ledger", _FORECAST_KEY)
    assert row["probs"] == {"5700": 0.3, "5750": 0.5}
    assert row["forecast_date"] == _dt.date(2026, 10, 1)
    assert row["target_date"] == _dt.date(2026, 10, 2)
    assert (row["stop"], row["target"]) == (5600.0, 5800.0)


