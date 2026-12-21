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
