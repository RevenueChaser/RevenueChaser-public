"""#2889: the analysts' hard questions: the two reads of their turns, the third of what both kept, and the scope.

The model answers from the HTTP mock; the calls are invented.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from revenuechaser.core import llm_jobs
from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_read as cr, hard_questions as hq, read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_hard, questions, reads

from . import fund_fixture as fx

SAID = {1: "Nice quarter. Orders fell 8% in Europe, what happened there?", 2: "What is the tax rate next year?",
        3: "The guide looks light to me. Why?", 4: "Any update on the plant?", 5: "Thank you.", 6: "Churn went up again, why?"}


def _call(ticker: str) -> questions.Input:
    turns = [{"quarter": "2026Q3", "speaker": "Jane CFO", "title": "CFO", "content": "Orders fell. We are pleased."}]
    turns += [{"quarter": "2026Q3", "speaker": f"Analyst {n}", "title": "Analyst", "content": text} for n, text in SAID.items()]
    text = cr.build_user(ticker, "2026Q3", turns)
    return questions.Input(f"{ticker}:2026Q3+0001-26-9", "ex991.htm", None, text, messages=(text,))


def _store_call(cik: str, fetched_at: float, status: str = "ok", quarter: str = "2026Q3") -> None:
    row = {c: None for c, _ in reads.SCHEMA}
    row.update(question="earnings.call", prompt_version="earnings.call-4", cik=cik, accession=f"X:{quarter}", document="",
               input_hash="h", provider="evren", model="m", status=status, attempts=1, answer="{}", raw="[]",
               fetched_at=fetched_at, run_id="r")
    base.upsert_partition([row], reads.SCHEMA, reads.KEY, reads.partition_path("earnings.call"))


@pytest.fixture
def env(monkeypatch):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({"1": _call("ACME")}, {}))
    earnings_hard.register_all()
    _store_call("1", earnings_hard.CARDS_BEFORE.timestamp() - 1)


#: What each read answers for a turn; a turn not named is plain.
FIRST = {"T1": ("hard", "Orders fell 8% in Europe"), "T3": ("objection", "looks light"), "T6": ("hard", "Churn went up again")}
SECOND = {**FIRST, "T4": ("hard", "Any update on the plant"), "T6": ("hard", "churn doubled")}      # T6's words are not in it


def _reply(sent: list):
    def reply(request):
        body = json.loads(request.content)
        system, user = (m["content"] for m in body["messages"])
        sent.append((system, user, body["model"], body["max_tokens"]))
        if system == hq.AGAIN:
            out = {"why": "It is weak.", "words": "Orders fell 8%", "label": "hard"} if "Orders" in user else {
                "why": "Not a weak point.", "words": "", "label": "plain"}
        else:
            says = FIRST if system == hq.ALL else SECOND
            ids = [line[1:line.index("]")] for line in user.split("\n")]
            out = {"turns": [{"source": i, "label": says.get(i, ("plain", ""))[0], "words": says.get(i, ("plain", ""))[1]}
                             for i in ids]}
        return 200, json.dumps({"choices": [{"message": {"content": json.dumps(out)}}], "usage": {}}).encode(), {}
    return reply


def test_the_instructions_are_the_ones_that_were_tried():
    # sha256 of each text in the frozen trial scripts (25 Dec 2026): another word is another trial and another version.
    assert {k: hashlib.sha256(getattr(hq, k).encode()).hexdigest()[:16] for k in ("ALL", "FIVE", "AGAIN")} == {
        "ALL": "9b168e89162a13b8", "FIVE": "b6e9ff676bde1707", "AGAIN": "4d1fbafc2c6fa925"}
    assert llm_jobs.pair("sec_reads.earnings.hard") == ("evren", "evren-deepseek-v4.1-flash-nothink")


def test_a_turn_is_kept_only_when_both_reads_and_the_second_look_call_it_weak(env, http_mock):
    sent: list = []
    http_mock.add("/chat/completions", _reply(sent))
    fx.run(reads.NAME, reread=True)

    turns = {f"T{n}": f"Analyst {n}: {text}" for n, text in SAID.items()}
    whole = "\n".join(f"[{s}] {t}" for s, t in turns.items()).split("\n")
    asked = [(s, u) for s, u, _m, _t in sent]
    assert sorted(asked) == sorted([
        (hq.ALL, "\n".join(whole)), (hq.FIVE, "\n".join(whole[:5])), (hq.FIVE, whole[5]),      # the analysts' turns alone
        (hq.AGAIN, f"Turn: {turns['T1']}\nFirst reader's words: Orders fell 8% in Europe"),         # T4: the first read alone
        (hq.AGAIN, f"Turn: {turns['T3']}\nFirst reader's words: looks light")])                     # T6: its words are not there
    assert {(m, t) for _s, _u, m, t in sent} == {("evren-deepseek-v4.1-flash-nothink", 4096)}

    (row,) = read.sec_reads(["1"], "earnings.hard")
    assert (row["accession"], row["document"]) == ("ACME:2026Q3", "T1,T3")
    assert hq.shown(row["document"], row["answer"]) == [
        {"source": "T1", "words": "Orders fell 8%", "sentence": "Orders fell 8% in Europe, what happened there?"}]

    fx.run(reads.NAME, reread=True)
    assert len(sent) == 5                                                                       # nothing is asked twice


def test_a_reply_that_is_no_list_of_labels_is_unusable_and_the_second_look_waits_for_both_reads(env, http_mock):
    sent: list = []
    good = _reply(sent)

    def reply(request):
        if json.loads(request.content)["messages"][0]["content"] == hq.FIVE:
            bad = '{"turns": [{"source": "T1", "label": "maybe", "words": ""}]}'
            return 200, json.dumps({"choices": [{"message": {"content": bad}}], "usage": {}}).encode(), {}
        return good(request)

    http_mock.add("/chat/completions", reply)
    fx.run(reads.NAME, reread=True)
    assert [s for s, *_ in sent] == [hq.ALL]
    assert read.sec_reads(["1"], "earnings.hard") == []
    (row,) = read.sec_reads(["1"], "earnings.hard", statuses=("no_text",))
    assert row["error"] == earnings_hard.NOT_READ


def test_the_kept_turns_stand_in_call_order_and_their_numbers_are_part_of_the_hash():
    hard = {"label": "hard", "words": "w"}
    read_ = {"turns": {"T10": hard, "T2": hard}}                # as a stored answer comes back: sorted as text
    assert list(hq.kept(read_, read_)) == ["T2", "T10"]
    call, messages = _call("ACME"), (hq.again_message("a", "b"),)
    moved = [earnings_hard.HARD.input_hash(earnings_hard._input(call, messages, turns)) for turns in ("T2", "T4")]
    assert moved[0] != moved[1]


def test_only_the_cards_of_the_day_avo_chose_are_in_scope(env):
    day = earnings_hard.CARDS_BEFORE.timestamp()
    _store_call("2", day + 1)
    _store_call("3", day - 1, status="empty")
    assert earnings_hard.scope() == ["1"]
    _store_call("1", day + 90 * 86400, quarter="2026Q4")          # its later calls stay in: the older row is never deleted
    assert earnings_hard.scope() == ["1"]


def test_the_sentence_holds_the_words_and_a_long_one_is_cut_around_them():
    text = "Great. Sales were down. Margins too? Yes."
    assert hq.sentence("down. Margins", text) == "Sales were down. Margins too?"
    assert hq.sentence("sales WERE", text) == "Sales were down."
    assert hq.sentence("gone", text) == ""
    long = "Thanks. " + "so " * 200 + "Orders were weak in Europe" + " and" * 200 + "?"
    got = hq.sentence("orders were WEAK", long)
    assert got.startswith("…so ") and " Orders were weak in Europe and " in got and got.endswith(" and…")
    assert 290 <= len(got) <= hq.MAX_SENTENCE
    assert hq.sentence("weak", "Weak " + "so " * 200).startswith("Weak so ")          # nothing is cut on the left
    assert hq.sentence("weak", "so " * 200 + "weak").endswith(" so weak")             # nor on the right
    two = hq.sentence("weak in Europe ... slower in Asia", "Is it weak in Europe " + "so " * 200 + "slower in Asia now?")
    assert two.startswith("…weak in Europe so ") and " so … so " in two and two.endswith(" so slower in Asia…")
    assert 280 <= len(two) <= hq.MAX_SENTENCE                                         # two pieces, too far apart for one cut
    assert hq.sentence("weak", "So " + "so " * 200 + "weak? Is it weak?") == "Is it weak?"      # a whole one goes first
