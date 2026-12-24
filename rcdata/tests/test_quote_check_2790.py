"""#2790: a quote never cuts a number, a tag-like text of the source's own does not lose a quote, and an answer names
the rules that checked it."""
from __future__ import annotations

import json

from revenuechaser.module_news import call_card
from revenuechaser.rcdata import against_read as ar, call_read as cr

TURNS = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
          "content": "Adjusted EBITDA was $ 76,155 and margin was 12.5%. Per note [R12] churn was 3 %. "
                     "We opened 7 stores, then 76 more."}]
MESSAGE = cr.build_user("ACME", "2026Q2", TURNS, {"text": "Net debt\n$ 91,300"})


def _kpi(quote: str, value: float) -> dict:
    item = {"name": "x", "direction": "stated", "value": value, "source": "T0", "quote": quote}
    return cr.check(cr.parse(json.dumps({"segment_kpis": [item]})), MESSAGE)


def _against(quote: str, value: float) -> dict:
    item = {"kind": "other", "point": "x", "value": value, "source": "T0", "quote": quote}
    return ar.check(ar.parse(json.dumps({"against": [item]})), MESSAGE)


def test_a_quote_never_cuts_a_number():
    for quote, value, kept in (
            ("Adjusted EBITDA was $ 76", 76, False), ("Adjusted EBITDA was $ 76,", 76, False),
            ("155 and margin", 155, False), ("5%", 5, False), ("margin was 12", 12, False),
            ("Adjusted EBITDA was $ 76,155", 76155, True), ("margin was 12.5%", 12.5, True),
            ("76", 76, True)):                              # cut in "76,155", whole in "76 more"
        assert bool(_kpi(quote, value)["segment_kpis"]) is kept, quote
        assert bool(_against(quote, value)["against"]) is kept, quote


def test_a_tag_like_text_of_the_source_does_not_lose_a_quote():
    assert _kpi("Per note [R12] churn was 3 %", 3)["segment_kpis"]
    assert _against("Per note [R12] churn was 3 %", 3)["against"]


def test_a_row_over_two_lines_does_not_cut_its_figure_and_its_list_is_not_on_the_page():
    def rows(quote, amount):
        item = {"label": "Net debt", "amount": amount, "source": "R1", "quote": quote}
        return cr.check(cr.parse(json.dumps({"reconciliation": [item]})), MESSAGE)["reconciliation"]
    assert rows("Net debt $ 91,300", 91300) and not rows("Net debt $ 91", 91)
    # a stacked table can pair a label with another row's figure there (#2786)
    row = {"item": "Secretrow", "label": "Secretrow", "amount": 1, "unit": "", "source": "R1", "quote": "Secretrow 1"}
    hidden = call_card.HIDDEN_PARTS[cr.PROMPT_VERSION]
    answer = {field: [row] for field in cr.OVER_LINES if field not in hidden}
    shown = call_card.blocks({"ticker": "ACME", "state": "shown", "quarter": "2026Q2", "peers": [], "hidden": True,
                              "prompt_version": cr.PROMPT_VERSION, "answer": answer, "against": None})
    assert "Secretrow" not in json.dumps(shown)


def test_a_quote_too_long_to_keep_does_not_end_inside_a_number():
    start = "a" * (cr.MAX_QUOTE - 5) + " "
    assert cr.quote_text(start + "76,155 more") == start
    assert cr.quote_text("a" * (cr.MAX_QUOTE - 3) + " 76 more") == "a" * (cr.MAX_QUOTE - 3) + " 76"


def test_an_answer_names_the_rules_that_checked_it():
    assert _kpi("margin was 12.5%", 12.5)["checked"]["rules"] == cr.CHECK_VERSION
    assert _against("margin was 12.5%", 12.5)["checked"]["rules"] == cr.CHECK_VERSION
