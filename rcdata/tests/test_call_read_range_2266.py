"""#2266 LA4-F3: ``call_read.a_range`` names a quote a range only when it gives one.

"Grow 77% to $18 billion" was read as a range kept as one point, so the page showed the quote instead of the number.
"""
from __future__ import annotations

from revenuechaser.rcdata import call_read as cr

MOVES = [
    "We expect revenue to grow 77% to $18 billion",
    "OCC net sales were up 22% to $24.3 million",
    "We expect revenue to grow 7.5 percent to $18 billion",
]
RANGES = [
    "Revenue from $7 billion to $8 billion",                       # no word for the future: still a range
    "We expect revenue to grow 77% to $17 billion to $19 billion",
    "Margin of 5% to 7%",
    "We expect EPS of $.95 to $1.05",
    "We expect revenue to grow high-6% to $18 billion",
    "Revenue grew 5 to 7% to $18 billion",
    "Cloud revenue of $20 million to $25 million",
]


def test_only_a_quote_that_gives_a_range_is_one():
    assert [quote for quote in MOVES + RANGES if cr.a_range(quote)] == RANGES
