"""#2719: the second look at a read call: its message, its reply, what it leaves standing, and its place in the run."""
from __future__ import annotations

import hashlib
import json

import pytest

from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_read as cr, call_second as cs, read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_second, questions, reads

from . import fund_fixture as fx

TURNS = [{"quarter": "2026Q3", "speaker": "Jane CFO", "title": "CFO",
          "content": "Welcome all. Sales rose 9% because we opened stores. Costs were 5 million. We now expect revenue of 90 million, "
                     "up from our previous guidance of 80 million. Thanks."},
         {"quarter": "2026Q3", "speaker": "Ann Lee", "title": "Analyst", "content": "What about guidance for margins?"}]
MESSAGE = cr.build_user("ACME", "2026Q3", TURNS)
CAUSES = [{"subject": "Sales", "direction": "up", "reason": "opened stores", "source": "T0", "quote": "Sales rose 9% because we opened stores."},
          {"subject": "Costs", "direction": "", "reason": "5 million", "source": "T0", "quote": "Costs were 5 million."}]
ANSWER = {"guide": [], "cause": CAUSES, "guide_direction": {"value": "raise", "source": "T0", "quote": "We now expect"}}


def _reply(first="says_why", second="figures_only", direction="raise") -> str:
    return json.dumps({"reasons": [{"id": "C1", "moved": "sales", "why_words": "opened stores", "verdict": first}, {"id": "C2", "verdict": second}],
                       "direction": {"earlier": "80", "now": "90", "company_says": "now expect", "value": direction}})


def test_the_question_is_the_one_that_was_tried():
    # sha256 of the frozen text of 27 Dec 2026: another word is another trial and another version.
    assert (cs.PROMPT_VERSION, hashlib.sha256(cs.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.call_second-1", "a18ec7ec8874d304")


def test_the_message_holds_each_reason_with_its_lines_and_what_the_company_says_on_its_guide():
    user = cs.build_user(ANSWER, MESSAGE)
    assert "C1\nSUBJECT: Sales up\nREASON: opened stores\nQUOTE: Sales rose 9% because we opened stores.\nLINES AROUND IT:\n[T0] Welcome all." in user
    guide = user.partition("LINES ON THE GUIDE\n")[2]
    assert guide == "[T0] We now expect revenue of 90 million, up from our previous guidance of 80 million. Thanks."      # no analyst's words
    assert "raise" not in user                                              # the first direction is not told


def test_only_a_confirmed_reason_and_an_agreed_direction_stand():
    user = cs.build_user(ANSWER, MESSAGE)
    look = cs.check(cs.parse(_reply()), user)
    assert [r["verdict"] for r in look["reasons"]] == ["says_why", "figures_only"]
    left = cs.settle(ANSWER, look)
    assert ([c["subject"] for c in left["cause"]], left["guide_direction"]["value"]) == (["Sales"], "raise")
    assert cs.settle(ANSWER, cs.check(cs.parse(_reply(direction="reaffirm")), user))["guide_direction"]["value"] == ""
    assert cs.settle(ANSWER, None)["cause"] == [] and ANSWER["cause"] == CAUSES
    twice = {**ANSWER, "cause": [CAUSES[0], {**CAUSES[0], "reason": "prices"}]}                          # one quote, two reasons
    look = cs.check(cs.parse(_reply()), cs.build_user(twice, MESSAGE))
    assert [c["reason"] for c in cs.settle(twice, look)["cause"]] == ["opened stores"]


def test_a_reply_that_leaves_something_out_is_asked_again():
    user, full = cs.build_user(ANSWER, MESSAGE), json.loads(_reply())
    numbered = {**full, "reasons": [{"id": n, "verdict": "split"} for n in (1, "c2.")]}
    assert [r["verdict"] for r in cs.check(cs.parse(json.dumps(numbered)), user)["reasons"]] == ["split", "split"]
    for lack in ({**full, "reasons": []}, {**full, "reasons": full["reasons"][:1]}, {**full, "direction": {}},
                 {**full, "reasons": [full["reasons"][0], {"id": "C2", "verdict": "perhaps"}]}):
        assert cs.check(cs.parse(json.dumps(lack)), user) is None


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"reasons": "C1"}', '{"direction": {"value": "raise"}}'])
def test_a_reply_without_its_list_is_unusable(raw):
    assert cs.parse(raw) is None


def test_a_long_turn_and_a_long_guide_are_cut_around_what_matters():
    long = [{**TURNS[0], "content": "Filler words here. " * 200 + "Sales rose 9% because we opened stores. " + "More filler. " * 200
             + "Our outlook is unchanged. " * 600}]
    user = cs.build_user({**ANSWER, "cause": CAUSES[:1]}, cr.build_user("ACME", "2026Q3", long))
    around = user.partition("LINES AROUND IT:\n")[2].partition("\n\n")[0]
    assert "because we opened stores" in around and len(around) < 2 * cs.AROUND + 200
    assert len(user.partition("LINES ON THE GUIDE\n")[2]) <= cs.GUIDE_CHARS + 10
    joined = {**CAUSES[0], "quote": "Yes. It did... because we opened stores"}                          # two places, short sentences
    text = "Filler words here. " * 200 + "Yes. It did. Sales rose because we opened stores in Texas. " + "word " * 4_000
    around = cs.build_user({**ANSWER, "cause": [joined]}, cr.build_user("ACME", "2026Q3", [{**TURNS[0], "content": text}]))
    around = around.partition("LINES AROUND IT:\n")[2].partition("\n\n")[0]
    assert "opened stores in Texas" in around and len(around) < 2 * cs.AROUND + 2 * cs.LINE_CHARS


@pytest.fixture
def env(monkeypatch):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    call = questions.Input("ACME:2026Q3", "", None, MESSAGE, messages=(MESSAGE,))
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({c: call for c in ciks}, {}))
    monkeypatch.setattr(earnings_call, "ask_order", list)
    earnings_second.register_all()
    return call


def _store(call, cik: str, answer: dict, version: str = cr.PROMPT_VERSION, input_hash: str | None = None,
           at: float = 1.0) -> None:
    row = {c: None for c, _ in reads.SCHEMA}
    row.update(question="earnings.call", prompt_version=version, cik=cik, accession=call.accession, document="", provider="evren", model="m",
               input_hash=input_hash or earnings_call.EARNINGS_CALL.input_hash(call), status="ok", attempts=1, answer=json.dumps(answer), raw="[]",
               fetched_at=at, run_id="r")
    base.upsert_partition([row], reads.SCHEMA, reads.KEY, reads.partition_path("earnings.call"))


def test_a_read_call_is_looked_at_once_and_again_when_its_answer_changes(env, http_mock):
    sent: list = []

    def reply(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        return 200, json.dumps({"choices": [{"message": {"content": _reply()}}], "usage": {}}).encode(), {}

    http_mock.add("/chat/completions", reply)
    _store(env, "1", ANSWER)
    _store(env, "2", ANSWER, version="earnings.call-4")                                     # an older read has its own rules
    _store(env, "3", {"guide": [], "cause": [], "guide_direction": {"value": ""}})          # nothing to check
    _store(env, "4", ANSWER, input_hash="another call")
    fx.run(reads.NAME, reread=True)
    assert sent == [cs.build_user(ANSWER, MESSAGE)]
    (row,) = read.sec_reads(["1"], "earnings.call_second")
    assert row["accession"] == "ACME:2026Q3" and [c["subject"] for c in cs.settle(ANSWER, row["answer"])["cause"]] == ["Sales"]
    whys = {r["cik"]: r["error"] for r in read.sec_reads(["2", "3", "4"], "earnings.call_second", statuses=("no_text",))}
    assert whys == {"3": earnings_second.NOTHING, "4": earnings_second.NOT_READ}

    fx.run(reads.NAME, reread=True)
    assert len(sent) == 1
    _store(env, "1", {**ANSWER, "cause": CAUSES[:1]}, at=2.0)
    fx.run(reads.NAME, reread=True)
    assert len(sent) == 2 and "C2" not in sent[1]
