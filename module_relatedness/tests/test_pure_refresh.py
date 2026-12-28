"""Refresh (no_fetch) is pure: no store write and no N x N market matrix; Fetch is locked (#115)."""
from __future__ import annotations

import numpy as np
import pytest

from revenuechaser.core import job_lock, rawstore
from revenuechaser.module_relatedness import config, embeddings, engine
from revenuechaser.module_relatedness.tests import service_fixture as svc

_WRITERS = ("write_rows", "update_columns", "replace_all", "sync_rows", "transaction", "atomic", "execute", "delete",
            "clear")


def _count_writes(monkeypatch) -> list:
    """Every store write asked for, recorded and refused. Recorded, because the engine catches a failed embedder and
    scores on the tags: a raise alone would pass unseen."""
    asked = []

    def refuse(name):
        def boom(*a, **k):
            asked.append((name, a[:1]))
            raise AssertionError(f"rawstore.{name} was called")
        return boom
    for name in _WRITERS:
        monkeypatch.setattr(rawstore, name, refuse(name))
    return asked


@pytest.fixture
def board(rawstore_tmp_db, tmp_path, monkeypatch):
    """Three profiled companies with no stored vector, so a run that writes has something to write."""
    texts = {"NVDA": [1.0, 0.0, 0.2], "AMD": [0.9, 0.1, 0.2], "KR": [0.0, 1.0, 0.2]}
    monkeypatch.setattr(config, "RELATEDNESS_JSON", tmp_path / "relatedness_latest.json")
    monkeypatch.setattr(embeddings, "_embed", lambda asked: np.asarray([texts[t] for t in asked], dtype="float32"))
    monkeypatch.setattr(engine, "select_pilot", lambda limit=None: list(texts))
    svc.seed(monkeypatch, [svc.row(t, {"products": ["x"]}, cik=str(i), profile_json={"summary": t})
                           for i, t in enumerate(texts, 1)])


def test_a_refresh_writes_nothing_to_the_store(board, monkeypatch):
    with monkeypatch.context() as patched:
        asked = _count_writes(patched)
        payload = engine.run(no_fetch=True)
    assert payload["n"] == 3 and payload["similarity"] == "embedding"
    assert asked == []
    engine.score(only_if_new=False)                 # the same run told to write: there was something to write
    assert rawstore.count("relatedness_embeddings") == 3 and rawstore.count("relatedness_scores") > 0


def test_a_fetch_is_refused_while_another_run_holds_the_lock(board, monkeypatch):
    def ran(*a, **k):
        raise AssertionError("the Fetch ran beside the run that holds the lock")
    monkeypatch.setattr(engine, "_run", ran)
    with job_lock.acquire("relatedness", wait=0) as got:
        assert got
        with pytest.raises(engine.AlreadyRunning):
            engine.run(no_fetch=False)


def _market_prices(n: int = 260, seed: int = 5):
    """Closes with a shared market factor, gaps, and a pair with too little overlap."""
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-02", periods=n, freq="B")
    market = rng.normal(0.0003, 0.010, n)
    common = rng.normal(0.0002, 0.008, n)

    def px(r):
        return 100.0 * np.exp(np.cumsum(r))

    df = pd.DataFrame({
        "NVDA": px(market + common + rng.normal(0, 0.002, n)),
        "AMD": px(market + common + rng.normal(0, 0.002, n)),
        "TSM": px(market + rng.normal(0, 0.006, n)),
        "ODD": px(rng.normal(0, 0.012, n)),
        "SPY": px(market + rng.normal(0, 0.001, n)),
    }, index=idx)
    df.loc[df.index[20:35], "AMD"] = np.nan           # a gap inside the window
    df.loc[df.index[:120], "NVDA"] = np.nan           # NVDA lists late ...
    df["SHORTY"] = px(rng.normal(0, 0.012, n))
    df.loc[df.index[151:], "SHORTY"] = np.nan         # ... SHORTY ends early: ~30 shared rows
    return df


def _market_peers():
    def e(peer):
        return {"peer": peer, "score": 1.0, "percentile": 100, "shared": []}
    return {
        "NVDA": [e("AMD"), e("TSM"), e("SHORTY"), e("GHOST"), e(None)],
        "AMD": [e("NVDA"), e("ODD")],
        "TSM": [e("NVDA"), e("AMD")],
    }


def test_peer_market_never_builds_a_correlation_matrix(rawstore_tmp_db, monkeypatch):
    from revenuechaser.module_comovement import ohlc as comov_ohlc
    from revenuechaser.module_comovement import returns as comov_returns

    def boom(*a, **k):
        raise AssertionError("_attach_peer_market must stay pair-only, never N x N")

    monkeypatch.setattr(comov_returns, "correlation", boom)
    monkeypatch.setattr(comov_ohlc, "price_frame", lambda tickers, start=None: _market_prices())
    peers = _market_peers()
    engine._attach_peer_market(peers)
    amd = next(p for p in peers["NVDA"] if p["peer"] == "AMD")
    assert set(amd["move"]) == {1, 3, 5, 10} and "beyond_spy" in amd


def test_peer_market_computes_log_returns_once_per_horizon(rawstore_tmp_db, monkeypatch):
    from revenuechaser.module_comovement import config as comov_config
    from revenuechaser.module_comovement import ohlc as comov_ohlc
    from revenuechaser.module_comovement import returns as comov_returns

    assert comov_config.DEFAULT_HORIZON in comov_config.HORIZONS
    seen = []
    real = comov_returns.log_returns

    def counting(prices, *a, horizon=1, **k):
        seen.append(horizon)
        return real(prices, *a, horizon=horizon, **k)

    monkeypatch.setattr(comov_returns, "log_returns", counting)
    monkeypatch.setattr(comov_ohlc, "price_frame", lambda tickers, start=None: _market_prices())
    engine._attach_peer_market(_market_peers())
    assert sorted(seen) == sorted(comov_config.HORIZONS)


def test_peer_market_equals_the_full_matrix_values(rawstore_tmp_db, monkeypatch):
    import math
    from revenuechaser.module_comovement import config as comov_config
    from revenuechaser.module_comovement import ohlc as comov_ohlc
    from revenuechaser.module_comovement import returns as comov_returns

    prices = _market_prices()
    monkeypatch.setattr(comov_ohlc, "price_frame", lambda tickers, start=None: prices)
    peers = _market_peers()
    engine._attach_peer_market(peers)

    # Reference: the full pandas matrices, looked up per pair.
    corr_by_h = {}
    for n in comov_config.HORIZONS:
        ret, _ = comov_returns.log_returns(prices, horizon=n)
        corr_by_h[n] = comov_returns.correlation(ret)
    ret1, _ = comov_returns.log_returns(prices, horizon=comov_config.DEFAULT_HORIZON)
    cols = [c for c in ret1.columns if c != "SPY"]
    resid = comov_returns.correlation(comov_returns.residualize(ret1[cols], ret1["SPY"]))

    def look(m, a, b):
        if a not in m.columns or b not in m.columns:
            return None
        v = float(m.loc[a, b])
        return None if math.isnan(v) else v

    n_move = n_spy = n_none = 0
    for focal, entries in peers.items():
        for p in entries:
            want_move = {n: look(corr_by_h[n], focal, p["peer"])
                         for n in comov_config.HORIZONS if n in corr_by_h}
            want_move = {n: v for n, v in want_move.items() if v is not None}
            got_move = p.get("move") or {}
            assert set(got_move) == set(want_move), (focal, p["peer"])
            for n, v in want_move.items():
                assert got_move[n] == pytest.approx(v, abs=1e-4)
            want_spy = look(resid, focal, p["peer"]) if focal in resid.columns else None
            if want_spy is None:
                assert "beyond_spy" not in p, (focal, p["peer"])
            else:
                assert p["beyond_spy"] == pytest.approx(want_spy, abs=1e-4)
            n_move += bool(want_move)
            n_spy += want_spy is not None
            n_none += not want_move and want_spy is None
    # The fixture really exercises present values and unavailable ones.
    assert n_move >= 4 and n_spy >= 4 and n_none >= 2
    shorty = next(p for p in peers["NVDA"] if p["peer"] == "SHORTY")
    assert "move" not in shorty and "beyond_spy" not in shorty
    none_peer = next(p for p in peers["NVDA"] if p["peer"] is None)
    assert "move" not in none_peer and "beyond_spy" not in none_peer




def test_the_pairs_stat_counts_the_peer_pairs_shown_with_separators_and_names_the_pairs_compared():
    # #391 R4: it showed every pair compared (12982060, no separator) as "Pairs scored".
    from revenuechaser.module_relatedness import report
    html = report._summary_html({"n": 2, "n_pairs": 12982060,
                                 "peers": {"A": [{"peer": "B"}] * 1200, "B": [{"peer": "A"}]}})
    assert ">1,201<" in html and "Peer pairs" in html and "of 12,982,060 compared" in html
    assert "Pairs scored" not in html








def test_a_profile_that_names_no_party_is_counted_on_the_board():
    # Plan 16 Nov step 12 (V3): 900 live profiles (MSFT, AAPL among them) named no customer, supplier or competitor.
    from revenuechaser.module_relatedness import report
    html = report._summary_html({"n": 3, "no_parties": ["AAPL", "MSFT"]})
    assert "2 name no customer, supplier or competitor" in html
    assert "name no customer" not in report._summary_html({"n": 3, "no_parties": []})
