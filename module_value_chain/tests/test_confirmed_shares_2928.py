"""#2928: Value Chain shows a customer's share only when the filing's text and a second source agree on it
(``read.confirmed_customer_shares``); the share the company profile states itself is never shown. Companies are made up."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import engine
from revenuechaser.module_value_chain.tests.test_value_chain_profile_edges_410 import (_filing, _profile, answer_row,
                                                                                         serve_answers)
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (fixture)

PROFILE = {"customers": [{"name": "Apple Inc.", "share": 0.4, "quote": "Apple 40% of a segment"},
                         {"name": "Acme Widgets", "share": 0.12, "quote": "Acme 12%"}, {"name": "Bolt", "share": None}]}
END = date(2025, 12, 31)


def _share(name, share, **kw):
    return {"name": name, "share": share, "source": "text and tag", "quote": f"{name} said", "accession": "a",
            "report_date": END, **kw}


def _customers(shares, profile=PROFILE):
    return [(c["name"], c["share"], c.get("share_quote")) for c in engine._with_shares(profile, shares)["customers"]]


def test_a_customer_gets_the_confirmed_share_with_its_sentence_and_the_others_get_none():
    assert _customers([_share("Apple", 0.21), _share("Customer A", 0.15)]) == [
        ("Apple Inc.", 0.21, "Apple said"), ("Acme Widgets", None, None), ("Bolt", None, None)]
    assert _customers([]) == [(c["name"], None, None) for c in PROFILE["customers"]]


def test_a_longer_form_of_the_name_is_the_same_customer_and_a_share_goes_to_one_only():
    assert _customers([_share("Bolt and its affiliated entities", 0.3)])[2] == ("Bolt", 0.3, "Bolt and its affiliated entities said")
    both = {"customers": [{"name": "Acme Widgets Europe"}, {"name": "Acme Widgets"}]}
    assert [s for _n, s, _q in _customers([_share("Acme Widgets", 0.3)], both)] == [None, 0.3]
    assert _customers([_share("Bolt Europe", 0.1), _share("Bolt Asia", 0.3)])[2] == ("Bolt", None, None)
    amazon = {"customers": [{"name": "Amazon", "share": 0.4}]}      # two names of one ticker: the same name first
    assert _customers([_share("Amazon Web Services", 0.04), _share("Amazon", 0.18)], amazon) == [("Amazon", 0.18, "Amazon said")]


@pytest.mark.parametrize("customers, share, got", [
    ([("One Customer", .19)], ("unnamed 1", .19), [.19]),                       # two labels of one figure
    ([("Customer A", .15)], ("UNISOC", .15), [.15]),                            # a letter here, the name there
    ([("Largest Customer", .281)], ("Customer One", .28), [.28]),               # rounded
    ([("Lithium Nevada, LLC", .28)], ("Customer One", .28), [None]),            # only the profile says who the label is
    ([("Oracle", .12)], ("Microsoft", .12), [None]),                            # two names
    ([("Customer B", .10)], ("Customer A", .10), [None]),                       # two letters
    ([("United States Marshals Service", .18)], ("USMS", .18), [.18]),          # a name and its initials
    ([("Federal Bureau of Prisons", .18)], ("USMS", .18), [None]),              # another party's initials
    ([("SMS", .18)], ("United States Marshals Service", .18), [None]),          # a part of its initials
    ([("U.S. Department of Health and Human Services", .18)], ("HHS", .18), [.18]),
    ([("Customer One", .3), ("Customer Two", .52)], ("Customer 2", .52), [None, .52]),  # one number in two spellings
    ([("One Customer", .19)], ("unnamed 1", .22), [None]),                      # another figure
    ([("One Customer", .10), ("Customer B", .10)], ("unnamed 2", .10), [None, None]),    # two it could be
    ([("Costco", None)], ("unnamed 2", .10), [None])])                          # the profile gives it no figure
def test_a_share_under_another_label_goes_to_the_only_customer_of_that_figure(customers, share, got):
    profile = {"customers": [{"name": n, "share": x, "quote": "of our revenue"} for n, x in customers]}
    assert [x for _n, x, _q in _customers([_share(*share)], profile)] == got


def test_a_named_customer_takes_a_labels_share_only_with_its_name_and_figure_in_one_quote():
    def shares(quote):
        return [x for _n, x, _q in _customers([_share("unnamed 1", .21)], {"customers": [{"name": "Walmart Inc.", "share": .21, "quote": quote}]})]
    assert shares("Our customers include Walmart and Target.") == [None]
    assert shares("One customer was 21% of our revenue.") == [None]
    assert shares("Walmart and Target each were 21% or more of our revenue.") == [None]
    assert shares("Walmart was 21 % of our revenue.") == [.21]


def test_two_alike_names_of_one_sentence_are_one_customer():
    said = "The Florida DOT accounted for 10.5% of our revenues."
    profile = {"customers": [{"name": "Florida Department of Transportation", "share": .105, "quote": said}]}
    assert _customers([_share("Florida DOT", .105, quote=said)], profile)[0][1] == .105
    assert _customers([_share("Florida DOT", .105, quote="Florida DOT 10.5%")], profile)[0][1] is None
    said = "General Motors and General Dynamics each accounted for 12% of our revenue."
    profile = {"customers": [{"name": "General Motors", "share": .12, "quote": said}]}
    assert _customers([_share("General Dynamics", .12, quote=said)], profile)[0][1] is None


@pytest.mark.parametrize("name", ["U.S. government", "the federal government"])
@pytest.mark.parametrize("stated, compustat, got", [
    (.71, 71.17, {(71.17, "compustat")}), (.1269, 1.45, {(None, "profile")})])
def test_compustats_government_share_stands_only_when_the_profile_states_no_other(
        rawstore_tmp_db, market_roots, monkeypatch, name, stated, compustat, got):  # noqa: F811
    _filing()
    _profile(profile={"customers": [{"name": name, "share": stated, "quote": f"Sales to {name}"}]})
    _serve(monkeypatch, {})
    row = {"src": "AMKR", "dst_name": "US government", "dst_ticker": "", "relation": "customer", "snippet": "Compustat",
           "filed": "", "share_pct": compustat, "source": "compustat", "accession": None}
    monkeypatch.setattr(engine, "filing_edges", lambda *a, **k: [dict(row)])
    engine.build_edges()
    # A bare "federal government" is stored under its own key and is one row with the other when the board is served.
    assert {(r["share_pct"], r["source"]) for r in rawstore.get_all("chain_mentions")} - (
        set() if got == {(None, "profile")} else {(None, "profile")}) == got
    named = {"dst_name": name, "dst_ticker": "", "relation": "customer"}        # a profile that states no share
    assert engine._agreed_government([row], [named], {"customers": [{"name": name}]}, "10-K") == [row]


def test_compustats_government_share_does_not_replace_the_one_a_filer_without_a_profile_loses(
        rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    for ticker, cik in (("AMKR", "1"), ("NVTS", "2"), ("INTC", "3")):
        _filing(ticker, cik=cik)
    _profile("INTC", PROFILE, cik="3")                          # the batch is read; the two others have no profile
    _serve(monkeypatch, {})
    stored = {"dst_name": "U.S. government", "dst_ticker": "", "relation": "customer", "snippet": "s", "filed": "",
              "source": "profile", "accession": "a"}
    stored["counterparty"] = engine._counterparty(stored)
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [{**stored, "src": "AMKR", "share_pct": 12.69}, {**stored, "src": "NVTS", "share_pct": 71.0}])
    compustat = {"AMKR": 1.45, "NVTS": 71.17}
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [
        {**stored, "src": t, "source": "compustat", "share_pct": compustat[t]}] if t in compustat else [])

    def boom(ciks):
        raise RuntimeError("catalog error")

    for shares in (lambda ciks: {}, lambda ciks: {}, boom, lambda ciks: {}):    # a second run, a failed read, a good one again
        monkeypatch.setattr(read, "confirmed_customer_shares", shares)
        engine.build_edges()
        assert {r["src"]: (r["share_pct"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] in compustat} == {
            "AMKR": (None, "profile"), "NVTS": (71.17, "compustat")}


@pytest.mark.parametrize("answered", [True, False])
def test_a_company_row_without_its_old_share_stays_beside_the_governments_2995(
        rawstore_tmp_db, market_roots, monkeypatch, answered):  # noqa: F811
    """The two rules on Compustat's government row are not for a company row that lost its share to its age: with a profile
    that states the government's share, and for a filer without a profile that keeps its stored one."""
    _filing()
    _filing("INTC", cik="3")
    us = {"name": "U.S. government", "share": .1269, "quote": "Sales to the U.S. government"}
    _profile("INTC", PROFILE, cik="3")
    if answered:
        _profile(profile={"customers": [us]})
    _serve(monkeypatch, {})
    old = {"src": "AMKR", "dst_name": "Gilead Sciences", "dst_ticker": "GILD", "relation": "customer", "snippet": "fiscal 2021",
           "filed": "", "share_pct": None, "source": "compustat", "accession": None}
    government = {**old, "dst_name": "US government", "dst_ticker": "", "share_pct": 1.45}
    kept = {**government, "source": "profile", "share_pct": 12.69}
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [{**kept, "counterparty": engine._counterparty(kept)}])
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [dict(old), dict(government)] if t == "AMKR" else [])
    engine.build_edges()
    assert {(r["dst_ticker"], r["share_pct"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] == "AMKR"} == {
        ("GILD", None, "compustat"), ("", None, "profile")}


def test_a_company_row_without_its_old_share_leaves_a_kept_profile_row_its_share_2995(
        rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    """The profile read fails: the stored row keeps its confirmed share, and Compustat's aged row on the same customer, which
    states none any more, does not take its place."""
    _filing()
    kept = {"src": "AMKR", "dst_name": "Apple Inc.", "dst_ticker": "AAPL", "relation": "customer", "snippet": "Apple was 21%",
            "filed": "", "share_pct": 21.0, "source": "profile", "accession": "a"}
    aged = {**kept, "dst_name": "Apple", "snippet": "fiscal 2021", "share_pct": None, "source": "compustat", "accession": None}
    other = {**aged, "dst_name": "Gilead Sciences", "dst_ticker": "GILD"}
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [{**kept, "counterparty": engine._counterparty(kept)}])
    monkeypatch.setattr(engine, "filing_edges", lambda *a, **k: [dict(aged), dict(other)])
    engine.build_edges()
    assert {(r["dst_ticker"], r["share_pct"], r["source"]) for r in rawstore.get_all("chain_mentions")} == {
        ("AAPL", 21.0, "profile"), ("GILD", None, "compustat")}


def test_a_kept_confirmed_share_stays_before_compustats_until_a_good_read_does_not_confirm_it_3304(
        rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    _filing()
    _filing("INTC", cik="3")
    apple = {"src": "AMKR", "dst_name": "Apple Inc.", "dst_ticker": "AAPL", "relation": "customer", "snippet": "s", "filed": "",
             "share_pct": 21.0, "source": "profile", "accession": "a"}
    gilead = {**apple, "dst_name": "Gilead Sciences", "dst_ticker": "GILD", "share_pct": None}
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [{**e, "counterparty": engine._counterparty(e)} for e in (apple, gilead)])
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [
        {**e, "source": "compustat", "share_pct": 9.92} for e in (apple, gilead)] if t == "AMKR" else [])

    def after_a_build():
        engine.build_edges()
        return {r["dst_ticker"]: (r["share_pct"], r["source"]) for r in rawstore.get_all("chain_mentions") if r["src"] == "AMKR"}

    assert after_a_build() == {"AAPL": (21.0, "profile"), "GILD": (9.92, "compustat")}, "the profile read failed"
    _profile("INTC", PROFILE, cik="3")                          # the batch is read; AMKR has no profile
    _serve(monkeypatch, {})
    assert after_a_build() == {"AAPL": (9.92, "compustat"), "GILD": (9.92, "compustat")}


def test_a_figure_read_off_a_sentence_about_receivables_names_no_customer():
    def shares(quote):
        return [x for _n, x, _q in _customers([_share("unnamed 1", .12)], {"customers": [{"name": "Bolt", "share": .12, "quote": quote}]})]
    assert shares("Bolt was 12% of accounts receivable.") == [None]
    assert shares("Bolt was 12% of sales and 30% of accounts receivable.") == [.12]


def test_two_confirmed_shares_of_one_figure_are_not_told_apart_by_it():
    profile = {"customers": [{"name": "One Customer", "share": .1, "quote": "of our revenue"}]}
    assert [x for _n, x, _q in _customers([_share("Customer A", .1), _share("Customer B", .1)], profile)] == [None]


def _stored(src="AMKR"):
    return {r["dst_name"]: (r["share_pct"], r["snippet"], r["accession"]) for r in rawstore.get_all("chain_mentions")
            if r["src"] == src}


def _serve(monkeypatch, shares):
    monkeypatch.setattr(read, "confirmed_customer_shares", lambda ciks: shares)


def test_the_board_stores_the_confirmed_share_and_no_other(rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    _filing()
    _profile(profile=PROFILE)
    _serve(monkeypatch, {"1": [_share("Apple", 0.21)]})
    engine.build_edges()
    assert _stored() == {"Apple Inc.": (21.0, "Apple said", "a"), "Acme Widgets": (None, "Acme 12%", "a"), "Bolt": (None, "", "a")}
    _serve(monkeypatch, {})                                     # the question has no answer for this company
    engine.build_edges()
    assert {n: s for n, (s, _q, _a) in _stored().items()} == {"Apple Inc.": None, "Acme Widgets": None, "Bolt": None}


def test_the_filings_own_tag_still_wins_its_pair_and_the_profiles_own_share_is_gone(rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    _filing()
    _profile(profile=PROFILE)
    _serve(monkeypatch, {"1": [_share("Apple", 0.21)]})
    xbrl = {"src": "AMKR", "dst_name": "Apple", "dst_ticker": "AAPL", "relation": "customer", "snippet": "tag", "filed": "",
            "share_pct": 22.0, "source": "xbrl", "accession": "a"}
    monkeypatch.setattr(engine, "filing_edges", lambda *a, **k: [dict(xbrl)])
    engine.build_edges()
    assert _stored()["Apple"] == (22.0, "tag", "a")
    assert {n: s for n, (s, _q, _a) in _stored().items()} == {"Apple": 22.0, "Acme Widgets": None, "Bolt": None}


@pytest.mark.parametrize("filing, kept", [
    ({"period_end": "2025-12-31"}, True), ({"period_end": "2026-01-31"}, True), ({"period_end": "2026-02-01"}, False),
    ({"period_end": "2026-12-31"}, False), ({"period_end": "", "accession": "a"}, True), ({"accession": "b"}, False),
    ({"period_end": "2025-1", "accession": "b"}, False)])
def test_a_share_of_an_older_report_than_the_boards_is_left_out(monkeypatch, filing, kept):
    _serve(monkeypatch, {"1": [_share("Apple", 0.21)]})
    assert bool(engine._confirmed_shares([{"ticker": "AMKR", "cik": "1", **filing}])["AMKR"]) is kept


def test_the_confirmed_sentence_costs_no_link():
    # The profile's own quote is judged; the sentence beside it here speaks of a credit facility too.
    said = _share("Apple", 0.21, quote="We drew on our revolving credit facility and Apple was 21% of net sales.")
    (e, *_rest) = engine.profile_edges("AMKR", engine._with_shares(PROFILE, [said]))
    assert (e["dst_ticker"], e["share_pct"], e["snippet"]) == ("AAPL", 21.0, said["quote"])


def test_a_kept_link_of_a_filer_without_an_answer_loses_its_share_and_a_failed_read_changes_nothing(
        rawstore_tmp_db, market_roots, monkeypatch):  # noqa: F811
    for ticker, cik in (("AMKR", "1"), ("NVTS", "2")):
        _filing(ticker, cik=cik)
        _profile(ticker, PROFILE, cik=cik)
    old = {"src": "NVTS", "dst_name": "Acme", "dst_ticker": "", "relation": "customer", "snippet": "s", "filed": "",
           "share_pct": 40.0, "source": "profile", "counterparty": "acme"}
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [old, {**old, "src": "GONE"}])
    shares = {"1": [_share("Apple", 0.21)], "2": [_share("Apple", 0.31)]}

    def boom(ciks):
        raise RuntimeError("catalog error")

    xbrl = {"src": "NVTS", "dst_name": "Intel", "dst_ticker": "INTC", "relation": "customer", "snippet": "s", "filed": "",
            "share_pct": 11.0, "source": "xbrl", "accession": "a"}
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [dict(xbrl)] if t == "NVTS" else [])
    monkeypatch.setattr(read, "confirmed_customer_shares", boom)
    engine.build_edges()
    assert _stored("NVTS")["Acme"][0] == 40.0                   # nothing was read: nothing is known to be wrong
    _serve(monkeypatch, shares)
    engine.build_edges()
    assert _stored()["Apple Inc."][0] == 21.0
    assert "Acme" not in _stored("NVTS") and _stored("GONE")["Acme"][0] == 40.0     # a filer the run did not scan
    monkeypatch.setattr(read, "confirmed_customer_shares", boom)
    engine.build_edges()
    assert (_stored()["Apple Inc."][0], _stored("NVTS")["Apple Inc."][0]) == (21.0, 31.0)
    _serve(monkeypatch, shares)
    serve_answers([answer_row("1", None), answer_row("2", PROFILE)], replace=True)
    engine.build_edges()                                        # AMKR's profile is gone: the link stays, its share goes
    assert (_stored()["Apple Inc."][0], _stored("NVTS")["Apple Inc."][0]) == (None, 31.0)
