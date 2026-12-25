"""#2889, the audits of 25 Dec 2026: a full-year or year-to-date KPI stood as the quarter's, and plain analyst questions
stood as pushback. A KPI now names its span, and a pushback the analyst's own words of doubt."""
from __future__ import annotations

import json

from revenuechaser.module_news import call_card
from revenuechaser.rcdata import against_read as ar, call_read as cr

ASKED = ("The gross margin guide looks light against your peers. How should we think about margins from here? "
         "And any update on the lawsuit?")
TURNS = [{"quarter": "2026Q4", "speaker": "Jane CFO", "title": "CFO",
          "content": "Bookings for the full year were $40 million. Churn was 3%."},
         {"quarter": "2026Q4", "speaker": "Bob Analyst", "title": "Analyst", "content": ASKED}]
MESSAGE = cr.build_user("ACME", "2026Q4", TURNS, None)


def _kpi(quote: str, value: float, **more) -> dict:
    item = {"name": "x", "direction": "stated", "value": value, "source": "T0", "quote": quote, **more}
    return cr.check(cr.parse(json.dumps({"segment_kpis": [item]})), MESSAGE)["segment_kpis"][0]


def test_a_kpi_names_the_span_of_its_figure_and_its_quote_wins():
    assert _kpi("Bookings for the full year were $40 million", 40, period="quarter")["period"] == "full_year"
    assert _kpi("Churn was 3%", 3, period="year_to_date")["period"] == "year_to_date"
    assert _kpi("Churn was 3%", 3)["period"] == "unclear"            # never the quarter by default


def test_a_quote_names_a_span_only_when_its_words_settle_it():
    for quote, span in (
            ("Fiscal year 2026 net sales were $9 million", "full_year"), ("sales for the year rose 4%", "full_year"),
            ("Year-to-date bookings reached 12", "year_to_date"), ("first nine months revenue of $5", "year_to_date"),
            ("revenue was $5 million in the quarter and $19 million for the year", ""),
            ("sales rose 4% year over year", ""), ("sales were $4 million versus $19 million for the year", ""),
            ("5 stores at fiscal year-end", ""), ("in line with our full-year guidance", ""), ("churn was 3%", "")):
        assert cr.quote_period(quote) == span, quote


def test_the_card_marks_a_figure_that_is_not_the_quarters():
    rows = call_card._kpi_rows({"segment_kpis": [
        {"name": "a", "value": 1, "period": "quarter", "quote": "a 1"},
        {"name": "b", "value": 1, "period": "unclear", "quote": "b 1"},
        {"name": "c", "value": 1, "quote": "c for the full year was 1"}]})       # a -4 answer: only its quote tells
    assert [[t["t"] for t in r["tags"]] for r in rows] == [[], ["period unclear"], ["full year"]]


def test_a_pushback_needs_the_analysts_own_words_of_doubt():
    def why(quote, challenge):
        got = ar.check(ar.parse(json.dumps({"against": [{"kind": "pushback", "point": "Margins", "source": "T1",
                                                         "quote": quote, "challenge": challenge}]})), MESSAGE)
        return got["dropped"][0]["why"] if got["dropped"] else ""
    light, how = "The gross margin guide looks light against your peers", "How should we think about margins from here?"
    assert why(light, "looks light against your peers") == ""
    assert why(how, how) == why("any update on the lawsuit?", "any update on the lawsuit?") \
        == "a question is not a pushback"
    assert why(how, "") == why(how, "looks light") == "a pushback without the analyst's words of doubt"


def test_the_two_new_prompts_wait_for_their_audit():
    assert (cr.PROMPT_VERSION, ar.PROMPT_VERSION) == ("earnings.call-5", "earnings.against-4")
    assert "period" in cr.SYSTEM and "A question is not a challenge" in ar.SYSTEM
