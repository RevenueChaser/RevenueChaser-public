"""#2719: what does not repeat in a quarter: the first question, the second look at each item, and what both agree on."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import date

import pytest

from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_read as cr, call_special as cs, read
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_special, questions, reads

from . import fund_fixture as fx

TURNS = [{"quarter": "2026Q3", "speaker": "Jane CFO", "title": "CFO",
          "content": "Welcome all. A refund of $3.5 million that will not repeat lifted our margin. Orders pulled into the quarter raised sales by 2%."},
         {"quarter": "2026Q3", "speaker": "Ann Lee", "title": "Analyst", "content": "So the refund was one-time?"}]
FIRST = cr.build_user("ACME", "2026Q3", TURNS, {"accession": "0001-26-1", "filing_date": "2026-10-28", "text": "ACME reports a record quarter"})
MESSAGE = cs.build_user(FIRST, date(2026, 9, 30), date(2026, 10, 28))
REFUND = {"what": "a refund", "when": "reported", "line": "cost", "moved": "down", "nature": "one_time", "amount": 3.5, "unit": "USD million",
          "source": "T0", "quote": "A refund of $3.5 million that will not repeat lifted our margin."}
ORDERS = {"what": "orders pulled in", "when": "reported", "line": "sales", "moved": "up", "nature": "timing", "source": "T0",
          "quote": "Orders pulled into the quarter raised sales by 2%."}
SEEN_REFUND = {"id": "ITEM 1", "thing": "a refund", "effect_words": "lifted our margin", "moves": "profit", "quarter": "reported", "cause": "once",
               "direction": "higher"}
SEEN_ORDERS = {"id": 2, "thing": "orders", "effect_words": "raised sales by 2%", "moves": "sales", "quarter": "reported", "cause": "timing",
               "direction": "higher"}


def _reply(*items, **changed) -> str:
    return json.dumps({"seen": [], "special": list(items), "guide_words": [], **changed})


def _first(*items) -> dict:
    return cs.check(cs.parse(_reply(*items)), MESSAGE)


def _look(answer: dict, *seen) -> dict | None:
    return cs.check_look(cs.parse_look(json.dumps({"items": list(seen)})), cs.build_look(answer, MESSAGE))


def test_the_questions_are_the_ones_that_were_tried():
    # sha256 of the tried texts: another word is another trial and another version.
    assert (cs.PROMPT_VERSION, hashlib.sha256(cs.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_third-3", "05d614add8fa143a")
    assert (cs.LOOK_VERSION, hashlib.sha256(cs.LOOK_SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_special-2", "002127e40d65b38c")


def test_the_builder_asks_them_after_the_call_they_look_at():
    ids = [q for q in questions.QUESTIONS if q.startswith("earnings.call")]
    assert ids == ["earnings.call", "earnings.call_second", "earnings.call_third", "earnings.call_special"]


def test_the_first_message_is_the_call_alone_with_the_two_days():
    assert MESSAGE.splitlines()[:5] == ["Ticker: ACME", "Call: 2026Q3 (fiscal quarter as the provider labels it)", "Reported quarter ended: 2026-09-30",
                                        "Results released: 2026-10-28", ""]
    assert "record quarter" not in MESSAGE and MESSAGE.partition("=== CALL ===")[2] == FIRST.partition("=== CALL ===")[2]
    assert "Reported quarter ended: not given" in cs.build_user(FIRST)


def test_an_item_in_managements_words_counts_so_far_and_carries_its_effect():
    got = _first(REFUND)
    assert [(i["effect"], i["speaker"], i["amount"], i["left_out"]) for i in got["special"]] == [("higher", "Jane CFO", "3.5", "")]
    assert got["dropped"] == [] and cs.to_look_at(got) == got["special"]


@pytest.mark.parametrize("change, why", [
    ({"when": "last_year"}, "last_year"), ({"when": "in Q3"}, "no label"), ({"nature": "season"}, "season"), ({"line": ""}, "no label"),
    ({"what": "timing of capital expenditures"}, "capital spending")])
def test_a_label_that_makes_it_no_such_item_is_kept_and_does_not_count(change, why):
    got = _first({**REFUND, **change})
    assert [i["left_out"] for i in got["special"]] == [why] and cs.to_look_at(got) == []


def test_a_cost_that_rose_lowered_the_quarter():
    def effect(line, moved):
        return cs.effect({"line": line, "moved": moved})
    assert [effect("cost", "up"), effect("cost", "down"), effect("sales", "up"), effect("profit", "down"), effect("", "up")] == \
        ["lower", "higher", "higher", "lower", ""]


def test_a_quote_that_is_not_managements_is_dropped():
    for wrong, why in (({"quote": "A refund of $4 million."}, "quote not in its source"), ({"source": "T9"}, "source is unknown"),
                       ({"source": "T1", "quote": "So the refund was one-time?"}, "source is analyst")):
        got = _first({**REFUND, **wrong})
        assert got["special"] == [] and [d["why"] for d in got["dropped"]] == [why]


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"special": []}', _reply(special="none"), _reply(guide_words=None)])
def test_a_first_reply_without_one_of_its_three_lists_is_unusable(raw):
    assert cs.parse(raw) is None


def test_only_the_special_list_is_stored_and_it_keeps_its_first_items():
    assert cs.parse(_reply(seen=[{"what": "orders"}])) == {"special": []}
    assert len(cs.parse(_reply(*[REFUND] * 9, "x"))["special"]) == cs.MAX_ITEMS


def test_the_second_message_holds_each_item_that_counts_with_the_lines_around_it():
    user = cs.build_look(_first(REFUND, {**REFUND, "nature": "season"}, ORDERS), MESSAGE)
    assert user.startswith("Ticker: ACME\nCall: 2026Q3") and user.count("=== ITEM ") == 2 and "ITEM 2 ===\nHeading: orders pulled in" in user
    assert "Text of the turn: Welcome all. A refund" in user and "one-time?" not in user and "higher" not in user
    text = "Filler words here. " * 200 + ORDERS["quote"] + " More filler." * 200
    message = cs.build_user(cr.build_user("ACME", "2026Q3", [{**TURNS[0], "content": text}]))
    around = cs.build_look(cs.check(cs.parse(_reply(ORDERS)), message), message).partition("Text of the turn: ")[2].strip()
    assert ORDERS["quote"] in around and around.startswith("Filler words") and around.endswith("filler.") and len(around) < 2 * cs.AROUND + 100


def test_only_what_both_questions_agree_on_stands():
    answer = _first(REFUND, ORDERS)
    assert [i["what"] for i in cs.settle(answer, _look(answer, SEEN_REFUND, SEEN_ORDERS))] == ["a refund", "orders pulled in"]
    for change in ({"moves": "flows"}, {"cause": "outside"}, {"quarter": "later"}, {"direction": "lower"}, {"effect_words": ""},
                   {"effect_words": "raised sales by 3%"}):
        assert [i["what"] for i in cs.settle(answer, _look(answer, SEEN_REFUND, {**SEEN_ORDERS, **change}))] == ["a refund"], change


def test_the_lines_around_a_quote_are_found_whatever_its_quote_marks():
    said = "That’s timing: orders pulled into the quarter raised sales by 2%."
    message = cs.build_user(cr.build_user("ACME", "2026Q3", [{**TURNS[0], "content": "Filler words here. " * 200 + said + " More filler." * 200}]))
    for quote in (said.replace("’", "'"), said):
        answer = cs.check(cs.parse(_reply({**ORDERS, "quote": quote})), message)
        assert said in cs.build_look(answer, message)
    assert cs._around("Filler. " * 300, "words that are not there") == "Filler. " * 300


def test_a_look_at_other_items_or_none_lets_nothing_stand():
    answer = _first(REFUND, ORDERS)
    look = _look(answer, SEEN_REFUND, SEEN_ORDERS)
    assert cs.settle(answer, None) == [] and cs.settle(_first(ORDERS, REFUND), look) == [] and cs.settle(_first(REFUND), look) == []


def test_a_second_reply_that_leaves_an_item_or_a_label_out_is_asked_again():
    answer = _first(REFUND, ORDERS)
    assert _look(answer, SEEN_REFUND) is None and _look(answer, SEEN_ORDERS, SEEN_REFUND) is not None
    for change in ({"moves": "a lot"}, {"cause": "one_time"}, {"direction": "up"}, {"quarter": None}):                  # words of no list
        assert _look(answer, SEEN_REFUND, {**SEEN_ORDERS, **change}) is None
    assert [cs.parse_look(raw) for raw in ("", "no json", "[1]", '{"items": "1"}')] == [None] * 4


def test_a_call_is_read_and_looked_at_in_one_run_that_names_both_and_a_later_calendar_asks_nothing(monkeypatch, http_mock):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    call, calendar, sent = questions.Input("ACME:2026Q3+0001-26-1", "", None, FIRST, messages=(FIRST,)), [], []
    quiet = questions.Input("DULL:2026Q3", "", None, FIRST.replace("ACME", "DULL"), messages=(FIRST.replace("ACME", "DULL"),))
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({c: {"1": call, "2": quiet}[c] for c in ciks}, {}))
    monkeypatch.setattr(read, "fiscal_calendar", lambda tickers=(): calendar)
    evren_writes = {"provider": "evren", "model": "evren-deepseek-v4.1-flash-nothink", "order": list}      # the test's gate
    questions.register(dataclasses.replace(earnings_special.CALL_THIRD, scope=lambda: ["1", "2"], **evren_writes))
    questions.register(dataclasses.replace(earnings_special.CALL_SPECIAL, **evren_writes))

    def reply(request):
        user = json.loads(request.content)["messages"][1]["content"]
        sent.append(user)
        text = json.dumps({"items": [SEEN_REFUND]}) if "=== ITEM 1 ===" in user else _reply(*([REFUND] if "ACME" in user else []))
        return 200, json.dumps({"choices": [{"message": {"content": text}}], "usage": {}}).encode(), {}

    http_mock.add("/chat/completions", reply)
    named = [earnings_special.FIRST, earnings_special.LOOK]
    for word in ({}, {"reread": True}, {"reread": ["earnings.call"]}):          # a paid question: only its own name asks it
        fx.run(reads.NAME, **word)
        assert sent == []
    fx.run(reads.NAME, reread=named)
    (first,), (look,) = (read.sec_reads(["1"], q) for q in (earnings_special.FIRST, earnings_special.LOOK))
    assert first["accession"] == "ACME:2026Q3" and first["answer"]["read"]["at"] and look["answer"]["read"]["at"]
    assert [i["what"] for i in cs.settle(first["answer"], look["answer"])] == ["a refund"]
    assert [r["error"] for r in read.sec_reads(["2"], earnings_special.LOOK, statuses=("no_text",))] == [earnings_special.NOTHING]
    assert len(sent) == 3 and cs.build_user(FIRST) in sent

    calendar.append({"ticker": "ACME", "latest_label": "2026Q3", "latest_period_end": date(2026, 9, 30), "latest_report_date": date(2026, 10, 28)})
    assert earnings_special.inputs(["1"])[0]["1"].text == MESSAGE
    fx.run(reads.NAME, reread=named)
    assert len(sent) == 3
