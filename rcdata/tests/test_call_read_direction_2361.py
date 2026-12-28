"""#2361 (LA4-I1, LA4-F1): ``check`` derives a figure's direction from its quote instead of trusting the model's label.

LA4-D5 counted a wrong label on 89 of 105 paired answers, mostly a direction whose quote holds no comparison. Since
``earnings.call-5`` (#2719) a main number carries its change against last year: kept only when the quote names last year,
and signed by the quote's words, never by the model.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr


def read(quote: str, call: str = "2026Q2", **item) -> dict:
    turns = [{"quarter": call, "speaker": "Jane CFO", "title": "CFO", "content": quote}]
    body = {"key_numbers": [{"name": "revenue", "unit": "USD million", "period": "quarter", "source": "T0",
                             "quote": quote, "change_unit": "%", **item}]}
    return cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", call, turns, None))


def number(quote: str, **item) -> list[dict]:
    return read(quote, **item)["key_numbers"]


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


@pytest.mark.parametrize("quote, change, stored", [
    ("Revenue was $40 million, 12% above last year's weak quarter", 12, 12),
    ("Revenue of $40 million was 15% ahead of last year, despite headwinds from currency", 15, 15),
    ("Revenue was $40 million, 9% below last year's record quarter", 9, -9),
    ("Revenue grew to $40 million, or 8% year over year", 8, 8),
    ("Revenue of $40 million grew 5% sequentially and 12% year over year", 12, 12),
    ("Revenue of $40 million, 12% versus last year, despite weak demand", 12, None),
])
def test_a_word_about_something_else_does_not_sign_a_change(quote, change, stored):
    assert number(quote, value=40, change=change)[0]["change"] == stored


@pytest.mark.parametrize("quote, call, change, stored", [
    ("Revenue increased 4% compared to the fourth quarter of 2025, to $40 million", "2026Q1", 4, None),
    ("Revenue increased 4% compared to the fourth quarter of 2025, to $40 million", "2026Q4", 4, 4),
    ("Revenue of $40 million increased 4% compared to Q1 2026", "2026Q2", 4, None),
    ("Revenue of $40 million was up 10% sequentially with over 2000 new customers", "2026Q2", 10, None),
    ("Revenue of $40 million grew 5% sequentially and 12% year over year", "2026Q2", 5, None),
    ("Revenue of $40 million grew 12% year over year and 5% sequentially", "2026Q2", 12, 12),
    ("Revenue was $40 million, up from $37 million in fiscal 2025, an 8% increase", "2026Q2", 8, 8),
    ("Revenue of $40 million was up 8% from Q1 and up 94% from a year ago", "2026Q2", 8, None),
    ("Revenue of $40 million was up 8% from Q1 and up 94% from a year ago", "2026Q2", 94, 94),
    ("Revenue of $40 million was up 8% from the March quarter and 12% from last year", "2026Q2", 8, None),
    ("Revenue of $40 million, up 8% from last year's second quarter", "2026Q2", 8, 8),
    ("Revenue was $40 million, down 8% from the fourth quarter of last year", "2026Q1", 8, None),
    ("Loans were $40 billion, up 8% from the prior year-end", "2026Q1", 8, None),
    ("Revenue of $40 million, up 8% from 2019 levels", "2026Q2", 8, None),
])
def test_a_change_against_another_quarter_is_not_one_against_last_year(quote, call, change, stored):
    assert number(quote, call=call, value=40, change=change)[0]["change"] == stored


@pytest.mark.parametrize("quote, kept", [
    ("We expect revenue of $40 million next quarter, up 8% year over year", False),
    ("Our guidance for revenue is $40 million", False),
    ("Compared with our guidance, revenue was $40 million", True),
    ("Better than expected revenue of $40 million grew 8% year over year", True),
    ("Revenue was $40 million, and we expect more next quarter", True),
    ("ACME Raises Full-Year Outlook; First Quarter Revenue of $40 Million, Up 12% Year Over Year", True),
    ("Above our guidance, revenue of $40 million grew 12% year over year", True),
    ("Above the midpoint of our guidance range, revenue of $40 million", True),
    ("We will continue to invest. Revenue of $40 million, up 12% year over year", True),
    ("We raise our guidance to $40 million", False),
    ("Guidance: revenue of $40 million", False),
    ("For the second quarter, revenue should be $40 million", False),
    ("Our full-year revenue range is now $40 million to $42 million", False),
    ("We're expecting revenue of $40 million in the third quarter", False),
    ("Last quarter we guided to revenue of $40 million", False),
    ("Revenue expected to be $40 million", False),
    ("We are on track to reach $40 million", False),
    ("ACME Raises Guidance, Reports Second Quarter Revenue of $40 Million", True),
    ("As Jane will detail, second quarter revenue of $40 million", True),
])
def test_an_expectation_is_no_main_number(quote, kept):
    got = read(quote, value=40)
    assert [k["value"] for k in got["key_numbers"]] == ([40] if kept else [])
    assert [d["why"] for d in got["dropped"]] == ([] if kept else ["an expectation, not a result"])


def test_a_figure_written_with_a_trailing_zero_is_found():
    assert read("We expect EPS of $1.20", value=1.2)["key_numbers"] == []
    assert number("EPS was $1.20, up 2.50% year over year", value=1.2, change=2.5)[0]["change"] == 2.5
    assert number("EPS was $1.20, up 2.505% year over year", value=1.2, change=2.505)[0]["change"] == 2.505


def test_a_figure_is_found_however_the_quote_writes_it():
    assert read("We expect EPS of $.93", value=0.93)["key_numbers"] == []
    assert read("We expect $1200", value=1200)["key_numbers"] == []
    assert number("Q2 revenue was $40 million, up 2% year over year", value=40, change=2)[0]["change"] == 2
    assert number("Revenue was $8 billion, up 8% year over year", value=8, change=8)[0]["change"] == 8


@pytest.mark.parametrize("heading, line, change", [
    ("Third quarter highlights, year over year:", "• Revenue increased 8% to $40 million", 8),
    ("Highlights (second-quarter 2026 versus second-quarter 2025):", "• Revenue increased 8% to $40 million", 8),
    ("Highlights, year over year:", "• Revenue increased 8% sequentially to $40 million", None),
    ("Highlights versus the first quarter of 2026:", "• Revenue increased 8% to $40 million", None),
    ("(Note: unless otherwise noted, changes are relative to the three months ended June 30, 2025).",
     "• Revenue increased 8% to $40 million", 8),
    ("We grew year over year.", "• Revenue increased 8% to $40 million", None),                    # no heading
    ("Highlights, year over year:", "Revenue increased 8% to $40 million", None),                   # not in its list
])
def test_a_bullet_takes_the_comparison_of_its_lists_heading(heading, line, change):
    release = {"text": f"{heading}\n\n• Stores rose\n\n{line}"}
    message = cr.build_user("ACME", "2026Q2", [], release)
    source = next(sid for sid, (_, text) in cr.sources(message).items() if text.endswith("$40 million"))
    row = {"name": "revenue", "value": 40, "unit": "USD million", "change": 8, "change_unit": "%", "period": "quarter",
           "source": source, "quote": line.removeprefix("• ")}
    (got,) = cr.check(cr.parse(json.dumps({"key_numbers": [row]})), message)["key_numbers"]
    assert got["change"] == change


@pytest.mark.parametrize("quote, value, prior, stored", [
    ("EPS was $0.77 for the second quarter of 2026, compared to $0.68 for the second quarter of 2025", 0.77, 0.68, 0.68),
    ("EPS was $1.15 per share, compared to $1.13 per share in 2025", 1.15, 1.13, 1.13),
    ("Net loss was CHF 1.1 million compared to CHF 0.7 million in Q2 2025", 1.1, 0.7, 0.7),
    ("EPS was $0.04, compared with negative $0.05 in Q2 2025", 0.04, -0.05, -0.05),
    ("Revenue was $40 million, up from $38 million a year ago", 40, 38, 38),
    ("Revenue was $40 million, compared to $38 million in the first quarter", 40, 38, None),
    ("Cash was $40 million, compared to $38 million at the end of December 2025", 40, 38, None),
    ("Revenue was $40 million, up from $38 million", 40, 38, None),
    ("Revenue was $40 million, up from a year ago", 40, 38, None),                                  # not in the quote
])
def test_last_years_figure_is_kept_when_the_quote_says_it_is(quote, value, prior, stored):
    assert number(quote, value=value, prior=prior)[0]["prior"] == stored


@pytest.mark.parametrize("head, row, value, prior, stored", [
    ("Three Months Ended June 30,\n\n2026 2025 2026 2025", "Net sales $ 1,872.5 $ 1,502.4 $ 5,101.0 $ 4,351.9", 1872.5, 1502.4, 1502.4),
    ("Quarter Ended June 30,\n\n2025 2026", "Diluted EPS $ 2.87 $ 2.12", 2.12, 2.87, 2.87),
    ("Q2 2026\n\nQ1 2026\n\nQ2 2025", "Income $ 50 $ 40 $ 30", 50, 40, None),
    ("Q2 2026\n\nQ1 2026\n\nQ2 2025", "Income $ 50 $ 40 $ 30", 50, 30, 30),
    ("June 30, 2026 December 31, 2025", "Cash $ 50 $ 40", 50, 40, None),                            # two balance days
    ("Three months", "Income $ 50 $ 40", 50, 40, None),                                             # no years over it
    ("Highlights, year over year:", "• EPS was $0.27, a 6.9% decrease from $0.29", 0.27, 0.29, 0.29),
])
def test_last_years_figure_in_a_table_is_the_one_under_last_year(head, row, value, prior, stored):
    message = cr.build_user("ACME", "2026Q2", [], {"text": f"{head}\n\n{row}"})
    source = max(cr.sources(message), key=lambda sid: int(sid[1:]))
    item = {"name": "x", "value": value, "prior": prior, "unit": "USD", "period": "quarter", "source": source,
            "quote": row.removeprefix("• ")}
    (got,) = cr.check(cr.parse(json.dumps({"key_numbers": [item]})), message)["key_numbers"]
    assert got["prior"] == stored


@pytest.mark.parametrize("quote, change, stored", [
    ("Revenue was $40 million, an increase of $8 million or 22% as compared to the prior year quarter", 22, 22),
    ("Revenue was $40 million, compared to $90 million for the second quarter of 2025, a decrease of $50 million, or 56%", 56, -56),
])
def test_a_move_told_in_money_and_in_percent(quote, change, stored):
    assert number(quote, value=40, change=change)[0]["change"] == stored


@pytest.mark.parametrize("other, change", [
    ("Alphabet revenues are growing 25% year over year.", 25), ("Alphabet revenues are growing 25% sequentially.", None),
    ("Alphabet costs grew. Cloud orders grew 25% year over year.", None),
])
def test_a_change_alone_may_be_told_whole_in_another_sentence(other, change):
    quote = "Alphabet revenues increased 25% to $40 million"
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": f"{quote}. {other}"}]
    row = {"name": "Alphabet revenues", "value": 40, "unit": "USD million", "change": 25, "change_unit": "%",
           "period": "quarter", "source": "T0", "quote": quote}
    (got,) = cr.check(cr.parse(json.dumps({"key_numbers": [row]})), cr.build_user("ACME", "2026Q2", turns, None))["key_numbers"]
    assert got["change"] == change


def judged(quote, call="2026Q2", more="", text="", source="T0", **item):
    """``(value, prior, change)`` a key number keeps, and the source it ends on."""
    turns = [{"quarter": call, "speaker": "Jane CFO", "title": "CFO", "content": f"{quote}{more}"}]
    row = {"name": "revenue", "unit": "USD million", "period": "quarter", "change_unit": "%", "source": source, "quote": quote, **item}
    (got,) = cr.check(cr.parse(json.dumps({"key_numbers": [row]})),
                      cr.build_user("ACME", call, turns, {"text": text} if text else None))["key_numbers"]
    return got["value"], got["prior"], got["change"], got["source"]


@pytest.mark.parametrize("unit, stored", [("USD billion", (1.04, 0.97)), ("USD million", (1040, 970))])
def test_last_years_figure_is_in_the_numbers_own_scale(unit, stored):
    assert judged("Revenue was $1.04 billion, up from $970 million a year ago", value=1.04, prior=970, unit=unit)[:2] == stored


@pytest.mark.parametrize("ended, call, more, change", [
    ("December 31, 2025", "2026Q1", "", None), ("June 30, 2025", "2026Q2", "", 3), ("June 30, 2024", "2026Q2", "", None),
    ("March 31, 2026", "2026Q2", " in the three months ended June 30, 2026", None),
    ("December 28, 2025", "2026Q3", " in the quarter ended June 28, 2026", None),                   # a fiscal year of its own
    ("June 29, 2025", "2026Q3", " in the quarter ended June 28, 2026", 3),
])
def test_a_quarter_named_by_its_last_day_is_last_years_a_year_before(ended, call, more, change):
    quote = f"Revenue of $40 million was up 3% compared to the quarter ended {ended}"
    assert judged(quote, call, more, value=40, change=3)[2] == change


@pytest.mark.parametrize("row, unit, item, stored", [
    ("Net revenues $6,760 $5,743 18%", "USD million", (6760, 5743, 18, "%"), 18),
    ("Net revenues $6,760 $5,743 12%", "USD million", (6760, 5743, 12, "%"), None),                 # another row's change
    ("Operating margin 19.9% 20.3% (40) bps", "%", (19.9, 20.3, 40, "bps"), -40),
    ("Operating margin 1.5 % (20.5) % 22.0 Pts", "%", (1.5, -20.5, 22, "Pts"), None),              # last year's was a loss
    ("Diluted EPS 1.15 1.43 (20)%", "USD", (1.15, 1.43, 20, "%"), -20),
])
def test_a_rows_change_takes_its_side_from_the_two_figures(row, unit, item, stored):
    value, prior, change, change_unit = item
    assert judged(row, text=f"2026 2025 Change\n\n{row}", source="R2", unit=unit, value=value, prior=prior, change=change,
                  change_unit=change_unit)[1:3] == (prior, stored)


def test_a_figure_of_a_table_in_millions_given_in_billions_is_put_back():
    row = "Total net revenues 1,424 1,274 12 %"
    assert judged(row, text=f"2026 2025 Change\n\n{row}", source="R2", unit="USD billion", value=1.424, prior=1.274,
                  change=12)[:3] == (1424, 1274, 12)


def test_a_blank_before_a_comma_does_not_lose_a_quote():
    text = "• Adjusted EBITDA of $40 million, an increase of 61% year-over-year"
    assert judged("Adjusted EBITDA of $40 million , an increase of 61% year-over-year", text=text, source="R1", value=40,
                  change=61)[2] == 61


def test_cents_beside_dollars_are_dollars():
    assert judged("EPS was $1.02 versus 97 cents a year ago", name="EPS", value=1.02, prior=97, unit="USD")[1] == 0.97


def test_a_quote_takes_the_heading_of_the_paragraph_it_stands_in():
    text = ("Highlights, year over year:\n\n• Stores rose\n\n• Costs rose\n\nCompared to the first quarter of 2026:\n\n"
            "• Revenue increased 8% to $40 million")
    assert judged("Revenue increased 8% to $40 million", text=text, source="R2", value=40, change=8) == (40, None, None, "R5")


@pytest.mark.parametrize("quote, item, prior", [
    ("Revenue was $40 million compared with $37 million for the three months ended June 30, 2025", {}, 37),
    ("Net income was $40 million compared to $37 million, or $1.05 per diluted share, in the second quarter of 2025", {}, 37),
    ("Revenue was $40 million, or $1.05 per share, compared to $37 million a year ago", {}, 37),
    ("Sales were $40 million versus $37 million in 2Q25", {}, 37), ("Sales were $40 million versus $37 million in Q2'25", {}, 37),
    ("Sales were $40 million versus $37 million in Q1'26", {}, None),
    ("Revenue was $40 million, an increase of $37 million from the prior year", {}, None),
    ("Backlog of $40 million compares to $37 million at the end of last year", {}, None),
    ("Net loss was $40 million compared to net income of $37 million a year ago", {"name": "net loss"}, None),
    ("Net loss was $40 million compared to a net loss of $37 million a year ago", {"name": "net loss"}, 37),
    ("Net income was $40 million compared to a net loss of $37 million a year ago", {"name": "net income"}, -37),
    ("Revenue was $40 million and net income was $5 million compared to $37 million a year ago", {}, None),
])
def test_last_years_figure_is_of_the_same_number(quote, item, prior):
    assert judged(quote, value=40, prior=37, **item)[1] == prior


@pytest.mark.parametrize("value, prior, stored", [(7.68, 2.43, None), (7.68, 2.61, 2.61), (7.59, 2.61, None), (7.59, 2.43, 2.43)])
def test_a_table_pairs_a_column_with_the_one_beside_it(value, prior, stored):
    row = "Diluted EPS $ 7.59 $ 2.43 $ 7.68 $ 2.61"
    assert judged(row, text=f"2026 2025 2026 2025\n\n{row}", source="R2", value=value, prior=prior, unit="USD")[1] == stored


@pytest.mark.parametrize("quote, more, item, change", [
    ("Cloud revenues increased 25% to $40 million", "Search revenues grew 25% year over year.", {"name": "Cloud revenues"}, None),
    ("Revenue increased 25% to $40 million", "Services revenue grew 25% year over year.", {}, None),
    ("Revenue increased 25% to $40 million", "Total revenue grew 25% year over year.", {}, 25),
    ("Revenue increased 25% to $40 million from March", "Total revenue grew 25% year over year.", {}, None),
    ("Net loss improved 25% year over year to $40 million", "", {"name": "net loss"}, None),
    ("Backlog was up 25% from the end of last year to $40 million", "", {}, None),
    ("Revenue was $40 million compared to $32 million a year ago, and up 25% sequentially", "", {"prior": 32}, None),
])
def test_a_change_is_the_numbers_own(quote, more, item, change):
    assert judged(quote, more=f". {more}", value=40, change=25, **item)[2] == change


def test_a_fourth_quarter_ends_with_last_years_balance_a_year_before():
    assert judged("Backlog was up 25% from the end of last year to $40 million", "2025Q4", value=40, change=25)[2] == 25


def test_a_row_of_cells_is_quoted_over_its_paragraphs():
    message = cr.build_user("ACME", "2026Q2", [], {"text": "Total revenue\n\n$\n\n1,590\n\n$\n\n1,406\n\n13.1%"})
    row = {"name": "revenue", "value": 1590, "unit": "USD", "period": "quarter", "source": "R3",
           "quote": "Total revenue $ 1,590 $ 1,406 13.1%"}
    assert len(cr.check(cr.parse(json.dumps({"key_numbers": [row]})), message)["key_numbers"]) == 1


def test_a_word_the_releases_file_breaks_is_still_quoted():
    message = cr.build_user("ACME", "2026Q2", [], {"text": "Pu rified gel revenue was $40 million, not $4 0 million"})
    row = {"name": "gel", "value": 40, "unit": "USD million", "period": "quarter", "source": "R1"}
    got = cr.check(cr.parse(json.dumps({"key_numbers": [{**row, "quote": "Purified gel revenue was $40 million"},
                                                         {**row, "quote": "not $40 million"}]})), message)
    assert len(got["key_numbers"]) == 1 and [d["why"] for d in got["dropped"]] == ["quote not in its source"]


def test_flat_against_last_year_keeps_the_level():
    (got,) = number("Revenue was $40 million, flat year over year", value=40, change=0)
    assert (got["value"], got["change"]) == (40, None)


def test_a_number_that_goes_takes_no_place_and_keeps_its_index():
    quote = "Revenue was $40 million, up 8% sequentially"
    turns = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": quote}]
    row = {"name": "revenue", "unit": "%", "period": "quarter", "source": "T0", "quote": quote}
    body = {"key_numbers": [{**row, "value": 40}, {**row, "change": 8}, {**row, "value": 40}, {**row, "value": 40}]}
    got = cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", "2026Q2", turns, None))
    assert len(got["key_numbers"]) == 3
    assert got["dropped"] == [{"field": "key_numbers", "index": 1, "why": "a change that is not against last year"}]


def test_a_change_alone_that_is_not_against_last_year_is_no_number():
    assert number("Revenue was up 8% sequentially", value=None, change=8) == []
    assert number("Revenue was up 8% year over year", value=None, change=8)[0]["change"] == 8


def test_a_number_says_its_span_when_the_quote_does():
    assert number("For the full year, revenue was $40 million", value=40)[0]["period"] == "full_year"
    assert number("Revenue was $40 million", value=40)[0]["period"] == "quarter"
    assert number("Revenue was $40 million", value=40, period="since 2020")[0]["period"] == "unclear"
