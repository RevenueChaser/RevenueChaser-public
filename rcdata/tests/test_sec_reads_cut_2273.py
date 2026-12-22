"""#2273 item 15 (#2414 SC052-P7i-I4-p3): a reply cut at ``max_tokens`` is stored as a cut, with what it cost.

EVREN's reasoning model thinks inside ``max_tokens``; on 17 Dec 9 of 10 re-asked rows came back with
``finish_reason: length`` and no content. The stored row said "no content" and 0 output tokens, so the cause could
not be counted from the store. A cut still counts as an attempt (the parking rule is unchanged).
"""
from __future__ import annotations

import json

from revenuechaser.rcdata.build.sec_reads import asker

from .test_sec_reads import chat, env, question, rows, run  # noqa: F401 - env is the autouse fixture


def _cut(content: str = "") -> dict:
    return {"choices": [{"message": {"content": content}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 4096}}


def test_an_empty_cut_reply_is_stored_with_its_tokens_and_the_cause(http_mock):
    http_mock.add("/chat/completions", _cut())
    question(ciks=("789019",))
    run()
    (status, attempts, tokens_out, error), = rows("SELECT status, attempts, tokens_out, error FROM read_answer")
    assert (status, attempts, tokens_out) == (asker.EMPTY, 1, 4096)
    assert "max_tokens" in error and "no content" not in error


def test_a_truncated_reply_is_named_as_cut_not_only_unusable(http_mock):
    def reply(request):         # Microsoft's reply is cut; Apple's is unusable for another reason and keeps its words
        body = _cut('{"products": ["Az') if b"Microsoft" in request.content else chat('{"products": []}')
        return 200, json.dumps(body).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=("789019", "320193"))
    run()
    assert rows("SELECT cik, status, error FROM read_answer ORDER BY cik") == [
        ("320193", asker.EMPTY, "unusable reply"), ("789019", asker.EMPTY, "unusable reply, cut at max_tokens")]


def _budgets(http_mock) -> list[int]:
    return [json.loads(r.content)["max_tokens"] for r in http_mock.requests]


def test_a_reply_cut_after_it_began_is_asked_once_more_with_a_larger_budget(http_mock):
    """#2362: the second, longer reply is the answer; both calls are counted and the row carries no error."""
    def reply(request):
        cut = json.loads(request.content)["max_tokens"] < 10_000
        body = _cut('{"products": ["Az') if cut else chat('{"products": ["Azure"]}')
        return 200, json.dumps(body).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=("789019",), max_tokens=6_000)
    run()
    assert _budgets(http_mock) == [6_000, 12_000]
    assert rows("SELECT status, attempts, calls, raw, error FROM read_answer") == [
        (asker.OK, 1, 2, json.dumps(['{"products": ["Azure"]}']), None)]


def test_a_reply_cut_twice_is_one_attempt_and_a_small_budget_really_grows(http_mock):
    http_mock.add("/chat/completions", _cut('{"products": ["Az'))
    question(ciks=("789019",), max_tokens=200)                      # EVREN is sent its floor of 4,096 for it
    run()
    assert _budgets(http_mock) == [4_096, 8_192]
    assert rows("SELECT status, attempts, calls, error FROM read_answer") == [
        (asker.EMPTY, 1, 2, "unusable reply, cut at max_tokens")]


def test_a_cut_with_no_content_and_a_whole_unusable_reply_are_not_asked_again(http_mock):
    def reply(request):
        body = _cut() if b"Microsoft" in request.content else chat('{"products": []}')
        return 200, json.dumps(body).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=("789019", "320193"))
    run()
    assert len(http_mock.requests) == 2


def test_the_second_ask_stays_inside_max_calls(http_mock):
    http_mock.add("/chat/completions", _cut('{"products": ["Az'))
    question(ciks=("789019",), max_calls=1)
    run()
    assert len(http_mock.requests) == 1


def test_a_second_ask_that_fails_leaves_the_first_reply_standing(http_mock):
    def reply(request):
        if json.loads(request.content)["max_tokens"] > 8_000:
            return 500, b"down", {}
        return 200, json.dumps(_cut('{"products": ["Az')).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=("789019",))
    run()
    assert rows("SELECT status, attempts, calls, raw, error FROM read_answer") == [
        (asker.EMPTY, 1, 2, json.dumps(['{"products": ["Az']), "unusable reply, cut at max_tokens")]


def test_second_asks_that_keep_failing_end_the_run(http_mock):
    """The first company answers whole, so the five-unusable stop is not what ends the run."""
    ciks = [str(n) for n in range(1, 10)]

    def reply(request):
        if b"company 1." in request.content:
            return 200, json.dumps(chat('{"products": ["x"]}')).encode(), {}
        if json.loads(request.content)["max_tokens"] > 8_000:
            return 500, b"down", {}
        return 200, json.dumps(_cut('{"products": ["Az')).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=ciks, text={c: f"company {c}." for c in ciks})
    note = run()["note"]
    assert len(http_mock.requests) == 1 + 2 * asker.TRANSIENT_STOP
    assert "5 calls failed in this run" in note


def test_a_whole_unusable_second_reply_is_not_stored_as_a_cut(http_mock):
    def reply(request):
        cut = json.loads(request.content)["max_tokens"] <= 8_000
        return 200, json.dumps(_cut('{"products": ["Az') if cut else chat('{"products": []}')).encode(), {}

    http_mock.add("/chat/completions", reply)
    question(ciks=("789019",))
    run()
    assert rows("SELECT raw, error FROM read_answer") == [(json.dumps(['{"products": []}']), "unusable reply")]
