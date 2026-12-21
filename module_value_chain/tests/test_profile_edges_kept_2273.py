"""#2273 item 5: a failed or missing SEC read must not retire the stored Value Chain profile edges.

``_service_profiles`` reads a failed read as "no profiles", which is right for the edges this run builds, but the
sync then retired every stored ``source = 'profile'`` row of the filers it scanned: one broken ``sec_reads`` table
could drop up to 45,441 edges over 4,147 sources in one night (MR01 verification, 16 Dec 2026). "No answer" is not
"the profile names nobody", so those rows stay until a profile is read again.
"""
from __future__ import annotations

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import engine
from revenuechaser.module_value_chain.tests.test_value_chain_profile_edges_410 import (_filing, _profile,
                                                                                         serve_answers)
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (fixture)


def _stored_profile_rows() -> set[tuple]:
    return {(r["src"], r["dst_name"], r["relation"]) for r in rawstore.get_all("chain_mentions")
            if r.get("source") == "profile"}


def test_a_read_that_fails_keeps_the_stored_profile_edges(rawstore_tmp_db, market_roots,
                                                          monkeypatch):  # noqa: F811
    _filing()
    _profile()
    engine.build_edges()
    before = _stored_profile_rows()
    assert ("AMKR", "Apple Inc.", "customer") in before

    def boom(*a, **k):
        raise RuntimeError("catalog error")

    monkeypatch.setattr(read, "sec_reads", boom)
    info: dict = {}
    served = engine.build_edges(info)
    assert _stored_profile_rows() == before
    assert info["no_profile"] == 1
    # The board serves them too, not only the store.
    assert ("AMKR", "Apple Inc.", "customer") in {(e["src"], e["dst_name"], e["relation"]) for e in served}


def test_a_missing_answer_keeps_the_stored_profile_edges(rawstore_tmp_db, market_roots):  # noqa: F811
    _filing()
    _profile()
    engine.build_edges()
    before = _stored_profile_rows()
    serve_answers([], replace=True)                     # the service holds no answer for the CIK any more
    engine.build_edges()
    assert _stored_profile_rows() == before


def test_a_new_profile_still_retires_a_name_it_no_longer_states(rawstore_tmp_db, market_roots):  # noqa: F811
    """The guard is for "no answer" only: a profile that was read and no longer names a company retires it."""
    _filing()
    _profile()
    engine.build_edges()
    _profile(profile={"customers": [{"name": "Apple Inc.", "share": None, "quote": "Apple is our largest"}]})
    engine.build_edges()
    assert {(dst, rel) for src, dst, rel in _stored_profile_rows() if src == "AMKR"} == {("Apple Inc.", "customer")}
