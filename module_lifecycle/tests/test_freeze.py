"""The Lifecycle freeze (#65): every listed name goes to the ledger with its record, once a session, or none does."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from revenuechaser.core import calendar, ledger, rawstore
from revenuechaser.module_lifecycle import config, freeze
from revenuechaser.module_lifecycle.tests.test_pipeline import FALLEN, _bars, _scan, market  # noqa: F401 - fixture
from revenuechaser.rcdata.tests import prices_store

DAY = date(2026, 12, 23)
EVENING = datetime(2026, 12, 23, 20, 0, tzinfo=ZoneInfo("America/New_York"))
BUILT = calendar.session_close(DAY).timestamp() + 45 * 60


@pytest.fixture
def payload(rawstore_tmp_db, market):  # noqa: F811
    """The scan of the pipeline tests' market, its bars written after the close."""
    prices_store.put_bars(_bars("SPY", [500.0] * len(FALLEN)) + _bars("GOOD", FALLEN), built_at=BUILT)
    ledger.take_notes()
    return _scan()


def _frozen(table="forecast_ledger"):
    return rawstore.query(f"SELECT * FROM {table}", db="forecast")


def _freeze(payload, now=EVENING):
    return freeze.freeze_payload(payload, run_id="run-1", now=now)


def test_a_press_freezes_every_listed_name_and_its_record(payload):
    out = _freeze(payload)
    assert (out.frozen, out.forecast_date) == (1, DAY), out.message
    (pick,), (kept,) = _frozen(), _frozen("lifecycle_record")
    assert (pick["source"], pick["subject"], pick["bucket"], pick["rank"], pick["score"], pick["shown_price"]) == (
        "lifecycle", "GOOD", "aligned", 1, 1.75, 35.0)
    assert (kept["name"], kept["security_id"], kept["cik"], kept["board_column"], kept["stage"]) == (
        "GOOD Inc", "sym:GOOD", "0000000001", "aligned", "confirmed")
    assert (kept["peak"], kept["trough"], str(kept["trough_day"])) == (100.0, 20.0, payload["rows"][0]["trough_day"])
    assert {k: kept[k] for k in ("run_id", "frozen_at", "model_version")} == {
        k: pick[k] for k in ("run_id", "frozen_at", "model_version")}


def test_every_figure_of_the_record_is_a_field_of_the_row_and_a_column_of_the_table(payload):
    columns = {c.split()[0] for c in rawstore.MANIFEST[freeze.TABLE]["columns"] if not c.startswith("PRIMARY")}
    assert set(freeze.FIGURES) <= set(payload["rows"][0])
    assert columns == {*freeze.FIGURES, "forecast_date", "subject", "board_column", "model_version", "run_id", "frozen_at"}


def test_the_second_press_of_a_session_writes_nothing(payload):
    _freeze(payload)
    again = _freeze({**payload, "rows": [{**payload["rows"][0], "price": 1.0, "peak": 1.0}]})
    assert again.frozen == 0 and "already frozen" in again.message
    assert [r["shown_price"] for r in _frozen()] == [35.0] and [r["peak"] for r in _frozen("lifecycle_record")] == [100.0]


def test_a_record_that_cannot_be_written_leaves_the_ledger_empty_too(payload, monkeypatch):
    monkeypatch.setattr(freeze, "TABLE", "no_such_table")
    with pytest.raises(Exception):
        _freeze(payload)
    assert _frozen() == [] and _frozen("lifecycle_record") == []


@pytest.mark.parametrize("change, said", [
    ({"prices_outage": True}, "too many names have no price"),
    ({"data_as_of": "2026-12-22"}, "the board shows 2026-12-22, not 2026-12-23"),
    ({"no_data": True}, "no data"),
    ({"rows": []}, "no candidates"),
])
def test_a_day_that_cannot_be_trusted_is_refused_whole(payload, change, said):
    out = _freeze({**payload, **change})
    assert out.frozen == 0 and said in out.message
    assert _frozen() == [] and _frozen("lifecycle_record") == []


def test_a_listed_name_without_its_own_bar_refuses_the_day(payload):
    ghost = {**payload["rows"][0], "ticker": "GHOST"}
    out = _freeze({**payload, "rows": [*payload["rows"], ghost]})
    assert out.frozen == 0 and "GHOST" in out.message and _frozen() == []


# Spelled out on purpose: a changed rule must bump ``SELECTION_VERSION`` with it, or two rules share one record.
GOLDEN_CONFIG = {
    "EXCLUDED_SECTORS": ("Financial Services", "Real Estate"), "MIN_MARKET_CAP": 150_000_000, "MAX_MARKET_CAP": 50_000_000_000,
    "MIN_BARS": 252, "MIN_FALL": 0.6, "BASE_MONTHS": 12, "NEAR_HIGH": 0.15, "OFF_TROUGH": 0.2, "SHARES_SHRINK": -0.02,
    "SHARES_IMPLAUSIBLE": 0.6, "STALE_DAYS": 470, "PEAK_SPIKE": 1.5, "PEAK_RELISTED_DAYS": 90,
}


def test_the_rule_and_its_version_are_the_golden_ones():
    assert freeze.effective_config() == GOLDEN_CONFIG
    assert config.SELECTION_VERSION == 1 and freeze.model_version() == "1+6da2b9a2"
