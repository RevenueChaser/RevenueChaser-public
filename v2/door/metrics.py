"""The door's Prometheus numbers (#1592): what it answered, how fast, and what its probes say.

The master plan's monitoring line ("İzleme", claude-coordinator `plans/2026-11-02-master.md`) is "the door publishes
``/metrics``, Prometheus scrapes it, Grafana draws it", with usage-monitor's standard-library exporter as the model.
This module is that exporter for the door, in the same shape: no client library, only the text exposition format
(version 0.0.4), because the door's image installs exactly what ``v2/door/requirements.txt`` pins and a metrics
package would be one more dependency to license, pin and patch for a page of counters.

What is counted is bounded on purpose. A label carries the **route's template**, never the requested path, so a
scan of made-up board names or proxied paths adds no series (:func:`route_label`). The status is the number the
client got. Nothing here carries a login, a query string or a value from a request body.
"""
from __future__ import annotations

import threading

from revenuechaser.core import v2_envelope
from revenuechaser.core.prometheus import label_value
from revenuechaser.v2.door import boards, config, health

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Latency buckets, in seconds. A histogram rather than a sum and a count, so p50 and p95 per route come out of
# Prometheus (``histogram_quantile``): the v2 performance plan's acceptance table measures the door's latency from
# this page. The edges cover a cached envelope (a few ms) up to the proxy's slow presses.
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def route_label(path: str) -> str:
    """The route template a path belongs to: the label every request series carries.

    Templates, not paths: ``/api/v1/boards/<anything>`` is one series, ``/api/v1/boards/<b>/part/<k>`` another (#1788)
    and ``/api/v1/proxy/<anything>`` one more, so the number of series is fixed by the door's routes and not by its
    callers. Anything outside ``/api/v1`` is the
    static web files, and a path under ``/api/v1`` that no route declares is ``unknown``.
    """
    api = config.API_PREFIX
    if path in (f"{api}/health", f"{api}/version", f"{api}/boards", f"{api}/metrics", f"{api}/quotes",   # quotes: #2135
                f"{api}/quotes/stream", f"{api}/indicators", f"{api}/alerts"):
        return path
    if path == f"{api}/marks":
        return path
    if path.startswith(f"{api}/marks/"):
        return f"{api}/marks/{{ticker}}"
    if path.startswith(f"{api}/bars/"):
        return f"{api}/bars/{{sym}}"
    if path.startswith(f"{api}/flow/"):
        return f"{api}/flow/{{sym}}"
    if path.startswith(f"{api}/boards/"):
        if "/part/" in path[len(f"{api}/boards/"):]:   # #1788: a board part gets its own series, still one template
            return f"{api}/boards/{{board}}/part/{{key}}"
        return f"{api}/boards/{{board}}"
    if path.startswith(f"{api}/proxy/"):
        return f"{api}/proxy/{{path}}"
    if path == api or path.startswith(f"{api}/"):
        return "unknown"
    return "static"


class Registry:
    """Request counters and latency sums, safe across the threadpool the door's sync routes run in."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._count: dict[tuple[str, str, int], int] = {}
        self._seconds: dict[str, float] = {}
        self._timed: dict[str, int] = {}
        self._buckets: dict[str, list[int]] = {}

    def observe(self, route: str, method: str, status: int, seconds: float) -> None:
        key = (route, method.upper(), int(status))
        with self._lock:
            self._count[key] = self._count.get(key, 0) + 1
            self._seconds[route] = self._seconds.get(route, 0.0) + max(0.0, seconds)
            self._timed[route] = self._timed.get(route, 0) + 1
            row = self._buckets.setdefault(route, [0] * len(BUCKETS))
            for i, edge in enumerate(BUCKETS):
                if seconds <= edge:
                    row[i] += 1                     # cumulative, as the exposition format counts ``le``

    def snapshot(self) -> tuple[dict, dict, dict]:
        with self._lock:
            return dict(self._count), dict(self._seconds), dict(self._timed)

    def buckets(self) -> dict[str, list[int]]:
        with self._lock:
            return {route: list(row) for route, row in self._buckets.items()}


REGISTRY = Registry()


def _labels(**pairs: str) -> str:
    return "{" + ",".join(f'{k}="{label_value(v)}"' for k, v in pairs.items()) + "}"


def render(registry: Registry | None = None, probes=None) -> str:
    """The whole scrape page.

    The probes are run here, on each scrape, with their own budget (:func:`v2.door.health.run`): a scrape every 60 s
    costs one directory listing and, with ``RC_REDIS_URL`` set, one ``PING``. A probe that is not configured
    (``ok is None``) is left out rather than written as 0, for the reason :mod:`v2.door.health` gives: it is not a
    fault, and a 0 would draw it red.
    """
    reg = REGISTRY if registry is None else registry
    count, seconds, timed = reg.snapshot()
    out: list[str] = []

    out += ["# HELP rc_door_build_info The door's version and the commit its image was built from.",
            "# TYPE rc_door_build_info gauge",
            f"rc_door_build_info{_labels(door_version=config.DOOR_VERSION, build_sha=config.build_sha() or '')} 1"]

    result = health.run(probes=probes)
    out += ["# HELP rc_door_health_ok 1 when the door's required probes are all green (the /api/v1/health 200), else 0.",
            "# TYPE rc_door_health_ok gauge",
            f"rc_door_health_ok {1 if result['status'] == 'ok' else 0}",
            "# HELP rc_door_probe_ok One named probe: 1 green, 0 red; a probe that is not configured is absent.",
            "# TYPE rc_door_probe_ok gauge"]
    for check in result["checks"]:
        if check["ok"] is None:
            continue
        required = "true" if check["check"] in health.REQUIRED else "false"
        out.append(f"rc_door_probe_ok{_labels(check=check['check'], required=required)} {1 if check['ok'] else 0}")

    try:
        rows = boards.board_list()
    except Exception:                               # noqa: BLE001 - the artifacts probe already says why
        rows = None
    if rows is not None:
        out += ["# HELP rc_door_envelope_present 1 when a board's v2 envelope is on disk for the door to serve.",
                "# TYPE rc_door_envelope_present gauge"]
        out += [f"rc_door_envelope_present{_labels(board=row['board'])} {1 if row['present'] else 0}" for row in rows]
        # #1758: the size budget read on the built envelopes, where the real ones are (CI has only fixtures).
        present = [row for row in rows if row["present"]]
        out += ["# HELP rc_door_envelope_bytes A present envelope's size: gzip as stored, and its data as JSON text.",
                "# TYPE rc_door_envelope_bytes gauge"]
        for row in present:
            out.append(f"rc_door_envelope_bytes{_labels(board=row['board'], form='gzip')} {row['stored_bytes']}")
            out.append(f"rc_door_envelope_bytes{_labels(board=row['board'], form='text')} {row['data_bytes']}")
        out += ["# HELP rc_door_envelope_budget A present envelope against its size budget: 0 ok, 1 warn, 2 fail.",
                "# TYPE rc_door_envelope_budget gauge"]
        for row in present:
            level = v2_envelope.size_verdict(row["board"], row["stored_bytes"], row["data_bytes"])
            out.append(f"rc_door_envelope_budget{_labels(board=row['board'])} "
                       f"{v2_envelope.BUDGET_LEVELS.index(level)}")

    out += ["# HELP rc_door_requests_total Answers the door gave, by route template, method and status.",
            "# TYPE rc_door_requests_total counter"]
    for (route, method, status), n in sorted(count.items()):
        out.append(f"rc_door_requests_total{_labels(route=route, method=method, status=str(status))} {n}")

    out += ["# HELP rc_door_request_duration_seconds Time from the request reaching the door to its answer.",
            "# TYPE rc_door_request_duration_seconds histogram"]
    rows = reg.buckets()
    for route in sorted(timed):
        for edge, n in zip(BUCKETS, rows.get(route, [0] * len(BUCKETS))):
            out.append(f"rc_door_request_duration_seconds_bucket{_labels(route=route, le=f'{edge:g}')} {n}")
        out.append(f"rc_door_request_duration_seconds_bucket{_labels(route=route, le='+Inf')} {timed[route]}")
        out.append(f"rc_door_request_duration_seconds_sum{_labels(route=route)} {seconds[route]:.6f}")
        out.append(f"rc_door_request_duration_seconds_count{_labels(route=route)} {timed[route]}")
    return "\n".join(out) + "\n"
