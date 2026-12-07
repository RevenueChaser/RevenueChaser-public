"""Every UW call leaves through life-vpn-uw (avo, 7 Dec 2026: UW support said the requests must leave from another IP)."""
import httpx

from revenuechaser.core.providers import unusual_whales as uw


def _transport(client, url):
    return client._client._transport_for_url(httpx.URL(url))


def test_uw_host_goes_through_the_vpn_proxy_and_a_local_mock_does_not(monkeypatch):
    monkeypatch.delenv("RC_UW_PROXY", raising=False)
    c = uw.UWClient(key="test")
    mounted = _transport(c, "https://api.unusualwhales.com/api/stock/AAPL/info")
    assert type(mounted._pool).__name__ == "HTTPProxy"
    assert mounted._pool._proxy_url.port == 8898
    assert _transport(c, "http://127.0.0.1:9999/api/x") is not mounted


def test_an_empty_rc_uw_proxy_turns_it_off(monkeypatch):
    monkeypatch.setenv("RC_UW_PROXY", "")
    c = uw.UWClient(key="test")
    assert type(_transport(c, "https://api.unusualwhales.com/api/x")._pool).__name__ != "HTTPProxy"
