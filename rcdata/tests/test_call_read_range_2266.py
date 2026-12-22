"""#2266 LA4-F3: ``range_in_quote`` marks a point only when its quote gives a range.

"Grow 77% to $18 billion" was marked as a range kept as one point, so the page showed the quote instead of the number.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr


def _mark(field: str, value: float, quote: str) -> bool:
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": quote}]
    item = {"source": "T0", "quote": quote, "unit": "USD billion"}
    item |= {"metric": "revenue", "period": "FY", "low": value, "high": value} if field == "guide" else \
        {"name": "revenue", "direction": "up", "value": value}
    body = {**{f: [] for f in cr.LIST_FIELDS}, field: [item]}
    out = cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", "2026Q2", turns, None))
    assert len(out[field]) == 1, out["dropped"]
    return out[field][0]["range_in_quote"]


@pytest.mark.parametrize("field,value,quote", [
    ("guide", 18, "We expect revenue to grow 77% to $18 billion"),
    ("segment_kpis", 18, "We expect revenue to grow 77% to $18 billion"),
    ("segment_kpis", 24.3, "OCC net sales were up 22% to $24.3 million"),
    ("guide", 18, "We expect revenue to grow 7.5 percent to $18 billion"),
])
def test_a_move_to_a_level_is_not_a_range(field, value, quote):
    assert _mark(field, value, quote) is False


@pytest.mark.parametrize("field,value,quote", [
    ("guide", 7, "Revenue from $7 billion to $8 billion"),                       # no word for the future: still a range
    ("guide", 17, "We expect revenue to grow 77% to $17 billion to $19 billion"),
    ("guide", 5, "Margin of 5% to 7%"),
    ("guide", 0.95, "We expect EPS of $.95 to $1.05"),
    ("guide", 6, "We expect revenue to grow high-6% to $18 billion"),
    ("segment_kpis", 5, "Revenue grew 5 to 7% to $18 billion"),
    ("segment_kpis", 20, "Cloud revenue of $20 million to $25 million"),
])
def test_one_end_of_a_range_is_still_marked(field, value, quote):
    assert _mark(field, value, quote) is True
