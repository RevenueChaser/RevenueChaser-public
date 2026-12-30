"""The US federal government is one customer on the board (#1863 step 1).

Filers spell it many ways, and a government has no ticker, so it was one node per spelling or no edge at all. It is
served under one name; the share comes from the filing's tag, the profile, or Compustat's customer rows, and no two
different labels are ever added.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_value_chain import aliases, engine
from revenuechaser.module_value_chain.tests.test_value_chain_profile_edges_410 import _filing
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (fixture)


@pytest.mark.parametrize("name", [
    "U.S. Government", "US government", "U. S. Government", "U.S.Government", "The United States Government",
    "U.S. federal government", "U.S. Government and its agencies", "Agencies Of US Federal Government",
    "U.S. Federal Government (incl. Army & Navy)"])
def test_a_spelling_of_the_whole_government(name):
    assert aliases.us_government(name)


@pytest.mark.parametrize("name", [
    "", None, "Government", "Government Agencies", "U.S. Government contractors", "Other U.S. Government",
    "U.S. Government incl. prime contractors", "Federal Government incl. state and local",
    "Non-U.S. government", "UK Government", "Government Of Canada", "State of Texas", "U.S. Navy",
    "U.S. Department of Defense", "Medicare", "Federal State And Local Government Customers",
    "Federal Express Corporation"])
def test_another_party_is_not_the_government(name):
    assert not aliases.us_government(name, "10-K")


def test_a_bare_federal_government_is_the_us_one_in_a_10k_only():
    assert aliases.us_government("Federal Government Agencies", "10-K")
    assert aliases.us_government("Federal Government", "10-K/A")
    assert not any(aliases.us_government("Federal Government", form) for form in ("20-F", "40-F", "", None))


# Every company, label and number below is made up.
def _wrds(customer, share, period_end="2025-12-31", ctype="GOVDOM"):
    return {"customer": customer, "share": share, "period_end": period_end, "customer_type": ctype,
            "source": "wrds/segments"}


def _tagged(customer, share, member=None):
    return {"customer": customer, "share": share, "period_end": "2025-12-31", "member": member,
            "source": "sec/filings", "form": "10-K", "accession": "0000000001-26-000001"}


def _edges(*rows, filed="2026-02-10", form="10-K"):
    return engine.filing_edges("AAA", "", filed, list(rows), form=form)


def test_compustats_row_of_every_government_is_not_the_us_governments_3359():
    """CLNE's 23% is of "various government bodies", most of them city transit agencies; INLX's is of schools too."""
    row, company = _wrds("U.S. Government", 0.23), _wrds("Nvidia Corp", 0.1, ctype="COMPANY")
    for filer in ("CLNE", "INLX"):
        assert engine.filing_edges(filer, "", "2026-02-10", [row], form="10-K") == []
        assert [e["dst_ticker"] for e in engine.filing_edges(filer, "", "2026-02-10", [row, company], form="10-K")] == ["NVDA"]
        (tagged,) = engine.filing_edges(filer, "", "2026-02-10", [row, _tagged("U.S. Government", 0.02)], form="10-K")
        assert (tagged["source"], tagged["share_pct"]) == ("xbrl", 2.0), "the filing's own tag stands"
    assert [e["share_pct"] for e in _edges(row)] == [23.0], "another filer's"


def test_the_filings_own_tag_wins_over_compustat():
    (e,) = _edges(_wrds("U.S. Government", 0.9), _tagged("Government", 0.5, "aaa:U.S.GovernmentMember"),
                  _tagged("UK Government", 0.1, "aaa:UKGovernmentMember"))
    assert (e["src"], e["dst_name"], e["dst_ticker"], e["relation"]) == ("AAA", "US government", "", "customer")
    assert (e["share_pct"], e["source"], e["accession"]) == (50.0, "xbrl", "0000000001-26-000001")
    assert "period ending 2025-12-31" in e["snippet"]


@pytest.mark.parametrize("label, member", [("Agencies Of Government", "aaa:AgenciesOfU.S.GovernmentMember"),
                                           ("Federal Governmentandits Agencies",
                                            "aaa:U.S.FederalGovernmentanditsAgenciesMember"),
                                           ("U.S. Government", "aaa:U.S.GovernmentMember")])
def test_a_label_that_lost_the_country_its_member_keeps(label, member):
    (e,) = _edges(_tagged(label, 0.8, member), form="20-F")
    assert (e["dst_name"], e["share_pct"]) == ("US government", 80.0)


def test_a_compustat_row_without_a_type_is_never_called_the_filings_tag():
    # The typed row beside it is the positive control.
    (e,) = _edges(_wrds("U.S. Government", 0.9, ctype=None), _wrds("U.S. Government", 0.3))
    assert (e["source"], e["share_pct"]) == ("compustat", 30.0)


def test_a_foreign_filers_federal_government_is_no_edge():
    assert _edges(_wrds("Federal Government", 0.3), form="20-F") == []
    assert len(_edges(_wrds("Federal Government", 0.3))) == 1


def test_compustat_adds_the_segments_of_one_label_and_never_two_labels():
    (e,) = _edges(_wrds("U. S. Government", 0.3), _wrds("U. S. Government", 0.2), _wrds("U.S. Government", 0.4),
                  _wrds("U.S. Navy", 0.1), _wrds("Non-U.S. government", 0.2, ctype="GOVFRN"))
    assert (e["dst_name"], e["share_pct"], e["source"], e["accession"]) == ("US government", 50.0, "compustat", None)
    assert e["snippet"] == ("Compustat customer data: U. S. Government 50% of revenue (fiscal year ending "
                            "2025-12-31; customer sales over the SEC annual revenue)")


def test_a_compustat_share_that_is_old_undated_or_over_the_revenue_is_no_edge():
    # The last call is the positive control: the same row, dated within the limit, is an edge.
    assert _edges(_wrds("U.S. Government", 0.4, "2024-12-31")) == []
    assert _edges(_wrds("U.S. Government", 0.4), filed="") == []
    assert _edges(_wrds("U.S. Government", 0.6), _wrds("U.S. Government", 0.5)) == []
    assert len(_edges(_wrds("U.S. Government", 0.4))) == 1


def _profile(share):
    return {"src": "AAA", "dst_name": "U.S. Government", "dst_ticker": "", "relation": "customer",
            "snippet": "our quote", "filed": "2026-02-10", "share_pct": share, "source": "profile"}


def test_a_profile_share_wins_over_compustat_and_a_profile_without_one_does_not():
    for profile_share, winner in ((None, "compustat"), (40.0, "profile")):
        merged = engine.merge_profile(_edges(_wrds("U.S. Government", 0.6)), [_profile(profile_share)])
        assert [e["source"] for e in engine._one_per_pair(merged)] == [winner]


def test_a_failed_profile_read_does_not_hand_a_stored_share_to_compustat(rawstore_tmp_db, market_roots,  # noqa: F811
                                                                         monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("catalog error")

    stored = [{**_profile(55.0), "src": "DDD"}, {**_profile(None), "src": "EEE"}]
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", [{**e, "counterparty": aliases.counterparty(e)} for e in stored])
    _filing("DDD")
    _filing("EEE", cik="2")
    monkeypatch.setattr(read, "sec_reads", boom)
    monkeypatch.setattr(engine, "filing_edges", lambda t, *a, **k: [
        {**_profile(42.0), "src": t, "dst_name": "US government", "source": "compustat"}])
    engine.build_edges()
    # EEE's stored row may have lost its share because Compustat's did not agree with it (#2928): a failed read decides nothing.
    assert {(r["src"], r["source"], r["share_pct"]) for r in rawstore.get_all("chain_mentions")} == {
        ("DDD", "profile", 55.0), ("EEE", "profile", None)}


def test_the_board_serves_one_name_and_the_store_keeps_the_filers_words(rawstore_tmp_db):
    rows = [{**_profile(55.0), "dst_name": "United States Government"},
            {**_profile(None), "dst_name": "U.S. government"},
            {**_profile(65.0), "src": "BBB", "dst_name": "U.S. federal government"},
            {**_profile(None), "src": "BBB", "dst_name": "U.S. Navy"},
            {**_profile(45.0), "src": "DDD", "dst_name": "Federal Government"},
            {**_profile(35.0), "src": "CCC", "dst_name": "Federal Government"},
            {**_profile(25.0), "src": "CCC", "dst_name": "US Government", "dst_ticker": "ZZZ"}]
    rawstore.ensure_table("chain_mentions")
    rawstore.write_rows("chain_mentions", rows)
    _filing("DDD")                   # DDD files a 10-K; no filing says which country CCC's is
    served = {(e["src"], e["dst_name"], e["share_pct"]) for e in engine.load_payload()["edges"]}
    assert served == {("AAA", "US government", 55.0), ("BBB", "US government", 65.0), ("BBB", "U.S. Navy", None),
                      ("DDD", "US government", 45.0), ("CCC", "Federal Government", 35.0),
                      ("CCC", "US Government", 25.0)}      # a name with a ticker is a company, and keeps its own
    assert {r["dst_name"] for r in rawstore.get_all("chain_mentions")} == {r["dst_name"] for r in rows}


def test_a_share_that_cannot_be_used_does_not_hide_one_that_can():
    """#2637: too old, over the whole revenue, and nothing at all."""
    good = _wrds("U.S. Government", 0.3)
    for bad in (_wrds("United States Government", 0.6, "2023-12-31"), _wrds("United States Government", 1.2)):
        assert [e["share_pct"] for e in _edges(bad, good)] == [30.0]
    assert _edges(_wrds("U.S. Government", 0.0)) == [] == _edges(_tagged("U.S. Government", 0.0))


def test_the_rows_own_form_decides_and_a_tie_has_one_winner():
    row = _tagged("Federal Government", 0.4)
    assert len(_edges(row, form="20-F")) == 1 and _edges({**row, "form": "20-F"}, form="10-K") == []
    tie = [_wrds("U.S. Government", 0.4), _wrds("United States Government", 0.4)]
    assert _edges(*tie) == _edges(*tie[::-1])
    tie = [_tagged("U.S. Government", 0.4), {**_tagged("US Government", 0.4), "accession": "0000000001-26-000002"}]
    assert _edges(*tie) == _edges(*tie[::-1])


def test_the_store_keeps_one_row_for_two_spellings_and_relatedness_keeps_its_own_key():
    profile = {**_profile(40.0), "dst_name": "United States Government"}
    (kept,) = engine._one_per_pair(engine.merge_profile(_edges(_wrds("U.S. Government", 0.6)), [profile]))
    assert (kept["source"], kept["share_pct"]) == ("profile", 40.0)
    assert engine._counterparty(profile) == engine._counterparty(_edges(_wrds("U.S. Government", 0.6))[0])
    assert aliases.counterparty(profile) == "name:UNITEDSTATESGOVERNMENT"
