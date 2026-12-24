"""#2359 (LA3-F1) and #2360 (LA3-F3) on ``earnings.against``.

- A ``risk`` or ``other`` item whose quote reports a compared decline and names nothing ahead is a result below its
  comparison: the prompt calls it a miss, and the check now drops it with that reason (SAR:2026Q2 -3, "down
  significantly as compared to 2024").
- The items past ``MAX_ITEMS`` are cut as before, but each is named in ``dropped`` ("over MAX_ITEMS"), so a stored
  answer shows what the cap left out (57 of 122 -3 replies were cut).
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "Revenue was down significantly as compared to 2024. We expect margins to be lower compared to last "
                "year as tariffs bite."},
]
MSG = cr.build_user("ACME", "2026Q2", TURNS, None)


def _why(item) -> str:
    out = ar.check(ar.parse(json.dumps({"against": [item]})), MSG)
    return out["dropped"][0]["why"] if out["dropped"] else ""


def test_a_compared_decline_labelled_risk_is_dropped_as_a_miss():
    item = {"kind": "risk", "point": "Revenue fell", "source": "T0",
            "quote": "Revenue was down significantly as compared to 2024"}
    assert _why(item) == "a compared decline is a miss"
    assert _why({**item, "kind": "other"}) == "a compared decline is a miss"
    assert _why({**item, "kind": "miss"}) == ""


def test_a_decline_management_expects_stays_a_risk():
    assert _why({"kind": "risk", "point": "Margins to fall", "source": "T0",
                 "quote": "We expect margins to be lower compared to last year"}) == ""


def test_items_past_the_cap_are_named_in_dropped():
    item = {"kind": "miss", "point": "Revenue fell", "source": "T0",
            "quote": "Revenue was down significantly as compared to 2024"}
    got = ar.check(ar.parse(json.dumps({"against": [item] * (ar.MAX_ITEMS + 2)})), MSG)
    assert len(got["against"]) == ar.MAX_ITEMS
    assert got["dropped"] == [{"field": "against", "index": i, "why": "over MAX_ITEMS"}
                              for i in (ar.MAX_ITEMS, ar.MAX_ITEMS + 1)]


def test_a_decline_ahead_in_a_contraction_or_a_would_stays_a_risk():
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
              "content": "We'll see gross margin down about 100 basis points sequentially in Q4. Margins would be "
                         "lower compared to last year. Contract renewals are priced below last year."}]
    msg = cr.build_user("ACME", "2026Q2", turns, None)
    for quote in ("We'll see gross margin down about 100 basis points sequentially in Q4",
                  "Margins would be lower compared to last year",
                  "Contract renewals are priced below last year"):
        out = ar.check(ar.parse(json.dumps({"against": [{"kind": "risk", "point": "Margin pressure",
                                                           "source": "T0", "quote": quote}]})), msg)
        assert out["dropped"] == [], quote


def test_the_cap_is_counted_apart_from_what_the_text_did_not_support():
    items = [{"kind": "risk", "point": "Margins to fall", "source": "T0",
              "quote": "We expect margins to be lower compared to last year"}] * (ar.MAX_ITEMS + 2)
    out = ar.check(ar.parse(json.dumps({"against": items})), MSG)
    assert out["checked"]["kept"] == ar.MAX_ITEMS
    assert out["checked"]["dropped"] == 0 and out["checked"]["capped"] == 2


def test_only_a_prior_period_decline_the_miss_rule_would_keep_is_a_miss():
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
              "content": "Bookings were down 6% quarter-over-quarter. The weaker yen versus the dollar is a headwind. "
                         "Revenue declined 5% year-over-year due to FX headwinds."}]
    msg = cr.build_user("ACME", "2026Q2", turns, None)
    def why(quote):
        out = ar.check(ar.parse(json.dumps({"against": [{"kind": "risk", "point": "Pressure", "source": "T0",
                                                           "quote": quote}]})), msg)
        return out["dropped"][0]["why"] if out["dropped"] else ""
    assert why("Bookings were down 6% quarter-over-quarter") == ""            # no comparison the miss rule reads
    assert why("The weaker yen versus the dollar is a headwind") == ""        # not a prior period
    assert why("Revenue declined 5% year-over-year due to FX headwinds") == "a compared decline is a miss"
