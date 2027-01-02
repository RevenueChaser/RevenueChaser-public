"""Right information the check took off in the 30 answers read against their calls (#3481), and the near cases that stay off."""
from __future__ import annotations

import json

import pytest

from revenuechaser.module_news import call_card
from revenuechaser.rcdata import call_read as cr
from revenuechaser.rcdata import call_second

VERSUS = "Net sales of $333.3 million versus $369.0 million"
FELL = "Net sales were $333.3 million, a decrease of 9.7%"
YEARS = "September 30, 2026 September 30, 2025"
ROW = "Net sales $ 333,305 $ 369,041"
TABLE = (VERSUS, FELL, "Three months ended", YEARS, ROW)


def turn(title: str, speaker: str, content: str) -> dict:
    return {"quarter": "2026Q3", "speaker": speaker, "title": title, "content": content}


def check(release: str = "ACME reports.", turns: tuple = (), **fields) -> dict:
    message = cr.build_user("ACME", "2026Q3", [turn("Operator", "Operator", "Welcome."), *turns], {"text": release})
    return cr.check(cr.parse(json.dumps({"guide": [], **fields})), message)


def said(text: str, **fields) -> dict:
    return check(turns=(turn("CEO", "Ann: CEO", text),), **fields)


def why(got: dict) -> list[str]:
    return [d["why"] for d in got["dropped"]]


@pytest.mark.parametrize(("lines", "source", "item", "stored"), [
    (TABLE, "R1", {"prior": 369.0, "change": -9.7}, (369.0, -9.7, "R5")),
    (TABLE, "R1", {"prior": 369.0, "change": -12}, (369.0, None, "R5")),                # the two figures do not work out to it
    (TABLE, "R1", {"prior": 350.0, "change": None}, (None, None, None)),                # no row has it
    (TABLE, "R2", {"prior": None, "change": 9.7}, (None, -9.7, "R5")),                  # the sign is the two figures'
    (TABLE, "R2", {"prior": None, "change": -12}, (None, None, None)),
    ((*TABLE[:3], "September 30, 2026 June 30, 2026", ROW), "R1", {"prior": 369.0, "change": -9.7}, (None, None, None)),  # the quarter before
    ((*TABLE[:2], ROW), "R1", {"prior": 369.0, "change": -9.7}, (None, None, None)),    # no heading says which year
])
def test_last_years_figure_comes_back_when_the_releases_table_proves_it(lines, source, item, stored):
    row = {"name": "net sales", "unit": "USD million", "period": "quarter", "change_unit": "%", "value": 333.3, "source": source,
           "quote": {"R1": VERSUS, "R2": FELL}[source], **item}
    got = check("\n".join(lines), key_numbers=[row])["key_numbers"][0]
    assert (got["prior"], got["change"], got.get("compared_at")) == stored


def test_the_place_that_proves_it_is_named_and_shown():
    row = {"name": "net sales", "unit": "USD million", "period": "quarter", "value": 333.3, "prior": 369.0, "source": "R1", "quote": VERSUS}
    got = check("\n".join(TABLE), key_numbers=[row])
    assert got["key_numbers"][0]["compared_quote"] == ROW
    assert [(c["src"], c["quote"]) for c in call_card._number_rows(got)[0]["cites"]] == [("R1", VERSUS), ("R5", ROW)]


@pytest.mark.parametrize(("quote", "item", "row"), [
    # another number's row with the same figures
    ("Operating margin was 12.5%, compared with 11.3%", {"name": "operating margin", "unit": "%", "value": 12.5, "prior": 11.3}, "Marketing expense $ 12,480 $ 11,320"),
    ("Operating margin was 12.5%, compared with 11.3%", {"name": "operating margin", "unit": "%", "value": 12.5, "prior": 11.3}, "Gross margin 12.5% 11.3%"),
    ("Diluted EPS was $1.22, compared with $1.05", {"name": "diluted EPS", "unit": "USD", "value": 1.22, "prior": 1.05}, "Interest expense $ 1,220 $ 1,050"),
    ("Net charge-off rate was 1.25%, compared with 1.13%", {"name": "net charge-off rate", "unit": "%", "value": 1.25, "prior": 1.13},
     "Diluted earnings per share were $1.25, compared to $1.13 in the third quarter of 2025."),
    # a neighbour's row, or the other basis, whose own words the number's name has not
    ("Net income of $1.2 billion versus $1.1 billion", {"name": "net income", "unit": "USD billion", "value": 1.2, "prior": 1.1}, "Operating income $ 1,180 $ 1,120"),
    ("Revenue of $1.2 billion versus $1.1 billion", {"name": "revenue", "unit": "USD billion", "value": 1.2, "prior": 1.1}, "Cost of revenue $ 1,180 $ 1,120"),
    ("Adjusted net income of $1.2 billion versus $1.1 billion", {"name": "adjusted net income", "unit": "USD billion", "value": 1.2, "prior": 1.1},
     "GAAP net income $ 1,180 $ 1,120"),
    ("Net income of $1.2 billion versus $1.1 billion", {"name": "net income", "unit": "USD billion", "value": 1.2, "prior": 1.1}, "Adjusted net income $ 1,180 $ 1,120"),
    ("GAAP net income was $1.2 billion versus $1.1 billion, and non-GAAP net income rose", {"name": "GAAP net income", "unit": "USD billion", "value": 1.2, "prior": 1.1},
     "Non\u2011GAAP net income $ 1,180 $ 1,120"),
    # the quote itself compares with the quarter before
    ("Free cash flow was $1.25 billion, up from $1.13 billion in the second quarter of 2026",
     {"name": "free cash flow", "unit": "USD billion", "value": 1.25, "prior": 1.13}, "Free cash flow $ 1,249 $ 1,131"),
])
def test_another_numbers_row_or_another_quarter_proves_nothing(quote, item, row):
    got = check("\n".join((quote, "Three months ended", YEARS, row)), key_numbers=[{"period": "quarter", "source": "R1", "quote": quote, **item}])["key_numbers"][0]
    assert got["prior"] is None and "compared_at" not in got


@pytest.mark.parametrize(("prior", "then", "stored"), [(1.1, "1,060", (1.1, None, "R5")), (1.1, "990", (None, None, None)), (None, "1,060", (None, None, None))])
def test_the_row_with_the_fewest_other_words_is_the_numbers_own(prior, then, stored):
    quote = "Revenue was $1.2 billion, up 5% at constant currency"
    rows = (quote, "Three months ended", YEARS, "Product revenue $ 1,180 $ 1,120", f"Total revenue $ 1,240 $ {then}")
    item = {"name": "revenue", "unit": "USD billion", "period": "quarter", "value": 1.2, "prior": prior, "change": 5, "change_unit": "%", "source": "R1", "quote": quote}
    got = check("\n".join(rows), key_numbers=[item])["key_numbers"][0]
    assert (got["prior"], got["change"], got.get("compared_at")) == stored


@pytest.mark.parametrize(("quote", "now", "then", "change", "row", "stored"), [
    ("Free cash flow of $1.2 billion versus $1.1 billion", 1.2, 1.1, 15, "Free cash flow $ 1,180 $ 1,120", None),            # nobody says 15
    ("Free cash flow of $1.2 billion versus $1.1 billion", 1.2, 1.1, 5, "Free cash flow $ 1,180 $ 1,120", 5),
    ("Free cash flow of $17.1 billion versus $16.3 billion, up 6 percent at constant currency", 17.1, 16.3, 6, "Free cash flow $ 17,103 $ 16,331", None),
])
def test_a_change_comes_back_only_when_the_figures_work_out_to_it(quote, now, then, change, row, stored):
    item = {"name": "free cash flow", "unit": "USD billion", "period": "quarter", "value": now, "prior": then, "change": change, "change_unit": "%",
            "source": "R1", "quote": quote}
    got = check("\n".join((quote, "Three months ended", YEARS, row)), key_numbers=[item])["key_numbers"][0]
    assert (got["prior"], got["change"]) == (then, stored)


@pytest.mark.parametrize(("quote", "direction", "stored"), [
    ("The increase in operating income resulted from lower costs.", "up", "up"),
    ("The decrease in gross margin was driven by higher memory costs.", "down", "down"),
    ("The decrease in gross margin was driven by higher memory costs.", "up", ""),
    ("Costs were higher and sales were lower because of the strike.", "up", ""),
    ("Higher volumes were more than offset by lower prices.", "up", ""),
    ("Advisory revenue was up 5.8% on higher assets, partially offset by a lower fee rate.", "up", "up"),
    ("Revenue did not increase due to lower pricing.", "up", ""),
])
def test_the_direction_is_read_before_the_reason(quote, direction, stored):
    got = said(quote, cause=[{"subject": "operating income", "direction": direction, "reason": "costs", "source": "T1", "quote": quote}])
    assert got["cause"][0]["direction"] == stored


def test_only_a_denial_of_the_move_itself_takes_the_direction_away():
    """#3512: "did not increase" gave ``up``."""
    for quote, stored in (
            ("Revenue did not increase because of the strike.", ""),
            ("Margins never declined, thanks to our pricing.", ""),
            ("There was no material growth in revenue because of the strike.", ""),
            ("Revenue did not increase due to lower pricing.", ""),
            ("We grew revenue 10% with no increase in headcount.", "up"),
            ("Revenue not only increased but accelerated, driven by cloud.", "up"),
            ("Revenue increased because we did not lose a customer.", "up"),
            ("Revenue grew 8%, which does not include the acquisition.", "up"),
            ("We have no debt and margins improved because of mix.", "up"),
            ("We have no debt and grew 10% because of mix.", "up"),
            ("There was no 10% growth due to FX.", ""),
            ("Margins never declined despite increased costs, due to pricing.", ""),
            ("Margins did not increase despite lower costs, due to pricing.", ""),
            ("Margins never declined even though costs increased, due to pricing.", ""),
            ("Revenue did not grow while costs increased, due to FX.", ""),
            ("Margins did not improve as costs rose due to tariffs.", ""),
            ("Revenue increased 5%, not only because of price but also volume.", "up")):
        assert cr._one_way(quote) == stored, quote


def test_a_reason_the_second_look_confirmed_stays_shown_when_its_direction_comes_back():
    quote = "The increase in operating income resulted from lower costs."
    first = said(quote, cause=[{"subject": "operating income", "direction": "up", "reason": "costs", "source": "T1", "quote": quote}])
    look = {"direction": "", "reasons": [{"subject": "operating income ", "reason": "costs", "quote": quote, "verdict": call_second.KEEPS}]}
    assert [c["direction"] for c in call_second.settle(first, look)["cause"]] == ["up"]
    look["reasons"][0]["subject"] = "operating income down"
    assert call_second.settle(first, look)["cause"] == [], "confirmed the other way round is not confirmed"


def test_the_companys_own_deal_is_its_promise_and_a_customers_plan_is_not():
    deal = "We expect the Ultralife acquisition to close in the first quarter of 2027, subject to regulatory approvals."
    plant = "A customer plans to open its new plant in the first quarter of 2027."
    got = said(f"{deal} {plant}", promises=[
        {"promise": p, "due": "first quarter of 2027", "kind": "other_party", "source": "T1", "quote": q}
        for p, q in (("Ultralife acquisition expected to close", deal), ("customer opens its plant", plant))])
    assert [p["promise"] for p in got["promises"]] == ["Ultralife acquisition expected to close"] and why(got) == ["kind: other_party"]


@pytest.mark.parametrize("quote", [
    "Our largest customer has said its AI investment will be close to $80 billion in 2027.",
    "The merger of our two largest competitors is expected to close in 2027.",
    "We understand that Dana expects its divestiture to close in 2027.",
    "The government expects to complete the spectrum sale in 2027.",
])
def test_another_partys_deal_is_no_promise(quote):
    got = said(quote, promises=[{"promise": "the plan", "due": "2027", "kind": "other_party", "source": "T1", "quote": quote}])
    assert got["promises"] == [] and why(got) == ["kind: other_party"]


@pytest.mark.parametrize(("quote", "change"), [
    ("Congrats on the great quarter. I heard Tony is the new CFO.", "appointment"),
    ("Congrats on the strong cash position. I heard Tony is the new CFO.", "appointment"),
    ("Congratulations on the results, and will Tony stay on as CFO through 2027?", "appointment"),
    ("On the first call this year you said Tony would be CFO.", "appointment"),
    ("Congratulations on your role, and good luck to Tony who leaves as CFO.", "departure"),
])
def test_a_greeting_for_something_else_names_no_officer(quote, change):
    got = check(turns=(turn("Analyst", "Bob Lee", quote),),
                management_change=[{"role": "CFO", "change": change, "person": "Tony", "source": "T1", "quote": quote}])
    assert got["management_change"] == [] and why(got) == ["source is analyst"]


def test_an_analyst_who_congratulates_an_officer_names_a_change_and_a_rumour_does_not():
    hello, rumour = "Congratulations, Tony, on your CFO appointment.", "I heard Tony is leaving as your CFO."
    got = check(turns=(turn("Analyst", "Bob Lee", f"{hello} {rumour}"),), management_change=[
        {"role": "CFO", "change": "appointment", "person": "Tony", "source": "T1", "quote": q} for q in (hello, rumour)])
    assert [m["quote"] for m in got["management_change"]] == [hello] and why(got) == ["source is analyst"]


def test_a_risk_whose_figure_is_not_in_the_quote_is_told_by_the_quote():
    quote = "Channel inventory is likely to remain above our eight-week target while these conditions persist."
    long = "We see that demand in the channel is weak and " + "that the channel stays full and " * 6 + "that it will stay so."
    got = said(f"{quote} {long}", risks=[{"risk": "Channel inventory of 9.7 weeks stays above target", "new": True, "source": "T1", "quote": q}
                                         for q in (quote, long)])
    assert [r["risk"] for r in got["risks"]] == [quote], "a quote too long for a line is not cut to half a sentence"


def test_a_risk_told_by_its_quote_is_trouble_told_once_and_takes_a_free_place():
    weak, glad = "Demand in China is weak and may get worse.", "We are very pleased with how the team handled it."
    costs = [f"We see that {w} costs may rise." for w in ("steel", "labor", "freight", "energy", "copper")]
    row = {"new": True, "source": "T1"}
    got = said(f"{weak} {glad}", risks=[{**row, "risk": r, "quote": q} for r, q in (("Demand fell 12%", weak), ("Prices fell 5%", weak), ("Margins fell 3%", glad))])
    assert [r["risk"] for r in got["risks"]] == [weak] and sorted(why(got)) == ["a number is not in the quote", "told already"]
    full = said(" ".join([weak, *costs]), risks=[{**row, "risk": "Demand fell 12%", "quote": weak}, *({**row, "risk": q[12:-1], "quote": q} for q in costs)])
    assert [r["quote"] for r in full["risks"]] == costs and why(full) == [cr.OVER]


def test_a_risk_the_model_wrote_word_for_word_keeps_its_place():
    told = [f"{w} costs may rise next year." for w in ("Steel", "Labor", "Freight", "Energy", "Copper", "Water")]
    got = said(" ".join(told), risks=[{"risk": q if i == 0 else q[:-1], "new": True, "source": "T1", "quote": q} for i, q in enumerate(told)])
    assert [r["quote"] for r in got["risks"]] == told[:5]


@pytest.mark.parametrize("quote", ["We see no headwinds from tariffs.", "We saw the loss ratio improve across every line."])
def test_good_news_does_not_become_a_risk(quote):
    got = said(quote, risks=[{"risk": "tariffs cost 5%", "new": True, "source": "T1", "quote": quote}])
    assert got["risks"] == [] and why(got) == ["a number is not in the quote"]


def test_a_guide_whose_quote_is_too_long_for_a_line_is_not_cut_to_another_measure():
    quote = ("For the fourth quarter, given the current environment and our backlog, our non-GAAP EPS is expected to be in a range between $2.71 and $2.83 "
             "per diluted share for the period, while our GAAP EPS is expected to be $0.70 less.")
    got = said(quote, guide=[{"metric": "GAAP EPS", "period": "Q4", "action": "initiated", "words": "$0.70 less than non-GAAP EPS", "source": "T1", "quote": quote}])
    assert got["guide"] == [] and why(got) == ["words not in the quote"]


def test_a_guide_in_words_that_retells_the_quote_takes_the_quotes_words():
    quote = "We are expecting significant growth for the memory business year over year."
    got = said(quote, guide=[{"metric": "memory revenue", "period": "FY2027", "action": "initiated", "words": w, "source": "T1", "quote": quote}
                             for w in ("significant year-over-year growth in the memory business", "the dividend doubles soon")])
    assert [g["words"] for g in got["guide"]] == [quote] and why(got) == ["words not in the quote"]


def test_a_tone_quote_cited_to_the_operator_is_found_in_the_officers_turn():
    quote = "Overall, we see accelerated growth and we are very confident."
    turns = (turn("CFO", "Tony CFO", quote), turn("Analyst", "Bob Lee", "Thanks."))
    got = check(turns=turns, tone_prepared={"value": "stronger", "quotes": [{"source": "T0", "quote": quote}]})["tone_prepared"]
    assert (got["value"], got["quotes"][0]["source"]) == ("stronger", "T1")
