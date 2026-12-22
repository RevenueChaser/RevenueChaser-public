"""``chain_mentions`` is keyed by counterparty (#2371).

Two spellings of one company in one relation ("TSMC", "Taiwan Semiconductor Manufacturing") are one row: the store,
the precision gate and the graph count the same pairs. A row stored before the key has no counterparty yet; a sync
replaces a covered filer's such rows, a filer it did not cover keeps them and the board dedupes them when it serves.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import aliases, config, engine


def _edge(dst_name, dst_ticker="TSM", src="NVDA", relation="supplier", **kw):
    return {"src": src, "dst_name": dst_name, "dst_ticker": dst_ticker, "relation": relation,
            "snippet": "s", "filed": "2026-02-01", "source": "profile", **kw}


@pytest.mark.parametrize("loser, winner", [
    (_edge("TSMC"), _edge("Taiwan Semiconductor", source="xbrl")),                   # 1: the tagged line
    (_edge("TSMC", relation="customer", share_pct=5.0),
     _edge("Taiwan Semiconductor", relation="customer", share_pct=12.0)),            # 2: the bigger share
    (_edge("TSMC", relation="customer"),
     _edge("Taiwan Semiconductor", relation="customer", share_pct=1.0)),             # 2: a share over none
    (_edge("TSMC", snippet=""), _edge("Taiwan Semiconductor")),                      # 3: a quote over none
])
def test_one_row_per_pair_and_the_winner_is_kept_whole(loser, winner):
    for edges in ([loser, winner], [winner, loser]):
        assert engine._one_per_pair(edges) == [winner]


def test_a_resolved_and_an_unresolved_name_never_share_a_pair():
    """An unresolved "Net Group" is not Cloudflare (NET), and "Rafael Technologies" is not "Rafael Holdings"."""
    cloudflare, net = _edge("Cloudflare", dst_ticker="NET"), _edge("Net Group", dst_ticker="")
    assert engine._one_per_pair([cloudflare, net]) == [cloudflare, net]
    rafael = [_edge("Rafael Technologies", dst_ticker=""), _edge("Rafael Holdings", dst_ticker="")]
    assert engine._one_per_pair(rafael) == rafael
    spellings = [_edge("Acme Widgets", dst_ticker=""), _edge("Acme Widgets Inc.", dst_ticker="")]
    assert engine._one_per_pair(spellings) == spellings[:1]


def test_a_supplier_share_stored_before_b13_does_not_win_a_pair():
    stale, clean = _edge("TSMC", share_pct=30.0), _edge("Taiwan Semiconductor", source="profile")
    assert engine._one_per_pair([clean, stale]) == [clean]


def test_ties_keep_the_first_and_other_pairs_stay():
    a, b, c = _edge("TSMC"), _edge("Taiwan Semiconductor"), _edge("Intel", dst_ticker="INTC")
    assert engine._one_per_pair([a, b, c]) == [a, c]
    assert engine._one_per_pair([_edge("TSMC", relation="customer"), a]) == [_edge("TSMC", relation="customer"), a]


def _old(*edges):
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", list(edges))       # as stored before #2371: no counterparty


def _rows(src=None):
    return [r for r in rawstore.get_all("chain_mentions") if src is None or r["src"] == src]


def test_a_sync_replaces_a_covered_filers_old_rows_and_keeps_the_others(rawstore_tmp_db):
    _old(_edge("TSMC"), _edge("Taiwan Semiconductor Manufacturing"), _edge("TSMC", src="AMD"))
    retired = engine._sync_mentions([_edge("Taiwan Semiconductor")], {"NVDA"})
    (row,) = _rows("NVDA")
    assert (row["dst_name"], row["counterparty"]) == ("Taiwan Semiconductor", aliases.issuer("TSM"))
    (amd,) = _rows("AMD")
    assert amd["counterparty"] is None
    assert retired == 2


def test_a_second_sync_changes_nothing(rawstore_tmp_db):
    _old(_edge("TSMC"))
    edges = [_edge("Taiwan Semiconductor"), _edge("Intel", dst_ticker="INTC")]
    engine._sync_mentions(edges, {"NVDA"})
    before = sorted((r["src"], r["counterparty"], r["relation"], r["dst_name"]) for r in _rows())
    assert engine._sync_mentions(edges, {"NVDA"}) == 0
    after = sorted((r["src"], r["counterparty"], r["relation"], r["dst_name"]) for r in _rows())
    assert after == before and len(after) == len({k[:3] for k in after})


def test_the_board_serves_one_edge_for_two_old_spellings(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(config, "SERVE_PROFILE_EDGES", True)
    _old(_edge("TSMC"), _edge("Taiwan Semiconductor Manufacturing"))
    payload = engine._board_payload([], _rows(), "x", None)
    assert [e["dst_ticker"] for e in payload["edges"]] == ["TSM"]
    assert len(_rows()) == 2                                  # serving writes nothing


def test_a_sync_never_retires_a_keyed_row_of_a_filer_it_did_not_cover(rawstore_tmp_db):
    engine._sync_mentions([_edge("TSMC", src="AMD")], {"AMD"})
    assert engine._sync_mentions([_edge("Intel", dst_ticker="INTC")], {"NVDA"}) == 0
    (amd,) = _rows("AMD")
    assert amd["counterparty"] == aliases.issuer("TSM")
    engine._sync_mentions([], {"AMD"})                        # covered with nothing produced: its key retires
    assert _rows("AMD") == []


def test_a_sync_stores_one_row_for_two_spellings_in_its_batch(rawstore_tmp_db):
    engine._sync_mentions([_edge("TSMC"), _edge("Taiwan Semiconductor", source="xbrl")], {"NVDA"})
    assert [r["dst_name"] for r in _rows()] == ["Taiwan Semiconductor"]


def test_a_sync_over_more_than_one_chunk_of_filers(rawstore_tmp_db):
    srcs = [f"T{i:04d}" for i in range(1201)]
    _old(*[_edge("TSMC", src=s) for s in srcs])
    engine._sync_mentions([_edge("TSMC", src=s) for s in srcs[:700]], set(srcs))
    rows = _rows()
    assert len(rows) == 700 and all(r["counterparty"] for r in rows)


def test_a_sync_leaves_the_stored_competitor_rows(rawstore_tmp_db):
    """#2370: no run writes a competitor any more; the rows stored before stay, keyed or not, until avo's "sil"."""
    rival = {**_edge("Intel", dst_ticker="INTC"), "relation": "competitor"}
    _old({**rival, "dst_name": "Old Rival", "dst_ticker": ""}, _edge("Old Part Co", dst_ticker=""))
    rawstore.write_rows("chain_mentions", [{**rival, "counterparty": "INTC"}])
    assert engine._sync_mentions([_edge("TSMC")], {"NVDA"}) == 1             # only the old supplier retires
    assert {(r["dst_name"], r["relation"]) for r in _rows("NVDA")} == {
        ("Old Rival", "competitor"), ("Intel", "competitor"), ("TSMC", "supplier")}
