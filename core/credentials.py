"""Provider credentials — one place that knows which key is needed and why.

A missing or rejected API key used to surface as an empty board: providers
swallowed the HTTP error, returned ``{}``, and the dashboard rendered "no data".
An expired token and a quiet market looked identical.

This module is the single source of truth for:
  - which environment variable holds each provider's key,
  - where the user goes to get or renew one,
  - the exact message shown when the key is missing vs. rejected.

Nothing here performs I/O; :func:`describe` reads the already-loaded config so
callers can build an actionable error without importing a provider client.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Provider:
    """A credentialed data provider."""

    slug: str
    label: str          # human name shown in messages
    env_var: str        # environment variable / .env key
    signup_url: str     # where to obtain or renew the key
    required_for: str   # which boards break without it


PROVIDERS: dict[str, Provider] = {
    "unusual_whales": Provider(
        slug="unusual_whales",
        label="Unusual Whales",
        env_var="UNUSUAL_WHALES_API_KEY",
        signup_url="https://unusualwhales.com/api",
        required_for="Earnings Radar, SPX Gamma, LEAPS, Sector Rotation",
    ),
    "fred": Provider(
        slug="fred",
        label="FRED",
        env_var="FRED_API_KEY",
        signup_url="https://fredaccount.stlouisfed.org/apikeys",
        required_for="Sector Rotation RRG weekly closes; Earnings Radar R6 10Y beta (optional — missing key degrades R6 only)",
    ),
    "openfigi": Provider(
        slug="openfigi",
        label="OpenFIGI",
        env_var="OPENFIGI_API_KEY",
        signup_url="https://www.openfigi.com/api",
        required_for="Identity refresh: security type (optional; works slower without a key)",
    ),
    # PR 7 (G2): Alpaca market data, the prices store's daily bars and corporate actions. Two names: Alpaca
    # authenticates with a key id and its secret, sent as the APCA-API-KEY-ID / APCA-API-SECRET-KEY headers.
    "alpaca": Provider(
        slug="alpaca",
        label="Alpaca market data (key id)",
        env_var="ALPACA_API_KEY_ID",
        signup_url="https://app.alpaca.markets/paper/dashboard/overview",
        required_for="the prices store's daily bars and corporate actions (rcdata alpaca/bars, alpaca/corporate_actions)",
    ),
    "alpaca_secret": Provider(
        slug="alpaca_secret",
        label="Alpaca market data (secret key)",
        env_var="ALPACA_API_SECRET_KEY",
        signup_url="https://app.alpaca.markets/paper/dashboard/overview",
        required_for="the prices store's daily bars and corporate actions (with ALPACA_API_KEY_ID)",
    ),
    "evren": Provider(
        slug="evren",
        label="EVREN",
        env_var="LITELLM_RC_KEY",       # through the LiteLLM gate (one model gate, avo 15 Nov 2026)
        signup_url="https://evren-llmapi.ssyz.org.tr",
        required_for="the default Relatedness profile writer (core/providers/evren.py, #360; no fee)",
    ),
    "deepseek": Provider(
        slug="deepseek",
        label="DeepSeek",
        env_var="LITELLM_RC_KEY",
        signup_url="https://platform.deepseek.com/api_keys",
        required_for="Relatedness profile extraction and theme naming (optional; off-peak UTC only — see core/offpeak.py)",
    ),
    "claude": Provider(
        slug="claude",
        label="Claude (account A, through the gate)",
        env_var="LITELLM_RC_KEY",
        signup_url="https://console.anthropic.com",
        required_for="the News headline sentiment when Settings picks Claude (optional, paid; avo 13 Dec 2026)",
    ),
    "alphavantage": Provider(
        slug="alphavantage",
        label="Alpha Vantage",
        env_var="ALPHAVANTAGE_API_KEY",
        signup_url="https://www.alphavantage.co/support/#api-key",
        required_for=("the fundamentals layer's earnings calendar (optional; the SEC 8-K item 2.02 still dates reports) "
                      "and the spine's listing status, the ETF list (rcdata alphavantage/listing_status)"),
    ),
    "finnhub": Provider(
        slug="finnhub",
        label="Finnhub",
        env_var="FINNHUB_API_KEY",
        signup_url="https://finnhub.io/dashboard",
        required_for="the builder's Finnhub datasets (optional; free plan)",
    ),
    # #1818: read-only by what the service is. Its key and query number are in a file of their own on the server
    # (home-server docs/keys.md) that only the dashboard's unit loads.
    "ibkr_flex": Provider(
        slug="ibkr_flex",
        label="IBKR Flex Web Service",
        env_var="RC_IBKR_FLEX_TOKEN",
        signup_url="https://www.interactivebrokers.com/sso/Login",
        required_for="the Portfolio board's daily report (optional; read-only)",
    ),
    "logodev": Provider(
        slug="logodev",
        label="Logo.dev",
        env_var="LOGO_DEV_SECRET_KEY",
        signup_url="https://www.logo.dev/signup",
        required_for="the v2 tiles' square logo where Finnhub's is a wordmark or missing (optional; free plan)",
    ),
}


def get(slug: str) -> Provider:
    """Look up a provider by slug; raises KeyError for an unknown one."""
    return PROVIDERS[slug]


def key_for(slug: str) -> str:
    """Current value of a provider's key, or ``""`` when unset.

    Read from the environment at call time rather than import time so a key set
    after startup (or patched in a test) is picked up.
    """
    return (os.getenv(PROVIDERS[slug].env_var) or "").strip()


_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{6,}")


def redact(message) -> str:
    """``message`` as text with every configured API key value (and bearer tokens) removed.

    The one scrubber for error and log text (#2244 xs2-35-I4): the identity sources and the LLM and OpenFIGI clients
    call it, each after taking out its own key (which may be one a caller passed in, not the environment's)."""
    text = str(message)
    for provider in PROVIDERS.values():
        value = (os.getenv(provider.env_var) or "").strip()
        if len(value) >= 6:        # a stub like "x" must not shred ordinary words
            text = text.replace(value, "<redacted>")
    return _BEARER.sub(r"\1<redacted>", text)


def missing_message(slug: str) -> str:
    """Actionable message for a key that is not set at all."""
    p = PROVIDERS[slug]
    return (
        f"{p.label} API key is missing. Set {p.env_var} in the service environment "
        f"(on homesrv: /etc/life/secrets.env, loaded by the unit; never .env), then restart the dashboard. "
        f"Get a key at {p.signup_url}. Needed for: {p.required_for}. "
        f"A command run by hand on homesrv sees no key unless it runs under "
        f"life-with-keys <provider> -- <command>; that is not an expired key (#388)."
    )


def rejected_message(slug: str, status: int | None = None, detail: str = "") -> str:
    """Actionable message for a key the provider refused (401/403). Only for a key that was sent: a 401 without one
    is :func:`missing_message` (#388); :func:`describe` picks between them from the environment."""
    p = PROVIDERS[slug]
    code = f" (HTTP {status})" if status else ""
    tail = f" Provider said: {detail.strip()}" if detail.strip() else ""
    return (
        f"{p.label} API key was rejected{code} — it is set but not valid "
        f"(expired, revoked, or the subscription lapsed). Renew it at "
        f"{p.signup_url}, then update {p.env_var} in the service environment (on homesrv: "
        f"/etc/life/secrets.env) and restart the dashboard.{tail}"
    )


def describe(slug: str, status: int | None = None, detail: str = "") -> str:
    """Missing-vs-rejected message, chosen by whether the key is set."""
    if not key_for(slug):
        return missing_message(slug)
    return rejected_message(slug, status, detail)


# A requirement that is more than "an env var is non-empty": the check answers for itself, and its message is
# the one a submit shows. Empty since the Discord archive became its own app, which took the only two with it;
# the mechanism stays because ``jobs.register(..., requires=...)`` still accepts such a name.
EXTRA_CHECKS: dict[str, Callable[[], str | None]] = {}


def requirement_names() -> frozenset[str]:
    """Every name :func:`problem` accepts: the provider slugs plus :data:`EXTRA_CHECKS`."""
    return frozenset(PROVIDERS) | frozenset(EXTRA_CHECKS)


def problem(name: str) -> str | None:
    """Why the requirement ``name`` is unmet, or ``None`` when it is.

    A module declares the names it cannot run without (``jobs.register(..., requires=...)``) and the dashboard
    asks this before queueing it, so a missing credential is refused at the button rather than minutes later
    from inside a runner.

    **Presence only.** A provider slug is satisfied when its key is set — this never makes a request and never
    compares, logs or returns a key value. Validity is the provider client's business (``UWClient.verify()``
    runs a real authenticated probe).

    Raises ``KeyError`` for a name that is neither a provider slug nor an extra check.
    """
    if name in PROVIDERS:
        return None if key_for(name) else missing_message(name)
    check = EXTRA_CHECKS.get(name)
    if check is None:
        raise KeyError(f"unknown credential requirement: {name!r}")
    return check()
