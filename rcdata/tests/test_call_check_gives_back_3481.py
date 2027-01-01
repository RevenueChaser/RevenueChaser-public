"""Right information the check took off in the 30 answers read against their calls (#3481), and the near cases that stay off."""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr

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


@pytest.mark.parametrize(("quote", "direction", "stored"), [
    ("The increase in operating income resulted from lower costs.", "up", "up"),
    ("The decrease in gross margin was driven by higher memory costs.", "down", "down"),
    ("The decrease in gross margin was driven by higher memory costs.", "up", ""),
    ("Costs were higher and sales were lower because of the strike.", "up", ""),
])
def test_the_direction_is_read_before_the_reason(quote, direction, stored):
    got = said(quote, cause=[{"subject": "operating income", "direction": direction, "reason": "costs", "source": "T1", "quote": quote}])
    assert got["cause"][0]["direction"] == stored


def test_the_companys_own_deal_is_its_promise_and_a_customers_plan_is_not():
    deal = "We expect the Ultralife acquisition to close in the first quarter of 2027, subject to regulatory approvals."
    plant = "A customer plans to open its new plant in the first quarter of 2027."
    got = said(f"{deal} {plant}", promises=[
        {"promise": p, "due": "first quarter of 2027", "kind": "other_party", "source": "T1", "quote": q}
        for p, q in (("Ultralife acquisition expected to close", deal), ("customer opens its plant", plant))])
    assert [p["promise"] for p in got["promises"]] == ["Ultralife acquisition expected to close"] and why(got) == ["kind: other_party"]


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
