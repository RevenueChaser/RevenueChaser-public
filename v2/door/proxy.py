"""The door's proxy: the route table, the four classes, and the one function that authorises a request.

Run plan row 7 (#1317, epic #1238). The dashboard on port 8000 keeps the DuckDB writer and the job queue; v2 adds
no second writer, so every press a v2 screen makes is the dashboard's own route, reached through here.

**Why a table and not decorators.** The design plan's Grok round 1 called an unguarded proxy the one blocker of
this step (`revenuechaser_v2_plan.md` §9 item 1): a door that mints ``X-RC-Panel`` itself defeats the dashboard's
own cross-site check, because that check reads only the request it received. So the rules live in :func:`decide`,
which takes a method, a path and the request's headers and answers with a :class:`Decision`. One function, with no
HTTP object in its signature:

* it is the one place to read when asking what the door lets through;
* route authorisation is the class of logic this repository requires a **mutation check** for, and a mutation
  check needs a named function to mutate;
* ``app.py`` holds no rule of its own, so a rule cannot be changed by moving a decorator.

**Four classes, and what each one means.**

``READ``
    Forwarded with no login. A Read route may not change anything, which
    ``v2/tests/test_door_proxy.py`` holds to by reading the patterns themselves.
``PRIVATE``
    A read of the owner's own data (#1818, #1819): forwarded only with a ``Tailscale-User-Login``, and only when the browser
    does not say the request came from another page. **Which** login may read it is the dashboard's rule, not the door's.
``WRITE``
    Forwarded only with a ``Tailscale-User-Login`` and the caller's ``X-RC-Panel``, and only when the browser does
    not say the request came from another page. Logged, always, allowed or refused.
``GUARDED``
    Refused 403 and never forwarded, whatever headers it carries: the builder timer, the Value Chain sync and a
    watch-list delete are avo's own presses, and the run plan says a thread never makes them
    (`revenuechaser_v2_run_plan.md`, "What a thread never does on its own in any step"). They are **in** the table
    rather than left out of it on purpose: a route that is merely absent is a 404 today and one table edit away
    from being open, while a route classified ``GUARDED`` has to be reclassified by hand to open.

**Why the forwarded path is rebuilt.** The caller's path string is matched against a pattern and the upstream path
is then assembled from that pattern and the segments it captured, each of which must be one plain segment. A path
the table does not name cannot be forwarded, and neither can a traversal dressed up as a segment.

**Why the upstream must be loopback.** The dashboard is on the same box, on the host network. A door that would
forward to any host an environment variable named is a relay for anything that can reach the tailnet, so
:func:`upstream_base` refuses one, and that refusal is at the first request rather than silently at deploy time.

**Why stdlib ``urllib`` and not ``httpx``.** The image installs ``v2/door/requirements.txt`` alone, and a proxy of
a handful of small loopback calls needs nothing a third dependency would bring. The routes here are declared with
``def`` and so run in FastAPI's threadpool, where a blocking call with a timeout is correct.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import Enum

from revenuechaser.v2.door import config


class RouteClass(str, Enum):
    """What the door does with a route. ``str`` so it serialises into the write log as its own word."""

    READ = "read"
    PRIVATE = "private"
    WRITE = "write"
    GUARDED = "guarded"


@dataclass(frozen=True)
class Route:
    """One upstream path, its class, and the methods it answers.

    ``pattern`` is the dashboard's own path with ``{name}`` for a single segment. A ``GUARDED`` route answers both
    methods, so pressing it with a ``GET`` is a refusal and not a 405 that hints the route might work another way.
    """

    pattern: str
    klass: RouteClass

    @property
    def methods(self) -> frozenset[str]:
        if self.klass in (RouteClass.READ, RouteClass.PRIVATE):
            return frozenset({"GET", "HEAD"})
        if self.klass is RouteClass.WRITE:
            return frozenset({"POST"})
        return frozenset({"GET", "HEAD", "POST"})


def _read(*patterns: str) -> tuple[Route, ...]:
    return tuple(Route(p, RouteClass.READ) for p in patterns)


def _private(*patterns: str) -> tuple[Route, ...]:
    return tuple(Route(p, RouteClass.PRIVATE) for p in patterns)


def _write(*patterns: str) -> tuple[Route, ...]:
    return tuple(Route(p, RouteClass.WRITE) for p in patterns)


def _guarded(*patterns: str) -> tuple[Route, ...]:
    return tuple(Route(p, RouteClass.GUARDED) for p in patterns)


# The table. It is the allowlist: a path that matches nothing here is not proxied at all.
#
# What it covers is step 9's board, Settings, and nothing beyond it. The board presses of step 10 and the watch-list
# edits of the pilots are added by the PRs that need them, each one classified here first — which is the point of
# keeping the table in one file, away from the screens that call it.
ROUTES: tuple[Route, ...] = (
    # ── Read: what Settings shows ───────────────────────────────────────────────────────────────────────────────
    *_read(
        "/api/settings/status",
        "/api/settings/requests",
        "/api/settings/tickers",
        "/api/settings/lookup/{ticker}",
        "/api/settings/sample/{table}",
        "/api/settings/flow",
        "/api/settings/llm-writers",
        # #2190: the Database page's lower parts and the part under the Fetch/Health frame, from the flow cache.
        "/api/settings/needs",
        "/api/settings/board-inputs",
        "/api/settings/fetch-extras",
        "/api/settings/files",
        "/api/settings/control",
        "/api/source-test",      # #3290: Settings, Data sources; counts only
        # The need catalog as JSON. An ask of one need is not opened: the dashboard counts it in the request log.
        "/needs",
        "/api/build/queue",
        "/api/build/datasets",
        "/api/build/state",
        "/api/automations",
        "/api/jobs",
        "/api/job/{job_id}",
        "/api/idle",
        "/api/logs",
        "/api/runs",
        "/api/data_asof/{mod}",
        "/api/universe",
        "/api/watchlists",
        # avo, 12 Dec 2026 18:37 ("En sonunda RC V2 ye watchlist panosunu ekle"): the v2 Watch lists screen reads one
        # list's board, a tab's numbers, its TradingView export and the add box's suggestions.
        "/api/watchlists/{list_id}/board",
        "/api/watchlists/{list_id}/columns/{tab}",
        "/api/watchlists/{list_id}/export.txt",
        "/api/watchlists/search",
        # Live-funnel plan PR 5: Fundamentals' saved scan settings and their change history (named literally).
        "/api/settings/board/module_fundamentals",
        # avo, 13 Dec 2026 ("4B", RC-public #2187): a v2 screen's saved views. The dashboard keeps the screen
        # allowlist (`core/view_store.SCREENS`), so a new screen needs no line here.
        "/api/settings/views/{screen}",
        # avo's price alerts (#1238 step 17): armed and fired, from the ops store.
        "/api/settings/alerts",
        # SEC 13F (board move plan of 22 Dec 2026, step 7): whether the board's rows are the live ones, what an opened
        # row shows beside its own numbers, and the lists of its Investors, ETFs and Congress tabs. All read the store;
        # v1's chart routes of the board stay out of the table.
        "/api/sec_13f/v2/state",
        "/api/sec_13f/{ticker}/extras",
        "/api/sec_13f/filers",
        "/api/sec_13f/v2/filers/{cik}",
        "/api/sec_13f/reported_by",
        "/api/sec_13f/reveals",
        "/api/sec_13f/etfs",
        "/api/sec_13f/etfs/{etf}",
        "/api/sec_13f/congress",
        "/api/sec_13f/insiders",
        # LEAPS (same plan, step 8): one session of the board, read live as v1's page is. The board has no job to start.
        "/api/leaps/v2",
        # Credit Report (same step): one weekly report as v1's page draws it, and the two debt sections. Both are live reads;
        # the job that reads the PDFs (`/run/credit_report`) has no row.
        "/api/credit-report/v2",
        "/api/credit-report/v2/debts",
        # Backtest (#2325): what a rule may be and every rule tried, or with ``?run=`` one result. RUN is a press, below.
        "/api/backtest/v2",
        # Two lists of companies (#3544, #3545): who stands on several screener boards, and option volatility against its year.
        "/api/on-boards/v2",
        "/api/volatility/v2",
        # Implied Probability (step 9): the stored chain of one ticker, fitted when it is asked for as on v1's page. Its
        # Fetch and Refresh do the same and write v1's one file, so the job has no row.
        "/api/oipd/v2",
        # Financials (step 12): the models of one ticker, computed when it is asked for, and the names of its Ticker box.
        # Its Fetch writes v1's one report file, so the job (`/run/quick`) has no row.
        "/api/financials/v2",
        "/api/financials/v2/names",
        # News (the same plan): the page as it opens, the names of its stock box, v1's own 2 s poll, and one stock's
        # stored headlines and earnings call. All read the store. The windowed reads (`/api/news/events`,
        # `/api/news/reading`) have no screen and no row; the board's Fetch and its passes belong to the timers.
        "/api/news/v2",
        "/api/news/v2/picker",
        "/api/news/headlines",
        "/api/news/ticker/{ticker}",
        "/api/news/call/{ticker}",
        # Sector Rotation (step 11): the newest stored snapshot as v1's Refresh reads it, its slow parts, the stock heatmap, what stands under
        # one fund, and the paths of the trail page. The board's Fetch writes snapshots and has no row.
        "/api/rotation/v2",
        "/api/rotation/v2/extras",
        "/api/rotation/v2/heatmap",
        "/api/rotation/v2/holdings",
        "/api/rotation/v2/trail",
        # SPX Gamma (step 13): v1's page of one stored day as data, and the days its calendar offers. Its Fetch is a press,
        # below; the history pull and v1's Refresh have no row.
        "/api/spxgamma/v2",
        "/api/spxgamma/v2/days",
        # Its single-stock view (#62): the stored gamma levels of one option watch name, and the names it offers.
        "/api/spxgamma/v2/stock",
        # Earnings Radar (step 14): the page v1's last Fetch wrote, as data. Its Fetch is a press, below.
        "/api/earnings/v2",
        "/api/earnings/v2/before-fetch",
        # Its panel's price path around one company's reports (C47), worked out from the stores when a name is opened.
        "/api/earnings/v2/around",
        # The ticker page (step 10): one company's stored facts from every board. A live read; it has no job.
        "/api/company/v2",
        # Welcome (step 15): the header and the cards of v1's page. The board's Fetch belongs to its timer and has no row.
        "/api/welcome/v2",
    ),
    # ── Private: the owner's own data, read with a login ────────────────────────────────────────────────────────
    # Portfolio (#1818): avo's positions as IBKR's last report has them. The job that asks IBKR has no row.
    # Implied Probability's "Fed & CPI" view (#1819): the stored market odds, whose permission is for avo's own research.
    *_private("/api/portfolio/v2", "/api/oipd/odds"),
    # ── Write: the presses Settings makes ───────────────────────────────────────────────────────────────────────
    # `/api/build/request/<path:dataset>` upstream takes a dataset of one or two segments ("spine/security"), so
    # both shapes are named rather than one wildcard: a wildcard would forward a depth the table never read.
    *_write(
        "/api/build/request/{dataset}",
        "/api/build/request/{dataset}/{part}",
        "/api/build/schedule/{dataset}/{action}",
        "/api/build/schedule/{dataset}/{part}/{action}",
        "/api/build/automation-ds/{dataset}",
        "/api/build/automation-ds/{dataset}/{part}",
        "/api/build/switch/{name}",
        "/api/job/{job_id}/cancel",
        "/api/automations/{name}/{action}",
        # avo D7 (10 Dec 2026, card "B: Önce v2'ye Refresh ekle"): the Fundamentals board's REFRESH press, v1's own
        # job route; v2 sends ``no_fetch=1`` (model-only, no network), as v1's "Refresh Tab" does.
        "/run/module_fundamentals",
        # The Swing Potential board's REFRESH, the same press (avo D7 carried over, #1834): v1's job key is `swing`.
        "/run/swing",
        # The Asymmetric Growth board's REFRESH, the same press again.
        "/run/module_asymmetric_growth",
        # "Get headlines" on the News board: one request to IBKR for the one stock named, v1's own press.
        "/run/news_ticker",
        # avo, 10 Dec 2026 23:06 ("Ben izin verdim"): v2's watch-list sheet puts a ticker on or takes it off one list,
        # the dashboard's own tick route.
        "/api/watchlists/{list_id}/tick/{ticker}",
        # avo, 12 Dec 2026 19:53 ("Ok devam, düzenlemeyi de ekle"): the v2 Watch lists board edits as v1's does — a new
        # list, its name and description, a symbol added, moved or given a note, a section added, renamed or
        # reordered. avo, 13 Dec 2026 00:24 ("V2 de herseyi yap, v1 i dondur"): v1 is frozen, so v2 also removes a
        # symbol, a section or a list, each behind a confirm on the board; the store records every removal in
        # `wl_change`, and still refuses to delete a list the jobs read or to empty one.
        "/api/watchlists/new",
        "/api/watchlists/{list_id}",
        "/api/watchlists/{list_id}/symbol/add",
        "/api/watchlists/{list_id}/symbol/note",
        "/api/watchlists/{list_id}/symbol/move",
        "/api/watchlists/{list_id}/section/add",
        "/api/watchlists/{list_id}/section/rename",
        "/api/watchlists/{list_id}/sections/order",
        "/api/watchlists/{list_id}/symbol/remove",
        "/api/watchlists/{list_id}/section/delete",
        "/api/watchlists/{list_id}/delete",
        # avo C-J (11 Dec 2026 13:26, "fundamentals spesific filtreleri de degistirebilmek istiyorum"): Save and
        # Defaults of the Fundamentals scan settings, effective at the next scan. Append-only in the ops store, so a
        # Save is undone by Defaults or by saving the old value; named for this one board, never `{board}`.
        "/api/settings/board/module_fundamentals/save",
        "/api/settings/board/module_fundamentals/reset",
        # avo, 12 Dec 2026 ("provider secilebilir halini", #1318): Save and Reset of the LLM writers. The dashboard
        # itself refuses a move to a paid writer without the forwarded Tailscale login and ``confirm_paid``.
        "/api/settings/llm-writers/save",
        "/api/settings/llm-writers/reset",
        # avo, 13 Dec 2026 ("4B", "8A", RC-public #2187): save or delete one saved view of a v2 screen. A view changes
        # no scan, job or model; the dashboard validates it and appends it to the ops store (history kept).
        "/api/settings/views/{screen}/save",
        "/api/settings/views/{screen}/delete",
        # avo's price alerts (#1238 step 17): set, arm again, delete. An alert starts no job and buys nothing; the
        # dashboard validates it and appends it to the ops store (history kept).
        "/api/settings/alerts/save",
        "/api/settings/alerts/arm",
        "/api/settings/alerts/delete",
        # avo, 13 Dec 2026 ("5A"): Value Chain's REFRESH. The dashboard route can only submit the model-only
        # re-render (`no_fetch`); `/run/module_value_chain`, which Fetches, stays Guarded below.
        "/run/module_value_chain/refresh",
        # Co-movement (board move plan of 22 Dec 2026, step 5): REFRESH and a press on one of its four controls. Both
        # dashboard routes only re-cluster stored prices; `/run/module_comovement`, which Fetches, is not in this table.
        "/run/module_comovement/refresh",
        "/run/module_comovement/variant/{view}/{benchmark}/{horizon}/{window}",
        # Relatedness' REFRESH (same plan, step 6): the dashboard route can only queue the store-only run.
        # `/run/module_relatedness` is the weekly Fetch, which may be paid: Guarded below.
        "/run/module_relatedness/refresh",
        # SEC 13F's REFRESH (same plan, step 7): v1's own job route. The job reads the store and asks no provider, so the
        # board has no Fetch to keep apart (`app/runners.build_sec13f`).
        "/run/module_sec_13f",
        # Lifecycle's REFRESH (#65): the board's one job. It reads the store, asks no provider and freezes nothing.
        "/run/module_lifecycle",
        "/run/module_chart_setups",      # the same kind of press (#68)
        # The Fetch of SPX Gamma for one day and of Earnings Radar for the picked days, v1's own job routes (parity with
        # v1, 24 Dec 2026). Both read the stores and call no provider; SPX Gamma's also asks the builder for its two datasets.
        # From v2 the dashboard refuses them while anything else runs (`app/dashboard._v2_fetch`); BODY_DAYS fixes the body.
        "/run/spxgamma",
        "/run/earnings",
        # The page the last Earnings Radar Fetch replaced stands again (avo, 25 Dec 2026, #2873). A job that moves two files.
        "/run/earnings/put-back",
        # RUN on the Backtest board (#2325; avo, 25 Dec 2026: "Hepsini kurmaya başla"): one rule on the past. The dashboard
        # checks it against its catalogue, runs it in a child process and adds one row to the board's own file.
        "/run/backtest",
        # "Recount folders" on Settings, v1's own press: a job that counts the files of the HDD folders. No provider, no
        # store file; the dashboard refuses a second press while one runs.
        "/run/storage-picture",
        # The IBKR gateway's login address, asked when "Log in" is pressed: a press, so only a known login gets it.
        "/api/settings/ibkr-login",
    ),
    # ── Guarded: avo's own presses, refused here and never forwarded ────────────────────────────────────────────
    *_guarded(
        "/api/build/timer",
        "/run/module_value_chain",
        "/run/module_relatedness",
        # The News passes that ask a language model, or X with avo's own login.
        "/run/news_reading",
        "/run/news_sentiment",
        "/run/news_x_follow",
        "/api/watchlist/{kind}/remove/{ticker}",
    ),
)

LOGIN_HEADER = "Tailscale-User-Login"
PANEL_HEADER = "X-RC-Panel"

#: The request headers that cross to the dashboard, and the only ones. A cookie, an ``Authorization`` or the
#: caller's ``Host`` never does: the dashboard must judge the caller by the caller's own identity headers, and
#: nothing the door forwards may carry a credential it was not given for this one press.
FORWARD_REQUEST_HEADERS = (PANEL_HEADER, LOGIN_HEADER, "Content-Type")

#: The response headers kept from the dashboard. Its own CSP and cache headers are the old shell's; the door
#: writes its own over every answer in ``app.py``.
FORWARD_RESPONSE_HEADERS = ("Content-Type",)

#: A captured segment: one path segment of the characters a dashboard id, ticker, dataset or job id uses. No
#: slash, no percent sign (so an encoded slash cannot smuggle a second segment), no dot pair.
_SEGMENT = re.compile(r"[A-Za-z0-9_:+-]+(?:\.[A-Za-z0-9_:+-]+)*\Z")

#: The loopback hosts the dashboard may be on. The door and the dashboard share the box and the host network.
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

#: What the browser says when a request came from a page of another site. ``same-site`` is in because another port
#: on the same host is ``same-site`` and is another application (#231, the dashboard's own ``_from_another_site``).
_ANOTHER_SITE = frozenset({"cross-site", "same-site"})

#: The body the proxy will carry upstream. Settings' presses are small JSON objects or empty; a larger body is a
#: sign of a caller the table was not written for, so it is refused rather than streamed.
MAX_BODY_BYTES = 64 * 1024

#: A route whose one body is fixed (#2176 L5). On these the dashboard reads any other body as a
#: Fetch (no ``no_fetch``) or a universe refresh, and v2 presses Refresh only.
ONLY_BODY = dict.fromkeys(("/run/module_fundamentals", "/run/swing", "/run/module_asymmetric_growth"), b"no_fetch=1")
FORM = "application/x-www-form-urlencoded"

#: The two Fetches carry days and nothing else: the field, and how many days it may name. So ``force`` (which stores a
#: past SPX Gamma day again) and Earnings Radar's open ``start``/``end`` range never cross.
BODY_DAYS = {"/run/spxgamma": ("date", 1), "/run/earnings": ("dates", 200)}
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z", re.ASCII)
#: Putting a page back names one kept page, as ``module_earnings_radar/kept.py`` names them.
_KEPT_PAGE = re.compile(rb"page=\d{8}T\d{12}Z\Z", re.ASCII)
BODY_PATTERN = {"/run/earnings/put-back": _KEPT_PAGE}


class UnsafeUpstream(RuntimeError):
    """``RC_DOOR_UPSTREAM`` names something that is not the dashboard on loopback."""


class UpstreamUnreachable(RuntimeError):
    """The dashboard did not answer. Its own 4xx and 5xx are answers and are passed through, not raised."""


@dataclass(frozen=True)
class Decision:
    """What the door does with this request, and why — the whole of the authorisation, as data.

    ``upstream_path`` is set only when ``allowed``: a refusal must not hand the caller a path it could not reach,
    and a guarded route must name none at all.
    """

    allowed: bool
    status: int
    klass: RouteClass | None
    reason: str
    upstream_path: str = ""


def classify(path: str) -> Route | None:
    """The route this path is, or ``None`` when the table does not name it.

    Matching is by segment against each pattern, and a captured segment must be one plain segment
    (:data:`_SEGMENT`). So ``/api/job/../../api/build/timer`` matches nothing, and neither does a path whose
    segment holds an encoded slash — the caller's string is never the forwarded string.
    """
    if not path.startswith("/") or path.startswith("//"):
        return None
    parts = path.split("/")[1:]
    for route in ROUTES:
        if _match(route.pattern, parts) is not None:
            return route
    return None


def _match(pattern: str, parts: list[str]) -> list[str] | None:
    """The captured segments of ``parts`` against ``pattern``, or ``None``."""
    expected = pattern.split("/")[1:]
    if len(expected) != len(parts):
        return None
    captured = []
    for want, got in zip(expected, parts):
        if want.startswith("{") and want.endswith("}"):
            if not _SEGMENT.match(got):
                return None
            captured.append(got)
        elif want != got:
            return None
    return captured


def _upstream_path(route: Route, path: str) -> str:
    """The path the door will press, assembled from the pattern and the segments it captured."""
    captured = _match(route.pattern, path.split("/")[1:])
    if captured is None:                                    # pragma: no cover - classify() matched already
        raise ValueError(path)
    out, taken = [], iter(captured)
    for want in route.pattern.split("/")[1:]:
        out.append(next(taken) if want.startswith("{") else want)
    return "/" + "/".join(out)


def decide(method: str, path: str, headers) -> Decision:
    """Whether this request crosses to the dashboard, and under which class.

    The order matters and is the order a reader would ask the questions in: is this route one we proxy at all; is
    it one we never press; is the method one it answers; and then, for a private read or a write, is the caller who
    they must be. Nothing here reads a body or a query string: a rule that depended on either would be a rule the dashboard
    should be making. The one exception, a route whose body is fixed, is :func:`body_allowed`.
    """
    got = _lower(headers)
    route = classify(path)
    if route is None:
        return Decision(False, 404, None, "not proxied: this path is not in the door's route table")
    if route.klass is RouteClass.GUARDED:
        return Decision(False, 403, RouteClass.GUARDED,
                        "guarded: this press is never made through the door")
    if method.upper() not in route.methods:
        return Decision(False, 405, route.klass,
                        f"{method.upper()} is not how {route.klass.value} routes are pressed")
    if route.klass is RouteClass.READ:
        return Decision(True, 200, RouteClass.READ, "read", _upstream_path(route, path))

    # A private read or a write, and from here on the caller has to prove who they are. The same three questions the
    # dashboard's own `_local_only` asks, asked here too, because the dashboard will see the door's request and not the
    # caller's.
    klass = route.klass
    if (got.get("sec-fetch-site") or "").lower() in _ANOTHER_SITE:
        return Decision(False, 403, klass, "cross-site: the browser says this came from another page")
    origin = (got.get("origin") or "").strip()
    if origin == "null":
        return Decision(False, 403, klass, "cross-site: a null Origin")
    if origin and not _allowed_origin(origin):
        return Decision(False, 403, klass, "cross-site: the Origin is not one of the door's hosts")
    if not (got.get(LOGIN_HEADER.lower()) or "").strip():
        return Decision(False, 403, klass, f"login required: no {LOGIN_HEADER}")
    if klass is RouteClass.PRIVATE:
        return Decision(True, 200, klass, "private", _upstream_path(route, path))
    if not (got.get(PANEL_HEADER.lower()) or "").strip():
        return Decision(False, 403, klass, f"panel header required: no {PANEL_HEADER}")
    return Decision(True, 200, RouteClass.WRITE, "write", _upstream_path(route, path))


def body_allowed(upstream_path: str, headers, body: bytes, query: str = "") -> bool:
    """Whether this press carries the body its route takes; a route without such a rule takes any body.

    The content type counts too: the dashboard reads ``no_fetch=1`` sent as plain text as an empty form.
    """
    only, days, pattern = (rule.get(upstream_path) for rule in (ONLY_BODY, BODY_DAYS, BODY_PATTERN))
    if only is None and days is None and pattern is None:
        return True
    got = _lower(headers)
    if (got.get("content-type") or "").partition(";")[0].strip().lower() != FORM:
        return False
    if only is not None:
        return body == only
    if pattern is not None:
        return not query and pattern.match(body) is not None
    # The dashboard keeps a Fetch from v2 off a busy store by this header's value, so no other value may cross.
    return (got.get(PANEL_HEADER.lower()) or "").strip() == "v2" and not query and _names_days(body, *days)


def _names_days(body: bytes, field: str, most: int) -> bool:
    """Whether the form is ``field`` alone, naming one to ``most`` days as ``YYYY-MM-DD`` with commas between them."""
    fields = urllib.parse.parse_qsl(body.decode("latin-1"), keep_blank_values=True)
    if len(fields) != 1 or fields[0][0] != field:
        return False
    named = fields[0][1].split(",")
    return len(named) <= most and all(_DAY.match(day) for day in named)


def _lower(headers) -> dict[str, str]:
    """The headers by lower-case name. HTTP header names are case-insensitive (RFC 9110); callers are not."""
    items = headers.items() if hasattr(headers, "items") else headers
    return {str(name).lower(): value for name, value in items}


def _allowed_origin(origin: str) -> bool:
    """True when the ``Origin``'s host is one the door answers for — the Host allowlist, read again here."""
    host = urllib.parse.urlsplit(origin).hostname or ""
    return host.lower() in {h.lower() for h in config.allowed_hosts()} or host.lower() in _LOOPBACK


def login_of(headers) -> str:
    """The caller's tailnet login, or ``""``. An identity, not a credential: it is logged, never forwarded on."""
    return (_lower(headers).get(LOGIN_HEADER.lower()) or "").strip()


def forwarded_headers(headers) -> dict[str, str]:
    """Exactly :data:`FORWARD_REQUEST_HEADERS`, with the caller's own values and no value the door invented."""
    got = _lower(headers)
    out = {}
    for name in FORWARD_REQUEST_HEADERS:
        value = (got.get(name.lower()) or "").strip()
        if value:
            out[name] = value
    return out


def upstream_base() -> str:
    """``RC_DOOR_UPSTREAM``, checked: ``http`` on a loopback host with no userinfo, else :class:`UnsafeUpstream`.

    Read per request rather than at import, so a door that is given a bad value fails the press that needs it and
    keeps answering its read routes.
    """
    raw = config.upstream()
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme != "http":
        raise UnsafeUpstream(f"the upstream must be http on loopback, not {parts.scheme or 'a bare host'!r}")
    if "@" in parts.netloc:
        raise UnsafeUpstream("the upstream must carry no userinfo")
    host = (parts.hostname or "").lower()
    if host not in _LOOPBACK:
        raise UnsafeUpstream(f"the dashboard is on this box; {host or raw!r} is not loopback")
    if parts.path.rstrip("/") or parts.query or parts.fragment:
        raise UnsafeUpstream("the upstream is a host and a port, with no path")
    return raw.rstrip("/")


def forward(method: str, upstream_path: str, query: str, headers: dict[str, str],
            body: bytes) -> tuple[int, dict[str, str], bytes]:
    """Press the dashboard and hand back ``(status, headers, body)``.

    The dashboard's own 4xx and 5xx are answers and come back as they are: a press refused by *it* must not look
    to the caller like a press refused by the door. Only a dashboard that does not answer at all raises.
    """
    url = f"{upstream_base()}{upstream_path}" + (f"?{query}" if query else "")
    request = urllib.request.Request(url, data=body or None, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(request, timeout=config.UPSTREAM_TIMEOUT_S) as answer:
            return answer.status, _kept(answer.headers), answer.read()
    except urllib.error.HTTPError as answer:                # a 403 or a 404 from the dashboard is its answer
        return answer.code, _kept(answer.headers), answer.read()
    except (urllib.error.URLError, OSError) as exc:
        raise UpstreamUnreachable(f"{type(exc).__name__}: {exc}") from exc


def _kept(headers) -> dict[str, str]:
    got = _lower(headers)
    return {name: got[name.lower()] for name in FORWARD_RESPONSE_HEADERS if name.lower() in got}
