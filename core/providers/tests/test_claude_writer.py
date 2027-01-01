"""The Claude writer (avo 13 Dec 2026, "evet, news sentiment için Claude A anahtarıyla Sonnet kullanılsın").

Money gate before HTTP, a served answer recorded at Sonnet 5.5's published price, a 429 retried once, a 5xx never
replayed (it may be billed), and the errors the jobs already stop on.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import calendar as rc_calendar
from revenuechaser.core import llm_jobs, llm_prices, llm_spend, llm_writers
from revenuechaser.core.providers import claude
from revenuechaser.rcdata import ops

MODEL = "claude-sonnet-5-5-high-a"


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload, self.text, self.headers = status, payload, "", {}

    def json(self):
        return self._payload


class _Client:
    def __init__(self, *replies):
        self._replies, self.calls, self.bodies = list(replies), 0, []

    def post(self, url, json=None, headers=None):
        self.calls += 1
        self.bodies.append(json)
        return self._replies.pop(0)

    def close(self):
        pass


def _ok(content="positive", usage=None):
    return _Resp(200, {"choices": [{"message": {"content": content}}], "usage": usage or {}})


@pytest.fixture(autouse=True)
def live(monkeypatch):
    monkeypatch.setattr(claude, "key_for", lambda slug: "k")
    monkeypatch.setattr(claude, "_sleep", lambda s: None)
    monkeypatch.delenv(llm_spend.ENV, raising=False)
    monkeypatch.delenv(llm_spend.CAP_ENV, raising=False)
    monkeypatch.delenv(llm_prices.PRICES_ENV, raising=False)


def test_the_writer_is_registered_paid_on_the_gate_name():
    w = llm_writers.get("claude")
    assert w.paid and w.models == (MODEL,) and w.module == "revenuechaser.core.providers.claude"
    assert llm_prices.per_mtok(MODEL) == (2.0, 10.0)


def test_the_caller_learns_that_a_reply_was_cut_3389(rawstore_tmp_db):
    usage = {}
    cut = _Resp(200, {"choices": [{"message": {"content": "{"}, "finish_reason": "length"}], "usage": {"completion_tokens": 9}})
    assert claude.complete("s", "u", client=_Client(cut), usage=usage) == "{"
    assert (usage["finish_reason"], usage["completion_tokens"]) == ("length", 9)


def test_a_spent_day_sends_nothing(rawstore_tmp_db, monkeypatch):
    monkeypatch.setenv(llm_spend.CAP_ENV, "0")
    client = _Client(_ok())
    with pytest.raises(llm_jobs.BudgetSpent):
        claude.complete("sys", "user", client=client)
    assert client.calls == 0


def test_an_answer_is_served_and_recorded_at_the_published_price(rawstore_tmp_db):
    client = _Client(_ok("negative", {"prompt_tokens": 1_000_000, "completion_tokens": 100_000}))
    assert claude.complete("sys", "user", client=client, thinking=True, use_cache=False) == "negative"
    assert client.bodies[0]["model"] == MODEL and "temperature" not in client.bodies[0]
    today = rc_calendar.today_ny().isoformat()
    row = next(r for r in ops.spend_by_day(today, today) if r["model"] == MODEL)
    assert (row["calls"], row["tokens_in"], row["tokens_out"]) == (1, 1_000_000, 100_000)
    assert row["usd_micros"] == 3 * llm_prices.MICROS          # 2 USD in + 1 USD out


def test_a_429_is_asked_once_more_and_a_5xx_never(rawstore_tmp_db):
    client = _Client(_Resp(429, {}), _ok())
    assert claude.complete("sys", "user", client=client) == "positive" and client.calls == 2
    client = _Client(_Resp(503, {}), _ok())
    with pytest.raises(llm_jobs.TransientError):
        claude.complete("sys", "user", client=client)
    assert client.calls == 1


def test_a_refused_key_is_the_auth_error_the_jobs_stop_on(rawstore_tmp_db):
    with pytest.raises(llm_jobs.AuthError):
        claude.complete("sys", "user", client=_Client(_Resp(401, {})))


def test_a_429_waits_what_the_gate_asks_not_a_fixed_two_seconds(rawstore_tmp_db, monkeypatch):
    """#2244 xs2-03-I1: the claude writer slept 2.0 s whatever Retry-After said; deepseek and evren honour it."""
    waits = []
    monkeypatch.setattr(claude, "_sleep", waits.append)
    busy = _Resp(429, {})
    busy.headers = {"Retry-After": "7"}
    client = _Client(busy, _ok())
    claude.complete("s", "u", client=client)
    assert len(waits) == 1 and 7.0 <= waits[0] <= 7.0 * 1.25


def test_a_reply_without_an_answer_is_booked_by_its_tokens(rawstore_tmp_db):
    tokens_in, tokens_out = {"prompt_tokens": 1_000_000}, {"completion_tokens": 1_000_000}
    for reply in (_ok("", tokens_in), _ok("", tokens_out), _ok("", {}),
                  _Resp(200, {"choices": [{"message": {}, "finish_reason": "length"}], "usage": tokens_out}),
                  _Resp(200, {"choices": [], "usage": tokens_in})):
        with pytest.raises(llm_jobs.Error, match="no content"):
            claude.complete("s", "u", client=_Client(reply))
    assert ops.spend_micros_today("claude") == 2 * 2_000_000 + 2 * 10_000_000


@pytest.mark.parametrize("status, text", [
    (402, "{}"), (400, '{"error": {"message": "litellm.BadRequestError: AnthropicException - {\\"error\\": {\\"message\\": '
                       '\\"Your credit balance is too low to access the Anthropic API.\\"}}"}}')])
def test_an_empty_balance_is_a_writer_that_is_down(rawstore_tmp_db, status, text):
    reply = _Resp(status, {})
    reply.text = text
    with pytest.raises(llm_jobs.TransientError, match="no balance left"):
        claude.complete("s", "u", client=_Client(reply))
    assert ops.spend_micros_today("claude") == 0


def test_a_second_attempt_asks_the_day_cap_again(rawstore_tmp_db, monkeypatch):
    monkeypatch.setenv(llm_spend.CAP_ENV, "1")
    monkeypatch.setattr(claude, "_sleep", lambda s: ops.count_spend("deepseek", "m", calls=1, usd_micros=1_000_000))
    http = _Client(_Resp(429, {}), _ok())
    with pytest.raises(llm_jobs.BudgetSpent):
        claude.complete("s", "u", client=http)
    assert http.calls == 1
