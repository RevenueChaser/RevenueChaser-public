# Data Retrieval — Fetch vs Refresh

Companion to [`data_architecture.md`](data_architecture.md), which says *where*
data lives. This one says *how it gets there and how it comes back out*.

Every board has exactly two ways to produce what you see, and they must never be
confused:

| | **Fetch** | **Refresh** |
|---|---|---|
| Button | `Fetch` (or a board-specific one) | `Refresh Tab` |
| Route | `POST /run/<module>` (with `X-RC-Panel`, see below) | `GET /view/<module>?refresh=1` |
| Network | **Yes** — hits providers | **No — zero calls, always** |
| Writes | the board's own file under `.store/boards/`, then `.cache/` | `.cache/` only |
| Cost | seconds to minutes, rate-limited | fast, offline |
| Needs credentials | usually | never |

**The contract, stated once:**

> Fetch updates the raw data in the store over the network, then recomputes and
> re-caches the board. Refresh drops the board's `.cache/` artifact and
> re-derives it from the store (the board files under `.store/boards/` and
> rcdata's serving files under `RC_MARKET_DIR`) with **zero network calls**.

This is not a guideline. It is asserted for every store-backed board by
[`e2e_testing.md`](e2e_testing.md), which counts requests to a mock provider
server across a refresh and fails if the counter moves.

**A board's payload file (K10, #383 C6a).** A board may keep its rows outside its HTML: it writes them with
`reporting_common.write_board(html_path, html, payload)`, which stores `<stem>.payload.json.gz` next to the
HTML, and the page fetches them from `GET /view/<module>/payload.json` (`rcPayload(mod)` in `PAYLOAD_JS`).
The file is served as stored with `Content-Encoding: gzip`, so what a board view downloads is counted compressed
(card F). Refresh drops the payload file with the HTML, and `write_board` without a payload drops a stale one, so
a rebuilt board never serves old rows. Asymmetric Growth is the first board on it (#380 W1 S7: its cards are
`asymmetric_growth_latest.payload.json.gz`, written by a Fetch and a Refresh alike); Swing and Fundamentals move
in R3.

**The v2 envelope beside the payload (#1241, v2 epic #1238).** The same `write_board` call writes a second file,
`<stem>.v2.json.gz`, for the v2 door: `{schema_version, board, run_id, data_asof, built_at, private, renderer,
layout, data}` (`core/v2_envelope.py`). `data` is the payload itself, serialised with the payload file's own
options, so the two files hold the same bytes; `run_id` is the dashboard job that wrote them
(`rawstore.writer_run_id`), which is how the door refuses an envelope whose build is not the served one. The old
page is untouched: it still fetches `/view/<module>/payload.json`; the v2 door serves the envelope
(`docs/v2/door.md`). A Refresh
drops both files together (`reporting_common.drop_board_data`). One JSON Schema per board lives in `v2/schemas/`,
checked by `v2/tests/test_v2_schemas.py` with the small checker in `v2/validate.py` (the repository carries no
`jsonschema` dependency).

**A Refresh shows the last Fetch's notes (#383 C24).** LEAPS and SEC 13F put their Fetch notes on the board (the
scan's notes; names not refreshed and the CUSIPs left out). Their Refresh reads them back from the last run's
result-history header (`runners.last_fetch_notice`, K2 `history.last_run`) and shows them as "Last Fetch (time):
...". The read is local and never creates `history.duckdb`; a failed read shows no line.

**SEC 13F rows on the payload route (#429).** The 13F page is chrome and scripts; its rows are
`sec_13f_latest.payload.json.gz` (`report.board_payload`: per row the ticker, name, sector and one
`[text, sort value, class]` cell per column, the texts formatted in Python as before), written by a Fetch, a
rebuild and a Refresh alike, and the page builds the table with `createElement`/`textContent`. Every row still
ships: with 14,656 tickers the page is about 15 KB and the payload about 2.5 MB gzip (was one 27 MB page), and a
Refresh takes about 3 s (was 79-121 s; the old render grew one page string row by row, which Windows copies on
every append). A NaN or infinite number gets an empty sort value, since `JSON.parse` refuses them.

**SEC 13F for v2 (`module_sec_13f/v2_split.py`).** The same draw writes the envelope (the head and the first 300 rows)
and its parts: `ix-<nnn>` (1,000 rows each, the board's order), `rows-<xxx>` (one row in full and its chart's numbers)
and `type-<tag>` (an investor type's three charts). A v1 Refresh drops v1's page and rows only: v2 keeps its files until
the new draw has written its own. `GET /api/sec_13f/v2/state` says whether a newer ownership build is in the store and
whether a draw runs.

---

## Why the split exists

The store is the expensive thing to fill and the cheap thing to read. Separating
the two means:

- **You can iterate on presentation offline.** Change a renderer, hit Refresh,
  see the result — no API quota burned, no rate limit, no waiting.
- **A provider outage degrades to "stale", not "broken".** Every store-backed
  board still renders from the last fetch.
- **A dead API key cannot empty a board.** Refresh does not need one.

The third point was learned the hard way: providers used to swallow HTTP errors
and return `{}`, so an expired token rendered as an empty market rather than an
error. See *Credentials* below.

---

## Per-board behaviour

Boards that are **store-backed** support both. Boards that are **live-only** hold
no downloaded state worth re-deriving, so they keep a "click Fetch" empty state.

A route below with `mode=fetch` refuses a press that names neither a Fetch nor a Refresh: 400, both choices in the
answer, no job (#2770, avo 23 Dec 2026). Its Refresh is `no_fetch=1`, or for Co-movement, Value Chain and Relatedness the
route's own `/refresh` address.

| Board | Fetch route | Params | Refresh |
|---|---|---|---|
| Earnings Radar | `/run/earnings`; `/run/earnings/put-back` (#2873: the page the last Fetch replaced stands again) | `start`, `end` or `dates` (ISO); `page` | **live-only**. A Fetch keeps the page it replaces (the last seven, `module_earnings_radar/kept.py`), and one that finds no report leaves the page as it is. `/run/earnings_record` (no params) writes the day's record to `earnings_rule_record` and no page; `RC-Record-EarningsRadar` calls it on weekdays after the Sector Rotation Fetch |
| SPX Gamma | `/run/spxgamma` | `date` | bespoke view; see below |
| Financials | `/run/quick` | `ticker` (required) | per-ticker: `?refresh=1&ticker=X` |
| Co-movement | `/run/module_comovement` | `mode=fetch` | model-only; writes .cache only (runs persist on Fetch). v1's page load writes its own page and rows, never v2's envelope; v2 posts `/run/module_comovement/refresh`, and `/run/module_comovement/variant/<universe>/<market>/<horizon>/<window>` for another setting |
| Value Chain | `/run/module_value_chain` | `mode=fetch` | model-only (reads `boards/value_chain.duckdb`, #860 stage 1; on the fundamentals layer the 10-K business sections and the XBRL major customers in `fundamentals.duckdb` instead, and a Fetch downloads nothing); a Fetch writes the links to `chain_mentions` and the changed ones to `value_chain_record` |
| Relatedness | `/run/module_relatedness` (the weekly task's only, `X-RC-Panel: cli`; the board has no Fetch button, D2) | `mode=fetch`, `usd_cap` | model-only (reads the annual report text in `fundamentals.duckdb` and the SEC service's profiles where they are, copied nowhere; `edgar.duckdb` and `raw.duckdb` went with #860). Fetch calls no model (#1520); on the fundamentals layer it downloads nothing, off it the filings corpus is read through `vc_engine.fetch_corpus`; only Fetch writes `relatedness_scores`, `relatedness_record` and `run_registry` (`module_relatedness/engine.py:81-92`, `:449-466`). v1's page load writes its own page and rows, never v2's files; v2 posts `/run/module_relatedness/refresh` |
| Sector Rotation | `/run/rotation` | `start`, `end` (optional) | store |
| Asymmetric Growth | `/run/module_asymmetric_growth` | `mode=fetch`, `refresh_universe`, `no_fetch` | model-only |
| Swing Potential | `/run/swing` | `mode=fetch`, `refresh_universe`, `no_fetch` | model-only |
| Fundamentals | `/run/module_fundamentals` | `mode=fetch`, `refresh_universe`, `no_fetch` | model-only |
| SEC 13F | `/run/module_sec_13f` (Fetch: names/sectors → shares outstanding → render; no UW key needed, and no SEC call since G9 — the builder owns the numbers) | — | store |
| Lifecycle (v2 only, #65) | `/run/module_lifecycle` (one scan of the stored prices, statements and universe; no provider; the list is frozen once a session; `RC-Fetch-Lifecycle` runs it after the prices build) | — | the same job; v1's tab address serves a signpost to v2 |
| Chart Setups (v2 only, #68) | `/run/module_chart_setups` (one scan of the stored daily bars and universe; no provider; the lists are recorded once a session; `RC-Fetch-ChartSetups` runs it after the prices build) | — | the same job; v1's tab address serves a signpost to v2 |
| LEAPS | *(the scan is switched off, #730: `/run/module_leaps` answers `409` and the job is not registered; the tab reads the stored sessions on each load, and a "no data yet" page before the first)* | — | model-only; v2 reads the same payload live at `/api/leaps/v2` |
| On several boards (v2 only, #3544) | *(none: a live read of the last run of Fundamentals, Asymmetric Growth, Lifecycle, Swing Potential and Chart Setups, `/api/on-boards/v2`)* | — | the same read |
| Volatility (v2 only, #3545) | *(none: a live read of `iv_daily` (`read.iv_year`) and the daily bars, `/api/volatility/v2`; a figure more than five sessions old is left out and counted)* | — | the same read |
| Watch lists | *(none, #786: a watch list is typed, not downloaded; the board has no Fetch and no job)* | — | store — avo's lists from `boards/watchlists.duckdb`, the numbers beside them from the rcdata layer (`prices.bars`, `prices.latest`, `identity.security`, `market.series`) |
| Forwards Testing | *(none)* | — | always live from files |

On the three screener boards (Asymmetric Growth, Swing Potential, Fundamentals) a Refresh, and a plain load that
has to rebuild a missing artifact, read the **stored** universe only (#145): with none stored the board says
*No stored universe yet. The identity build writes it*, and nothing starts a job from a GET. Only a Fetch writes
`ticker_scores`, `swing_scores`/`swing_gates` and `fundamentals_scores`/`fundamentals_gates`, and once a session the
day's record (`ag_record`, `swing_record`, `fundamentals_record`); a Refresh writes `.cache/` only. A Fetch that scores
nothing ends with the reason as its job message.
Swing and Fundamentals run the same scan body, `core/screen_common.run_screen` (#147): universe, identity-type
exclusion, quote prefilter, the `MAX_PHASE2` shortlist, a thread pool over the tickers, then the payload and, on a
Fetch, the score tables. A ticker whose row raises is counted as `compute_error` in `data_quality.dropped` and the
scan carries on; a short SPY series leaves `rs_6m` empty instead of failing the scan.

Value Chain dashboard Fetch is **cache-first** (`fetch_corpus` skips tickers
that already have a `chain_filings` row). The builder's `sec/filings` dataset finds
the newer 10-Ks, never a Value Chain Fetch.

The two refresh flavours differ only in mechanism:

- **model-only** (`_MODEL_ONLY_RENDERERS` in `app/dashboard.py`) re-runs the
  module's own `no_fetch=True` path over the store's caches.
- **store** re-renders from a purpose-built loader (`_render_sec13f_dashboard`,
  `_render_tw_dashboard`, `_render_rotation_dashboard`).

Both are in `_STORE_REFRESHABLE`, and the client mirrors that set as
`STORE_BACKED` in `templates/dashboard.html` — **keep the two in sync**, or the
button silently degrades to a plain iframe reload.

### The ticker page's route

`GET /api/company/v2?ticker=` (`app/company.py`, #1238 step 10) gives v2's ticker page one company's stored facts: its
spine row, its returns and closes from the prices store, and its entry on nine boards, each cut from the envelope and
parts the board's last run wrote, or read live as that board's own v2 route does (Earnings Radar's written page, LEAPS: only the figures its card sums), and
the newest month of the analyst rating counts (`recommendation_trend`, #1856; no trend), and the insiders' own trades of the
last 12 months (`insider_transactions`, Form 4, #3259; one row per insider, day and kind of trade; the whole
company's, by the issuer's CIK, whichever share class the store named), and the short interest (#3262: FINRA's newest
settlement, IBKR's borrow fee and shares available, the SEC's newest fails to deliver), each figure with its own day and
left out once it is older than its need in `rcdata/needs/catalog.py` allows, and the option figures (#3255,
`app/option_figures.py`: 30-day volatility, its rank where about a year of it is stored, the realized volatility beside it, the
move to the next expiry, put/call volume and the stored walls and flip), each with its session, and two parts of
`app/company_charts.py`: the analysts' price targets of the last 12 months beside the closes (`analyst_action`, #3542) and the
return of every calendar month of the stored daily bars (#3547). It
is a pure read: no job, no provider call, no file. A card's `state` is `data`, `absent` (the board has data, not of this
company), `no_file` (the board has written nothing yet) or `unread` (it could not be read now; `words` says why). The last
eight answers are kept while no store or board file changes; `?refresh=1` reads again.

### The price path around one company's reports

`GET /api/earnings/v2/around?ticker=` (`module_earnings_radar/around.py`, C47) gives v2's Earnings Radar panel the closes from
20 sessions before to 20 after each of the company's last eight reports, their averages, the same against the fund of its
industry group (its sector's where that one has no price), and the coming report's own line. The coming report's day, session and
expected move are the ones of the board's written page. A pure read: no job, no provider call, no file. The last answer is kept
while no store and no card changes; a failed read answers 503 and is not kept. No rule reads any of it.

### Routes that are not what their name suggests

- **`/run/module_sec_13f` performs no network at all.** It renders from
  `sec13f_totals` in the store; its fetch and its refresh are the same
  computation. It is registered `requires_uw=False` for exactly that reason —
  gating it on a key made the button fail for users whose token had expired.
  The board has no network path of its own: the builder's `sec/13f` datasets fetch the filings.
- **`/run/quick` bypasses the credential preflight** entirely — Financials is
  yfinance- and store-backed.
- **SPX Gamma's `?refresh=1` is its own.** Its view is intercepted before the
  generic refresh path: Refresh rebuilds the newest stored raw day from its board
  file (`.store/boards/spx_gamma.duckdb`) and makes no network call. The VIX family, the
  CFTC COT, the 8-week SPX closes and the 0-1 DTE dollar gamma the pin and squeeze
  tests size by are read from the market store at render time
  (`module_spx_gamma/store_reads.py` through `needs.ask(..., as_of=day)`, #330:
  `market_series` and `spx_gamma_expiry_strike`; VIX and COT judged against the
  day rendered), so a Fetch and a Refresh of a day render the same.
- **SPX Gamma's Fetch (`POST /run/spxgamma`) also asks the builder** (PR 3, decision
  A4): the job of an accepted Fetch first queues one `thetadata/spx_chain` fetch
  (fetch and Parquet only, so the quarter-hour storage fetch takes it, #2811) and one
  `market_series` build (`ops.enqueue_once`, `requested_by` `spx_gamma`; one
  already queued adds nothing; a refused Fetch queues nothing), then runs the
  board's own job as before and renders at once with what is
  stored, saying "builder requested at <time>; the next build adds
  the new data". It
  never waits on the builder. There is no live fallback any more: no yfinance VIX,
  no Socrata COT, no candle fetch; an input the store does not hold for the day
  shows "<input> not stored for <day>" on its panel and in the data-quality banner,
  and a missing 0-1 DTE slice raises no pin flag and no squeeze trigger (avo,
  28 Oct 2026). The live spot during an open
  session (one yfinance request, decision A7) is unchanged.

### The market-store builder's routes (PR 2)

The builder (`python -m revenuechaser.rcdata.build`) is the only process that writes the market store. These
routes only enqueue and read `ops.sqlite`. Each call opens its own SQLite connection and no DuckDB file.

- **`POST /api/build/request/<dataset>`**: queues one build (`requested_by` = the `X-RC-Panel` value). With
  `backfill_from=YYYY-MM-DD` (JSON body or query string) it is a backfill request. 202 `{ok, id, dataset}`;
  400 for a dataset the builder does not know or a date that is not a past `YYYY-MM-DD`; 409 while one of that
  dataset is queued or running; 403 without the panel header.
  An attended dataset (`delisted/serving` and `thetadata/report_option_days`; the WRDS ones follow their cadence now, #1361)
  is queued too, with the press's own mode like any other dataset — the daily `fetch` unless `backfill_from` is
  given — and the answer carries `attended: true` and `waits_for`: that runner needs a person at a terminal, so the
  request waits in the queue until `python -m revenuechaser.rcdata.build attended` on the server takes it, and
  the hourly builder leaves it there. A press is never turned into a backfill: each WRDS dataset's `fetch` is not
  its backfill (for `wrds/prices` the monthly refresh of the last two years, where the backfill only fills
  missing partitions).
  For `market_series`, `names` are its sources, not tickers: `names=CFTC` with `backfill_from` asks CFTC alone (#64).
- **`GET /api/build/queue`**: `{ok, active, finished}`. `active` holds the queued and running requests, oldest
  first; `finished` the last 20 others, newest first.
**Stage only (`--no-duckdb`) and raw only (`--no-parquet`).** The builder's three steps are *fetch* (the
provider's answer into the raw store), *Parquet* (the typed partition) and *build* (the serving DuckDB and its
swap). Each flag names everything it drops:

| flag | fetch | Parquet | serving DuckDB |
| --- | --- | --- | --- |
| *(none)* | yes | yes | yes |
| `--no-duckdb` | yes | yes | no |
| `--no-parquet` | yes | no | no (implied) |

`run --dataset X --no-duckdb` and `backfill ... --no-duckdb` fetch and write Parquet
but do not build the serving file: the request ends `skipped`, with a note that says what the fetch really staged
(`build skipped (--no-duckdb); 3 raw files staged`, or `nothing staged (the fetch returned no file)` when the
dataset's provider window was closed, or `the backfill staged what it fetched` when the count cannot be taken), the serving file is untouched, and the dataset stays due, so the next ordinary pass builds it at no
provider call — the raw file it staged is the resume marker. It is for staging days of data without holding the
builder lock through a build each time (the fetch campaign of a kind that has never been built), or for preparing
the data on one machine and building it on another.

**The build-lock split (option A, avo 25 Nov 2026, #1532).** A dataset whose fetch is a long model read declares
`long_read` (`sec/reads`, whose asker holds its slice for 15 minutes a run and whose `debt.note` reread goes the
same way). The flag steers **the pass**, not a person: a pass queues such a dataset fetch-only, so it holds
`rcdata_fetch_<dataset>` alone and no builder lock, and the next pass queues the short `build_only` turn that
writes the serving file in seconds (`due._pass_mode`, `due.enqueue_due`). A run asked for by name and a Fetch
press are untouched: theirs is one turn on purpose. Two rules keep the split honest:

- **The gap ceiling is 24 hours** (`due.STAGE_GAP_MAX_H`). Data that has been staged for longer is built on the
  next pass whatever the source's automation mode says, with a `build_only` request and no provider call. The
  fetch pass never waits for that build: it stages on (avo, 28 Nov 2026, "fetch her zaman devam etmeli build acik
  olmasa bile"), and the age is counted from the first stage since the last build, so a newer stage does not hide
  the wait. Without the ceiling a source under `raw` or `parquet`
  automation staged every hour and was never built, because its own stage note counted as that mode's finished
  run. An `off` source is left alone: that switch is avo's word that it is built by hand.
- **No build beside a heavy fetch.** The build turn waits while a live `rcdata_fetch_<dataset>` lock belongs to a
  `heavy` dataset (`base.heavy_fetch_problem`), because a heavy run reached 6.4-6.8 GB resident on homesrv's
  15.4 GB and a build beside it is the global OOM kill of #812 again. A light fetch is not held off, which is what
  makes the split worth having.

`--no-parquet` is the raw-only mode (#498): the fetch writes what it always writes into the raw store — the
provider's answers and the raw markers beside them (`.none` and `.absent.json` for an answer that was refused,
`start.json` for a walk's first day) — and no Parquet partition and no serving file. The note reads
`build and Parquet skipped (--no-parquet); 3 raw files staged`. It **implies `--no-duckdb`**, because Parquet is
the only input a build reads, so a build with no new partition would be a no-op that still took the builder lock.
The daily mode skips the dataset's `to_parquet_all` call outright; a backfill converts inside the dataset, so
there the switch is a run-scoped guard (`base.raw_only()`) that `base.write_parquet` reads — the one place a
Parquet file is written — and that writes nothing and returns the path it did not write.

**A dataset that writes a "this day is finished" marker in its conversion step skips the whole step in a raw-only
run, not only the write.** The EDGAR feeds (`sec/13f`, `sec/form4`, `sec/sched13dg`) write the day's `.done`
marker in `to_parquet_all` beside the typing, and `.done` is what the daily-index walk skips on, so a marker
written without its partition would hide that day's filings from every later run (only a hand-deleted marker
brings them back). `ownership/edgar.py` `to_parquet_all` and `ownership/sec13f_sets.py` `_fill_one` therefore
return early when `base.raw_only()` holds: the filings and the data-set zip stay in raw, the days stay open, and
the next ordinary run walks and types them at no provider call. A new dataset whose conversion has a side effect
of its own does the same.

For the rest, the raw file is the resume marker, so a later ordinary run (or `--no-duckdb` run) converts what is
already on disk at no provider call. That holds for `wrds/prices` and the WRDS fundamentals too since #503: a
snapshot asked within `SNAPSHOT_DAYS` and not yet typed is typed from its raw file rather than asked again
(`prices/wrds_history.py` `_held_snapshot`, `fundamentals/wrds_fund.py` `held`), so a second raw-only run sends no
WRDS query.

`--no-build` is the old name of `--no-duckdb`, kept as a deprecated alias so a queued request and a runbook line
keep working; a request's params accept `no_build` as well as `no_duckdb`.

Both are a person's switch: the hourly pass queues no params, so
the schedule can never leave a kind unbuilt. Both are fetch-only for the locks — one `rcdata_fetch_<dataset>`
each, never the builder lock — so two datasets fetch side by side and beside a running builder. The hourly
`--fetch-only` pass takes the same locks, one per dataset of each batch, and no builder lock (#1541); it does not
know its datasets until its due step has run, so it takes them in the drain rather than at start.

- **`POST /api/build/schedule/<dataset>/<pause|resume>`**: sets or clears `dataset_schedule.paused_at` /
  `paused_by`; 404 for another action.
- **`POST /api/build/automation-ds/<dataset>`** `{"mode": "off|raw|parquet|full"}`: what the hourly pass queues on its
  own for that dataset (`ops.dataset_automation`; no row is `off`); 400 for an unknown dataset or mode. The file-level
  `/api/build/automation/<kind>` is gone (avo, 10 Nov 2026).
- **`GET /api/idle`** (loopback, no header): `{idle, reasons, beside}` from `app/jobs.py` `idle()`. It is false while a
  dashboard job is queued or running, while any `core/job_lock` name is held by any process, or while another
  process's live `.rc-proc-<pid>` marker sits in the store dir or the market dir (F8 A). The deploy gate reads
  it. A running SEC reader (`sec/reads`, hours to days of EVREN) writes no store and does not make it false; `beside` names
  it, and a deploy stops it first with `POST /api/build/schedule/sec/reads/pause`: it finishes the request it is on, stores
  what it has read and ends (`resume` lets the next run start). A paused dataset also refuses a recheck with `--apply`. A scheduled board Fetch and the daily number check ask it too, but do not wait for a lock that writes no store
  (an SEC reads round, a fetch-only run; `app/jobs.py` `in_the_way`, #3138), and neither does a Fetch pressed in v2.
  Relatedness still waits for an SEC reads round. News reading and News sentiment take a turn at EVREN instead (the lock
  `evren_turn`): the reader holds it for one request at a time, gives it away between two requests and while a full EVREN is
  waited out, and stands still while a News job asks EVREN (the job itself holds `evren_news`, whoever started it). Before it plans a
  question, and before each company whichever writer reads it, a fetch-only reader also waits while another process writes a store (#3380). The Earnings Radar's daily record waits for every lock but the reader's, and the number check for the two fetch-only runs whose Parquet it reads.
- **`GET /api/column-fill`** (#2910): `{ok, empty: [{board, name, column, label, kind, since, issue?}]}`, the shown
  columns that stand empty on the boards `app/column_fill.py` counts. Earnings Radar, Fundamentals, Swing Potential,
  Asymmetric Growth, Lifecycle, Chart Setups, SEC 13F, Relatedness, Value Chain and Co-movement are counted after each job that writes
  them; Sector Rotation, LEAPS and Watch lists within an hour of a build that changed the market data (Sector Rotation
  also of its own job); a board with a named column every hour; every board once after a restart. `kind` is `went` (it had
  values before), `start` (empty the first time it was counted) or `listed` (on the list of columns empty on purpose, and
  filled again). home-server's Grafana Home reads it. The counts of the boards that a job writes to a file are in that
  job's record, `job_runs2.counts["fill"]`.
- **`GET /api/number-check`** (#3026): `{ok, ran, truths: [{key, board, label, open_issue, state, why, compared, count,
  flood, since, names: [{name, shown, expected}]}]}`, the numbers the boards show that contradict another stored number.
  `app/number_check/checks.py` (`RC-Check-Numbers`, daily 13:30 Amsterdam) compares six of them and keeps at most 20 names of
  each; `compared` counts the numbers whose answer proves something, `count` is the whole number of names and `flood` says that too many fail to be the companies. `state` is `ok`, `named`,
  `no input`, `old`, `failed`, `not run` or `waiting` (13F reports of the newest quarter still arriving: nobody has to look); in
  the last five the names are those of the last day that judged. It reads the
  served files and the boards' written pages, repairs nothing, and writes only this result, into the ops store. A repair of a
  wrong number adds its check as one reader and one row of `TRUTHS`. home-server's Grafana Home reads the route.

- **`GET /api/source-test`** (#3290): `{ok, ran, kinds: [{key, name, rule, unit, state, share, compared, tested, why, says, candidates,
  sources: [{name, role, rhythm, note, reference, has, of, compared, share, closest}]}]}`, how often two providers of the same
  kind of data give the same answer. `app/source_test/checks.py` (`python -m revenuechaser.app.source_test`; daily 07:00 Amsterdam, home-server `life-rc-source-test`)
  compares their stored bytes, asks no provider and writes only this result, into the ops store (which also counts its table reads, as for every reader). Counts and shares only: no
  ticker and no provider value. `state` is `agree` from 95 %, `look` from 80 %, `differ` below, `one feed` where the two repeat each other (no check) and no other source was compared, or `not tested`; `says` holds the sentences on why they differ; `why` says
  what stopped the last run, whose earlier result then stands, but an `agree` that the run could not repeat reads `not tested` (a run skipped for a busy store keeps it).
  A kind's `share`, `compared` and `tested` are those of its source that is furthest apart. v2's Settings, Data sources shows it.
- **`GET /api/store-signs`** (#3182, #3168): `{ok, missed_slots: [{kind, slot}], names_dropped: [{kind, table, source,
  session, names, before, found_on}]}`. `missed_slots` are the serving files whose fetch slot has passed with no storage
  fetch pass started since (`due.missed_slots`); the next pass takes the slot and the row goes. `names_dropped` are the
  sessions a store build brought far fewer names for than the ten before (`rcdata/session_names.py`), until a later
  session is back. home-server's Grafana Home reads both.

### The needs routes (#290, renamed in #329)

Read-only HTTP over `rcdata.needs`, the layer a board asks for a named need by (`needs.ask(need)`). They call no
provider, write nothing and open no second DuckDB writer, so a page may ask them on every render. The older
`/api/data` routes are gone; use these.

- **`GET /needs`**: `{needs: [...]}`, the need catalog sorted by name, each with `need`, `kind`, `dataset`,
  `reader`, `max_lag`, `max_lag_unit`, `ask_param`, `providers`, `fallbacks` and `legacy`.
- **`GET /needs/<need>`**: one need's answer, the rows with freshness, coverage and per-row provenance. A `fill`
  in the query string is ignored (a GET never fills). `?summary=1` (with `sample=N`, at most 50) answers the
  need's state without naming a ticker; `limit=N` bounds the rows, never above 5,000. 404 for an unknown need,
  400 for an unknown parameter or for a need that must be asked for something (`market.series`).

### The News board's read-only routes, and its MCP server (#809)

Two routes out of `boards/news.duckdb`. Both are store-only: they fetch nothing, call no model and write
nothing, so neither needs the `X-RC-Panel` header.

- **`GET /api/news/events`**: the calendar rows still to come, economic and FDA, from `news_events` through
  `module_news/report.event_rows`. `days` (1 to `report.API_MAX_DAYS`, default `report.WEEK_DAYS`) and `types`
  (a comma-separated list of `news_events.type` values) narrow it. Each row carries `event_ts`, `event`, `type`,
  `importance`, `forecast`, `prev`, `day` and `hm`; an FDA row also carries `ticker`, `drug`, `catalyst`,
  `indication`, `application_status`, `outcome`, `url`, `target_text` and `target_precision`. A retired event is
  never served. 400 for a bad or out-of-range `days`.
- **`GET /api/news/headlines`**: the `since=<epoch>` poll the board itself uses, and a window —
  `from`/`to` (epoch seconds, at most `report.API_MAX_DAYS` days apart), with one optional `ticker` and a
  `limit` up to `report.API_LIMIT`. Newest first; `cut` says that the limit left rows out, and with `around` (epoch
  seconds) the rows kept are the nearest to that second, before and after it. 400 for a bad number, for `to` before `from`, for a wider
  window, or for a ticker that is not one.

**`python -m revenuechaser.scripts.news_mcp`** is a JSON-RPC 2.0 server over stdio (one message a line) that
reads those read-only routes and nothing else, so it holds no DuckDB handle of its own and needs the dashboard
running. Four tools: `recent_headlines` (a window back from now, optionally one ticker), `coming_events` (the
days and the types), `headlines_around_event` — the headlines inside a window around one `event_ts`, each
with its `minutes_from_event` — and `stored_reading` (#1234), the hours the hourly EVREN reading has already
written, each window carrying the same fixed fields and each field the sentence it came from. Every window is
capped in the server as well as in the route, a bad ask comes back as the tool's own error rather than a crash,
and a dashboard that is not running answers with the command that starts it. No model is called **here**: the
hourly reading is written by the dashboard job `news_reading` (`module_news/reading.py`), the one writer, and
this server only reads what it stored.

**`GET /api/news/reading`** (#1234) serves that reading: `hours` back from now (1 to 744, default 24), newest
hour first, one object a window with `window_start`, `window_end`, `provider`, `model`, `headlines` (the number
read), `headlines_now` (the number the hour holds now), `fields` and `first`. An hour that got at least 3 and 25 %
more headlines by four hours after its end is read once more (#3044): the window is then the second reading, and
`first` holds the earlier one as it was, with its own `headlines` and `run_at`; `first` is null otherwise. An hour too
long for one reply is asked in up to four parts and served as one reading (#3389). A field is `{value, quote, headline_id, source, published_at}`: `quote` is the headline's own words,
and a field the model could not source is absent rather than unsourced. Read-only, no `X-RC-Panel` header. The
pass that writes it is `POST /run/news_reading` (queued hourly at :20 by `RC-News-Reading-Hourly`); `paid=1` on
that request is the only way a paid writer is ever asked, and it is avo's own word, never a default.

**`POST /run/news_sentiment`** (avo 13 Dec 2026) labels the stored non-X headlines that have no label under the
current prompt with the LLM job `news.sentiment` (`module_news/sentiment_llm.py`; writer on Settings, EVREN by
default), and writes `news_sentiment`. Queued hourly at :50 by `RC-News-Sentiment-Hourly`.

**`POST /run/portfolio`** (#1818) asks IBKR's Flex Web Service for the owner's report and writes
`boards/portfolio.duckdb`. Queued hourly at :55 by `RC-Fetch-Portfolio` with `scheduled=1`, which asks nothing unless the
last session's report is missing between 07:00 and 15:00 Amsterdam. Without a key it is 400.

**`GET /api/portfolio/v2`** (#1818) is what the Portfolio screen draws, for the login `RC_OWNER_LOGIN` names and nobody
else (403; unset is nobody). It is never tagged and always `no-store`, and a failure is one fixed sentence.

### The watch-list routes (PR 4)

The two watch lists (D2) are lists of `boards/watchlists.duckdb` marked for the jobs (`wl_list.feeds` `option` /
`stock`, ids `jobs.option` / `jobs.stock`; plan v5 step 7g, avo 18 Nov 2026: one source). A write is
`module_watchlists.store.job_set` with its `wl_change` row; a read is `rcdata.read.watched(kind)`, which raises
`JobListUnreadable` rather than answer an empty set. A job list cannot be deleted or renamed; these two may be
emptied (no name is avo's choice), any other marked list keeps its last name. `POST /api/watchlists/jobs/seed` made the two lists once from the old `ops.sqlite` rows
(`watchlist_option`, `watchlist_stock`), which are no longer read. No provider call.

Two more marked lists carry the Sector Rotation map (plan v5 step 7b): `jobs.map` (`feeds` `map`; a section's id is
the fund's group, the item's note its hand-written short name) and `jobs.industry` (`feeds` `industry`; a section's
id is the GICS group code, its first fund is the map's). They are ordinary lists with sections, edited on the Watch
lists board like avo's own (`POST /api/watchlists/<id>/symbol/note` writes the short name), and neither can be
deleted or emptied. A read is `core.rotation_reference.rotation_etfs()` / `industry_groups()`, over
`rcdata.read.job_sections(feeds)`, strict in the same way. The same seed route makes them once from
`core/rotation_reference.py`'s seed.

- **`POST /api/watchlist/<option|stock>/toggle/<ticker>`**: puts the ticker on that list or takes it off;
  `{ok, list, ticker, on}`. The `X-RC-Panel` value (the board) is the row's `added_by` and the history row's `by`.
  404 for another list, 400 for a ticker `_valid_ticker` refuses, 403 without the panel header; none writes.
- **`POST /api/watchlist/<option|stock>/remove/<ticker>`**: the Settings cards' Remove; `{ok, list, ticker,
  removed}`. It never adds, so a Remove on a stale page cannot put back a name removed elsewhere.
- **`POST /api/watchlist/toggle/<ticker>`**: the pre-PR 4 route, now the stock list; answers `{ok, ticker,
  in_watchlist}` as before. `rawstore.toggle_watchlist`, `load_watchlist` and `save_watchlist` are the stock list too.
- **`GET /api/watchlists`**: `{ok, option: [tickers], stock: [tickers], lists: [...]}`. `lists` is what every
  board's "add to list" menu offers (#786 step 5, `module_watchlists/menu.py`): avo's own lists first, then
  `jobs.option` and `jobs.stock`, each `{id, name, group, job, count, tickers}`, where `tickers` are the US
  listings on it (the ones a board's ticker can match) and `count` the list's whole size.
- **`POST /api/watchlists/<list_id>/tick/<ticker>`** `{on: true|false}` -> `{ok, list_id, ticker, on}`: the menu's
  write. On one of avo's lists a tick stores the spine's spelling (`NASDAQ:NVDA`) in the unnamed top section and an
  untick removes every US listing of the ticker; on `jobs.option` / `jobs.stock` it is `store.job_set`
  with the bare ticker. Both ways it writes nothing when there is nothing to change. 400 for a bad ticker, a missing
  `on` or a ticker the spine cannot place on a US exchange; 404 for an unknown list; 403 without the panel header.
  The read itself never creates `ops.sqlite`; the read log it counts into is flushed to it once a minute, which
  may, as for every `rcdata.read` call. A flush that fails keeps its counts for the next one and never fails the
  read (#228).

#### The Watch lists board's own routes (#786)

These are avo's named lists (`boards/watchlists.duckdb`, `module_watchlists/store.py`). The two shared
`option` / `stock` lists above are on the same board since 13 Nov 2026 as the list ids `jobs.option` and
`jobs.stock`: of these routes only `symbol/add`, `symbol/remove` and `columns/<tab>` answer for them, and the two
writes store the bare ticker (`store.job_set`). Every write is store-only — one list, one section or one symbol — and answers
`{ok, payload}` with the list's whole payload again, so the page redraws from what was stored. Each needs
`X-RC-Panel` like every non-GET.

- **`GET /api/watchlists/search?q=`**: `{ok, q, rows}` — the add box's suggestions from the spine
  (`identity.security`), a ticker that starts with the query first.
- **`POST /api/watchlists/new`** `{name, description?}` -> `{ok, list_id}`; 400 for an empty or taken name.
- **`POST /api/watchlists/<list_id>`** `{name?, description?}` — rename the list or re-word its description.
- **`POST /api/watchlists/<list_id>/delete`** — the list, its sections and its symbols; the `wl_change` rows stay.
- **`GET /api/watchlists/<list_id>/export.txt`** — the list in TradingView's one-line format, its own spelling.
- **`GET /api/watchlists/<list_id>/board`** -> `{ok, payload, columns}`: the list's whole board as the v1 page
  draws it, plus the column table per tab (`[key, label, unit, kind]`), for the v2 Watch lists screen through the
  door's proxy. An unknown list opens the first (`payload.asked` names it); 404 before any list exists; 503 when
  the option set view's list cannot be read. Read only.
- **`GET /api/watchlists/<list_id>/columns/<tab>`** -> `{ok, tab, values}`, keyed by the symbol as avo wrote it:
  one tab's numbers (`financials`, `performance`, `risk`, `technicals`). Not in the first payload, because
  the last three read five years of bars and Financials reads the SEC statements, which a board opened on Price
  would pay for without showing; the page asks the first time the tab is opened and keeps the answer. 404 for an
  unknown list and for `price` (the first payload carries it). Only the US listings get a row. Financials
  (`module_watchlists/financials.py`): revenue and EPS over the trailing twelve months where a 10-Q follows the
  fiscal year, else the fiscal year (`fb` says which; on the trailing year a filer with no diluted share count is
  divided by its basic one when the quarter's own EPS proves it), P/E on the newest close (none for a loss; an ADR
  has neither EPS nor P/E, because the store holds no ADS ratio, #3037), the year's cash dividends per share without
  specials, split-adjusted, their yield, and the one-year beta against SPY.
- **`POST /api/watchlists/<list_id>/symbol/add`** `{symbol, section_id?}`, **`/symbol/remove`** `{symbol}`,
  **`/symbol/move`** `{symbol, section_id, order?}` (a dropped row: its section, then that section's new order).
- **`POST /api/watchlists/<list_id>/section/add`** `{name}`, **`/section/rename`** `{section_id, name}`,
  **`/section/delete`** `{section_id}` (its symbols move to the first remaining section; the last one cannot go),
  **`/sections/order`** `{order}`.

### Known deviation (fixed 2026-09-30)

`module_sec_13f` used to refresh by unlinking the artifact and returning HTML
in-memory without rewriting `.cache/`; it now writes the artifact back like every
other board (backend plan B4).

---

## How a fetch actually runs

Fetches are **asynchronous**. `POST /run/*` returns `202` immediately with a job
id; a single background worker (`app/jobs.py`) drains the queue one job at a
time, so two scans never race on the writer lock or the same API quota.

```
curl -X POST -H "X-RC-Panel: cli" http://127.0.0.1:8000/run/module_sec_13f
                            -> 202 {"ok": true, "job_id": "ab12cd34"}
GET  /api/job/ab12cd34      -> {"job": {"status": "running"}}
GET  /api/job/ab12cd34      -> {"job": {"status": "done", "message": null}}
```

Every write (`POST`, or any method other than `GET`/`HEAD`/`OPTIONS`) must also send an `X-RC-Panel`
header with any non-empty value; without it the server answers `403` and starts
nothing (`{"ok": false, "error": "panel header required: reload this board"}`).
The dashboard's own pages send it, and a page from another localhost port cannot,
because a custom header forces a CORS preflight that the server never answers
(#231). From a shell: `curl -X POST -H "X-RC-Panel: cli" http://127.0.0.1:8000/run/<job>`.
The one stricter route is `POST /api/automations/<name>/<action>`: its header must be exactly
`X-RC-Panel: automations`.
The server answers only requests whose `Host` is a loopback name; anything else gets
`403 {"ok": false, "error": "forbidden host"}`. `RC_ALLOWED_HOSTS` adds extra names,
comma-separated and exact (`RC_ALLOWED_HOSTS=homesrv.tail1234.ts.net`): a wildcard entry is
dropped, so one name cannot widen to a whole suffix, and unset or empty keeps the default of
loopback only. A listed name counts as same-site for the `Origin` check too, so the pages served
over it can write. It widens that check alone — the server still binds `127.0.0.1`, so reaching it
by that name needs something that forwards the port.

A board cached before this rule has the old script baked in: open it once with
`?refresh=1` (Settings and Co-movement cache their page; LEAPS no longer serves a cached page, #730).

Terminal states:

| Status | Meaning |
|---|---|
| `done`, no `message` | the board was rebuilt with data |
| `done` + `message` | **it worked, and there was nothing to show** — e.g. no earnings in the selected range. The artifact is still rewritten with an explicit empty state (Earnings Radar: only when no page with companies stands, #2873), and the UI surfaces the message |
| `error` + `error` | the run failed; the string is meant to be actionable |

The `done`-with-message case exists because a silent success over an empty
result is indistinguishable from a broken button. A runner signals it by raising
`jobs.JobMessage`.

`jobs.execute(job_id)` runs one job synchronously and is the seam the
end-to-end tier drives.

---

## Credentials

`core/credentials.py` is the single source of truth for which key each provider
needs, which env var holds it, and where to get one. Two failure modes, two
different messages:

- **missing** — the env var is unset.
- **rejected** — the key is set but the provider returns 401/403 (expired,
  revoked, lapsed subscription).

A Fetch is refused at the button by two checks, in this order, and they answer
different questions:

- **presence** (`jobs.credential_problem`, #26) — a module declares the
  credentials it cannot run without, `jobs.register(..., requires=(...))`, and
  `_submit` answers `400` with `credentials.problem(name)`'s message **before**
  the job is queued. The names are the provider slugs plus the extra checks in
  `credentials.EXTRA_CHECKS`, which is empty today — the Discord archive took the
  only two with it when it became its own app, and the mechanism stays for the next
  one; an unknown name fails `register` at import. Presence only: no request is made and no key value is read, logged
  or returned. A module with `requires=()` is not gated, and neither is an
  optional provider (fred, openfigi, deepseek, the subscription gates) —
  their absence degrades a board rather than breaking a job.
- **validity** (`UWClient.verify()`) — one cheap authenticated probe, which
  catches a key that is set but expired. `requires_uw` still decides whether a
  `UWClient` is built at all (`app/jobs.py`), so the two flags are not
  interchangeable.

`active` only means "a key is present". It is **not** a validity check; use
`verify()`.

Provider errors are logged at WARNING with their HTTP status. A provider client
may still return `{}` on failure (callers depend on it), but the failure is never
silent, and `UWClient.auth_error` records the last credential rejection.

---

## Base URLs are redirectable

Every HTTP provider's base URL is read from an environment variable with the
real endpoint as the default, so a test (or a debugging session) can point the
whole app at a local server:

| Env var | Redirects |
|---|---|
| `RC_UW_BASE` | Unusual Whales (`core/providers/unusual_whales.py`) |
| `RC_UW_BASE_ROOT` | Unusual Whales for `module_spx_gamma` (no `/api` suffix) |
| `RC_SEC_WWW_BASE` / `RC_SEC_DATA_BASE` | SEC EDGAR + 13F archives; the spine's `sec/company_tickers_exchange`; the ownership store's EDGAR daily index, filings (`sec/13f`, `sec/form4`, `sec/13dg`) and fails-to-deliver files (`sec/ftd`); the fundamentals layer's SEC datasets (`rcdata/build/fundamentals/`) |
| `RC_ALPHAVANTAGE_BASE` | Alpha Vantage, the fundamentals layer's `alphavantage/earnings_calendar` (`rcdata/build/fundamentals/earnings.py`; read at call time) |
| `RC_FORM13F_INDEX_URL` | SEC Form 13F data-set page (zip links are resolved from it) |
| `RC_FORM345_INDEX_URL` | SEC Insider Transactions data-set page (`sec/form4`'s first fill; same) |
| `RC_NPORT_INDEX_URL` | SEC Form N-PORT data-set page (`sec/nport`; same) |
| `RC_IBKR_FLEX_BASE` | IBKR's Flex Web Service, the Portfolio board's daily report (`core/providers/ibkr_flex.py`; read at call time) |
| `RC_FRED_BASE` | FRED series (also the market store's FRED source) |
| `RC_CBOE_BASE` | Cboe daily-price index files (`rcdata/build/sources/cboe.py`) |
| `RC_CFTC_BASE` | CFTC Traders in Financial Futures (also the market store's CFTC source, `rcdata/build/sources/cftc.py`) |
| `RC_CFTC_DISAGG_BASE` | CFTC Disaggregated futures (`rcdata/build/sources/cftc.py`); default: `RC_CFTC_BASE`'s host, dataset `72hh-3qpy` |
| `RC_TREASURY_BASE` | US Treasury daily par yield curve CSV (`rcdata/build/sources/treasury.py`) |
| `RC_FED_BASE` | Federal Reserve site, the FOMC calendar page (`rcdata/build/sources/fed.py`) |
| `RC_BLS_BASE` | BLS site, the release calendar `.ics` (`rcdata/build/sources/bls.py`) |
| `RC_DOL_BASE` | US Department of Labor site, the page that links the quarterly LCA workbooks (`rcdata/build/sources/dol.py`) |
| `RC_CFTC_SCHEDULE_BASE` | CFTC site, the COT release schedule page (`rcdata/build/sources/cftc_schedule.py`) |
| `RC_YAHOO_BASE` | Unset in production: Yahoo is read through yfinance, which has no base URL. When set, the `yahoo` source's history is read as `<base>/<quoted symbol>.json` instead (the CLI test's loopback mock; `rcdata/build/sources/yahoo.py`) |
| `RC_FDA_OOPD_BASE` | FDA Office of Orphan Products Development (OOPD) search |
| `RC_DEEPSEEK_BASE` | DeepSeek chat API (`core/providers/deepseek.py`; read at call time; default the LiteLLM gate `http://127.0.0.1:9720/v1`) |
| `RC_EVREN_BASE` | EVREN chat API, the default Relatedness writer (`core/providers/evren.py`, #360; read at call time). Default the LiteLLM gate `http://127.0.0.1:9720/v1`, which names the models `evren-<model>`; the model is `RC_EVREN_MODEL` or the job's chosen model (`core/llm_jobs.py`, #404) |
| `RC_OPENFIGI_BASE` | OpenFIGI mapping API (identity refresh; the 13F CUSIP map, `core/providers/openfigi.py`, read at call time; the spine's `openfigi/map`, both its `ID_CUSIP`/`ID_CINS` and its `TICKER` jobs) |
| `RC_NASDAQTRADER_BASE` | Nasdaq Trader symbol directory (identity refresh) |
| `RC_FDIC_BASE` | FDIC institution list (identity refresh) |
| `RC_WIKIPEDIA_BASE` | Wikipedia S&P 1500 constituent lists (identity refresh; a sector source for the list's own names, #272) |
| `RC_SPDR_BASE` | SPDR index-ETF holdings files (identity refresh) |
| `RC_SSGA_BASE` | SSGA daily ETF holdings workbooks: SPY, MDY, SPSM, DIA and the group A funds (`WIDE`), the spine's index membership (`rcdata/build/spine/funds.py`, read at call time) |
| `RC_ISHARES_BASE` | iShares `latest-holdings.csv` files: IVV, IJH, IJR, the 14 Russell funds and QTOP (`SINGLE_FILE`) and the group A funds (`WIDE`, in `rcdata/build/spine/funds.py`) |
| `RC_ARK_BASE` | ARK's daily holdings CSV: ARKQ, read when TickerInside holds nothing for it (`rcdata/build/spine/etf_holdings.py`, #339) |
| `RC_TICKERINSIDE_BASE` | TickerInside's API root, `https://tickerinside.com/api/v1` by default: the holdings of the 28 ETFs whose issuer publishes no keyless file (`core/providers/tickerinside.py`, #1365). Keyless |
| `RC_NASDAQ_API_BASE` | Nasdaq's list API, the Nasdaq-100 members, and its stock screener, the Nasdaq Composite (`rcdata/build/spine/funds.py`) |
| `RC_PROSHARES_BASE` | ProShares' daily holdings CSV: NOBL, REGL, TDV (`PROSHARES` in `rcdata/build/spine/funds.py`) |
| `RC_INVESCO_API_BASE` | Invesco's fund holdings API: QQQ, the second Nasdaq-100 file (`rcdata/build/spine/funds.py`) |
| `RC_ALPACA_BASE` | Alpaca market data (`data.alpaca.markets`): the prices store's daily bars and corporate actions (`rcdata/build/sources/alpaca.py`, read at call time) |
| `RC_FINNHUB_BASE` | Finnhub (`finnhub.io/api/v1`): the builder's Finnhub client (`rcdata/build/finnhub.py`, read at call time) |
| `RC_ALPACA_TRADING_BASE` | Alpaca's trading host (`paper-api.alpaca.markets`, the host our paper key answers on): the option contract list with open interest of `alpaca/option_chain` (`rcdata/build/options/alpaca_chain.py`, read at call time) |
| `RC_FINRA_API_BASE` | FINRA's keyless API, consolidated short interest (`rcdata/build/ownership/finra.py`, read at call time); default `https://api.finra.org` |
| `RC_REGSHO_NASDAQ_BASE` | Nasdaq Trader's Reg SHO threshold files (`rcdata/build/ownership/regsho.py`, read at call time); default `https://www.nasdaqtrader.com/dynamic/symdir/regsho` |
| `RC_NYSE_BASE` | NYSE's site, the Reg SHO threshold downloads of NYSE, NYSE American and NYSE Arca (`rcdata/build/ownership/regsho.py`, read at call time); default `https://www.nyse.com` |
| `RC_IBKR_SHORT_FTP_HOST` | IBKR's public short-stock FTP server (`rcdata/build/ownership/ibkr.py`, read at call time; the public `shortstock` login, no account); default `ftp3.interactivebrokers.com` |

`RC_FDA_USER_AGENT` overrides the `User-Agent` header sent to FDA OOPD
(`core/providers/fda_orphan.py`); default `"RevenueChaser research"`.

**yfinance is the exception.** It hardcodes the Yahoo hosts, manages its own
session with cookie+crumb auth, and impersonates a browser TLS fingerprint —
there is no URL to redirect. It must be faked at the Python boundary
(`yf.Ticker` / `yf.screen`); see [`e2e_testing.md`](e2e_testing.md). The market store's
`yahoo` source (MOVE and wheat for Sector Rotation, PR 9; AUD/JPY, copper and gold for the risk score, #1820) goes through it too, behind the
`rcdata/build/sources/yahoo._history` seam: Yahoo's chart endpoint answers the builder's own
User-Agent with HTTP 429, and its `range=max` with monthly bars (measured 29 Oct 2026).

If you add a provider, give it a base-URL constant read from an env var in the
same shape. A URL inlined at the call site has no seam and cannot be tested.
