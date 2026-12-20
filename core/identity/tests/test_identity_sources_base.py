"""SourceResult, env-overridable base URLs, ticker normalisation, redaction, credentials."""
from __future__ import annotations

import pytest

from revenuechaser.core import credentials
from revenuechaser.core.identity import sources as s


def test_status_is_validated():
    assert s.SourceResult("x", "ok").ok
    assert not s.SourceResult("x", "error", error="boom").ok
    with pytest.raises(ValueError):
        s.SourceResult("x", "weird")


def test_result_gets_a_fetched_at():
    r = s.SourceResult("x", "ok")
    assert r.rows == [] and r.fetched_at.endswith("Z") and len(r.fetched_at) == 20


@pytest.mark.parametrize("raw,want", [("aapl", "AAPL"), ("BRK.B", "BRK-B"), ("BRK-B", "BRK-B"),
                                       ("ABC$", "ABC-P"), (" msft ", "MSFT"), (None, "")])
def test_norm_ticker(raw, want):
    assert s.norm_ticker(raw) == want


def test_base_url_env_override_and_trailing_slash(monkeypatch):
    assert s.base_url("FDIC", "https://api.fdic.gov") == "https://api.fdic.gov"
    monkeypatch.setenv("RC_FDIC_BASE", "http://127.0.0.1:9/")
    assert s.base_url("FDIC", "https://api.fdic.gov") == "http://127.0.0.1:9"


def test_redact_removes_configured_keys_and_bearer_tokens(monkeypatch):
    monkeypatch.setenv("OPENFIGI_API_KEY", "figi-secret-123")
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "uw-secret-456")
    text = s.redact("failed figi-secret-123 and uw-secret-456; Authorization: Bearer abcdef123456")
    assert "figi-secret-123" not in text and "uw-secret-456" not in text
    assert "abcdef123456" not in text and "<redacted>" in text


def test_fail_builds_a_redacted_error_result(monkeypatch):
    monkeypatch.setenv("OPENFIGI_API_KEY", "figi-secret-123")
    r = s.fail("openfigi", RuntimeError("bad key figi-secret-123"))
    assert r.status == "error" and "figi-secret-123" not in r.error
    assert r.error.startswith("RuntimeError")


def test_openfigi_provider_is_registered(monkeypatch):
    p = credentials.get("openfigi")
    assert p.env_var == "OPENFIGI_API_KEY"
    assert p.signup_url == "https://www.openfigi.com/api"
    assert "Identity refresh" in p.required_for and "optional" in p.required_for
    monkeypatch.setenv("OPENFIGI_API_KEY", "abc")
    assert credentials.key_for("openfigi") == "abc"


def test_the_llm_and_openfigi_clients_scrub_every_key_not_only_their_own(monkeypatch):
    """#2244 xs2-35-I4: each client took out its own key only; a gate echoing another key or a bearer kept it."""
    from revenuechaser.core.providers import claude, deepseek, evren, openfigi
    monkeypatch.setenv("LITELLM_RC_KEY", "gate-secret-789")
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "uw-secret-456")
    leak = "echo gate-secret-789 uw-secret-456 Authorization: Bearer abcdef123456"
    for text in (claude._scrub(leak), deepseek._scrub(leak), evren._scrub(leak, "caller-key-1"),
                 openfigi._redact(leak, "caller-key-1")):
        assert "gate-secret-789" not in text and "uw-secret-456" not in text and "abcdef123456" not in text
    assert "caller-key-1" not in evren._scrub("sent caller-key-1", "caller-key-1")


def test_a_rate_limit_reset_that_is_not_a_finite_number_waits_the_default():
    """Second read of #2563: the shared wait had no int(), so ``nan`` reached time.sleep and raised."""
    from types import SimpleNamespace
    from revenuechaser.core.identity.sources import openfigi as adapter
    for raw, want in (("nan", 11.0), ("inf", 11.0), ("-5", 11.0), ("x", 11.0), ("4", 5.0)):
        assert adapter._wait_seconds(SimpleNamespace(headers={"ratelimit-reset": raw})) == want
