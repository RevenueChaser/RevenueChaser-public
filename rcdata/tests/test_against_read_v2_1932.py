"""#1932, prompt ``earnings.against-2``: the first audit (7 Dec 2026, seed 1915, 355 items) failed on ranges kept as
one point (11) and on labels (16 %). A range keeps its top, a ``miss`` names what it is compared with, and the prompt
says what is not against the quarter."""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "We now expect revenue of $20 million to $24 million. Net loss was $5 million. "
                "Gross margin was 31%, compared with 34% a year ago."},
]
MSG = cr.build_user("ACME", "2026Q2", TURNS, None)


def _read(items):
    return ar.check(ar.parse(json.dumps({"against": items})), MSG)


def _item(**kw):
    return {"kind": "guide_cut", "point": "p", "source": "T0", "unit": "$M", **kw}


def test_a_range_kept_as_one_point_is_dropped_and_kept_with_its_top():
    one = _read([_item(quote="We now expect revenue of $20 million to $24 million", value=20)])
    both = _read([_item(quote="We now expect revenue of $20 million to $24 million", value=20, value_high=24)])
    assert one["against"] == [] and one["dropped"][0]["why"] == "range kept as one point"
    assert [(i["value"], i["value_high"]) for i in both["against"]] == [(20, 24)]


def test_a_top_of_range_the_quote_does_not_write_is_dropped():
    out = _read([_item(quote="We now expect revenue of $20 million to $24 million", value=20, value_high=25)])
    assert out["against"] == [] and out["dropped"][0]["why"] == "a number is not in the quote"


def test_a_miss_without_its_comparison_in_the_quote_is_dropped():
    bare = _read([_item(kind="miss", quote="Net loss was $5 million", value=5)])
    compared = _read([_item(kind="miss", quote="Gross margin was 31%, compared with 34% a year ago", value=31,
                            unit="%")])
    assert bare["against"] == [] and bare["dropped"][0]["why"] == "miss with no comparison in the quote"
    assert [i["kind"] for i in compared["against"]] == ["miss"]


def test_the_prompt_names_what_is_not_against_the_quarter():
    s = ar.SYSTEM.lower()
    assert "value_high" in s and "improved" in s and "only" in s and "prior-year" in s
