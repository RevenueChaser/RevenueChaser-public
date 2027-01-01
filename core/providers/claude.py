"""Claude through the LiteLLM gate: the paid writer avo picked for the News headline sentiment (13 Dec 2026).

avo 13 Dec 2026 19:30 Amsterdam, verbatim: "evet, news sentiment için Claude A anahtarıyla Sonnet kullanılsın".
The gate holds the account A key (home-server ``etc/litellm/config.yaml``, model names ending ``-a``); this module
only ever sees the gate key ``LITELLM_RC_KEY``. The model is the gate's ``claude-sonnet-5-5-high-a``: Sonnet 5.5 at
high effort, avo's pick after NS01 (13 Dec 2026 21:20 Amsterdam, "A" to "Sonnet high ile çalışsın").

Access order: **money gate -> HTTP**. There is no off-peak window (Anthropic has no peak price) and no cache (the
one caller asks each headline once). The day cap and the record are :mod:`core.llm_spend`'s, shared with DeepSeek.
The errors are DeepSeek's classes (:mod:`core.llm_jobs` resolves its shared names there), so a job that stops on
``llm_jobs.BudgetSpent`` or ``llm_jobs.AuthError`` stops on this writer alike.

Retries: as DeepSeek's D2, a call is sent again only when it cannot have run: an HTTP 429 or an error raised before
the request left the machine. A 5xx or a failure after the send may already be billed and ends the call.
"""
from __future__ import annotations

import time

import httpx

from .. import llm_spend
from ..credentials import key_for, redact
from .deepseek import (BudgetSpentError, DeepSeekAuthError, DeepSeekError, DeepSeekTransientError, _retry_delay,
                       PeakHoursError, no_balance)

DEFAULT_BASE = "http://127.0.0.1:9720/v1"
MODEL = "claude-sonnet-5-5-high-a"
SLUG = "claude"
MAX_ATTEMPTS = 2
_PRE_SEND_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
_sleep = time.sleep


def base_url() -> str:
    return DEFAULT_BASE


def _scrub(text: str) -> str:
    secret = key_for(SLUG)
    return redact(text.replace(secret, "[key]") if secret else text)     # and every other key (#2244 xs2-35-I4)


def complete(system: str, user: str, *, max_tokens: int = 1500, json_mode: bool = False,
             client: httpx.Client | None = None, model: str | None = None, usage: dict | None = None,
             **_ignored) -> str:
    """One chat completion. ``thinking``, ``use_cache`` and the DeepSeek-only arguments are accepted and ignored:
    the effort is in the gate's model name, and nothing is cached."""
    model = model or MODEL
    _gate(model)
    api_key = key_for(SLUG)
    if not api_key:
        raise DeepSeekAuthError("The LiteLLM gate key is missing. Set LITELLM_RC_KEY (see core/credentials.py).")
    body = {"model": model, "max_tokens": max_tokens, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    own = client is None
    if own:
        client = httpx.Client(timeout=120)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if attempt > 1:
                _gate(model)                         # another job may have spent the day's money in the wait (#3377)
            try:
                r = client.post(f"{base_url()}/chat/completions", json=body, headers=headers)
            except _PRE_SEND_ERRORS as exc:
                if attempt < MAX_ATTEMPTS:
                    _sleep(_retry_delay(None, attempt))
                    continue
                raise DeepSeekTransientError(f"Claude request failed: {_scrub(str(exc))}") from exc
            except httpx.HTTPError as exc:   # the request may have run: never replayed
                raise DeepSeekTransientError(f"Claude request failed: {_scrub(str(exc))}") from exc
            if r.status_code == 429 and attempt < MAX_ATTEMPTS:
                _sleep(_retry_delay(r, attempt))     # the gate's Retry-After, as deepseek and evren (#2244 xs2-03-I1)
                continue
            if r.status_code in (401, 403):
                raise DeepSeekAuthError(f"The gate refused the key for {model} (HTTP {r.status_code}).")
            if no_balance(r):                        # as DeepSeek's: the run moves to its backup or stops (#3377)
                raise DeepSeekTransientError(
                    f"Claude HTTP {r.status_code}, the account has no balance left: {_scrub(r.text[:300])}")
            if r.status_code == 429 or r.status_code >= 500:
                raise DeepSeekTransientError(f"Claude HTTP {r.status_code}: {_scrub(r.text[:300])}")
            if r.status_code >= 400:
                raise DeepSeekError(f"Claude HTTP {r.status_code}: {_scrub(r.text[:300])}")
            return _finish(r, model, usage)
        raise DeepSeekError("Claude request failed")  # pragma: no cover - the loop returns or raises
    finally:
        if own:
            client.close()


def _gate(model: str) -> None:
    spent = llm_spend.refusal(model)
    if spent is not None:
        raise BudgetSpentError(spent)


def _finish(r, model: str, usage: dict | None) -> str:
    try:
        data = r.json()
    except ValueError as exc:
        raise DeepSeekError(f"Claude returned an unexpected reply: {_scrub(r.text[:300])}") from exc
    if not isinstance(data, dict):
        raise DeepSeekError(f"Claude returned an unexpected reply: {_scrub(r.text[:300])}")
    finish = None
    try:
        finish = data["choices"][0].get("finish_reason")
        content = data["choices"][0]["message"]["content"]
    except (AttributeError, KeyError, IndexError, TypeError):
        content = None                               # booked below by its tokens all the same
    if usage is not None:
        if isinstance(data.get("usage"), dict):
            usage.update(data["usage"])
        usage["finish_reason"] = finish              # as the two other clients say it: "length" is a reply cut short
    tokens_in, tokens_out = llm_spend.tokens_of(data.get("usage"))
    if content or tokens_in or tokens_out:       # a reply cut before its answer is billed too, as DeepSeek's (#3377)
        llm_spend.record(SLUG, model, calls=1, tokens_in=tokens_in, tokens_out=tokens_out)
    if not content:
        raise DeepSeekError(f"Claude returned no content: {_scrub(r.text[:300])}")
    return content


__all__ = ["complete", "MODEL", "BudgetSpentError", "DeepSeekError", "DeepSeekAuthError", "DeepSeekTransientError",
           "PeakHoursError", "base_url"]
