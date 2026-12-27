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
SEEN = {"seen": "orders", "when_words": "In October", "against": "last_year", "value": "better", "figure": None, "unit": None, "source": "T0",
        "quote": "In October, orders ran above last year."}
REFUND = {"what": "a refund", "quarter": "reported", "effect": "higher", "kind": "one_time", "amount": 3.5, "unit": "USD million", "source": "T0",
          "quote": "The quarter had a refund of $3.5 million that will not repeat."}
CARE = {"words": "a touch of conservatism", "value": "careful", "source": "T0", "quote": "We put a touch of conservatism in our Q4 view."}


def _reply(**changed) -> str:
    return json.dumps({"notes": {}, "so_far": SEEN, "not_repeating": [REFUND], "guide_caution": CARE, **changed})


def _checked(**changed) -> dict:
    return ct.check(ct.parse(_reply(**changed)), MESSAGE)


def test_the_question_is_the_one_that_was_tried():
    # sha256 of the tried text: another word is another trial and another version.
    assert (ct.PROMPT_VERSION, hashlib.sha256(ct.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_third-1", "b05e0e1dc35a90c4")


def test_the_message_is_the_call_alone_with_the_two_days():
    assert MESSAGE.splitlines()[:5] == ["Ticker: ACME", "Call: 2026Q3 (fiscal quarter as the provider labels it)", "Reported quarter ended: 2026-09-30",
                                        "Results released: 2026-10-28", ""]
    assert "record quarter" not in MESSAGE and MESSAGE.partition("=== CALL ===")[2] == FIRST.partition("=== CALL ===")[2]
    assert "Reported quarter ended: not given" in ct.build_user(FIRST)


def test_three_facts_in_managements_own_words_are_kept():
    got = _checked()
    assert (got["so_far"]["value"], got["so_far"]["speaker"], got["guide_caution"]["value"], got["dropped"]) == ("better", "Jane CFO", "careful", [])
    assert [(i["quarter"], i["effect"], i["kind"], i["amount"]) for i in got["not_repeating"]] == [("reported", "higher", "one_time", 3.5)]


def test_silence_and_a_fact_that_cannot_be_held_are_told_apart():
    assert _checked(so_far={"value": "not_stated"})["so_far"] == {"value": "not_stated"}
    assert _checked(so_far={**SEEN, "when_words": ""})["so_far"] == {"value": "not_stated"}               # nothing places it after the quarter
    for wrong, why in (({**SEEN, "quote": "In October, orders fell."}, "quote not in its source"), ({**SEEN, "source": "T9"}, "source is unknown"),
                       ({**SEEN, "source": "T1", "quote": "So October was better"}, "source is analyst"),
                       ({**SEEN, "when_words": "so far in Q4"}, "when_words not in the quote")):
        got = _checked(so_far=wrong)
        assert got["so_far"] == {"value": ""} and [d["why"] for d in got["dropped"]] == [why]


def test_a_number_the_quote_does_not_hold_goes_and_the_fact_stays():
    (item,) = _checked(not_repeating=[{**REFUND, "amount": 4.5}])["not_repeating"]
    assert (item["what"], item["amount"], item["unit"]) == ("a refund", None, "")
    assert _checked(not_repeating=[{**REFUND, "amount": "3.5"}])["not_repeating"][0]["amount"] == 3.5
    assert _checked(not_repeating=[{**REFUND, "effect": "perhaps"}, "x"])["not_repeating"] == []


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"so_far": {"value": "better"}}', _reply(so_far={**SEEN, "value": "great"}),
                                 _reply(guide_caution={}), _reply(not_repeating="none")])
def test_a_reply_without_one_of_the_three_is_unusable(raw):
    assert ct.parse(raw) is None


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
    assert row["accession"] == "ACME:2026Q3" and row["answer"]["so_far"]["value"] == "better" and row["answer"]["read"]["at"]
    assert sent == [ct.build_user(FIRST)]
    calendar.append({"ticker": "ACME", "latest_label": "2026Q3", "latest_period_end": date(2026, 9, 30), "latest_report_date": date(2026, 10, 28)})
    got, _whys = earnings_third.inputs(["1"])
    assert got["1"].text == MESSAGE
    fx.run(reads.NAME, reread=True)
    assert len(sent) == 1
