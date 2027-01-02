# The v2 door

The v2 interface's one process (run plan steps 6 and 7, #1264 and #1317, epic #1238). It serves `/api/v1` over
the v2 envelopes the dashboard's board jobs write, and the static `v2/web/dist/` files the `web` CI job builds. The
stack it is built against is [`v2/README.md`](../../v2/README.md); the homesrv side of it — the port, the memory
slice, the Grafana frame origin and the `tailscale serve` line — is home-server `docs/rc-v2-door.md`.

**The dashboard on port 8000 is not touched.** It keeps its own payload route, its own bytes, the DuckDB writer
and the job queue; v2 adds no second writer. The door reads envelope files beside them, and the one way a v2
screen changes anything is by the door **pressing one of the dashboard's own routes** through the proxy below.

## The routes

`/api/v1` and nothing else. Outside `/api/v1/proxy` every method but `GET`, `HEAD` and `OPTIONS` is refused `405`
by the app itself, in front of every route it has: step 7 opened one prefix for writes, not the door.

| Route | Answer |
|---|---|
| `GET /api/v1/health` | one named probe per dependency, each with a **2 s** budget; `200` when no required probe is red, `503` otherwise |
| `GET /api/v1/version` | `door_version`, the `build_sha` the image was built from, `envelope_schema_version`, the board keys |
| `GET /api/v1/boards` | one row per board: `present`, `run_id`, `data_asof`, `built_at`, `renderer`, `private`, sizes — never a board's rows |
| `GET /api/v1/boards/{board}` | that board's envelope, gzip as stored; `404` for an unknown board and `404` for a known board whose job has not run |
| `GET /api/v1/boards/{board}/part/{key}` | one part of a board (`core/v2_parts`, #1788): a side envelope of the same run, served as the board's own is; `404` for an unknown board or part, and for one whose job has not run |
| `GET /api/v1/marks` | `{ticker: version}` of every company mark we hold (#1858), so a tile never asks for one we do not |
| `GET /api/v1/marks/{ticker}?v=` | one company's mark as a small PNG, kept by the browser when asked by its version; `404` when there is none |
| `GET /api/v1/quotes?since=&list=&board=&sym=&flow=` | the live quotes that moved after `since`, with the feed's state (#1764); `204` when nothing moved, `503` without a live lane. `list`, `board` and `sym` mark what the screen needs live; `sym`, a ticker opened on its own, comes first and also gets a chart; `flow`, one ticker's option flow, takes up to 80 of the 90 lines while it is open |
| `GET /api/v1/alerts?seen=&wait=&phone=` | avo's price alerts as the live lane sees them (#1238 step 17): `events` (the newest 50 messages) with their `version`, `armed` and `tickers`, the New York session (`open`, `close`), `at` (when the lane last read the alerts), `watched` or `why` not, `quotes` and `not_live` of the armed tickers, `phone_asked`. With `seen` (the `version` the caller holds) and `wait` (at most 25 s) the answer is held until a new message; `phone=1` notes in Redis when the phone asked (`rc:alerts:phone`). `404` before the live lane's first read, `503` without a live lane |
| `GET /api/v1/quotes/stream` | the same frames as server-sent events: `id` is the frame's `seq`, `Last-Event-ID` resumes, a frame at least every 10 s, closed after 300 s for the browser to reconnect; at most 8 at once, the ninth gets `503` |
| `GET /api/v1/bars/{sym}?since=&tf=&ind=` | the candles of a ticker opened with `sym=` (#1684), the newest 800 of the ten days the ingest holds: column arrays `t` (epoch seconds), `o`, `h`, `l`, `c`, `v`, plus `ts` and, when IBKR refused the chart, `error`; `204` when unchanged after `since`, `404` when there are none. `tf` is the minutes a candle (1, 5, 15, 60; 1 when it is not asked) and `ind` the indicators to calculate (such as `ema:20,vwap,rsi:14`): `tf`, `end` (when the last candle ends) and `ind` stand in every answer; `400` for a bad `ind`, `422` for another `tf`. The rules: [`indicators.md`](indicators.md) |
| `GET /api/v1/indicators` | the bar sizes and indicators `/bars` can be asked for, with their limits and presets; it needs no live lane |
| `GET /api/v1/flow/{sym}?since=` | the option flow of the ticker opened with `flow=` (#1684, `v2/live/flow.py`): `ts`, `spot`, `since`, `open` and one row per contract with the day's volume and premium (`vol`, `prem`; `seen` is the premium since the panel was opened) and the last five minutes' (`vol5`, `prem5`, `above5`, `below5` the midpoint); `error` says why there is none; `204` and `404` as for the bars |
| `GET /api/v1/metrics` | the Prometheus scrape page (#1592), text format 0.0.4, no client library: `rc_door_build_info`, `rc_door_health_ok` and `rc_door_probe_ok{check,required}` (the probes below, run on each scrape; one not configured is absent, not 0), `rc_door_envelope_present{board}`, `rc_door_envelope_bytes{board,form}` (form `gzip` or `text`, present envelopes only), `rc_door_envelope_budget{board}` (0 ok, 1 warn, 2 fail; #1758), and `rc_door_requests_total{route,method,status}` with the `rc_door_request_duration_seconds` histogram by route (p50/p95 via `histogram_quantile`). A label carries the route's template, never the path asked for, so made-up paths add no series. Scraped by home-server's Prometheus job `rc-door` |

A board is named by the key `app/dashboard.TABS` and `core/v2_envelope.BOARDS` already use (`module_relatedness`),
so the door, the schemas and the Android app share one name for each board.

## The proxy, and its four classes

Step 7 (#1317). A v2 screen presses a dashboard route through `/api/v1/proxy` followed by that route's own path:
`POST /api/v1/proxy/api/build/request/spine/security` is the Fetch press. The rules are
`v2/door/proxy.py`'s `decide()` — one function taking a method, a path and the request's headers — and nothing in
`app.py`, because route authorisation is the kind of logic this repository asks for a mutation check on and a
mutation check needs a named function to mutate.

| Class | What the door does |
|---|---|
| **Read** | forwarded with no login. A Read route may not change anything, which the tests hold to by reading the patterns themselves |
| **Private** | a read of the owner's own data (#1818, #1819): forwarded only with a non-empty `Tailscale-User-Login`, and only when the browser does not say the request came from another page. Which login may read it is the dashboard's rule (`RC_OWNER_LOGIN`), not the door's |
| **Write** | forwarded only with a non-empty `Tailscale-User-Login` **and** the caller's own `X-RC-Panel`, and only when the browser does not say the request came from another page. Logged, allowed or refused |
| **Guarded** | refused `403` outright, by either method, whatever headers it carries, and never forwarded |

**A path the table does not name is `404` and is never forwarded.** The table is the allowlist.

**The caller's headers cross unchanged; the door mints none.** This is the design plan's Grok round-1 blocker
(`revenuechaser_v2_plan.md` §9 item 1): a door that minted `X-RC-Panel` itself would defeat the dashboard's own
cross-site check, which reads only the request it received. So exactly three request headers cross — `X-RC-Panel`,
`Tailscale-User-Login` and `Content-Type` — with the caller's values, and a cookie, an `Authorization` or the
caller's `Host` never does. The door asks the dashboard's three questions itself as well (`Sec-Fetch-Site`,
`Origin`, the panel header), because the dashboard will see the door's request and not the caller's.

**The forwarded path is rebuilt, never passed through.** A path is matched segment by segment against a pattern
and the upstream path is then assembled from that pattern and the segments it captured, each of which must be one
plain segment: no slash, no percent sign, no `..`. So a traversal cannot reach a route the table never named.

**The upstream must be loopback.** `RC_DOOR_UPSTREAM` has to be `http` on `127.0.0.1`, `localhost` or `::1`, with
no userinfo and no path, or the press answers `500` and says the door is misconfigured. The dashboard is on the
same box and on the host network; a door that would forward to any host an environment variable named is a relay
for whatever can reach the tailnet. A press that the dashboard does not answer within `15 s` is `504`; the
dashboard's own `4xx` and `5xx` are its answers and pass through unchanged, so a press refused *there* does not
read as a press refused here. A body over 64 KiB is `413`.

### The route table

Class **Read**, what Settings shows:

`/api/settings/status` · `/api/settings/requests` · `/api/settings/tickers` · `/api/settings/lookup/{ticker}` ·
`/api/settings/sample/{table}` · `/api/settings/flow` · `/api/settings/llm-writers` · `/api/settings/needs` ·
`/api/settings/board-inputs` · `/api/settings/fetch-extras` · `/api/settings/files` · `/api/settings/control` · `/api/source-test` ·
`/needs` (the catalog alone) ·
`/api/build/queue` · `/api/build/datasets` · `/api/build/state` ·
`/api/automations` · `/api/jobs` · `/api/job/{job_id}` · `/api/idle` · `/api/logs` · `/api/runs` ·
`/api/data_asof/{mod}` · `/api/universe` · `/api/watchlists` · `/api/settings/board/module_fundamentals`

And the Watch lists board's reads (avo, 12 Dec 2026): `/api/watchlists/{list_id}/board` ·
`/api/watchlists/{list_id}/columns/{tab}` · `/api/watchlists/{list_id}/export.txt` · `/api/watchlists/search`.
And a v2 screen's saved views (avo, 13 Dec 2026, "4B", #2187): `/api/settings/views/{screen}`; the dashboard keeps the
screen allowlist (`core/view_store.SCREENS`).
And avo's price and board alerts (#1238 step 17): `/api/settings/alerts`, armed and fired, from the ops store.
And the SEC 13F board's: `/api/sec_13f/v2/state` (whether its rows are the live ones), `/api/sec_13f/{ticker}/extras`
(what an opened row shows beside its own numbers), and what its other tabs list: `/api/sec_13f/filers` ·
`/api/sec_13f/v2/filers/{cik}` · `/api/sec_13f/reported_by` · `/api/sec_13f/reveals` · `/api/sec_13f/etfs` ·
`/api/sec_13f/etfs/{etf}` · `/api/sec_13f/congress` · `/api/sec_13f/insiders`. All read the store; the board's v1 chart routes are not in the table.
And the LEAPS board's: `/api/leaps/v2` (`?session=` picks a stored session). It is a live read of the store, as v1's page is;
the board has no job, so it has no press either (`/run/module_leaps` is 404 here).
And the Credit Report board's: `/api/credit-report/v2` (`?week=yyyy-mm-dd` picks a read report) and
`/api/credit-report/v2/debts` (its two debt sections). Both are live reads, as v1's page is; the job that has the weekly
PDFs read (`/run/credit_report`) is 404 here.
And the Backtest board's: `/api/backtest/v2` (what a rule may be and every rule tried; `?run=<key>` one rule's result). It
reads the board's file and starts nothing.
And the two lists of companies, v2's own: `/api/on-boards/v2` (the companies that at least two screener boards list in their last run, from the
boards' own files, #3544) and `/api/volatility/v2` (implied volatility against its own year and against what the stock moved, #3545). Both
are live reads that answer every column, pick and word (`app/live_list.py`); neither has a job or a press.
And Implied Probability's: `/api/oipd/v2` (`?ticker=`, `?refresh=1` to fit it anew): the stored chain of one name, fitted when it is asked for as on
v1's page, with the expected move of each fitted expiry and the 30-day volatility figures beside it (`app/option_figures.py`, #3267). It starts no job and writes no
file; `/run/module_oipd` is 404 here. Its "Fed & CPI" view is class Private, below.
And the News board's: `/api/news/v2` (v1's page as data), `/api/news/v2/picker`, `/api/news/headlines` (`?since=`, the
two-second poll; its window form `?from=&to=` too, stored rows only), `/api/news/ticker/{ticker}` and `/api/news/call/{ticker}`. Its one press is class Write:
`/run/news_ticker`, which asks IBKR for one stock's headlines. `/run/news_reading` and `/run/news_sentiment` (a language
model) and `/run/news_x_follow` (X, with the owner's own login) are class Guarded; the board's Fetch (`/run/module_news`)
and its passes belong to the timers and are 404 here.
And Sector Rotation's: `/api/rotation/v2` (the newest stored snapshot, as v1's Refresh reads it), `/api/rotation/v2/extras`
(its slow parts: flows, holders, the early-turn record), `/api/rotation/v2/heatmap`,
`/api/rotation/v2/holdings` (`?ticker=`) and `/api/rotation/v2/trail`. All read the stores and write nothing; the board's
Fetch (`/run/rotation`) writes the snapshot, belongs to its nightly timer and is 404 here.
And Financials': `/api/financials/v2` (`?ticker=`: the models of one company, and its stored statements by year and by quarter, computed from the stores) and
`/api/financials/v2/names`. Its Fetch (`/run/quick`) writes v1's one report file and is 404 here.
And SPX Gamma's: `/api/spxgamma/v2` (`?day=`, the newest without it: v1's page of a stored day as data, and net GEX by strike and expiry of its stored chain; `?rebuild=1` builds it
again in memory), `/api/spxgamma/v2/days` (its calendar) and `/api/spxgamma/v2/stock` (`?ticker=`: the stored gamma levels of one
option watch name; the names alone without it). Its history pull (`/run/spxgamma_history`) is 404 here.
And Earnings Radar's: `/api/earnings/v2` (the page v1's last Fetch wrote, as data; `?refresh=1` reads it again),
`/api/earnings/v2/around` (`?ticker=`: the closes four weeks around one company's last eight reports, from the stores) and
`/api/earnings/v2/before-fetch` (`?dates=`: the companies on the board, at most how many those days would bring, and the
page that can be put back). Its Fetch is a press, below.
And the ticker page's: `/api/company/v2` (`?ticker=`: one company's stored facts, cut from each board's written file and the
stores; `?refresh=1` reads them again). It has no job.
And Welcome's: `/api/welcome/v2` (the header and the cards of v1's page as data, read from the stores). Its Fetch
(`/run/module_welcome`) belongs to its timer and is 404 here.

Class **Private**, the owner's own data:

`/api/portfolio/v2` (Portfolio, #1818: the positions of the newest IBKR report; `?account=` is a place in its list). The job
that asks IBKR (`/run/portfolio`) belongs to its timer and is 404 here.
`/api/oipd/odds` (Implied Probability's "Fed & CPI" view, #1819: the market odds stored on this machine, whose permission is
for the owner's own research).

Class **Write**, the presses Settings makes:

`/api/build/request/{dataset}` · `/api/build/request/{dataset}/{part}` · `/api/build/schedule/{dataset}/{action}` ·
`/api/build/schedule/{dataset}/{part}/{action}` · `/api/build/automation-ds/{dataset}` ·
`/api/build/automation-ds/{dataset}/{part}` · `/api/build/switch/{name}` · `/api/job/{job_id}/cancel` ·
`/api/automations/{name}/{action}` · `/run/storage-picture` (Recount folders: counts the HDD folders'
files) · `/api/settings/ibkr-login` (the gateway's login address, asked at the press)

And the Fundamentals board's REFRESH press (avo D7, 10 Dec 2026), v1's own job route: `/run/module_fundamentals`.
The door forwards it only with the form body `no_fetch=1` (Refresh); any other body would start a full Fetch and is 400
(#2176 L5). The Swing Potential board's REFRESH is the same press under the same rule: `/run/swing` (#1834),
and so is the Asymmetric Growth board's: `/run/module_asymmetric_growth` (#1385).
And the Value Chain board's REFRESH press (avo, 13 Dec 2026, "5A", #2187): `/run/module_value_chain/refresh`, a
dashboard route that can only submit the model-only re-render; `/run/module_value_chain`, which Fetches, stays Guarded.
And the Co-movement board's two presses: `/run/module_comovement/refresh` and
`/run/module_comovement/variant/{view}/{benchmark}/{horizon}/{window}` (one setting of its controls, written as a part of the
board). Both only re-cluster stored prices; `/run/module_comovement`, which Fetches, is not in the table (404).
And the Relatedness board's REFRESH: `/run/module_relatedness/refresh`, a dashboard route that can only queue the
store-only run; `/run/module_relatedness`, the weekly Fetch that may be paid, stays Guarded.
And the SEC 13F board's REFRESH: `/run/module_sec_13f`, v1's own job route. The job reads the store and asks no provider,
so there is no Fetch to keep apart. The Lifecycle board's (`/run/module_lifecycle`, #65) and the Chart Setups board's
(`/run/module_chart_setups`, #68) are the same kind of press; from v2 they are refused while any job or store build runs,
because one scan reads every stored price.
And two Fetches, v1's own job routes (parity with v1, 24 Dec 2026): `/run/spxgamma` (one day) and `/run/earnings` (the
picked days). Both read the stores and call no provider; SPX Gamma's also asks the builder for its two datasets. The door
forwards them only with `X-RC-Panel: v2` and a form that is `date=YYYY-MM-DD` or `dates=YYYY-MM-DD,...` alone (else 400),
so `force` and an open range never cross; a query string is 400 too. The dashboard answers 409 to such a press while any job is queued or running,
while anything else writes the stores, and in the 15 minutes before the prices build; a second press gets the first one's id. That is asked once, at the press: a job
or timer that starts later queues or waits for its lock as it does behind v1's button.
And `/run/earnings/put-back` (avo, 25 Dec 2026, #2873): the page the last Earnings Radar Fetch replaced stands again. Its form is
`page=` and the name of one kept page, nothing else.
And RUN on the Backtest board (#2325): `/run/backtest`, a rule as JSON in the form. The dashboard checks it against its catalogue, runs it in
a child process with its own memory limit and adds one row to the board's own file; it reads no store and calls no provider.
And a v2 screen's saved-view Save and Delete (avo, 13 Dec 2026, "4B", "8A", #2187): `/api/settings/views/{screen}/save` ·
`/api/settings/views/{screen}/delete`. Append-only in the ops store; a delete is a NULL row, the history stays.
And avo's price alerts (#1238 step 17): `/api/settings/alerts/save` · `/api/settings/alerts/arm` ·
`/api/settings/alerts/delete`. Append-only in the ops store (`core/alert_store.py`, `app/board_alerts.py`); no job, no provider.
And the watch-list sheet's tick (avo, 10 Dec 2026), which puts a ticker on one list or takes it off:
`/api/watchlists/{list_id}/tick/{ticker}`.
And the Fundamentals scan settings' Save and Defaults (avo, 11 Dec 2026, decision J1), effective at the next scan:
`/api/settings/board/module_fundamentals/save` · `/api/settings/board/module_fundamentals/reset`. Named for this one
board, never `{board}`; the store is append-only, so Defaults or a second Save undoes one.
And the LLM writers' Save and Reset (avo, 12 Dec 2026, #1318), used the next time a job starts:
`/api/settings/llm-writers/save` · `/api/settings/llm-writers/reset`. The dashboard refuses a move to a paid writer
without the forwarded `Tailscale-User-Login` and `confirm_paid`.
And the Watch lists board's edits (avo, 12 Dec 2026 19:53, "düzenlemeyi de ekle"), as v1 makes them, and since v1
is frozen its removals too (avo, 13 Dec 2026 00:24, "V2 de herseyi yap, v1 i dondur"), each behind a confirm on the
board and recorded in `wl_change`: `/api/watchlists/new` · `/api/watchlists/{list_id}` · `/api/watchlists/{list_id}/symbol/add` ·
`/api/watchlists/{list_id}/symbol/note` · `/api/watchlists/{list_id}/symbol/move` ·
`/api/watchlists/{list_id}/section/add` · `/api/watchlists/{list_id}/section/rename` ·
`/api/watchlists/{list_id}/sections/order` · `/api/watchlists/{list_id}/symbol/remove` ·
`/api/watchlists/{list_id}/section/delete` · `/api/watchlists/{list_id}/delete`.

A dataset of one or two segments is named twice rather than once with a wildcard, because a wildcard would
forward a depth the table never read.

Class **Guarded**, avo's own presses:

`/api/build/timer` · `/run/module_value_chain` · `/run/module_relatedness` · `/run/news_reading` ·
`/run/news_sentiment` · `/run/news_x_follow` · `/api/watchlist/{kind}/remove/{ticker}`

The builder timer, the Value Chain sync, the weekly Relatedness Fetch, the three News passes (a language model, or X
with avo's own login) and the old job-list remove route need avo's typed words, and the run plan says a thread never makes them on its own. They are **in** the table rather than left out of it on purpose: a route that
is merely absent is a `404` today and one table edit away from being open, while a route classified Guarded has to
be reclassified by hand.

A route a later PR needs is classified in this table first, by that PR.

## The write log

One JSON line per **write** and per **guarded** press, allowed or refused; a read is not a write and is not
logged, because a log that held every board poll would bury the lines that matter. Nine fields and no tenth:
`ts`, `login`, `method`, `path`, `klass`, `outcome`, `reason`, `status`, `duration_ms`.

`outcome` and `status` are two fields on purpose: a press that reached the dashboard and was refused *there* reads
as `allowed` with a `403`.

What is deliberately absent: **no body, no query string, no header but the login, and no traceback.** The
dashboard logs its own run record, and a second copy of whatever a caller typed is how a value ends up somewhere
it was never meant to be; an upstream that did not answer is a status and a reason, never an exception's text,
which can carry a URL that holds a password. The login is a caller's header value, so it is cut to 200 characters
and its control characters are dropped — one press is one line, whatever the value holds.

**Where it goes.** Through the `revenuechaser.v2.door.write` logger, which in the container is stdout and so
journald. `RC_DOOR_WRITE_LOG` adds a file beside it when there is somewhere writable to put one; unset — the
default, and what the container runs — nothing is written to disk. That is the point: the image is
`read_only: true` with one `:ro` mount, and the write side must never make the artifacts root need to change.

### The hash pair

`data` inside the envelope is the payload file, byte for byte: `write_board` serialises both with the same options
(`core/v2_envelope.JSON_ARGS`). So for every board except those in `core/v2_envelope.DEFAULT_VIEW_BOARDS` (SEC 13F,
Fundamentals, Swing Potential, Asymmetric Growth and Co-movement, whose envelopes carry a view of their own)

```
sha256(core.v2_envelope.data_bytes(envelope)) == sha256(gunzip(<stem>.payload.json.gz))
```

and that equality is the deploy's proof of done: one equal pair for each board of `core/v2_envelope.BOARDS` outside
that set. It is checked in CI too, over a real socket, by `module_testing/e2e/test_v2_door.py`.

## The probes, and why they are timed

The failure a health route has to survive is a dependency that is reachable but wedged. Each probe therefore runs
in its own thread with `v2/door/config.py`'s `PROBE_BUDGET_S` seconds; one that overruns is reported as a timeout
and the others still answer, so a monitor learns *which* dependency is at fault.

| Probe | Red when | Required |
|---|---|---|
| `artifacts` | `RC_CACHE_DIR` is not a readable directory | yes — `503` |

The second word of that row is the one that bit on the first deploy: the root can be *there* and still not be *readable*. The image runs as its own `door` user, whose uid exists only inside the image, and the artifacts root belongs to the user the dashboard's jobs run as with mode `2770`. The container joins that gid as a supplementary group (`group_add` in `docker-compose.yml`, `RC_ARTIFACTS_GID`); without it the probe is red, `/api/v1/health` answers 503 and `/api/v1/boards` fails, while `/api/v1/version` still answers, because that route reads no file.
| `redis` | `RC_REDIS_URL` is set and `PING` does not come back | no |
| `dashboard` | the dashboard behind the proxy (`RC_DOOR_UPSTREAM`) does not answer `/api/idle`; its own 4xx or 5xx is an answer | no |

`redis` with no URL set is `null`, not red: the read side reads files and is complete without a queue. Step 7's
write side did **not** make it required either, and that is the honest answer rather than an oversight: the proxy
forwards to the dashboard, which holds the queue, so the door itself keeps no state. The probe turns required when
the door holds state of its own — the saved layouts of step 10.

## How it runs

A Docker container built from the merged SHA (`v2/door/Dockerfile`, compose service `door`):

- **The web files are built in the image**, in a `node:22-alpine` stage, never by a Node toolchain on homesrv
  (`v2/README.md` decision 6).
- **Only `v2/door/requirements.txt` is installed**, not the repository's: pandas, duckdb, scipy, scikit-learn,
  fastembed, plotly, matplotlib and kaleido have no part in serving JSON files.
- **The host network**, with uvicorn bound to `127.0.0.1:8100`. On the host network `0.0.0.0` would open the port
  to the home network, which homeops' ports check would rightly call unknown.
- **`cgroup_parent: life-rc-v2.slice`**, which is what makes that slice's memory limit bind: a systemd unit that
  calls `docker compose up` does not cap the container.
- **`read_only: true`**, one read-only mount (the artifacts folder) and a tmpfs `/tmp`. `RC_STORE_DIR` and
  `RC_EDGAR_DOCS_DIR` point into the tmpfs because `core/config.py` creates all four roots at import and the door
  uses neither of those two: the durable store is not reachable from the container at all.
- **Not root** (`USER door`).

### Environment

| Variable | What |
|---|---|
| `RC_CACHE_DIR` | the artifacts root the dashboard's jobs write, read through `core.config.OUTPUT_DIR` — the one place this variable is read |
| `RC_BUILD_SHA` | the commit the image was built from, answered by `/api/v1/version` |
| `RC_DOOR_HOSTS` | the Host allowlist; default `127.0.0.1,localhost,homesrv.rhinoceros-dominant.ts.net` |
| `RC_DOOR_GRAFANA_ORIGIN` | the one origin the door's CSP lets its pages frame; empty means frame nothing |
| `RC_REDIS_URL` | the ops state, for the health probe now and the write side later |
| `RC_ARTIFACTS_GID` | the gid that owns `RC_CACHE_DIR` on the host, joined as a supplementary group; default `1001` (homesrv's `life`) |
| `RC_DOOR_UPSTREAM` | the dashboard the proxy presses; default `http://127.0.0.1:8000`, and loopback only |
| `RC_DOOR_WRITE_LOG` | a file to append the write log to; unset (the default) means the process log alone |

The CSP names no CDN, ever: v2 runs on a tailnet with no guaranteed outbound internet (`v2/README.md`
decision 2). `frame-ancestors 'none'` is the other direction — nothing frames the door — so it is Grafana's own
header, not this one, that lets the v2 Settings screen show the RC boards.
