"""EVREN chat client (#360): request shape, key handling, retry, cache, no off-peak gate (no live network)."""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import rawstore
from revenuechaser.core.providers import deepseek, evren

KEY = "sentinel-evren-key-360"


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)
        self.headers: dict = {}

    def json(self):
        return self._payload


class _Client:
    """Answers each ``post`` from a script (the last step repeats)."""

    def __init__(self, *script):
        self._script = list(script)
        self.posts: list[dict] = []

    def post(self, url, **k):
        self.posts.append({"url": url, "json": k.get("json"), "headers": dict(k.get("headers") or {})})
        return self._script.pop(0) if len(self._script) > 1 else self._script[0]

    def close(self):
        pass


def _ok(content='{"products": ["x"]}'):
    return _Resp(200, {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 3}})


@pytest.fixture(autouse=True)
def _env(monkeypatch, rawstore_tmp_db):
    monkeypatch.setenv("LITELLM_RC_KEY", KEY)
    monkeypatch.delenv("RC_EVREN_BASE", raising=False)
    monkeypatch.setattr(evren, "_sleep", lambda s: None)


def test_the_request_is_an_openai_style_json_completion():
    c = _Client(_ok())
    assert evren.complete("sys", "user", client=c, use_cache=False) == '{"products": ["x"]}'
    post = c.posts[0]
    assert post["url"] == "http://127.0.0.1:9720/v1/chat/completions"  # the LiteLLM gate
    body = post["json"]
    assert body["model"] == evren.MODEL == "evren-deepseek-v4.1-flash" and body["response_format"] == {"type": "json_object"}
    assert body["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]
    assert "thinking" not in body                       # a DeepSeek-only knob
    assert post["headers"]["Authorization"] == f"Bearer {KEY}"



def test_a_small_output_limit_is_raised_to_leave_room_for_the_thinking():
    # #1624: the locator's 200 tokens were spent on reasoning and the reply came back empty with finish_reason length.
    c = _Client(_ok())
    evren.complete("sys", "user", client=c, use_cache=False, max_tokens=200)
    evren.complete("sys", "user2", client=c, use_cache=False, max_tokens=8000)
    assert [p["json"]["max_tokens"] for p in c.posts] == [evren.MIN_OUTPUT_TOKENS, 8000]

def test_the_base_url_is_read_at_call_time(monkeypatch):
    monkeypatch.setenv("RC_EVREN_BASE", "http://127.0.0.1:9/v1/")
    c = _Client(_ok())
    evren.complete("s", "u", client=c, use_cache=False)
    assert c.posts[0]["url"] == "http://127.0.0.1:9/v1/chat/completions"


def test_a_missing_key_makes_no_request_and_names_the_variable(monkeypatch):
    monkeypatch.delenv("LITELLM_RC_KEY")
    c = _Client(_ok())
    with pytest.raises(evren.EvrenAuthError, match="LITELLM_RC_KEY"):
        evren.complete("s", "u", client=c, use_cache=False)
    assert c.posts == []


def test_a_rejected_key_names_the_variable_never_the_value():
    c = _Client(_Resp(401, text=f"bad key {KEY}"))
    with pytest.raises(evren.EvrenAuthError) as exc:
        evren.complete("s", "u", client=c, use_cache=False)
    assert "LITELLM_RC_KEY" in str(exc.value) and KEY not in str(exc.value)


def test_the_engine_catches_evren_failures_as_the_writer_failures():
    # build_profiles stops on DeepSeek's auth / transient classes; EVREN's are those classes.
    assert issubclass(evren.EvrenAuthError, deepseek.DeepSeekAuthError)
    assert issubclass(evren.EvrenTransientError, deepseek.DeepSeekTransientError)
    assert issubclass(evren.EvrenError, deepseek.DeepSeekError)


def test_a_429_is_retried_once():
    c = _Client(_Resp(429, text="slow down"), _ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 2


def _capacity(resets_at="2020-01-01T00:00:00Z"):
    return _Resp(503, {"error": {"message": "Model şu anda dolu", "type": "api_error", "code": "model_capacity_exhausted",
                                 "evren": {"resets_at": resets_at}}})


def test_a_capacity_503_is_waited_out_and_retried(monkeypatch):
    waits = []
    monkeypatch.setattr(evren, "_sleep", waits.append)
    c = _Client(_capacity(), _ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 2 and waits == [evren.CAPACITY_WAIT_MIN_S]      # a past resets_at waits the floor


def test_a_caller_may_wait_a_full_model_out_in_its_own_way(monkeypatch):
    slept, waits = [], []
    monkeypatch.setattr(evren, "_sleep", slept.append)
    c = _Client(_capacity(), _over_limit("fair_share_limit_exceeded"), _ok())
    assert evren.complete("s", "u", client=c, use_cache=False, wait=waits.append)
    assert waits == [evren.CAPACITY_WAIT_MIN_S, 7.0] and slept == []


def test_a_fair_share_429_with_a_reset_time_is_waited_out_not_retried_at_once(monkeypatch):
    waits = []
    monkeypatch.setattr(evren, "_sleep", waits.append)
    busy = _Resp(429, {"error": {"message": "Model şu an yoğun", "type": "rate_limit_error",
                                 "code": "fair_share_limit_exceeded", "evren": {"resets_at": "2020-01-01T00:00:00Z"}}})
    c = _Client(busy, busy, _ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 3 and waits == [evren.CAPACITY_WAIT_MIN_S] * 2


def _over_limit(code, retry_after="7"):
    r = _Resp(429, {"error": {"message": "limit", "type": "rate_limit_error", "code": code, "concurrency_limit": 8}})
    r.headers = {"Retry-After": retry_after}
    return r


@pytest.mark.parametrize("code", ["CONCURRENCY_LIMIT_EXCEEDED", "FAIR_SHARE_LIMIT_EXCEEDED"])
def test_an_over_limit_429_waits_its_retry_after_and_is_not_a_failure(monkeypatch, code):
    # EVREN's 17 Nov 2026 policy: over the open-request limit is a 429 with one of these codes and Retry-After.
    waits = []
    monkeypatch.setattr(evren, "_sleep", waits.append)
    c = _Client(_over_limit(code), _over_limit(code), _over_limit(code), _ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 4 and waits == [7.0] * 3


def test_a_full_gate_429_waits_for_a_slot(monkeypatch):
    # The body LiteLLM sent on 13 Dec 2026 12:46 when the proxy's 4 EVREN slots were all in flight.
    waits = []
    monkeypatch.setattr(evren, "_sleep", waits.append)
    full = _Resp(429, {"error": {"message": "litellm.RateLimitError: Deployment has all max_parallel_requests slots in "
                                            "use. Deployment model_group=evren-deepseek-v4.1-flash already has "
                                            "max_parallel_requests=4 requests in flight.", "code": "429"}})
    c = _Client(full, full, full, _ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 4 and waits == [evren.CAPACITY_WAIT_MIN_S] * 3


def test_the_retry_after_wait_is_bounded():
    assert evren._capacity_wait(_over_limit("x", "9999")) == evren.CAPACITY_WAIT_MAX_S
    assert evren._capacity_wait(_over_limit("x", "0")) == evren.CAPACITY_WAIT_MIN_S
    assert evren._capacity_wait(_over_limit("x", "soon")) == evren.CAPACITY_WAIT_MIN_S


def test_evren_takes_one_request_at_a_time():
    # The EVREN account takes one open request per model (avo 13 Dec 2026).
    assert evren.MAX_WORKERS == 1


def test_a_capacity_503_that_never_clears_is_transient_after_its_own_budget():
    c = _Client(_capacity())
    with pytest.raises(evren.EvrenTransientError):
        evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 1 + evren.CAPACITY_ATTEMPTS


def test_the_capacity_wait_is_bounded():
    assert evren._capacity_wait(_capacity("2099-01-01T00:00:00Z")) == evren.CAPACITY_WAIT_MAX_S
    assert evren._capacity_wait(_Resp(503, text="down")) == evren.CAPACITY_WAIT_MIN_S


def test_a_5xx_is_final():
    c = _Client(_Resp(503, text="down"), _ok())
    with pytest.raises(evren.EvrenTransientError):
        evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 1


@pytest.mark.parametrize("status, body", [
    (402, "Yetersiz kredi."), (400, '{"error": {"code": "insufficient_credits"}}')])     # EVREN's own; through the gate
def test_no_credits_left_stops_the_run_and_is_no_bad_answer_of_one_company(status, body):
    """A 402 is the account's, not the company's: as an ordinary error a run went on and marked every next company."""
    c = _Client(_Resp(status, text=body), _ok())
    with pytest.raises(evren.EvrenTransientError, match="no credits left"):
        evren.complete("s", "u", client=c, use_cache=False)
    assert len(c.posts) == 1


def test_a_reply_is_cached_under_its_own_provider():
    c = _Client(_ok())
    evren.complete("s", "u", client=c, ticker="AAA")
    assert evren.complete("s", "u", client=c, ticker="AAA") == '{"products": ["x"]}'
    assert len(c.posts) == 1
    rows = rawstore.get_all("llm_cache")
    assert [r["model"] for r in rows] == [evren.MODEL] and rows[0]["response"]["provider"] == "evren"
    # The same prompt to DeepSeek is another key: the two providers never share a reply.
    assert evren._cache_key("s", "u", evren.MODEL) != deepseek._cache_key("s", "u", False, evren.MODEL)


def test_there_is_no_off_peak_gate(monkeypatch):
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: (_ for _ in ()).throw(AssertionError("gated")))
    c = _Client(_ok())
    assert evren.complete("s", "u", client=c, use_cache=False)
    assert evren.COST_USD_PER_CALL == 0.0


def test_an_echoed_key_never_reaches_an_error_message():
    """Review nit3 (PR 362): the 'not JSON' and 'no content' messages are scrubbed like every other path."""
    class _Bad(_Resp):
        def json(self):
            raise ValueError("not json")

    for resp in (_Bad(200, text=f"echo {KEY}"), _Resp(200, {"choices": [], "echo": KEY})):
        with pytest.raises(evren.EvrenError) as exc:
            evren.complete("s", "u", client=_Client(resp), use_cache=False)
        assert KEY not in str(exc.value)


def test_a_reply_cut_at_max_tokens_names_the_cut_and_still_counts_its_tokens():
    """#2273 item 15: an empty reply that stopped at ``max_tokens`` is named as a cut, not a bare 'no content', and the
    caller's ``usage`` holds the tokens it spent (the stored row said 0 for a call that used the whole budget)."""
    cut = _Resp(200, {"choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                      "usage": {"prompt_tokens": 900, "completion_tokens": 6000}})
    usage: dict = {}
    with pytest.raises(evren.EvrenError, match="max_tokens") as exc:
        evren.complete("s", "u", client=_Client(cut), use_cache=False, usage=usage)
    assert "no content" not in str(exc.value)
    assert usage["completion_tokens"] == 6000 and usage["finish_reason"] == "length"
    # Guards: an empty reply for another reason keeps its old words, and a JSON body that is not an object stays an
    # EvrenError (one empty attempt), never an AttributeError that stops the run (review of PR 2587, M1).
    empty = _Resp(200, {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]})
    for resp in (empty, _Resp(200, [1]), _Resp(200, "text")):  # _Resp turns a falsy payload into {}
        with pytest.raises(evren.EvrenError, match="returned no content"):
            evren.complete("s", "u", client=_Client(resp), use_cache=False, usage={})
