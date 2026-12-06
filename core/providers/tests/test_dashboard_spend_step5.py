"""Ops logging plan step 5: the dashboard clients that counted nothing now count on the day's ledger.

``core/tests/test_provider_calls_counted.py`` proves every network client *reaches* a ledger writer; these tests
prove what each one books, in the builder's unit and under the builder's provider name, so both halves add up in
one ``provider_calls_daily`` row:

* OpenFIGI (both clients), FDA OOPD, FRED and EVREN: one call per HTTP request sent, one ``http_429`` per 429, one
  failure per request that fails for good (``rcdata/build/base.counts_as_failure``);
* IBKR TWS: one call per request id sent, nothing for a cancel;
* a builder job that books the same calls itself runs the client inside ``spend.owned_by_caller``, and nothing is
  added twice -- on that thread only.

Counts are read from ``spend.pending()`` with the flush clock held still, so no store write is involved.
"""
from __future__ import annotations

import threading

import httpx
import pytest

from revenuechaser.core.identity.sources import openfigi as figi_types
from revenuechaser.core.providers import evren, fda_orphan, ibkr_tws, openfigi, spend
from revenuechaser.module_earnings_radar import macro_watch


@pytest.fixture(autouse=True)
def _ledger(monkeypatch):
    """An empty buffer, the ledger on, and a clock that never reaches a flush."""
    monkeypatch.delenv(spend.ENV, raising=False)
    monkeypatch.setattr(spend, "_pending", {})
    monkeypatch.setattr(spend, "_since", {})
    monkeypatch.setattr(spend, "_ledger", None)
    monkeypatch.setattr(spend, "_dropped", {})
    monkeypatch.setattr(spend, "_clock", lambda: 0.0)
    monkeypatch.setattr(spend, "_ledger_now", lambda: "test-ledger")


class _Resp:
    def __init__(self, status: int, payload=None, headers=None, text: str = ""):
        self.status_code, self._payload, self.headers = status, payload, headers or {}
        self.text, self.content = text, b"{}"

    def json(self):
        if self._payload is None:
            raise ValueError("no body")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=httpx.Request("GET", "https://x.invalid"),
                                        response=self)


# ── the ledger's owner switch ─────────────────────────────────────────────────────────────────────────────────

def test_a_caller_that_keeps_its_own_book_silences_the_client_on_its_thread_only():
    seen = {}
    with spend.owned_by_caller():
        spend.count("evren", calls=1)
        other = threading.Thread(target=lambda: spend.count("evren", calls=5))
        other.start()
        other.join()
        seen["inside"] = spend.owned()
    spend.count("evren", calls=2)
    assert seen["inside"] is True and spend.owned() is False
    assert spend.pending() == {"evren": [7, 0, 0]}, "the other thread's 5 and the 2 after the block, not the 1"


def test_the_owner_switch_nests():
    with spend.owned_by_caller():
        with spend.owned_by_caller():
            pass
        spend.count("ibkr", calls=1)
    assert spend.pending() == {}


# ── OpenFIGI ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_openfigi_mapping_counts_every_request_and_its_429(monkeypatch):
    answers = [_Resp(429, headers={"ratelimit-reset": "0"}), _Resp(200, [{"warning": "No identifier found."}])]
    monkeypatch.setattr(openfigi, "_post", lambda url, jobs, headers: answers.pop(0))
    monkeypatch.setattr(openfigi, "_sleep", lambda s: None)
    monkeypatch.setattr(openfigi, "pace", lambda: True)
    res = openfigi.map_cusips(["037833100"], key="k")
    assert res.requests == 2
    assert spend.pending() == {"openfigi": [2, 0, 1]}


def test_openfigi_mapping_books_a_transport_error_as_a_failure(monkeypatch):
    def boom(url, jobs, headers):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(openfigi, "_post", boom)
    monkeypatch.setattr(openfigi, "pace", lambda: True)
    assert openfigi.map_cusips(["037833100"], key="k").status == "failed"
    assert spend.pending() == {"openfigi": [1, 1, 0]}


def test_openfigi_mapping_books_no_failure_for_an_answer(monkeypatch):
    monkeypatch.setattr(openfigi, "_post", lambda url, jobs, headers: _Resp(400, {}))
    monkeypatch.setattr(openfigi, "pace", lambda: True)
    openfigi.map_cusips(["037833100"], key="k")
    assert spend.pending() == {"openfigi": [1, 0, 0]}, "a 400 is an answer, not provider trouble (#1304)"


def test_openfigi_security_types_counts_under_the_same_name(monkeypatch):
    monkeypatch.setattr(figi_types.credentials, "key_for", lambda name: "")
    monkeypatch.setattr(figi_types.httpx, "post", lambda *a, **k: _Resp(200, [{"warning": "No identifier found."}]))
    res = figi_types.security_types(["AAPL"], sleep=lambda s: None)
    assert res.status == "ok"
    assert spend.pending() == {"openfigi": [1, 0, 0]}


def test_openfigi_security_types_books_a_spent_429_ladder(monkeypatch):
    monkeypatch.setattr(figi_types.credentials, "key_for", lambda name: "")
    monkeypatch.setattr(figi_types.httpx, "post", lambda *a, **k: _Resp(429, headers={"ratelimit-reset": "0"}))
    figi_types.security_types(["AAPL"], sleep=lambda s: None)
    n = figi_types._MAX_ATTEMPTS
    assert spend.pending() == {"openfigi": [n, 1, n]}


# ── FDA OOPD ──────────────────────────────────────────────────────────────────────────────────────────────────

class _FdaClient:
    def __init__(self, *answers):
        self._answers = list(answers)

    def get(self, url, **k):
        return self._answers.pop(0)

    post = get


def test_fda_counts_every_try_and_one_failure_when_the_retries_are_spent(monkeypatch):
    monkeypatch.setattr(fda_orphan, "_throttle", lambda: None)
    monkeypatch.setattr(fda_orphan.time, "sleep", lambda s: None)
    n = fda_orphan._MAX_RETRIES
    client = _FdaClient(*[_Resp(503) for _ in range(n)])
    with pytest.raises(httpx.HTTPStatusError):
        fda_orphan._do_request("get", "https://x.invalid/index.cfm", client, [0])
    assert spend.pending() == {"fda": [n, 1, 0]}


def test_fda_counts_a_429_and_a_404_is_an_answer(monkeypatch):
    monkeypatch.setattr(fda_orphan, "_throttle", lambda: None)
    monkeypatch.setattr(fda_orphan.time, "sleep", lambda s: None)
    client = _FdaClient(_Resp(429), _Resp(404))
    with pytest.raises(httpx.HTTPStatusError):
        fda_orphan._do_request("get", "https://x.invalid/index.cfm", client, [0])
    assert spend.pending() == {"fda": [2, 0, 1]}


# ── FRED (Earnings Radar's macro read) ────────────────────────────────────────────────────────────────────────

def test_fred_counts_its_one_request(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(200, {"observations": [{"date": "2026-12-01",
                                                                                     "value": "4.1"}]}))
    assert macro_watch.fred_daily_result("DGS10", api_key="k").status == "ok"
    assert spend.pending() == {"fred": [1, 0, 0]}


def test_fred_books_a_429_and_counts_nothing_without_a_key(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(429))
    macro_watch.fred_daily_result("DGS10", api_key="k")
    assert spend.pending() == {"fred": [1, 1, 1]}
    macro_watch.fred_daily_result("DGS10", api_key="")
    assert spend.pending() == {"fred": [1, 1, 1]}, "no key: no request, nothing counted"


# ── EVREN ─────────────────────────────────────────────────────────────────────────────────────────────────────

class _EvrenClient:
    def __init__(self, *answers):
        self._answers = list(answers)

    def post(self, url, **k):
        return self._answers.pop(0)

    def close(self):
        pass


def _evren_ok():
    return _Resp(200, {"choices": [{"message": {"content": '{"a": 1}'}}]})


@pytest.fixture
def _evren(monkeypatch):
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-step5")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)


def test_evren_counts_every_request_sent(_evren):
    evren.complete("s", "u", client=_EvrenClient(_Resp(429, {}, text="slow down"), _evren_ok()), use_cache=False)
    assert spend.pending() == {"evren": [2, 0, 1]}


def test_evren_books_a_5xx_as_a_failure(_evren):
    with pytest.raises(evren.EvrenTransientError):
        evren.complete("s", "u", client=_EvrenClient(_Resp(500, {}, text="boom")), use_cache=False)
    assert spend.pending() == {"evren": [1, 1, 0]}


def test_evren_inside_the_builder_book_adds_nothing(_evren):
    """The SEC reader tool's asker counts each ask with ``ctx.count``: the client must not write the row too."""
    with spend.owned_by_caller():
        evren.complete("s", "u", client=_EvrenClient(_evren_ok()), use_cache=False)
    assert spend.pending() == {}


# ── IBKR TWS ──────────────────────────────────────────────────────────────────────────────────────────────────

class _Sock:
    def __init__(self):
        self.sent: list[bytes] = []

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def settimeout(self, t) -> None:
        pass


def _client() -> ibkr_tws.TWSClient:
    c = ibkr_tws.TWSClient("127.0.0.1", 4002)
    c._sock = _Sock()
    return c


def test_ibkr_counts_one_call_per_request_id_and_none_for_a_cancel():
    c = _client()
    contracts = [ibkr_tws.OptionContract(100 + i, "AAPL", "20270115", 200.0, "C") for i in range(3)]
    c.option_quotes(1, contracts, wait_s=0)
    assert spend.pending() == {"ibkr": [3, 0, 0]}, "three subscriptions; the three cancels are not requests"
    c.subscribe_news(9, ibkr_tws.news_contract("BRFG"))
    c.cancel_news(9)
    assert spend.pending() == {"ibkr": [4, 0, 0]}


def test_ibkr_inside_the_builder_book_adds_nothing():
    c = _client()
    with spend.owned_by_caller():
        c.option_quotes(1, [ibkr_tws.OptionContract(7, "AAPL", "20270115", 200.0, "P")], wait_s=0)
    assert spend.pending() == {}
