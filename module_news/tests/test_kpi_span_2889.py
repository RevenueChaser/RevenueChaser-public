"""#2889, the audits of 25 Dec 2026: a full-year or year-to-date KPI stood on the card as the quarter's."""
from __future__ import annotations

from revenuechaser.module_news import call_card
from revenuechaser.rcdata import call_read as cr


def test_a_quote_names_a_span_only_when_its_words_settle_it():
    for quote, span in (
            ("Fiscal year 2026 net sales were $9 million", "full_year"), ("sales for the year rose 4%", "full_year"),
            ("Year-to-date bookings reached 12", "year_to_date"), ("first nine months revenue of $5", "year_to_date"),
            ("revenue was $5 million in the quarter and $19 million for the year", ""),
            ("sales rose 4% year over year", ""), ("sales were $4 million versus $19 million for the year", ""),
            ("Year to date, we opened 13 hubs, bringing the network to 46", ""),
            ("up 4%, bringing first nine months net revenues to $3 million", "year_to_date"),
            ("we signed 11 in the period. For comparison, we signed 7 in fiscal year 2025", ""),
            ("share rose to 9.7% for the 12 months through October", ""),
            ("5 stores at fiscal year-end", ""), ("in line with our full-year guidance", ""), ("churn was 3%", "")):
        assert cr.quote_period(quote) == span, quote


def test_the_card_marks_a_figure_its_quote_gives_for_the_year():
    rows = call_card._kpi_rows({"segment_kpis": [{"name": "a", "value": 1, "quote": "a was 1"},
                                                 {"name": "b", "value": 1, "quote": "b for the full year was 1"}]})
    assert [[t["t"] for t in r["tags"]] for r in rows] == [[], ["full year"]]
