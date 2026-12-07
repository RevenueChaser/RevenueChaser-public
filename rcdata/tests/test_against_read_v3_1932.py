"""#1932, prompt ``earnings.against-3``: the -2 audit (7 Dec 2026, seed 1915, 273 items) kept the numbers right but
22 % of items were a wrong kind or not against the quarter. The checks that can be mechanical are: a point carries
only numbers its quote writes, the source role fits the kind, and a reaffirmed outlook is not a cut."""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "Gross margin was 31% in Q2, compared with 34% a year ago. We reaffirm our 2026 guidance."},
    {"quarter": "2026Q2", "speaker": "Bob Analyst", "title": "Analyst",
     "content": "Margins look stretched against peers."},
]
MSG = cr.build_user("ACME", "2026Q2", TURNS, None)


def _read(items):
    return ar.check(ar.parse(json.dumps({"against": items})), MSG)


def _why(item):
    out = _read([item])
    return out["dropped"][0]["why"] if out["dropped"] else ""


def test_a_point_with_a_number_its_quote_does_not_write_is_dropped():
    item = {"kind": "miss", "source": "T0", "quote": "Gross margin was 31% in Q2, compared with 34% a year ago"}
    assert _why({**item, "point": "Margin down from 36% guide"}) == "a number in the point is not in the quote"
    assert _why({**item, "point": "Q2 2026 gross margin 31% vs 34%"}) == ""


def test_an_analyst_turn_is_only_a_pushback_and_a_pushback_only_an_analyst_turn():
    assert _why({"kind": "risk", "point": "Margins stretched", "source": "T1",
                 "quote": "Margins look stretched against peers"}) == "an analyst's turn is a pushback"
    assert _why({"kind": "pushback", "point": "Margin", "source": "T0",
                 "quote": "Gross margin was 31% in Q2"}) == "a pushback is an analyst's turn"
    assert _why({"kind": "pushback", "point": "Margins stretched", "source": "T1",
                 "quote": "Margins look stretched against peers"}) == ""


def test_a_reaffirmed_outlook_is_not_a_guide_cut():
    assert _why({"kind": "guide_cut", "point": "Guide", "source": "T0",
                 "quote": "We reaffirm our 2026 guidance"}) == "a reaffirmed outlook is not a cut"


def test_the_prompt_says_a_compared_decline_is_a_miss_and_a_plan_is_not_against():
    s = ar.SYSTEM.lower()
    assert ar.PROMPT_VERSION == "earnings.against-3"
    assert "never risk" in s and "reaffirm" in s and "seasonal" in s and "only from its quote" in s
