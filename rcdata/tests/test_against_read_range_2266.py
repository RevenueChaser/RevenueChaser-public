"""#2266 LA3-F2, LA4-M1-r, LA3-D10: ``earnings.against`` drops a point only when its quote gives a range.

``call_read``'s range pattern also hits a result and its change ("fell 3% to $1.2 billion", "increased by $7 million
to $17.7 million"), so -3 dropped real single results as "range kept as one point" (HOFT:2026Q2 kept 1 and dropped
11; 37 such drops in -3). A move to a dollar level is a point now; a real range still is not.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import against_read as ar, call_read as cr

MOVES = [
    ("SGU", "Operating income increased by $7 million to $17.7 million compared to the prior year", 17.7),
    ("ACI", "Net revenue increased $20 million to $125 million compared to $105 million", 125),
    ("AIR", "Sales decreased 1% to $215 million year over year", 215),
    ("LA4", "Revenue fell 3% to $1.2 billion compared to last year", 1.2),
    # the delta review of 17 Dec 2026 (N2): a risk word or a "between" far from the amounts is not a span
    ("headwind", "Revenue fell 3% to $1.2 billion versus last year on currency headwinds", 1.2),
    ("between", "Operating income decreased by $7 million to $17.7 million versus last year, split between "
                "freight and labor", 17.7),
]
RANGES = [
    ("guide", "We now expect EPS of $0.93 to $0.98 compared to $1.10 last year", 0.93),
    ("pct", "Margins were down 5 to 7% versus last year", 5),
    ("by-pct", "We cut costs by 5 to 7% compared to plan", 5),
    ("pm", "Revenue of $12.2 million plus or minus 5% versus last year", 12.2),
    # the review of 17 Dec 2026 (B3): an outlook, a dash, a "from" range, and a range behind a move
    ("expect-by", "We expect tariffs to reduce operating income by $50 million to $70 million versus plan", 50),
    ("from-range", "We now expect revenue to range from $4.1 billion to $4.3 billion versus last year", 4.1),
    ("dash", "Lowering the outlook by $20-$25 million versus last year", 20),
    ("chain", "Revenue moved from $9 billion to $7 billion to $8 billion versus last year", 9),
    ("start", "3% to 5% decline in same-store sales versus last year", 3),
    ("span", "Tariff costs were anywhere from $50 million to $70 million versus plan", 50),
    ("forward", "We see tariffs reducing operating income by $50 million to $70 million going forward versus plan",
     50),
]


def _why(quote: str, value) -> str:
    msg = cr.build_user("ACME", "2026Q2", [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
                                             "content": quote}], None)
    item = {"kind": "miss", "point": "result", "source": "T0", "quote": quote, "value": value}
    out = ar.check(ar.parse(json.dumps({"against": [item]})), msg)
    return out["dropped"][0]["why"] if out["dropped"] else ""


@pytest.mark.parametrize("name,quote,value", MOVES)
def test_a_result_and_its_change_is_kept_as_one_point(name, quote, value):
    assert _why(quote, value) == "", name


@pytest.mark.parametrize("name,quote,value", RANGES)
def test_a_range_kept_as_one_point_is_still_dropped(name, quote, value):
    assert _why(quote, value) == "range kept as one point", name
