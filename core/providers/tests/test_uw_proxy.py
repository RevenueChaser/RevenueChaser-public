"""UW is called directly; RC_UW_PROXY sends UW's host through a proxy (avo, 9 Dec 2026, #1995)."""
import httpx

from revenuechaser.core.providers import unusual_whales as uw


def _transport(client, url):
    return client._client._transport_for_url(httpx.URL(url))


def test_uw_host_is_called_directly_by_default(monkeypatch):
    monkeypatch.delenv("RC_UW_PROXY", raising=False)
    c = uw.UWClient(key="test")
    assert type(_transport(c, "https://api.unusualwhales.com/api/x")._pool).__name__ != "HTTPProxy"


def test_rc_uw_proxy_mounts_a_proxy_on_uw_host_only(monkeypatch):
    monkeypatch.setenv("RC_UW_PROXY", "http://127.0.0.1:8898")
    c = uw.UWClient(key="test")
    mounted = _transport(c, "https://api.unusualwhales.com/api/stock/AAPL/info")
    assert type(mounted._pool).__name__ == "HTTPProxy"
    assert mounted._pool._proxy_url.port == 8898
    assert _transport(c, "http://127.0.0.1:9999/api/x") is not mounted
