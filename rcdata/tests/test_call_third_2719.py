"""#2719: the third question on a call, three facts for Earnings Radar's R8: its message, what its check keeps, its place in the run."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import date

import pytest

from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_read as cr, call_third as ct, read
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_third, questions, reads

from . import fund_fixture as fx

TURNS = [{"quarter": "2026Q3", "speaker": "Jane CFO", "title": "CFO",
          "content": "In October, orders ran above last year. The quarter had a refund of $3.5 million that will not repeat. "
                     "We put a touch of conservatism in our Q4 view."},
         {"quarter": "2026Q3", "speaker": "Ann Lee", "title": "Analyst", "content": "So October was better, and the guide is conservative?"}]
RELEASE = {"accession": "0001-26-1", "filing_date": "2026-10-28", "text": "ACME reports a record quarter"}
FIRST = cr.build_user("ACME", "2026Q3", TURNS, RELEASE)
MESSAGE = ct.build_user(FIRST, date(2026, 9, 30), date(2026, 10, 28))
SEEN = {"what": "orders above last year", "about": "own_business", "when": "after_quarter", "when_words": "In October", "trend": "better",
        "source": "T0", "quote": "In October, orders ran above last year."}
REFUND = {"what": "a refund", "when": "reported", "line": "cost", "moved": "down", "nature": "one_time", "amount": 3.5, "unit": "USD million",
          "source": "T0", "quote": "The quarter had a refund of $3.5 million that will not repeat."}
CARE = {"words": "a touch of conservatism", "of": "company_guide", "value": "careful", "source": "T0",
        "quote": "We put a touch of conservatism in our Q4 view."}


def _reply(**changed) -> str:
    return json.dumps({"seen": [SEEN], "special": [REFUND], "guide_words": [CARE], **changed})


def _checked(**changed) -> dict:
    return ct.check(ct.parse(_reply(**changed)), MESSAGE)


def test_the_question_is_the_one_that_was_tried():
    # sha256 of the tried text: another word is another trial and another version.
    assert (ct.PROMPT_VERSION, hashlib.sha256(ct.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_third-3", "05d614add8fa143a")


def test_the_message_is_the_call_alone_with_the_two_days():
    assert MESSAGE.splitlines()[:5] == ["Ticker: ACME", "Call: 2026Q3 (fiscal quarter as the provider labels it)", "Reported quarter ended: 2026-09-30",
                                        "Results released: 2026-10-28", ""]
    assert "record quarter" not in MESSAGE and MESSAGE.partition("=== CALL ===")[2] == FIRST.partition("=== CALL ===")[2]
    assert "Reported quarter ended: not given" in ct.build_user(FIRST)


def test_facts_in_managements_own_words_count():
    got = _checked()
    assert got["dropped"] == [] and [(i["trend"], i["speaker"]) for i in ct.shown(got, "seen")] == [("better", "Jane CFO")]
    assert [(i["when"], i["effect"], i["nature"], i["amount"]) for i in ct.shown(got, "special")] == [("reported", "higher", "one_time", "3.5")]
    assert [i["value"] for i in ct.shown(got, "guide_words")] == ["careful"]


@pytest.mark.parametrize("field, change, why", [
    ("seen", {"about": "market"}, "market"), ("seen", {"when": "expected"}, "expected"), ("seen", {"trend": "no_direction"}, "no_direction"),
    ("seen", {"when": "through October 21"}, "no label"), ("seen", {"when_words": ""}, "no time named"),
    ("seen", {"when_words": "for the balance of the year, now"}, "looks ahead"),
    ("special", {"when": "last_year"}, "last_year"), ("special", {"nature": "season"}, "season"), ("special", {"line": ""}, "no label"),
    ("special", {"what": "timing of capital expenditures"}, "capital spending"),
    ("guide_words", {"of": "cost_line"}, "cost_line"), ("guide_words", {"value": "plain"}, "plain")])
def test_a_label_that_makes_it_no_such_fact_is_kept_and_does_not_count(field, change, why):
    item = {"seen": SEEN, "special": REFUND, "guide_words": CARE}[field]
    got = _checked(**{field: [{**item, **change}]})
    assert [i["left_out"] for i in got[field]] == [why] and ct.shown(got, field) == []


def test_only_an_expectation_does_not_count_as_seen_whatever_its_label():
    turns = [{**TURNS[0], "content": "We expect higher output in October. Orders were up in October and we expect that to go on."}]
    message = ct.build_user(cr.build_user("ACME", "2026Q3", turns, None))
    said = [{**SEEN, "quote": q} for q in ("We expect higher output in October.", "Orders were up in October and we expect that to go on.")]
    assert [i["left_out"] for i in ct.check(ct.parse(_reply(seen=said)), message)["seen"]] == ["expected", ""]


def test_a_cost_that_rose_lowered_the_quarter():
    def effect(line, moved):
        return ct.effect({"line": line, "moved": moved})
    assert [effect("cost", "up"), effect("cost", "down"), effect("sales", "up"), effect("profit", "down"), effect("", "up")] == \
        ["lower", "higher", "higher", "lower", ""]


def test_a_quote_that_is_not_managements_is_dropped():
    for wrong, why in (({"quote": "In October, orders fell."}, "quote not in its source"), ({"source": "T9"}, "source is unknown"),
                       ({"source": "T1", "quote": "So October was better"}, "source is analyst")):
        got = _checked(seen=[{**SEEN, **wrong}])
        assert got["seen"] == [] and [(d["field"], d["why"]) for d in got["dropped"]] == [("seen", why)]


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"seen": []}', _reply(special="none"), _reply(guide_words=None)])
def test_a_reply_without_one_of_the_three_lists_is_unusable(raw):
    assert ct.parse(raw) is None


def test_empty_lists_are_a_full_answer_and_a_list_keeps_its_first_items():
    assert ct.parse(_reply(seen=[], special=[], guide_words=[])) == {"seen": [], "special": [], "guide_words": []}
    assert len(ct.parse(_reply(seen=[SEEN] * 9 + ["x"]))["seen"]) == ct.MAX_ITEMS["seen"]


def test_each_call_is_asked_once_and_a_later_calendar_asks_nothing(monkeypatch, http_mock):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    call, calendar, sent = questions.Input("ACME:2026Q3+0001-26-1", "", None, FIRST, messages=(FIRST,)), [], []
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({c: call for c in ciks}, {}))
    monkeypatch.setattr(read, "fiscal_calendar", lambda tickers=(): calendar)
    questions.register(dataclasses.replace(earnings_third.EARNINGS_THIRD, scope=lambda: ["1"], order=list))

    def reply(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        return 200, json.dumps({"choices": [{"message": {"content": _reply()}}], "usage": {}}).encode(), {}

    http_mock.add("/chat/completions", reply)
    fx.run(reads.NAME, reread=True)
    (row,) = read.sec_reads(["1"], "earnings.call_third")
    assert row["accession"] == "ACME:2026Q3" and row["answer"]["seen"][0]["trend"] == "better" and row["answer"]["read"]["at"]
    assert sent == [ct.build_user(FIRST)]
    calendar.append({"ticker": "ACME", "latest_label": "2026Q3", "latest_period_end": date(2026, 9, 30), "latest_report_date": date(2026, 10, 28)})
    got, _whys = earnings_third.inputs(["1"])
    assert got["1"].text == MESSAGE
    fx.run(reads.NAME, reread=True)
    assert len(sent) == 1
