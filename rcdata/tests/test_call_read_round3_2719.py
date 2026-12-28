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
                        ("operating income", "Operating income declined while revenue grew 12% year over year."),
                        ("revenue", "Cost of sales rose 12% year over year."), ("revenue", "Same-store sales rose 12% year over year."),
                        ("net income", "Operating income rose 12% year over year.")):
        assert number(other, other, 500, "R1", name=name, unit="USD million", change=12, change_unit="%") is None, "revenue's change"
    text = "Revenue reached $1.44 billion, up 27% year-over-year."
    got = number(text, text, 1440, "R1", unit="USD million", change=27, change_unit="%")
    assert got is not None and (got["value"], got["change"]) == (1440, 27)


def ends(quote: str, low, high, unit: str = "%", words: str = "") -> list[tuple]:
    got = check(quote, guide=[{"metric": "cost", "period": "FY2026", "unit": unit, "source": "R1", "quote": quote, "low": low, "high": high, "words": words}])
    return [(g["low"], g["high"]) for g in got["guide"]]


def test_a_guides_ends_are_what_its_words_say():
    assert ends("We expect about $1.7 billion.", 1.7, None, "USD billion") == [(1.7, 1.7)]
    assert ends("We expect approximately $300 million of cash flow growth and more than $1 billion over the period.", 300, None, "USD million") == [(300, 300)]
    assert ends("We expect growth of approximately 10% year-over-year.", 10, None) == [(10, 10)]
    assert ends("We expect capital expenditures of 4% of revenue, below last year.", None, 4) == [(4, 4)]
    assert ends("Production will ramp up to 50 aircraft a month.", 50, None, "aircraft") == [(50, 50)]
    assert ends("We expect over 20% growth.", 20, 20) == [(20, None)], "a point whose words open one end"
    assert ends("We see a chance to drive one to two points of margin expansion annually.", 1, 2, "points") == [(1, 2)]
    assert ends("We expect EPS growth of 20%.", 20, 20, words="approximately +20%") == [(20, 20)], "words the quote lacks go, the figure stays"


def test_a_side_the_model_gave_is_never_turned_into_the_other():
    denied = ("Capital expenditures are not expected to exceed $500 million.", "We do not expect that capex will exceed $500 million.",
              "We do not expect capital expenditures for the full year 2026 to exceed $500 million.",
              "Capex is not expected, at this point, to exceed $500 million.", "We will spend no more than $500 million.")
    assert [ends(q, None, 500, "USD million") for q in denied] == [[(None, 500)]] * len(denied)
    assert [ends(q, 500, 500, "USD million") for q in denied] == [[(500, 500)]] * len(denied)
    assert ends("The margin will not fall below 20%.", 20, None) == [(20, None)]
    assert ends("Growth will be above 20%.", 20, 20) == [(20, None)]
    assert ends("We expect growth of up to 20%.", 20, None) == [(20, 20)], "the words say the other side: the figure alone is sure"
    points = ("We expect the rate to rise up to 25%.", "We expect less than 25 stores and a rate of 25%.", "The rate was over 25% and will be 25%.")
    assert [ends(q, 25, 25) for q in points] == [[(25, 25)]] * len(points)


def test_a_guide_outside_a_range_starts_or_ends_at_its_edge():
    assert ends("We expect the margin to be above the 17% to 20% range.", 17, 20) == [(20, None)]
    assert ends("We expect the ratio to be below our 48% to 52% range.", 48, 52) == [(None, 48)]
    assert ends("We expect the margin above the low end of our 17% to 20% range.", 17, 20) == [(17, None)]
    assert ends("We expect the margin above the midpoint of our 17% to 20% range.", 17, 20) == [(17, 20)]
    assert ends("We expect sales growth above 3% and a margin in the 17% to 20% range.", 3, None) == [(3, None)]


def test_a_results_bullet_above_the_outlook_is_no_guide_of_the_release():
    guide = {"metric": "capital expenditures", "period": "FY2026", "unit": "USD billion", "low": 1.3, "high": 1.3, "source": "T0",
             "quote": "We expect capital expenditures of $1.3 billion"}
    said = "We expect capital expenditures of $1.3 billion for the full year."
    result = "Highlights\n\nDelivered strong operations with capital expenditures of $1.3 billion\n\nIncome exceeded the high end of guidance"
    table = "Full Year 2026 Outlook\n\nReported capital expenditures of $1.3 billion"
    assert [check(r, said, guide=[guide])["guide"][0]["in_release"] for r in (result, table)] == [False, True]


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


def direction(value: str, *moves: tuple[str, str, str], quote: str = "We now expect EPS of $2") -> str:
    said = f"We now expect EPS of $2 and sales of $5 billion. {quote}."
    listed = [{"metric": metric, "of": of, "was": "now expect", "now": "", "for_company": side} for metric, of, side in moves]
    return check(said=said, guide_direction={"moves": listed, "value": value, "source": "T0", "quote": quote})["guide_direction"]["value"]


def test_the_guides_direction_is_what_its_changed_lines_say():
    eps_up, sales_down = ("EPS", "company", "better"), ("sales", "company", "worse")
    assert [direction("raise", eps_up), direction("cut", sales_down), direction("raise", eps_up, sales_down)] == ["raise", "cut", "mixed"]
    assert direction("raise", ("EPS", "company", "same")) == "", "a raise that no line of the guide shows"
    assert direction("raise", sales_down) == "", "two answers that contradict each other are no answer"
    assert direction("reaffirm") == "reaffirm" and direction("initiate") == "initiate"


def test_a_direction_whose_own_quote_says_the_other_side_is_dropped():
    eps_up, eps_down = ("EPS", "company", "better"), ("EPS", "company", "worse")
    assert direction("raise", eps_up, quote="we are cutting our full-year outlook") == ""
    assert direction("cut", eps_down, quote="we are raising our full-year guidance") == ""
    assert direction("raise", eps_up, quote="we are raising our full-year guidance") == "raise"
    assert direction("raise", eps_up, quote="we cut our full-year outlook") == ""
    # both words, or a word on something else than the guide, say nothing against it
    assert direction("raise", eps_up, quote="we are raising our EPS guidance and lowering our capex guidance") == "raise"
    assert direction("raise", eps_up, quote="despite lower near-term expectations for our heritage operations") == "raise"
    assert direction("raise", eps_up, quote="With reduced tariff exposure, we are lifting our full-year outlook") == "raise"
    assert direction("raise", eps_up, quote="we are lowering our full-year cost guidance") == "raise"
    assert direction("raise", eps_up, quote="we are reducing our full-year net loss outlook") == "raise"
    assert direction("cut", eps_down, quote="Given the increased uncertainty, we are taking a more cautious outlook") == "cut"
    assert direction("cut", eps_down, quote="After raising guidance in July, we now see EPS of $2, below that outlook") == "cut"


@pytest.mark.parametrize(("name", "quote", "value", "prior", "kept"), [
    ("Net income (loss)", "Net income was $(5.2) million compared to $(2.0) million last year", 5.2, 2.0, (-5.2, -2.0)),
    ("Net income (loss)", "Net income was $(5.2) million compared to $2.0 million last year", -5.2, None, (-5.2, None)),
    ("Diluted EPS", "Diluted EPS was ($0.26) compared to ($0.10) last year", 0.26, 0.10, (-0.26, -0.10)),
    ("Diluted EPS", "Q3 2026 diluted EPS was ($0.26) compared to ($0.10) last year", 0.26, 0.10, (-0.26, -0.10)),
    ("Diluted EPS", "Q3 2026 diluted EPS was ($0.26) compared to ($0.10) last year", -0.26, 0.10, (-0.26, -0.10)),
    ("Diluted EPS", "Net income was $104 million ($0.52) compared to $90 million ($0.45) last year", 0.52, 0.45, (0.52, 0.45)),
    ("Net loss per share (EPS)", "Net loss per share was ($0.26) compared to ($0.10) last year", 0.26, 0.10, (0.26, 0.10)),
    ("Diluted EPS", "Diluted EPS was $1.05 compared to ($0.10) last year", 1.05, 0.10, (1.05, -0.10)),
    ("Income before tax", "Income before tax was $(5.2) million compared to $(2.0) million last year", 5.2, 2.0, (-5.2, -2.0)),
    ("Income tax expense", "Income tax expense was $(5.2) million compared to $(2.0) million last year", 5.2, 2.0, (5.2, 2.0)),
    # a name that says "loss" has the side in it, and brackets around a remark are none around the figure
    ("Net loss", "Net loss was $(5.2) million compared to $(2.0) million last year", 5.2, 2.0, (5.2, 2.0)),
    ("Net income", "Net income ($5.2 million this quarter) was $2.0 million last year", 5.2, 2.0, (5.2, 2.0)),
    ("Purchases of equipment", "Purchases of equipment were $(5.2) million compared to $(2.0) million last year", 5.2, 2.0, (5.2, 2.0)),
])
def test_a_profit_in_brackets_is_a_loss(name, quote, value, prior, kept):
    got = number("Results\n\n" + quote, quote, value, "R2", name=name, unit="USD" if "EPS" in name else "USD million", prior=prior)
    assert got is not None and (got["value"], got["prior"]) == kept


def test_a_figure_with_its_unit_in_the_brackets_is_a_remark():
    release = "Gross profit was $50.0 million (45.2%)"
    got = number("Results\n\n" + release, release, 45.2, "R2", name="Gross margin", unit="%")
    assert got is not None and got["value"] == 45.2
    release = "Operating margin was (5.2)% compared to (3.1)% last year"
    got = number("Results\n\n" + release, release, 5.2, "R2", name="Operating margin", unit="%", prior=3.1)
    assert got is not None and (got["value"], got["prior"]) == (-5.2, -3.1), "the unit behind the brackets: a loss"
    release = "Net income was $104 million ($0.52)"
    got = number("Results\n\n" + release, release, 0.52, "R2", name="Diluted EPS")
    assert got is not None and got["value"] == 0.52
    release = "Net income was between $(26) million and $(22) million"
    got = number("Results\n\n" + release, release, 22, "R2", name="Net income", unit="USD million", value_high=26)
    assert got is not None and (got["value"], got["value_high"]) == (-26, -22)


def test_a_guided_loss_in_brackets_keeps_its_side_and_order():
    def guided(quote: str, low: float, high: float) -> list[tuple]:
        return [(g["low"], g["high"]) for g in check(said=quote, guide=[
            {"metric": "Adjusted EBITDA", "period": "FY2026", "unit": "USD million", "low": low, "high": high, "source": "T0", "quote": quote}])["guide"]]
    assert guided("We expect Adjusted EBITDA of $(26) million to $(22) million.", 26, 22) == [(-26, -22)]
    assert guided("We expect Adjusted EBITDA of $(26) million to $(22) million.", 22, 26) == [(-26, -22)]
    assert guided("We expect Adjusted EBITDA of $(2) million to $2 million.", -2, 2) == [(-2, 2)], "the figure stands on both sides"


@pytest.mark.parametrize(("quote", "change"), [
    ("Revenue was $100 million, higher by 8% year over year", 8), ("Revenue was $100 million, lower by 8% year over year", -8),
    ("Revenue was $100 million, an increase of 8% from the year-earlier quarter", 8),
    ("Revenue was $100 million, higher by 8% from the second quarter", None),
])
def test_a_change_from_the_year_earlier_quarter_keeps_its_sign(quote, change):
    got = number("Results\n\n" + quote, quote, 100, "R2", name="Revenue", unit="USD million", change=8, change_unit="%")
    assert got is not None and got["change"] == change


def test_a_parts_guide_does_not_turn_the_companys():
    assert direction("mixed", ("revenue", "company", "better"), ("Imbruvica: sales", "part", "worse")) == "raise"
    assert direction("cut", ("UK sales", "part", "worse")) == "cut", "no company figure moved"


def test_a_dearer_cost_line_or_more_capital_spending_alone_is_no_direction():
    assert direction("cut", ("total operating expenses", "company", "worse"), ("capital expenditures", "company", "worse")) == ""
    assert direction("mixed", ("revenue", "company", "better"), ("operating expenses", "company", "worse"), ("tax rate", "company", "worse")) == "raise"


def test_a_change_the_text_does_not_tell_is_none():
    got = check(said="We expect Q4 sales of $5 billion.", guide_direction={
        "moves": [{"metric": "sales", "of": "company", "was": "", "now": "$5 billion", "for_company": "better"}],
        "value": "mixed", "source": "T0", "quote": "We expect Q4 sales of $5 billion."})
    assert got["guide_direction"]["value"] == "", "a new quarter's guide stands against no earlier one"


def test_a_margins_spread_in_basis_points_and_words_from_two_places_stay():
    said = "Gross margin is expected to be 40.5%, plus or minus 100 basis points. We expect a minor fluctuation in profitability, still within a healthy range."
    row = {"period": "Q4", "source": "T0", "low": None, "high": None}
    got = check(said=said, guide=[
        {**row, "metric": "gross margin", "low": 39.5, "high": 41.5, "unit": "%", "spread": 100, "spread_unit": "bp",
         "quote": "Gross margin is expected to be 40.5%, plus or minus 100 basis points"},
        {**row, "metric": "profitability", "words": "minor fluctuation; within a healthy range",
         "quote": "We expect a minor fluctuation in profitability, still within a healthy range"},
        {**row, "metric": "profitability", "words": "minor fluctuation; strong", "quote": "We expect a minor fluctuation in profitability"}])["guide"]
    assert [(g["low"], g["high"], g["spread"], g["spread_unit"]) for g in got] == [(40.5, 40.5, 100, "bp"), (None, None, None, "")]


def test_a_row_under_its_tables_heads_or_heading_is_one_row():
    heads = "\n\n".join(["GAAP", "Q1FY27 Q4FY26 Q1FY26 Q/Q Y/Y", "Revenue", "$4,381 $3,747 $2,818 +17% +55%", "Gross Margin 57.8% 54.1% 43.5% +370 bps +1430 bps",
                         "Operating Income $2,046 $1,563 $792 +31% +158%"])
    got = number(heads, "Revenue $4,381 $3,747 $2,818 +17% +55%", 4381, "R4", name="revenue", unit="USD million", prior=2818, change=55, change_unit="%")
    assert got is not None and (got["source"], got["value"], got["prior"], got["change"]) == ("R3", 4381, 2818, 55)
    guide = "\n\n".join(["2026 Non-GAAP 1,2 Line-Item Guidance", "Gross Margin % ~69% - 70% No change", "Operating Expenses 3", "~$16.5 billion No change",
                         "Effective tax rate ~18% No change", "Fourth Quarter 2026 Guidance", "Net Daily Production (Bcfe/d)", "4.3",
                         "Realized Price ($/Mcf)", "($0.15) to ($0.25)"])
    row = {"period": "FY2026", "basis": "unspecified", "currency": ""}
    kept = check(guide, guide=[{**row, "metric": "operating expenses", "unit": "USD billion", "low": 16.5, "high": 16.5, "source": "R4",
                                "quote": "Operating Expenses 3 ~$16.5 billion No change"},
                               {**row, "metric": "net daily production", "unit": "Bcfe/d", "low": 4.3, "high": 4.3, "source": "R8",
                                "quote": "Net Daily Production (Bcfe/d) 4.3"}])["guide"]
    assert [(g["low"], g["basis"]) for g in kept] == [(16.5, "adjusted"), (4.3, "unspecified")]
    both = "\n\n".join(["2026 Non-GAAP Guidance", "Operating margin 21% to 22%", "2026 GAAP Guidance", "Operating margin 15% to 16%"])
    margin = check(both, guide=[{**row, "metric": "operating margin", "unit": "%", "low": low, "high": low + 1, "source": source,
                                 "quote": f"Operating margin {low}% to {low + 1}%"} for source, low in (("R2", 21), ("R4", 15))])["guide"]
    assert [g["basis"] for g in margin] == ["adjusted", "unspecified"]
    stack = "\n\n".join(["Total assets", "Net income", "$ 976", "$ 1,025", "$ 12", "$ 15"])
    assert number(stack, "Net income $ 976 $ 1,025", 976, "R2", name="net income") is None, "the figures below two labels are the first one's"
    stack = "\n\n".join(["Total assets", "Net income", "$ 976", "$ 12", "Total liabilities $ 512 $ 498"])
    assert number(stack, "Net income $ 976", 976, "R2", name="net income") is None


def test_a_tables_figure_beside_the_sentences_rounded_one_takes_the_sentences():
    text = "Net sales increased 1.0% to $1,602 million in the third quarter."
    got = number(text, text, 1602.1, "R1", name="net sales", unit="USD million", prior=1585.6)
    other = number(text, text, 1604.1, "R1", name="net sales", unit="USD million")
    assert got is not None and (got["value"], got["prior"]) == (1602, None) and other is None
    for text, value in (("Net sales in fiscal 2026 rose 4%.", 2026.3), ("Margin improved 150 basis points on net sales growth of 3%.", 150.2),
                        ("Net sales rose as units shipped rose to 1,602 thousand.", 1602.1)):
        assert number(text, text, value, "R1", name="net sales", unit="USD million") is None


def test_what_may_go_wrong_is_no_risk_when_its_words_say_only_that_nobody_knows():
    kept = ("Volatile commodity prices will pressure margins.", "Beyond normal seasonality, demand is weakening.", "Customers are delaying orders longer than they typically do.",
            "October tonnage is below normal seasonality.", "We have not yet seen the typical seasonal improvement in volumes.", "Freight will be a 50 basis point hit to margin.",
            "The merger is subject to regulatory approval and a delay would cost us $50 million.",
            "We expect lower interest income as rates fall.", "Tariff costs will not ease before June.")
    left = ("The rate could be higher or lower next quarter.", "Rent spreads can be volatile when leases slip.", "Q4 is our toughest quarter.", "The used car market typically softens in Q4.",
            "We can offer no assurance on the sale, which may be delayed.", "If we fall behind, our share drops.", "We see no risk to the timeline.", "We expect lower costs next year.")
    said = " ".join(kept + left)
    risk = lambda t, k: {"risk": t, "told_as": k, "source": "T0", "quote": t}
    got = {t: check(said=said, risks=[risk(t, "may_go_wrong")]) for t in kept + left}
    assert [t for t, g in got.items() if g["risks"]] == list(kept)
    assert {g["dropped"][0]["why"] for g in got.values() if not g["risks"]} == {"told_as: a caution"}
    assert all(check(said=said, risks=[risk(t, "going_wrong")])["risks"] for t in left)
    aside = {**risk("a maturity wall in a different market", "may_go_wrong"), "quote": "The maturity wall may bring stress, though spreads can be volatile."}
    assert check(said=aside["quote"], risks=[aside])["risks"]        # a caution beside the risk, in the quote alone, drops nothing


def test_what_the_model_itself_calls_no_reason_no_risk_or_answered_is_left_out():
    said = "Sales grew on strong growth in cloud. We raised prices in May. Costs may rise next year. We will open Ohio by June."
    grew, may, plan = "Sales grew on strong growth in cloud", "Costs may rise next year", "We will open Ohio by June"
    asked = {"topic": "rate", "label": "unclear", "question_source": "T1", "question_quote": "What will the rate be?",
             "answer_source": "T2", "answer_quote": "Stay tuned."}
    got = check(said=said,
                cause=[{"subject": "sales", "direction": "up", "reason": "growth in cloud", "kind": k, "source": "T0", "quote": grew} for k in ("parts", "praise", "mix")],
                risks=[{"risk": "costs may rise", "told_as": k, "source": "T0", "quote": may} for k in ("no_concern", "asked_only", "usual", "own rule", "if_only", "open", "may_go_wrong", "")],
                unanswered=[*({**asked, "settled": k} for k in ("yes", "no")), *({**asked, "settled": "partly", "label": k} for k in ("range_only", "unclear"))],
                promises=[{"promise": "open Ohio", "due": "June", "kind": k, "source": "T0", "quote": plan} for k in ("figure", "other_party", "action")])
    assert {f: len(got[f]) for f in ("cause", "risks", "unanswered", "promises")} == {"cause": 1, "risks": 2, "unanswered": 1, "promises": 1}
    assert got["unanswered"][0]["settled"] == "no"          # stored: a card may show only what was not answered at all
    assert {d["why"] for d in got["dropped"]} == {"kind: parts", "kind: praise", "told_as: no_concern", "told_as: asked_only", "told_as: usual", "told_as: own_rule",
                                                  "told_as: if_only", "told_as: open", "settled: yes", "settled: a range", "settled: nothing named",
                                                  "kind: figure", "kind: other_party"}


def test_a_split_by_parts_is_the_reason_only_when_there_is_no_other():
    said = "Costs rose on higher clinical expenses. Sales grew 5% on growth in segment X. Sales grew because hospitals bought more."
    split = {"subject": "sales", "direction": "up", "reason": "growth in segment X", "source": "T0", "kind": "parts",
             "quote": "Sales grew 5% on growth in segment X."}
    real = {"subject": "sales", "direction": "up", "reason": "hospitals bought more", "source": "T0", "kind": "demand",
            "quote": "Sales grew because hospitals bought more."}
    assert [c["reason"] for c in check(said=said, cause=[split])["cause"]] == ["growth in segment X"]
    assert [c["reason"] for c in check(said=said, cause=[split, real])["cause"]] == ["hospitals bought more"]
    assert check(said=said, cause=[{**split, "kind": "praise"}])["cause"] == []


def test_a_past_quarters_hit_with_nothing_ahead_is_no_risk():
    said = "The storm cost us 1% of sales in the quarter. Freight costs will weigh on margin next year."
    row = {"source": "T0", "told_as": "going_wrong", "new": True}
    got = check(said=said, risks=[
        {**row, "risk": "the storm cost 1% of sales", "quote": "The storm cost us 1% of sales in the quarter.", "ahead": "nothing said"},
        {**row, "risk": "freight costs will weigh on margin", "quote": "Freight costs will weigh on margin next year.", "ahead": "lower margin"}])["risks"]
    assert [r["risk"] for r in got] == ["freight costs will weigh on margin"]


@pytest.mark.parametrize(("reason", "kind", "kept"), [
    ("volume as well as 230 basis points of price", "parts", False),
    ("lower sales volumes, partially offset by higher average selling prices, both across all product categories", "volume", False),
    ("higher prices, partially offset by lower volumes", "price", True),            # an oil producer's price is a reason
    ("lower sales volumes", "volume", True),
    ("higher volumes as two new plants opened, and higher prices", "volume", True),
])
def test_a_split_into_volume_and_price_is_no_reason(reason, kind, kept):
    said = f"Sales moved on {reason}."
    got = check(said=said, cause=[{"subject": "sales", "direction": "up", "reason": reason, "kind": kind, "source": "T0", "quote": said}])
    assert bool(got["cause"]) is kept
    assert kept or [d["why"] for d in got["dropped"]] in (["a split into volume and price"], ["kind: parts"])


def test_one_small_line_does_not_turn_a_guide_that_stands():
    said = "We reaffirm our guidance, with free cash flow now at $350 million or more."
    move = {"metric": "Free cash flow", "of": "company", "was": "$345 million", "now": "$350 million", "for_company": "better"}
    guide = [{"metric": "Free cash flow", "period": "FY2026", "low": 350, "unit": "USD million", "source": "T0", "quote": said}]

    def value(said_value, moves):
        return check(said=said, guide=guide, guide_direction={"moves": moves, "value": said_value, "source": "T0", "quote": said})["guide_direction"]["value"]
    assert value("reaffirm", [move]) == "reaffirm"
    assert value("mixed", [move]) == ""                      # one line moved, and the model saw more than a raise
    assert value("raise", [move]) == "raise"


def test_a_reply_that_python_cannot_read_is_unusable_and_raises_nothing():
    for raw in ('{"guide": [], "key_numbers": [{"value": ' + "1" * 5000 + "}]}", "[" * 100000):      # too many digits, too deep
        assert cr.parse(raw) is None


def test_a_number_too_large_or_a_field_that_is_no_list_costs_only_itself():
    said = "Costs may rise next year."
    huge = {"name": "sales", "value": 10 ** 400, "source": "T0", "quote": said}
    got = check(said=said, cause="nothing said", key_numbers=[huge],
                risks=[{"risk": "costs may rise", "told_as": "may_go_wrong", "source": "T0", "quote": said}])
    assert len(got["risks"]) == 1 and (got["cause"], got["key_numbers"]) == ([], [])
    assert {d["why"] for d in got["dropped"]} == {"a number is not a number", "not a list"}


def test_a_quote_put_together_from_scraps_is_nobodys_words():
    text = "Revenue increased 12% in the quarter. Volume fell 3% on weather. EPS was up from a year ago."
    assert not cr.quoted("Revenue ... fell 3%", text, True)
    assert cr.quoted("Revenue increased 12% ... EPS was up from a year ago", text, True)


def test_a_quarters_name_is_no_amount():
    assert not cr.numbers_written([2], "Orders grew 5% from Q2")
    assert cr.numbers_written([2, 5], "Orders of $2 billion grew 5% from Q2") and cr.numbers_written([2015], "sales of $2015 million")


def test_a_result_better_than_expected_is_a_result():
    quote = "Revenue came in better than expected at $5.2 billion, up 9% year over year."
    got = check(said=quote, key_numbers=[{"name": "Revenue", "period": "quarter", "unit": "USD billion", "value": 5.2, "change": 9,
                                          "change_unit": "%", "source": "T0", "quote": quote}])
    assert [k["value"] for k in got["key_numbers"]] == [5.2]
    ahead = "Revenue is expected at $5.2 billion."
    assert not check(said=ahead, key_numbers=[{"name": "Revenue", "period": "quarter", "unit": "USD billion", "value": 5.2,
                                               "source": "T0", "quote": ahead}])["key_numbers"]


@pytest.mark.parametrize(("text", "kept"), [
    ("Customers may shift to lower cost alternatives, cutting volume", True),
    ("Largest customer will not renew: no impact this year but a $300 million hit to 2027 sales", True),
    ("Some volatility in orders will reduce utilization", True),
    ("Tariffs may bring no impact this year", False),
    ("Results can be volatile", False),
])
def test_a_harm_beside_a_cautions_words_stays_a_risk(text, kept):
    got = check(said=f"{text}.", risks=[{"risk": text, "told_as": "may_go_wrong", "ahead": "lower sales", "source": "T0", "quote": text}])
    assert bool(got["risks"]) is kept


def test_what_its_own_label_left_out_is_not_counted_as_unsupported():
    said = "Costs may rise next year."
    row = {"risk": "costs may rise", "source": "T0", "quote": said}
    got = check(said=said, risks=[{**row, "told_as": "usual"}, {**row, "told_as": "over"}, {**row, "told_as": "going_wrong", "quote": "Costs exploded."}])
    assert len(got["dropped"]) == 3 and got["checked"]["dropped"] == 1


def test_a_risk_that_goes_on_is_new_only_with_a_recent_start():
    said = "We will continue to expense most of these costs in Q4. As we previously said, we will continue to pay tariffs."
    first, second = said.split(". ", 1)
    row = {"risk": "costs", "told_as": "going_wrong", "ahead": "costs in Q4", "new": True, "source": "T0", "quote": first}
    got = check(said=said, risks=[{**row, "since": "first told now"}, row, {**row, "quote": second, "since": "this quarter"}])["risks"]
    assert [r["new"] for r in got] == [True, False, False]
    assert all("since" not in r for r in got)


def guide(quote: str, **item) -> dict | None:
    got = check(said=quote, guide=[{"metric": "sales", "period": "FY2026", "unit": "%", "source": "T0", "quote": quote, **item}])["guide"]
    return got[0] if got else None


@pytest.mark.parametrize(("quote", "metric", "low", "unit", "says"), [
    ("Sales are expected to approximate 3.0 billion pounds of copper for the year.", "copper sales", 3.0, "USD billion", "billion pounds"),
    ("We see a path to be a 4.5-billion-to-5-billion-pound-a-year copper producer.", "copper production", 4.5, "USD billion", "billion pounds"),
    ("Our production volume will reach approximately 730 million gallons annually.", "volume", 730, "USD million gallons", "million gallons"),
    ("We expect Q4 fully diluted share count of 5.44 billion.", "fully diluted share count", 5.44, "USD billion", "billion shares"),
    ("Output will be 900,000 metric tons.", "output", 900000, "USD", "tons"),
])
def test_what_a_company_weighs_or_counts_is_no_money(quote, metric, low, unit, says):
    """FCX, ANDE and INTC, 28 Dec 2026: seven copper guides stood on the card as "3 USD billion"."""
    got = guide(quote, metric=metric, low=low, high=low, unit=unit)
    assert got is not None and (got["low"], got["unit"]) == (low, says)
    for quote, low, unit in (("We expect copper sales of $3.0 billion on 700 million pounds.", 3.0, "USD billion"),
                             ("Costs are expected to average $1.90 per pound of copper.", 1.9, "USD per pound"),
                             ("Output of 500 million barrels and sales of 500 million.", 500, "USD million"),
                             ("We expect revenue of 900 million pounds.", 900, "GBP million")):
        assert guide(quote, metric="sales", low=low, high=low, unit=unit)["unit"] == unit


def test_a_counted_range_and_its_spread_lose_the_money_unit():
    got = guide("Volume will be 3 million to 3.2 million tons.", metric="volume", low=3, high=3.2, unit="USD million")
    assert (got["low"], got["high"], got["unit"]) == (3, 3.2, "million tons")
    got = guide("Volume will be 3 million tons, plus or minus 0.2 million tons.", metric="volume", low=2.8, high=3.2, unit="USD million")
    assert (got["low"], got["spread"], got["unit"], got["spread_unit"]) == (3, 0.2, "million tons", "million tons")


@pytest.mark.parametrize(("quote", "low", "high", "words", "says"), [
    ("CES now expects revenue growth of low 20s, up from our prior guide of ~20%.", 20, 20, "low 20s", "low 20s"),
    ("DPT continues to expect revenue growth of low double digits.", 10, 10, "low double digits", "low double digits"),
    ("Growth should be high single digits for next year.", 7, 9, "", "high single digits"),
    ("Growth will be in the high 30s to the low 40s.", 38, 42, "", "high 30s to the low 40s"),
    ("We expect high single to low double digit growth.", 8, 12, "", "high single to low double digit"),
])
def test_a_level_told_in_words_is_shown_in_words(quote, low, high, words, says):
    """GE, 28 Dec 2026: "low 20s" stood on the card as 20 %, and five guides in words were dropped."""
    got = guide(quote, low=low, high=high, words=words)
    assert got is not None and (got["low"], got["high"], got["words"]) == (None, None, says)


    for quote, low, high in (("We expect high single-digit growth, about 8% for the year.", 8, 8),
                             ("We expect revenue growth in the low 20s to 25%.", 20, 25),
                             ("Growth will be in the low 20s and constant currency growth will be 20%.", 20, 20),
                             ("Margin will be in the low 40s in the first half and 40% for the year.", 40, 40),
                             ("Revenue from subscriptions will grow 30%, while total revenue grows in the low 30s.", 30, 30),
                             ("Compared to last year we expect margin of 40% and in the low 40s excluding tariffs.", 40, 40),
                             ("We expect margin to range from the low 20s to 25%.", 20, 25)):
        got = guide(quote, low=low, high=high)
        assert (got["low"], got["high"], got["words"]) == (low, high, ""), "the company's own figure"
    assert guide("We expect growth in the high teens to 20%.", low=18, high=20) is None, "one end is the model's, one the company's"
    assert guide("Free cash flow will follow EBITDA, which grows high single digits.", low=3.2, high=3.2, unit="USD billion") is None
    assert guide("Sales will grow low double digits and EPS high single digits.", metric="EPS growth", low=7, high=9) is None, "which of the two"
    assert guide("Operating margin will improve as revenue grows low double digits.", metric="operating margin", low=12, high=12) is None
    assert guide("A tax rate in line with last year and organic growth in the mid single digits.", metric="tax rate", low=21, high=21) is None
