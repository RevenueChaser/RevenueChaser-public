"""``earnings.call-5`` (#2719): avo's questions in one reading, each item with its speaker, every rule in code."""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr


def turn(title: str, speaker: str, content: str) -> dict:
    return {"quarter": "2026Q2", "speaker": speaker, "title": title, "content": content}


TURNS = [
    turn("Operator", "Operator", "Welcome to the call."),
    turn("CEO", "Ann: CEO", "Demand grew because of our new plant in Ohio. A new tariff may cost us $30 million. "
                            "Competition stays a risk. We are very confident in the second half."),
    turn("Analyst", "Bob Lee", "That margin looks light against your peers. Why should we believe the second half?"),
    turn("CFO", "Cid CFO", "We see softer orders ahead. We will not put a number on it."),
    turn("Analyst", "Dee Fox", "How should we think about margins?"),
    turn("Analyst", "Dee Fox", "They will be close to last year, and demand is weaker."),       # the title is wrong
    turn("Analyst", "Eli Ray", "Thanks, great quarter."),
]
MESSAGE = cr.build_user("ACME", "2026Q2", TURNS, {"text": "ACME reports.\n\nRevenue was up."})


def read(**fields) -> dict:
    return cr.check(cr.parse(json.dumps({"guide": [], **fields})), MESSAGE)


def why(got: dict) -> list[str]:
    return [d["why"] for d in got["dropped"]]


def test_the_speaker_is_the_cited_turns_and_never_the_models():
    got = read(cause=[{"subject": "demand", "direction": "up", "reason": "the new plant", "speaker": "Somebody Else",
                       "source": "T1", "quote": "Demand grew because of our new plant in Ohio"},
                      {"subject": "revenue", "reason": "it was up", "source": "R2", "quote": "Revenue was up."},
                      {"subject": "x", "reason": "x", "source": "T3", "quote": "Cid CFO: We see softer orders"}])
    assert [(c.get("speaker"), c.get("role"), c["from"]) for c in got["cause"]] == [
        ("Ann CEO", "management", "call"), (None, None, "release")]
    assert why(got) == ["quote not in its source"], "a name is nobody's words"


def test_an_officer_keeps_the_post_and_the_quote_its_speaker():
    got = read(management_change=[{"role": "Chief Business Officer", "change": "departure", "person": "Jin", "source": "T1",
                                   "quote": "We are very confident in the second half."}])["management_change"][0]
    assert (got["role"], got["speaker"]) == ("Chief Business Officer", "Ann CEO")


def test_a_reason_takes_its_side_and_its_numbers_from_its_quote():
    base = {"subject": "demand", "source": "T1", "quote": "Demand grew because of our new plant in Ohio"}
    got = read(cause=[{**base, "direction": "up", "reason": "new plant"}, {**base, "direction": "down", "reason": "plant"},
                      {**base, "direction": "up", "reason": "a plant for $5 million"},
                      {**base, "direction": "up", "reason": "Q2 grew with the plant"}])
    assert [c["direction"] for c in got["cause"]] == ["up", "", "up"] and why(got) == ["a number is not in the quote"]


def test_a_risk_is_managements_and_new_is_true_or_nothing():
    got = read(risks=[{"risk": "a tariff of $30 million", "new": True, "source": "T1",
                       "quote": "A new tariff may cost us $30 million"},
                      {"risk": "competition", "new": "maybe", "source": "T1", "quote": "Competition stays a risk"},
                      {"risk": "margins", "source": "T2", "quote": "That margin looks light"}])
    assert [r["new"] for r in got["risks"]] == [True, False] and why(got) == ["source is analyst"]


def test_a_risk_the_quote_calls_known_is_not_new():
    quote = "A new tariff may cost us $30 million"
    risk = {"risk": "tariff", "new": True, "source": "T1", "quote": quote}
    assert [x["new"] for x in read(risks=[risk])["risks"]] == [True]
    turns = [{**TURNS[1], "content": "As we have discussed for several quarters, tariffs weigh on us"}]
    answer = cr.parse(json.dumps({"risks": [{**risk, "source": "T0", "quote": turns[0]["content"]}]}))
    assert [x["new"] for x in cr.check(answer, cr.build_user("ACME", "2026Q2", turns, None))["risks"]] == [False]


@pytest.mark.parametrize("risk, before, kept", [
    ("777-9 needs approval", "On the 777-9 program. ", "777-9 needs approval"), ("777-9 needs approval", "", None),
    ("cost of $500", "It cost $500. ", None), ("5 delays", "5 delays. ", None),                    # an amount is no name
    ("approval is needed; first flight by May 30th", "", "approval is needed"),                   # the quote's part stays
])
def test_a_risks_line_carries_the_quotes_numbers_and_a_products_name(risk, before, kept):
    quote = "We still need approval to begin the balance of the test program"
    answer = cr.parse(json.dumps({"risks": [{"risk": risk, "new": False, "source": "T0", "quote": quote}]}))
    got = cr.check(answer, cr.build_user("ACME", "2026Q2", [{**TURNS[1], "content": before + quote}], None))["risks"]
    assert [x["risk"] for x in got] == ([kept] if kept else [])


def test_no_guide_is_never_said_beside_guide_rows():
    guide = {"metric": "tariff cost", "period": "Q3", "low": 30, "high": 30, "unit": "USD million", "source": "T1",
             "quote": "A new tariff may cost us $30 million"}
    assert read(guide_direction={"value": "none"})["guide_direction"]["value"] == "none"
    assert read(guide=[guide], guide_direction={"value": "none"})["guide_direction"]["value"] == ""


def test_the_short_lists_keep_the_first_that_pass():
    row = {"name": "x", "value": 30, "unit": "USD million", "source": "T1", "quote": "A new tariff may cost us $30 million"}
    got = read(key_numbers=[{**row, "value": 31}, row, row, row, row])
    assert len(got["key_numbers"]) == cr.CAPS["key_numbers"] == 3
    assert why(got) == ["a number is not in the quote", cr.OVER] and got["checked"]["dropped"] == 1


def test_a_turn_the_provider_titled_wrong_counts_by_what_it_says_and_is_marked():
    q = {"topic": "margins", "label": "unclear", "question_source": "T4", "question_quote": "How should we think",
         "answer_source": "T5", "answer_quote": "close to last year"}
    assert read(unanswered=[q])["unanswered"] == []
    got = read(unanswered=[q], roles_differ=[
        {"source": "T5", "role": "management", "quote": "They will be close to last year"},
        {"source": "T4", "role": "management", "quote": "not said"}])["unanswered"][0]
    assert (got["question_speaker"], got["question_role"], got["answer_role"], got["answer_role_read"]) == (
        "Dee Fox", "analyst", "analyst", "management")
    assert "question_role_read" not in got, "a role with no words behind it is not taken"


def test_an_item_on_another_role_is_counted_and_an_unknown_label_is_unclear():
    q = {"topic": "margins", "label": "evasive", "question_source": "T4", "question_quote": "How should we think",
         "answer_source": "T5", "answer_quote": "close to last year"}
    role = {"source": "T5", "role": "management", "quote": "They will be close to last year"}
    got = read(unanswered=[q], roles_differ=[role],
               risks=[{"risk": "a tariff", "source": "T1", "quote": "A new tariff may cost us $30 million"}])
    assert got["unanswered"][0]["label"] == "unclear"
    assert got["checked"]["role_differs"] == 1 and [cr.role_differs(got[f][0]) for f in ("unanswered", "risks")] == [True, False]


def test_a_tone_stands_on_managements_words_of_its_own_part_of_the_call():
    ahead = {"source": "T1", "quote": "We are very confident in the second half"}
    answers = {"source": "T3", "quote": "We see softer orders ahead"}
    got = read(tone_prepared={"value": "stronger", "quotes": [ahead, answers, {"source": "T2", "quote": "peers"}]},
               tone_answers={"value": "weaker", "quotes": [answers]})
    assert got["qa_start"] == "T2"
    assert got["tone_prepared"] == {"value": "stronger", "quotes": [{**ahead, "speaker": "Ann CEO"}]}
    assert got["tone_answers"]["value"] == "weaker"
    assert why(got) == ["not in this part of the call", "source is analyst"]
    lost = read(tone_prepared={"value": "stronger", "quotes": [answers]}, tone_answers={"value": "not_stated"})
    assert lost["tone_prepared"] == {"value": "", "quotes": []}, "no quote left: unknown, which is not not_stated"
    assert lost["tone_answers"]["value"] == "not_stated"


def test_a_call_without_analysts_has_no_answers_to_judge():
    message = cr.build_user("ACME", "2026Q2", TURNS[:2], None)
    got = cr.check(cr.parse(json.dumps({"guide": [], "tone_answers": {"value": "stronger", "quotes": []}})), message)
    assert got["qa_start"] is None and got["tone_answers"] == {"value": "not_stated", "quotes": []}
