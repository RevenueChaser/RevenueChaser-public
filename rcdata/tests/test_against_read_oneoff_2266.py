"""#2266 LA3-F5, #2328 LA3-D11: a ``flattering_one_off`` whose quote names only a charge is not a one-off gain."""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [
    {"quarter": "2026Q1", "speaker": "Jane CFO", "title": "CFO",
     "content": "Results included a onetime pretax purchase accounting charge of $2.2 million. "
                "We also recorded a tariff refund of $4 million. "
                "The quarter had a nonrecurring tax benefit of $1.1 million. "
                "We saw the shifting of certain marketing expenses to Q4."},
]
MSG = cr.build_user("WOR", "2026Q1", TURNS, None)


def _why(quote: str) -> str:
    item = {"kind": "flattering_one_off", "point": "A one-off lifted the quarter", "source": "T0", "quote": quote}
    out = ar.check(ar.parse(json.dumps({"against": [item]})), MSG)
    return out["dropped"][0]["why"] if out["dropped"] else ""


def test_a_charge_labelled_flattering_is_dropped():
    assert _why("included a onetime pretax purchase accounting charge of $2.2 million") \
        == "a charge is not a one-off gain"


def test_a_refund_or_a_tax_benefit_stays_flattering():
    assert _why("We also recorded a tariff refund of $4 million") == ""
    assert _why("The quarter had a nonrecurring tax benefit of $1.1 million") == ""
    assert _why("the shifting of certain marketing expenses to Q4") == ""      # ABNB: a cost moved out is a gain
