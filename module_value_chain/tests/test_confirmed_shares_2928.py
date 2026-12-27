"""#2928: Value Chain shows a customer's share only when the filing's text and a second source agree on it
(``read.confirmed_customer_shares``); the share the company profile states itself is never shown. Companies are made up."""
from __future__ import annotations

from datetime import date

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import engine
from revenuechaser.module_value_chain.tests.test_value_chain_profile_edges_410 import _filing, _profile
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (fixture)

PROFILE = {"customers": [{"name": "Apple Inc.", "share": 0.4, "quote": "Apple 40% of a segment"},
                         {"name": "Acme Widgets", "share": 0.12, "quote": "Acme 12%"}, {"name": "Bolt", "share": None}]}
END = date(2025, 12, 31)


def _share(name, share, **kw):
    return {"name": name, "share": share, "source": "text and tag", "quote": f"{name} said", "accession": "c",
            "report_date": END, **kw}


def _customers(shares, profile=PROFILE):
    return [(c["name"], c["share"], c.get("quote")) for c in engine._with_shares(profile, shares)["customers"]]


def test_a_customer_gets_the_confirmed_share_with_its_sentence_and_the_others_get_none():
    assert _customers([_share("Apple", 0.21), _share("Customer A", 0.15)]) == [
        ("Apple Inc.", 0.21, "Apple said"), ("Acme Widgets", None, "Acme 12%"), ("Bolt", None, None)]
    assert _customers([]) == [(c["name"], None, c.get("quote")) for c in PROFILE["customers"]]


def test_a_longer_form_of_the_name_is_the_same_customer_and_a_share_goes_to_one_only():
    assert _customers([_share("Bolt and its affiliated entities", 0.3)])[2] == ("Bolt", 0.3, "Bolt and its affiliated entities said")
    both = {"customers": [{"name": "Acme Widgets Europe"}, {"name": "Acme Widgets"}]}
    assert [s for _n, s, _q in _customers([_share("Acme Widgets", 0.3)], both)] == [None, 0.3]


def test_the_board_stores_the_confirmed_share_and_drops_an_older_years(rawstore_tmp_db, market_roots,  # noqa: F811
                                                                       monkeypatch):
    _filing()
    _profile(profile=PROFILE)
    monkeypatch.setattr(read, "confirmed_customer_shares", lambda ciks: {"1": [_share("Apple", 0.21)]})
    engine.build_edges()
    stored = {r["dst_name"]: (r["share_pct"], r["snippet"], r["accession"]) for r in rawstore.get_all("chain_mentions")}
    assert stored["Apple Inc."] == (21.0, "Apple said", "c")
    assert stored["Acme Widgets"] == (None, "Acme 12%", "a")
    row = {"ticker": "AMKR", "cik": "1", "period_end": "2026-12-31"}
    assert engine._confirmed_shares([row]) == {"AMKR": []}
    assert len(engine._confirmed_shares([{**row, "period_end": "2025-12-28"}])["AMKR"]) == 1


def test_a_failed_read_of_the_shares_keeps_the_stored_links(rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    _filing()
    _profile(profile=PROFILE)
    shares = {"1": [_share("Apple", 0.21)]}
    monkeypatch.setattr(read, "confirmed_customer_shares", lambda ciks: shares)
    engine.build_edges()

    def boom(ciks):
        raise RuntimeError("catalog error")

    monkeypatch.setattr(read, "confirmed_customer_shares", boom)
    engine.build_edges()
    assert {r["dst_name"]: r["share_pct"] for r in rawstore.get_all("chain_mentions")}["Apple Inc."] == 21.0
