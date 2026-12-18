"""#583: each name's "moves with" list, cut from the Co-movement run's own correlation matrix.

avo's decision (6 Dec 2026, via Brain), from the measurement in claude-coordinator PR 2484: up to 10 neighbours with
r >= 0.35; a name with fewer than 3 shows "no reliable co-movers". Only the measured run carries a list: 252
sessions, 1-day horizon, SPY removed. The list is stored with the run (``comov_runs.neighbours_json``, additive) so a
served run shows the same list. Offline, temp store.
"""
from __future__ import annotations

import json
import shutil

import numpy as np
import pandas as pd
import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_comovement import config, engine, report
from revenuechaser.module_comovement.tests.test_comovement import (
    _run_board_js_probe, _seed_ohlc, _seed_universe)
from revenuechaser.module_comovement.tests.test_page_pack_379 import _payload


def _corr(values: dict[tuple[str, str], float], names: list[str]) -> pd.DataFrame:
    m = pd.DataFrame(0.0, index=names, columns=names)
    for (a, b), r in values.items():
        m.loc[a, b] = m.loc[b, a] = r
    for t in names:
        m.loc[t, t] = 1.0
    return m


# ── the cut ─────────────────────────────────────────────────────────────────
def test_the_list_keeps_names_over_the_bar_strongest_first():
    names = ["X", "A", "B", "C", "D"]
    corr = _corr({("X", "A"): 0.50, ("X", "B"): 0.70, ("X", "C"): 0.36, ("X", "D"): 0.34}, names)
    got = engine.neighbours(corr)
    assert got["X"] == [["B", 0.7], ["A", 0.5], ["C", 0.36]]          # D under 0.35, X itself never listed


def test_a_name_with_fewer_than_three_gets_no_list():
    names = ["X", "A", "B", "C"]
    corr = _corr({("X", "A"): 0.9, ("X", "B"): 0.8, ("X", "C"): 0.2}, names)
    got = engine.neighbours(corr)
    assert "X" not in got and got == {}


def test_the_list_stops_at_ten():
    names = ["X", *[f"N{i:02d}" for i in range(14)]]
    corr = _corr({("X", f"N{i:02d}"): 0.40 + i / 100 for i in range(14)}, names)
    row = engine.neighbours(corr)["X"]
    assert len(row) == config.NEIGHBOUR_TOP == 10
    assert [t for t, _ in row] == [f"N{i:02d}" for i in range(13, 3, -1)]


def test_a_missing_correlation_is_never_a_neighbour():
    names = ["X", "A", "B", "C"]
    corr = _corr({("X", "A"): 0.5, ("X", "B"): 0.5, ("X", "C"): 0.5}, names)
    corr.loc["X", "C"] = corr.loc["C", "X"] = np.nan
    assert "X" not in engine.neighbours(corr)


# ── the run ─────────────────────────────────────────────────────────────────
def _market(n=400, seed=583):
    """Two groups of five on one market factor: each name has four residual co-movers."""
    rng = np.random.default_rng(seed)
    mkt = rng.normal(0, 0.012, n)
    data = {"SPY": mkt}
    for g in "AB":
        common = rng.normal(0, 0.004, n)
        for i in range(5):
            data[f"{g}{i}"] = mkt + common + rng.normal(0, 0.002, n)
    return pd.DataFrame(data, index=pd.date_range("2025-01-01", periods=n, freq="D"))


@pytest.fixture
def market(rawstore_tmp_db):
    ret = _market()
    tickers = [t for t in ret.columns if t != "SPY"]
    _seed_universe(tickers)
    _seed_ohlc(ret)
    return tickers


def test_the_default_run_lists_each_names_group(market):
    p = engine.run(no_fetch=True, persist=True)
    nb = p["neighbours"]
    assert set(nb) == set(market)
    assert {t for t, _ in nb["A0"]} == {"A1", "A2", "A3", "A4"}
    assert all(r >= config.NEIGHBOUR_MIN_R for row in nb.values() for _, r in row)


def test_the_list_is_stored_and_served_with_the_run(market):
    stored = engine.run(no_fetch=True, persist=True)
    row = rawstore.query("SELECT neighbours_json FROM comov_runs", db="comovement")[0]
    assert json.loads(row["neighbours_json"]) == stored["neighbours"]
    served = engine.run(no_fetch=True)
    assert served["as_of"] == stored["as_of"] and served["neighbours"] == stored["neighbours"]


@pytest.mark.parametrize("kw", [{"window": 126}, {"benchmark": "off"}, {"horizon": 5}])
def test_only_the_measured_run_carries_a_list(market, kw):
    p = engine.run(no_fetch=True, persist=True, **kw)
    assert p["clusters"] and p["neighbours"] is None
    rows = rawstore.query("SELECT neighbours_json FROM comov_runs", db="comovement")
    assert rows[0]["neighbours_json"] is None


# ── the page ────────────────────────────────────────────────────────────────
_LIST = {"AAA": [["BBB", 0.512], ["CCC", 0.4], ["DDD", 0.351]]}


def test_the_payload_carries_the_lists_by_name_index():
    payload = {**_payload(), "neighbours": _LIST}
    _html, data = report.render_comovement_board(payload)
    k = data["name_keys"].index("ticker")
    (row,) = data["co"]
    assert data["names"][row[0]][k] == "AAA"
    assert [data["names"][i][k] for i in row[1::2]] == ["BBB", "CCC", "DDD"]
    assert row[2::2] == [512, 400, 351]
    assert "co" not in report.render_comovement_board(_payload())[1]        # a run with no list sends none


def test_the_no_list_sentence_names_a_stale_or_stand_in_benchmark():
    new = ("Moves with: listed only when SPY's own prices are in the store and up to date "
           "(this run removed the market with a stale or stand-in series).")
    base = {**_payload(), "window": 252, "horizon": 1, "benchmark": "spy",
            "benchmark_applied": True}
    for status in ("stale", "fallback:SPX"):
        html = report.render_comovement_dashboard({**base, "benchmark_status": status})
        assert new in html
        assert "listed only for the 1y window" not in html
    applied = report.render_comovement_dashboard(
        {**base, "window": 126, "benchmark_status": "applied"})
    assert "listed only for the 1y window" in applied


@pytest.mark.skipif(shutil.which("node") is None, reason="node not on PATH")
def test_the_page_shows_the_list_or_says_there_is_none(tmp_path):
    html = report.render_comovement_dashboard({**_payload(), "neighbours": _LIST})
    assert _run_board_js_probe(html, tmp_path, "CO") == {"AAA": [["BBB", 0.512], ["CCC", 0.4], ["DDD", 0.351]]}
    listed = _run_board_js_probe(html, tmp_path, 'coHtml("AAA")')
    assert "<b>BBB</b>" in listed and "0.51" in listed and "r ≥ 0.35" in listed
    assert "No reliable co-movers" in _run_board_js_probe(html, tmp_path, 'coHtml("DDD")')
    none = report.render_comovement_dashboard(_payload())
    assert "listed only for the 1y window" in _run_board_js_probe(none, tmp_path, 'coHtml("AAA")')
