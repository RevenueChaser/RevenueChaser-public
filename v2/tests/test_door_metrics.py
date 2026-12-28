"""#1592: the v2 door publishes ``/api/v1/metrics`` for Prometheus, as the master plan's monitoring line says.

Before this the door had no scrape page at all, so no Prometheus job could read it and no Grafana panel could draw
it. These tests hold the three things the page is for — which answers the door gave, the probes, the envelopes —
and the one property that keeps it cheap: the number of series is set by the door's routes, not by its callers.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope as env
from revenuechaser.v2.door import app as door_app
from revenuechaser.v2.door import boards, metrics

fastapi_testclient = pytest.importorskip("fastapi.testclient")

HOST = "127.0.0.1"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RC_DOOR_HOSTS", HOST)
    monkeypatch.setenv("RC_BUILD_SHA", "a" * 40)
    monkeypatch.delenv("RC_REDIS_URL", raising=False)
    monkeypatch.setattr(boards, "artifacts_dir", lambda: tmp_path)
    monkeypatch.setattr(metrics, "REGISTRY", metrics.Registry())
    with fastapi_testclient.TestClient(door_app.create_app(), base_url=f"http://{HOST}:8100") as c:
        c.artifacts = tmp_path
        yield c


def _series(text: str) -> dict[str, float]:
    return {line.rsplit(" ", 1)[0]: float(line.rsplit(" ", 1)[1])
            for line in text.splitlines() if line and not line.startswith("#")}


def test_the_door_publishes_a_scrape_page(client):
    r = client.get("/api/v1/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert r.headers["Cache-Control"] == "no-store"
    s = _series(r.text)
    assert s[f'rc_door_build_info{{door_version="1",build_sha="{"a" * 40}"}}'] == 1
    assert s["rc_door_health_ok"] == 1
    assert s['rc_door_probe_ok{check="artifacts",required="true"}'] == 1


def test_a_probe_that_is_not_configured_is_absent_not_red(client):
    assert 'check="redis"' not in client.get("/api/v1/metrics").text


def test_a_red_required_probe_reads_zero(client, monkeypatch):
    monkeypatch.setattr(boards, "artifacts_dir", lambda: client.artifacts / "gone")
    s = _series(client.get("/api/v1/metrics").text)
    assert s["rc_door_health_ok"] == 0
    assert s['rc_door_probe_ok{check="artifacts",required="true"}'] == 0


def test_every_board_has_an_envelope_series(client):
    rc.write_board(client.artifacts / f"{env.BOARDS['module_relatedness']}.html", "<html></html>",
                   {"as_of": "2026-11-20", "rows": []}, run_id="run-1")
    s = _series(client.get("/api/v1/metrics").text)
    present = {k: v for k, v in s.items() if k.startswith("rc_door_envelope_present")}
    assert len(present) == len(env.BOARDS)
    assert present['rc_door_envelope_present{board="module_relatedness"}'] == 1
    assert sum(present.values()) == 1


def test_answers_are_counted_by_route_method_and_status(client):
    client.get("/api/v1/version")
    client.get("/api/v1/version")
    client.get("/api/v1/boards/module_relatedness")          # known board, no envelope yet: 404
    client.post("/api/v1/health")                            # refused by the read-only guard: 405
    s = _series(client.get("/api/v1/metrics").text)
    assert s['rc_door_requests_total{route="/api/v1/version",method="GET",status="200"}'] == 2
    assert s['rc_door_requests_total{route="/api/v1/boards/{board}",method="GET",status="404"}'] == 1
    assert s['rc_door_requests_total{route="/api/v1/health",method="POST",status="405"}'] == 1
    assert s['rc_door_request_duration_seconds_count{route="/api/v1/version"}'] == 2
    assert s['rc_door_request_duration_seconds_sum{route="/api/v1/version"}'] >= 0
    assert s['rc_door_request_duration_seconds_bucket{route="/api/v1/version",le="+Inf"}'] == 2


def test_latency_is_a_cumulative_histogram():
    """The v2 performance plan reads p50/p95 per route from these buckets (histogram_quantile)."""
    reg = metrics.Registry()
    for seconds in (0.001, 0.02, 0.3, 20.0):
        reg.observe("/api/v1/boards/{board}", "GET", 200, seconds)
    s = _series(metrics.render(reg, probes={}))
    b = {k.split('le="', 1)[1].split('"', 1)[0]: v for k, v in s.items()
         if k.startswith("rc_door_request_duration_seconds_bucket")}
    assert b["0.005"] == 1 and b["0.025"] == 2 and b["0.5"] == 3 and b["10"] == 3 and b["+Inf"] == 4
    values = [b[f"{edge:g}"] for edge in metrics.BUCKETS] + [b["+Inf"]]
    assert values == sorted(values), "buckets must be cumulative"
    assert s['rc_door_request_duration_seconds_count{route="/api/v1/boards/{board}"}'] == 4


def test_a_part_request_is_timed_under_its_template(client):
    """#1788: the first-panel time loads a part, so its door time must be its own series, labelled by template."""
    client.get("/api/v1/boards/module_relatedness/part/aapl")
    client.get("/api/v1/boards/module_relatedness/part/msft")
    s = _series(client.get("/api/v1/metrics").text)
    assert s['rc_door_request_duration_seconds_count{route="/api/v1/boards/{board}/part/{key}"}'] == 2
    assert not any("aapl" in k or "msft" in k for k in s)


def test_made_up_paths_add_no_series(client):
    for i in range(25):
        client.get(f"/api/v1/boards/nope{i}")
        client.get(f"/api/v1/proxy/nope{i}")
        client.get(f"/api/v1/nope{i}")
    text = client.get("/api/v1/metrics").text
    assert "nope" not in text
    routes = {line.split('route="', 1)[1].split('"', 1)[0]
              for line in text.splitlines() if line.startswith("rc_door_requests_total")}
    assert routes <= {"/api/v1/boards/{board}", "/api/v1/proxy/{path}", "unknown"}


@pytest.mark.parametrize("path, label", [
    ("/api/v1/health", "/api/v1/health"),
    ("/api/v1/metrics", "/api/v1/metrics"),
    ("/api/v1/boards", "/api/v1/boards"),
    ("/api/v1/boards/module_relatedness", "/api/v1/boards/{board}"),
    ("/api/v1/boards/module_relatedness/part/aapl", "/api/v1/boards/{board}/part/{key}"),
    ("/api/v1/proxy/run/news_x_follow", "/api/v1/proxy/{path}"),
    ("/api/v1/quotes", "/api/v1/quotes"),                    # #2135: the 1 s poll is a series of its own
    ("/api/v1/quotes/stream", "/api/v1/quotes/stream"),
    ("/api/v1/bars/NVDA", "/api/v1/bars/{sym}"),
    ("/api/v1/flow/NVDA", "/api/v1/flow/{sym}"),
    ("/api/v1/indicators", "/api/v1/indicators"),
    ("/api/v1/whatever", "unknown"),
    ("/api/v1", "unknown"),
    ("/assets/app.js", "static"),
    ("/", "static"),
])
def test_route_label(path, label):
    assert metrics.route_label(path) == label


def test_every_route_the_door_declares_has_its_own_label(client):
    """#3071: ``/alerts`` had none, as ``/quotes`` before it (#2135), and was counted as ``unknown``."""
    api = "/api/v1"
    declared = {r.path.replace(":path}", "}") for r in client.app.routes if r.path.startswith(f"{api}/")}
    assert f"{api}/alerts" in declared
    asked = {path: path.replace("{", "").replace("}", "") for path in declared}
    assert {path: metrics.route_label(url) for path, url in asked.items()} == {path: path for path in declared}


def test_a_label_value_is_escaped():
    reg = metrics.Registry()
    reg.observe('a"b\\c\nd', "get", 200, 0.1)
    count, _, _ = reg.snapshot()
    assert count == {('a"b\\c\nd', "GET", 200): 1}
    assert metrics._labels(route='a"b\\c\nd') == '{route="a\\"b\\\\c\\nd"}'


def test_a_present_envelope_reports_its_sizes_and_budget_level(client):
    """#1758: the real envelopes live on the box, so the door's scrape page carries their budget verdict."""
    rc.write_board(client.artifacts / f"{env.BOARDS['module_relatedness']}.html", "<html></html>",
                   {"as_of": "2026-11-20", "rows": []}, run_id="run-1")
    raw = (client.artifacts / f"{env.BOARDS['module_relatedness']}{env.ENVELOPE_SUFFIX}").read_bytes()
    s = _series(client.get("/api/v1/metrics").text)
    assert s['rc_door_envelope_bytes{board="module_relatedness",form="gzip"}'] == len(raw)
    assert s['rc_door_envelope_bytes{board="module_relatedness",form="text"}'] > 0
    assert s['rc_door_envelope_budget{board="module_relatedness"}'] == 0
    assert not any(k.startswith("rc_door_envelope_budget") and "module_sec_13f" in k for k in s)   # absent: no file


def test_the_budget_series_reads_two_for_a_failing_envelope(client, monkeypatch):
    monkeypatch.delenv("RC_E2E", raising=False)
    monkeypatch.setattr(env, "FAIL_GZIP_BYTES", 10)
    monkeypatch.setattr(env, "WARN_GZIP_BYTES", 5)
    rc.write_board(client.artifacts / f"{env.BOARDS['module_relatedness']}.html", "<html></html>",
                   {"as_of": "2026-11-20", "rows": []}, run_id="run-1")
    s = _series(client.get("/api/v1/metrics").text)
    assert s['rc_door_envelope_budget{board="module_relatedness"}'] == 2
