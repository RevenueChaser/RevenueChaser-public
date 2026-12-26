"""The FastAPI wiring of the v2 door: six read routes (the fifth, ``/metrics``, is #1592; the sixth, a board part, #1788), the guards around them, and the static v2 web files.

Run plan row 6 (#1264, epic #1238). Everything the routes decide lives in :mod:`v2.door.boards` and
:mod:`v2.door.health`; this module is the HTTP surface and the guards, so a change to a rule is a change to a
tested function and not to a decorator.

**One prefix writes, and nothing else.** Step 7 (#1317) adds the proxy under ``/api/v1/proxy``; everywhere else
the door still refuses every method but ``GET``, ``HEAD`` and ``OPTIONS`` with 405 — not because no write route is
declared there, which would silently stop being true, but because the guard sits in front of every route the app
has. ``v2/tests/test_door_app.py`` fails if the guard stops holding.

What the proxy lets through is :func:`v2.door.proxy.decide` and nothing in this module: the handler below asks it,
forwards when it says so, and writes the line. A rule read here would be a rule that could not be mutation-tested.
"""
from __future__ import annotations

import gzip
import time
from mimetypes import guess_type
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from revenuechaser.core import v2_envelope, v2_parts
from revenuechaser.v2.door import boards, config, health, marks, metrics, proxy, quotes, writelog

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# The one prefix a write may arrive on. Everything under it is classified by the route table; everything outside it
# is read-only, as it was in step 6.
PROXY_PREFIX = f"{config.API_PREFIX}/proxy"

# Where the `web` job's build lands (`v2/README.md` decision 6). Mounted when it is there; a door started from a
# checkout that has never run `npm run build` serves the API and says so at `/`, rather than failing to start.
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


def content_security_policy() -> str:
    """The door's CSP: its own origin, plus the Grafana origin as the one thing its pages may frame.

    No CDN is named, ever (`v2/README.md` decision 2): v2 runs on a tailnet with no guaranteed outbound internet.
    ``frame-ancestors 'none'`` is the other direction — nothing may frame the door — and is why Grafana's own
    header, not this one, is what lets the v2 Settings screen show the RC boards (home-server
    `units/grafana-server.service.d/life.conf`).
    """
    frame = config.grafana_origin()
    return "; ".join([
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        f"frame-src {frame}" if frame else "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ])


class WebFiles(StaticFiles):
    """The built web shell; Vite's hashed files under ``assets/`` never change, so they are ``immutable`` (#1757).

    ``index.html`` keeps the default revalidation: it is the one file that names the new hashes after a deploy.

    An asset with a ``.gz`` beside it (the image's web stage writes one per ``.js`` and ``.css``) is sent as that file,
    ``Content-Encoding: gzip``, to a client that accepts gzip: the shell's 323 kB of JS travel as 108 kB (plan A5),
    compressed once at build and never per request. A client without gzip gets the plain file.
    """

    def file_response(self, full_path, stat_result, scope, status_code=200):
        path = Path(full_path)
        if path.parent.name != "assets":
            return super().file_response(full_path, stat_result, scope, status_code)
        packed = path.with_name(path.name + ".gz")
        accepts = any(k == b"accept-encoding" and b"gzip" in v for k, v in scope.get("headers", []))
        if accepts and packed.is_file():
            response = super().file_response(packed, packed.stat(), scope, status_code)
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Content-Type"] = guess_type(path.name)[0] or "application/octet-stream"
        else:
            response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        response.headers["Vary"] = "Accept-Encoding"
        return response


def create_app() -> FastAPI:
    """The door's app. Built by a function, not at import, so a test can build one per environment."""
    app = FastAPI(title="RevenueChaser v2 door", version=config.DOOR_VERSION,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts()))

    @app.middleware("http")
    async def read_only(request: Request, call_next):
        """405 for anything but a read, and the door's headers on every answer; every answer is counted (#1592)."""
        started = time.monotonic()
        if request.method.upper() not in READ_METHODS and not request.url.path.startswith(f"{PROXY_PREFIX}/"):
            response: Response = JSONResponse(
                {"detail": f"only {PROXY_PREFIX} takes a write; every other route of the door is read-only"},
                status_code=405, headers={"Allow": ", ".join(sorted(READ_METHODS))})
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = content_security_policy()
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        metrics.REGISTRY.observe(metrics.route_label(request.url.path), request.method, response.status_code,
                                 time.monotonic() - started)
        return response

    _routes(app)
    if WEB_DIST.is_dir():
        app.mount("/", WebFiles(directory=str(WEB_DIST), html=True), name="web")
    else:
        @app.get("/", include_in_schema=False)
        def no_web() -> Response:
            return Response(f"v2 web files are not built ({WEB_DIST}); {config.API_PREFIX} answers\n",
                            media_type="text/plain; charset=utf-8")
    return app


def _routes(app: FastAPI) -> None:
    api = config.API_PREFIX

    @app.get(f"{api}/health")
    def get_health() -> Response:
        """One probe per dependency, each with a 2 s budget; 503 when a required probe is red."""
        result = health.run()
        return JSONResponse(result, status_code=200 if result["status"] == "ok" else 503,
                            headers={"Cache-Control": "no-store"})

    @app.get(f"{api}/metrics")
    def get_metrics() -> Response:
        """The Prometheus scrape page (#1592): answers by route and status, latency, the probes, the envelopes."""
        return Response(metrics.render(), media_type=metrics.CONTENT_TYPE, headers={"Cache-Control": "no-store"})

    @app.get(f"{api}/version")
    def get_version() -> Response:
        """Which commit is serving, which envelope contract it speaks, and the boards it knows."""
        return JSONResponse({"door_version": config.DOOR_VERSION,
                             "build_sha": config.build_sha(),
                             "envelope_schema_version": v2_envelope.ENVELOPE_SCHEMA_VERSION,
                             "boards": list(boards.board_keys()),
                             # {board: run_id}: a client polls this and refetches only a board whose run moved (#1757).
                             "run_ids": boards.run_ids()},
                            headers={"Cache-Control": "no-store"})

    quotes.register(app, api)  # GET /quotes?since= (#1764): the live lane, logic in v2/door/quotes.py

    @app.get(f"{api}/marks")
    def get_marks() -> Response:
        """``{ticker: version}`` of every company mark we hold (#1858), so a tile never asks for one we do not."""
        return JSONResponse(marks.index(), headers={"Cache-Control": "no-cache"})

    @app.get(f"{api}/marks/{{ticker}}")
    def get_mark(ticker: str, v: str = "") -> Response:
        """One company's mark as a small PNG (contract §9.1). Kept by the browser when asked by its version."""
        version = marks.index().get(ticker)
        raw = marks.stored_bytes(ticker) if version else None
        if raw is None:
            return JSONResponse({"detail": "no mark for this ticker"}, status_code=404)
        fresh = "private, max-age=31536000, immutable" if v == version else "no-cache"
        return Response(raw, media_type="image/png", headers={"Cache-Control": fresh})

    @app.get(f"{api}/boards")
    def get_boards() -> Response:
        """Every board's metadata and whether its envelope is present — never a board's rows."""
        return JSONResponse({"boards": boards.board_list()}, headers={"Cache-Control": "no-cache"})

    @app.get(f"{api}/boards/{{board}}")
    def get_board(board: str, request: Request) -> Response:
        """One board's envelope, served gzip as stored — the same bytes, not a re-serialisation.

        ``Content-Encoding: gzip`` when the client accepts it (every browser does), so nothing is compressed per
        request and the ``data`` the door hands over is byte for byte the ``data`` ``write_board`` hashed. A client
        that does not accept gzip gets it decompressed here, as the dashboard's payload route does.
        """
        try:
            raw = boards.stored_bytes(board)
        except boards.UnknownBoard:
            return JSONResponse({"detail": f"unknown board: {board}"}, status_code=404)
        except boards.NoEnvelope:
            return JSONResponse({"detail": f"no envelope for {board} yet"}, status_code=404)
        return _stored(raw, request)

    @app.get(f"{api}/boards/{{board}}/part/{{key}}")
    def get_board_part(board: str, key: str, request: Request) -> Response:
        """One part of a board (``core/v2_parts``, #1788): a side envelope of the same run, served like the board's."""
        try:
            raw = boards.stored_part_bytes(board, key)
        except boards.UnknownBoard:
            return JSONResponse({"detail": f"unknown board: {board}"}, status_code=404)
        except v2_parts.BadPartKey:
            return JSONResponse({"detail": "a part key is [a-z0-9][a-z0-9_-]{0,63}"}, status_code=404)
        except boards.NoEnvelope:
            return JSONResponse({"detail": f"no part {key} for {board} now"}, status_code=404)
        return _stored(raw, request)

    def _stored(raw: bytes, request: Request) -> Response:
        """Stored gzip bytes with their ETag: 304 on a match, gzip as stored, or decompressed for a client that asks."""
        tag = boards.etag(raw)
        headers = {"Cache-Control": "no-cache", "Vary": "Accept-Encoding", "ETag": tag}
        if tag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
            return Response(status_code=304, headers=headers)      # unchanged bytes: the client keeps its copy
        if "gzip" in request.headers.get("accept-encoding", ""):
            headers["Content-Encoding"] = "gzip"
            return Response(raw, media_type="application/json", headers=headers)
        return Response(gzip.decompress(raw), media_type="application/json", headers=headers)

    @app.api_route(f"{PROXY_PREFIX}/{{path:path}}", methods=["GET", "POST"])
    async def proxied(path: str, request: Request) -> Response:
        """One of the dashboard's routes, pressed under its class — Read, Private, Write or Guarded.

        ``async def`` so the body is read without blocking, and :func:`v2.door.proxy.forward` — a blocking
        loopback call with a timeout — is handed to the threadpool, so one slow press does not stop the event loop
        and with it the health route a monitor is reading.

        The method is the caller's, not a guessed one: the prefix declares ``GET`` and ``POST``, and the route
        table decides which of the two a given path answers. Anything else gets FastAPI's own 405 before this runs.
        """
        upstream_path = "/" + path
        decision = proxy.decide(request.method, upstream_path, request.headers)
        started = time.monotonic()
        answer, status = await _answer(decision, request)
        _log(decision, request, upstream_path, status, started)
        return answer


async def _answer(decision: proxy.Decision, request: Request) -> tuple[Response, int]:
    """The answer this decision leads to, and the status the write log records.

    A refusal never reaches :func:`v2.door.proxy.forward`: the only call to it is below the ``allowed`` check, so
    a route the table guards cannot be pressed by a bug in the error handling either.
    """
    if not decision.allowed:
        return JSONResponse({"detail": decision.reason,
                             "klass": decision.klass.value if decision.klass else None},
                            status_code=decision.status), decision.status
    body = await request.body()
    if len(body) > proxy.MAX_BODY_BYTES:
        # Settings' presses are small JSON objects or empty. A door that streamed an unbounded body to the
        # dashboard would be a way to spend the dashboard's memory through the door.
        return JSONResponse({"detail": f"a press carries at most {proxy.MAX_BODY_BYTES} bytes"},
                            status_code=413), 413
    if not proxy.body_allowed(decision.upstream_path, request.headers, body, request.url.query):
        return JSONResponse({"detail": "this press takes one form only: no_fetch=1 for a Refresh, the days for a Fetch, "
                                       "the kept page to put back"},
                            status_code=400), 400
    try:
        status, headers, out = await run_in_threadpool(
            proxy.forward, request.method, decision.upstream_path, request.url.query,
            proxy.forwarded_headers(request.headers), body)
    except proxy.UnsafeUpstream as exc:
        # The misconfiguration is the box's, so it is named; the caller is told nothing about where the door
        # would have gone, because that is the one value worth keeping to ourselves here.
        return JSONResponse({"detail": f"the door's upstream is misconfigured: {exc}"}, status_code=500), 500
    except proxy.UpstreamUnreachable:
        return JSONResponse({"detail": "the dashboard did not answer"}, status_code=504), 504
    return Response(out, status_code=status, media_type=headers.get("Content-Type", "application/json"),
                    headers={"Cache-Control": "no-store"}), status


def _log(decision: proxy.Decision, request: Request, path: str, status: int, started: float) -> None:
    """One write-log line, when the class is one the log is for (a read is not)."""
    if not writelog.should_record(decision):
        return
    writelog.record(decision, method=request.method, path=path, login=proxy.login_of(request.headers),
                    status=status, duration_ms=int((time.monotonic() - started) * 1000))


app = create_app()
