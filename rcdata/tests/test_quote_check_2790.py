"""#2790: a quote never cuts a number, a tag-like text of the source's own does not lose a quote, and an answer names
the rules that checked it."""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
          "content": "Adjusted EBITDA was $ 76,155 and margin was 12.5%. Per note [R12] churn was 3 %. "
                     "We opened 7 stores, then 76 more."}]
MESSAGE = cr.build_user("ACME", "2026Q2", TURNS, {"text": "Net debt\n$ 91,300"})


def _kpi(quote: str, value: float) -> dict:
    item = {"name": "x", "value": value, "source": "T0", "quote": quote}
    return cr.check(cr.parse(json.dumps({"key_numbers": [item]})), MESSAGE)


def _against(quote: str, value: float) -> dict:
    item = {"kind": "other", "point": "x", "value": value, "source": "T0", "quote": quote}
    return ar.check(ar.parse(json.dumps({"against": [item]})), MESSAGE)


def test_a_quote_never_cuts_a_number():
    for quote, value, kept in (
            ("Adjusted EBITDA was $ 76", 76, False), ("Adjusted EBITDA was $ 76,", 76, False),
            ("155 and margin", 155, False), ("5%", 5, False), ("margin was 12", 12, False),
            ("Adjusted EBITDA was $ 76,155", 76155, True), ("margin was 12.5%", 12.5, True),
            ("76", 76, True)):                              # cut in "76,155", whole in "76 more"
        assert bool(_kpi(quote, value)["key_numbers"]) is kept, quote
        assert bool(_against(quote, value)["against"]) is kept, quote


def test_a_tag_like_text_of_the_source_does_not_lose_a_quote():
    assert _kpi("Per note [R12] churn was 3 %", 3)["key_numbers"]
    assert _against("Per note [R12] churn was 3 %", 3)["against"]


def test_a_label_takes_the_figure_of_the_next_line_but_not_out_of_a_stack():
    """A stacked table (its labels, then its figures) pairs its last label with the first row's figure there (#2786)."""
    item = {"name": "Net debt", "value": 91300, "source": "R1", "quote": "Net debt $ 91,300"}
    stack = cr.build_user("ACME", "2026Q2", TURNS, {"text": "Total cash\nNet debt\n$ 91,300\n$ 12"})
    for message, source, kept in ((MESSAGE, "R1", 1), (stack, "R2", 0)):
        got = cr.check(cr.parse(json.dumps({"key_numbers": [{**item, "source": source}]})), message)
        assert len(got["key_numbers"]) == kept


def test_a_quote_too_long_to_keep_does_not_end_inside_a_number():
    start = "a" * (cr.MAX_QUOTE - 5) + " "
    assert cr.quote_text(start + "76,155 more") == start
    assert cr.quote_text("a" * (cr.MAX_QUOTE - 3) + " 76 more") == "a" * (cr.MAX_QUOTE - 3) + " 76"


def test_an_answer_names_the_rules_that_checked_it():
    assert _kpi("margin was 12.5%", 12.5)["checked"]["rules"] == cr.CHECK_VERSION
    assert _against("margin was 12.5%", 12.5)["checked"]["rules"] == cr.CHECK_VERSION
