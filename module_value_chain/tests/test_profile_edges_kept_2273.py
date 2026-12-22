"""#2273 item 5: a failed or missing SEC read must not retire the stored Value Chain profile edges.

``_service_profiles`` reads a failed read as "no profiles", which is right for the edges this run builds, but the
sync then retired every stored ``source = 'profile'`` row of the filers it scanned: one broken ``sec_reads`` table
could drop up to 45,441 edges over 4,147 sources in one night (MR01 verification, 16 Dec 2026). "No answer" is not
"the profile names nobody", so those rows stay until a profile is read again.

A run that builds no edge at all keeps the whole store already (#284), so each sync here also builds an edge for a
second filer: that is the run whose sync used to retire the first filer's profile rows.
"""
from __future__ import annotations

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import engine
from revenuechaser.module_value_chain.tests.test_value_chain_profile_edges_410 import (PROFILE, _filing, _profile,
                                                                                         answer_row, serve_answers)
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (fixture)


def _stored_profile_rows(src: str = "AMKR") -> set[tuple]:
    return {(r["dst_name"], r["relation"]) for r in rawstore.get_all("chain_mentions")
            if r.get("source") == "profile" and r["src"] == src}


def _two_filers() -> set[tuple]:
    """AMKR and NVTS each with a profile, synced once; AMKR's stored profile rows."""
    _filing()
    _filing("NVTS", cik="2")
    _profile()
    _profile("NVTS", cik="2")
    engine.build_edges()
    before = _stored_profile_rows()
    assert ("Apple Inc.", "customer") in before and _stored_profile_rows("NVTS")
    return before


def test_a_missing_answer_keeps_the_stored_profile_edges(rawstore_tmp_db, market_roots):  # noqa: F811
    before = _two_filers()
    # AMKR's answer is there but holds no profile (a no_text or failed read): the serving file never shrinks.
    serve_answers([answer_row("1", None), answer_row("2", PROFILE)], replace=True)
    info: dict = {}
    served = engine.build_edges(info)
    assert _stored_profile_rows() == before
    assert info["no_profile"] == 1
    # The board serves them too, not only the store.
    assert ("Apple Inc.", "customer") in {(e["dst_name"], e["relation"]) for e in served if e["src"] == "AMKR"}
    # The guard is for "no answer" only: a profile read again that no longer names a company retires it.
    smaller = {"customers": [{"name": "Apple Inc.", "share": None, "quote": "Apple is our largest"}]}
    serve_answers([answer_row("1", smaller), answer_row("2", PROFILE)], replace=True)
    engine.build_edges()
    assert _stored_profile_rows() == {("Apple Inc.", "customer")}


def test_a_read_that_fails_keeps_the_stored_profile_edges(rawstore_tmp_db, market_roots,
                                                          monkeypatch):  # noqa: F811
    before = _two_filers()

    def boom(*a, **k):
        raise RuntimeError("catalog error")

    monkeypatch.setattr(read, "sec_reads", boom)
    # NVTS still states an edge of its own (its XBRL line), so the sync runs and writes.
    xbrl = {"src": "NVTS", "dst_name": "Intel", "dst_ticker": "INTC", "relation": "customer", "snippet": "s",
            "filed": "2026-02-01", "share_pct": 11.0, "source": "xbrl", "accession": "a"}
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [dict(xbrl)] if t == "NVTS" else [])
    engine.build_edges()
    assert _stored_profile_rows() == before
    assert _stored_profile_rows("NVTS")                            # NVTS too: no profile was read for it either


def _edge(dst_name, dst_ticker, source, src="NVDA"):
    return {"src": src, "dst_name": dst_name, "dst_ticker": dst_ticker, "relation": "supplier", "snippet": "s",
            "filed": "2026-02-01", "source": source}


def test_the_sync_keeps_keyed_and_unkeyed_profile_rows_of_a_no_profile_filer(rawstore_tmp_db):
    """``_sync_mentions`` itself: a ``no_profile`` filer's profile rows stay, keyed or stored before #2371 (no
    counterparty); its other rows and every row of a filer with a profile sync as before."""
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [_edge("TSMC", "TSM", "profile"), _edge("Old Regex Co", "", "regex"),
                                           _edge("TSMC", "TSM", "profile", src="AMD")])   # no counterparty
    engine._sync_mentions([_edge("Intel", "INTC", "profile"), _edge("Intel", "INTC", "profile", src="AMD")],
                          {"NVDA", "AMD"})
    engine._sync_mentions([_edge("Micron", "MU", "xbrl"), _edge("Micron", "MU", "xbrl", src="AMD")],
                          {"NVDA", "AMD"}, {"NVDA"})
    nvda = {(r["dst_name"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] == "NVDA"}
    amd = {(r["dst_name"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] == "AMD"}
    assert nvda == {("Intel", "profile"), ("Micron", "xbrl")}       # the keyed profile row stays
    assert amd == {("Micron", "xbrl")}                              # AMD had a profile: its rows sync

    rawstore.write_rows("chain_mentions", [_edge("Legacy Part Co", "", "profile", src="TXN"),
                                           _edge("Legacy Regex Co", "", "regex", src="TXN")])  # no counterparty
    engine._sync_mentions([_edge("Micron", "MU", "xbrl", src="TXN")], {"TXN"}, {"TXN"})
    txn = {(r["dst_name"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] == "TXN"}
    assert txn == {("Legacy Part Co", "profile"), ("Micron", "xbrl")}


def test_a_shell_filers_stored_profile_edges_retire(rawstore_tmp_db, market_roots):  # noqa: F811
    """#2250 SC063-P8i-I1-p2: a shell's answer was read and names nobody, which is not "no answer"."""
    _two_filers()
    serve_answers([answer_row("1", {**PROFILE, "stage": "shell"}), answer_row("2", PROFILE)], replace=True)
    info: dict = {}
    served = engine.build_edges(info)
    assert _stored_profile_rows() == set() and _stored_profile_rows("NVTS")
    assert info["no_profile"] == 0 and not [e for e in served if e["src"] == "AMKR"]
