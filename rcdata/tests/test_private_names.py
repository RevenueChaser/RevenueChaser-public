"""``rcdata.private_names`` (#1674): one company key for the many ways a fund and a filer write a private name."""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.private_names import company_key


@pytest.mark.parametrize("name, key", [
    ("ANTHROPIC PBC", "anthropic"),
    ("Anthropic PBC SER F-1 CVT PFD PP", "anthropic"),
    ("Anthropic", "anthropic"),
    ("OPENAI GROUP PBC CLASS A COMMON PP", "openai"),
    ("OpenAI", "openai"),
    ("WAYMO LLC SER A-2 CVT PFD UNITS PP", "waymo"),
    ("STRIPE LLC", "stripe"),
    ("Stripe, Inc.", "stripe"),
    ("DOUYIN CO LTD", "bytedance"),
    ("ByteDance Ltd.", "bytedance"),
    ("SPACE EXPLORATION TECHNOLOGIES CORP", "spacex"),
    ("SpaceX", "spacex"),
    ("HOCKEY PARENT DBA HUB INTL A UNITS PP", "hockey parent"),
    ("Databricks, Inc.", "databricks"),
    ("Commonwealth Fusion Systems", "commonwealth fusion systems"),   # a tail word inside a word stays
])
def test_a_name_is_keyed_without_its_legal_form_and_its_share_class_text(name, key):
    assert company_key(name) == key


@pytest.mark.parametrize("name, key", [
    ("CRUSOE ENERGY SYSTEMS LLC", "crusoe"),
    ("Crusoe, Inc. - 2", "crusoe"),
    ("Stripe Global Holdings Inc. (Class B Common Stock)", "stripe"),
    ("PLAID INC/CA", "plaid"),
    ("Canva Australia Holdings Pty. Ltd.", "canva"),
    ("OPENAI GROUP PCB CLASS A COMMON PP", "openai"),
    ("OpenAI Private Placement", "openai"),
    ("Open AI Group PBC", "openai"),
    ("ANDURIL SERIES H PREF EQ", "anduril industries"),
    ("Anduril Industries, Inc. - 2", "anduril industries"),
    ("Anduril Industries, Inc. - 6", "anduril industries"),
    ("DATABRICKS INC PRIVATE PLACEMENT SER H", "databricks"),
    ("Databricks, Inc. - 2", "databricks"),
    ("Databricks, Inc. - 3", "databricks"),
    ("EPIC GAMES, INC. PRIVATE COMMON STOCK   /", "epic games"),
])
def test_a_proven_second_spelling_is_keyed_as_its_company(name, key):
    """#3023: the names as the funds wrote them in 2026q3."""
    assert company_key(name) == key


@pytest.mark.parametrize("one, other", [
    ("VAST DATA LTD", "Vast, Inc. - Series A Preferred Stock"),         # AI storage; space stations
    ("OpenAI Group PBC", "OpenAI Foundation"),
    ("OpenAI Group PBC", "OPENAI GLOBAL, LLC"),
    ("Anduril Industries, Inc.", "Anduril Engineering LLC, Series H"),
    ("CRUSOE INC", "MC VALOR SUMMIT 2 0 L P INVESTED IN CRUSOE"),       # a vehicle, not the company's own share
])
def test_two_names_that_share_a_word_stay_apart_without_proof(one, other):
    assert company_key(one) != company_key(other)


@pytest.mark.parametrize("name", [None, "", "N/A", "NA", "Inc.", "Series A Preferred"])
def test_no_name_has_no_key(name):
    assert company_key(name) == ""
