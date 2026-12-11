"""Unusual Whales is frozen (avo, 9 Dec 2026): by default the client sends no request at all."""
from __future__ import annotations

from revenuechaser.core.providers import unusual_whales as uwm
from revenuechaser.core.providers.unusual_whales import UWClient


def _client(monkeypatch, sent: list) -> UWClient:
    c = UWClient(key="k")

    def get(*a, **kw):
        sent.append(a)
        raise AssertionError("a frozen client sent a request")

    monkeypatch.setattr(c._client, "get", get)
    return c


def test_frozen_by_default_sends_nothing(monkeypatch):
    monkeypatch.delenv("RC_UW_FROZEN", raising=False)
    counted = []
    monkeypatch.setattr(uwm.spend, "count", lambda *a, **kw: counted.append(a))
    sent: list = []
    c = _client(monkeypatch, sent)
    res = c.get_result("/stock/AAPL/info")
    assert res.status == "failed" and res.error["error"] == uwm.FROZEN_ERROR
    assert c.verify() == (True, None)
    assert c.screener_batch(["AAPL"]) == {}
    assert sent == [] and counted == []
    assert c.health()["calls"] == 0 and c.health()["failed"] == 0


def test_unfrozen_with_zero(monkeypatch):
    monkeypatch.setenv("RC_UW_FROZEN", "0")
    assert uwm.frozen() is False
    monkeypatch.setenv("RC_UW_FROZEN", "1")
    assert uwm.frozen() is True
