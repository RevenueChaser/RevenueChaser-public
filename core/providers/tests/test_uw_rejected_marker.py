"""A rejected UW key is not sent again for an hour, across runs (7 Dec 2026: a revoked key went back on every fetch)."""
import httpx

from revenuechaser.core.providers import unusual_whales as uw


def _client(status, wire):
    def handler(request):
        wire.append(request.url.path)
        return httpx.Response(status, json={"code": "authentication_required"} if status == 401 else {"data": {}})
    c = uw.UWClient(key="k")
    c._client = httpx.Client(transport=httpx.MockTransport(handler), headers=c.headers)
    return c


def test_a_401_stops_the_next_runs_requests_until_verify_succeeds():
    wire = []
    first = _client(401, wire)
    assert first.get_result("/stock/AAPL/info").status == "failed"
    assert len(wire) == 1 and uw._rejected_recently()

    second = _client(200, wire)                      # the next run, same (revoked) key: nothing reaches the wire
    res = second.get_result("/stock/MSFT/info")
    assert res.status == "failed" and len(wire) == 1 and second.auth_error

    uw._VERIFIED_OK.clear()
    assert _client(200, wire).verify()[0] is True    # verify still probes once, and a good key clears the marker
    assert len(wire) == 2 and not uw._rejected_recently()
    assert _client(200, wire).get_result("/stock/MSFT/info").status == "ok"


def test_an_old_marker_does_not_block(tmp_path):
    uw._REJECTED_MARKER.touch()
    import os
    os.utime(uw._REJECTED_MARKER, (0, 0))
    wire = []
    assert _client(200, wire).get_result("/stock/AAPL/info").status == "ok" and len(wire) == 1
