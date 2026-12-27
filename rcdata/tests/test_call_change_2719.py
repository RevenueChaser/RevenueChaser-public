"""#2719: the question over two calls in a row: its message, what its check keeps, whose call is asked."""
from __future__ import annotations

import dataclasses
import hashlib
import json

import pytest

from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_change as cc, call_read as cr, call_third as ct, read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_change, questions, reads

from . import fund_fixture as fx


def _turns(quarter: str, cfo: str, analyst: str) -> list[dict]:
    return [{"ticker": "ACME", "quarter": quarter, "speaker": "Jane CFO", "title": "CFO", "content": cfo},
            {"ticker": "ACME", "quarter": quarter, "speaker": "Ann Lee", "title": "Analyst", "content": analyst}]


BEFORE = _turns("2026Q2", "We expect a margin of 20% to 22% in the third quarter. A one-time outage cost us sales.", "When will the plant be ready?")
NEWEST = _turns("2026Q3", "The margin was 18% in the third quarter. The outage went on in July. We cannot name a date.", "Again, when is the plant ready?")
OLD = cr.build_user("ACME", "2026Q2", BEFORE)
NEW = cr.build_user("ACME", "2026Q3", NEWEST, {"accession": "1", "filing_date": "2026-10-28", "text": "A release"})
MESSAGE = cc.build_user(OLD, NEW)
HELD = {"what": "margin", "about": "figure", "period": "third quarter", "told": "20% to 22%", "came": "18%", "same": "yes", "outcome": "worse",
        "old_source": "O0", "old_quote": "We expect a margin of 20% to 22% in the third quarter.",
        "new_source": "N0", "new_quote": "The margin was 18% in the third quarter."}
AGAIN = {"what": "the outage", "passing_words": "one-time outage", "effect": "hurt", "new_effect": "hurt", "same": "yes", "now": "there_again",
         "old_source": "O0", "old_quote": "A one-time outage cost us sales.", "new_source": "N0", "new_quote": "The outage went on in July."}
ASKED = {"topic": "the plant", "now": "still_open", "old_source": "O1", "old_quote": "When will the plant be ready?", "new_source": "N1",
         "new_quote": "Again, when is the plant ready?", "answer_source": "N0", "answer_quote": "We cannot name a date."}


def _reply(**changed) -> str:
    return json.dumps({"notes": {}, "held": [HELD], "again": [AGAIN], "asked": [ASKED], **changed})


def _checked(**changed) -> dict:
    return cc.check(cc.parse(_reply(**changed)), MESSAGE)


def test_the_question_is_the_one_that_was_tried():
    # sha256 of the tried text: another word is another trial and another version.
    assert (cc.PROMPT_VERSION, hashlib.sha256(cc.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_change-3", "3382fd554c7d254e")


def test_the_message_holds_both_calls_and_no_release():
    assert MESSAGE.splitlines()[:5] == ["Ticker: ACME", "OLD: 2026Q2, NEW: 2026Q3 (fiscal quarters as the provider labels them)", "", "=== OLD ===",
                                        "[O0] (management) Jane CFO: We expect a margin of 20% to 22% in the third quarter. A one-time outage cost us sales."]
    assert "=== NEW ===\n[N0] (management) Jane CFO: The margin was 18%" in MESSAGE and "A release" not in MESSAGE


def test_what_both_calls_say_counts():
    got = _checked()
    assert got["dropped"] == [] and [len(ct.shown(got, f)) for f in cc.FIELDS] == [1, 1, 1]
    assert (got["held"][0]["old_speaker"], got["asked"][0]["new_speaker"], got["asked"][0]["answer_speaker"]) == ("Jane CFO", "Ann Lee", "Jane CFO")


@pytest.mark.parametrize("field, change, why", [
    ("held", {"same": "no"}, "not the same thing"), ("held", {"about": "other"}, "not the same thing"), ("held", {"outcome": "on_way"}, "on_way"),
    ("held", {"told": "progress in 2026"}, "no figure"), ("held", {"came": "weaker in Q3"}, "no figure"),
    ("held", {"what": "capital expenditures"}, "capital spending"), ("held", {"outcome": "perhaps"}, "no label"),
    ("again", {"passing_words": "outage cost"}, "not called passing"), ("again", {"same": "no"}, "not the same thing"), ("asked", {"now": ""}, "no label")])
def test_an_item_that_is_no_such_finding_is_kept_and_does_not_count(field, change, why):
    got = _checked(**{field: [{**{"held": HELD, "again": AGAIN, "asked": ASKED}[field], **change}]})
    assert [i["left_out"] for i in got[field]] == [why] and ct.shown(got, field) == []


def test_the_lower_end_of_a_range_is_a_figure():
    assert _checked(held=[{**HELD, "came": "toward the lower end"}])["held"][0]["left_out"] == ""


def test_what_the_new_call_does_not_speak_of_needs_no_quote_from_it():
    silent = {"new_source": "", "new_quote": ""}
    got = _checked(held=[{**HELD, **silent, "outcome": "not_told"}], again=[{**AGAIN, **silent, "now": "not_told"}])
    assert got["dropped"] == [] and [got[f][0]["left_out"] for f in ("held", "again")] == ["not_told", "not_told"]


@pytest.mark.parametrize("field, change, why", [
    ("held", {"new_quote": "The margin was 28%"}, "new quote not in its source"), ("held", {"new_source": "O0"}, "new source is management"),
    ("held", {"old_source": "O1", "old_quote": "When will the plant be ready?"}, "old source is analyst"),
    ("again", {"passing_words": "one-time storm"}, "passing words not in their source"),
    ("asked", {"new_source": "N0", "new_quote": "The margin was 18%"}, "new source is management"),
    ("asked", {"answer_source": "N1", "answer_quote": "Again"}, "answer source is analyst")])
def test_the_wrong_persons_or_calls_words_are_dropped(field, change, why):
    got = _checked(**{field: [{**{"held": HELD, "again": AGAIN, "asked": ASKED}[field], **change}]})
    assert got[field] == [] and [(d["field"], d["why"]) for d in got["dropped"]] == [(field, why)]


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"held": []}', _reply(again="none"), _reply(asked=None)])
def test_a_reply_without_one_of_the_three_lists_is_unusable(raw):
    assert cc.parse(raw) is None


def test_the_quarter_before():
    assert [earnings_change.quarter_before(q) for q in ("2026Q3", "2027Q1", "spring")] == ["2026Q2", "2026Q4", ""]


@pytest.fixture
def two_calls(monkeypatch):
    """The stored calls by quarter; the newest is read by ``earnings.call``'s own inputs."""
    held = {"2026Q2": BEFORE}
    call = questions.Input("ACME:2026Q3+1", "", None, NEW, messages=(NEW,))
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({c: call for c in ciks}, {}))
    monkeypatch.setattr(read, "earnings_transcript", lambda tickers, quarter=None: held.get(quarter, []))
    return held


def test_a_company_without_the_quarter_before_says_so(two_calls):
    (got,), whys = earnings_change.inputs(["1"])[0].values(), earnings_change.inputs(["1"])[1]
    assert (got.accession, got.text, bool(got.hash), whys) == ("ACME:2026Q3", "", True, {})
    assert earnings_change.fill("1", got).messages == (MESSAGE,)
    two_calls.clear()
    assert earnings_change.inputs(["1"]) == ({}, {"1": earnings_change.NO_PAIR})
    with pytest.raises(base.SourceError):
        earnings_change.fill("1", got)


def test_a_pair_is_asked_once_until_one_of_its_calls_changes(two_calls, monkeypatch, http_mock):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    questions.register(dataclasses.replace(earnings_change.EARNINGS_CHANGE, scope=lambda: ["1"], order=list))
    sent = []

    def reply(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        return 200, json.dumps({"choices": [{"message": {"content": _reply()}}], "usage": {}}).encode(), {}

    http_mock.add("/chat/completions", reply)
    fx.run(reads.NAME, reread=True)
    fx.run(reads.NAME, reread=True)
    (row,) = read.sec_reads(["1"], "earnings.call_change")
    assert sent == [MESSAGE] and row["accession"] == "ACME:2026Q3" and row["answer"]["held"][0]["outcome"] == "worse" and row["answer"]["read"]["at"]
    two_calls["2026Q2"] = _turns("2026Q2", "Nothing was said.", "When will the plant be ready?")
    fx.run(reads.NAME, reread=True)
    assert len(sent) == 2
