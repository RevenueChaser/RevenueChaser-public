"""DeepSeek chat client with an off-peak gate and a local result cache.

Access order is deliberate: **cache -> off-peak gate -> money gate -> HTTP**. A cached answer
is served even at peak (it costs nothing); a cache miss at peak raises
``PeakHoursError`` without making a request, so the caller stops and resumes on
the next off-peak run instead of paying the peak rate.

The money gate is ``core.llm_spend``: the day's recorded spend against the box's
USD day cap, so a paid answer is also recorded here (#166). The off-peak gate is
``core.offpeak``; neither sleeps. The Hermes usage card can lift the off-peak one
for the current peak window only (``peak_override_active``). The key is ``LITELLM_RC_KEY`` (the LiteLLM gate)
(see ``core.credentials``); base URL and model are env-overridable so the
end-to-end harness can point them at a mock. The base URL is read when a call
is made (``base_url()``), so a test or a restarted job sees a changed value.

Retries (D2): at most ``MAX_ATTEMPTS`` calls. A call is repeated only when the
request is known not to have run: HTTP 429 and the errors raised before the
request left the machine (connect error, connect timeout, pool timeout). A 5xx
or a failure after the send may already be billed, so those end the call at
once as ``DeepSeekTransientError``. The wait between attempts is jittered and
never above ``_MAX_DELAY`` seconds.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import random
import re
import time
from pathlib import Path
from typing import Callable

import httpx

from .. import llm_prices, llm_spend, offpeak, rawstore
from ..credentials import key_for, redact

logger = logging.getLogger(__name__)

DEFAULT_BASE = "http://127.0.0.1:9720/v1"  # the LiteLLM gate on homesrv (one model gate, avo 15 Nov 2026)
MODEL = os.getenv("RC_DEEPSEEK_MODEL") or "deepseek-v4-flash"  # a name of home-server etc/litellm/config.yaml
MAX_ATTEMPTS = 2        # one call and at most one retry (a retried 429 is not billed)
_RETRY_BASE = 2.0       # seconds; the first retry waits uniform(0, _RETRY_BASE)
#: What an account without money is told when the gate changes the 402 to a 400: DeepSeek's words and Claude's, only where the
#: provider's own message starts, so an error that quotes a headline with these words is not taken for it.
_NO_BALANCE = re.compile(r'(?:^|exception - |message\\*"\s*:\s*\\*")\s*(?:insufficient balance|your credit balance is too low)', re.I)
_MAX_DELAY = 30.0       # no wait is ever longer than this, whatever the server asks
_RETRY_AFTER_JITTER = 0.25
# Raised before the request left the machine: sending it again cannot bill twice.
#: The room a model picked by its ``-think`` name gets at least: it thinks inside ``max_tokens``, and a job that was written
#: without thinking asks for as little as 200 (``evren.MIN_OUTPUT_TOKENS`` is the same floor for the same reason).
THINK_MIN_TOKENS = 4096
_PRE_SEND_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

# Patch points for tests (a test that cares about the delays patches these).
_sleep = time.sleep
_random = random.random


class DeepSeekError(RuntimeError):
    """A non-recoverable DeepSeek call failure (missing key, bad response)."""


class DeepSeekAuthError(DeepSeekError):
    """The API key was rejected (401/403). Callers should stop, not retry."""


class DeepSeekTransientError(DeepSeekError):
    """429 / 5xx / timeout / connection failure: the service, not the request."""


class BudgetSpentError(DeepSeekError):
    """The paid-call day cap is spent (or cannot be checked): raised instead of calling the API (#166).

    A ``DeepSeekError`` so that a caller which already stops on one stops on this, and its own class so a run can
    say *budget* and not *peak*: the two boundaries free at different times. Nothing was sent, so the call costs
    nothing and is not counted anywhere.
    """

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"DeepSeek call skipped: {reason}.")


class WriterHeldError(BudgetSpentError):
    """A run that may ask no writer now (``core.llm_backup``): nothing was sent, and ``reason`` is the whole message."""

    def __init__(self, reason: str):
        self.reason = reason
        RuntimeError.__init__(self, reason)


class PeakHoursError(RuntimeError):
    """Raised instead of calling the API during peak billing hours."""

    def __init__(self, next_off_peak):
        self.next_off_peak = next_off_peak
        super().__init__(
            f"DeepSeek peak hours — call skipped. Next off-peak: "
            f"{next_off_peak.strftime('%Y-%m-%d %H:%M')} UTC."
        )


def base_url() -> str:
    """The API base URL, read from ``RC_DEEPSEEK_BASE`` at call time (no trailing slash)."""
    return (os.getenv("RC_DEEPSEEK_BASE") or "").strip().rstrip("/") or DEFAULT_BASE


def wire_model(model: str, thinking: bool) -> str:
    """DeepSeek's thinking is one switch on the gate (home-server etc/litellm/config.yaml): the ``-think`` / ``-nothink``
    name of ``model``. A name that already says it is sent as it is."""
    if model.endswith(("-think", "-nothink")):
        return model
    return f"{model}-{'think' if thinking else 'nothink'}"


def off_peak_only() -> bool:
    """Whether the off-peak gate is active (default on)."""
    return (os.getenv("RC_DEEPSEEK_OFF_PEAK_ONLY", "1").strip() or "1") != "0"


def gate_file() -> Path:
    """The peak-override file the Hermes usage card writes.

    ``DEEPSEEK_GATE_FILE`` wins; otherwise ``<HERMES_HOME>/deepseek_gate.json``,
    defaulting to ``%LOCALAPPDATA%/hermes`` (Windows) or ``~/.hermes``.
    """
    env = os.getenv("DEEPSEEK_GATE_FILE")
    if env:
        return Path(env)
    home = os.getenv("HERMES_HOME")
    if not home:
        local = os.getenv("LOCALAPPDATA")
        home = str(Path(local) / "hermes") if local else str(Path.home() / ".hermes")
    return Path(home) / "deepseek_gate.json"


def peak_override_active(now=None) -> bool:
    """True while the user has allowed peak-hour calls from the usage card.

    The card writes ``{"allowPeak": true, "until": <epoch s>}`` with ``until`` =
    the end of the current peak window, so the override lapses by itself. A
    missing, unreadable or expired file means "not allowed" (fail closed).
    """
    try:
        data = json.loads(gate_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data.get("allowPeak"):
        return False
    ts = offpeak._as_utc(now).timestamp() if now is not None else time.time()
    try:
        return float(data.get("until") or 0) > ts
    except (TypeError, ValueError):
        return False


def peak_blocked(now=None) -> bool:
    """The one gate every caller uses: off-peak-only mode, at peak, no override."""
    return off_peak_only() and not offpeak.is_off_peak(now) and not peak_override_active(now)


def _cache_key(system: str, user: str, thinking: bool, model: str,
               effort: str | None = None, extra: str = "") -> str:
    h = hashlib.sha256()
    h.update(f"{model}\x00{int(thinking)}\x00{effort or ''}\x00{system}\x00{user}".encode("utf-8"))
    if extra:                                  # only a non-default ask: every default key stays byte for byte
        h.update(f"\x00{extra}".encode("utf-8"))
    return h.hexdigest()[:32]


def _cache_get(key: str) -> str | None:
    """Durable cache read (``llm_cache`` table). Never raises."""
    try:
        row = rawstore.get("llm_cache", key)
    except Exception:  # noqa: BLE001 - table may not exist yet
        return None
    if not row:
        return None
    resp = row.get("response")
    if isinstance(resp, dict):
        return resp.get("content")
    if isinstance(resp, str):
        try:
            return json.loads(resp).get("content")
        except (json.JSONDecodeError, TypeError):
            return None
    return None


def _cache_put(key: str, content: str, meta: dict) -> None:
    """Durable cache write (``llm_cache`` table)."""
    try:
        rawstore.ensure_table("llm_cache")
        rawstore.write_rows("llm_cache", [{
            "cache_key": key,
            "ticker": (meta.get("ticker") or "").upper(),
            "cik": str(meta.get("cik") or ""),
            "model": meta.get("model") or MODEL,
            "thinking": int(bool(meta.get("thinking"))),
            "effort": meta.get("effort") or "",
            "prompt_version": meta.get("prompt_version") or "",
            "input_hash": meta.get("input_hash") or key,
            "response": {"content": content, "usage": meta.get("usage") or {}},
            "fetched_at": time.time(),
            "status": meta.get("status") or "ok",
        }])
    except Exception as exc:  # noqa: BLE001 - a cache write must not fail the call
        logger.warning("llm_cache write failed: %s", exc)


def _retry_delay(resp, attempt: int) -> float:
    """Seconds to wait before retry number ``attempt`` (1-based), never above ``_MAX_DELAY``.

    A usable ``Retry-After`` (a finite, non-negative number of seconds) gets up
    to 25% jitter on top and is then capped. Anything else (no header, an HTTP
    date, ``nan``, a negative number) falls back to full-jitter backoff,
    ``uniform(0, _RETRY_BASE * 2**(attempt-1))``. The cap comes last, so the
    jitter cannot push a wait past it.
    """
    raw = (resp.headers.get("Retry-After") or "").strip() if resp is not None else ""
    if raw:
        try:
            wait = float(raw)
        except ValueError:
            wait = math.nan
        if math.isfinite(wait) and wait >= 0:
            return min(_MAX_DELAY, wait * (1 + _RETRY_AFTER_JITTER * _random()))
    return min(_MAX_DELAY, _random() * _RETRY_BASE * 2.0 ** min(max(attempt - 1, 0), 16))


def complete(system: str, user: str, *, thinking: bool = False,
             reasoning_effort: str | None = None,
             temperature: float = 0.0, max_tokens: int = 1500,
             json_mode: bool = True, use_cache: bool = True,
             client: httpx.Client | None = None, now=None,
             ticker: str | None = None, cik=None,
             prompt_version: str | None = None,
             validate: Callable[[str], bool] | None = None,
             model: str | None = None, usage: dict | None = None) -> str:
    """One chat completion. Cache first, then the off-peak gate, then the money gate, then HTTP.

    In thinking mode ``temperature`` is omitted (the API ignores it) and
    ``reasoning_effort`` (``low`` / ``high`` / ``max``) is forwarded; reasoning
    tokens count against ``max_tokens``, so callers should budget generously.

    ``validate`` lets the caller veto an answer it cannot use (for example a
    reply that is not the JSON it asked for). When it returns False, or raises,
    the content is still returned but not cached, so the next call asks again
    instead of replaying the bad answer from ``llm_cache``.
    """
    effort = (reasoning_effort or "").lower() or None
    model = model or MODEL                 # the board's model (#360), a parameter, never a module-level swap
    if model.endswith("-nothink"):         # the picked name says it, whatever the job's code asks for
        thinking = False
    elif model.endswith("-think"):
        thinking, max_tokens = True, max(max_tokens, THINK_MIN_TOKENS)
    # A sent temperature or a plain-text ask changes the answer, so it is part of the key (#2352 PD-rc-a-2-F5).
    # ``max_tokens`` is not: it only cuts an answer short, and a cut answer fails ``validate`` and is not cached.
    extra = "\x00".join(([f"temperature={temperature!r}"] if not thinking and temperature != 0.0 else [])
                         + ([] if json_mode else ["json_mode=0"]))
    key = _cache_key(system, user, thinking, model, effort, extra)
    if use_cache:
        hit = _cache_get(key)
        if hit is not None:
            return hit

    _gates(model, now)

    api_key = key_for("deepseek")
    if not api_key:
        raise DeepSeekAuthError(
            "The LiteLLM gate key is missing. Set LITELLM_RC_KEY (see core/credentials.py).")

    body = {
        "model": wire_model(model, thinking),
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "stream": False,
    }
    if thinking:
        if effort:
            body["reasoning_effort"] = effort
    else:
        body["temperature"] = temperature
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    own = client is None
    if own:
        client = httpx.Client(timeout=120)
    url = f"{base_url()}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if attempt > 1:
                _gates(model, now)       # the wait may have reached the peak hours or another job the cap (#3377)
            try:
                r = client.post(url, json=body, headers=headers)
            except _PRE_SEND_ERRORS as exc:
                if attempt < MAX_ATTEMPTS:
                    _sleep(_retry_delay(None, attempt))
                    continue
                raise DeepSeekTransientError(f"DeepSeek request failed: {_scrub(str(exc))}") from exc
            except httpx.HTTPError as exc:   # the request may have run: never replayed
                raise DeepSeekTransientError(f"DeepSeek request failed: {_scrub(str(exc))}") from exc
            if r.status_code == 429:
                if attempt < MAX_ATTEMPTS:
                    _sleep(_retry_delay(r, attempt))
                    continue
                raise DeepSeekTransientError(f"DeepSeek HTTP 429: {_scrub(r.text[:300])}")
            if 500 <= r.status_code < 600:   # may already be billed: final
                raise DeepSeekTransientError(f"DeepSeek HTTP {r.status_code}: {_scrub(r.text[:300])}")
            if r.status_code in (401, 403):
                raise DeepSeekAuthError(
                    f"DeepSeek rejected the API key (HTTP {r.status_code}). "
                    f"Check LITELLM_RC_KEY (the gate key) and re-run.")
            if no_balance(r):
                # As EVREN's: no next call can do better, so a run moves to its backup or stops, and no company is parked.
                raise DeepSeekTransientError(
                    f"DeepSeek HTTP {r.status_code}, the account has no balance left: {_scrub(r.text[:300])}")
            if r.status_code >= 400:
                raise DeepSeekError(f"DeepSeek HTTP {r.status_code}: {_scrub(r.text[:300])}")
            return _finish(r, key, use_cache, validate, effort, thinking, ticker, cik,
                           prompt_version, model, usage)
        raise DeepSeekError("DeepSeek request failed")  # pragma: no cover - loop always returns or raises
    finally:
        if own:
            client.close()


def no_balance(r) -> bool:
    """Whether the reply says that the paid account is empty (``claude`` asks this too)."""
    return r.status_code == 402 or r.status_code == 400 and bool(_NO_BALANCE.search(r.text or ""))


def _gates(model: str, now) -> None:
    """The off-peak gate, then the money gate (#166), which reads the day's recorded spend and so holds across runs and
    jobs. Both stand after the cache: a cached answer costs nothing.

    shortcut: calls already out are not in the ledger, so eight at once may pass the cap by what those eight cost, a few
    tenths of a USD at most. Reserve a call's largest cost before it is sent if a cap must hold to the cent."""
    if peak_blocked(now):
        raise PeakHoursError(offpeak.next_off_peak(now))
    spent = llm_spend.refusal(model)
    if spent is not None:
        raise BudgetSpentError(spent)


def _scrub(text: str) -> str:
    """``text`` without the gate key: an error text goes to the logs and to ``read_answer.error``, and a gate may
    echo the key it was sent (the EVREN client does the same, ``evren._scrub``)."""
    secret = key_for("deepseek")
    return redact(text.replace(secret, "[key]") if secret else text)     # and every other key (#2244 xs2-35-I4)


def _finish(r, key: str, use_cache: bool, validate, effort, thinking: bool, ticker, cik,
            prompt_version, model: str | None = None, usage: dict | None = None) -> str:
    """Turn a 2xx reply into the message content (and cache it when the caller accepts it)."""
    try:
        data = r.json()
    except ValueError as exc:
        raise DeepSeekError(f"DeepSeek returned a reply that is not JSON: {_scrub(r.text[:300])}") from exc
    if not isinstance(data, dict):
        raise DeepSeekError(f"DeepSeek returned an unexpected reply: {_scrub(str(data)[:300])}")
    choices = data.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if usage is not None:            # before the content check: a cut reply spent its tokens too (#2273 item 15)
        if isinstance(data.get("usage"), dict):
            usage.update(data["usage"])  # the caller's own count (the SEC reader tool stores tokens per answer)
        usage["finish_reason"] = first.get("finish_reason") if isinstance(first, dict) else None
        usage["model"] = data.get("model")      # the one that answered (#2719)
    # The money record (#166): one write per paid reply, with the tokens the gate reported. Before the content check: a
    # reply cut in its thinking has no content and is billed for every token of it, and the day cap must see that (#3377).
    tokens_in, tokens_out = llm_spend.tokens_of(data.get("usage"))
    if content or tokens_in or tokens_out:
        llm_spend.record("deepseek", model or MODEL, calls=1, tokens_in=tokens_in, tokens_out=tokens_out,
                         times=1 if offpeak.is_off_peak() else llm_prices.DEEPSEEK_PEAK_TIMES)
    if not content:
        if isinstance(first, dict) and first.get("finish_reason") == "length":
            raise DeepSeekError("DeepSeek cut the reply at max_tokens (finish_reason length) before any content: "
                                f"{_scrub(str(data.get('usage'))[:200])}")
        raise DeepSeekError(f"DeepSeek returned no content: {_scrub(str(data)[:300])}")
    cacheable = use_cache
    if cacheable and validate is not None:
        try:
            cacheable = bool(validate(content))
        except Exception as exc:  # noqa: BLE001 - a caller's bug must not lose the answer
            logger.warning("deepseek validate hook raised %s: %s; not caching", type(exc).__name__, exc)
            cacheable = False
    if cacheable:
        _cache_put(key, content, {"model": model or MODEL, "thinking": thinking,
                                  "effort": effort, "usage": data.get("usage"),
                                  "ticker": ticker, "cik": cik,
                                  "prompt_version": prompt_version,
                                  "input_hash": key})
    return content


__all__ = ["complete", "PeakHoursError", "BudgetSpentError", "DeepSeekError", "DeepSeekAuthError",
           "DeepSeekTransientError", "off_peak_only", "peak_override_active", "peak_blocked", "gate_file",
           "MODEL", "MAX_ATTEMPTS", "base_url"]
