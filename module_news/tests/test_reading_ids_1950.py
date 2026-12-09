"""#1950: the hourly News reading stored 0 of 7 fields on the Dell twice more (7 Dec 18:20, 8 Dec 00:20).

Measured from ``llm_cache`` (8 Dec 2026): the 00:20 reply cited every headline by its id without the
``provider:`` prefix (``91efd62c44df2194`` for ``ibkr:91efd62c44df2194``), each quote that headline's own words, and
``parse`` dropped all five as "not in the window". The 18:20 reply used 4096 of 4096 tokens (3669 thinking) and was
cut mid-JSON. An id without its prefix now resolves to the one window id that ends with it, never to one of two.
"""
from __future__ import annotations

import json

from revenuechaser.module_news import reading

ROWS = [
    {"headline_id": "ibkr:91efd62c44df2194", "provider": "ibkr", "source": "Dow Jones",
     "headline": "Dow Jones Futures: Nasdaq Nears Bearish Signal; Tesla, Nvidia Lead Big Losers"},
    {"headline_id": "ibkr:e542adc414a8e712", "provider": "ibkr", "source": "Dow Jones",
     "headline": "* Albemarle Sees Total Restructuring Charges $2.3B-$2.6B >ALB"},
]


def _field(hid: str, quote: str, value: str = "risk_off") -> dict:
    return {"value": value, "headline_id": hid, "quote": quote}


def test_an_id_without_its_provider_prefix_is_the_window_headline_it_ends_with():
    reply = json.dumps({"tone": _field("91efd62c44df2194", "Nasdaq Nears Bearish Signal"),
                        "most_named": _field("e542adc414a8e712", "Albemarle Sees Total Restructuring", "ALB")})
    out, unsourced = reading.parse(reply, ROWS)
    assert unsourced == []
    assert {f["field"]: f["headline_id"] for f in out} == {"tone": "ibkr:91efd62c44df2194",
                                                           "most_named": "ibkr:e542adc414a8e712"}


def test_a_bare_id_two_window_headlines_end_with_names_neither():
    rows = ROWS + [{"headline_id": "x:91efd62c44df2194", "provider": "x", "source": "X",
                    "headline": "Nasdaq Nears Bearish Signal again"}]
    out, unsourced = reading.parse(json.dumps({"tone": _field("91efd62c44df2194", "Nasdaq Nears Bearish Signal")}),
                                   rows)
    assert out == []
    assert unsourced == ["tone: headline_id '91efd62c44df2194' was not in the window"]


def test_a_bare_id_still_needs_that_headline_s_own_words():
    out, unsourced = reading.parse(json.dumps({"tone": _field("91efd62c44df2194", "markets crash on war fears")}),
                                   ROWS)
    assert out == []
    assert unsourced == ["tone: the quote is not that headline's own words"]


def test_the_token_cap_leaves_room_beyond_evren_s_thinking_floor():
    from revenuechaser.core.providers import evren
    assert reading.MAX_TOKENS > evren.MIN_OUTPUT_TOKENS
