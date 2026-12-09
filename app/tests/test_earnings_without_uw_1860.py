"""#1860 (avo, 9 Dec 2026 "boardlar bos kalmasin"): the Earnings Radar Fetch runs on its stored inputs when UW's key
is rejected. Before this the route refused it up front (HTTP 400) and the board stayed on its last UW session.

A module marked ``uw_optional`` is submitted past a failed key probe; its runner gets a client that sends nothing.
Every other UW module is still refused at the route and in the worker.
"""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard, jobs
from revenuechaser.core.providers.unusual_whales import UWClient
from revenuechaser.core.tests.panel_client import panel_test_client

REFUSED = "Unusual Whales API key was rejected (HTTP 401)"


class _RejectedUW:
    def __init__(self):
        self.stopped = False

    def verify(self):
        return False, REFUSED

    def stop_sending(self):
        self.stopped = True

    def health(self):
        return {"calls": 0, "failed": 0, "failures": []}

    def close(self):
        return None


@pytest.fixture(autouse=True)
def _registry(monkeypatch):
    for name in ("_RUNNERS", "_PRODUCES", "_REQUIRES_UW", "_REQUIRES", "_LANE", "_DEADLINE", "_CANCELLABLE"):
        monkeypatch.setattr(jobs, name, dict(getattr(jobs, name)))
    monkeypatch.setattr(jobs, "_UW_OPTIONAL", set(jobs._UW_OPTIONAL))
    monkeypatch.setattr(jobs, "_ensure_worker", lambda: None)
    monkeypatch.setattr(jobs, "_ensure_long_worker", lambda: None)


def test_the_earnings_fetch_is_the_one_module_that_runs_without_uw():
    assert jobs._UW_OPTIONAL == {"earnings"}


def test_the_route_submits_the_earnings_fetch_past_a_rejected_key(monkeypatch):
    dashboard.app.config["TESTING"] = True
    monkeypatch.setattr(dashboard, "_uw", _RejectedUW)
    submitted = []
    monkeypatch.setattr(jobs, "submit", lambda module, params=None: submitted.append(module) or "job1")
    with dashboard.app.test_request_context("/run/earnings", method="POST"):
        _, status = dashboard._submit("earnings", {})
    assert status == 202 and submitted == ["earnings"]


def test_the_route_still_refuses_another_uw_module(monkeypatch):
    monkeypatch.setattr(dashboard, "_uw", _RejectedUW)
    monkeypatch.setitem(jobs._REQUIRES_UW, "t_uw", True)
    submitted = []
    monkeypatch.setattr(jobs, "submit", lambda module, params=None: submitted.append(module) or "job1")
    with dashboard.app.test_request_context("/run/t_uw", method="POST"):
        response, status = dashboard._submit("t_uw", {})
    assert status == 400 and REFUSED in response.get_json()["error"] and not submitted


def test_the_worker_runs_an_optional_module_with_a_client_that_sends_nothing(monkeypatch):
    clients = []

    def make():
        c = _RejectedUW()
        clients.append(c)
        return c
    monkeypatch.setattr(jobs, "UWClient", make)
    seen = []
    jobs.register("t_opt", lambda uw, **p: seen.append(uw), [], uw_optional=True)
    jobs.register("t_req", lambda uw, **p: seen.append(uw), [])

    ok_id, refused_id = jobs.submit("t_opt"), jobs.submit("t_req")
    jobs.execute(ok_id)
    jobs.execute(refused_id)

    assert jobs.get(ok_id)["status"] == "done" and seen == [clients[0]] and clients[0].stopped
    assert jobs.get(refused_id)["status"] == "error" and REFUSED in jobs.get(refused_id)["error"]


def test_a_stopped_client_sends_no_request(monkeypatch):
    import httpx

    sent = []
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: sent.append(request))
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "test-uw-key-not-real")
    uw = UWClient()
    try:
        uw.stop_sending()
        res = uw.get_result("/api/earnings/premarket")
    finally:
        uw.close()
    assert sent == [] and res.status != "ok" and uw.health()["breaker_open"] is True
