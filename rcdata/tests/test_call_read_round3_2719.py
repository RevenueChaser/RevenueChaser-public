"""``earnings.call-5`` (#2719): the faults five readers found in 30 calls nobody had read before, each with the text's own shape."""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr

BLANK = "\u200b"


def check(release: str = "", said: str = "Thank you.", **fields) -> dict:
    turns = [{"quarter": "2026Q3", "speaker": "Ann Lee", "title": "CEO", "content": said},
             {"quarter": "2026Q3", "speaker": "Bob Ray", "title": "Analyst", "content": "What will the rate be?"},
             {"quarter": "2026Q3", "speaker": "Ann Lee", "title": "CEO", "content": "Stay tuned."}]
    message = cr.build_user("ACME", "2026Q3", turns, {"text": release} if release else None)
    return cr.check(cr.parse(json.dumps({"guide": [], **fields})), message)


def number(release: str, quote: str, value: float, source: str, **item) -> dict | None:
    got = check(release, key_numbers=[{"name": "EPS", "period": "quarter", "unit": "USD", "source": source, "quote": quote,
                                       "value": value, **item}])["key_numbers"]
    return got[0] if got else None


@pytest.mark.parametrize(("heads", "row", "quote", "value", "prior"), [
    # empty cells between the figures, and a footnote's mark in the label
    (["2026", BLANK, "2025"], ["AFFO per Diluted Share (1)", BLANK, "$", "0.55", BLANK, "$", "0.46"],
     "AFFO per Diluted Share (1) $ 0.55 $ 0.46", 0.55, 0.46),
    # the quarter before stands between the quarter and last year's
    (["3Q'26", BLANK, "2Q'26", BLANK, "3Q'25"], ["Total revenues", BLANK, "23,845", BLANK, "24,766", BLANK, "22,090"],
     "Total revenues 23,845 24,766 22,090", 23845, 22090),
    (["FQ1 2027 FQ4 2026 FQ1 2026"], ["Net income per share", "$1.22 $1.05 $0.88"],
     "Net income per share $1.22 $1.05 $0.88", 1.22, 0.88),
])
def test_a_tables_row_is_read_across_its_cells_with_last_years_figure(heads, row, quote, value, prior):
    release = "\n\n".join(["Results", *heads, *row])
    got = number(release, quote, value, f"R{2 + len(heads)}", prior=prior)
    assert got is not None and (got["value"], got["prior"]) == (value, prior)
    other = number(release, quote, value, f"R{2 + len(heads)}", prior=24766 if value > 100 else 1.05)
    assert other is not None and other["prior"] is None, "the quarter before is not last year"


def test_of_a_quote_over_several_rows_the_numbers_own_row_stays():
    release = "\n\n".join(["Non-GAAP Results", "Q1 FY 2027 Q4 FY 2026 Q1 FY 2026", "Net Income $1,603 million $1,386 million",
                           "Net Income per Diluted Share (1)", "$1.22 $1.05 $0.88", "A reconciliation follows."])
    quote = "Non-GAAP Results Q1 FY 2027 Q4 FY 2026 Q1 FY 2026 Net Income $1,603 million $1,386 million Net Income per Diluted Share (1) $1.22 $1.05 $0.88"
    got = number(release, quote, 1.22, "R5")
    assert got is not None and (got["source"], got["quote"]) == ("R4", "Net Income per Diluted Share (1) $1.22 $1.05 $0.88")


def test_a_sentence_in_a_narrow_column_is_prose():
    release = "\n\n".join(["Highlights:", "– Net income was $632.1 million, or $1.28 per diluted",
                           "share, compared to $123.1 million, or $0.27 per", "diluted share, in Q3 2025."])
    got = number(release, "Net income was $632.1 million, or $1.28 per diluted share, compared to $123.1 million, or $0.27 per "
                 "diluted share, in Q3 2025.", 632.1, "R2", unit="USD million", prior=123.1)
    assert got is not None and got["prior"] == 123.1


def test_a_figure_in_brackets_of_an_aside_is_no_loss():
    text = "Adjusted net income was $111 million ($6.16 per diluted share), compared to $140 million ($7.17 per diluted share) in third quarter 2025."
    got = number(text, text, 6.16, "R1", prior=7.17)
    text = "Net income was $6.16 per share, compared to $(7.17) per share in third quarter 2025."
    lost = number(text, text, 6.16, "R1", prior=7.17)
    assert got is not None and lost is not None and (got["prior"], lost["prior"]) == (7.17, -7.17)


def test_a_change_beside_last_years_figure_is_last_years():
    text = ("Net income was $16.0 million, a $3.3 million or 25.5% increase compared to $12.8 million for the third quarter 2025, and a "
            "$1.7 million increase from the second quarter 2026.")
    got = number(text, text, 16.0, "R1", unit="USD million", prior=12.8, change=25.5, change_unit="%")
    assert got is not None and (got["prior"], got["change"]) == (12.8, 25.5)
    row = "Net loss per share (1) $ (1.05) $ (0.94)"
    got = number(f"2026 2025\n\n{row}", row, -1.05, "R2", prior=-0.94)
    assert got is not None and got["prior"] == -0.94


def test_a_level_from_another_sentence_goes_and_the_change_stays():
    text = "Operating revenues increased 42.8% from the third quarter of 2025 due to higher average assets."
    got = number(text, text, 179.4, "R1", name="operating revenues", unit="USD million", change=42.8, change_unit="%")
    assert got is not None and (got["value"], got["change"]) == (None, 42.8)
    for name, other in (("operating income", "Revenue grew 12% year over year, while operating income declined."),
                        ("operating income", "Operating income declined while revenue grew 12% year over year.")):
        assert number(other, other, 500, "R1", name=name, unit="USD million", change=12, change_unit="%") is None, "revenue's change"
    text = "Revenue reached $1.44 billion, up 27% year-over-year."
    got = number(text, text, 1440, "R1", unit="USD million", change=27, change_unit="%")
    assert got is not None and (got["value"], got["change"]) == (1440, 27)


@pytest.mark.parametrize(("quote", "item", "want"), [
    ("Cost of sales is expected to be approximately $1.7 billion.", {"low": 1.7, "high": None, "words": "approximately"}, (1.7, 1.7)),
    ("We expect approximately $300 million of cash flow growth and more than $1 billion over the period.",
     {"low": 300, "high": None, "unit": "USD million"}, (300, 300)),
    ("We expect growth of approximately 10% year-over-year.", {"low": 10, "high": None, "unit": "%"}, (10, 10)),
    ("We expect capital expenditures of 4% of revenue, below last year.", {"low": None, "high": 4, "unit": "%"}, (4, 4)),
    ("We expect growth of 30%-plus.", {"low": None, "high": 30, "unit": "%"}, (30, None)),
    ("We expect the margin to be above the 17% to 20% range.", {"low": 17, "high": 20, "unit": "%"}, (20, None)),
    ("We expect the ratio to be below our 48% to 52% range.", {"low": 48, "high": 52, "unit": "%"}, (None, 48)),
    ("Capital expenditures are not expected to exceed $500 million.", {"low": None, "high": 500, "unit": "USD million"}, (None, 500)),
    ("The margin will not fall below 20%.", {"low": 20, "high": None, "unit": "%"}, (20, None)),
    ("We do not see a slowdown and expect at least 5% growth.", {"low": 5, "high": 5, "unit": "%"}, (5, None)),
    ("Production will ramp up to 50 aircraft a month.", {"low": 50, "high": None, "unit": "aircraft"}, (50, 50)),
    ("We expect the margin above the low end of our 17% to 20% range.", {"low": 17, "high": 20, "unit": "%"}, (17, None)),
    ("We expect sales growth above 3% and a margin in the 17% to 20% range.", {"low": 3, "high": None, "unit": "%"}, (3, None)),
    ("We see a chance to drive one to two points of margin expansion annually.", {"low": 1, "high": 2, "unit": "points"}, (1, 2)),
    ("We expect EPS growth of 20%.", {"low": 20, "high": 20, "unit": "%", "words": "approximately +20%"}, (20, 20)),
])
def test_a_guides_ends_are_what_its_words_say(quote, item, want):
    got = check(quote, guide=[{"metric": "cost", "period": "FY2026", "unit": "USD billion", "source": "R1", "quote": quote, **item}])
    assert [(g["low"], g["high"]) for g in got["guide"]] == [want]


def test_a_guides_basis_and_unit_come_from_its_quote_or_the_head_of_its_table():
    release = "\n\n".join(["Outlook", "Non-GAAP (1)", "Revenue $5.1B", "Gross margin 60% - 61%", "Tax is 5% on a non-GAAP basis.",
                           "We expect a share count of approximately 1.31 billion shares."])
    row = {"period": "Q4", "unit": "%", "basis": "unspecified"}
    got = check(release, guide=[
        {**row, "metric": "revenue", "low": 5.1, "high": 5.1, "unit": "USD billion", "source": "R3", "quote": "Revenue $5.1B"},
        {**row, "metric": "gross margin", "low": 60, "high": 61, "source": "R4", "quote": "Gross margin 60% - 61%"},
        {**row, "metric": "tax rate", "low": 5, "high": 5, "source": "R5", "quote": "Tax is 5% on a non-GAAP basis."},
        {**row, "metric": "share count", "low": 1.31, "high": 1.31, "unit": "USD billion", "source": "R6",
         "quote": "a share count of approximately 1.31 billion shares"}])["guide"]
    assert [(g["basis"], g["unit"]) for g in got] == [
        ("unspecified", "USD billion"), ("adjusted", "%"), ("adjusted", "%"), ("unspecified", "billion shares")]


def test_a_mixed_guide_names_what_got_better_and_what_got_worse():
    said = "We now expect EPS of $2 and sales of $5 billion."
    got = [check(said=said, guide_direction={"better": better, "worse": worse, "value": "mixed", "source": "T0",
                                             "quote": "We now expect EPS of $2"})["guide_direction"]["value"]
           for better, worse in (("EPS", ""), ("", "sales"), ("EPS", "sales"), ("none", []))]
    assert got == ["raise", "cut", "mixed", ""]
    said_raise = check(said=said, guide_direction={"better": "sales", "worse": "EPS", "value": "raise", "source": "T0", "quote": "We now expect EPS of $2"})
    assert said_raise["guide_direction"]["value"] == "mixed", "a title's verb does not hide what got worse"


def test_what_the_model_itself_calls_no_reason_no_risk_or_answered_is_left_out():
    said = "Sales grew on strong growth in cloud. We raised prices in May. Costs may rise next year. We will open Ohio by June."
    grew, may, plan = "Sales grew on strong growth in cloud", "Costs may rise next year", "We will open Ohio by June"
    asked = {"topic": "rate", "label": "unclear", "question_source": "T1", "question_quote": "What will the rate be?",
             "answer_source": "T2", "answer_quote": "Stay tuned."}
    got = check(said=said,
                cause=[{"subject": "sales", "direction": "up", "reason": "growth in cloud", "kind": k, "source": "T0", "quote": grew} for k in ("parts", "praise", "product")],
                risks=[{"risk": "costs may rise", "told_as": k, "source": "T0", "quote": may} for k in ("no_concern", "asked_only", "may_go_wrong", "")],
                unanswered=[{**asked, "settled": k} for k in ("yes", "no")],
                promises=[{"promise": "open Ohio", "due": "June", "kind": k, "source": "T0", "quote": plan} for k in ("figure", "other_party", "action")])
    assert {f: len(got[f]) for f in ("cause", "risks", "unanswered", "promises")} == {"cause": 1, "risks": 2, "unanswered": 1, "promises": 1}
    assert {d["why"] for d in got["dropped"]} == {"kind: parts", "kind: praise", "told_as: no_concern", "told_as: asked_only", "settled: yes",
                                                  "kind: figure", "kind: other_party"}
