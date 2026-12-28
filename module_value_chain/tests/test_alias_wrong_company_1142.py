"""#1142: the five names of the census that resolved to the wrong listed company.

The census of 20 Nov 2026 (``notes/revenuechaser/2026-11-20_0110_value-chain-profile-edge-census.md`` in
claude-coordinator) found 28 wrong profile edges; five of them were a right answer matched to the wrong ticker,
which is this module's work and not the profile writer's:

* a word that names a kind of counterparty ("employers" -> EIG, because Employers Holdings Inc is listed);
* a name whose own words say it is another company ("Rafael Technologies" -> Rafael Holdings,
  "STEMCELL Technologies" -> International Stem Cell);
* a registrant reachable only after two of its name's words are dropped ("Orion Corporation", a Finnish
  pharmaceutical company, -> Orion Group Holdings);
* an alias followed by a word that makes it a different listed company ("Samsung SDI" -> Samsung).

The second half holds the short names that must keep resolving: dropping them would cost coverage for nothing.
"""
from __future__ import annotations

import pytest

from revenuechaser.module_value_chain import aliases

SPINE = aliases.spine_names([
    {"ticker": "ORN", "name": "Orion Group Holdings, Inc."},
    {"ticker": "RFL", "name": "Rafael Holdings, Inc."},
    {"ticker": "ISCO", "name": "International Stem Cell Corp"},
    {"ticker": "EIG", "name": "Employers Holdings, Inc."},
    {"ticker": "PFE", "name": "Pfizer Inc."},
    {"ticker": "HON", "name": "Honeywell International Inc."},
    {"ticker": "EXPE", "name": "Expedia Group, Inc."},
    {"ticker": "UPST", "name": "Upstart Holdings, Inc."},
    {"ticker": "AMKR", "name": "Amkor Technology Inc"},
    {"ticker": "MCK", "name": "McKesson Corporation"},
    {"ticker": "BTOC", "name": "Armlogi Holding Corp"},
    {"ticker": "CPA", "name": "Copa Holdings, S.A."},
    {"ticker": "KPEA", "name": "Kun Peng International Ltd."},
    {"ticker": "CAPS", "name": "Capstone Holding Corp."},
    {"ticker": "VIK", "name": "Viking Holdings Ltd"},
    {"ticker": "TWI", "name": "Titan International Inc"},
    {"ticker": "EG", "name": "Everest Group, Ltd."},
    {"ticker": "MOMO", "name": "Hello Group Inc."},
    {"ticker": "ESE", "name": "ESCO Technologies Inc."},
    {"ticker": "HCKT", "name": "The Hackett Group, Inc."},
])


@pytest.mark.parametrize("name", ["employers", "government agencies", "consumers"])
def test_a_kind_of_counterparty_is_no_company(name):
    assert aliases.resolve(name, SPINE) is None


@pytest.mark.parametrize("name", ["Rafael Technologies", "STEMCELL Technologies"])
def test_a_name_whose_own_words_differ_is_another_company(name):
    assert aliases.resolve(name, SPINE) is None


@pytest.mark.parametrize("name", ["COPASA", "Kunpeng", "STEMCELL", "Rafael", "Capstone", "Viking", "Titan", "Everest",
                                  "Hello", "ESCO", "Hackett", "Samsung shipyard"])
def test_a_bare_name_another_company_shares_has_no_ticker(name):
    """#2999: each of these stood in a filing for a company that is not the listed one."""
    assert aliases.resolve(name, SPINE) is None


@pytest.mark.parametrize("name,ticker", [("Viking Holdings Ltd", "VIK"), ("Rafael Holdings", "RFL"),
                                         ("Everest Group", "EG"), ("The Hackett Group, Inc.", "HCKT"),
                                         ("Copa Holdings, S.A.", "CPA"), ("Samsung", "SSNLF")])
def test_the_listed_company_s_own_name_still_resolves(name, ticker):
    assert (aliases.resolve(name, SPINE) or {}).get("ticker") == ticker


def test_a_registrant_two_name_words_away_is_reachable_by_its_full_name_only():
    assert aliases.resolve("Orion Corporation", SPINE) is None
    assert aliases.resolve("Orion Group Holdings", SPINE) == {"name": "Orion Group Holdings", "ticker": "ORN"}


def test_an_alias_followed_by_another_company_s_word_is_not_that_alias():
    assert aliases.resolve("Samsung SDI") is None
    assert aliases.resolve("Samsung SDI Co., Ltd.") is None
    assert (aliases.resolve("Samsung Electronics") or {}).get("ticker") == "SSNLF"      # the same company
    assert (aliases.resolve("Amazon Web Services") or {}).get("ticker") == "AMZN"
    assert (aliases.resolve("Super Micro Computer") or {}).get("ticker") == "SMCI"


@pytest.mark.parametrize("name,ticker", [("Pfizer", "PFE"), ("Pfizer Inc.", "PFE"), ("Honeywell", "HON"),
                                         ("Expedia", "EXPE"), ("Upstart", "UPST"), ("Amkor Technology", "AMKR"),
                                         ("Mc Kesson Corporation", "MCK"), ("Armlogi Holding Corp", "BTOC")])
def test_a_short_name_the_registrant_agrees_with_still_resolves(name, ticker):
    assert (aliases.resolve(name, SPINE) or {}).get("ticker") == ticker


def test_a_shared_normalised_name_with_its_own_name_word_reads_the_strict_key():
    names = aliases.spine_names([
        {"ticker": "AAA", "name": "Orionx Holdings Inc", "cik": "1", "tier": "A", "security_type": "common"},
        {"ticker": "BBB", "name": "Orionx Technologies Inc", "cik": "2", "tier": "A", "security_type": "common"}])
    assert (aliases.resolve("Orionx Technologies", names) or {}).get("ticker") == "BBB"
    assert aliases.resolve("Orionx", names) is None


def test_strict_keeps_the_name_s_own_words():
    assert aliases.strict("Rafael Technologies, Inc.") == "RAFAEL TECHNOLOGIES"
    assert aliases.normalize("Rafael Technologies, Inc.") == "RAFAEL"
