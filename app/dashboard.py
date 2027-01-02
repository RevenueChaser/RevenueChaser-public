"""RevenueChaser interactive dashboard — Flask app with sidebar tabs + iframes.

Run:  python -m revenuechaser.app.dashboard   ->  http://localhost:8000

Tabs (grouped): Research (Earnings Radar, SPX Gamma,
Financials), Screeners (Sector Rotation, Asymmetric Growth,
Swing Potential, Fundamentals), Ownership (SEC 13F, LEAPS), TradeWhisperer.
Each tab is an iframe serving the module's latest generated HTML
(regenerated on demand via /run/* routes).

This is a LOCAL, on-demand tool.
"""
import gzip
import hashlib
import json
import logging
import math
import os
import re
import signal as _signal
import subprocess
import sys
import threading
import time
import webbrowser
from collections import OrderedDict
from datetime import date, timedelta
from pathlib import Path

from flask import Flask, Response, g, jsonify, redirect, render_template, request, send_from_directory
from markupsafe import Markup

from revenuechaser.core import board_record, config, rawstore, reporting_common, templating
from revenuechaser.core.calendar import today_ny
from revenuechaser.core.providers.unusual_whales import UWClient
from revenuechaser.core.rawstore import StoreLockedError
from revenuechaser.core.reporting_common import drop_board_data, payload_path
from revenuechaser.rcdata import caps
from . import column_fill
from . import runners
from . import jobs
from . import logview
from . import runview
from .number_check import checks as number_check
from .source_test import checks as source_test

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("dashboard")
# The Logs tab polls /api/logs every few seconds, the Runs tab /api/runs; keep both out of the log it shows.
logview.quiet_polling()
logview.quiet_path(runview.POLL_PATH)
jobs.count_columns = column_fill.after_job

app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent.parent / "templates"))
# Local tool served with debug=False, which makes Jinja compile the template once
# and cache it for the life of the process — so an edit to dashboard.html silently
# does not appear until the server is restarted. Re-check the file instead; the
# cost is one stat() per render.
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True
@app.errorhandler(StoreLockedError)
def _store_locked(exc: StoreLockedError):
    """Render the one failure that has a concrete, one-step fix.

    Without this every board answers a bare 500 and the actual cause — DuckDB
    naming the process that holds the file — stays buried in the server log.
    JSON for /api callers so the dashboard's own polling stays parseable; a
    readable page for anything in an iframe. 503: the service is unavailable
    right now, not broken.
    """
    logger.error("store locked: %s", exc)
    if request.path.startswith("/api/"):
        return jsonify({
            "ok": False, "error": "store_locked", "message": exc.headline(),
            "remedy": exc.remedy(), "holder": exc.holder_label(),
            "pid": exc.holder_pid,
        }), 503
    # core.templating, not render_template: Flask autoescapes only .html/.xml, so a
    # .html.j2 page would render the driver's text raw (F7, #144).
    return templating.render(
        "store_locked.html.j2", holder=exc.holder_label(), pid=exc.holder_pid,
        holder_path=exc.holder_path, remedy=exc.remedy(), detail=exc.detail,
        db_path=exc.path), 503


# ── local-only guard (B1) ────────────────────────────────────────────────────
# The dashboard binds to 127.0.0.1 but has no login, so any web page the user
# visits could POST to it (start a 2 h crawl, burn UW quota, edit the
# watchlist) or, via DNS rebinding, read its APIs. Two cheap checks close that:
#   - Host must be a loopback name (a rebinding page arrives with its own
#     hostname in Host), or one of the exact names RC_ALLOWED_HOSTS lists, for a
#     machine reached over a private network by its own name;
#   - a state-changing request must not come from another site (browsers send
#     Origin and Sec-Fetch-Site on cross-site requests; same-origin fetches from
#     the dashboard's own pages and its iframes pass).
# A page on another localhost port is same-site and its Origin host is localhost, so
# those two checks let its simple form/fetch POST through (#231). So every non-safe
# method also needs a custom header: a custom header forces a CORS preflight, which
# this server never answers, so another origin cannot send it. Every page the
# dashboard serves sends it (value = the sender: ``dashboard``, a board key,
# ``e2e``, ``cli``); the automations route also wants its own exact value (#130).
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_PANEL_HEADER = "X-RC-Panel"


def _host_name(value: str) -> str:
    """``"localhost:8000"`` -> ``"localhost"``; ``"[::1]:8000"`` -> ``"[::1]"``."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value.split("]", 1)[0] + "]"
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _extra_allowed_hosts() -> frozenset[str]:
    """The ``Host`` names ``RC_ALLOWED_HOSTS`` adds to the loopback set, read per request.

    A machine reached over a private network by its own name (a tailnet name, say) arrives with
    that name in ``Host``, which the loopback-only check refuses. This variable names the extra
    hosts, comma-separated and **exact**: a wildcard is not a host name and is dropped, so one
    entry can never widen to a whole suffix. Unset or empty changes nothing, so the default stays
    loopback only. It widens the ``Host`` check alone — the server still binds 127.0.0.1, so
    reaching it by that name needs something that forwards the port.
    """
    raw = os.getenv("RC_ALLOWED_HOSTS", "")
    return frozenset(h for h in (_host_name(part) for part in raw.split(",")) if h and "*" not in h)


def _allowed_host(value: str) -> bool:
    """True when ``value`` (a ``Host``, or an ``Origin``'s netloc) is loopback or listed."""
    name = _host_name(value)
    return name in _LOCAL_HOSTS or name in _extra_allowed_hosts()


def _from_another_site() -> bool:
    """True when the browser says the request came from a page of another site.

    ``same-origin`` (the shell's iframes) and ``none`` (the address bar) are ours; so is a client that
    sends no ``Sec-Fetch-Site`` (curl, the test client). Another localhost port is ``same-site``, which
    is why that value counts as another site here (#231).
    """
    return (request.headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site")


@app.before_request
def _local_only():
    if not _allowed_host(request.host):
        return jsonify({"ok": False, "error": "forbidden host"}), 403
    if request.method in _SAFE_METHODS:
        return None
    if (request.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
        return jsonify({"ok": False, "error": "cross-site request refused"}), 403
    origin = request.headers.get("Origin")
    if origin and origin != "null":
        from urllib.parse import urlsplit
        if not _allowed_host(urlsplit(origin).netloc):
            return jsonify({"ok": False, "error": "cross-site request refused"}), 403
    elif origin == "null":
        return jsonify({"ok": False, "error": "cross-site request refused"}), 403
    if not (request.headers.get(_PANEL_HEADER) or "").strip():
        return jsonify({"ok": False, "error": "panel header required: reload this board"}), 403
    return None


@app.before_request
def _wl_view_read_only():
    """The Watch lists board's Option watch + earnings view is no stored list (plan v6 step 17): every write and the
    export of its id are refused here, in one place, before a route could answer with the view's payload."""
    path = request.path
    if not path.startswith("/api/watchlists/"):
        return None
    from revenuechaser.module_watchlists import board as wl_board
    view = f"/api/watchlists/{wl_board.SET_VIEW_ID}"
    if (path == view or path.startswith(view + "/")) and (
            request.method not in _SAFE_METHODS or path.endswith("/export.txt")):
        return jsonify({"ok": False, "error": "the Option watch + earnings view is read only"}), 400
    return None


#: Routes that never read the serving store: static files, and the Prometheus scrape (#527 plan B1), which reads only
#: the ops store and small files and must not take raw.duckdb's lock every minute.
_NO_STORE_SESSION = frozenset({"static", "metrics"})


@app.before_request
def _open_store_session():
    """One store handle per request instead of one per query.

    A board render or /api call runs many small store reads; opening the
    500 MB file costs ~100 ms each time, re-using an open one < 1 ms. The
    handle is opened lazily (a request that never touches the store never
    locks it) and closed in ``_close_store_session`` — never held between
    requests, so scheduled jobs still get the file. Static files skip it.
    """
    if request.endpoint in _NO_STORE_SESSION:
        return
    g._store_session = rawstore.session()
    g._store_session.__enter__()


@app.teardown_request
def _close_store_session(exc):
    sess = g.pop("_store_session", None)
    if sess is not None:
        sess.__exit__(None, None, None)


#: What ``_compress_and_tag`` gzips and tags: pages, data and static text. Fonts and images are compressed already.
_COMPRESSIBLE = frozenset({"text/html", "application/json", "text/css", "text/javascript",
                           "application/javascript", "image/svg+xml"})
#: Static files compressed once per version (key: their ETag). shortcut: one entry per static file version, emptied
#: by the restart every deploy does; bound it if static files ever change without a restart.
_STATIC_GZ: dict[str, bytes] = {}


def _compress_and_tag(resp):
    """gzip a page, JSON or static text answer and give it an ETag, so an unchanged one answers ``304``.

    The ETag is the file's own (``send_file``) or a hash of the body, with ``-gz`` for the compressed form; a
    matching ``If-None-Match`` gets ``304`` and no body. A generator (streamed) answer is left alone.
    """
    if resp.status_code != 200 or resp.mimetype not in _COMPRESSIBLE:
        return resp
    if resp.is_streamed and not resp.direct_passthrough:
        return resp
    resp.direct_passthrough = False  # send_file's file wrapper: read it so it can be hashed and compressed
    body = resp.get_data()
    gz = ("Content-Encoding" not in resp.headers and len(body) >= 1024
          and bool(request.accept_encodings["gzip"]))
    etag = (resp.get_etag()[0] or hashlib.blake2b(body, digest_size=16).hexdigest()) + ("-gz" if gz else "")
    resp.set_etag(etag)
    resp.vary.add("Accept-Encoding")
    if request.if_none_match.contains(etag):
        resp.status_code = 304  # Werkzeug drops the body and its entity headers
        return resp
    if gz:
        if request.endpoint == "static":
            data = _STATIC_GZ.get(etag) or _STATIC_GZ.setdefault(etag, gzip.compress(body, compresslevel=6))
        else:
            data = gzip.compress(body, compresslevel=5)
        resp.set_data(data)
        resp.headers["Content-Encoding"] = "gzip"
    return resp


#: Answers for the owner alone, his positions (#1818) and the market odds (#1819): never tagged, never kept by a browser.
_PRIVATE_ENDPOINTS = frozenset({"api_portfolio_v2", "api_oipd_odds"})


@app.after_request
def _no_cache(resp):
    """The running app window must always pick up the latest board + template, so nothing is cached unchecked.

    Pages and JSON with an ETag go out ``no-cache``: the browser asks every time and an unchanged one answers
    ``304`` with no body, so the data is still always fresh. Other answers stay ``no-store``.
    """
    if request.endpoint in _PRIVATE_ENDPOINTS:
        resp.headers["Cache-Control"] = "no-store"          # the owner's own figures: no browser keeps them
        return resp
    resp = _compress_and_tag(resp)
    if request.endpoint == "static":
        return resp  # vendor JS / icons: the browser keeps them and revalidates by ETag
    ct = (resp.headers.get("Content-Type") or "")
    if resp.status_code in (200, 304) and resp.get_etag()[0]:
        resp.headers["Cache-Control"] = "no-cache"
    elif "text/html" in ct or resp.status_code in (200, 302):
        resp.headers["Cache-Control"] = "no-store, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp


# Register module runners with the job queue. ``produces`` lists which iframes
# to reload when the job completes.
jobs.register("earnings", runners.run_earnings_range, ["module_earnings_radar"], requires_uw=False)  # store only, #1860
jobs.register("earnings_put_back", runners.put_back_earnings, ["module_earnings_radar"], requires_uw=False)  # #2873
# The daily record (avo, 27 Dec 2026): the same scoring written to its own table; no page changes, so nothing reloads.
jobs.register("earnings_record", runners.run_earnings_record, [], requires_uw=False)
# The old LEAPS scan is NOT registered (#730) and stays off: the board is now built from the rcdata layer's
# ``option_far_contract`` (#746), which the builder's ``ibkr/far_contracts`` dataset fills on its own schedule, so the
# board has no Fetch of its own. Leaving the name out of the registry is the gate: ``jobs.submit`` has no runner for
# it, so no Fetch button, no ``POST /run/module_leaps`` and no scheduled call can start the old scan.
# The old scan's code is gone too (#746 plan step 4); only the 409 below is left for old bookmarks.
# 13F Fetch = refresh the names/sectors and shares outstanding the dashboard owns, render the board (backend D4).
# The numbers are the builder's (G9), so the Fetch asks the SEC for nothing. It needs no UW key — the
# names/sectors step is best-effort and opens its own client (#206).
jobs.register("module_sec_13f", runners.build_sec13f, ["module_sec_13f"], requires_uw=False, lane="long",
              cancellable=True)
# no deadline: fewer than 5 recorded runs (23 Oct); set from job_runs when measured
# Store-only: the map, holdings and money flow read stored bars and fund lists, no provider call.
jobs.register("rotation", runners.run_rotation_latest, ["module_sector_rotation"], requires_uw=False)
jobs.register("moneyflow", runners.run_money_flow_latest, ["module_sector_rotation"], requires_uw=False)
jobs.register("spxgamma", runners.run_spxgamma, ["module_spx_gamma"], requires_uw=False)  # #2014 1.9: the chain
jobs.register("spxgamma_stored", runners.run_spxgamma_stored, ["module_spx_gamma"], requires_uw=False)  # #179 D5
# The 2-year history pull (D1): past raw days only, so no board reloads. Checkpoints between sessions.
# no deadline: fewer than 5 recorded runs (25 Oct); set from job_runs when measured
jobs.register("spxgamma_history", runners.run_spxgamma_history, [], lane="long", cancellable=True)
jobs.register("quick", runners.run_quick, ["module_financials"], requires_uw=False)
# These reach job_control checkpoints, so a running one can be cancelled (#243, #26 PL4). Swing and Fundamentals score
# the whole screenable universe since #383 R3 C12 (card C: ~3,520 names), so they run on the long lane.
jobs.register("module_asymmetric_growth", runners.run_asymmetric_growth,
              ["module_asymmetric_growth"], requires_uw=False, cancellable=True)
jobs.register("swing", runners.run_swing, ["module_swing_potential"],
              requires_uw=False, lane="long", cancellable=True)
jobs.register("module_fundamentals", runners.run_fundamentals,
              ["module_fundamentals"], requires_uw=False, lane="long", cancellable=True)
# Lifecycle (#65): store only, so its one job is the v2 screen's REFRESH; it stops between two price reads.
jobs.register("module_lifecycle", runners.run_lifecycle, ["module_lifecycle"],
              requires_uw=False, lane="long", cancellable=True)
# Chart Setups (#68): the same kind of job.
jobs.register("module_chart_setups", runners.run_chart_setups, ["module_chart_setups"],
              requires_uw=False, lane="long", cancellable=True)
jobs.register("module_comovement", runners.run_comovement, ["module_comovement"], requires_uw=False)
jobs.register("comovement_recompute", runners.run_comovement_recompute,
              ["module_comovement", "module_settings"], requires_uw=False)
# v2's press on a Co-movement control (#1238): one part file beside the envelope, so no v1 tab reloads.
jobs.register("comovement_variant", runners.run_comovement_variant, [], requires_uw=False)
# The Swing board scores only on a Fetch (a Refresh serves the stored payload, K4), so a saved threshold
# re-derives the Settings card alone (#384 SW-S4).
jobs.register("settings_refresh", runners.run_settings, ["module_settings"], requires_uw=False)
# The journey table's disk picture (#434): a readdir/stat walk of the HDD trees, so it belongs on the long worker
# and never in a render. It re-renders the Settings board when it is done, so ``produces`` names that board and the
# shell reloads the tab -- without it a 25 s walk is invisible and the page keeps serving its old artifact.
jobs.register("storage_picture", lambda uw=None: _run_storage_picture(uw), ["module_settings"],
              requires_uw=False, lane="long")
jobs.register("module_value_chain", runners.run_value_chain, ["module_value_chain"], requires_uw=False)
# The Relatedness board's whole-board Fetch: the profiling pass the weekly task used to run in a writer process of
# its own, which is how it met a held relatedness.duckdb and exited on StoreLockedError (#1255). It is the long
# profiling run, so the long lane; its own ``job_lock("relatedness")`` is inside ``engine.run``, and it reaches no
# ``job_control`` checkpoint, so it is not cancellable.
jobs.register("module_relatedness", runners.run_relatedness, ["module_relatedness"], requires_uw=False, lane="long")
# The Relatedness writer comparison (#370): one provider + model on at most 100 names, no board table written.
# Implied Probability (decision B): store-only, reads the nightly options build.
jobs.register("module_oipd", runners.run_oipd, ["module_oipd"], requires_uw=False)
# News (S9, S16): store-only; builds boards/news.duckdb from market.economic_event, then renders.
jobs.register("module_news", runners.run_news, ["module_news"], requires_uw=False)
# News live (#673): the listener (module_news/tape.py) queues this every 5 minutes; headlines only, then the page.
# produces nothing: the shell would reload the News frame (and alert a gap) every 5 minutes; the page polls itself.
jobs.register("news_headlines", runners.run_news_headlines, [], requires_uw=False)
# News ticker box (plan step 3): one name's headlines from IBKR on a click; the page reads them back by GET.
jobs.register("news_ticker", runners.run_news_ticker, [], requires_uw=False)
# News X lane (plan step 5): RC's own X reader, queued every 30 minutes by life-rc-x-follow.timer.
jobs.register("news_x_follow", runners.run_news_x_follow, [], requires_uw=False)
# News reading (#1234): EVREN reads the finished hour's stored headlines and the reading is stored as
# fixed-schema fields, each carrying its source sentence. Queued hourly by RC-News-Reading-Hourly. Produces
# nothing: it writes no page, and the reading is read back by GET /api/news/reading.
jobs.register("news_reading", runners.run_news_reading, [], requires_uw=False)
# News sentiment (avo 13 Dec 2026): the LLM job news.sentiment (module_news/sentiment_llm.py) labels the headlines
# waiting for a label. Queued hourly by RC-News-Sentiment-Hourly. Produces nothing: it writes no page.
jobs.register("news_sentiment", runners.run_news_sentiment, [], requires_uw=False)
# Welcome (decision A): store-only; builds boards/welcome.duckdb from stored inputs, then renders.
jobs.register("module_welcome", runners.run_welcome, ["module_welcome"], requires_uw=False)
# Credit report (#63): EVREN reads waiting reports (#2346, job credit_report.reading), then the pass checks the
# inbox's weekly PDFs and their readings into boards/credit_report.duckdb. Produces nothing: the page reads the board.
jobs.register("credit_report", runners.run_credit_report, [], requires_uw=False, lane="long")
# Portfolio (#1818): the owner's positions from IBKR's Flex report into boards/portfolio.duckdb. On the long lane because
# IBKR can take minutes to make a report. Produces nothing: the screen reads the board file.
jobs.register("portfolio", runners.run_portfolio, [], requires_uw=False, lane="long")
# Backtest (#2325): one rule on the past, in a child process with its own memory limit, so on the long lane and cancellable.
jobs.register("backtest", runners.run_backtest, ["module_backtest"], requires_uw=False, lane="long", cancellable=True, deadline_s=900)

TABS = [
    # The opening screen (decision A, avo 9 Nov 2026 17:26: "welcome gelsin").
    {"type": "header", "label": "Home"},
    {"type": "tab", "key": "module_welcome", "label": "Welcome", "url": "/view/module_welcome", "sub": True},
    # avo's own named lists (#786), the screen he opens first after Welcome: not downloaded data, so it sits in
    # Home beside it rather than under Research.
    {"type": "tab", "key": "module_watchlists", "label": "Watch lists", "url": "/view/module_watchlists",
     "sub": True},
    {"type": "header", "label": "Research"},
    {"type": "tab", "key": "module_news", "label": "News", "url": "/view/module_news", "sub": True},
    {"type": "tab", "key": "module_earnings_radar", "label": "Earnings Radar", "url": "/view/module_earnings_radar", "sub": True},
    {"type": "tab", "key": "module_spx_gamma", "label": "SPX Gamma", "url": "/view/module_spx_gamma", "sub": True},
    {"type": "tab", "key": "module_oipd", "label": "Implied Probability", "url": "/view/module_oipd", "sub": True},
    {"type": "tab", "key": "module_financials", "label": "Financials", "url": "/view/module_financials", "sub": True},
    # #63: the weekly US credit report, checked against its PDF, read from its board file on every load.
    {"type": "tab", "key": "module_credit_report", "label": "Credit Report", "url": "/view/module_credit_report",
     "sub": True},
    {"type": "header", "label": "Classification"},
    {"type": "tab", "key": "module_comovement", "label": "Co-movement", "url": "/view/module_comovement", "sub": True},
    {"type": "tab", "key": "module_value_chain", "label": "Value Chain", "url": "/view/module_value_chain", "sub": True},
    {"type": "tab", "key": "module_relatedness", "label": "Relatedness", "url": "/view/module_relatedness", "sub": True},
    {"type": "header", "label": "Screeners"},
    {"type": "tab", "key": "module_sector_rotation", "label": "Sector Rotation", "url": "/view/module_sector_rotation", "sub": True},
    {"type": "tab", "key": "module_asymmetric_growth", "label": "Asymmetric Growth", "url": "/view/module_asymmetric_growth", "sub": True},
    {"type": "tab", "key": "module_swing_potential", "label": "Swing Potential", "url": "/view/module_swing_potential", "sub": True},
    {"type": "tab", "key": "module_fundamentals", "label": "Fundamentals", "url": "/view/module_fundamentals", "sub": True},
    {"type": "header", "label": "Ownership"},
    {"type": "tab", "key": "module_sec_13f", "label": "SEC 13F", "url": "/view/module_sec_13f", "sub": True},
    # The board (#746): far-dated contracts from the rcdata layer, rendered in memory on each load.
    {"type": "tab", "key": "module_leaps", "label": "LEAPS", "url": "/view/module_leaps",
     "sub": True},
    {"type": "header", "label": "Ops"},
    {"type": "tab", "key": "module_settings", "label": "Settings", "url": "/view/module_settings", "sub": True},
]


def _uw() -> UWClient:
    return UWClient()


def _module_file(mod: str) -> Path:
    return {
        "module_earnings_radar": runners.EARNINGS_LATEST,
        # No "module_leaps": the board is rendered in memory from the rcdata layer (#746): no artifact, no payload.
        "module_sector_rotation": runners.ROTATION_LATEST,
        "module_sec_13f": runners.SEC_13F_LATEST,
        "module_financials": runners.QUICK_LATEST,
        "module_asymmetric_growth": runners.ASYMMETRIC_GROWTH_LATEST,
        "module_swing_potential": runners.SWING_LATEST,
        "module_fundamentals": runners.FUNDAMENTALS_LATEST,
        "module_comovement": runners.COMOVEMENT_LATEST,
        "module_value_chain": runners.VALUE_CHAIN_LATEST,
        "module_relatedness": runners.RELATEDNESS_LATEST,
        "module_oipd": runners.OIPD_LATEST,
        "module_news": runners.NEWS_LATEST,
        "module_welcome": runners.WELCOME_LATEST,
        "module_settings": runners.SETTINGS_LATEST,
        "module_vix": runners.VIX_LATEST,
        "module_lifecycle": runners.LIFECYCLE_LATEST,
        "module_chart_setups": runners.CHART_SETUPS_LATEST,
    }.get(mod)


# One outline icon per board (24 px box, stroke drawn by the shell). Below 1440 px wide the sidebar is a 64 px
# rail that shows only these (theme D, avo 12 Nov 2026, #761); the label stays as the item's name for a screen
# reader and as its hover title. A tab without an entry gets ``NAV_ICON_DEFAULT``.
NAV_ICONS = {
    "module_welcome": "M3 11l9-8 9 8M5 10v10h14V10",
    "module_watchlists": "M6 4h12v16l-6-4-6 4zM9 9h6",
    "module_news": "M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2M8 9h5M8 13h5",
    "module_earnings_radar": "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12l6-6",
    "module_spx_gamma": "M3 12c3-6 6-6 9 0s6 6 9 0",
    "module_oipd": "M3 19h18M4 18c3 0 4-12 8-12s5 12 8 12",
    "module_financials": "M5 20V10M10 20V4M15 20v-8M20 20v-5",
    "module_comovement": "M3 16l5-5 4 3 9-8M3 20l5-4 4 2 9-6",
    "module_value_chain": "M10 14l4-4M8 17l-2 2a3 3 0 0 1-4-4l3-3a3 3 0 0 1 4 0M16 7l2-2a3 3 0 0 1 4 4l-3 3a3 3 0 0 1-4 0",
    "module_relatedness": "M4 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M16 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M10 18a2 2 0 1 0 4 0"
                          "a2 2 0 1 0-4 0M7 8l4 8M17 8l-4 8M8 6h8",
    "module_sector_rotation": "M20 12a8 8 0 0 1-14 5M4 12a8 8 0 0 1 14-5M18 3v4h-4M6 21v-4h4",
    "module_asymmetric_growth": "M3 17l6-6 4 4 8-8M15 7h6v6",
    "module_swing_potential": "M3 14l4-6 4 8 4-10 4 6 2-2",
    "module_fundamentals": "M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3",
    "module_credit_report": "M6 3h9l4 4v14H6zM9 10h7M9 14h7M9 18h4",
    "module_sec_13f": "M3 21h18M5 21V9l7-5 7 5v12M9 21v-6h6v6",
    "module_leaps": "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
    "module_settings": "M9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
}
NAV_ICON_DEFAULT = "M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0"


def _nav_groups(tabs: list[dict]) -> list[dict]:
    """Fold the flat ``TABS`` list into single-level collapsible groups.

    The child key is ``tabs`` (not ``items``) so Jinja does not resolve it to the
    dict ``.items`` method.
    """
    groups: list[dict] = []
    for t in tabs:
        if t["type"] == "header":
            groups.append({"label": t["label"], "tabs": []})
        else:
            t = {**t, "icon": NAV_ICONS.get(t["key"], NAV_ICON_DEFAULT)}
            if groups:
                groups[-1]["tabs"].append(t)
            else:
                groups.append({"label": "", "tabs": [t]})
    return groups


NAV_GROUPS = _nav_groups(TABS)


# ── views ──
@app.route("/")
def index():
    return render_template("dashboard.html", tabs=TABS, nav_groups=NAV_GROUPS,
                           quick_ticker=runners._last_quick_ticker(),
                           # The palette and the stored-theme script are reporting_common's, the one place
                           # they are defined (#184); both are code constants, not data.
                           theme_css=Markup(reporting_common.THEME_CSS),
                           theme_js=Markup(reporting_common.THEME_JS),
                           theme_bg={k: v["bg"] for k, v in reporting_common.THEME_TOKENS.items()})


@app.route("/view/<mod>/payload.json")
def view_payload(mod: str):
    """A board's data outside its HTML (K10, #383 C6a): the stored gzip file, sent as it is.

    ``Content-Encoding: gzip`` when the client accepts it (every browser does), so nothing is compressed per
    request; plain JSON otherwise. 404 for an unknown board or one with no payload file.
    """
    f = _module_file(mod)
    if f is None:
        return "Unknown module", 404
    try:
        data = payload_path(f).read_bytes()
    except FileNotFoundError:
        return "no payload", 404, {"Content-Type": "text/plain; charset=utf-8"}
    if request.accept_encodings["gzip"]:
        resp = Response(data, mimetype="application/json")
        resp.headers["Content-Encoding"] = "gzip"
    else:
        resp = Response(gzip.decompress(data), mimetype="application/json")
    resp.headers["Vary"] = "Accept-Encoding"  # ETag and Cache-Control: no-cache come from _no_cache
    return resp


@app.route("/view/<mod>")
def view(mod: str):
    if mod == "module_spx_gamma":
        return _view_spxgamma()
    if mod == "activity":   # closed 11 Nov 2026 (avo): its jobs, logs and watch lists are on Settings' Fetch/Health tab
        return redirect("/view/module_settings")
    if mod == "module_leaps":          # #746: from the rcdata layer; never the old board cached on disk (#730)
        return _view_leaps()
    if mod == "module_watchlists":     # #786: avo's own lists, read from their own board file on every load
        return _view_watchlists()
    if mod == "module_credit_report":  # #63: read from its board file on every load; its Fetch writes no artifact
        return _view_credit_report()
    if mod == "logs":
        return logview.render_page(logview.page_payload())
    if mod == "runs":
        return runview.render_page(runview.page_payload())
    f = _module_file(mod)
    if f is None:
        return "Unknown module", 404
    # General rule: Refresh (?refresh=1) drops the cached html and recomputes the
    # board FROM THE STORES (rcdata serving, boards/<board>.duckdb) — no network — for every board
    # backed by downloaded data. A plain load (no param) serves the existing
    # artifact, or self-heals from the store when it is missing.
    is_refresh = request.args.get("refresh") is not None
    if is_refresh and _from_another_site():
        # A GET carries no Origin and no X-RC-Panel, so an <img src=".../view/x?refresh=1"> on any
        # page the user visits would drop the cache and rebuild the board (#175 review).
        return "refresh refused: not requested from this dashboard", 403, {"Content-Type": "text/plain; charset=utf-8"}
    if mod == "module_financials" and is_refresh:
        # Financials is per-ticker: the ticker in the box drives the store-only
        # re-render (run_quick_cached drops the stale artifact when it must).
        ticker = (request.args.get("ticker") or "").strip().upper() or None
        if ticker is not None and not _valid_ticker(ticker):
            return "bad ticker", 400, {"Content-Type": "text/plain; charset=utf-8"}
        drop_board_data(f)                           # K10 + v2 envelope: the rebuild writes new ones or none
        path = runners.run_quick_cached(ticker=ticker)
        if path is not None and path.exists():
            return send_from_directory(path.parent, path.name)
        return _empty_view(mod)
    if mod == "module_oipd" and is_refresh:
        # Implied Probability is per-ticker too: re-fit the stored chain for the
        # ticker in the box, with zero network.
        ticker = (request.args.get("ticker") or "").strip().upper() or None
        if ticker is not None and not _valid_ticker(ticker):
            return "bad ticker", 400, {"Content-Type": "text/plain; charset=utf-8"}
        drop_board_data(f)                           # K10 + v2 envelope: the rebuild writes new ones or none
        path = runners.run_oipd_cached(ticker=ticker)
        if path is not None and path.exists():
            return send_from_directory(path.parent, path.name)
        return _empty_view(mod)
    if mod == "module_comovement" and is_refresh:
        # Changing Universe / Remove market / Horizon / Window reloads the iframe with
        # ?refresh=1&window=..&horizon=..&benchmark=..&view=..; re-cluster the stored residuals at
        # those settings with zero network. This runs BEFORE the generic refresh
        # so the query args are not dropped.
        horizon = request.args.get("horizon", type=int)
        benchmark = (request.args.get("benchmark") or "").strip().lower() or None
        window = request.args.get("window", type=int)
        if request.args.get("window") not in (None, "") and window not in _comovement_windows():
            return "bad window", 400, {"Content-Type": "text/plain; charset=utf-8"}
        comov_view = _comovement_view(request.args.get("view"))
        payload_path(f).unlink(missing_ok=True)      # K10 only: a job writes v2's files, never this page's setting
        path = runners.run_comovement(None, no_fetch=True, horizon=horizon,
                                      benchmark=benchmark, window=window, view=comov_view, keep_v2=True)
        if path is not None and path.exists():
            return send_from_directory(path.parent, path.name)
        return _empty_view(mod)
    if _universe_loading(mod):
        return _universe_loading_view(mod)
    if is_refresh and mod == "module_sec_13f":
        # A 13F draw under way counts as the refresh: its page is not dropped and no second draw starts. The page is
        # dropped under the draw's own lock, or a draw that ends in between would lose the page it wrote (#2787).
        if _SEC13F_RERENDER.acquire(blocking=False):
            try:
                # The payload file (K10) goes too. The draw below writes v2's files anew, and until it is done (over a
                # minute) v2 keeps the ones it has.
                f.unlink(missing_ok=True)
                payload_path(f).unlink(missing_ok=True)
            finally:
                _SEC13F_RERENDER.release()
    elif is_refresh and mod in _STORE_REFRESHABLE:
        # Drop the cache, then fall through to the same self-heal path the board
        # already uses when its artifact is missing (recompute from raw.duckdb).
        # The payload file (K10) goes with it, and so does the v2 envelope on a board whose rebuild writes it: the
        # rebuild writes new ones or none.
        f.unlink(missing_ok=True)
        if mod == "module_relatedness":
            # K10 only: a job writes v2's files, as on Co-movement.
            payload_path(f).unlink(missing_ok=True)
        else:
            drop_board_data(f)
    if mod == "module_sec_13f" and f.exists() and _sec13f_stale():
        # A build or a new day the board file has not taken (#732): the older page is served now and the new one is
        # rendered beside it, because one draw takes over a minute (91 to 196 s, 24 Dec 2026).
        _sec13f_rerender_in_background()
    if not f.exists():
        if mod == "module_sec_13f":
            # Write the re-rendered board back to its artifact (it used to be
            # returned as a string only, so every later load recomputed it).
            # One draw at a time: on 23 Dec 2026 each load of the missing page started its own until 8000 ran out
            # of memory.
            if not _SEC13F_RERENDER.acquire(blocking=False):
                return _sec13f_drawing_view()
            try:
                path = f if f.exists() else runners.run_sec_13f_latest(None)     # the draw may have ended just now
            except jobs.JobMessage:
                path = runners.SEC_13F_LATEST  # the empty board was written
            finally:
                _SEC13F_RERENDER.release()
            return send_from_directory(path.parent, path.name)
        if mod == "module_sector_rotation":
            html_path = _render_rotation_dashboard()
            if html_path is not None:
                return send_from_directory(html_path.parent, html_path.name)
        if mod in _MODEL_ONLY_RENDERERS:
            # Re-run the module's model-only (no_fetch) path from raw.duckdb
            # caches. No network; the regenerated file lands in .cache/ so later
            # page loads serve it directly.
            path = _MODEL_ONLY_RENDERERS[mod]()
            if path is not None and path.exists():
                return send_from_directory(path.parent, path.name)
        return _empty_view(mod)
    return send_from_directory(f.parent, f.name)


def _render_rotation_dashboard():
    """Render the RRG map from stored snapshots (no API calls).

    Returns the written HTML path, or None when no snapshots exist yet. The
    rendered artifact lands in .cache/ so later page loads serve the file.
    """
    from revenuechaser.module_sector_rotation import store as rotation_store
    from revenuechaser.module_sector_rotation.report import (
        export_rotation_dashboard, _rows_to_snapshots)
    dates = rotation_store.list_snapshot_dates()
    if not dates:
        return None
    snap = rotation_store.load_snapshot(date.fromisoformat(dates[-1])) or {}
    rows = snap.get("etfs", [])
    if not rows:
        return None
    snaps = _rows_to_snapshots(rows)
    return export_rotation_dashboard(snaps, filename="sector_rotation_latest.html", uw=None)


# Module -> zero-network renderer (model-only run over the stores), used
# when the board's .cache artifact is missing. Each returns the written Path.
_MODEL_ONLY_RENDERERS = {
    "module_swing_potential": lambda: _import_runners().run_swing(None, no_fetch=True),
    "module_fundamentals": lambda: _import_runners().run_fundamentals(None, no_fetch=True),
    "module_asymmetric_growth": lambda: _import_runners().run_asymmetric_growth(None, no_fetch=True),
    "module_financials": lambda: _import_runners().run_quick_cached(),
    "module_comovement": lambda: _import_runners().run_comovement(None, no_fetch=True, keep_v2=True),
    "module_value_chain": lambda: _import_runners().run_value_chain(None, no_fetch=True),
    "module_relatedness": lambda: _import_runners().run_relatedness(None, no_fetch=True, keep_v2=True),
    "module_oipd": lambda: _import_runners().run_oipd_cached(),
    "module_news": lambda: _import_runners().run_news_cached(),
    "module_welcome": lambda: _import_runners().run_welcome_cached(),
    "module_settings": lambda: _import_runners().run_settings(None),
}

# Boards that can be re-derived from .store with zero network calls. "Refresh
# Tab" on any of them drops the cached html and recomputes from raw.duckdb;
# boards absent here (live-only Earnings Radar) keep a fetch-only empty state.
_STORE_REFRESHABLE = frozenset(_MODEL_ONLY_RENDERERS) | {
    "module_sec_13f",
    "module_sector_rotation",
}


def _import_runners():
    from . import runners
    return runners


# The boards that read the shared universe, and the jobs that load it when the store has none (#145 D1).
_UNIVERSE_BOARDS = ("module_asymmetric_growth", "module_swing_potential", "module_fundamentals")
_UNIVERSE_JOBS = ("module_asymmetric_growth", "swing", "module_fundamentals")


# One 13F draw at a time: page loads, in the request or beside it, and the job take the same lock.
_SEC13F_RERENDER = runners.SEC13F_DRAW


def _sec13f_drawing_view() -> Response:
    """The page of a load that finds no 13F page while one is being drawn: it says so and loads itself again. Its
    address carries no ``refresh``, or the reload after the draw would drop the new page and draw once more. 503, so
    the warm-up and a health check do not take it for the board."""
    from datetime import datetime, timezone
    page = templating.render(
        "empty_board.html.j2", title=_TAB_LABELS["module_sec_13f"], message="The board is being drawn.",
        hint="This takes several minutes after a restart. The page opens by itself when it is ready.",
        stamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return Response(page, status=503, headers={"Refresh": "20; url=/view/module_sec_13f"})


def _sec13f_rerender_in_background() -> bool:
    """Start one re-render of the 13F board in a thread of this process (the store's writer); False when one is
    already under way. The page is written whole (``write_board``), so a load during it serves the old one."""
    if not _SEC13F_RERENDER.acquire(blocking=False):
        return False

    def work():
        try:
            runners.run_sec_13f_latest(None)
        except jobs.JobMessage:
            pass                                       # the empty board was written
        except Exception:                              # noqa: BLE001 - the old page stays; the next load retries
            logger.exception("13F board re-render failed")
        finally:
            _SEC13F_RERENDER.release()
    try:
        threading.Thread(target=work, daemon=True, name="sec13f-rerender").start()
    except RuntimeError:                               # no thread left: ``work`` never runs, so it frees nothing
        _SEC13F_RERENDER.release()
        logger.exception("13F board re-render not started")
        return False
    return True


def _sec13f_stale() -> bool:
    """The 13F page was not drawn from the live ownership build or today's date (#732); False when that cannot be
    read, so a read error never costs a re-render."""
    from revenuechaser.module_sec_13f import store as sec13f_store
    try:
        return sec13f_store.is_stale()
    except Exception as exc:  # noqa: BLE001 - serve the page as it is
        logger.warning("13F board stamp unread: %s", exc)
        return False


def _universe_loading(mod: str) -> bool:
    """True while a job that loads the universe is queued or running and the store has none yet.

    A Refresh or a plain load never starts that job (AGENTS.md §2); it only reports that one is under way.
    """
    if mod not in _UNIVERSE_BOARDS or not jobs.has_active(_UNIVERSE_JOBS):
        return False
    from revenuechaser.core import universe
    return not universe.has_universe()          # the universe the boards read (Opus review M1), not the old table


#: The last LEAPS / Watch lists page per board, served again while its inputs are the same (``_memo_render``).
_RENDER_MEMO: dict[str, tuple] = {}


def _data_version() -> tuple:
    """Today's date, and every serving and board DuckDB file (with its WAL) by mtime and size: a build swap, a board
    write (a watch-list edit included) or a new day changes it; nothing else feeds those two pages."""
    from revenuechaser.core import config
    dirs = (Path(config.MARKET_DIR), Path(rawstore.STORE_DIR) / rawstore.BOARDS_DIRNAME)
    stamp = []
    for p in sorted(f for d in dirs for f in d.glob("*.duckdb*")):
        try:
            st = p.stat()
            stamp.append((str(p), st.st_mtime_ns, st.st_size))
        except FileNotFoundError:          # a swap or a checkpoint removed it between glob and stat
            stamp.append((str(p), None, None))
    return (date.today().isoformat(), *stamp)


def _memo_render(board: str, args, render):
    """``render()``'s page for ``board``, re-used while ``args`` and ``_data_version()`` are unchanged.

    Measured on homesrv 17 Nov 2026: Watch lists took ~1.9 s and LEAPS' payload 1.06 s cold on every load, so even
    an unchanged page (a 304) paid the whole build before its ETag. One entry per board keeps memory to two pages.
    """
    key = (args, _data_version())
    hit = _RENDER_MEMO.get(board)
    if hit is not None and hit[0] == key:
        return hit[1]
    page = render()
    _RENDER_MEMO[board] = (key, page)
    return page


def _memo_whole(name: str, args, render, whole):
    """:func:`_memo_render` for a render that hides a failed read: an answer ``whole`` refuses is given once and not kept,
    so the next REFRESH reads again."""
    answer = _memo_render(name, args, render)
    if not whole(answer):
        _RENDER_MEMO.pop(name, None)
    return answer


def _view_leaps() -> str:
    """The LEAPS board (#746), or its "no data yet" page while ``option_far_contract`` holds no session.

    Rendered in memory, never written to ``.cache``; the old board an older build left on disk
    (``leaps_latest.html``) is never served again (#730). The page is re-used while no data file changed
    (``_memo_render``). ``?session=`` picks a stored session; an unknown one shows the newest.
    """
    from datetime import datetime, timezone
    from revenuechaser.module_leaps import board as leaps_board
    session = request.args.get("session")

    def render():
        data = leaps_board.payload(leaps_board.parse_session(session))
        return None if data is None else leaps_board.render_html(data)

    page = _memo_render("module_leaps", session, render)
    if page is not None:
        return page
    return templating.render(
        "empty_board.html.j2", title="LEAPS",
        message=leaps_board.EMPTY_MESSAGE, hint=leaps_board.EMPTY_HINT,
        stamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))


@app.route("/api/leaps/v2")
def api_leaps_v2():
    """What v2's LEAPS screen draws (#1238): v1's own payload for ``?session=`` (an unknown one is the newest), read
    from the store on each request like v1's page, and re-used like it while no data file changed. Starts nothing."""
    from revenuechaser.module_leaps import board as leaps_board
    session = request.args.get("session")
    return jsonify(_memo_render("module_leaps_v2", session,
                                lambda: leaps_board.v2_answer(leaps_board.parse_session(session))))


#: The last used answers of ``/api/oipd/v2``, newest last: a fit takes seconds, and a person goes back and forth between names.
_OIPD_MEMO: OrderedDict[tuple, dict] = OrderedDict()
_OIPD_MEMO_SIZE = 8


@app.route("/api/oipd/v2")
def api_oipd_v2():
    """What v2's Implied Probability screen draws: the stored chain of ``?ticker=`` (v1's default without one), fitted
    as v1's page does it on ``?refresh=1``, and re-used while no data file changed, unless ``?refresh=1`` asks for
    a new fit. It writes no file, so v1's page keeps the name it showed last. Starts nothing."""
    from revenuechaser.app import option_figures
    from revenuechaser.module_oipd import config as oipd_config, v2_split
    if _from_another_site():                     # a fit takes seconds: an <img> on another page must not start one
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    ticker = (request.args.get("ticker") or "").strip().upper() or None
    if ticker is not None and not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    key = (ticker or oipd_config.DEFAULT_TICKER, _data_version())
    answer = _OIPD_MEMO.pop(key, None)
    if answer is None or request.args.get("refresh") is not None:
        answer = v2_split.answer(ticker)
        answer["options"] = option_figures.beside_a_fit(answer)
    # an unreadable option list or store is a moment's fault: ask again next time
    if answer["universe"] is not None and answer["options"]["words"] is None:
        _OIPD_MEMO[key] = answer
        while len(_OIPD_MEMO) > _OIPD_MEMO_SIZE:
            _OIPD_MEMO.popitem(last=False)
    return jsonify(answer)


@app.route("/api/oipd/odds")
def api_oipd_odds():
    """What the "Fed & CPI" view of v2's Implied Probability screen draws (#1819): the stored odds, by meeting and
    release, for the owner's login only: Kalshi's permission is for his own research and offers its data to nobody. A route
    of its own: it is about no ticker, so no fit waits for it. Starts nothing, calls no provider."""
    from revenuechaser.module_oipd import odds
    if _from_another_site() or not _is_owner():
        return jsonify(ok=False, error="This view opens with its owner's login only."), 403
    return jsonify(odds.answer())


#: The last used answers of ``/api/financials/v2``, newest last, as ``_OIPD_MEMO``.
_FINANCIALS_MEMO: OrderedDict[tuple, dict] = OrderedDict()
_FINANCIALS_MEMO_SIZE = 8


@app.route("/api/financials/v2")
def api_financials_v2():
    """What v2's Financials screens draw: the models of ``?ticker=`` computed from the stores, as v1's Fetch does, and
    re-used while no data file changed, unless ``?refresh=1`` asks for them again. It writes no file, so v1's page keeps
    the company it showed last. Starts nothing, calls no provider."""
    from revenuechaser.module_financials import v2_split
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    ticker = (request.args.get("ticker") or v2_split.DEFAULT_TICKER).strip().upper()
    if not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    key = (ticker, _data_version())
    answer = _FINANCIALS_MEMO.pop(key, None)
    if answer is None or request.args.get("refresh") is not None:
        answer = v2_split.answer(ticker)
    if answer["priced"]:           # a failed read of the prices looks like "not stored": ask again next time
        _FINANCIALS_MEMO[key] = answer
        while len(_FINANCIALS_MEMO) > _FINANCIALS_MEMO_SIZE:
            _FINANCIALS_MEMO.popitem(last=False)
    return jsonify(answer)


@app.route("/api/financials/v2/names")
def api_financials_v2_names():
    """The names of the Ticker box of v2's Financials (v1 writes them into its page), re-used while no data file changed."""
    from revenuechaser.module_financials import v2_split
    from revenuechaser.rcdata import ops
    # The board's stock filter switch lives outside the data files, so it is part of the key.
    return jsonify(_memo_render("module_financials_v2_names", ops.stock_filter_on("financials"), v2_split.names))


#: The last used days of ``/api/spxgamma/v2``, newest last, as ``_OIPD_MEMO``.
_SPXGAMMA_MEMO: OrderedDict[tuple, dict] = OrderedDict()
_SPXGAMMA_MEMO_SIZE = 8


@app.route("/api/spxgamma/v2")
def api_spxgamma_v2():
    """What v2's SPX Gamma screen draws: v1's page of ``?day=`` (its newest without one) as data, re-used while neither
    the day's snapshot nor a data file changed. ``?rebuild=1`` builds the day again in memory, as v1's Refresh does. It writes no file and moves no pointer, so v1's page stays on its day. Starts nothing."""
    from revenuechaser.module_spx_gamma import v2_split
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    asked = (request.args.get("day") or "").strip() or None
    if asked is not None and not _valid_day(asked):
        return jsonify(ok=False, error="bad day"), 400
    day = asked or v2_split.newest()
    if day is None:
        return jsonify(v2_split.answer())
    key = (day, v2_split.stamp(day), _data_version())
    rebuild = request.args.get("rebuild") == "1"
    answer = None if rebuild else _SPXGAMMA_MEMO.pop(key, None)
    try:
        answer = answer or v2_split.answer(day, rebuild=rebuild)
    except FileNotFoundError as exc:                    # the day is stored and the chain it reads is not
        return jsonify(ok=False, error=str(exc)), 404
    if answer is None:
        return jsonify(ok=False, error=f"no stored day {day}"), 404
    if rebuild:
        return jsonify(answer)
    _SPXGAMMA_MEMO[key] = answer
    while len(_SPXGAMMA_MEMO) > _SPXGAMMA_MEMO_SIZE:
        _SPXGAMMA_MEMO.popitem(last=False)
    return jsonify(answer)


#: The page of ``/api/earnings/v2`` last read, by the written file's own time and size.
_EARNINGS_MEMO: dict[tuple, dict] = {}


def _earnings_answer(refresh: bool) -> dict:
    """The page v1's last Fetch wrote, as data, re-used while that file is the same."""
    from revenuechaser.module_earnings_radar import v2_split
    path = runners.EARNINGS_LATEST
    try:
        kept = path.stat()
        key = (str(path), kept.st_mtime_ns, kept.st_size)
    except OSError:
        return v2_split.answer(path)
    answer = None if refresh else _EARNINGS_MEMO.get(key)
    if answer is None:
        answer = v2_split.answer(path)
        _EARNINGS_MEMO.clear()
        _EARNINGS_MEMO[key] = answer
    return answer


@app.route("/api/earnings/v2")
def api_earnings_v2():
    """What v2's Earnings Radar draws: the page v1's last Fetch wrote, read back as data, and re-used while that file is
    the same. ``?refresh=1`` reads it again. Starts nothing and writes nothing."""
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    return jsonify(_earnings_answer(request.args.get("refresh") == "1"))


#: The last used answers of ``/api/company/v2``, newest last, as ``_OIPD_MEMO``.
_COMPANY_MEMO: OrderedDict[tuple, dict] = OrderedDict()
_COMPANY_MEMO_SIZE = 8


@app.route("/api/company/v2")
def api_company_v2():
    """What v2's ticker page draws of ``?ticker=``: every board's stored facts of that one company, cut from the files the
    boards' last runs wrote and from the stores (``app/company.py``). Re-used while no file changed, unless
    ``?refresh=1`` asks for it again. Starts nothing, calls no provider and writes no file."""
    from . import company
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    ticker = (request.args.get("ticker") or "").strip().upper()
    if not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    refresh = request.args.get("refresh") == "1"
    key = (ticker, _data_version(), company.files(ticker))
    answer, keep = _COMPANY_MEMO.pop(key, None), True
    if answer is None or refresh:
        answer, keep = company.answer(ticker, lambda: _earnings_answer(refresh))
    if keep:                                     # a part that could not be read is a moment's fault: ask again next time
        _COMPANY_MEMO[key] = answer
        while len(_COMPANY_MEMO) > _COMPANY_MEMO_SIZE:
            _COMPANY_MEMO.popitem(last=False)
    return jsonify(answer)


#: The last answer of each list of companies with the files it was made from: one board or one evening's figures at a time.
_LISTS_MEMO: dict[str, tuple] = {}


@app.route("/api/on-boards/v2")
def api_on_boards_v2():
    """The companies at least two screener boards list in their last run, each with every board's own reason (#3544). Read from
    the files the boards' runs wrote and re-used while none of them changed. Starts nothing."""
    from . import on_boards
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    key = on_boards.files()
    kept = _LISTS_MEMO.get("on_boards")
    if kept is not None and kept[0] == key:
        return jsonify(kept[1])
    answer, whole = on_boards.answer()
    if whole:                                    # a board that could not be read is a moment's fault: ask again next time
        _LISTS_MEMO["on_boards"] = (key, answer)
    return jsonify(answer)


@app.route("/api/volatility/v2")
def api_volatility_v2():
    """Every name with a stored option volatility against its own year, and the move its stock really made (#3545). Worked out
    from the stores and re-used while they are the same. Starts nothing and asks no provider."""
    from . import volatility_list
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    key = volatility_list.files()
    kept = _LISTS_MEMO.get("volatility")
    if kept is None or kept[0] != key:
        kept = _LISTS_MEMO["volatility"] = (key, volatility_list.answer())
    return jsonify(kept[1])


@app.route("/api/earnings/v2/around")
def api_earnings_around():
    """The price path around the last eight reports of ``?ticker=`` and around its coming one, for the company panel of v2's
    Earnings Radar (C47, ``module_earnings_radar/around.py``). The coming report's day, session and expected move are the
    ones of the board's own page, so the panel and the row cannot disagree. Worked out from the stores when the panel
    opens and re-used while they are the same. Starts nothing, writes nothing and asks no provider."""
    from revenuechaser.module_earnings_radar import around
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    ticker = (request.args.get("ticker") or "").strip().upper()
    if not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    try:
        card = around.card_of(_earnings_answer(False), ticker)
        answer = _memo_whole("module_earnings_radar_around", (ticker, *(card or {}).values()), lambda: around.answer(ticker, card), around.whole)
    except Exception as exc:  # noqa: BLE001 - one part of the panel: it says so, and nothing is kept
        logger.warning("moves around earnings of %s failed: %s: %s", ticker, type(exc).__name__, exc)
        return jsonify(ok=False, error="the stored prices or reports could not be read"), 503
    return jsonify(ok=True, **answer)


@app.route("/api/earnings/v2/before-fetch")
def api_earnings_before_fetch():
    """For the Fetch window of v2 (#2873): the companies on the board, at most how many ``?dates=`` (ISO days) would bring,
    and the page that can be put back. Starts nothing, writes nothing and asks no provider."""
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    try:
        days = sorted({date.fromisoformat(d) for d in (request.args.get("dates") or "").split(",")})
    except ValueError:
        return jsonify(ok=False, error="bad date"), 400
    if len(days) > 200:
        return jsonify(ok=False, error="too many days"), 400
    return jsonify(ok=True, **runners.earnings_before_fetch(days))


@app.route("/api/spxgamma/v2/days")
def api_spxgamma_v2_days():
    """v1's calendar for v2's SPX Gamma: each weekday's gamma sign and whether the day can be opened. Starts nothing."""
    from revenuechaser.module_spx_gamma import v2_split
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    return jsonify(_memo_render("module_spx_gamma_v2_days", None, v2_split.days))


@app.route("/api/spxgamma/v2/stock")
def api_spxgamma_v2_stock():
    """What the single-stock view of v2's SPX Gamma draws (#62): the stored gamma levels of ``?ticker=``, a name of the option
    watch list, on ``?day=`` (its newest without one); without a ticker the names alone. Starts nothing, calls no provider."""
    from revenuechaser.module_spx_gamma import v2_stock
    from revenuechaser.rcdata import read
    if _from_another_site():
        return jsonify(ok=False, error="not requested from this dashboard"), 403
    ticker = (request.args.get("ticker") or "").strip().upper() or None
    day = (request.args.get("day") or "").strip() or None
    if ticker is not None and not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    if day is not None and not _valid_day(day):
        return jsonify(ok=False, error="bad day"), 400
    try:
        names = _memo_render("module_spx_gamma_v2_stock_names", None, v2_stock.names)
        answer = _memo_render("module_spx_gamma_v2_stock", (ticker, day), lambda: v2_stock.answer(ticker, day, names))
    except read.JobListUnreadable as exc:
        return jsonify(ok=False, error=f"the option watch list could not be read: {exc}"), 503
    if answer is None:
        return jsonify(ok=False, error=f"no stored levels of {ticker} on {day}"), 404
    return jsonify(ok=True, names=names, **answer)


def _view_credit_report() -> str:
    """The Credit report board (#63), rendered from ``boards/credit_report.duckdb`` on each load.

    ``?week=yyyy-mm-dd`` picks a read report; an unknown one shows the newest.
    """
    from revenuechaser.module_credit_report import board as cr_board, ingest as cr_ingest
    week = (request.args.get("week") or "").strip() or None
    return _memo_render("module_credit_report", (week, cr_ingest.inbox_stamp()), lambda: cr_board.render_html(cr_board.payload(week)))


def _is_owner() -> bool:
    """True when the Tailscale login that asks is the one ``RC_OWNER_LOGIN`` names. With the variable unset it is nobody."""
    owner = (os.getenv("RC_OWNER_LOGIN") or "").strip().lower()
    return bool(owner) and (request.headers.get("Tailscale-User-Login") or "").strip().lower() == owner


@app.route("/api/portfolio/v2")
def api_portfolio_v2():
    """What the Portfolio screen draws (#1818): the owner's positions of the newest report, for his own login only.
    ``?account=`` is the place of an account in the answer's list, never its name. A failure is a fixed sentence here
    and the error's kind in the log, because a database error quotes the row it could not read. Starts nothing."""
    if _from_another_site() or not _is_owner():
        return jsonify(ok=False, error="This board opens with its owner's login only."), 403
    from revenuechaser.core.providers import ibkr_flex
    from revenuechaser.module_portfolio import v2 as portfolio_v2
    files = {"Fundamentals": runners.FUNDAMENTALS_LATEST, "Swing Potential": runners.SWING_LATEST,
             "Asymmetric Growth": runners.ASYMMETRIC_GROWTH_LATEST}
    account = request.args.get("account", 0, type=int)
    key_set, key_ends = ibkr_flex.configured(), os.getenv("RC_IBKR_FLEX_EXPIRES")
    try:
        # A newer screener file, another hour (a report can fall due) or another key state is another answer.
        asked = (account, key_set, key_ends, time.strftime("%H"), portfolio_v2.stamps(files))
        return jsonify(_memo_render("module_portfolio_v2", asked, lambda: portfolio_v2.answer(
            files, key_set=key_set, key_ends=key_ends, account=account)))
    except Exception as exc:  # noqa: BLE001 - the boundary no private value crosses
        logger.error("the Portfolio answer failed (%s)", type(exc).__name__)
    return jsonify(ok=False, error="The stored report could not be read. Press REFRESH to try again."), 500


@app.route("/api/credit-report/v2")
def api_credit_report_v2():
    """What v2's Credit Report screen draws of one weekly report (#1238): v1's page as words for ``?week=yyyy-mm-dd`` (an
    unknown one is the newest), read from the board's store and re-used while no data file and no file of its inbox
    changed. Starts nothing."""
    from revenuechaser.module_credit_report import board as cr_board, ingest as cr_ingest, v2 as cr_v2
    week = (request.args.get("week") or "").strip() or None
    return jsonify(_memo_render("module_credit_report_v2", (week, cr_ingest.inbox_stamp()),
                                lambda: cr_v2.report_answer(cr_board.report(week))))


@app.route("/api/credit-report/v2/debts")
def api_credit_report_v2_debts():
    """The two debt sections of the same screen, which no week changes: read once and kept while no data file changed; an
    answer with an unreadable store in it is given once and not kept."""
    from revenuechaser.module_credit_report import ai_debt, own_debt, v2 as cr_v2
    return jsonify(_memo_whole("module_credit_report_v2_debts", None,
                               lambda: cr_v2.debts_answer(ai_debt.payload(), own_debt.payload()),
                               lambda answer: answer["whole"]))


@app.route("/api/backtest/v2")
def api_backtest_v2():
    """What v2's Backtest screen draws (#2325): what a rule may be, whether one can be run and every rule tried, or with
    ``?run=`` one rule's result. Read from the board's file; starts nothing."""
    from revenuechaser.module_backtest import v2 as bt_v2
    key = (request.args.get("run") or "").strip()
    if not key:
        return jsonify(bt_v2.answer())
    answer = bt_v2.one(key)
    return jsonify(answer) if answer else (jsonify(ok=False, error="no such rule was run"), 404)


def _view_watchlists() -> str:
    """The Watch lists board (#786), or its empty page while no list has been made.

    Rendered in memory like LEAPS: the lists are read from ``boards/watchlists.duckdb`` and the numbers from the
    rcdata layer; nothing is written, and the page is re-used while no data file changed (``_memo_render``).
    ``?list=`` picks a list; an unknown one opens the first.
    """
    from datetime import datetime, timezone
    from revenuechaser.module_watchlists import board as wl_board
    list_id = (request.args.get("list") or "").strip() or None

    def render():
        data = wl_board.payload(list_id)
        return None if data is None else wl_board.render_html(data)

    from revenuechaser.rcdata import read
    try:
        page = _memo_render("module_watchlists", list_id, render)
    except read.JobListUnreadable as exc:     # the read-only option set view (plan v6 step 17): never an empty set
        return templating.render(
            "empty_board.html.j2", title="Watch lists", message="The option list could not be read right now.",
            hint=f"{exc}. Reload the page to try again; the other lists open as usual.",
            stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")), 503
    if page is not None:
        return page
    return templating.render(
        "empty_board.html.j2", title="Watch lists",
        message="No watch list yet.",
        hint=("A watch list is yours, not downloaded: nothing fetches one. Import your TradingView exports with "
              "`python -m revenuechaser.module_watchlists import <folder> --apply`, or make an empty list from "
              "the Settings page, and this board shows it with its sections and Price columns. Issue #786."),
        stamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _universe_loading_view(mod: str) -> str:
    """The "Loading universe…" state, rendered in memory: a transient state is never written to ``.cache``."""
    from datetime import datetime, timezone
    from revenuechaser.core.scan_quality import no_data_message
    return templating.render(
        "empty_board.html.j2", title=_TAB_LABELS.get(mod, mod), message=no_data_message("universe_loading"),
        hint="", stamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _view_spxgamma() -> str:
    """Serve the SPX Option Position Map section HTML.

    The day the last Fetch or calendar click built, while this process runs: a stored past day
    is rebuilt from disk without moving ``latest.json`` (#179 D5, SPX-3). Otherwise, and after a
    restart, the newest day (``latest.json``). Refresh (``?refresh=1``) rebuilds the newest stored
    raw day from disk: zero network, no backfill (#177). It needs a Fetch first; without a stored
    day the board is served as it is.
    """
    if request.args.get("refresh") is not None:
        if _from_another_site():
            return "refresh refused: not requested from this dashboard", 403, {"Content-Type": "text/plain; charset=utf-8"}
        path = runners.run_spxgamma_cached()
        if path is not None and Path(path).exists():
            return send_from_directory(Path(path).parent, Path(path).name)
    shown = runners.spxgamma_view_report()
    if shown is not None and Path(shown).exists():
        return send_from_directory(Path(shown).parent, Path(shown).name)
    latest = _spxgamma_latest_payload()
    if latest and latest.get("report_html"):
        html = Path(latest["report_html"])
        if html.exists():
            return send_from_directory(html.parent, html.name)

    newest = _spxgamma_latest_report_file()
    if newest is not None:
        return send_from_directory(newest.parent, newest.name)
    return _empty_view("spxgamma")

def _spxgamma_latest_report_file() -> Path | None:
    from revenuechaser.module_spx_gamma.config import REPORT_ROOT
    if not REPORT_ROOT.exists():
        return None
    candidates = list(REPORT_ROOT.glob("*/section.html"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _spxgamma_latest_payload() -> dict | None:
    return runners.spxgamma_latest()


_TAB_LABELS = {t["key"]: t["label"] for t in TABS if t["type"] == "tab"}


# Starts alphanumeric: a punctuation-only "." / ".." / "-" is never a symbol and
# would reach file names and the UW client's /stock/{ticker}/ paths (#144).
_TICKER_RE = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,9}")
_DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _valid_day(day: str) -> bool:
    try:
        return _DAY_RE.fullmatch(day) is not None and date.fromisoformat(day) is not None
    except ValueError:                                  # 2026-02-30
        return False


def _valid_ticker(ticker: str) -> bool:
    """An upper-cased symbol such as ``BRK.B``; anything else is rejected with 400."""
    return bool(_TICKER_RE.fullmatch(ticker))


def _empty_view(mod: str) -> str:
    label = _TAB_LABELS.get(mod, mod.replace("_", " ").title())
    return templating.render("empty_view.html.j2", label=label)


# ── run routes (non-blocking: enqueue a job, return its id) ──
def _submit(module: str, params: dict):
    """Enqueue a module run, refusing up front when a credential it declared is missing or UW's won't work.

    Two gates, in this order and for different reasons:

    - **Presence** (`jobs.credential_problem`): a module declares the credentials it cannot run without
      (`register(..., requires=...)`); reading env vars costs nothing, so an unmet one is refused before the
      HTTPS pool the UW probe builds.
    - **Validity** (UW): a real authenticated probe, not "is a key set": an expired token used to sail past the
      old ``uw.active`` gate and fail minutes later inside a module with an opaque message.
    """
    missing = jobs.credential_problem(module)
    if missing:
        return jsonify({"ok": False, "error": missing}), 400
    if jobs._REQUIRES_UW.get(module, True):
        uw = _uw()
        try:
            ok, message = uw.verify()
        finally:
            getattr(uw, "close", lambda: None)()
        if not ok:
            return jsonify({"ok": False, "error": message}), 400
    job_id = jobs.submit(module, params)
    return jsonify({"ok": True, "job_id": job_id}), 202


def _earnings_job_params():
    """Parse ``dates=`` (comma-separated ISO days) or contiguous ``start``/``end``."""
    raw = (request.form.get("dates") or "").strip()
    if raw:
        try:
            days = [date.fromisoformat(p.strip()) for p in raw.split(",") if p.strip()]
        except ValueError:
            return None, (jsonify({"ok": False, "error": "bad date"}), 400)
        if not days:
            return None, (jsonify({"ok": False, "error": "bad date"}), 400)
        return {"dates": days}, None
    start = request.form.get("start") or request.form.get("date") or date.today().isoformat()
    end = request.form.get("end") or start
    try:
        s = date.fromisoformat(start)
        e = date.fromisoformat(end)
    except ValueError:
        return None, (jsonify({"ok": False, "error": "bad date"}), 400)
    return {"start": s, "end": e}, None


#: Held from a v2 Fetch's checks to its submit, so the second of two quick presses finds the first one queued.
_V2_FETCH_LOCK = threading.Lock()
#: A v2 Fetch is refused this long before the day's prices build, so it cannot still run when the build starts.
_BEFORE_PRICES_MIN = 15


def _minutes_now() -> int:
    """Minutes since midnight on this box's clock, the one the timers go by."""
    now = time.localtime()
    return now.tm_hour * 60 + now.tm_min


def _v2_fetch(modules: tuple[str, ...], submit, press: str = "Fetch"):
    """``submit()`` for a board's Fetch; ``press`` is the button's word. One pressed in v2 (``X-RC-Panel: v2``: the web
    and the phone) is a 409 while any job is queued or running, while anything else writes the stores
    (``jobs.in_the_way``, the timers' rule), or just before the prices build. ``modules`` are the board's own jobs: a press while one is active gets its id. v1's
    button and the timers queue behind a running job, as before."""
    if (request.headers.get(_PANEL_HEADER) or "").strip() != "v2":
        return submit()
    from revenuechaser.core.automations import STORE_BUILD_TIMES

    with _V2_FETCH_LOCK:
        refused = _busy(modules, f"This board's {press} is already queued or running.")
        if refused:
            return refused
        reasons = jobs.in_the_way(jobs.idle()[1])
        if reasons:
            logger.info("v2 Fetch refused: %s", "; ".join(reasons))
            return jsonify({"ok": False, "error": f"Another job or a store build is running. Press {press} again when it "
                                                  "has ended."}), 409
        at = STORE_BUILD_TIMES["prices"]
        hours, minutes = at.split(":")
        if 0 <= int(hours) * 60 + int(minutes) - _minutes_now() <= _BEFORE_PRICES_MIN:
            return jsonify({"ok": False, "error": f"The prices build starts at {at}. Press {press} again when it has "
                                                  "ended."}), 409
        return submit()


@app.route("/run/earnings", methods=["POST"])
def run_earnings():
    params, err = _earnings_job_params()
    if err:
        return err
    return _v2_fetch(("earnings",), lambda: _submit("earnings", params))


@app.route("/run/earnings/put-back", methods=["POST"])
def run_earnings_put_back():
    """The page the last Fetch replaced stands again (#2873). ``page`` is the kept page the screen offered, so a second
    press of the same button does not undo the first. It moves page files only, so a store build beside it does not matter."""
    from revenuechaser.module_earnings_radar import kept
    page = (request.form.get("page") or "").strip()
    if not kept.NAME.match(page):
        return jsonify({"ok": False, "error": "no such kept page"}), 400
    with _V2_FETCH_LOCK:
        refused = _busy(("earnings", "earnings_put_back"), "An Earnings Radar run is queued or running. Put the page back "
                                                           "when it has ended.")
        if refused:
            return refused
        if (kept.newest(runners.EARNINGS_LATEST) or {}).get("id") != page:
            return jsonify({"ok": False, "error": runners.EARNINGS_KEPT_MOVED}), 409
        return _submit("earnings_put_back", {"page": page})


@app.route("/run/earnings_record", methods=["POST"])
def run_earnings_record():
    """The Earnings Radar's daily record (avo, 27 Dec 2026). No board has a button for it. It never runs beside a job or a
    store build: a day is written once, from one state of the stores."""
    refused = _busy(("earnings_record",), "The Earnings Radar's record is already queued or running.")
    if refused:
        return refused
    idle, reasons = jobs.idle()
    if not idle:
        return jsonify({"ok": False, "error": f"The record waits for the stores: {'; '.join(reasons)}."}), 409
    return _submit("earnings_record", {})


#: Why the LEAPS Fetch answers 409 instead of starting a scan (#730).
LEAPS_OFF = ("LEAPS has no Fetch: the old scan is switched off (#730), and the board is filled by the builder's "
             "ibkr/far_contracts dataset (#746), which runs on its own schedule.")


@app.route("/run/module_leaps", methods=["POST"])
def run_leaps():
    """Refused, and refused before any provider call: the scan is switched off (#730).

    409, not 404: the route exists and the answer is a reason, so an old bookmark or a script gets the
    sentence rather than a blank wall. The job is not registered either, so nothing else can start it.
    """
    return jsonify({"ok": False, "error": LEAPS_OFF}), 409


@app.route("/run/credit_report", methods=["POST"])
def run_credit_report():
    """The Credit report board's Fetch (#63). One pass at a time."""
    refused = _busy(("credit_report",), "A Credit report pass is already queued or running.")
    if refused:
        return refused
    return _submit("credit_report", {})


@app.route("/run/portfolio", methods=["POST"])
def run_portfolio():
    """The Portfolio board's report (#1818), one pass at a time. ``scheduled=1``: only when a report is due."""
    refused = _busy(("portfolio",), "A Portfolio report is already queued or running.")
    if refused:
        return refused
    from revenuechaser.core.providers import ibkr_flex
    if not ibkr_flex.configured():
        return jsonify({"ok": False, "error": ibkr_flex.NOT_SET[1]}), 400
    return _submit("portfolio", {"scheduled": request.form.get("scheduled") == "1", "asked_at": time.time()})


_BACKTEST_LOCK = threading.Lock()


@app.route("/run/backtest", methods=["POST"])
def run_backtest():
    """RUN on the Backtest board (#2325): ``rule``, as JSON in the form, checked against the catalogue. A rule already run on
    this price file by this engine is refused: its result stands on the board and would be the same."""
    from revenuechaser.core import job_lock
    from revenuechaser.module_backtest import engine as bt_engine, rules as bt_rules, run as bt_run, store as bt_store
    try:
        rule = bt_rules.parse(json.loads(request.form.get("rule") or "null"))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    state = bt_run.state()
    if not state["ready"]:
        return jsonify({"ok": False, "error": state["why"]}), 409
    with _BACKTEST_LOCK:                                 # two presses at once: the second sees the first one's job
        was = bt_store.one(rule.key)
        if was and (was["panel"], was["engine"]) == (state["panel"]["panel"], bt_engine.VERSION):
            return jsonify({"ok": False, "error": "This rule was run already. Its result is in the list."}), 409
        if any(name == "rcdata_build" for name, _ in job_lock.holders()):
            return jsonify({"ok": False, "error": "A store build is running. Press RUN again when it has ended."}), 409
        refused = _busy(("backtest",), "Another rule is queued or running.")
        if refused:
            return refused
        return _submit("backtest", {"rule": rule.as_dict()})


@app.route("/run/module_news", methods=["POST"])
def run_module_news():
    return _submit("module_news", {})


@app.route("/run/news_headlines", methods=["POST"])
def run_news_headlines():
    """The listener's 5-minute pass (#673). One at a time: a pass still queued or running answers 409."""
    refused = _busy(("news_headlines", "module_news"), "A News headlines pass is already queued or running.")
    if refused:
        return refused
    return _submit("news_headlines", {})


@app.route("/run/news_ticker", methods=["POST"])
def run_news_ticker():
    """Ask IBKR for one name's headlines: JSON ``{ticker}``. One ask at a time; a second click follows the first."""
    ticker = str((request.get_json(silent=True) or {}).get("ticker") or "").strip().upper()
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "ticker must be a symbol such as NVDA"}), 400
    refused = _busy(("news_ticker",), "A News ticker ask is already running.")
    if refused:
        return refused
    return _submit("news_ticker", {"ticker": ticker})


def _evren_busy() -> bool:
    """``evren_busy=1``: the News timer says EVREN's turn is taken, so the job starts on its backup writer. With none that may
    be asked now the job asks nobody and says why (``core.llm_backup``): EVREN's turn is another run's."""
    said = request.get_json(silent=True) or request.form
    return str(said.get("evren_busy") or "").strip() == "1"


@app.route("/run/news_reading", methods=["POST"])
def run_news_reading():
    """Queue the hourly reading pass (#1234). ``paid=1`` is the one way a paid writer is ever asked, and it is
    avo's own word on the request, never a default: without it a Settings pair naming a paid writer stores
    nothing and says so."""
    refused = _busy(("news_reading",), "A News reading pass is already queued or running.")
    if refused:
        return refused
    said = request.get_json(silent=True) or request.form
    paid = str(said.get("paid") or "").strip().lower() in ("1", "true", "yes")
    return _submit("news_reading", {"allow_paid": paid, "evren_busy": _evren_busy()})


@app.route("/run/news_sentiment", methods=["POST"])
def run_news_sentiment():
    """Queue the sentiment pass (plan v5): the stored headlines without a score get one. One at a time."""
    refused = _busy(("news_sentiment",), "A News sentiment pass is already queued or running.")
    if refused:
        return refused
    return _submit("news_sentiment", {"evren_busy": _evren_busy()})


@app.route("/api/news/reading")
def api_news_reading():
    """The stored readings of the last ``hours`` hours (#1234), newest hour first: one object a window, its
    fixed-schema fields inside it, each with the sentence it came from. Read-only, no ``X-RC-Panel`` header."""
    from revenuechaser.module_news import reading as news_reading
    try:
        hours = int(request.args.get("hours") or 24)
    except ValueError:
        return jsonify({"ok": False, "error": "hours must be a whole number"}), 400
    if hours < 1:
        return jsonify({"ok": False, "error": "hours must be 1 or more"}), 400
    rows = news_reading.api_rows(min(hours, 31 * 24))
    return jsonify({"ok": True, "hours": min(hours, 31 * 24), "fields": list(news_reading.FIELDS),
                    "windows": rows})


@app.route("/run/news_x_follow", methods=["POST"])
def run_news_x_follow():
    """RC's X reader (plan step 5); the job itself decides whether a pass is due. One at a time."""
    refused = _busy(("news_x_follow",), "The News X reader is already queued or running.")
    if refused:
        return refused
    return _submit("news_x_follow", {})


@app.route("/api/news/ticker/<ticker>")
def api_news_ticker(ticker):
    """One name's stored headlines of the last week and the last ask's answer (store read, no IBKR call)."""
    from revenuechaser.module_news import headlines
    ticker = ticker.strip().upper()
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "ticker must be a symbol such as NVDA"}), 400
    return jsonify({"ok": True, **headlines.ticker_rows(ticker)})


@app.route("/api/news/call/<ticker>")
def api_news_call(ticker):
    """One name's newest earnings call read, as the card under "News for one stock" (#1915; store read, no model)."""
    from revenuechaser.module_news import call_card
    ticker = ticker.strip().upper()
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "ticker must be a symbol such as NVDA"}), 400
    c = call_card.card(ticker)
    return jsonify({"ok": True, "ticker": ticker, "state": c["state"], "card": call_card.blocks(c)})


@app.route("/api/news/v2")
def api_news_v2():
    """What v2's News screen opens with: the calendar's week, the highlight and the three lanes, as v1's page draws
    them. A store read; the screen then follows ``/api/news/headlines?since=`` like v1's page. Starts nothing."""
    from revenuechaser.module_news import v2_split
    return jsonify(v2_split.answer())


@app.route("/api/news/v2/picker")
def api_news_v2_picker():
    """The names of v2's "News for one stock" box (v1 writes them into its page), re-used while no data file changed."""
    from revenuechaser.module_news import v2_split
    from revenuechaser.rcdata import ops
    # The board's stock filter switch lives outside the data files, so it is part of the key.
    return jsonify(_memo_render("module_news_v2_picker", ops.stock_filter_on("news"), v2_split.picker))


def _epoch(text) -> float:
    """``text`` as epoch seconds. ``nan`` and ``inf`` are refused: every range check is false for them (#3150)."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"not a finite number: {text}")
    return value


@app.route("/api/news/headlines")
def api_news_headlines():
    """The News page's 2 s poll and the Welcome page's (#673): headlines newer than ``since`` (epoch seconds).

    With ``from`` and ``to`` (epoch seconds) it answers a window instead of the poll, newest first, optionally of
    one ``ticker`` and at most ``limit`` rows (#809): the headlines around an event, which is what makes the MCP
    server's third tool possible. ``cut`` says that the limit left rows out; ``around`` (epoch seconds) then keeps the
    rows nearest to that second, before and after it (#3062). Read-only either way: it reads ``boards/news.duckdb`` and fetches nothing.
    """
    from revenuechaser.module_news import report as news_report
    args = request.args
    if args.get("from") or args.get("to"):
        try:
            start = _epoch(args.get("from") or 0)
            end = _epoch(args.get("to") or time.time())
            limit = int(args.get("limit") or news_report.API_LIMIT)
            around = _epoch(args["around"]) if args.get("around") else None
        except ValueError:
            return jsonify({"ok": False, "error": "from, to, limit and around must be numbers"}), 400
        if end < start:
            return jsonify({"ok": False, "error": "to must not be before from"}), 400
        if end - start > news_report.API_MAX_DAYS * 86400:
            return jsonify({"ok": False, "error": f"the window may span at most "
                                                  f"{news_report.API_MAX_DAYS} days"}), 400
        ticker = (args.get("ticker") or "").strip().upper() or None
        if ticker and not _valid_ticker(ticker):
            return jsonify({"ok": False, "error": "ticker must be a symbol such as NVDA"}), 400
        rows, cut = news_report.headline_rows(start, end, ticker, limit, around)
        return jsonify({"ok": True, "rows": rows, "cut": cut})
    try:
        since = _epoch(args.get("since") or 0)
    except ValueError:
        return jsonify({"ok": False, "error": "since must be epoch seconds"}), 400
    return jsonify({"ok": True, "rows": news_report.api_rows(since)})


@app.route("/api/news/events")
def api_news_events():
    """The calendar rows still to come (#809): ``days`` ahead from today Amsterdam, oldest first, and ``types``
    (comma separated, e.g. ``fda``) to ask for one lane. Read-only, no ``X-RC-Panel`` header: it writes nothing."""
    from revenuechaser.module_news import report as news_report
    try:
        days = int(request.args.get("days") or news_report.WEEK_DAYS)
    except ValueError:
        return jsonify({"ok": False, "error": "days must be a whole number"}), 400
    if days < 1:
        return jsonify({"ok": False, "error": "days must be 1 or more"}), 400
    types = tuple(t for t in (request.args.get("types") or "").split(",") if t.strip()) or None
    return jsonify({"ok": True, "days": min(days, news_report.API_MAX_DAYS),
                    "rows": news_report.event_rows(days=days, types=types)})


@app.route("/api/welcome/v2")
def api_welcome_v2():
    """The header and the five cards of v1's Welcome page as data (``module_welcome/v2_split.py``), read live from the
    stores as v1's Refresh reads them. Starts nothing and writes nothing."""
    from revenuechaser.module_welcome import v2_split
    return jsonify(v2_split.answer(_import_runners()._load_watchlist()))


@app.route("/run/module_welcome", methods=["POST"])
def run_module_welcome():
    return _submit("module_welcome", {})


@app.route("/run/module_sec_13f", methods=["POST"])
def run_module_sec_13f():
    refused = _busy(("module_sec_13f",), "A 13F job is already queued or running.")
    if refused:
        return refused
    return _submit("module_sec_13f", {})


@app.route("/run/rotation", methods=["POST"])
def run_rotation():
    params = {"benchmark": "SPY"}
    for key in ("start", "end"):
        raw = (request.form.get(key) or "").strip()
        if not raw:
            continue
        try:
            date.fromisoformat(raw)  # validate before the UW key probe
        except ValueError:
            return jsonify({"ok": False, "error": "bad date"}), 400
        params[key] = raw
    resp = _submit("rotation", params)
    if resp[1] == 202:
        # Money flow (21-day net dollar flow of sector/theme ETFs) is refreshed
        # right after every Rotation Fetch so its panel is never stale (backend D3).
        jobs.submit("moneyflow", {})
    return resp


@app.route("/run/storage-picture", methods=["POST"])
def run_storage_picture():
    """Walk the HDD raw and Parquet trees and store what is there (#434), for the Settings board's journey table.

    The board's **Take the disk picture** control, and the only way the picture is ever taken: the walk left the
    page render because it held the single-threaded dashboard for 26-38 s (and, before #433, past rc-warmup's
    600 s ceiling), so nothing refreshes it as a side effect of looking at the board any more.
    """
    refused = _busy(("storage_picture",), "The disk picture is already queued or running.")
    if refused:
        return refused
    return _submit("storage_picture", {})


@app.route("/run/moneyflow", methods=["POST"])
def run_moneyflow():
    return _submit("moneyflow", {})


@app.route("/run/spxgamma", methods=["POST"])
def run_spxgamma():
    asof = request.form.get("date") or request.form.get("asof") or today_ny().isoformat()
    try:
        date.fromisoformat(asof)
    except ValueError:
        return jsonify({"ok": False, "error": "bad date"}), 400
    from revenuechaser.module_spx_gamma.run import serves_from_disk

    params = {"asof_date": asof}
    # A stored past day is served from disk and never refetched (#179 D5); only an explicit
    # force field refetches it. Its job needs no UW client, so no auth probe is sent either.
    module = "spxgamma"
    if (request.form.get("force") or "").strip().lower() in ("1", "true"):
        params["force"] = True
    elif serves_from_disk(asof):
        module = "spxgamma_stored"
    return _v2_fetch(_SPX_JOBS, lambda: _submit_spx(module, params))


def _submit_spx(module: str, params: dict):
    # Never beside the history pull (#194 review): it stages and promotes the same raw day folders. Only the
    # pull blocks; a second board Fetch still queues behind the first, as before. The check and the submit are
    # one step under _SPX_SUBMIT_LOCK, or a pull posted during this Fetch's key probe would be let in as well.
    with _SPX_SUBMIT_LOCK:
        refused = _busy(("spxgamma_history",), "The SPX Gamma history pull is running; Fetch again when it finishes.")
        if refused:
            return refused
        # The builder is asked by the job itself (runners.spx_builder_request): only for an accepted Fetch, and
        # outside this lock (PR 3 review).
        return _submit(module, params)


# The SPX jobs that write raw/<date>/: one at a time from the queue.
_SPX_JOBS = ("spxgamma", "spxgamma_stored", "spxgamma_history")
# Held from an SPX route's busy check to its submit (which includes the UW key probe): the two SPX routes'
# check-then-submit never interleave, so a Fetch and a pull posted together cannot both be queued.
_SPX_SUBMIT_LOCK = threading.Lock()
_SPX_HISTORY_MAX_SLEEP_S = 60.0


@app.route("/run/spxgamma_history", methods=["POST"])
def run_spxgamma_history():
    """Queue the SPX Gamma history pull (D1): ``start`` and ``end`` (ISO, past days), optional ``max_calls`` and
    ``sleep`` (seconds between calls). Fields come from the form or the query string, so a shell can run
    ``curl -X POST -H "X-RC-Panel: cli" "http://127.0.0.1:8000/run/spxgamma_history?start=...&end=..."``.

    400 on a bad field; 409 inside the US session (the pull runs outside it) or while an SPX job is queued or
    running. The module's own guards repeat the range and session checks when the job starts.
    """
    from revenuechaser.module_spx_gamma.history_pull import check_range, session_open

    start = (request.values.get("start") or "").strip()
    end = (request.values.get("end") or "").strip()
    try:
        lo, hi = check_range(start, end)
    except ValueError as exc:
        return jsonify({"ok": False, "error": f"bad range: {exc}"}), 400
    params: dict = {"start": lo.isoformat(), "end": hi.isoformat()}
    raw = (request.values.get("max_calls") or "").strip()
    if raw:
        try:
            params["max_calls"] = int(raw)
        except ValueError:
            return jsonify({"ok": False, "error": "bad max_calls"}), 400
        from revenuechaser.rcdata import ops
        cap = caps.cap_for("uw")                                   # None: UW has no day cap (avo 2026-11-10)
        if params["max_calls"] <= 0:
            return jsonify({"ok": False, "error": "max_calls must be positive"}), 400
        if cap is not None:
            room = cap - ops.calls_today("uw")                     # the builder's and earlier pulls' calls today
            if params["max_calls"] > room:
                return jsonify({"ok": False, "error": f"max_calls must be 1-{max(room, 0)} (what is left of UW's "
                                                      f"day cap of {cap:,})"}), 400
    raw = (request.values.get("sleep") or "").strip()
    if raw:
        try:
            params["sleep_s"] = float(raw)
        except ValueError:
            return jsonify({"ok": False, "error": "bad sleep"}), 400
        if not 0 <= params["sleep_s"] <= _SPX_HISTORY_MAX_SLEEP_S:
            return jsonify({"ok": False, "error": f"sleep must be 0-{_SPX_HISTORY_MAX_SLEEP_S:g} seconds"}), 400
    try:
        in_session = session_open()
    except ValueError:
        in_session = True                 # the clock cannot tell: do not start
    if in_session:
        return jsonify({"ok": False, "error": "the US session is open; the history pull runs outside session "
                                              "hours (09:30-16:30 New York, to 13:30 on a half day)"}), 409
    with _SPX_SUBMIT_LOCK:                # the check and the submit are one step (see run_spxgamma)
        refused = _busy(_SPX_JOBS, "An SPX Gamma job is already queued or running.")
        if refused:
            return refused
        return _submit("spxgamma_history", params)


@app.route("/run/quick", methods=["POST"])
def run_quick():
    ticker = (request.form.get("ticker") or "").strip().upper()
    if not ticker:
        return jsonify({"ok": False, "error": "ticker required"}), 400
    if not _valid_ticker(ticker):
        # M8: the ticker becomes a file name, a store key and page text.
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    job_id = jobs.submit("quick", {"ticker": ticker})
    return jsonify({"ok": True, "job_id": job_id}), 202


@app.route("/run/module_oipd", methods=["POST"])
def run_module_oipd():
    """Rebuild the Implied Probability board for the ticker selected in the iframe, from the stored nightly build
    (no provider call).

    The board owns its ticker picker (an in-board combobox); the parent reads the
    iframe's ``window.OIPD_TICKER`` and passes it here, not a header text box.
    """
    ticker = (request.form.get("ticker") or "").strip().upper()
    if ticker and not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    return _submit("module_oipd", {"ticker": ticker or None})


def _universe_params() -> dict:
    """Form flags for the universe boards.

    - ``refresh_universe`` — 'Refresh Universe': re-fetch the shared ticker universe.
    - ``no_fetch`` — 'Refresh Tab': model-only, run purely from cached data (no network).
    """
    p: dict = {}
    if request.form.get("refresh_universe"):
        p["refresh_universe"] = True
    if request.form.get("no_fetch"):
        p["no_fetch"] = True
    return p


def _unnamed_press(refresh: str, *flags: str):
    """A 400 when the body names neither press, ``None`` when it does: ``mode=fetch``, or one of ``flags``.

    Six addresses read an empty press as a Fetch, so a caller that forgot its Refresh flag started provider calls
    (#2770; avo, 23 Dec 2026: refuse it). ``refresh`` words that board's Refresh for the answer.
    """
    if request.form.get("mode") == "fetch" or any(request.form.get(f) for f in flags):
        return None
    return jsonify({"ok": False, "error": "nothing was started: say which press this is, mode=fetch in the body for a "
                                          f"Fetch or {refresh} for a Refresh"}), 400


def _universe_press(module: str):
    return (_unnamed_press("no_fetch=1", "no_fetch", "refresh_universe")
            or _submit(module, _universe_params()))


@app.route("/run/module_asymmetric_growth", methods=["POST"])
def run_module_asymmetric_growth():
    return _universe_press("module_asymmetric_growth")


@app.route("/run/swing", methods=["POST"])
def run_swing():
    return _universe_press("swing")


@app.route("/run/module_lifecycle", methods=["POST"])
def run_module_lifecycle():
    """One scan reads every stored price, so a press in v2 stands back for a store build, as SPX Gamma's Fetch does."""
    modules = ("module_lifecycle",)
    return (_busy(modules, "A Lifecycle scan is already queued or running.")
            or _v2_fetch(modules, lambda: _submit("module_lifecycle", {}), press="Refresh"))


@app.route("/run/module_chart_setups", methods=["POST"])
def run_module_chart_setups():
    """As Lifecycle's: one scan reads every stored price."""
    modules = ("module_chart_setups",)
    return (_busy(modules, "A Chart Setups scan is already queued or running.")
            or _v2_fetch(modules, lambda: _submit("module_chart_setups", {}), press="Refresh"))


@app.route("/run/module_fundamentals", methods=["POST"])
def run_module_fundamentals():
    return _universe_press("module_fundamentals")


@app.route("/run/module_comovement", methods=["POST"])
def run_module_comovement():
    return _unnamed_press("the address /run/module_comovement/refresh") or _submit("module_comovement", {})


# One writer family: the board's Fetch and Refresh, the settings recompute and a control press.
_COMOVEMENT_JOBS = ("module_comovement", "comovement_recompute", "comovement_variant")


@app.route("/run/module_comovement/refresh", methods=["POST"])
def run_module_comovement_refresh():
    """v2's Co-movement REFRESH: the stored prices clustered again at the default setting, never a Fetch. The body is
    ignored on purpose, as on Value Chain's."""
    busy = _busy(_COMOVEMENT_JOBS, "a Co-movement run is already queued or running")
    if busy:
        return busy
    return _submit("module_comovement", {"no_fetch": True})


@app.route("/run/module_comovement/variant/<view>/<benchmark>/<int:horizon>/<int:window>", methods=["POST"])
def run_module_comovement_variant(view: str, benchmark: str, horizon: int, window: int):
    """v2's press on a Co-movement control: that setting as a part of the board (``runners.run_comovement_variant``)."""
    from revenuechaser.module_comovement import v2_split
    problem = v2_split.setting_problem(view, benchmark, horizon, window)
    if problem:
        return jsonify({"ok": False, "error": problem}), 400
    busy = _busy(_COMOVEMENT_JOBS, "a Co-movement run is already queued or running")
    if busy:
        return busy
    return _submit("comovement_variant", {"view": view, "benchmark": benchmark, "horizon": horizon, "window": window})


def _busy(modules: tuple[str, ...], label: str):
    """A 409 while a job of one of ``modules`` is already queued or running; ``None`` when the way is clear.

    Repeated clicks on a long-lane Fetch must not queue repeated multi-minute ingests; ``modules`` names one writer
    family, so the three 13F jobs count as one (#26, PL6-a). The job's own ``job_lock`` covers a run beside the
    dashboard (a CLI or a scheduled task); this covers the queue in front of it. The body names that job (``job_id``),
    so a board can follow the run already going instead of starting another (#244).
    """
    active = jobs.active_id(modules)
    if active:
        return jsonify({"ok": False, "error": label, "job_id": active}), 409
    return None


@app.route("/run/module_value_chain", methods=["POST"])
def run_module_value_chain():
    return _unnamed_press("the address /run/module_value_chain/refresh") or _submit("module_value_chain", {})


@app.route("/run/module_value_chain/refresh", methods=["POST"])
def run_module_value_chain_refresh():
    """v2's Value Chain REFRESH (avo 13 Dec 2026, "5A"): the model-only re-render from the stored links, never a Fetch.
    The body is ignored on purpose: this route cannot start the SEC read that ``/run/module_value_chain`` does."""
    busy = _busy(("module_value_chain",), "a Value Chain run is already queued or running")
    if busy:
        return busy
    return _submit("module_value_chain", {"no_fetch": True})


@app.route("/run/module_relatedness", methods=["POST"])
def run_module_relatedness():
    """The Relatedness board's whole-board Fetch, for the weekly task alone (#1255).

    The board has no Fetch button and must not get one (decision D2): this pass writes with the board's writer,
    which the Settings page may set to the paid DeepSeek, and it runs for many minutes over the whole universe. So
    the route takes **only** the scheduled caller's ``X-RC-Panel: cli``, as ``/api/automations/<name>/<action>``
    takes only its own value; a page sends ``dashboard`` and is refused. What it buys is the single writer: until
    #1255 the weekly task opened ``boards/relatedness.duckdb`` in a process of its own and a peer holding it ended
    the run on ``StoreLockedError``.

    ``usd_cap`` is optional and counts only when that writer is DeepSeek: the task sends avo's 10 USD
    (2 Nov 2026); without it the module's own default stands. Repeated starts are refused with the running job's
    id rather than queued (PL6-a).
    """
    # _local_only wants any panel header on every write; this route wants the scheduled caller's own value.
    if request.headers.get(_PANEL_HEADER) != "cli":
        return jsonify({"ok": False, "error": "this run is the scheduled task's; the board has no Fetch"}), 403
    refused = (_unnamed_press("the address /run/module_relatedness/refresh")
               or _busy(("module_relatedness",), "A Relatedness job is already queued or running."))
    if refused:
        return refused
    params = {}
    raw = (request.form.get("usd_cap") or "").strip()
    if raw:
        try:
            cap = float(raw)
        except ValueError:
            return jsonify({"ok": False, "error": "usd_cap must be a number"}), 400
        if cap < 0:
            return jsonify({"ok": False, "error": "usd_cap must not be negative"}), 400
        params["usd_cap"] = cap
    return _submit("module_relatedness", params)


@app.route("/run/module_relatedness/refresh", methods=["POST"])
def run_module_relatedness_refresh():
    """v2's Relatedness REFRESH: the board drawn again from the stored profiles and scores, never the weekly Fetch
    above. The body is ignored on purpose, so no ``usd_cap`` and no ``no_fetch=0`` gets through."""
    refused = _busy(("module_relatedness",), "A Relatedness job is already queued or running.")
    if refused:
        return refused
    return _submit("module_relatedness", {"no_fetch": True})


def _comovement_windows() -> tuple[int, ...]:
    from revenuechaser.module_comovement import config as comov_config
    return tuple(comov_config.WINDOW_OPTIONS)


def _comovement_view(raw) -> str:
    """A requested Co-movement view inside ``config.VIEWS``; missing or unknown falls back to the default."""
    from revenuechaser.module_comovement import config as comov_config
    view = str(raw or "").strip().lower()
    return view if view in comov_config.VIEWS else comov_config.DEFAULT_VIEW


@app.route("/api/automations")
def api_automations():
    """Live scheduler state of the registry's tasks (#130).

    The Settings board is a cached artifact, so the panel polls this instead of
    baking scheduler state into the page.
    """
    from revenuechaser.core import automations

    try:
        # ``active_job`` is what gives a row its Stop (#165): the dashboard job this task queues, if one is queued
        # or running. The Stop itself is the cancel route that already exists, so no action is added here.
        return jsonify({"ok": True, **automations.live_state(active_job=jobs.active_job)})
    except automations.AutomationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), exc.http_status


@app.route("/api/automations/<name>/<action>", methods=["POST"])
def api_automations_action(name: str, action: str):
    """Install / enable / disable / remove / run one registry task. No arguments (#130).

    Only an exact registry name is accepted and the body, query string and form
    must be empty, so nothing a page could send selects another task or command.
    """
    from revenuechaser.core import automations

    # _local_only wants any panel header on every write; this route wants its own value.
    if request.headers.get(_PANEL_HEADER) != "automations":
        return jsonify({"ok": False, "error": "panel header required"}), 403
    if (request.args or request.form or request.files or request.content_length
            or request.get_data()):
        return jsonify({"ok": False, "error": "this route takes no arguments"}), 400
    try:
        return jsonify({"ok": True, "row": automations.apply(name, action)})
    except automations.AutomationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), exc.http_status


def _setting_by() -> str:
    """Who saved: the Tailscale login the door forwards, else the panel header (``_requested_by``)."""
    login = (request.headers.get("Tailscale-User-Login") or "").strip()[:_REQUESTED_BY_MAX]
    return login or _requested_by()


@app.route("/api/settings/board/module_fundamentals")
def api_settings_board_fundamentals():
    """Fundamentals' editable settings (``board_settings.describe``) and its saved change sets, newest first
    (live-funnel plan PR 3). Read-only."""
    from revenuechaser.core import board_settings
    board = "module_fundamentals"
    return jsonify({"ok": True, "board": board, "settings": board_settings.describe(board),
                    "history": board_settings.history(board)})


@app.route("/api/settings/board/module_fundamentals/save", methods=["POST"])
def api_settings_board_fundamentals_save():
    """Save ``{"changes": {KEY: number}}`` as one change set; 400 with every broken rule, and nothing written. It
    takes effect at the next scan (decision G1)."""
    from revenuechaser.core import board_settings
    body = request.get_json(silent=True) or {}
    changes = body.get("changes") if isinstance(body, dict) else None
    if not isinstance(changes, dict) or not changes:
        return jsonify({"ok": False, "errors": ["body must be {\"changes\": {KEY: number}}"]}), 400
    try:
        cid = board_settings.save("module_fundamentals", changes, by=_setting_by())
    except board_settings.SettingsError as exc:
        return jsonify({"ok": False, "errors": exc.messages}), 400
    return jsonify({"ok": True, "change_id": cid, "settings": board_settings.describe("module_fundamentals")})


@app.route("/api/settings/board/module_fundamentals/reset", methods=["POST"])
def api_settings_board_fundamentals_reset():
    """Every saved Fundamentals setting back to its default, as one change set (nothing is deleted)."""
    from revenuechaser.core import board_settings
    cid = board_settings.reset("module_fundamentals", by=_setting_by())
    return jsonify({"ok": True, "change_id": cid, "settings": board_settings.describe("module_fundamentals")})


@app.route("/api/settings/views/<screen>")
def api_settings_views(screen: str):
    """A v2 screen's saved views by name (RC-public #2187, avo 13 Dec 2026 "4B"); 404 for a screen that keeps none."""
    from revenuechaser.core import view_store
    if screen not in view_store.SCREENS:
        return jsonify({"ok": False, "error": "unknown screen"}), 404
    return jsonify({"ok": True, "screen": screen, "views": view_store.views(screen)})


@app.route("/api/settings/views/<screen>/save", methods=["POST"])
def api_settings_views_save(screen: str):
    """Save ``{"name": ..., "view": {...}}``; 400 with every broken rule, and nothing written."""
    from revenuechaser.core import view_store
    if screen not in view_store.SCREENS:
        return jsonify({"ok": False, "error": "unknown screen"}), 404
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "errors": ['body must be {"name": ..., "view": {...}}']}), 400
    try:
        cid = view_store.save(screen, body.get("name"), body.get("view"), by=_setting_by())
    except view_store.ViewError as exc:
        return jsonify({"ok": False, "errors": exc.messages}), 400
    return jsonify({"ok": True, "change_id": cid, "views": view_store.views(screen)})


@app.route("/api/settings/views/<screen>/delete", methods=["POST"])
def api_settings_views_delete(screen: str):
    """Delete ``{"name": ...}`` (avo "8A"): a NULL row, the history kept; 404 when no live view has that name."""
    from revenuechaser.core import view_store
    if screen not in view_store.SCREENS:
        return jsonify({"ok": False, "error": "unknown screen"}), 404
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("name"), str):
        return jsonify({"ok": False, "errors": ['body must be {"name": ...}']}), 400
    cid = view_store.delete(screen, body["name"], by=_setting_by())
    if cid is None:
        return jsonify({"ok": False, "error": "no saved view by that name"}), 404
    return jsonify({"ok": True, "change_id": cid, "views": view_store.views(screen)})


@app.route("/api/settings/alerts")
def api_settings_alerts():
    """avo's price and board alerts, and what fired (RC-public #1238 step 17). Read-only."""
    from revenuechaser.app import board_alerts
    from revenuechaser.core import alert_store
    return jsonify({"ok": True, **alert_store.payload(), **board_alerts.payload()})


def _alert_write(write):
    """``write(body, alert_store)`` on the JSON body: 400 with every broken rule, 404 for an unknown alert, and 409 with the
    question when the alert would fire at once; the same press with ``"sure": true`` then saves it."""
    from revenuechaser.app import board_alerts
    from revenuechaser.core import alert_store
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "errors": ["body must be a JSON object"]}), 400
    try:
        done = write(body, alert_store)
    except alert_store.AlertError as exc:
        return jsonify({"ok": False, "errors": exc.messages}), 400
    except alert_store.AlreadyThere as exc:
        return jsonify({"ok": False, "ask": str(exc)}), 409
    if not done:
        return jsonify({"ok": False, "error": "no alert by that id"}), 404
    return jsonify({"ok": True, **alert_store.payload(), **board_alerts.payload()})


@app.route("/api/settings/alerts/save", methods=["POST"])
def api_settings_alerts_save():
    """Save ``{"ticker", "op": "above"|"below", "price", "note"}`` as a new armed price alert, or ``{"board", "cond",
    "ticker" (may be empty: any name), "level", "note"}`` as a board alert."""
    from revenuechaser.app import board_alerts
    if isinstance(body := request.get_json(silent=True), dict) and "board" in body:
        return _alert_write(lambda b, _: board_alerts.save(b.get("board"), b.get("cond"), b.get("ticker", ""), b.get("level"), b.get("note", ""),
                                                           by=_setting_by(), sure=b.get("sure") is True))
    return _alert_write(lambda b, store: store.save(b.get("ticker"), b.get("op"), b.get("price"), b.get("note", ""),
                                                    by=_setting_by(), sure=b.get("sure") is True))


@app.route("/api/settings/alerts/arm", methods=["POST"])
def api_settings_alerts_arm():
    """Arm the fired alert ``{"id"}`` again."""
    return _alert_write(lambda b, store: store.arm(b.get("id"), by=_setting_by(), sure=b.get("sure") is True))


@app.route("/api/settings/alerts/delete", methods=["POST"])
def api_settings_alerts_delete():
    """Stop the alert ``{"id"}``: a NULL row, the history kept."""
    from revenuechaser.app import board_alerts
    return _alert_write(lambda b, store: store.delete(b.get("id"), by=_setting_by()) or board_alerts.delete(b.get("id"), by=_setting_by()))


@app.route("/api/settings/lookup/<ticker>")
def api_settings_lookup(ticker: str):
    """The Database tab's Ticker lookup: what the **served** files hold for one name, and since when.

    Reads only the six serving DuckDB files, read-only, through ``rcdata.serving``: no old store, no job, no
    network, no credentials. A name no served file holds and the spine does not know is a plain 404
    ``{"ok": false}``; one that is not ticker-shaped is a 400; a file that could not be read is a 200 whose
    ``errors`` name it, never a 404; a lookup that raises is a 500.
    """
    from revenuechaser.module_settings import ticker_lookup

    ticker = ticker.strip().upper()
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    try:
        found = ticker_lookup.lookup(ticker)
    except Exception as exc:  # noqa: BLE001 - a failed read must not look like an unknown ticker
        logger.exception("settings ticker lookup failed for %s", ticker)
        return jsonify({"ok": False, "error": "serving read failed", "detail": str(exc)[:200]}), 500
    if found is None:
        return jsonify({"ok": False}), 404
    return jsonify({"ok": True, **found})


@app.route("/api/settings/tickers")
def api_settings_tickers():
    """The Ticker lookup's names (the spine's), read when its box is first used rather than inlined (335 KB)."""
    from revenuechaser.module_settings import inventory

    tickers, error = inventory._universe_tickers()
    if error:
        return jsonify({"ok": False, "error": error}), 503
    return jsonify({"ok": True, "tickers": tickers})


#: ``/api/settings/flow``'s last model, when it was built, and the last rebuild's error. The model costs one page
#: render of v1 Settings (3.9 s measured on the box under load, 6 Dec 2026; 2.6-3.2 s at load 3, 7 Dec), over the
#: 2 s a request may take, so no request waits for it but the first one this cache directory ever sees: a request
#: answers the model it has at once and, when that is over a minute old, rebuilds it behind the answer. A build
#: also saves the model to ``_FLOW_FILE``, so the first request after a restart answers that one, with its own
#: ``built_at``, and rebuilds behind it. ``_FLOW_LOCK`` is held by whoever builds: never more than one build.
_FLOW_CACHE: dict = {"at": 0.0, "model": None, "built_at": None, "error": None, "thread": None, "changed": 0.0}
_FLOW_LOCK = threading.Lock()
FLOW_CACHE_S = 60.0
#: The saved model: a regenerable cache file, not store data.
_FLOW_FILE = config.OUTPUT_DIR / "settings_flow.json"


def _flow_build() -> None:
    from datetime import datetime, timezone

    from revenuechaser.module_settings import report

    began = time.monotonic()
    _FLOW_CACHE.update(model=report.flow_model(), at=time.monotonic(), began=began, error=None,
                       built_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:  # the model for the first request after a restart; a failed save costs that request its wait, no more
        tmp = _FLOW_FILE.with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"model": _FLOW_CACHE["model"], "built_at": _FLOW_CACHE["built_at"]}),
                       encoding="utf-8")
        os.replace(tmp, _FLOW_FILE)
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("settings flow could not be saved: %s", exc)


def _flow_load() -> bool:
    """Take the model the last process saved, already due a rebuild. False: none, or one that cannot be read."""
    try:
        saved = json.loads(_FLOW_FILE.read_text(encoding="utf-8"))
        model, built_at = saved["model"], saved["built_at"]
        if not (isinstance(model, dict) and "flow" in model and "board_cards" in model and isinstance(built_at, str)):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    _FLOW_CACHE.update(model=model, built_at=built_at, error=None, at=time.monotonic() - FLOW_CACHE_S - 1)
    return True


def _flow_rebuild() -> None:
    """The background rebuild; its caller took ``_FLOW_LOCK``. A failure keeps the last good model and is named."""
    try:
        _flow_build()
    except Exception as exc:  # noqa: BLE001 - the last good model stays; the next request tries again
        logger.warning("settings flow could not be rebuilt: %s", exc)
        # ``at`` moves too, so the next try waits its minute like any rebuild; ``built_at`` stays the good model's
        _FLOW_CACHE.update(error=f"{type(exc).__name__}: {exc}"[:300], at=time.monotonic(), began=time.monotonic())
    finally:
        _FLOW_LOCK.release()


def _flow_current():
    """The cached flow model, built only by the first request this cache directory sees; behind an answer older
    than a minute, one rebuild. ``None`` with a 503 when there is no model and none can be built."""
    if _FLOW_CACHE["model"] is None:
        with _FLOW_LOCK:
            if _FLOW_CACHE["model"] is None and not _flow_load():
                try:
                    _flow_build()
                except Exception as exc:  # noqa: BLE001 - an unreadable ops file is said, not a traceback
                    logger.warning("settings flow could not be built: %s", exc)
                    return None, (jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}), 503)
    old = time.monotonic() - _FLOW_CACHE["at"] > FLOW_CACHE_S or _flow_behind()
    if old and _FLOW_LOCK.acquire(blocking=False):
        _FLOW_CACHE["thread"] = threading.Thread(target=_flow_rebuild, name="settings-flow", daemon=True)
        _FLOW_CACHE["thread"].start()
    return _FLOW_CACHE["model"], None


def _flow_behind() -> bool:
    """Whether a press changed what the model shows after its build began (a stock filter, a folder recount)."""
    return _FLOW_CACHE.get("changed", 0.0) > _FLOW_CACHE.get("began", 0.0)


def _flow_changed() -> None:
    _FLOW_CACHE["changed"] = time.monotonic()


def _run_storage_picture(uw=None):
    try:
        return runners.run_storage_picture(uw)
    finally:  # it ends by raising its own closing line (JobMessage)
        _flow_changed()


def _flow_age() -> dict:
    """``rebuilding``: a newer model is being built, so a page that shows the age asks once more."""
    thread = _FLOW_CACHE["thread"]
    return {"built_at": _FLOW_CACHE["built_at"], "stale": _FLOW_CACHE["error"] is not None,
            "error": _FLOW_CACHE["error"], "rebuilding": thread is not None and thread.is_alive()}


@app.route("/api/settings/flow")
def api_settings_flow():
    """The Database tab's Data flow as JSON, for v2 Settings (#1318): sources, served files, boards, board files.

    Read-only (``report.flow_model``): no job, no provider, no store write; the model is kept in a cache file.
    ``built_at`` says how old the model is;
    ``stale`` with ``error`` says the last rebuild failed and this is the model from before it. With no model yet,
    one that cannot be built is a 503 with its reason, never an empty picture. The lower parts built beside it
    (``extras``) are served by their own routes, so a Database open does not carry them twice.
    """
    model, refused = _flow_current()
    if refused:
        return refused
    return jsonify({"ok": True, **{k: v for k, v in model.items() if k != "extras"}, **_flow_age()})


def _flow_extra(part: str):
    """One lower-Database part from the flow cache (#2190): its own error is a 503 with that line; a cache saved
    before the parts existed answers 503 until its rebuild, a minute at most."""
    model, refused = _flow_current()
    if refused:
        return refused
    got = (model.get("extras") or {}).get(part)
    if got is None:
        return jsonify({"ok": False, "error": "not built yet: the next rebuild of the Settings model adds it"}), 503
    if got.get("error"):
        return jsonify({"ok": False, "error": got["error"]}), 503
    return jsonify({"ok": True, **got, **_flow_age()})


@app.route("/api/settings/needs")
def api_settings_needs():
    """The need catalog and the routes as JSON, for v2 Settings' Database (#2190). Read-only, from the flow cache;
    the request log is not here (Grafana's Logs RC group has it)."""
    return _flow_extra("needs")


@app.route("/api/settings/fetch-extras")
def api_settings_fetch_extras():
    """What v2 Settings draws under the Fetch/Health frame (#2190): the universe, the Fill and Backfill of the datasets
    that have one, their calendars, the Fill switch. Read-only, from the flow cache; the presses it offers go through
    the build routes that already exist."""
    return _flow_extra("fetch")


@app.route("/api/settings/board-inputs")
def api_settings_board_inputs():
    """The Board inputs cards as JSON, for v2 Settings' Database (#2190): what each board reads and its inputs at
    their effective values. Read-only, from the flow cache; nothing here saves a value."""
    return _flow_extra("boards")


@app.route("/api/settings/files")
def api_settings_files():
    """v1's Serving builds, served files (journey, tables, readers, example columns) and board files as JSON, for v2
    Settings' Database. Read-only, from the flow cache; the example rows are ``/api/settings/sample/<table>``."""
    return _flow_extra("files")


@app.route("/api/settings/control")
def api_settings_control():
    """What v2 Settings draws under the Fetch/Health frame beside the fills: the IBKR gateway's state, the stock
    filters, and for each file its coverage, open problems and last runs. Read-only, from the flow cache."""
    return _flow_extra("control")


@app.route("/api/settings/ibkr-login", methods=["POST"])
def api_settings_ibkr_login():
    """The gateway's login address (``RC_IBKR_LOGIN_URL``), read when v2's "log in" is pressed; 404 when it is unset.
    A press and not a read, so that the door asks who presses, and the address stands in no kept file and in no answer a
    page only shows."""
    from revenuechaser.module_settings import inventory, report

    url = report._ibkr_login_href(inventory._ibkr_login_url())
    return jsonify({"ok": True, "url": url}) if url else (jsonify({"ok": False, "error": "RC_IBKR_LOGIN_URL is not set"}), 404)


@app.route("/api/settings/llm-writers")
def api_settings_llm_writers():
    """The LLM writers card as JSON, for v2 Settings (#1318): one row a job, its provider and model, and whether
    that writer costs money. Read-only; a writer whose credential is absent is named by its variable, never a value."""
    from revenuechaser.module_settings import boards

    try:
        return jsonify({"ok": True, **boards.llm_writers_card()})
    except Exception as exc:  # noqa: BLE001 - said, not a traceback
        logger.warning("settings llm writers could not be read: %s", exc)
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}), 503


@app.route("/api/settings/llm-writers/save", methods=["POST"])
def api_settings_llm_writers_save():
    """Save ``{"changes": {<JOB>_WRITER: slug, <JOB>_MODEL: model}, "confirm_paid": bool}`` as one change set; the
    job uses it the next time it starts (#1318, avo 12 Dec 2026). ``<JOB>_BACKUP_WRITER`` and ``<JOB>_BACKUP_MODEL`` are its backup
    pair (avo 28 Dec 2026), ``none`` for no backup. A move to a paid writer, main or backup, needs avo's Tailscale login
    and ``confirm_paid``; a 400 names every refusal and writes nothing."""
    from revenuechaser.core import board_settings, llm_jobs
    from revenuechaser.module_settings import boards
    body = request.get_json(silent=True) or {}
    changes = body.get("changes") if isinstance(body, dict) else None
    if not isinstance(changes, dict) or not changes:
        return jsonify({"ok": False, "errors": ["body must be {\"changes\": {KEY: text}}"]}), 400
    # the gate sees what is stored: save strips a text, so " deepseek" must not pass as no paid move (Grok, PR 2113)
    changes = {k: v.strip() if isinstance(v, str) else v for k, v in changes.items()}
    errors = board_settings.validate("llm_writers", changes)
    moves = [] if errors else llm_jobs.paid_moves(changes)
    backups = [] if errors else llm_jobs.paid_backups(changes)
    paid = " ".join(([llm_jobs.paid_text(moves)] if moves else [])
                    + ([llm_jobs.paid_backup_text(backups)] if backups else []))
    if paid and not (request.headers.get("Tailscale-User-Login") or "").strip():
        errors.append("a move to a paid writer is avo's own: it needs the Tailscale login of the person saving")
    if paid and body.get("confirm_paid") is not True:
        errors.append(f"confirm the paid writer first: {paid}")
    if errors:
        return jsonify({"ok": False, "errors": errors, "paid": paid or None}), 400
    try:
        cid = board_settings.save("llm_writers", changes, by=_setting_by())
    except board_settings.SettingsError as exc:
        return jsonify({"ok": False, "errors": exc.messages}), 400
    return jsonify({"ok": True, "change_id": cid, **boards.llm_writers_card()})


@app.route("/api/settings/llm-writers/reset", methods=["POST"])
def api_settings_llm_writers_reset():
    """Every LLM job back to its default writer (EVREN), as one change set; nothing is deleted."""
    from revenuechaser.core import board_settings
    from revenuechaser.module_settings import boards
    cid = board_settings.reset("llm_writers", by=_setting_by())
    return jsonify({"ok": True, "change_id": cid, **boards.llm_writers_card()})


@app.route("/api/settings/sample/<table>")
def api_settings_sample(table: str):
    """The control board's **Refresh the example rows**: five rows of one serving table, read again (design v28).

    ``?cached=1`` (a block's first open) answers this hour's sample when the page already read one.
    One read-only handle on the table's own serving file and one SELECT: no job, no provider, no write. A name the
    cards do not sample is 404; a file or table not built yet is 409 and says which; a file DuckDB cannot open
    or read right now (locked, mid-swap) is 503 with the reason.
    """
    import duckdb

    from revenuechaser.module_settings import newdata

    try:
        sample = newdata.read_sample_now(table, cached=request.args.get("cached") == "1")
    except KeyError:
        return jsonify({"ok": False, "error": "unknown table"}), 404
    except newdata.SampleUnavailable as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except duckdb.Error as exc:                # mid-swap or locked: say so and let the reader press again
        return jsonify({"ok": False, "error": f"the file could not be read right now: {str(exc)[:200]}"}), 503
    return jsonify({"ok": True, "table": table, **sample})


@app.route("/api/module_fundamentals/latest")
def api_module_fundamentals_latest():
    """Last Fundamental Analysis scan generated_at (for the 'Last run' label)."""
    p = runners.FUNDAMENTALS_JSON
    if not p.exists():
        return jsonify({"generated_at": None})
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return jsonify({"generated_at": None})
    return jsonify({"generated_at": data.get("generated_at")})


@app.route("/api/swing/latest")
def api_swing_latest():
    """Last Swing Screener scan generated_at (for the 'Last run' label)."""
    p = runners.SWING_JSON
    if not p.exists():
        return jsonify({"generated_at": None})
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return jsonify({"generated_at": None})
    return jsonify({"generated_at": data.get("generated_at")})


@app.route("/api/data_asof/<mod>")
def api_data_asof(mod: str):
    """Newest date the board's data is computed against.

    "Last run" is when a scan executed; it can be minutes old over data that is
    days old, because a cached re-render touches no network. Every board backed
    by downloaded data reports its own data date here. ``timer`` is the last run of the timer that Fetches the board
    and only sent for ``?timer=1`` (v2's status lane, #2827): a run that found no data says so.
    """
    from revenuechaser.core import automations, provenance
    out = {"module": mod, "data_as_of": provenance.data_as_of(mod), "last_run": provenance.last_run(mod)}
    if request.args.get("timer"):
        out["timer"] = automations.board_timer(jobs.modules_of(mod))
    return jsonify(out)


@app.route("/needs")
def needs_catalog():
    """The need catalog: what a board can ask for, which dataset owns it and how fresh it has to be.

    The Settings / Data screen reads this instead of carrying its own list, so a need added to the catalog shows up
    there without a second edit (the plan's "generate the screen from the code").
    """
    from revenuechaser.rcdata import needs
    rows = [{"need": n.name, "kind": n.kind, "dataset": n.dataset, "reader": n.reader_name,
              "max_lag": n.max_lag, "max_lag_unit": n.max_lag_unit, "ask_param": n.ask_param,
              "providers": list(n.providers), "fallbacks": list(n.fallbacks), "legacy": n.legacy}
             for n in sorted(needs.catalog.NEEDS.values(), key=lambda n: n.name)]
    return jsonify({"needs": rows})


# The scalar parameters a need's reader may take from the query string. Anything else is a 400 rather than a
# TypeError inside the reader, so a typo in a page's URL is a readable answer and never a 500.
_DATA_SCALARS = {"as_of", "axis", "basis", "cik", "comparison", "end", "form", "index", "measure", "on",
                 "passing_only", "period_type", "session_date", "set_name", "source", "start", "ticker"}


def _data_params(need, args) -> dict:
    """The reader's keyword arguments from a query string: the need's own list parameter split on commas, plus the
    scalars above. ``tiers`` is a list too (the universe's)."""
    params: dict = {}
    for key, value in args.items():
        if key in ("fill", "summary", "sample", "limit"):
            continue            # "fill" is dropped (a GET never fills: avo, 29 Oct 2026); the other two are ours
        if key in (need.ask_param, "tiers") and (key == "tiers" or need.ask_list):
            params[key] = [v for v in (p.strip() for p in value.split(",")) if v]
        elif key in _DATA_SCALARS:
            params[key] = value
        else:
            raise ValueError(f"unknown parameter {key!r} for need {need.name!r}")
    return params


#: Example rows a summary may carry back; the screen shows five.
DATA_SAMPLE_DEFAULT = 5
DATA_SAMPLE_MAX = 50
#: The most rows one answer may carry over HTTP (the review's I2). Fourteen needs take no argument at all, so
#: without a bound their URL serves a whole serving table as JSON, with a provenance entry per row. A caller may
#: ask for fewer with ``limit``, never for more, and the body says when the cap bit rather than quietly serving
#: part of the table.
#:
#: What it does **not** do, said plainly (the delta review): it bounds the response, not the read. ``needs.ask``
#: has already materialised every row and built a provenance entry for each by the time this slices, so the peak
#: memory in the process that holds the DuckDB writer is still the whole result. Pushing the bound into the
#: readers is the real fix and belongs with the work that gives a need its own ask parameters; today the
#: unargumented needs read mid-size tables, and the big one (``price_bar_daily``) cannot be asked for without
#: naming securities.
DATA_ROWS_MAX = 5000


def _sample_size(args) -> int:
    try:
        n = int(args.get("sample", DATA_SAMPLE_DEFAULT))
    except (TypeError, ValueError):
        return DATA_SAMPLE_DEFAULT
    return max(0, min(n, DATA_SAMPLE_MAX))


def _row_cap(args) -> int:
    """How many rows this answer may carry: ``DATA_ROWS_MAX``, or the caller's smaller ``limit``."""
    try:
        asked = int(args["limit"])
    except (KeyError, TypeError, ValueError):
        return DATA_ROWS_MAX
    return max(0, min(asked, DATA_ROWS_MAX))


def _json_safe(value):
    """Dates and datetimes as ISO strings; Flask would otherwise write an HTTP date a page cannot parse."""
    from datetime import date as _date, datetime as _datetime
    if isinstance(value, (_date, _datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


@app.route("/needs/<path:need>")
def needs_ask(need: str):
    """One need's answer: the store's rows with how fresh they are, what is missing and where each row came from.

    Read-only and never a fill: ``rcdata.needs.ask`` calls no provider and writes nothing, so a page may ask this on
    every render without holding the panel up. Filling is a press of Fetch (avo's decision of 29 Oct 2026) and
    arrives with the queue work; a ``fill`` in the query string is ignored here, not honoured quietly.
    """
    from revenuechaser.rcdata import needs
    spec = needs.catalog.NEEDS.get(need)
    if spec is None:
        return jsonify({"ok": False, "error": f"unknown need {need!r}"}), 404
    if request.args.get("summary") not in (None, "", "0", "false"):
        # The Settings / Data screen asks for a need's state without naming a ticker. Read-only, never a fill.
        return jsonify(_json_safe(needs.summary(need, sample=_sample_size(request.args))))
    if spec.board_only:
        return jsonify({"ok": False, "error": f"{need} is read by its board only: the provider's permission "
                                              "(?summary=1 says how fresh it is)"}), 403
    try:
        params = _data_params(spec, request.args)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    try:
        ans = needs.ask(need, fill="never", **params)
    except needs.AskRequired as e:
        # A need that answers nothing unless something is named (``market.series``): the refusal says so, where a
        # bare call used to answer "missing" on a full table (the live verification's finding 2).
        return jsonify({"ok": False, "error": str(e)}), 400
    except needs.BadAsOf as e:
        # ``?as_of=`` the envelope cannot read as a day (#330): refused in words before anything is read. Only that:
        # a valid day the calendar cannot count answers 200 with the lag undecided, and a reader's own ValueError
        # is not the client's mistake (#334 review, should-fix 2).
        return jsonify({"ok": False, "error": str(e)}), 400
    except TypeError as e:
        return jsonify({"ok": False, "error": f"the need's reader refused the parameters: {e}"}), 400
    cap = _row_cap(request.args)
    rows, provenance = ans.rows[:cap], ans.provenance[:cap]
    return jsonify(_json_safe({"need": ans.need, "state": ans.state, "freshness": ans.freshness,
                               "coverage": ans.coverage, "status": ans.status, "fill": ans.fill,
                               "truncated": len(ans.rows) > cap, "row_cap": cap,
                               "provenance": provenance, "rows": rows}))


@app.route("/api/universe")
def api_universe():
    """How many names the shared universe (the spine) holds."""
    from revenuechaser.core.universe import load_cached_universe
    return jsonify({"count": len(load_cached_universe())})


@app.route("/api/module_asymmetric_growth/latest")
def api_module_asymmetric_growth_latest():
    p = runners.ASYMMETRIC_GROWTH_JSON
    if not p.exists():
        return jsonify({"asof": None, "generated_at": None})
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return jsonify({"asof": None, "generated_at": None})
    return jsonify({"asof": data.get("asof"), "generated_at": data.get("asof")})


@app.route("/api/ticker")
def api_ticker_list():
    """Tüm ticker'ların hafif özeti (paylaşılan ticker store'dan)."""
    from revenuechaser.core import ticker_store
    return jsonify({
        "asof": ticker_store.asof(),
        "count": ticker_store.count(),
        "tickers": ticker_store.list_tickers(),
    })


@app.route("/api/relatedness/peers/<ticker>")
def api_relatedness_peers(ticker: str):
    """One focal ticker's Relatedness peers (``{"ticker", "peers"}``), as the last board run wrote them.

    The board page fetches this on pick instead of carrying every list (32 MB); the phone app reads the same.
    404 for a ticker the run did not score.
    """
    ticker = ticker.strip().upper()
    if not _valid_ticker(ticker):   # also keeps the name inside the folder: no "/" and never "." or ".."
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    try:
        data = (runners.RELATEDNESS_PEERS_DIR / f"{ticker}.json").read_bytes()
    except FileNotFoundError:
        return jsonify({"ok": False, "error": "no peers", "ticker": ticker}), 404
    return Response(data, mimetype="application/json")


@app.route("/api/ticker/<ticker>")
def api_ticker(ticker: str):
    """Tek ticker'ın tüm zengin verisi (Asymmetric Growth Hunter skorları + 13F + temalar...)."""
    from revenuechaser.core import ticker_store
    ticker = ticker.strip().upper()   # normalise first: lower-case ``aapl`` is a valid request
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    data = ticker_store.get(ticker)
    if data is None:
        return jsonify({"ok": False, "error": "unknown ticker", "ticker": ticker}), 404
    return jsonify({"ok": True, "asof": ticker_store.asof(), "data": data})


@app.route("/api/value_chain/graph/<ticker>")
def api_value_chain_graph(ticker: str):
    """The Value Chain board's graph for one company (its suppliers, customers and their second hop): the page
    fetches it when a company is picked instead of embedding every company's graph. From the board's last payload
    file, so no store read."""
    from revenuechaser.module_value_chain import engine
    ticker = ticker.strip().upper()
    if not _valid_ticker(ticker):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    graph = engine.focal_from_payload_file(runners.VALUE_CHAIN_JSON, ticker)
    if graph is None:
        return jsonify({"ok": False, "error": "no Value Chain run yet", "ticker": ticker}), 404
    return jsonify({"ok": True, "ticker": ticker, "graph": graph})


@app.route("/api/spxgamma/latest")
def api_spxgamma_latest():
    payload = _spxgamma_latest_payload()
    if payload is None:
        return jsonify({"status": None, "generated_at": None})
    return jsonify(payload)


@app.route("/api/spxgamma/history")
def api_spxgamma_history():
    """Daily Net GEX history (for the calendar heatmap coloring)."""
    from revenuechaser.module_spx_gamma.run import _load_history
    return jsonify({"days": _load_history()})


@app.route("/api/jobs")
def api_jobs():
    return jsonify({"jobs": jobs.list_jobs()})


# ── The market-store builder's queue and schedule (PR 2, F7 A) ────────────────────────────────────────────────
# These routes only enqueue and read: the builder (``python -m revenuechaser.rcdata.build``) is the one process that
# runs a request. Each call opens its own ops.sqlite connection (``rcdata.ops``) and never a DuckDB file.
_REQUESTED_BY_MAX = 40


def _build_dataset(name: str):
    from revenuechaser.rcdata.build import DATASETS
    return DATASETS.get(name)


def _build_base():
    """``rcdata.build.base``, imported on use like every other builder import in this module."""
    from revenuechaser.rcdata.build import base
    return base


def _requested_by() -> str:
    """The panel header's value, or "panel". "cli" is the builder CLI's own mark (an attended dataset runs only for
    it), so a header that says it is recorded as "panel:cli"."""
    by = (request.headers.get(_PANEL_HEADER) or "").strip()[:_REQUESTED_BY_MAX] or "panel"
    return "panel:cli" if by.lower() == "cli" else by


def _past_day(raw, field: str):
    """One ``YYYY-MM-DD`` of a request body, or ``(None, "<field> must be ...")``."""
    try:
        day = date.fromisoformat(raw) if isinstance(raw, str) and len(raw) == 10 else None
    except ValueError:
        day = None
    if day is None or day > today_ny():
        return None, f"{field} must be a past date, YYYY-MM-DD"
    return day, None


def _request_days(raw_from, raw_to) -> tuple[dict, str | None]:
    """``{"mode": "backfill", "from": ..., "to": ...}`` of a request's date range, or ``({}, None)`` for a daily
    run. ``backfill_to`` alone is refused: a range with no first day is the whole history, which nobody asked for."""
    if raw_from is None:
        if raw_to is not None:
            return {}, "backfill_to needs a backfill_from"
        return {}, None
    start, problem = _past_day(raw_from, "backfill_from")
    if problem:
        return {}, problem
    out = {"mode": "backfill", "from": start.isoformat()}
    if raw_to is not None:
        end, problem = _past_day(raw_to, "backfill_to")
        if problem:
            return {}, problem
        if end < start:
            return {}, "backfill_to must not be before backfill_from"
        out["to"] = end.isoformat()
    return out, None


#: A Fetch press's ``stage`` and the builder params it becomes (``rcdata/build/base.py`` ``_run``).
REQUEST_STAGES = {"raw": {"no_parquet": True}, "parquet": {"no_duckdb": True}, "full": {}}


def _request_scope(raw_tiers, raw_names, raw_include=None) -> tuple[dict, str | None]:
    """``{"tiers": [...], "names": [...]}`` of a Fetch press (#265), checked here so the queue holds only a request
    the builder can run. A comma-separated string is accepted from the query string, a JSON body sends a list.

    The normalising itself is ``rcdata.build.base.parse_scope``'s, the builder's own reader, so the page and the
    builder cannot disagree about what a tier or a name is - the list's own bound (``base.NAMES_MAX``) included,
    which used to be checked here and nowhere else (review F5 of #294).
    """
    from revenuechaser.rcdata.build import base

    out = {}
    for raw, key in ((raw_tiers, "tiers"), (raw_names, "names"), (raw_include, "include")):
        if raw is None:
            continue
        values = [p for p in raw.split(",") if p.strip()] if isinstance(raw, str) else raw
        if not isinstance(values, (list, tuple)):
            return {}, f"{key} must be a list"
        out[key] = list(values)
    try:
        asked = base.parse_scope(out)
    except ValueError as e:
        key = next((k for k in ("tiers", "include") if k[:-1] in str(e) or k in str(e)), "names")
        return {}, f"{key}: {e}"
    return {k: list(v) for k, v in (("tiers", asked.tiers), ("names", asked.names),
                                    ("include", asked.include)) if v}, None


@app.route("/api/build/request/<path:dataset>", methods=["POST"])
def api_build_request(dataset: str):
    """Queue one build of ``dataset`` (Fetch), with the scope the press asks for: ``backfill_from`` and
    ``backfill_to`` (``YYYY-MM-DD``), ``tiers`` (the spine's A..D) and ``names`` (tickers), each optional, in the
    JSON body or the query string. 202 with the request id; 400 for an unknown dataset, a bad date or a scope the
    builder could not run; 409 while one is queued or running.

    An attended dataset (never due on its own: ``delisted/serving``, #1219, and #2963's) is queued too, and
    the answer says what it waits for: that runner needs a person at a terminal, so the request waits in the queue
    until ``python -m revenuechaser.rcdata.build attended`` on the server takes it. The hourly builder leaves it
    there (``base.attended_names``). Its mode is the press's own, like every other dataset's: the daily ``fetch``
    unless ``backfill_from`` is given. Each WRDS dataset has a ``fetch`` that is not its backfill — for
    ``wrds/prices`` the monthly refresh of the last two years, where the backfill only fills missing partitions —
    so a press must not be turned into one (review MUST-1).

    A dataset that cannot narrow its fetch to a scope still takes the request and says so on its check row
    (``base.honours_scope``), so a press is never silently something else."""
    from revenuechaser.rcdata import ops

    ds = _build_dataset(dataset)
    if ds is None:
        return jsonify({"ok": False, "error": f"unknown dataset {dataset!r}"}), 400
    attended = bool(getattr(ds, "attended", False))
    body = request.get_json(silent=True) if request.is_json else None
    body = body if isinstance(body, dict) else {}

    def given(key):
        return body[key] if key in body else request.args.get(key)

    params: dict = {}
    days, problem = _request_days(given("backfill_from"), given("backfill_to"))
    if problem:
        return jsonify({"ok": False, "error": problem}), 400
    params.update(days)
    scope, problem = _request_scope(given("tiers"), given("names"), given("include"))
    if problem:
        return jsonify({"ok": False, "error": problem}), 400
    params.update(scope)
    # #492 PR (ii): how far the run goes. "raw" fetches into HDD raw only (the builder's --no-parquet), "parquet"
    # also stages Parquet (--no-duckdb); "full", or nothing, builds the served file too. A partial run ends
    # skipped and leaves the dataset due, so the next ordinary pass builds the rest.
    stage = str(given("stage") or "full").strip()
    if stage not in REQUEST_STAGES:
        return jsonify({"ok": False, "error": f"unknown stage {stage!r}; known: {', '.join(REQUEST_STAGES)}"}), 400
    params.update(REQUEST_STAGES[stage])
    waits_for = None
    if attended:
        waits_for = ("a person at a terminal on the server: python -m revenuechaser.rcdata.build attended "
                     "(the WRDS login and Duo)")
    # avo's rule (#212): no live write without a fresh verified backup. The press is refused here, and not left
    # to the builder's own gate, because a request the builder will refuse would otherwise sit in the queue
    # looking queued; 409, like the "already queued" refusal, so the card shows the sentence and nothing is
    # written. Pause, Resume and the switches are deliberately NOT gated: they only stop writes.
    stale = _build_base().backup_problem()
    if stale:
        return jsonify({"ok": False, "error": f"no fresh backup: {stale}"}), 409
    rid = ops.enqueue_once(dataset, params or None, by=_requested_by())
    if rid is None:
        return jsonify({"ok": False, "error": f"{dataset} is already queued or running"}), 409
    out = {"ok": True, "id": rid, "dataset": dataset}
    if attended:
        out.update(attended=True, waits_for=waits_for)
    return jsonify(out), 202


@app.route("/api/build/queue")
def api_build_queue():
    """The queued and running build requests, oldest first, and the last 20 finished, newest first."""
    from revenuechaser.rcdata import ops

    try:
        ops.fail_dead_requests()      # #602: a killed run's request must not read "running" until the next builder
    except Exception:  # noqa: BLE001 - the sweep is housekeeping; the queue still answers
        logger.warning("build queue: could not close the requests of dead runs", exc_info=True)
    return jsonify({"ok": True, **ops.queue_view(finished=20)})


@app.route("/api/build/datasets")
def api_build_datasets():
    """Every dataset the builder knows: ``{name, kind, attended, providers}``, sorted by name. An allow-list for the
    Grafana buttons (#527 plan B3), which may press Fetch / Pause / Resume only on a dataset named here.
    ``?detail=1`` adds each one's health and fetch settings from the ops store (``metrics.datasets_detail``), for
    the Grafana RC Fetch board's categories."""
    from revenuechaser.module_settings import metrics

    if request.args.get("detail") == "1":
        # the Grafana picker's range, epoch milliseconds (${__from} / ${__to}); without both, no history
        try:
            span = (float(request.args["from"]) / 1000, float(request.args["to"]) / 1000)
        except (KeyError, ValueError):
            span = None
        if span and not 0 <= span[0] < span[1]:
            return jsonify({"ok": False, "error": "from must be before to"}), 400
        return jsonify({"ok": True, "datasets": metrics.datasets_detail(span=span), "head": metrics.board_head()})
    return jsonify({"ok": True, "datasets": metrics.datasets_list()})


@app.route("/api/build/on-without-run")
def api_build_on_without_run():
    """The datasets that are on and do no work (``newdata.on_without_run``, #2953), for home-server's Grafana Home."""
    from revenuechaser.module_settings import newdata

    try:
        return jsonify(ok=True, datasets=newdata.on_without_run())
    except Exception as exc:                # noqa: BLE001 - an unreadable ops store is an answer, not a 500
        logger.warning("on without run: %s", exc)
        return jsonify(ok=False, error=type(exc).__name__)


@app.route("/api/build/state")
def api_build_state():
    """How each served DuckDB file's **last** build was made (#446 step 8), one row per kind.

    ``mode`` is ``live`` when the build started on a copy of the live file and ``fresh`` when it was built whole;
    ``parquet_files`` is how many Parquet files it was built from; ``audit`` is its last audit round and
    ``audit_dirty`` the keys waiting for the next build; ``incremental`` and ``by_hand`` say how the kind *would*
    be built, so a kind nothing has built yet still answers. It reports the last build, not the next one: the
    second question costs a stat of every Parquet file of the kind (``rcdata.build.state``). Read-only — every
    open is ``serving.open_read`` and nothing here starts a build. One unreadable file is that row's ``error``.
    """
    from revenuechaser.rcdata.build import state

    return jsonify({"ok": True, "kinds": state.all_kinds()})


def _served_answer(read):
    """One served-file answer (``newdata.served`` / ``read_served_sample``) as JSON: a kind that is not served or a
    name the file does not hold is 404, a file not built yet 409, a file DuckDB cannot read right now (mid-swap,
    locked) 503 with the reason."""
    import duckdb

    from revenuechaser.module_settings import newdata

    try:
        return jsonify({"ok": True, **read(newdata)})
    except newdata.SampleUnavailable as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except KeyError:
        return jsonify({"ok": False, "error": "unknown table"}), 404
    except ValueError:
        return jsonify({"ok": False, "error": "unknown kind"}), 404
    except duckdb.Error as exc:
        return jsonify({"ok": False, "error": f"the file could not be read right now: {str(exc)[:200]}"}), 503


@app.route("/api/build/issues/<path:dataset>")
def api_build_issues(dataset: str):
    """The open build issues of one dataset, newest first: ``?kind=<kind>`` for one kind (``metrics.issue_list``).
    The Jobs board's "all N" link (``issues_url`` of ``/api/build/datasets?detail=1``). A dataset the builder does
    not know is 404."""
    from revenuechaser.module_settings import metrics

    if _build_dataset(dataset) is None:
        return jsonify({"ok": False, "error": "unknown dataset"}), 404
    return jsonify({"ok": True, **metrics.issue_list(dataset, request.args.get("kind"))})


@app.route("/api/build/served/<kind>")
def api_build_served(kind: str):
    """One served DuckDB file whole, for the Grafana Jobs board's file panel (avo, 23 Nov 2026): ``schema_version``,
    ``build`` (``build_id``, ``built_at``, ``mode``), ``tables`` and ``views`` (``{name, rows, rows_status,
    columns}``: a table's rows are counted, a view's are null with ``rows_status: "not_counted"`` and belong to
    ``/count/<table>``; ``build.changed`` is null with ``changed_status: "unknown"``, never a zero), and for
    the spine ``tier_rule``, ``identity``, ``tiers`` and ``my_universe`` (``newdata.served``). Read-only: one
    ``serving.open_read``, closed before the answer; the file's part is read at most once an hour per build."""
    return _served_answer(lambda newdata: newdata.served(kind))


@app.route("/api/build/served/<kind>/count/<table>")
def api_build_served_count(kind: str, table: str):
    """The row count of one table or view of a served file: ``{kind, name, rows, rows_status}``. The card
    (``/api/build/served/<kind>``) counts its tables, which costs a millisecond each, and leaves a view's count to
    this call, because counting a view runs the view's query (#1549). ``rows`` is null with
    ``rows_status: "not_counted"`` when it does not finish inside ``newdata.COUNT_TIMEOUT_S``."""
    return _served_answer(lambda newdata: {"kind": kind, **newdata.served_count(kind, table)})


@app.route("/api/build/served/<kind>/sample/<table>")
def api_build_served_sample(kind: str, table: str):
    """``newdata.SERVED_SAMPLE_ROWS`` real rows of one table or view of a served file: ``{kind, table, columns,
    rows}``, newest first where the table has a date column, cached by the hour and the build."""
    return _served_answer(lambda newdata: {"kind": kind, "table": table,
                                           **newdata.read_served_sample(kind, table)})


@app.route("/api/settings/status")
def api_settings_status():
    """Provider limits, the cross-check and board freshness as JSON, for the Grafana Fetch/Health board (#715)."""
    from revenuechaser.module_settings import metrics

    return jsonify({"ok": True, **metrics.board_status()})


@app.route("/api/settings/requests")
def api_settings_requests():
    """The per-request log, newest first, for the Grafana Logs board (#715): ``?limit=<n>``."""
    from revenuechaser.module_settings import metrics

    try:
        got = metrics.request_rows(request.args.get("limit"))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, **got})


@app.route("/metrics", endpoint="metrics")
def prometheus_metrics():
    """Prometheus text format for Grafana on homesrv (#527 plan B1). Cheap readers only, no store session."""
    from revenuechaser.module_settings import metrics as rc_metrics

    return Response(rc_metrics.exposition(), content_type="text/plain; version=0.0.4; charset=utf-8")


@app.route("/api/build/schedule/<path:dataset>/<action>", methods=["POST"])
def api_build_schedule(dataset: str, action: str):
    """``pause`` / ``resume`` ``dataset``, or set its ``cadence`` and hold.

    A paused dataset is skipped by the builder (a ``skipped: paused`` check row); ``pause`` also cancels its queued
    requests and answers how many (``cancelled``), and a running fetch stops at its next provider call (#492 PR (ii)).
    ``cadence`` takes a JSON body
    ``{"cadence": "daily|weekly|monthly", "next_due": "YYYY-MM-DD" | ""}``: the frequency the schedule reads
    (``due.py``) and a hold until that day, which an empty value clears. The three actions are separate, so
    setting a frequency never resumes a dataset a person paused. A body with ``at`` also sets the start time
    (avo, 24 Nov 2026): ``"HH:MM"`` Amsterdam, ``""`` any time, and ``day`` (``Mon`` ... ``Sun``) for a weekly one;
    left out, the start stays as it is. An unchanged start keeps the time it was set at.
    """
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import due

    if action not in ("pause", "resume", "cadence"):
        return jsonify({"ok": False, "error": "unknown action"}), 404
    if _build_dataset(dataset) is None:
        return jsonify({"ok": False, "error": f"unknown dataset {dataset!r}"}), 400
    cancelled = 0
    if action == "cadence":
        body = request.get_json(silent=True) or {}
        cadence = str(body.get("cadence") or "").strip()
        if cadence not in due.CADENCES:
            return jsonify({"ok": False, "error": f"unknown cadence {cadence!r}; "
                                                  f"known: {', '.join(due.CADENCES)}"}), 400
        hold = str(body.get("next_due") or "").strip()
        if hold:
            try:
                hold = date.fromisoformat(hold).isoformat()
            except ValueError:
                return jsonify({"ok": False, "error": f"next_due {hold!r} is not a YYYY-MM-DD date"}), 400
        slot = None
        if "at" in body:
            at = str(body.get("at") or "").strip()
            if at and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at):
                return jsonify({"ok": False, "error": f"at {at!r} is not an HH:MM time"}), 400
            day = str(body.get("day") or "Mon").strip()
            if day not in due.DAYS:
                return jsonify({"ok": False, "error": f"unknown day {day!r}; known: {', '.join(due.DAYS)}"}), 400
            slot = (at or None, due.DAYS.index(day) if at and cadence == "weekly" else None)
        ops.schedule_set(dataset, cadence, hold or None)
        was = ops.slot_get(dataset) or {}
        if slot is not None and slot != (was.get("at"), was.get("weekday")):
            ops.slot_set(dataset, *slot)
    elif action == "pause":
        # #492 PR (ii): the pause also cancels the queued request; a running fetch stops itself at its next call
        cancelled = ops.schedule_pause(dataset, by=_requested_by())
    else:
        ops.schedule_resume(dataset)
    return jsonify({"ok": True, "dataset": dataset, "schedule": ops.schedule_get(dataset), "slot": ops.slot_get(dataset),
                    "cancelled": cancelled})


@app.route("/api/build/automation-ds/<path:dataset>", methods=["POST"])
def api_build_automation_ds(dataset: str):
    """#527: one source's own automation: ``{"mode": "off|raw|parquet|full"}`` (``ops.DATASET_MODES``; ``file`` drops
    the row, which is ``off``: the file-level mode is gone, avo 10 Nov 2026). 400 for an unknown dataset or mode. A
    person's Fetch is not touched by it."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import DATASETS
    if dataset not in DATASETS:
        return jsonify({"ok": False, "error": f"unknown dataset {dataset!r}"}), 400
    mode = str((request.get_json(silent=True) or {}).get("mode") or "").strip()
    if mode not in ops.DATASET_MODES:
        return jsonify({"ok": False, "error": f"unknown mode {mode!r}; known: {', '.join(ops.DATASET_MODES)}"}), 400
    ops.dataset_mode_set(dataset, mode, by=_requested_by())
    return jsonify({"ok": True, "dataset": dataset, "automation": ops.dataset_mode_get(dataset)})


#: #527 step 11: the one root command the board's builder timer press runs (home-server etc/sudoers.d/life-ctl
#: grants it to ``life``; units/life-rc-dashboard.service runs without NoNewPrivileges for it).
TIMER_CTL = ("sudo", "-n", "/usr/local/sbin/life-ctl", "life-rc-builder.timer")


@app.route("/api/build/timer", methods=["POST"])
def api_build_timer():
    """#527 step 11 (avo, 6 Nov 2026): turn the hourly builder timer on or off, ``{"on": true|false}``. Runs only
    ``TIMER_CTL`` + ``on|off``; 400 for a body without a boolean ``on``, 502 with sudo's or life-ctl's words when it
    refuses (a unit still under NoNewPrivileges says so)."""
    on = (request.get_json(silent=True) or {}).get("on")
    if not isinstance(on, bool):
        return jsonify({"ok": False, "error": "on must be true or false"}), 400
    argv = [*TIMER_CTL, "on" if on else "off"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}), 502
    if done.returncode != 0:
        words = (done.stderr or done.stdout or f"exit {done.returncode}").strip()
        return jsonify({"ok": False, "error": words[:300]}), 502
    return jsonify({"ok": True, "on": on, "said": (done.stdout or "").strip()[:300]})


@app.route("/api/build/kinds")
def api_build_kinds():
    """One row per serving DuckDB for the Grafana Jobs board (avo, 24 Nov 2026: a fetch time per DuckDB, steered from
    Grafana): ``kind``, ``hours`` (Amsterdam, None = every hour), ``source`` (``kind_fetch_hours`` or ``every hour``),
    ``next_fetch`` (ISO, the next tick that takes it), ``schedule`` (the row as text: ``every hour``, ``hourly :MM``,
    ``daily HH:MM``, ``weekly Ddd HH:MM`` or hours like ``7,22``) and ``switch_on`` (its ``file-<kind>`` switch).
    Read-only: no row is created."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import due

    rows = []
    for kind in ops.FILE_KINDS:
        try:
            slot, source = due.fetch_slot(kind)
            hours, schedule = slot.hours, ("every hour" if source == "every hour" else slot.words())
            nxt, error = due.next_fetch(kind).isoformat(), None
        except ValueError as exc:                    # a row that does not parse: named, never shown as hourly
            hours, schedule, source, nxt, error = None, None, "kind_fetch_hours", None, str(exc)
        rows.append({"kind": kind, "hours": list(hours) if hours else None, "schedule": schedule, "source": source,
                     "next_fetch": nxt, "error": error, "switch_on": ops.switch_off(f"file-{kind}") is None})
    return jsonify({"ok": True, "minute": due.FETCH_MINUTE, "minutes": list(due.FETCH_MINUTES), "kinds": rows})


@app.route("/api/build/fetch-hours/<kind>", methods=["POST"])
def api_build_fetch_hours(kind: str):
    """Set the Amsterdam hours the storage fetch takes one serving file's sources at: ``{"hours": [7, 22]}``, or
    ``{"hours": "every"}`` to drop the row, which is every hour; or ``{"schedule": "daily 07:30"}``, one of
    ``hourly :MM``, ``daily HH:MM``, ``weekly Ddd HH:MM`` with MM a quarter hour (G1, avo 7 Dec 2026). 400 for an
    unknown kind, a body without ``hours`` or ``schedule``, an empty list, all 24 hours, anything but whole hours
    0-23, or a schedule not in those three forms."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build import due

    if kind not in ops.FILE_KINDS:
        return jsonify({"ok": False, "error": f"unknown kind {kind!r}; known: {', '.join(ops.FILE_KINDS)}"}), 400
    body = request.get_json(silent=True) or {}
    if "schedule" in body:
        text = body["schedule"]
        if not isinstance(text, str) or not text[:1].isalpha():   # the hours form goes through "hours"
            return jsonify({"ok": False, "error": "schedule must be hourly :MM, daily HH:MM or weekly Ddd HH:MM"}), 400
        try:
            due.parse_slot(text)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        ops.fetch_hours_set(kind, text)
        slot, source = due.fetch_slot(kind)
        return jsonify({"ok": True, "kind": kind, "hours": list(slot.hours) if slot.hours else None,
                        "schedule": slot.words(), "source": source, "next_fetch": due.next_fetch(kind).isoformat()})
    if "hours" not in body:
        return jsonify({"ok": False, "error": "hours is required: a list of hours 0-23, or \"every\""}), 400
    if body["hours"] == "every":
        ops.fetch_hours_set(kind, None)
    else:
        if not isinstance(body["hours"], list):
            return jsonify({"ok": False, "error": "hours must be a list of hours 0-23, or \"every\""}), 400
        try:
            hours = due.parse_hours(body["hours"])
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        ops.fetch_hours_set(kind, ",".join(str(h) for h in hours))
    got, source = due.fetch_hours(kind)
    return jsonify({"ok": True, "kind": kind, "hours": list(got) if got else None, "source": source,
                    "next_fetch": due.next_fetch(kind).isoformat()})


@app.route("/api/build/switch/<name>", methods=["POST"])
def api_build_switch(name: str):
    """#527: turn the board's ``fetch`` or ``backup`` switch, a file's ``file-<kind>`` switch, or a board's
    ``stock-filter-<board>`` switch, on or off: ``{"on": true|false}``. Off records who (the panel header) and when;
    400 for an unknown switch or a body without a boolean ``on``."""
    from revenuechaser.rcdata import ops
    known = ops.SWITCHES + ops.FILE_SWITCHES + ops.STOCK_FILTER_SWITCHES
    if name not in known:
        return jsonify({"ok": False, "error": f"unknown switch {name!r}; known: {', '.join(known)}"}), 400
    on = (request.get_json(silent=True) or {}).get("on")
    if not isinstance(on, bool):
        return jsonify({"ok": False, "error": "on must be true or false"}), 400
    ops.switch_set(name, on, by=_requested_by())
    _flow_changed()
    return jsonify({"ok": True, "name": name, "switch": ops.switch_get(name)})


@app.route("/api/idle")
def api_idle():
    """``{"idle": bool, "reasons": [...], "beside": [...]}`` from ``jobs.idle()``: no dashboard job, no job lock held by
    anyone, no other process's live marker in either store dir. The deploy gate reads this (F8 A). ``beside`` names a
    running SEC reader, which writes no store and does not make it busy (``jobs.beside``)."""
    ok, reasons = jobs.idle()
    return jsonify({"idle": ok, "reasons": reasons, "beside": jobs.beside()})


@app.route("/api/column-fill")
def api_column_fill():
    """The boards' shown columns that stand empty (``app/column_fill.py``, #2910), for home-server's Grafana Home. Read from the
    ops store only: no page is counted here."""
    try:
        return jsonify(ok=True, empty=column_fill.named())
    except Exception as exc:                # noqa: BLE001 - an unreadable ops store is an answer, not a 500
        logger.warning("column fill: %s", exc)
        return jsonify(ok=False, error=type(exc).__name__)


@app.route("/api/store-signs")
def api_store_signs():
    """What the stores miss, for home-server's Grafana Home: the kinds whose fetch slot no pass has
    taken yet (#3182), and the sessions a build brought far fewer names for than the ones before (#3168)."""
    try:
        from revenuechaser.rcdata import session_names
        from revenuechaser.rcdata.build import due
        return jsonify(ok=True, missed_slots=due.missed_slots(), names_dropped=session_names.named())
    except Exception as exc:                # noqa: BLE001 - an unreadable ops store is an answer, not a 500
        logger.warning("store signs: %s", exc)
        return jsonify(ok=False, error=type(exc).__name__)


@app.route("/api/number-check")
def api_number_check():
    """The boards' numbers that contradict another stored number (``app/number_check/checks.py``, #3026), for home-server's Grafana
    Home. Read from the ops store only: nothing is checked here."""
    try:
        return jsonify(ok=True, **number_check.report())
    except Exception as exc:                # noqa: BLE001 - an unreadable ops store is an answer, not a 500
        logger.warning("number check: %s", exc)
        return jsonify(ok=False, error=type(exc).__name__)


@app.route("/api/source-test")
def api_source_test():
    """How far the sources of one kind of data agree (``app/source_test/checks.py``, #3290), for v2's Settings, Data sources. Read
    from the ops store only: nothing is compared here, and no ticker or provider value is in it."""
    try:
        return jsonify(ok=True, **source_test.report())
    except Exception as exc:                # noqa: BLE001 - an unreadable ops store is an answer, not a 500
        logger.warning("source test: %s", exc)
        return jsonify(ok=False, error=type(exc).__name__), 503


@app.route("/api/logs")
def api_logs():
    """The Logs tab's poll: the tail of one of the dashboard's own log files, named by a source key."""
    try:
        data = logview.read(request.args.get("src", ""), request.args.get("run", "current"),
                            request.args.get("tail", logview.DEFAULT_TAIL))
    except ValueError:
        return jsonify({"ok": False, "error": "unknown log source or run"}), 400
    return jsonify(data)


_OFF_VALUES = frozenset({"0", "false", "no", "off"})


def _query_flag(name: str) -> bool:
    """A query-string switch: absent is off, ``0`` / ``false`` / ``no`` / ``off`` are off, anything else
    is on, a bare ``?name`` and an empty ``?name=`` included. No other route had such a helper (#131)."""
    value = request.args.get(name)
    return value is not None and value.strip().lower() not in _OFF_VALUES


@app.route("/api/runs")
def api_runs():
    """The Runs tab's poll: the newest ``job_runs`` rows (#26 PL5-b). Read-only, and lenient on a store
    that holds no rows yet. ``problems`` and ``q`` filter in SQL, so the count the page shows is the count
    of matching runs in the table and not of the page it happens to have read.
    An empty ``?problems=`` counts as on, as a bare ``?problems`` does (intended; ``_query_flag``)."""
    return jsonify(runview.read(request.args.get("limit", runview.DEFAULT_LIMIT),
                                problems=_query_flag("problems"),
                                query=request.args.get("q")))


@app.route("/api/job/<job_id>/cancel", methods=["POST"])
def api_job_cancel(job_id):
    """Cancel a queued job, or ask a running one that can stop early to stop at its next checkpoint (#243).

    409 for a running job that cannot stop early, and for a finished one.
    """
    job = jobs.get(job_id)
    if job is None:
        return jsonify({"ok": False, "error": "unknown job"}), 404
    if not jobs.cancel(job_id):
        if job["status"] == "running" and not job.get("cancellable"):
            return jsonify({"ok": False, "error": "this job cannot stop early; it runs to the end"}), 409
        return jsonify({"ok": False, "error": "job already finished"}), 409
    return jsonify({"ok": True, "job": jobs.get(job_id)})


@app.route("/api/job/<job_id>")
def api_job(job_id):
    job = jobs.get(job_id)
    if job is None:
        return jsonify({"ok": False, "error": "unknown job"}), 404
    return jsonify({"ok": True, "job": job})


@app.route("/api/rotation/dates")
def api_rotation_dates():
    from revenuechaser.module_sector_rotation import store as rotation_store
    return jsonify({"dates": rotation_store.list_snapshot_dates()})


@app.route("/api/rotation/latest")
def api_rotation_latest():
    """Newest snapshot's as_of_date + generated_at (for last-run display + auto-run)."""
    from revenuechaser.module_sector_rotation import store as rotation_store
    dates = rotation_store.list_snapshot_dates()
    if not dates:
        return jsonify({"as_of_date": None, "generated_at": None})
    latest = dates[-1]
    snap = rotation_store.load_snapshot(date.fromisoformat(latest)) or {}
    return jsonify({"as_of_date": latest, "generated_at": snap.get("generated_at")})


@app.route("/api/moneyflow")
def api_moneyflow():
    """Cached money-flow leaderboard (inflows / outflows)."""
    path = runners.MONEY_FLOW_LATEST
    if not path.exists():
        return jsonify({"inflows": [], "outflows": [], "generated_at": None})
    try:
        return jsonify(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return jsonify({"inflows": [], "outflows": [], "generated_at": None})


ROTATION_PICKER_WEEKS = 26  # how far back "Fetch Data Range" can reach


@app.route("/api/rotation/weeks")
def api_rotation_weeks():
    """Selectable ISO weeks for the rotation range picker.

    Returns the last ``ROTATION_PICKER_WEEKS`` weeks plus any older week that
    already has a snapshot, each flagged ``has_data``. Listing only the weeks
    that already had snapshots (the old behaviour) made "Fetch Data Range"
    unable to reach a week you had not already fetched — the one thing it is for.
    """
    from revenuechaser.module_sector_rotation import store as rotation_store
    from revenuechaser.module_sector_rotation.report import _weekly_sample, _week_label
    dates = rotation_store.list_snapshot_dates()
    # ISO Monday -> the stored snapshot date that represents that week
    stored: dict[str, str] = {}
    for d in _weekly_sample(dates):
        dt = date.fromisoformat(d)
        stored[(dt - timedelta(days=dt.weekday())).isoformat()] = d

    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    mondays = {(this_monday - timedelta(weeks=i)).isoformat()
               for i in range(ROTATION_PICKER_WEEKS)}
    mondays.update(stored)

    weeks = []
    for iso_monday in sorted(mondays):
        monday = date.fromisoformat(iso_monday)
        snap_date = stored.get(iso_monday)
        weeks.append({
            "label": _week_label(iso_monday),
            "start": iso_monday,
            "end": (monday + timedelta(days=6)).isoformat(),
            # ``date`` is the snapshot the week resolves to; for a week with no
            # data yet it is the Monday, so the client can still address it.
            "date": snap_date or iso_monday,
            "has_data": snap_date is not None,
        })
    return jsonify({"weeks": weeks})


@app.route("/view/module_sector_rotation/holdings")
@app.route("/view/rotation/holdings")  # legacy slug (pre-Phase-2) — keep working
def view_rotation_holdings():
    """Holdings detail row, as an HTML fragment.

    Sector ETFs (XLK, XLE, ...) expand to the sector -> industry tree built from
    the shared universe (cap-weighted, no network). Theme/region/bond ETFs keep
    their ETF top-10 with SPY-relative strength.
    """
    ticker = request.args.get("ticker", "").upper().strip()
    if not ticker:
        return "Missing ticker", 404
    if not _valid_ticker(ticker):   # only the sector and theme rows expand, and those are plain symbols
        return "Bad ticker", 400
    from revenuechaser.module_sector_rotation import store as rotation_store
    from revenuechaser.module_sector_rotation.engine import sector_etf_trees
    from revenuechaser.module_sector_rotation.report import (
        render_holdings_fragment, render_industry_fragment,
    )

    try:
        tree = sector_etf_trees().get(ticker)
    except Exception:  # store unavailable/locked — fall through to ETF holdings
        logger.warning("industry tree unavailable for %s", ticker, exc_info=True)
        tree = None
    if tree is not None:
        return render_industry_fragment(tree)

    # Store-only (backend B9): a GET view never calls the network and never
    # hides stored data behind an API key. RS-enriched rows come from the
    # Rotation Fetch (#642 PR 5); without them the spine's holdings list is
    # shown with RS as "—".
    rows = rotation_store.load_holdings_cache(ticker, any_age=True)
    if rows is None:
        rows = _load_holdings_bulk_cache(ticker)
    if not rows:
        return ('<td colspan="11" style="color:#8b949e;padding:10px 14px">'
                'No stored holdings for this ETF yet — the spine holds no list for it.</td>')
    return render_holdings_fragment(rows)


@app.route("/api/rotation/v2")
def api_rotation_v2():
    """What v2's Sector Rotation screen draws: v1's map, cards, table and notes from the newest stored snapshot, as v1's
    Refresh reads them, re-used while no data file changed. The up-volume board is a file of its job, so it is read anew
    each time. Starts nothing."""
    from revenuechaser.module_sector_rotation import v2_split
    answer = _memo_whole("module_sector_rotation_v2", None, v2_split.answer, lambda a: a.get("macro") is not None)
    return jsonify({**answer, "up_volume": v2_split.up_volume(api_moneyflow().get_json())})


@app.route("/api/rotation/v2/extras")
def api_rotation_v2_extras():
    """The slow parts of the same page: each fund's net creations and 13F holders, and the early-turn rule's record."""
    from revenuechaser.module_sector_rotation import v2_split
    return jsonify(_memo_whole("module_sector_rotation_v2_extras", None, v2_split.extras, v2_split.extras_whole))


@app.route("/api/rotation/v2/heatmap")
def api_rotation_v2_heatmap():
    """The stock heatmap's own payload (``heatmap.payload``); ``map`` is None when there is nothing to draw."""
    from revenuechaser.module_sector_rotation import heatmap
    # Its stocks pass the board's stock filter, a switch no data file shows (``core.universe.load_cached_universe``).
    from revenuechaser.core.universe import _stock_filter_active
    return jsonify(ok=True, map=_memo_whole("module_sector_rotation_v2_heatmap", _stock_filter_active("sector_rotation"),
                                            heatmap.payload, lambda m: m is not None))


@app.route("/api/rotation/v2/holdings")
def api_rotation_v2_holdings():
    """What stands under one fund's row in v1: a sector's industries or the fund's top holdings, with the list's source."""
    from revenuechaser.module_sector_rotation import v2_split
    ticker = (request.args.get("ticker") or "").strip().upper()
    if not _valid_ticker(ticker):
        return jsonify(ok=False, error="bad ticker"), 400
    return jsonify(v2_split.holdings(ticker, _load_holdings_bulk_cache))


@app.route("/api/rotation/v2/trail")
def api_rotation_v2_trail():
    """The trail page's paths between two stored weeks (``?start=&end=``, the last eight without them)."""
    from revenuechaser.module_sector_rotation import v2_split
    try:
        start, end = (date.fromisoformat(raw) if (raw := request.args.get(key)) else None for key in ("start", "end"))
    except ValueError:
        return jsonify(ok=False, error="bad date"), 400
    return jsonify(_memo_render("module_sector_rotation_v2_trail", (start, end), lambda: v2_split.trail(start, end)))


def _load_holdings_bulk_cache(ticker: str):
    """A ticker's holdings from the spine's whole lists, falling back to its newest N-PORT report (no RS, no
    network; #642 PR 4, #354 C5). ``provider``, ``as_of`` and ``truncated`` ride along so the fragment can say
    which source it is showing."""
    from revenuechaser.module_sector_rotation.etf_holdings import stored_holdings
    holdings = stored_holdings(ticker)
    if not holdings:
        return None
    return [{"ticker": h.get("ticker"), "name": h.get("name") or "",
             "weight": h.get("weight"), "close": None,
             "rs_1w": None, "rs_1m": None, "rs_3m": None,
             "provider": h.get("provider"), "as_of": h.get("as_of"), "truncated": h.get("truncated")}
            for h in holdings if h.get("ticker")][:10]

@app.route("/view/module_sector_rotation/trail")
@app.route("/view/rotation/trail")  # legacy slug (pre-Phase-2) — keep working
def view_rotation_trail():
    from revenuechaser.module_sector_rotation.report import export_rotation_trail
    def _d(key, default):
        raw = request.args.get(key)
        if not raw:
            return default
        raw = raw.split("?")[0].split("&")[0]  # tolerate stray cache-buster tokens
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return default
    start = _d("start", date.today() - timedelta(days=30))
    end = _d("end", date.today())
    f = export_rotation_trail(start, end)
    if f is None:
        return "No trail data", 404
    return send_from_directory(f.parent, f.name)


# ── API ──
@app.route("/api/sec_13f/<ticker>")
def api_sec13f(ticker: str):
    """Plotly figure for a ticker's SEC 13F total-ownership chart."""
    from revenuechaser.module_sec_13f.enrich import load_inputs
    from revenuechaser.module_sec_13f.report import build_chart_fig
    t = ticker.strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    from revenuechaser.module_sec_13f import store as sec13f_store
    from revenuechaser.module_sec_13f import engine as sec13f_engine
    periods = {q: v for q, v in sec13f_store.read_ticker(t).items()     # one ticker's rows, not the board file (#732)
               if q >= sec13f_engine.START_QUARTER}                     # #1442: the store reaches 2013, the board 2019
    if not periods:
        return jsonify({"ok": False, "error": "no series", "ticker": t}), 404
    enrich = load_inputs({t: periods}).get(t, {})       # the board's inputs (#375 F2): D01 closes, store only
    return jsonify({"ok": True, "ticker": t, "fig": build_chart_fig(t, periods, enrich)})


@app.route("/api/sec_13f/<ticker>/extras")
def api_sec13f_extras(ticker: str):
    """A ticker's 13F lines beside the long book, for the row's detail (#1447, #1450): its option holders and its
    issuer's convertible notes, each in its newest quarter. 400 for a ticker ``_valid_ticker`` refuses."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import (lobbying_view, options_view, owners_view, prn_view, short_pressure_view,
                                                     swaps_view)
    t = ticker.strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    data = ownership.sec13f_ticker_extras(t)
    return jsonify({"ok": True, "ticker": t, "options": options_view(data["options"]), "prn": prn_view(data["prn"]),
                    "owners": owners_view(data.get("owners") or []),
                    "pressure": short_pressure_view(ownership.short_pressure(t)),
                    "swaps": swaps_view(data.get("swaps") or []),
                    "lobbying": lobbying_view(ownership.lobbying(t), whole=ownership.lobbying_whole_quarters())})


@app.route("/api/sec_13f/reported_by")
def api_sec13f_reported_by():
    """The 13F Investors view's "reported by another manager" card (#1449): the newest quarter's combination reports
    and cover-page manager lists, filers or managers whose name holds ``q``."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import reported_by_view
    q = (request.args.get("q") or "").strip()[:80]
    return jsonify({"ok": True, **reported_by_view(ownership.sec13f_reported_by(q))})


@app.route("/api/sec_13f/reveals")
def api_sec13f_reveals():
    """The 13F Investors view's late reveals (#1450): new-holdings amendments filed after the deadline by a filer
    that had left holdings out in confidence, newest first, at most 20."""
    from revenuechaser.core import ownership
    return jsonify({"ok": True, "reveals": ownership.sec13f_late_reveals(20)})


@app.route("/api/sec_13f/congress")
def api_sec13f_congress():
    """The 13F Congress view (#1864): the trades members of Congress reported in the last year, newest filing first, each
    with the share's move since and SPY's (#3268, which v2 shows). 503 when the store cannot be read."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import congress_view
    from revenuechaser.module_sec_13f.v2_split import congress_returns
    rows = ownership.congress_reports()
    if rows is None:
        return jsonify({"ok": False, "error": "store unreadable"}), 503
    view = congress_view(rows)
    returns = _memo_whole("module_sec_13f_congress", view["rows"], lambda: congress_returns(view["rows"]), lambda a: a["priced_to"] is not None)
    return jsonify({"ok": True, "days": ownership.CONGRESS_DAYS, **view, **returns})


@app.route("/api/sec_13f/insiders")
def api_sec13f_insiders():
    """The insiders' trades of all names we keep, from the Form 4 filings of the last month (#3259; v2's Insiders tab): the
    buys and sales on the open market, or with ``?trades=all`` the grants, exercises and the rest too. Re-used while no data
    file changed; 503 when the store cannot be read."""
    from datetime import timedelta
    from revenuechaser.core import calendar, ownership
    from revenuechaser.module_sec_13f.v2_split import INSIDER_DAYS, insiders_view
    every, today = request.args.get("trades") == "all", calendar.today_ny()

    def checked(view):                                  # an unread prices store leaves every price unchecked: not kept
        sided = [r for r in view["rows"] if r["side"]]
        return not sided or any(ownership.PRICE_UNCHECKED not in r["notes"] for r in sided)
    try:
        view = _memo_whole("module_sec_13f_insiders" + "_all" * every, today, lambda: insiders_view(ownership.insider_trades_filed(
            today - timedelta(days=INSIDER_DAYS), 0, today, sided=not every, checked=False)), checked)
    except Exception as exc:  # noqa: BLE001 - the tab says so, never "no trades"
        logger.warning("insider trades of all names unreadable: %s: %s", type(exc).__name__, exc)
        return jsonify({"ok": False, "error": "store unreadable"}), 503
    return jsonify({"ok": True, **view})


@app.route("/api/sec_13f/types/<tag>")
def api_sec13f_types(tag: str):
    """Plotly figure and note for one investor type's top 13F holdings per quarter (#760). 404 for a type the board
    does not offer; a type with no rows answers ``fig`` None and a note that says so."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import build_flow_fig, build_sector_fig, build_type_fig
    labels = dict(ownership.SEC13F_TYPES)
    t = (tag or "").strip().lower()
    if t not in labels:
        return jsonify({"ok": False, "error": "unknown investor type"}), 404
    arriving = ownership.sec13f_open_periods()
    fig, note = build_type_fig(labels[t], ownership.sec13f_type_holdings(t), arriving)
    # #788 A1/A4 (plan step 12): the type's sector exposure and its dollars bought and sold, None before the
    # ownership build that adds those tables.
    return jsonify({"ok": True, "tag": t, "label": labels[t], "fig": fig, "note": note,
                    "sector_fig": build_sector_fig(labels[t], ownership.sec13f_type_sector(t), arriving),
                    "flow_fig": build_flow_fig(labels[t], ownership.sec13f_type_flow(t), arriving)})


@app.route("/api/sec_13f/filers")
def api_sec13f_filers():
    """The 13F Investors view's filer picker (#928): filers whose name holds ``q`` (two characters or more) or whose
    CIK it is, largest book first, at most 20."""
    from revenuechaser.core import ownership
    q = (request.args.get("q") or "").strip()[:80]
    rows = ownership.sec13f_filer_search(q) if len(q) >= 2 else []
    return jsonify({"ok": True, "filers": [{"cik": r["cik"], "name": r.get("filer_name"), "value": r.get("value"),
                                            "names": r.get("names"), "period": r.get("period")} for r in rows]})


@app.route("/api/sec_13f/filers/<cik>")
def api_sec13f_filer(cik: str):
    """One filer for the 13F Investors view (#928, #779): its holdings over the last ``quarters`` quarters (12, 20
    or ``all``) as a Plotly figure, its newest settled quarter's holdings, its style row and its UW tags. 400 for a
    CIK that is not 1 to 10 digits, 404 for a filer the store does not hold."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import FILER_WINDOW, build_filer_fig, filer_holdings_view
    c = (cik or "").strip()
    if not (c.isdigit() and 1 <= len(c) <= 10):
        return jsonify({"ok": False, "error": "bad cik"}), 400
    span = request.args.get("quarters", "")
    quarters = None if span == "all" else (int(span) if span in ("12", "20") else FILER_WINDOW)
    data = ownership.sec13f_filer(c)
    if not data["holdings"] and not data["style"]:
        return jsonify({"ok": False, "error": "no such filer", "cik": c}), 404
    name = (data["style"] or {}).get("filer_name") or f"CIK {c.lstrip('0')}"
    arriving = ownership.sec13f_open_periods()
    fig, note = build_filer_fig(name, data["holdings"], arriving, quarters)
    period, holdings = filer_holdings_view(data["holdings"], arriving, ownership.splits_between, data.get("corrected") or ())
    return jsonify({"ok": True, "cik": c, "name": name, "fig": fig, "note": note, "period": period,
                    "holdings": holdings, "style": data["style"], "tags": data["tags"]})


@app.route("/api/sec_13f/v2/filers/<cik>")
def api_sec13f_v2_filer(cik: str):
    """``api_sec13f_filer`` for v2: the same answer, with the figure's numbers (``series``) in place of the figure."""
    from revenuechaser.module_sec_13f.v2_split import lines_of
    answer = api_sec13f_filer(cik)
    if isinstance(answer, tuple):               # an error and its status
        return answer
    body = answer.get_json()
    return jsonify({**{k: v for k, v in body.items() if k != "fig"}, "series": lines_of(body["fig"])})


@app.route("/api/sec_13f/v2/state")
def api_sec13f_v2_state():
    """Whether v2's 13F rows are the live ones. ``stamp`` is the live ownership build and day (the rows carry theirs in
    ``head.stamp``, None when they are of no known build; None here when there is no store to ask). ``drawing`` is True while a draw of the board runs."""
    from revenuechaser.module_sec_13f import store as sec13f_store
    from revenuechaser.module_sec_13f.v2_split import stamp_id
    return jsonify({"ok": True, "stamp": stamp_id(sec13f_store.source_stamp()),
                    "drawing": _SEC13F_RERENDER.locked() or jobs.has_active(("module_sec_13f",))})


@app.route("/api/sec_13f/etfs")
def api_sec13f_etfs():
    """The 13F ETFs view's picker (#1441): spine ETFs that file N-PORT whose ticker or name holds ``q``, at most 20."""
    from revenuechaser.core import ownership
    q = (request.args.get("q") or "").strip()[:80]
    rows = ownership.nport_etf_search(q) if q else []
    return jsonify({"ok": True, "etfs": [{"ticker": r["ticker"], "name": r.get("name"), "aum": r.get("aum")}
                                         for r in rows]})


@app.route("/api/sec_13f/etfs/<etf>")
def api_sec13f_etf(etf: str):
    """One ETF for the 13F ETFs view (#1441): its held N-PORT quarters and, for ``quarter`` (else the newest), its
    stock holdings with the change against the quarter before and what it sold out of. 400 for a ticker
    ``_valid_ticker`` refuses, 404 for an ETF with no N-PORT quarter stored."""
    from revenuechaser.core import ownership
    from revenuechaser.module_sec_13f.report import etf_holdings_view
    e = (etf or "").strip().upper()
    if not _valid_ticker(e):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    data = ownership.nport_etf(e, (request.args.get("quarter") or "").strip().lower() or None)
    if not data["quarters"]:
        return jsonify({"ok": False, "error": "no N-PORT holdings", "etf": e}), 404
    hit = next((r for r in ownership.nport_etf_search(e, limit=1) if r["ticker"] == e), None)
    return jsonify({"ok": True, "etf": e, "name": (hit or {}).get("name"), "quarters": data["quarters"],
                    "quarter": data["quarter"], "prev_quarter": data.get("prev_quarter"),
                    "view": etf_holdings_view(data["rows"], data["prev_rows"] if data.get("prev_quarter") else None,
                                              splits_between=ownership.splits_between)})


@app.route("/api/watchlist/<kind>/toggle/<ticker>", methods=["POST"])
def api_watchlist_kind_toggle(kind: str, ticker: str):
    """Put ``ticker`` on the ``option`` or ``stock`` watch list, or take it off (PR 4, D2). The board that sent the
    click (its ``X-RC-Panel``) is the row's ``added_by`` and the history row's ``by``. 404 for another list, 400 for a
    ticker ``_valid_ticker`` refuses; nothing is written for either."""
    from revenuechaser.rcdata import ops
    if kind not in ops.WATCH_KINDS:
        return jsonify({"ok": False, "error": f"unknown watch list {kind!r}"}), 404
    t = (ticker or "").strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    from revenuechaser.module_watchlists import store
    on = store.job_toggle(kind, t, by=_requested_by())
    return jsonify({"ok": True, "list": kind, "ticker": t, "on": on})


@app.route("/api/watchlist/<kind>/add/<ticker>", methods=["POST"])
def api_watchlist_add(kind: str, ticker: str):
    """Put ``ticker`` on one watch list (the Add box Settings' watch-list cards had until 13 Nov 2026): ``{ok, list, ticker, added}``, where ``added`` is
    false when it was there already (nothing is written then). Never removes, so an Add typed for a name someone else
    just added cannot take it off, as the toggle would. 404 / 400 as the toggle."""
    from revenuechaser.rcdata import ops
    if kind not in ops.WATCH_KINDS:
        return jsonify({"ok": False, "error": f"unknown watch list {kind!r}"}), 404
    t = (ticker or "").strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    from revenuechaser.module_watchlists import store
    try:
        added = store.job_set(kind, t, True, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "list": kind, "ticker": t, "added": added})


@app.route("/api/activity/boards")
def api_activity_boards():
    """The grouping by board (app/activity.py): each board with the scheduled jobs that feed it, worked out
    from the code. Read by homeops for the Grafana boards rc-activity and rc-logs. It counts no runs: a job's name
    does not say which board it was pressed on, and the count that stood here was wrong for nine in ten (#3071)."""
    from . import activity
    return jsonify({"ok": True, **activity.job_boards()})


@app.route("/api/watchlist/<kind>/remove/<ticker>", methods=["POST"])
def api_watchlist_remove(kind: str, ticker: str):
    """Take ``ticker`` off one watch list (the Remove Settings' watch-list cards had until 13 Nov 2026): ``{ok, list, ticker, removed}``, where
    ``removed`` is false when it was not there (nothing is written then). Never adds, so a Remove pressed on a stale
    page cannot put back a name removed elsewhere. 404 / 400 / 403 as the toggle."""
    from revenuechaser.rcdata import ops
    if kind not in ops.WATCH_KINDS:
        return jsonify({"ok": False, "error": f"unknown watch list {kind!r}"}), 404
    t = (ticker or "").strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    from revenuechaser.module_watchlists import store
    try:
        removed = store.job_set(kind, t, False, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "list": kind, "ticker": t, "removed": removed})


@app.route("/api/watchlists")
def api_watchlists():
    """Every watch list a board's "add to list" menu offers: ``{ok, option: [...], stock: [...], lists: [...]}``.
    ``option`` / ``stock`` are the two job lists' tickers, as before; ``lists`` is ``module_watchlists.menu.lists``
    (avo's own lists first, then the two job lists), each with the US tickers on it.
    The read itself never creates ``ops.sqlite`` (the read log's minute flush may, as for every rcdata read)."""
    from revenuechaser.module_watchlists import menu
    from revenuechaser.rcdata import read
    lists = read.watchlists()
    return jsonify({"ok": True, **{k: [r["ticker"] for r in rows] for k, rows in lists.items()},
                    "lists": menu.lists()})


@app.route("/api/watchlists/<list_id>/tick/<ticker>", methods=["POST"])
def api_watchlists_tick(list_id: str, ticker: str):
    """The "add to list" menu's write (#786 step 5): ``{"on": true}`` puts ``ticker`` on ``list_id``, ``false``
    takes it off. ``{ok, list_id, ticker, on}``. Works for avo's own lists and the two job lists alike
    (``module_watchlists.menu``); 400 for a bad ticker, a missing ``on`` or a ticker the spine cannot place,
    404 for an unknown list. The board that sent it (``X-RC-Panel``) is the row's ``added_by``."""
    from revenuechaser.module_watchlists import board as wl_board
    from revenuechaser.module_watchlists import menu, store
    t = (ticker or "").strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    on = _wl_body().get("on")
    if not isinstance(on, bool):
        return jsonify({"ok": False, "error": "on must be true or false"}), 400
    if not wl_board.job_kind(list_id) and store.get_list(list_id) is None:
        return jsonify({"ok": False, "error": "no such watch list"}), 404
    try:
        now = menu.set_on(list_id, t, on, by=_requested_by())
    except (menu.MenuError, store.WatchlistError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "list_id": list_id, "ticker": t, "on": now})


@app.route("/api/watchlist/toggle/<ticker>", methods=["POST"])
def api_watchlist_toggle(ticker: str):
    """The pre-PR 4 route: toggles the stock watch list (the LEAPS pin's list). Answers ``in_watchlist`` as before."""
    from revenuechaser.core import rawstore
    t = (ticker or "").strip().upper()
    if not _valid_ticker(t):
        return jsonify({"ok": False, "error": "bad ticker"}), 400
    in_watchlist = rawstore.toggle_watchlist(t, by=_requested_by())     # this ticker only, one transaction
    return jsonify({"ok": True, "ticker": t, "in_watchlist": in_watchlist})


# ── The Watch lists board's own writes (#786) ──────────────────────────────────────────────────────────────────
# Every one is a store-only write of one list, one section or one symbol: no provider call, no job, no network.
# The answer carries the list's whole payload again, so the page redraws from what was actually stored rather
# than from what it hoped would be stored. ``X-RC-Panel`` is required by ``_local_only`` as for every POST.

def _wl_body() -> dict:
    """The POSTed JSON object, or an empty one. A body that is not an object reads as empty, never as an error."""
    found = request.get_json(silent=True)
    return found if isinstance(found, dict) else {}


def _wl_payload(list_id: str):
    """``{ok, payload}`` for ``list_id`` after a write; 404 when the list is gone."""
    from revenuechaser.module_watchlists import board as wl_board
    data = wl_board.payload(list_id)
    if data is None or data["list"]["id"] != list_id:
        return jsonify({"ok": False, "error": "no such watch list"}), 404
    return jsonify({"ok": True, "payload": data})


def _wl_job_kind(list_id: str) -> str | None:
    """``option`` or ``stock`` when ``list_id`` is one of the two lists the jobs read, shown on the Watch lists
    board beside avo's own (``module_watchlists.board.JOB_LISTS``); None for one of his lists."""
    from revenuechaser.module_watchlists import board as wl_board
    return wl_board.job_kind(list_id)


def _wl_job_ticker(symbol: str) -> str | None:
    """The ticker a job list stores for what the add box sent (``NASDAQ:NVDA`` or ``NVDA``), or None when it is
    not a plain ticker: the jobs ask the providers by ticker, so a spread or a series has no place there."""
    from revenuechaser.module_watchlists import symbols
    ticker = symbols.split(symbol)[1]
    return ticker if _valid_ticker(ticker) else None


def _wl_text(body: dict, field: str, *, required: bool = True) -> tuple[str | None, str | None]:
    value = body.get(field)
    if value is None:
        return (None, f"{field} is required") if required else (None, None)
    if not isinstance(value, str):
        return None, f"{field} must be text"
    text = value.strip()
    if required and not text:
        return None, f"{field} cannot be empty"
    return text, None


@app.route("/api/watchlists/search")
def api_watchlists_search():
    """The add box's suggestions for ``?q=``: the spine's names whose ticker or name matches, best first."""
    from revenuechaser.module_watchlists import board as wl_board
    q = (request.args.get("q") or "").strip()
    return jsonify({"ok": True, "q": q, "rows": wl_board.search(q)})


@app.route("/api/watchlists/new", methods=["POST"])
def api_watchlists_new():
    """Make a list. ``{ok, list_id}``; 400 for an empty name or one already taken."""
    from revenuechaser.module_watchlists import store
    name, error = _wl_text(_wl_body(), "name")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    try:
        list_id = store.create_list(name, description=(_wl_body().get("description") or ""),
                                    by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "list_id": list_id})


@app.route("/api/watchlists/<list_id>", methods=["POST"])
def api_watchlists_update(list_id: str):
    """Rename a list or give it a description. Only what the body names changes."""
    from revenuechaser.module_watchlists import store
    body = _wl_body()
    name, error = _wl_text(body, "name", required=False)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    description = body.get("description")
    if description is not None and not isinstance(description, str):
        return jsonify({"ok": False, "error": "description must be text"}), 400
    if _wl_job_kind(list_id):
        return jsonify({"ok": False, "error": "a job list keeps its name"}), 400
    try:
        store.update_list(list_id, name=name, description=description, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/jobs/seed", methods=["POST"])
def api_watchlists_jobs_seed():
    """Make the lists the jobs read, once; a second call only compares. The option and stock lists from the old
    ``ops.sqlite`` rows (plan v5 step 7g), the Sector Rotation map and its industry layer from the code's seed
    (step 7b), the News list from its seed (avo, 18 Nov 2026). ``{ok, option: {created, ops, list, same}, stock: {...},
    map: {created, seed, list, same}, industry: {...}, news: {created, seed, list}}``."""
    from revenuechaser.module_watchlists import store
    by = _requested_by()
    return jsonify({"ok": True, **store.seed_job_lists(by=by), **store.seed_map_lists(by=by),
                    **store.seed_news_lists(by=by)})


@app.route("/api/watchlists/<list_id>/delete", methods=["POST"])
def api_watchlists_delete(list_id: str):
    """Delete a list, its sections and its symbols. The change rows stay, so what it held is still readable."""
    from revenuechaser.module_watchlists import store
    try:
        removed = store.delete_list(list_id, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not removed:
        return jsonify({"ok": False, "error": "no such watch list"}), 404
    return jsonify({"ok": True, "list_id": list_id, "deleted": True})


@app.route("/api/watchlists/<list_id>/export.txt")
def api_watchlists_export(list_id: str):
    """The list in TradingView's own one-line format, the spelling it came in with."""
    from revenuechaser.module_watchlists import importer, store
    if store.get_list(list_id) is None:
        return "no such watch list", 404, {"Content-Type": "text/plain; charset=utf-8"}
    text = importer.export_list(list_id)
    # The id is a slug by construction, but the header is built from a path parameter: keep only what a file name
    # may hold, so no quote or newline of a crafted link can reach the response header.
    safe = re.sub(r"[^A-Za-z0-9._-]", "", list_id)[:60] or "watchlist"
    return Response(text, mimetype="text/plain; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{safe}.txt"'})


@app.route("/api/watchlists/<list_id>/columns/<tab>")
def api_watchlists_columns(list_id: str, tab: str):
    """One derived tab's numbers for a list (#786 step 4b): ``{ok, tab, values}``, keyed by symbol.

    Not in the board's first payload: Performance, Risk and Technicals read five years of bars, which a board
    opened on Price would pay for without showing. The page asks the first time the tab is opened. 404 for an
    unknown list or a tab that is not derived from the bars.
    """
    from revenuechaser.module_watchlists import board as wl_board
    from revenuechaser.rcdata import read
    try:
        found = wl_board.columns(list_id, tab)
    except read.JobListUnreadable as exc:     # the option set view's list: an error, never an empty set
        return jsonify({"ok": False, "error": str(exc)[:300]}), 503
    if found is None:
        return jsonify({"ok": False, "error": "unknown watch list or tab"}), 404
    return jsonify({"ok": True, **found})


@app.route("/api/watchlists/<list_id>/board")
def api_watchlists_board(list_id: str):
    """One list's whole board as JSON, for the v2 Watch lists screen: ``{ok, payload, columns}``.

    ``payload`` is the one the v1 page draws (``module_watchlists.board.payload``): an unknown ``list_id`` opens
    the first list and says so in ``payload.asked``, as ``?list=`` does on v1. ``columns`` is the board's own
    column table per tab, ``[key, label, unit, kind]``, so v2 never keeps a second copy of it. Read only.
    """
    from revenuechaser.module_watchlists import board as wl_board
    from revenuechaser.rcdata import read
    try:     # re-used while no data file changed, as the v1 page is (a cold payload is ~2 s on homesrv)
        data = _memo_render("module_watchlists_v2", list_id, lambda: wl_board.payload(list_id))
    except read.JobListUnreadable as exc:     # the option set view's list: an error, never an empty set
        return jsonify({"ok": False, "error": str(exc)[:300]}), 503
    if data is None:
        return jsonify({"ok": False, "error": "no watch list yet"}), 404
    return jsonify({"ok": True, "payload": data,
                    "columns": {tab: [list(c) for c in cols] for tab, cols in wl_board.COLUMNS.items()}})


@app.route("/api/watchlists/<list_id>/symbol/add", methods=["POST"])
def api_watchlists_symbol_add(list_id: str):
    """Put one symbol on a list, in the section the body names. A symbol already there is no error and no write."""
    from revenuechaser.module_watchlists import store
    body = _wl_body()
    symbol, error = _wl_text(body, "symbol")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    section_id, section_error = _wl_text(body, "section_id", required=False)
    if section_error:
        return jsonify({"ok": False, "error": section_error}), 400
    kind = _wl_job_kind(list_id)
    if kind:                               # one of the two lists the jobs read: a board button's write
        ticker = _wl_job_ticker(symbol)
        if not ticker:
            return jsonify({"ok": False, "error": "a job list takes a plain ticker"}), 400
        try:
            store.job_set(kind, ticker, True, by=_requested_by())
        except store.WatchlistError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return _wl_payload(list_id)
    from revenuechaser.module_watchlists import menu
    try:
        # A ticker typed or picked without its exchange is stored in the spine's spelling, or refused (plan v6 5b).
        symbol = menu.resolve(symbol)
        store.add_symbol(list_id, symbol, section_id=section_id or store.DEFAULT_SECTION, by=_requested_by())
    except (menu.MenuError, store.WatchlistError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/symbol/remove", methods=["POST"])
def api_watchlists_symbol_remove(list_id: str):
    """Take one symbol off a list. A symbol that was not there is no error and no write."""
    from revenuechaser.module_watchlists import store
    symbol, error = _wl_text(_wl_body(), "symbol")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    kind = _wl_job_kind(list_id)
    if kind:
        ticker = _wl_job_ticker(symbol)
        try:
            if ticker:
                store.job_set(kind, ticker, False, by=_requested_by())
        except store.WatchlistError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return _wl_payload(list_id)
    try:
        store.remove_symbol(list_id, symbol, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/symbol/note", methods=["POST"])
def api_watchlists_symbol_note(list_id: str):
    """Write one symbol's note: a map list's hand-written short name (plan v5 step 7b). Empty clears it."""
    from revenuechaser.module_watchlists import store
    body = _wl_body()
    symbol, error = _wl_text(body, "symbol")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        return jsonify({"ok": False, "error": "note must be text"}), 400
    try:
        store.set_note(list_id, symbol, note, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/symbol/move", methods=["POST"])
def api_watchlists_symbol_move(list_id: str):
    """A dropped row: the symbol's section, then the section's new order (``order``, symbols by name)."""
    from revenuechaser.module_watchlists import store
    body = _wl_body()
    symbol, error = _wl_text(body, "symbol")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    section_id, section_error = _wl_text(body, "section_id")
    if section_error:
        return jsonify({"ok": False, "error": section_error}), 400
    order = body.get("order") or []
    if not isinstance(order, list) or any(not isinstance(s, str) for s in order):
        return jsonify({"ok": False, "error": "order must be a list of symbols"}), 400
    try:
        store.move_symbol(list_id, symbol, section_id=section_id, order=order, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/section/add", methods=["POST"])
def api_watchlists_section_add(list_id: str):
    """Add a heading at the end of the list. A heading the list already has returns that one, with no write."""
    from revenuechaser.module_watchlists import store
    name, error = _wl_text(_wl_body(), "name")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    try:
        store.add_section(list_id, name, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/section/rename", methods=["POST"])
def api_watchlists_section_rename(list_id: str):
    """Re-word one heading. Its id and its symbols do not move."""
    from revenuechaser.module_watchlists import store
    body = _wl_body()
    section_id, error = _wl_text(body, "section_id")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    name, name_error = _wl_text(body, "name")
    if name_error:
        return jsonify({"ok": False, "error": name_error}), 400
    try:
        store.rename_section(list_id, section_id, name, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/section/delete", methods=["POST"])
def api_watchlists_section_delete(list_id: str):
    """Remove one heading; its symbols move to the first remaining section. The last section cannot go."""
    from revenuechaser.module_watchlists import store
    section_id, error = _wl_text(_wl_body(), "section_id")
    if error:
        return jsonify({"ok": False, "error": error}), 400
    try:
        store.delete_section(list_id, section_id, by=_requested_by())
    except store.WatchlistError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _wl_payload(list_id)


@app.route("/api/watchlists/<list_id>/sections/order", methods=["POST"])
def api_watchlists_sections_order(list_id: str):
    """A dropped heading: the list's sections in their new order (``order``, section ids)."""
    from revenuechaser.module_watchlists import store
    order = _wl_body().get("order") or []
    if not isinstance(order, list) or any(not isinstance(s, str) for s in order):
        return jsonify({"ok": False, "error": "order must be a list of section ids"}), 400
    if store.get_list(list_id) is None:
        return jsonify({"ok": False, "error": "no such watch list"}), 404
    store.reorder_sections(list_id, order, by=_requested_by())
    return _wl_payload(list_id)


@app.route("/manifest.json")
def manifest():
    """PWA manifest — installs RevenueChaser as the 'REVENUE CHASER' app window."""
    return jsonify({
        "name": "REVENUE CHASER - ONLY THE GOOD ONES",
        "short_name": "REVENUE CHASER",
        "start_url": "/",
        "display": "standalone",
        "background_color": reporting_common.THEME_TOKENS["dark"]["bg"],
        "theme_color": reporting_common.THEME_TOKENS["dark"]["bg"],
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    })


def _is_revenuechaser(port: int) -> bool:
    """True when the program listening on ``port`` is a RevenueChaser dashboard.

    Asks it for ``/manifest.json`` (every dashboard serves one) and checks the
    app name. Anything else — another program, no answer — is not ours.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/manifest.json", timeout=2) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - not answering like a dashboard = not ours
        return False
    return str(data.get("short_name") or "").upper() == "REVENUE CHASER"


class PortInUseError(RuntimeError):
    pass


def _kill_stale_server(port: int) -> None:
    """Kill a stale RevenueChaser dashboard still listening on ``port``.

    A stale server keeps serving cached templates (``debug=False``), so every
    restart must clear it first. It only ever kills a process that answers as a
    RevenueChaser dashboard (``_is_revenuechaser``); if some other program owns
    the port it raises ``PortInUseError`` instead of killing it. Reads the
    listener from ``lsof -ti`` — no psutil dependency.
    """
    try:
        out = subprocess.check_output(
            ["lsof", "-ti", f"tcp:{port}"], text=True, errors="ignore")
        pids = {int(pid) for pid in out.split() if pid.isdigit()}
    except (subprocess.CalledProcessError, OSError):
        return  # no listener found (or tool missing) — nothing to do

    pids.discard(os.getpid())
    if not pids:
        return
    if not _is_revenuechaser(port):
        raise PortInUseError(
            f"Port {port} is used by another program (PID {', '.join(map(str, sorted(pids)))}); "
            f"it is not a RevenueChaser dashboard, so it was left running. Stop it or "
            f"start the dashboard on another port.")

    for pid in pids:
        if pid == os.getpid():
            continue  # never kill ourselves
        try:
            os.kill(pid, _signal.SIGKILL)
            logger.info("Killed stale dashboard server PID %s (port %s)", pid, port)
        except OSError:
            pass


def main(port: int = 8000, open_browser: bool = True):
    # Clear any stale server still listening on the port so the fresh process
    # starts with current templates (Flask caches templates when debug=False).
    try:
        _kill_stale_server(port)
    except PortInUseError as exc:
        logger.error("%s", exc)
        print(f"\n  {exc}\n", file=sys.stderr)
        raise SystemExit(2) from exc
    if open_browser:
        webbrowser.open(f"http://localhost:{port}")
    threading.Thread(target=column_fill.watch, daemon=True, name="column-fill").start()
    board_record.commit()        # asked now and kept: a deploy moves the checkout before it restarts the app
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
