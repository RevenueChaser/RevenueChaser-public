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


def test_a_short_unresolved_name_is_the_resolved_customer_it_abbreviates():
    """#2999: PTGX showed "Takeda" 100 % and TAK 100 % as two customers, ZYME "Jazz" 37 % beside JAZZ 15.81 %."""
    def customer(name, ticker, share, source):
        return _edge(name, dst_ticker=ticker, relation="customer", share_pct=share, source=source)

    for short, full, ticker in (("Takeda", "Takeda Pharmaceutical Co Ltd", "TAK"), ("Lilly", "Eli Lilly & Co", "LLY"),
                                ("T-Mobile", "T-Mobile US Inc", "TMUS")):
        said, filed = customer(short, "", 100.0, "profile"), customer(full, ticker, 15.81, "xbrl")
        compustat = {**filed, "source": "compustat"}
        for edges in ([said, filed], [filed, said]):
            assert engine._one_per_pair(edges) == [filed], "the filing's row stays"
        for edges in ([said, compustat], [compustat, said]):
            assert engine._one_per_pair(edges) == [{**said, "dst_ticker": ticker}], "a confirmed share, before Compustat's (#3304)"
        no_share = customer(full, ticker, None, "profile")
        assert engine._one_per_pair([no_share, said]) == [{**said, "dst_ticker": ticker}], "the share and the ticker"

    merck, kgaa = customer("Merck & Co", "MRK", 20.0, "compustat"), customer("Merck KGaA", "", 30.0, "profile")
    assert engine._one_per_pair([merck, kgaa]) == [merck, kgaa]
    takeda = customer("Takeda Pharmaceutical", "TAK", 10.0, "compustat")
    other_side = _edge("Takeda", dst_ticker="", relation="supplier")
    other_filer = _edge("Takeda", dst_ticker="", relation="customer", src="AMD")
    assert engine._one_per_pair([takeda, other_side, other_filer]) == [takeda, other_side, other_filer]
    two = [customer("Bristol Myers Squibb", "BMY", 5.0, "compustat"), customer("Bristol Water", "BW", 6.0, "compustat"),
           customer("Bristol", "", 7.0, "profile")]
    assert engine._one_per_pair(two) == two, "two candidates decide nothing"


def test_a_short_unresolved_name_is_the_longer_one_that_adds_only_a_name_word_3198():
    """OPHI showed "STEMCELL" and "STEMCELL Technologies" as two customers; neither has a ticker."""
    short = _edge("STEMCELL", dst_ticker="", relation="customer", source="compustat", share_pct=11.0)
    full = _edge("STEMCELL Technologies", dst_ticker="", relation="customer")
    for edges in ([short, full], [full, short]):
        assert engine._one_per_pair(edges) == [short], "the row with the share"
        assert engine._one_per_pair([{**e, "share_pct": None, "source": "profile"} for e in edges]) == [
            {**full, "share_pct": None}], "alike: the full name"
    stay = [short, {**full, "relation": "supplier"}, {**full, "src": "AMD"}]
    assert engine._one_per_pair(stay) == stay, "another relation, another filer"
    two = [_edge(n, dst_ticker="") for n in ("Rafael", "Rafael Technologies", "Rafael Holdings")]
    assert engine._one_per_pair(two) == two, "two candidates decide nothing"
    other = [_edge(n, dst_ticker="") for n in ("Merck", "Merck KGaA")]
    assert engine._one_per_pair(other) == other, "KGaA's own word is no name word"
    for pair in (("Managed care and other insurers", "International managed care and other insurers"),
                 ("Customer A", "Customer Group A"), ("Customer A", "Customer A Group")):
        apart = [_edge(n, dst_ticker="", relation="customer") for n in pair]
        assert engine._one_per_pair(apart) == apart, pair


def test_a_customer_of_one_share_in_two_spellings_is_one_row_3359():
    """OSW's three cruise lines, CELH's Pepsi and nine others stood in two rows, OSW with 171 % of its revenue."""
    def customer(name, ticker, share, source, **kw):
        return _edge(name, **{"dst_ticker": ticker, "relation": "customer", "share_pct": share, "source": source, **kw})

    for name, full, ticker, filed in (
            ("Pepsi", "Pepsico Inc", "PEP", 43.2), ("GM", "General Motors Co", "GM", 43.2), ("Lowes", "Lowe's Cos Inc", "LOW", 43.2),
            ("Wal-Mart Stores, Inc.", "Walmart Inc", "WMT", 42.96), ("Norwegian Cruise Lines", "Norwegian Cruise Line Holdings Ltd", "NCLH", 43.2)):
        said, tag = customer(name, "", 43.2, "profile"), customer(full, ticker, filed, "xbrl")
        compustat = {**tag, "source": "compustat"}
        for order in (list, lambda edges: edges[::-1]):
            assert engine._one_per_pair(order([said, tag])) == [tag], "the filing's tag stays"
            assert engine._one_per_pair(order([said, compustat])) == [{**said, "dst_ticker": ticker}], "the confirmed share, with the ticker"

    pepsi, full = customer("Pepsi", "", 43.2, "profile"), customer("Pepsico Inc", "PEP", 43.2, "compustat")
    for other in ({**full, "share_pct": 42.5}, {**full, "share_pct": None}, {**full, "source": "profile"},
                  {**full, "relation": "supplier"}, {**full, "src": "AMD"}, customer("The Home Depot", "HD", 43.2, "xbrl")):
        assert engine._one_per_pair([pepsi, other]) == [pepsi, other], other
    label = customer("Customer A", "", 43.2, "profile")
    assert engine._one_per_pair([label, full]) == [label, full], "a label is counted, not named"
    for name, listed, ticker in (("Trader Joe's", "Lowe's Cos Inc", "LOW"), ("General Atomics", "General Dynamics Corp", "GD"),
                                 ("National Bank of Canada", "Royal Bank Of Canada", "RY"), ("Merck KGaA", "Merck & Co", "MRK"),
                                 ("Intelsat", "Intel Corp", "INTC")):
        apart = [customer(name, "", 12.0, "profile"), customer(listed, ticker, 12.0, "compustat")]
        assert engine._one_per_pair(apart) == apart, "a shared word is no proof"
    short = [customer("LG", "", 12.0, "profile"), customer("LG Display Co Ltd", "LPL", 12.0, "compustat")]
    assert len(engine._one_per_pair([{**short[0], "dst_name": "LGs"}, short[1]])) == 2, "two letters name no one"
    three = [customer("Lowes", "", 43.2, "profile"), customer("Lowe's", "", None, "profile"), customer("Lowe's Cos Inc", "LOW", 43.2, "compustat")]
    for rows in (three, three[::-1], [three[1], three[0], three[2]]):
        assert [(e["dst_ticker"], e["share_pct"]) for e in engine._one_per_pair(rows)] == [("LOW", 43.2)], "in any order"
    two = [customer("Carnival Plc", "CCL", 9.0, "compustat"), customer("Carnival Cruise Line", "", 9.0, "profile"),
           customer("Carnival Australia", "", 9.0, "profile")]
    assert engine._one_per_pair(two) == two, "two candidates decide nothing"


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
