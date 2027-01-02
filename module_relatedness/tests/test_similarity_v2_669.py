"""#669: Relatedness similarity v2 on local embeddings (plan 2026-10-30 Step 2).

The embedder is faked at its boundary (``embeddings._embed``): no model download, no network."""
from __future__ import annotations

import numpy as np
import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_relatedness import config, embeddings, engine, similarity, store
from revenuechaser.module_relatedness.tests.test_relatedness import _prof, _seed_filings
from revenuechaser.module_value_chain import aliases


def _fake_embed(calls):
    def embed(texts):
        calls.append(list(texts))
        out = []
        for t in texts:
            t = t.lower()
            out.append([1.0, 0.0, 0.0] if "gpu" in t else [0.0, 1.0, 0.0] if "bread" in t else [0.0, 0.0, 1.0])
        return np.asarray(out, dtype="float32")
    return embed


def _pj(summary, segments=(), customers=(), business_model="product", stage="operating"):
    return {"summary": summary, "segments": list(segments), "customers": list(customers), "suppliers": [],
            "business_model": business_model, "channel": "direct", "stage": stage}


def test_segment_lines_carry_their_share_and_the_summary_weighs_one():
    ps = embeddings.pieces(_pj("Chips.", [{"name": "Compute", "share": 0.7, "products": ["gpu"]},
                                          {"name": "Gaming", "share": 0.3, "end_markets": ["pc"]}]))
    assert ps == [("Chips.", 1.0), ("Compute: gpu", 0.7), ("Gaming: pc", 0.3)]


def test_segments_without_a_share_split_one_weight_equally():
    ps = embeddings.pieces(_pj("", [{"name": "A"}, {"name": "B", "share": 0.5}]))
    assert ps == [("A", 0.5), ("B", 0.5)]
    assert embeddings.pieces({}) == []


def test_a_vector_is_cached_and_made_again_only_when_its_text_changes(rawstore_tmp_db, monkeypatch):
    calls = []
    monkeypatch.setattr(embeddings, "_embed", _fake_embed(calls))
    pjs = {"AAA": _pj("We sell gpu chips."), "BBB": _pj("We bake bread.")}
    first = embeddings.company_vectors(pjs)
    assert len(calls) == 1 and sorted(first) == ["AAA", "BBB"]
    row = rawstore.get("relatedness_embeddings", ("AAA", config.EMBED_MODEL))
    assert row["dim"] == 3 and len(bytes(row["vector"])) == embeddings.HASH_BYTES + 3 * 4

    again = embeddings.company_vectors(pjs)
    assert len(calls) == 1                                  # nothing changed: no embed call
    assert np.allclose(again["AAA"], first["AAA"])

    pjs["BBB"] = _pj("We make gpu boards now.")
    embeddings.company_vectors(pjs)
    assert calls[-1] == ["We make gpu boards now."]          # only the changed company
    assert rawstore.count("relatedness_embeddings") == 2     # replaced in place, not a second row


def test_a_refresh_embeds_in_memory_and_writes_no_vector(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(embeddings, "_embed", _fake_embed([]))
    out = embeddings.company_vectors({"AAA": _pj("gpu")}, write=False)
    assert "AAA" in out
    assert rawstore.count("relatedness_embeddings") == 0


def test_two_spellings_of_one_party_are_one_company():
    """#2396: parties compare by Value Chain's resolver, not by their normalised text."""
    names = aliases.spine_names([{"ticker": "HD", "name": "HOME DEPOT, INC.", "cik": "354950",
                                  "security_type": "common", "tier": "A"}])
    def parties(*customers):
        return similarity.chain_sets(_pj("", customers=[{"name": c} for c in customers]), names)[1]
    assert parties("TSMC") == parties("Taiwan Semiconductor Manufacturing Company Limited") == {"TSM"}
    assert parties("The Home Depot, Inc.") == {"HD"}
    assert parties("Acme Widgets") == parties("Acme Widgets Inc.") != parties("Acme Holdings")
    assert parties("Retailers", "distributors") == set()        # a kind of customer is no shared company


def test_a_truck_suppliers_daimler_is_not_the_car_maker_3359():
    """Allison sells transmissions to Daimler Truck and calls it "Daimler AG"; Cooper-Standard sells to the car maker. The two
    share no customer, and Kirby's truck engines are not the car maker's either."""
    names = aliases.spine_names([{"ticker": "MBGAF", "name": "DAIMLER AG", "security_type": "common", "tier": "C"}])
    pjs = {t: _pj("", customers=[{"name": n}], business_model=t, stage=t)
           for t, n in (("ALSN", "Daimler AG"), ("CPS", "Mercedes-Benz"), ("KEX", "Daimler"), ("XPER", "Daimler"))}
    blend = similarity.Blend({t: _prof(products=["x"]) for t in pjs}, pjs, {}, names=names)
    channel, bonus = config.W_STRUCT / 4, config.W_CHAIN * config.W_CHAIN_NAMES
    for a, b, shared in (("ALSN", "CPS", 0), ("KEX", "CPS", 0), ("XPER", "CPS", 1)):
        assert blend.row(a)[blend.index[b]] == pytest.approx(channel + shared * bonus, abs=1e-5), a


def test_a_company_that_names_the_other_earns_no_party_bonus():
    """#2396: AMKR names Nvidia as a customer. A customer is no peer: the bonus needs a third company both name."""
    profiles = {t: _prof(products=["x"]) for t in ("AMKR", "NVDA", "ZZZ")}
    pjs = {"AMKR": _pj("", customers=[{"name": "Nvidia Corporation"}, {"name": "TSMC"}], business_model="a", stage="b"),
           "NVDA": _pj("", customers=[{"name": "NVIDIA"}], business_model="c", stage="d"),    # its own name in its list
           "ZZZ": _pj("", customers=[{"name": "Taiwan Semiconductor"}], business_model="e", stage="f")}
    blend = similarity.Blend(profiles, pjs, {})              # no vectors: what is left is the parties and the structure
    channel = config.W_STRUCT / 4                            # every profile's channel is "direct"
    bonus = config.W_CHAIN * config.W_CHAIN_NAMES
    assert blend.row("AMKR")[blend.index["NVDA"]] == pytest.approx(channel, abs=1e-5)
    assert blend.row("AMKR")[blend.index["ZZZ"]] == pytest.approx(channel + bonus, abs=1e-5)


def test_the_score_is_the_weighted_sum_of_the_three_signals():
    profiles = {t: _prof(products=["x"]) for t in ("A", "B", "C")}
    pjs = {"A": _pj("", customers=[{"name": "Apple Inc", "type": "oem"}]),
           "B": _pj("", customers=[{"name": "APPLE", "type": "oem"}]),
           "C": _pj("", business_model="subscription", stage="clinical")}
    v = {"A": np.asarray([1, 0], "float32"), "B": np.asarray([1, 0], "float32"), "C": np.asarray([0, 1], "float32")}
    sectors = {"A": "Technology", "B": "Technology", "C": "Healthcare"}
    peers, scores = similarity.blended_peer_lists(profiles, pjs, v, sectors, top=5)
    ab = config.W_DO * 1 + config.W_CHAIN * (config.W_CHAIN_TYPES * 1 + config.W_CHAIN_NAMES * 1) + config.W_STRUCT
    ac = config.W_STRUCT * 1 / 4 - config.W_DO               # only the channel agrees; the centred texts are opposites
    got = {p["peer"]: p["score_raw"] for p in peers["A"]}
    assert got == {"B": pytest.approx(ab, abs=1e-5)}         # a score below zero is no peer
    blend = similarity.Blend(profiles, pjs, v, sectors)
    assert blend.row("A")[blend.index["C"]] == pytest.approx(ac, abs=1e-5)
    assert len(scores) == 3                                  # the upper triangle of 3 tickers


def test_scoring_in_chunks_gives_the_same_peers_as_one_chunk():
    rng = np.random.default_rng(7)
    tickers = [f"T{i:02d}" for i in range(30)]
    profiles = {t: _prof(products=["x"]) for t in tickers}
    raw = {t: rng.random(4).astype("float32") for t in tickers}
    v = {t: a / np.linalg.norm(a) for t, a in raw.items()}
    one, s1 = similarity.blended_peer_lists(profiles, {}, v, None, top=5, chunk=1000)
    many, s2 = similarity.blended_peer_lists(profiles, {}, v, None, top=5, chunk=7)
    def order(peers):
        return {t: [p["peer"] for p in ps] for t, ps in peers.items()}
    assert order(one) == order(many)
    assert np.allclose(np.sort(s1), np.sort(s2))


TICKERS = ["GPU1", "GPU2", "BRD1"]


def test_an_unnamed_customer_is_no_shared_name():
    """#2273 item 17: two companies that withhold a customer's name do not share that customer; the type stays."""
    pj = _pj("Chips.", customers=[{"name": "Customer A", "type": "company"},
                                  {"name": "Undisclosed customer", "type": "distributor"},
                                  {"name": "Unaffiliated Computer Services", "type": "company"}])
    assert similarity.chain_sets(pj) == ({"c:company", "c:distributor"}, {"name:UNAFFILIATEDCOMPUTERSERVICES"})
