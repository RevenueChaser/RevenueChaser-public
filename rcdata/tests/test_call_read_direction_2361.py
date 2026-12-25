"""#2361 (LA4-I1, LA4-F1): ``check`` derives a figure's direction from its quote instead of trusting the model's label.

LA4-D5 counted a wrong label on 89 of 105 paired answers, mostly a direction whose quote holds no comparison. Since
``earnings.call-5`` (#2719) a main number carries its change against last year: kept only when the quote names last year,
and signed by the quote's words, never by the model.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr


def number(quote: str, **item) -> list[dict]:
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": quote}]
    body = {"key_numbers": [{"name": "revenue", "unit": "USD million", "period": "quarter", "source": "T0",
                             "quote": quote, "change_unit": "%", **item}]}
    return cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", "2026Q2", turns, None))["key_numbers"]


@pytest.mark.parametrize("quote, value, change, stored", [
    ("Revenue was $40 million, up 8% year-over-year", 40, 8, 8),
    ("Revenue was $40 million, down 8% from the prior year", 40, 8, -8),
    ("Revenue declined 8% year over year to $40 million", 40, 8, -8),
    ("Revenue was $40 million, an 8% decrease versus the second quarter of 2025", 40, -8, -8),
    ("Revenue was $40 million, up 8% year-over-year", 40, -8, 8),             # the words win over the model's sign
    ("Revenue was $40 million, up 8% sequentially", 40, 8, None),               # against the quarter before
    ("Revenue was $40 million and 8% year over year", 40, 8, None),             # no word says which way
    ("Revenue rose and costs declined, a change of 8% year over year, to $40 million", 40, 8, None),
])
def test_a_change_is_against_last_year_and_signed_by_its_quote(quote, value, change, stored):
    (got,) = number(quote, value=value, change=change)
    assert (got["value"], got["change"]) == (value, stored)
    assert got["change_unit"] == ("%" if stored is not None else "")


def test_a_change_alone_that_is_not_against_last_year_is_no_number():
    assert number("Revenue was up 8% sequentially", value=None, change=8) == []
    assert number("Revenue was up 8% year over year", value=None, change=8)[0]["change"] == 8


def test_a_number_says_its_span_when_the_quote_does():
    assert number("For the full year, revenue was $40 million", value=40)[0]["period"] == "full_year"
    assert number("Revenue was $40 million", value=40)[0]["period"] == "quarter"
    assert number("Revenue was $40 million", value=40, period="since 2020")[0]["period"] == "unclear"
