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
    (_edge("TSMC", share_pct=5.0), _edge("Taiwan Semiconductor", share_pct=12.0)),   # 3: the bigger share
    (_edge("TSMC"), _edge("Taiwan Semiconductor", share_pct=1.0)),                   # 3: a share over none
    (_edge("TSMC", snippet=""), _edge("Taiwan Semiconductor")),                      # 4: a quote over none
])
def test_one_row_per_pair_and_the_winner_is_kept_whole(loser, winner):
    for edges in ([loser, winner], [winner, loser]):
        assert engine._one_per_pair(edges) == [winner]


def test_a_resolved_name_wins_over_an_unresolved_one_with_the_same_key():
    resolved = _edge("Acme Widgets Inc.", dst_ticker="")
    resolved = {**resolved, "dst_ticker": aliases.counterparty(resolved)}       # a ticker equal to the name's key
    unresolved = _edge("Acme Widgets", dst_ticker="", share_pct=9.0)
    assert engine._one_per_pair([unresolved, resolved]) == [resolved]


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
