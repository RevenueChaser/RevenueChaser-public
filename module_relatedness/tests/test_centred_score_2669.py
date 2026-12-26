"""#2669: the company vectors are compared after their mean is taken out (avo, 25 Dec 2026: "Yeni puana geç").

The embedder is faked at its boundary (``embeddings._embed``): no model download, no network."""
from __future__ import annotations

import json

import numpy as np
import pytest

from revenuechaser.module_relatedness import config, embeddings, engine, similarity
from revenuechaser.module_relatedness.tests import service_fixture as svc

#: What every annual report says, and what sets each company apart. Raw, PLAIN is closest to everybody.
COMMON = np.asarray([10.0, 0.0, 0.0])
OWN = {"CHIP1": [0, 3.0, 0.5], "CHIP2": [0, 2.0, 0.4], "BREAD1": [0, -3.0, 0.5], "BREAD2": [0, -2.0, 0.4],
       "PLAIN": [0, 0.0, 0.1]}


def _vectors() -> dict:
    out = {}
    for t, own in OWN.items():
        v = (COMMON + np.asarray(own)).astype("float32")
        out[t] = v / np.linalg.norm(v)
    return out


def _profiles(tickers) -> dict:
    return {t: svc.attributes(products=["x"]) for t in tickers}


def _measured_form(vectors: dict) -> np.ndarray:
    """The form that was measured (claude-coordinator ``2026-12-23_1154_claude-b_peer-score-draw-2669.py``)."""
    e = np.asarray([vectors[t] for t in sorted(vectors)], dtype="float32")
    has = np.linalg.norm(e, axis=1) > 0
    c = np.zeros_like(e)
    c[has] = e[has] - e[has].mean(axis=0)
    c[has] /= np.linalg.norm(c[has], axis=1, keepdims=True)
    return c


def test_the_shared_wording_no_longer_makes_a_peer():
    vectors = _vectors()
    peers, _ = similarity.blended_peer_lists(_profiles(vectors), {}, vectors, None, top=5)
    raw = {t: float(vectors["CHIP1"] @ v) for t, v in vectors.items() if t != "CHIP1"}
    assert min(raw.values()) > 0.8                                  # as they are, everybody is alike
    assert [p["peer"] for p in peers["CHIP1"]] == ["CHIP2"]         # a baker is no peer of a chip maker
    assert "BREAD1" in {p["peer"] for p in peers["BREAD2"]}


def test_the_score_is_the_measured_one_on_the_same_input():
    rng = np.random.default_rng(2669)
    vectors = {f"T{i:02d}": v / np.linalg.norm(v) for i, v in enumerate(rng.random((60, 8)).astype("float32"))}
    vectors["T07"] = np.zeros(8, "float32")
    blend = similarity.Blend(_profiles(vectors), {}, vectors)
    c = _measured_form(vectors)
    want = config.W_DO * (c @ c.T)
    got = blend.block(range(60))
    assert np.allclose(got, want, atol=1e-6)
    for i, t in enumerate(blend.tickers):
        first = [j for j in np.argsort(-want[i], kind="stable") if j != i and want[i][j] > 1e-6][:25]
        assert {p["peer"] for p in blend.top(t, got[i], 25)} == {blend.tickers[j] for j in first}


def test_a_company_without_a_vector_stays_at_zero_and_out_of_the_mean():
    vectors = _vectors()
    blend = similarity.Blend(_profiles([*vectors, "NONE"]), {}, {**vectors, "NONE": np.zeros(3, "float32")})
    without = similarity.Blend(_profiles([*vectors, "NONE"]), {}, vectors)
    assert not blend.row("NONE").any()
    assert np.array_equal(blend.row("CHIP1"), without.row("CHIP1"))
    assert np.allclose(similarity.vector_mean({**vectors, "NONE": np.zeros(3, "float32")}),
                       np.mean(list(vectors.values()), axis=0))
    assert similarity.vector_mean({}) is None


def test_a_broken_vector_counts_as_none():
    vectors = _vectors()
    blend = similarity.Blend(_profiles([*vectors, "BAD"]), {}, {**vectors, "BAD": np.full(3, np.nan, "float32")})
    without = similarity.Blend(_profiles([*vectors, "BAD"]), {}, vectors)
    assert np.array_equal(blend.row("CHIP1"), without.row("CHIP1")) and not blend.row("BAD").any()


def test_a_board_of_one_company_has_no_direction_left():
    v = {"CHIP1": _vectors()["CHIP1"]}
    assert not similarity.Blend(_profiles(["CHIP1", "NONE"]), {}, v).block([0, 1]).any()


# ── the run saves the mean, and a Refresh scores against it ─────────────────
@pytest.fixture
def board(rawstore_tmp_db, tmp_path, monkeypatch):
    """Five profiled companies whose texts embed to ``_vectors``; ``put(ticker, own)`` changes one of them."""
    monkeypatch.setattr(config, "RELATEDNESS_JSON", tmp_path / "relatedness_latest.json")
    own = {t: list(v) for t, v in OWN.items()}
    monkeypatch.setattr(embeddings, "_embed", lambda texts: np.asarray(
        [(COMMON + np.asarray(own[t.split("#")[0]])).tolist() for t in texts], dtype="float32"))
    version = dict.fromkeys(own, 0)

    def seed(newer=()):
        svc.seed(monkeypatch, [svc.row(t, {"products": ["x"]}, cik=str(i), profile_json={"summary": f"{t}#{version[t]}"},
                                       fetched_at=4e9 if t in newer else 1.0) for i, t in enumerate(own, 1)])

    def put(ticker, value):
        own[ticker] = value
        version[ticker] += 1
        seed(newer={ticker})
    seed()
    monkeypatch.setattr(engine, "select_pilot", lambda limit=None: list(own))
    return put


def _pair(payload, a, b):
    return next((p["score"] for p in payload["peers"][a] if p["peer"] == b), None)


def test_a_refresh_scores_a_changed_company_against_the_saved_mean(board):
    first = engine.run(no_fetch=True)
    saved = json.loads(config.RELATEDNESS_JSON.read_text(encoding="utf-8"))["vector_mean"]
    assert first["similarity"] == "embedding" and first["score_rule"] == config.SCORE_RULE
    assert saved == pytest.approx(similarity.vector_mean(_vectors()).tolist(), abs=1e-6)

    board("PLAIN", [0, 2.5, 4])             # far enough that a mean made again would score 0.22, not the saved one's 0.36
    second = engine.run(no_fetch=True)
    assert second["incremental"]["changed"] == 1
    assert second["vector_mean"] == saved                           # the full run's, for the Refresh after this one too
    assert _pair(second, "CHIP1", "CHIP2") == _pair(first, "CHIP1", "CHIP2")
    v = {**_vectors(), "PLAIN": embeddings._unit((COMMON + np.asarray([0, 2.5, 4])).astype("float32"))}
    want = similarity.Blend(_profiles(v), {}, v, mean=saved)
    assert _pair(second, "CHIP1", "PLAIN") == pytest.approx(
        float(want.row("CHIP1")[want.index["PLAIN"]]), abs=1e-4)


def test_a_run_of_a_few_names_leaves_no_mean_for_the_board(board):
    engine.run(no_fetch=True, tickers=["CHIP1", "CHIP2", "BREAD1"])
    assert engine.load_payload()["vector_mean"] is None
    assert engine._incremental_base() is None
    assert "incremental" not in engine.run(no_fetch=True)           # the next Refresh scores every pair
