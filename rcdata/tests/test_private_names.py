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


@pytest.mark.parametrize("name", [None, "", "N/A", "NA", "Inc.", "Series A Preferred"])
def test_no_name_has_no_key(name):
    assert company_key(name) == ""
