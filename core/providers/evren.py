"""EVREN chat client (#360): an OpenAI-compatible endpoint, the default Relatedness profile writer. It costs no money;
since 1 Dec 2026 each call is taken from the account's credits, which are earned and never bought.

Access order: **cache -> key -> HTTP**. There is no off-peak gate (EVREN takes double
credits on weekdays 09:00-18:00 Istanbul) and no thinking knob. The key is ``LITELLM_RC_KEY``, the LiteLLM gate key (``core.credentials``), read from the environment at call time; the
dashboard and the relatedness unit get it from ``/etc/life/secrets.env``. Base URL (``RC_EVREN_BASE``) and model
(``RC_EVREN_MODEL``, or the board's ``WRITER_MODEL``, ``core.llm_writers``) are overridable so the
end-to-end harness can point them at a mock.

One call may take :data:`DEFAULT_TIMEOUT_S` seconds (``RC_EVREN_TIMEOUT_S``). Retries follow ``core.providers.deepseek`` (D2): one retry, only when the request is known not to have run (HTTP 429
and the errors raised before it left the machine); a 5xx is final. The error classes are DeepSeek's subclasses, so
``module_relatedness.engine`` stops a run on them exactly as it does for DeepSeek (``auth`` / ``transient``).

Spend: every HTTP request sent is one call on the day's ledger under ``evren`` (``providers/spend.py``), the name
the SEC reader tool counts its asks under; each 429 is one ``http_429``, and a request that ends in
``EvrenTransientError`` or a 403 one failure (``rcdata/build/base.counts_as_failure``). The builder's asker books its
own calls and runs this client inside ``spend.owned_by_caller`` so the row is not written twice. ``calls()`` stays
the CLI's per-process total.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone
from typing import Callable

import httpx

from .. import rawstore
from ..credentials import key_for, redact
from . import deepseek, spend

logger = logging.getLogger(__name__)

PROVIDER = "evren"
DEFAULT_BASE = "http://127.0.0.1:9720/v1"  # the LiteLLM gate on homesrv (one model gate, avo 15 Nov 2026)
MODEL = os.getenv("RC_EVREN_MODEL") or "evren-deepseek-v4.1-flash"  # a name of home-server etc/litellm/config.yaml
COST_USD_PER_CALL = 0.0
MAX_ATTEMPTS = 2
# One request at a time (avo 13 Dec 2026 17:40 Amsterdam: "EVREN icin 4 paralel baglanti yapiliyor ama model bir tane
# kabul ediyor buna gore duzeltme yapalim"; measured that day: a second call to the same model gets 429 "en fazla 1
# eszamanli istek", two different models answer side by side). It was 4 from 30 Nov 2026. A pool that sends to EVREN
# stays at this; the LiteLLM gate (home-server etc/litellm/config.yaml) holds the same cap per model name.
MAX_WORKERS = 1
#: Whose turn it is to ask EVREN (``core.job_lock``). The SEC reader holds it for one request at a time and an hourly News
#: job's timer for its run (``scripts/board_fetch.py``), so a read that takes days costs News no hour.
TURN_LOCK = "evren_turn"
#: Held by a News job itself from its start to its end (``app.runners._news_at_evren``): the reader leaves the turn alone while
#: it is, so a timer that ended early gives nothing away. A lock of its own, because no process can hand its lock to another.
NEWS_LOCK = "evren_news"
# EVREN answers HTTP 503 ``model_capacity_exhausted`` with ``error.evren.resets_at`` when the shared model is full
# (measured 15 Nov 2026 10:54-10:58: 12 calls, every one refused, the run stopped as transient). Such a reply is
# waited out until ``resets_at`` (bounded) and retried up to CAPACITY_ATTEMPTS times; any other 5xx stays final. A 429
# that carries ``resets_at`` (``fair_share_limit_exceeded``) is waited out the same way.
CAPACITY_ATTEMPTS = 6
CAPACITY_WAIT_MIN_S = 5.0
CAPACITY_WAIT_MAX_S = 120.0
_CAPACITY_CODE = "model_capacity_exhausted"
#: The body code of EVREN's 402, read too because the gate between us and EVREN may answer with a status of its own.
_NO_CREDITS_CODE = "insufficient_credits"
# The over-limit 429 codes of the 17 Nov 2026 policy (the reply also names ``concurrency_limit`` and sends
# ``Retry-After``); matched without case, because the policy names them in capitals and the measured body in lower case.
_LIMIT_CODES = ("concurrency_limit_exceeded", "fair_share_limit_exceeded",
                # The box's own gate: LiteLLM's 429 when every EVREN slot of the proxy (max_parallel_requests 1,
                # shared by all EVREN callers) is in flight. A slot frees in seconds, so it is waited out the same
                # way (avo 13 Dec 2026 13:05, "Bir proxi acik ve kullaniliyor ise beklensin"; measured 12:46 that day).
                "max_parallel_requests slots in use")
_PRE_SEND_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
_calls = 0
_calls_lock = threading.Lock()


class EvrenError(deepseek.DeepSeekError):
    """An EVREN reply the caller cannot use (bad status, no content)."""


class EvrenAuthError(EvrenError, deepseek.DeepSeekAuthError):
    """The key is missing or rejected (401 / 403): the next run cannot fix it."""


class EvrenTransientError(EvrenError, deepseek.DeepSeekTransientError):
    """A 429 after the retry, a 5xx, a 402 (no credits left), or a network failure."""


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


#: How long one EVREN call may take, in seconds. 120 s was not enough for a profile over a whole document: the
#: 01:10 run of 20 Nov 2026 died on a read timeout and the night's Value Chain with it. A cold full-size profile
#: call was measured at 235 s (20 Nov 2026), so the wait is 600 s: a slow call costs the run time, a timed-out one
#: costs the answer. ``RC_EVREN_TIMEOUT_S`` raises or lowers it per process.
#: EVREN's models think inside ``max_tokens``: the gateway's own advice is never below 2048, 4096 to be safe
#: (home-server ``etc/litellm/config.yaml``). The SEC locator asked with 200 and got ``finish_reason: length`` with no
#: content -- 145 of 156 tokens were reasoning on a 240-token prompt (measured 30 Nov 2026, #1624).
MIN_OUTPUT_TOKENS = 4096
DEFAULT_TIMEOUT_S = 600.0


def timeout_s() -> float:
    """The call timeout, read from the environment at call time; the default for a missing or unreadable value."""
    try:
        got = float(os.getenv("RC_EVREN_TIMEOUT_S") or DEFAULT_TIMEOUT_S)
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return got if got > 0 else DEFAULT_TIMEOUT_S


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=timeout_s())


def calls() -> int:
    """HTTP requests sent since the process started (the CLI's per-run count; a cache hit is not one)."""
    return _calls


def _count() -> None:
    global _calls
    with _calls_lock:
        _calls += 1
    spend.count(PROVIDER, calls=1)


def _failed() -> None:
    """One request that failed for good, on the day's ledger (a transport error, a spent 429 ladder, a 5xx, a 403)."""
    spend.count(PROVIDER, failures=1)


def base_url() -> str:
    """The API base URL, read from ``RC_EVREN_BASE`` at call time (no trailing slash)."""
    return (os.getenv("RC_EVREN_BASE") or "").strip().rstrip("/") or DEFAULT_BASE


def _cache_key(system: str, user: str, model: str, extra: str = "") -> str:
    h = hashlib.sha256()
    h.update(f"{PROVIDER}\x00{model}\x00{system}\x00{user}".encode("utf-8"))
    if extra:                        # a default ask keeps its old key, so the held cache still answers
        h.update(f"\x00{extra}".encode("utf-8"))
    return h.hexdigest()[:32]


def _cache_put(key: str, content: str, meta: dict) -> None:
    """Durable cache write (``llm_cache``), the reply naming its provider. Never raises."""
    try:
        rawstore.ensure_table("llm_cache")
        rawstore.write_rows("llm_cache", [{
            "cache_key": key, "ticker": (meta.get("ticker") or "").upper(), "cik": str(meta.get("cik") or ""),
            "model": meta.get("model") or MODEL, "thinking": 0, "effort": "", "prompt_version": meta.get("prompt_version") or "",
            "input_hash": key,
            "response": {"content": content, "usage": meta.get("usage") or {}, "provider": PROVIDER},
            "fetched_at": time.time(), "status": "ok",
        }])
    except Exception as exc:  # noqa: BLE001 - a cache write must not fail the call
        logger.warning("llm_cache write failed: %s", exc)


def _scrub(text: str, key: str) -> str:
    """``text`` without the key this call sent (maybe a caller's), then without every configured key (#2244)."""
    return redact(text.replace(key, "[key]") if key else text)


def complete(system: str, user: str, *, thinking: bool = False,
             reasoning_effort: str | None = None,
             temperature: float = 0.0, max_tokens: int = 1500,
             json_mode: bool = True, use_cache: bool = True,
             client: httpx.Client | None = None, now=None,
             ticker: str | None = None, cik=None,
             prompt_version: str | None = None,
             validate: Callable[[str], bool] | None = None,
             model: str | None = None, usage: dict | None = None,
             capacity_attempts: int | None = None, wait: Callable[[float], None] | None = None) -> str:
    """One chat completion: cache, then the key, then HTTP. ``capacity_attempts``: how often a full model is waited out
    (:data:`CAPACITY_ATTEMPTS`); a job whose backup writer is ready asks for fewer (:mod:`core.llm_backup`). ``wait`` waits
    every pause between two tries out in the caller's way (it may raise, which ends the call); by default the thread sleeps. ``thinking`` / ``reasoning_effort`` / ``now`` are
    accepted for the writer signature and not sent. ``model`` is the board's
    (#360), else ``MODEL``; it is a parameter, never a module-level swap."""
    model = model or MODEL
    waits = CAPACITY_ATTEMPTS if capacity_attempts is None else max(0, min(capacity_attempts, CAPACITY_ATTEMPTS))
    # A sent temperature or a plain-text ask changes the answer, so it is part of the key (as deepseek.py, #2352).
    extra = "\x00".join(([f"temperature={float(temperature)!r}"] if temperature != 0.0 else [])
                         + ([] if json_mode else ["json_mode=0"]))
    key = _cache_key(system, user, model, extra)
    if use_cache:
        hit = deepseek._cache_get(key)
        if hit is not None:
            return hit

    api_key = key_for("evren")
    if not api_key:
        raise EvrenAuthError("The LiteLLM gate key is missing. Set LITELLM_RC_KEY in /etc/life/secrets.env "
                             "(see core/credentials.py).")

    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max(max_tokens, MIN_OUTPUT_TOKENS), "temperature": temperature, "stream": False}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    own = client is None
    if own:
        client = _new_client()
    url = f"{base_url()}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        capacity = 0                       # 503 capacity waits, counted apart from MAX_ATTEMPTS
        for attempt in range(1, MAX_ATTEMPTS + waits + 1):
            _count()
            try:
                r = client.post(url, json=body, headers=headers)
            except _PRE_SEND_ERRORS as exc:
                if attempt - capacity < MAX_ATTEMPTS:
                    (wait or _sleep)(deepseek._retry_delay(None, attempt))
                    continue
                _failed()
                raise EvrenTransientError(f"EVREN request failed: {_scrub(str(exc), api_key)}") from exc
            except httpx.HTTPError as exc:      # the request may have run: never replayed
                _failed()
                raise EvrenTransientError(f"EVREN request failed: {_scrub(str(exc), api_key)}") from exc
            text = _scrub((r.text or "")[:300], api_key)
            if r.status_code == 429:
                spend.count(PROVIDER, http_429=1)
            if r.status_code == 429 and _over_limit(r.text or "") and capacity < waits:
                # The account's concurrency or fair share is full (measured 15 Nov 2026 11:15 with 4 workers): wait
                # for Retry-After or the reset like a capacity 503, not the two-second 429 retry.
                capacity += 1
                (wait or _sleep)(_capacity_wait(r))
                continue
            if r.status_code == 429:
                if attempt - capacity < MAX_ATTEMPTS:
                    (wait or _sleep)(deepseek._retry_delay(r, attempt))
                    continue
                _failed()
                raise EvrenTransientError(f"EVREN HTTP 429: {text}")
            if r.status_code == 503 and _CAPACITY_CODE in (r.text or "") and capacity < waits:
                capacity += 1
                (wait or _sleep)(_capacity_wait(r))
                continue
            if 500 <= r.status_code < 600:
                _failed()
                raise EvrenTransientError(f"EVREN HTTP {r.status_code}: {text}")
            if r.status_code == 402 or (r.status_code >= 400 and _NO_CREDITS_CODE in (r.text or "").lower()):
                # The account's credits are used up (EVREN bills every call since 1 Dec 2026): no next call can do
                # better, so the run stops as for a writer that is down and no company is marked as a failed try.
                raise EvrenTransientError(f"EVREN HTTP {r.status_code}, the account has no credits left: {text}")
            if r.status_code in (401, 403):
                if r.status_code == 403:
                    _failed()
                raise EvrenAuthError(f"EVREN rejected the API key (HTTP {r.status_code}). "
                                     f"Check LITELLM_RC_KEY (the gate key) in /etc/life/secrets.env and re-run.")
            if r.status_code >= 400:
                raise EvrenError(f"EVREN HTTP {r.status_code}: {text}")
            return _finish(r, key, use_cache, validate, ticker, cik, prompt_version, model, api_key, usage)
        raise EvrenError("EVREN request failed")  # pragma: no cover - the loop always returns or raises
    finally:
        if own:
            client.close()


def _over_limit(text: str) -> bool:
    """True for a 429 that says the account is over its open-request limit: it names a reset time or a limit code."""
    low = text.lower()
    return "resets_at" in low or any(code in low for code in _LIMIT_CODES)


def _capacity_wait(r) -> float:
    """Seconds to wait before a capacity retry, within the capacity bounds: a usable ``Retry-After`` header first,
    else the time until the reply's ``error.evren.resets_at`` (plus one), else the lower bound."""
    try:
        wait = float((r.headers.get("Retry-After") or "").strip())
        if math.isfinite(wait) and wait >= 0:
            return min(CAPACITY_WAIT_MAX_S, max(CAPACITY_WAIT_MIN_S, wait))
    except (ValueError, AttributeError):
        pass
    try:
        raw = r.json()["error"]["evren"]["resets_at"]
        until = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        wait = (until - datetime.now(timezone.utc)).total_seconds() + 1.0
    except (ValueError, KeyError, TypeError, AttributeError):
        wait = CAPACITY_WAIT_MIN_S
    return min(CAPACITY_WAIT_MAX_S, max(CAPACITY_WAIT_MIN_S, wait))


def _finish(r, key: str, use_cache: bool, validate, ticker, cik, prompt_version, model: str, api_key: str,
            usage: dict | None = None) -> str:
    try:
        data = r.json()
    except ValueError as exc:
        raise EvrenError(f"EVREN returned a reply that is not JSON: {_scrub((r.text or '')[:300], api_key)}") from exc
    choices = data.get("choices") if isinstance(data, dict) else None
    first = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if usage is not None:            # before the content check: a cut reply spent its tokens too (#2273 item 15)
        if isinstance(data, dict) and isinstance(data.get("usage"), dict):
            usage.update(data["usage"])  # the caller's own count (the SEC reader tool stores tokens per answer)
        usage["finish_reason"] = first.get("finish_reason") if isinstance(first, dict) else None
        usage["model"] = data.get("model") if isinstance(data, dict) else None   # the one that answered (#2719)
    if not content:
        if isinstance(first, dict) and first.get("finish_reason") == "length":
            raise EvrenError("EVREN cut the reply at max_tokens (finish_reason length) before any content: "
                             f"{_scrub(str(data.get('usage'))[:200], api_key)}")
        raise EvrenError(f"EVREN returned no content: {_scrub(str(data)[:300], api_key)}")
    cacheable = use_cache
    if cacheable and validate is not None:
        try:
            cacheable = bool(validate(content))
        except Exception as exc:  # noqa: BLE001 - a caller's bug must not lose the answer
            logger.warning("evren validate hook raised %s: %s; not caching", type(exc).__name__, exc)
            cacheable = False
    if cacheable:
        _cache_put(key, content, {"usage": data.get("usage"), "ticker": ticker, "cik": cik,
                                  "prompt_version": prompt_version, "model": model})
    return content


__all__ = ["complete", "calls", "EvrenError", "EvrenAuthError", "EvrenTransientError", "MODEL", "MAX_ATTEMPTS",
           "COST_USD_PER_CALL", "base_url"]
