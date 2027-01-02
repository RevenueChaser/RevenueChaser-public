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
            ("up 4%, bringing first nine months net revenues to $3 million", ""),
            ("we signed 11 in the period. For comparison, we signed 7 in fiscal year 2025", ""),
            ("share rose to 9.7% for the 12 months through October", ""),
            ("Revenue for fiscal 2026 was a record $70.5 million, up from $63.8 million in fiscal 2025", "full_year"),
            ("For the full year, revenues totaled 2.35 billion, in line with our raised guidance", "full_year"),
            ("sales rose 11% year-over-year to $219 million in the first half of 2026", "year_to_date"),
            ("cash flow from operations provided $70 million in the first nine months of fiscal 2025", "year_to_date"),
            ("consumables revenue exceeded $1 billion for fiscal year 2026", "full_year"),
            ("In line with revenue, cost of revenues for first half 2026 was $242 million", "year_to_date"),
            ("generated over $100 million of free cash flow year-to-date", "year_to_date"),
            ("for the full year, we would expect 99%", ""), ("margin rose 160 basis points from fiscal 2025", ""),
            ("we ended fiscal 2026 with 2 plants in the fourth quarter", ""), ("entering fiscal 2027 with 9 orders", ""),
            ("entering the fiscal year with 9 orders", ""), ("at the start of our fiscal year we had 9 orders", ""),     # #3512
            ("the restructuring in fiscal 2025 has generated over $20 million in annualized savings", ""),
            ("5 stores at fiscal year-end", ""), ("in line with our full-year guidance", ""), ("churn was 3%", "")):
        assert cr.quote_period(quote) == span, quote


def test_the_card_marks_a_figure_its_quote_gives_for_the_year():
    rows = call_card._kpi_rows({"segment_kpis": [{"name": "a", "value": 1, "quote": "a was 1"},
                                                 {"name": "b", "value": 1, "quote": "b for the full year was 1"}]})
    assert [[t["t"] for t in r["tags"]] for r in rows] == [[], ["full year"]]
