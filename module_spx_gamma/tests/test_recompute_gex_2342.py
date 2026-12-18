"""#2342 ("B: kapanışa çek") and #2156: the operator-run repair of stored GEX rows from their raw days.

A UW-era row whose spot lagged at fetch time (2026-11-02 kept the 10-30 close) or whose VIX was the old live file
follows the day's stored close and VIX; a stored raw day with no row (10-15, 10-19) gets one; nothing else is
written, and a chain day is never touched.
"""
from __future__ import annotations

import copy

import pytest

from revenuechaser.module_spx_gamma import import_tree as it, run, store
from revenuechaser.module_spx_gamma.__main__ import main
from .conftest import make_raw

DAY = "2026-08-14"          # make_candles() holds this day's close, 7784.0


def _raw(spot: dict | None = None, vix_obs: str | None = DAY) -> dict:
    raw = make_raw()
    raw["_meta"] = {"effective_date": DAY, "requested_date": DAY}
    raw["vix"] = {"tickers": {"^VIX": 18.25}}
    raw["store_inputs"] = {"vix": {"obs_date": vix_obs}}
    if spot is not None:
        raw["spot"] = spot
    return raw


@pytest.fixture
def day(monkeypatch):
    """One stored raw day, built from ``holder["raw"]`` with no store reads."""
    store.put_raw_day(DAY, {"asof_date": DAY}, {"a.json": b"{}"})
    holder = {"raw": _raw()}
    monkeypatch.setattr(run, "load_raw_day", lambda d: copy.deepcopy(holder["raw"]))
    monkeypatch.setattr(run, "with_store_inputs", lambda raw, d: raw)
    return holder


def _put(**fields):
    row = {k: None for k in store.GEX_FIELDS}
    row.update(fields)
    store.put_gex(DAY, row)


def test_a_lagged_spot_follows_the_close_and_only_the_spot_fields_are_written(day):
    # the Fetch recorded a close that lagged (the 10-30 close kept on 11-02); F4 moves it to the day's own close
    day["raw"] = _raw(spot={"source": "rcdata:market_series SPX (last complete close)", "value": 7580.07})
    _put(spot=7580.07, vix=18.25, net_gex_oi=-1.0, regime=None, source="uw")
    dry = run.recompute_gex()
    assert dry["status"] == "dry_run" and set(dry["changed"]) == {DAY}
    assert store.gex_days()[DAY]["spot"] == 7580.07, "a dry run writes nothing"
    out = run.recompute_gex(apply=True)
    row = store.gex_days()[DAY]
    assert row["spot"] == 7784.0 and row["regime"] is not None, "the regime follows the spot"
    assert row["net_gex_oi"] == -1.0, "a field that does not follow the spot is reported, not written"
    assert "net_gex_oi" in out["drift"][DAY]
    assert run.recompute_gex(apply=True)["changed"] == {}, "a second run changes nothing"


def test_a_vix_from_another_day_is_left_alone(day):
    day["raw"] = _raw(vix_obs="2026-08-13")
    _put(spot=7784.0, vix=17.52, source="uw")
    run.recompute_gex(apply=True)
    assert store.gex_days()[DAY]["vix"] == 17.52


def test_a_vix_of_the_day_replaces_the_old_live_file(day):
    _put(spot=7784.0, vix=17.52, source="uw")
    out = run.recompute_gex(apply=True)
    assert store.gex_days()[DAY]["vix"] == 18.25 and set(out["changed"][DAY]) == {"vix"}, \
        "a day whose spot was right keeps its other fields (F2); they are drift, not written"


def test_a_raw_day_without_a_row_gets_one(day):
    out = run.recompute_gex(apply=True)
    assert out["added"] == [DAY] and store.gex_days()[DAY]["spot"] == 7784.0


def test_no_row_is_added_before_the_close_is_stored(day):
    day["raw"]["ohlc"]["data"] = day["raw"]["ohlc"]["data"][:-1]
    out = run.recompute_gex(apply=True)
    assert out["added"] == [] and DAY in out["skipped"] and store.gex_days() == {}


def test_a_chain_day_is_never_written(day):
    day["raw"] = _raw(spot={"source": "thetadata/spx_chain", "value": 7700.0})
    _put(spot=7700.0, source="chain")
    out = run.recompute_gex(apply=True)
    assert [c["day"] for c in out["chain_days"]] == [DAY] and out["changed"] == {}
    assert store.gex_days()[DAY]["spot"] == 7700.0


def test_a_chain_row_stored_before_the_source_column_is_never_written(day):
    """A chain row written before 43e1c6bf has source NULL; only the raw day's chain spot marks it."""
    day["raw"] = _raw(spot={"source": "thetadata/spx_chain", "value": 7700.0})
    _put(spot=7700.0, vix=17.52, source=None)
    out = run.recompute_gex(apply=True)
    assert [c["day"] for c in out["chain_days"]] == [DAY] and store.gex_days()[DAY]["vix"] == 17.52


def test_import_tree_derives_a_stored_raw_day_with_no_row(day, tmp_path, monkeypatch):
    """#2156: a raw day the tree's history and snapshots lack kept no GEX row for good."""
    monkeypatch.setattr(it, "rebuild_cache", lambda: [])
    (tmp_path / "tree").mkdir()
    out = it.import_tree(tmp_path / "tree", apply=True)
    assert out["spx_gex_daily"]["derived"] == [DAY] and DAY in store.gex_days()


def test_the_cli_dry_run_prints_the_report(day, capsys):
    _put(spot=7580.07, source="uw")
    assert main(["--recompute-gex"]) == 0
    assert '"dry_run"' in capsys.readouterr().out and store.gex_days()[DAY]["spot"] == 7580.07


def test_the_cli_applies_only_the_named_days(day, capsys, monkeypatch):
    store.put_raw_day("2026-08-13", {"asof_date": "2026-08-13"}, {"a.json": b"{}"})
    read = []
    monkeypatch.setattr(run, "load_raw_day", lambda d: read.append(d) or copy.deepcopy(day["raw"]))
    _put(spot=7580.07, source="uw")
    assert main(["--recompute-gex", "--apply", "--day", DAY, "--day", DAY]) == 0
    assert store.gex_days()[DAY]["spot"] == 7784.0
    assert read == [DAY], "another stored day is not read, and a repeated --day runs once"
