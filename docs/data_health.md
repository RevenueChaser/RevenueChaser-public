# Data health — the Settings board

This is the **built contract**, not a plan. It describes what the board does today, what each
number on it means, and what it refuses to claim. Where the board shows words instead of a number,
the words are written down here and in the code that renders them, never made up at read time.

Companions: [`data_architecture.md`](data_architecture.md) (where every table lives),
[`data_retrieval.md`](data_retrieval.md) (Fetch versus Refresh across the app),
[`dashboard_ui.md`](dashboard_ui.md) (the equity filter chrome, which this tab does **not** use).

The code this document is the contract for:

| File | What it owns |
|---|---|
| `core/datasets.py` | the dataset registry: one record per dataset, and the claim rule over `rawstore.MANIFEST` |
| `core/datahealth.py` | the `Health` record: typed completeness, with every sentence derived from the counts |
| `module_settings/newdata.py` | the store read: each dataset's status, row counts, newest dates, the queue, the backups |
| `module_settings/inventory.py` | the lookup's names, the Board inputs, the automations, the IBKR login state |
| `module_settings/control.py`, `control_render.py` | the control board of the Database and Fetch/Health tabs |
| `module_settings/report.py` | the page: the three tabs, the Ticker lookup, the folded reference parts |
| `module_settings/boards.py` | the Board inputs cards, built from each board's own last rendered payload |

The dataset inventory this document once described went with the old store files (#860). A section that says
"removed" keeps its number, because other documents cite it.

---

## 1. The dataset registry

### 1.1 One registry, one owner per table

`core/datasets.py` holds `REGISTRY`, a tuple of `DatasetSpec` records. One record is one dataset:
its key, the words shown for it, the store tables it owns, the store file it lives in, its source,
its writer, and the rule by which it may claim freshness.

The claim rule over `core.rawstore.MANIFEST`:

- a change-history table (`MANIFEST` `changes_of`) is listed on the dataset that owns its base table;
- every `history.duckdb` table — `result_runs` and each result-history mirror, nineteen in all — is
  listed on `result_history`. `earnings_history` is not one of them: it is a raw change-history table;
- every other `MANIFEST` table is listed on exactly one dataset;
- `UNCLAIMED_ALLOWLIST` is empty, so a new `MANIFEST` table fails `core/tests/test_datasets.py`
  until a dataset owns it.

A `DatasetSpec` validates itself on construction. A writer of `None` needs a non-empty
`writer_note` saying who writes the table instead. A freshness pair must name one of the dataset's
own tables. A freshness of `from_run_log` must carry the caveat that names issues #82 and #83,
because the run log is not yet trustworthy. `core/datasets.py` reads no store and opens no network.

### 1.2 What freshness a dataset may claim

A table the reader ages row by row carries its own timestamp, and the registry names that
`(table, column)` pair. A table the board only reports on takes its freshness from the run that
wrote it. The registry has four answers and no fifth:

| Registry value | Meaning |
|---|---|
| a `(table, column)` pair, or several | read the newest value of that column; the newest of several pairs wins |
| `from_run_log` | a worked-out table: its freshness is the newest finished run of its writer |
| `no_claim` | the store's own bookkeeping, or a retired table: no freshness is claimed at all |
| `None` | this dataset carries no date of its own; the date lives in a related table |

`_BOOKKEEPING` is the five tables that are store bookkeeping rather than data a board ages:
`store_meta`, `migration_manifest`, `run_registry`, `job_runs`, `store_schema`. `_RETIRED` is the
four tables the `MANIFEST` flags `retired`.

### 1.3 Typed completeness: the `Health` record

`core/datahealth.py` holds `Health`, a frozen record of `covered`, `expected`, `newest`,
`expected_as_of`, an optional `source_share` and the problems the producing module recorded. It is
a pure module: no store, no network. A free-text note cannot be checked, so `Health` carries the
counts and every sentence shown is derived from them.

The rules that keep an unmeasurable dataset from looking like an empty one:

- `expected is None` and `expected == 0` both give a coverage of `None`, which renders as **n/a**
  and never as 0 per cent. A percentage of nothing is not a number.
- `covered` of `None` also gives `None`.
- a coverage above 1 is **not** clamped. `consistency_problems()` names `covered N exceeds expected M`
  with both counts, and names a `newest` date later than `expected_as_of` with both dates.
- `coverage_text` reads `n/a`, or `65.0% (4,999 of 7,689)`. `freshness_text` reads `unknown` when
  there is no newest date, else the whole calendar days from it to `expected_as_of`, or to today when
  no as-of was given. An as-of that cannot be read does **not** fall back to today; it reads `unknown`.

Seven datasets already have a summary in their own module. Their `coverage` is a callable that
imports that module and returns its `Health`, called only when a reader asks for the row, so
importing the registry opens no store. It takes an optional `now`, the page's own clock, passed on
to a module whose `health` takes one, so the row and its coverage ask one question (#150). `memo_scope()` makes the second ask within one page
read free, without a cache that outlives the read.

### 1.4 The read

The dataset inventory that read every store file for this page went with the old store (#860). The page now takes its
data from `module_settings/newdata.py` `collect()` (section 2.0); `module_settings/inventory.py` keeps only the Ticker
lookup's names, the Board inputs, the automations and the IBKR login state.

---

## 2. The Settings board

The tab is `/view/module_settings`, labelled **Settings**. Its Refresh job is
`settings_refresh` (`app/runners.py` `run_settings`). It is an ops inventory of the local `.store/`,
not an equity board.

| | |
|---|---|
| Equity filter panel, Theme cascade | **no** |
| Ticker combobox | **one**, the filter kit's `RCCombobox`, which opens the stored-data drill |
| Help block | yes, and it states Fetch versus Refresh for this tab |
| Refresh | re-reads `.store/` with zero network: instant and always safe |
| Fetch | per dataset, one existing asynchronous job; it hits a provider and can take minutes |

Same tokens as the rest of the app (`THEME_TOKENS` in `core/reporting_common.py`). There is deliberately no
"fetch everything" button: the locks, the provider quotas and the hours make it a trap.

### 2.0a The control board (design v28, 30 Oct 2026)

The top of the tab since the v28 design: `module_settings/control.py` arranges what `newdata.collect` read and what
the code records (`rcdata/scaffold`, `rcdata/caps`, and the needs layer's `boards`, `catalog` and `screen` in `rcdata/needs/`), and `control_render.py` draws it with
`static/control.css` and `static/control.js`.

- **Order:** Health, Fetch (with the universe bar and the Backfill calendar), the flow diagram, Data file by
  file — one folded section a served file since #715 step 3, no picker and no tab under a tab — Providers, then the queue (`details#sec-queue`), the cross-check and the weekly backups
  (`details#sec-backups`). Health, Fetch and the flow diagram start open; the queue opens while something waits or
  runs and the backups open while a copy is past its limit (#715 step 2).
- **The flow diagram on a phone.** The wide picture (`svg#flow2`, 1116 px of viewBox) is hidden under 760 px, where
  the page draws one small vertical diagram a served file instead (`control_render._phone_flow`): the file's
  sources above it, the boards that read it below, each line in the file's own colour and running in one trunk
  rather than a fan. The six sit side by side in one strip (`div.pfdeck`, scroll-snapped), one picture to a
  screen, swiped sideways; the name buttons above it (`button.pftab`) scroll the strip to a file and the strip
  says which name is in sight. The strip is what scrolls, never the page. Pressing the file inside a picture
  opens that file's section below, the same `data-pick` the wide diagram and Health's By file use. Before #715
  the phone got a paragraph of text a file instead, about 993 px of it.
- **Health tiles** count the dataset cards. The builder tile turns red when the builder has been
  silent for over 70 minutes; a provider's cap tile warns at 50% of its day cap and is red from 70%.
- **Where the folder counts come from.** Every dataset's raw and Parquet folder line is the **disk picture**, not a
  live read: the storage-picture job (`POST /run/storage-picture`, the **Recount folders** control (named "Take the disk picture" before #527) at the
  bottom of the Fetch section, where every press lives) walks the HDD trees and writes
  `.cache/storage_picture/storage_picture_latest.json`, and the Data section's roots line reads that and says when
  it was walked. The walk was in the render until #434, where the first `readdir` of the
  folders that exist measured 26 s and the whole walk held the single-threaded dashboard past `rc-warmup`'s 600 s
  ceiling. The serving file's own size beside it **is** read live: that is four stats of the SSD. Until the job has
  run on a box the lines read "not walked yet", which is not the same as a dataset whose folder is missing
  ("no folder yet"), and past a day the line says how old the picture is.
- **What can be pressed where.** Fetch and Pause are pressed in the Grafana board framed on the Fetch/Health tab
  (#715); the universe, Fill and **Recount folders** are under that frame; the Data cards show bars and
  no button. A press on a tier set only drafts; **Apply** makes it the universe of the next presses, kept in this
  browser (localStorage `rc-ctl-universe`, with the hand-typed names in `rc-ctl-hand`), and fetches nothing; the
  server keeps no copy since the old store's `board_settings` went (#860). C and D are
  shown greyed and are never offered. The default universe (A and all of B) asks no scope: it is the daily run.
- **Filled** is counted per tier set: the hourly read joins each session's bars to the spine's sets, and the
  universe tile and the Backfill calendar sum only the sets the universe holds, so a fund-only universe is not
  painted filled by Tier A's bars.
- **Fill and "Fill this range"** are off unless the server sets `RC_FILL_ENABLED`; the page says why instead of
  drawing a live button. Tests never set it.
- **Refresh the example rows** calls `GET /api/settings/sample/<table>`: 5 rows of one sampled table, through one
  read-only `open_read` handle on its own file, replacing the hourly cached sample. 404 for any other table, 409 when
  the file or the table is not built yet, 503 when DuckDB cannot read the file right now (a swap). No job, no
  provider, no write. The rows are not in the page: a file's **Data structure** block reads them when it opens, with
  `?cached=1` (this hour's sample when the render already read one), and a text cell longer than 300 characters is
  cut. The Ticker lookup's names (`my_universe`, funds included) come from `GET /api/settings/tickers` on the box's
  first focus, and the Backfill calendar carries the sessions from its first offered day only (17 Nov 2026: the page was 3.4 MB, 2.2 MB of it these
  three).
- **Stale page:** when the page is older than 60 minutes on returning to it, a bar offers a reload.
- **Planned reads** (a board's table read that `boards` does not declare yet) are drawn dashed and marked planned.

### 2.0b The three tabs: Database, Fetch/Health and Logs (#331, #715)

A tab strip sits at the top of the page, under the provider banner. **Database** is what the store holds and where it
comes from (`control_render.render_data`), with the folded reference parts under it (`report._database_more`): the
need catalog of `rcdata.needs`, the routes, the Board inputs and the automations. **Fetch/Health** frames the
RevenueChaser part of Grafana's Jobs board, with the presses that board does not carry under it
(`control_render.render_fetch`). **Logs** frames the RevenueChaser part of Grafana's Logs board. Both control panels
carry `class="ctl"`, which is what `static/control.css` is scoped to.

The strip is `role="tablist"`; the arrow keys move between the tabs, the choice is remembered per viewer
(`localStorage`, key `rc.settings.tab`), and `#data` or `#health` in the URL opens that tab (the old `#fetch`
and `#needs` open Database, `#live` Fetch/Health). With no
script the Database tab shows. A tab that becomes visible sends a `resize`, because the flow diagram lays itself out
from a width that is 0 while hidden. A press that points into the other panel (the Cross-check button, "Fetch the
universe") opens that tab first, through `window.RC_SETTINGS_SHOW_PANEL`.

`module_settings/needs_tab.py` builds the model (`build`) and draws it (`render`); the styles are
`static/needs.css`, scoped to `#needs` and `#settings-tabs`, with the control board's own light and dark tokens
(`test_needs_tab` holds them equal to `control.css`). Three parts:

1. **The catalog.** One row per need: its serving file and table, the dataset that owns writing it, its freshness
   rule (`max_lag` and its unit, or "present or absent" for a need with no day column), the parameter it is asked
   by, and who reads it: a solid chip is the board's own `READS`, a dashed chip a planned read
   (`boards.PLANNED_READS`) of a board that has not declared any yet. The state is `needs.summary`, read once per
   render: `fresh`, `stale`, `missing`, or `unreadable` when that need's summary raised. An unreadable row shows its
   error; the other rows are unaffected.
2. **The request log.** `ops.need_reads(first_day)`: the `read_log` rows named `need:<name>` (which `needs.ask` and
   `needs.summary` count beside the table name), per process and New York day. The tab sums them over today, 7 and
   30 days, busiest first, and lists the needs never asked in 30 days. A name the catalog no longer holds is shown
   and marked. The process is what the reader wrote: `RC_PROCESS_NAME`, else its script's name. A `python -m`
   run starts from a `__main__.py`, so it is named after its package instead (`ops._process_name`): the dashboard
   writes `dashboard`, the builder `builder`, the backup CLI `rcdata`, a board's own run its package. Rows written
   before that (1 Nov 2026) may say `__main__`. A process writes its counts at most once a minute and at exit. `need_reads` never creates `ops.sqlite`.
3. **The routes.** `GET /needs`, `GET /needs/<need>` and `GET /needs/<need>?summary=1`, each with one example link.

**The tab does not count itself.** It asks `needs.summary(name, count=False)`, so a render adds no `need:` read
(the table read is still counted, as every read is); without that, each render would add one read per need under
`dashboard` and bury the requests the log exists to show. Read-only throughout: no provider, no write, no queue.
A failed log read is one line in its part; a failed build of the whole tab is one line in its panel, never a blank
page. On a phone (under 600 px) each table row is a full-width card, one cell per line with its column name, and the
tabs share the width at 44 px.

### 2.0 The "New data system" section (PR 2)

The facts behind the control board (2.0a). They show the market store that the builder (`python -m revenuechaser.rcdata.build`) writes. The
contract below binds the page; decisions D1, D6, D9, F6, F7 A, F8 A, F10 B and the five Settings decisions of
27 Oct 2026 are the source.

**Where the data comes from.** `module_settings/newdata.py` `collect()`, read when the page is rendered (Refresh),
with no network:

- `ops.sqlite` through the read helpers of `rcdata/ops.py` (D6). They never create the file or a table: no file
  yet, or a table an older file lacks, reads as no rows. A row's status (`read.dataset_status`, and SPX Gamma's
  board status) is one of them, `ops.read_latest_check` (#336); only the builder calls `ops.latest_check`, which
  ensures the file because the builder writes it anyway (`rcdata/tests/test_read_never_creates_ops.py`). The read
  log a read counts into is a write of its own: it reaches the file at its once-a-minute flush (a failed flush keeps
  its counts for the next one). A status that cannot be read is `status_unknown` on rows that are still served (#228).
- Row counts, the newest date and the last swap from the live serving file. **The handle rule:** every read opens
  its own read-only handle with `rcdata.serving.open_read(kind)`, the path resolved at that moment, and closes it
  before `collect()` returns. No connection is cached, at module level or across requests, because DuckDB keeps
  one database instance per path in a process, and a kept handle would go on serving the build it opened after
  the builder swapped in a newer one. The `/api/build/*` routes open no DuckDB file at all.
- Backfill progress from the Parquet folder listing, backup ages from the market backup's `.manifest.json`.

**One card per dataset**, worst status first: `stale`, `never` (no check yet), `late`, `unchanged`, `fresh`.

| Status | Rule |
|---|---|
| fresh | within its cycle, and the last run changed rows |
| unchanged | within its cycle, and the last run changed nothing |
| late | one cycle missed, or coverage under its target |
| stale | two cycles missed, or the last check failed |
| never | no check row yet |

A daily dataset's cycle is one New York session (`core/calendar.py`), counted from its newest `source_as_of`. A
weekly dataset is in its cycle for 8 days after its last check, a monthly one for 35. A `skipped` check (paused,
or a provider at its day cap) does not reset the clock: the status comes from the newest check that is not
skipped. A dataset that is checked every session while its source publishes less often is counted against its
need's `max_lag` instead (`DatasetCard.lag_need` in `rcdata/needs/screen.py`): FINRA's short interest and the SEC's
fails-to-deliver are two releases a month, and Yahoo's estimates ask each company once a week, so a run that found
nothing new is within its cycle and the reason text
says "publication window" rather than a session. When the newest check is a pass the builder held back for a person
(`WholeBuildByHand`, the whole prices build of #446 step 8) and a cycle has passed, the reason adds
`newdata.HELD_BUILD_REASON` so the card says what the file is waiting for rather than leaving it to the skip's
note. The cadence is `dataset_schedule.cadence` when set, else the
dataset's default (both datasets of PR 1: daily). Coverage targets are `newdata.COVERAGE_TARGET` (SPX expiry-strike 95%, market series none; the options
data of G8: the option list and the earnings options 95%, the IBKR year none). These are
the proposed alarm limits as set (decision 1), to be checked again after two weeks of real data.

Inside each card: the dataset's checks (decision 2: last run, source as of, coverage, rows removed and added,
calls, next check due, open `build_issues`, with the newest ten issues listed), backfill progress (SPX: sessions
with a partition out of the sessions expected since 16 Jan 2025, the missing ones, the last partition; market
series: partitions per source and year), the WRDS difference slot (decision 3: "no WRDS run yet" on every card but
the fundamentals layer's WRDS checks, below) and the schedule state.

**The spine (PR 5).** Seven more dataset cards, one per spine dataset (`docs/data_architecture.md`, "The identity
spine"), each with its own cadence (the SEC file and OpenFIGI weekly, WRDS monthly, the fund files and
`spine/security` daily); `spine/security`'s coverage is the share of Tier A with a CUSIP, target 98%. The three WRDS
cards run on their cadence since #1361, so they carry Fetch, Backfill and Pause / Resume like every other card.

**The prices store (PR 7).** Seven more cards, one per prices dataset (`docs/data_architecture.md`, "The prices
store"): Alpaca's daily bars (coverage = Tier A names with a bar on the session, target 99%; backfill = its day
partitions), Alpaca's corporate actions, the SEC cover shares, the TradingView and Yahoo float, the WRDS history and
`prices/serving`. The WRDS history card follows its daily cadence since #1361 and shows the by-hand whole-build
line (`python -m revenuechaser.rcdata.build backfill wrds/prices`);
its backfill progress counts the table-year partitions (`secd 1993` ...) out of those expected, and its WRDS
difference slot shows the store's monthly report (`wrds_price_diff`): per comparison the sessions compared and how
many differ by more than 1 bp, with the largest difference. Every other card still says "no WRDS run yet", except
the four WRDS checks of the fundamentals layer below.

**The fundamentals layer (PR 12).** Eleven more dataset cards, one per fundamentals dataset
(`docs/data_architecture.md`, "Fundamentals"), each with its own cadence (the SEC facts and filings, the Alpha Vantage
calendar, UW's preliminary quarters, the yfinance estimates and `fundamentals/tables` daily, the SEC's FSDS and
the WRDS checks monthly). The WRDS cards `wrds/fundq`, `wrds/funda`, `wrds/segments`, `wrds/exrt` and `wrds/audit`
run on their cadence since #1361; their whole build is still by hand (`python -m revenuechaser.rcdata.build backfill
wrds/fundq wrds/funda wrds/segments wrds/exrt wrds/audit`), and their WRDS difference slot is the monthly difference report: the note of the
newest run that read WRDS (a skipped or failed run is not one), so the agreement counts against the SEC and the
number of revisions since the snapshot before are on the card (decided 27 Oct). No coverage target is set for these
cards yet: the coverage is shown, and the alarm limits wait for two weeks of real data, as decision 1 did.

**The identity card** (D9) is the first card of the section. It replaces the hand-built Identity coverage card of
the old page (3.6). From the same read-only spine handle as the cards: the SEC file's
rows, then the listed ones, then Tier A, then with a CUSIP, with a FIGI, with a GICS classification and in the
S&P 500, 400, 600 or Nasdaq-100, each of those four out of Tier A; the drops (Tier B, C, D); the members per index;
and the open `build_issues` of `spine/security` by kind with the newest ten. Before the first spine build it says
so instead of drawing zeros. Its first row, "Boards read", says the boards read the spine (the only universe since
#642 PR 6), or, in amber with the reason, that it gives them no names yet: no spine file, or its last build failed.

**Page-level cards** (the queue and the weekly backups are drawn by `control_render` on the Fetch tab since
#715 step 2; the rest are the older cards): the queue (queued and running requests, then the last 20 finished), spend (F6: calls per
provider for the New York day and the week from Monday, from `provider_calls_daily`, against the day caps of
`rcdata/caps.py`. Since #166 that counter holds the dashboard's own Fetches as well as the builder's runs
(`core/providers/spend.py` writes it from the UW, EDGAR and Yahoo clients, and since ops logging step 5 from both OpenFIGI
clients, the FDA OOPD search, FRED, EVREN and the IBKR TWS client, one call per request id there; `RC_APP_SPEND=0` stops those writes),
so the figures are what this machine spent and not half of it. The unit is the provider's: a request for `uw` and
`sec`, a Yahoo read for `yfinance`, both halves alike. **One call is counted by one side only:** a caller that keeps
its own book in that row says so — the builder installs `UWClient`'s observers, and a builder dataset that reads
Yahoo through `core/providers/yfinance` asks inside `spend_owned_by_caller`, so the provider module counts nothing
there. Until #1277 `yfinance/fx` and `yfinance/estimates` were counted twice and their day caps tripped at half
the reads they allow. The `failures` figure beside the calls is the provider being the trouble (a transport error,
a 429 or a 5xx with the retries spent, or a 403 refusal) on both sides; a 404 and the other 4xx answers raise
without spending one, so a dataset probing absent quarters no longer reads as SEC trouble (#1304). It is a record and not a gate — nothing refuses a Fetch
that would cross a cap (the paid writers are the one exception since #166: their money has a day cap of its own,
`docs/llm_spend.md`, and it is a different counter), and UW's newest `x-uw-*` sample from `uw_remaining`: its daily count, what is left of our own cap
(computed) and the per-minute window), weekly backups (the weekly job's manifests under
`RAW_STORE_BACKUP_DIR/weekly-v2/<step>/`: each step's last good run and the error of a failed one, then the newest
weekly copy of every file and how many are kept; amber past 8 days, red past 15 days or when there is none), the raw option retention warning (on until `RC_RAW_RETENTION_DAYS` or a `dataset_schedule` row
`retention_days`, with the days as its cadence, says how long raw option files are kept; zero or a value that is
not a whole number of days counts as unset, and the builder's retention hook reads the same rule,
`rcdata/retention.py`), retirement (reads of
each old table the new data replaces, from `read_log` over 14 days, with the registry task that still writes it),
and the two watch-list cards (PR 4, below). A "verified running" line on top: the builder's last run
(`job_runs2`), the last swap per kind and the `ops_schema` version; under it the watch-list counts.

**The two watch-list cards (PR 4, D2) left this page on 13 Nov 2026** (avo: "Watchlist panosuna bunlari ekle ...
ve buradan yine de kaldir"). The two lists stand on the Watch lists board under "Read by the jobs", named by what
they are fetched for (`module_watchlists/board.py` `JOB_LISTS`); since plan v5 step 7g they are rows of
`boards/watchlists.duckdb` (lists marked `option` and `stock`), so the jobs read what the board shows. What follows describes the cards as they were, for the history.
The option list (what the options build covers besides SPX) and the stock
list (what LEAPS pins and scans and Earnings treats as watched), read through `rcdata.read.watchlists()`. Each name is
a stacked row: ticker, added on (UTC), by (the board whose button added it), the note when one is set, and a
**Remove** that posts `POST /api/watchlist/<list>/remove/<ticker>` (it never adds, so a stale page cannot put back a
name removed elsewhere). The option card also says which names the next options build takes: SPX and every name on
the option list, until that build exists (build-plan step 11). Names are added from the boards: every board that
renders tickers carries the **Opt** / **Stk** pair (`docs/dashboard_ui.md` §2c). A note is not edited on the page
yet.

**The buttons are requests, nothing else (F7 A, F10 B).**

| Button | What it does |
|---|---|
| Fetch | `POST /api/build/request/<dataset>`: one queued request; the builder runs it at its next pass |
| Backfill | the same with `backfill_from` (a date field). The page first shows the expected calls (SPX: two per missing session from that date, `CALLS_PER_SESSION_ESTIMATE`: an ordinary session is one call and one that fills UW's page of 500 two or three, and the sessions a first backfill leaves missing are mostly the paged ones) and asks for a second click when they are over 1,000, or when the dataset has no estimate |
| Pause / Resume | `POST /api/build/schedule/<dataset>/pause` or `/resume`; the builder skips a paused dataset with a `skipped: paused` check row and sends no call |

**What the page never does:** it writes no data file and no `.store/` table, opens no serving file read-write,
sends no provider call (Refresh makes none, and the e2e tier counts it), and has no drop, restore, edit or compact
control. A request that is already queued or running answers 409.

**Look.** The shell's theme tokens (`THEME_CSS`, `THEME_JS` of `core/reporting_common.py`), scoped to
`#newdata` so the old page keeps its own palette until it goes; light and dark. One column of full-width cards,
label-value rows instead of tables, 44 px targets, bars at the card's width, nothing that scrolls sideways at
390 px. Every string reaches the page through `core/html_safe.py` or `rcEsc`; handlers read `data-*`.

### 2.1 to 2.6 The dataset inventory table (removed)

The summary tiles, the filter bar, the table with its freshness words and detail rows, and the "Other store tables"
section drew the inventory of the old store. They went with it (#860, 15 Nov 2026).

### 2.7 The IBKR gateway shortcut

Above the help block, one link that opens the IBKR gateway's own login screen in a new tab. Whether
that login is currently good is a different card, 3.2. The
address is **not** in this repository: it is `RC_IBKR_LOGIN_URL`, read on every payload build, so an
unset variable renders no card at all and no host is pinned in the code. Only an absolute `http` or
`https` address with a host is accepted; anything else (a `javascript:` or `data:` value, a bare
path, a scheme with no host) counts as unset, so a mistyped variable cannot become a live link. The
page writes the link and nothing more: it makes no request to that address, and the gateway's own
login is what asks for credentials.

### 2.8 Fetch versus Refresh on this tab

- **Refresh** renders the page again from the stores with zero network. The board is registered in
  `_STORE_REFRESHABLE` and `STORE_BACKED`.
- **Fetch** puts one request for that dataset in the builder's queue (section 2.0).
- Every write through the dashboard needs the panel header (`X-RC-Panel`), and
  `POST /api/automations/<name>/<action>` needs exactly `X-RC-Panel: automations`. Without it the
  dashboard answers `403 panel header required` and starts nothing.
- Ticker lookup `GET /api/settings/lookup/<t>` — the Database tab's lookup (#715). It reads **only**
  the six served DuckDB files, read-only, through `rcdata.serving`: no old store, no job, no network,
  no credentials. The answer is one group a served file and one row a table, each with how many rows
  the name has in it and the **first** and last day they cover; a table that keeps no date shows its
  row count alone. 400 on a ticker that is not ticker-shaped, 404 when no served file holds a row for
  the name and the spine does not know it, 500 `serving read failed` when the lookup itself raises. A
  file that is missing or cannot be read is a named line in `errors`, a 200, never a 404. Each live
  file is asked for its own tables and columns, so a table a later build adds reports by itself; a
  table that carries no `ticker`, `symbol`, `security_id` or `cik` is skipped, never guessed at. The
  lookup also has the shared ticker combobox, filled from the spine's `security`.
  The old store-only drill `GET /api/settings/ticker/<t>` is gone with it (it read
  `.store/raw.duckdb`).

### 2.9 Which prices file the board reads

The daily bars live in one file, the market store's `prices.duckdb` (`RC_MARKET_DIR`): `price_bar_daily`, keyed on
the security id, with the old `price_bars_daily` shape served beside it as a view. The store's own `prices.duckdb`
and RC-Daily-Bars went with #860, and so did the dataset inventory that read both files (`module_settings/inventory.py`,
`_market_prices`). The reads (`core/prices.py`) have no fallback: no served file reads as no rows, and
`source_state()["reason"]` says why.

---

## 3. The sections below the table

### 3.1 Identity health (removed)

The Identity spine row, its **Fetch identity** button and the job behind it went with `core/identity/refresh.py`. The
builder's `spine/security` build writes the identity data; the identity card of section 2.0 shows it.

### 3.2 IBKR Gateway login state

The pair of the gateway shortcut in 2.7: that one is the link that logs you in, this one says whether
that login is still good. Answers "is the gateway still logged in, and if not, since when?". Its
session expires and is logged in again by hand, so the state alone is not enough: the card also says
when it dropped and when it was last up.

The two share a page, so they own separate id namespaces — the shortcut `ibkr-login` and
`ibkr-login-*`, this card `ibkr-state*`. One id in two places is invalid HTML, and an assertion on it
would pass against the wrong card; `test_the_two_ibkr_cards_share_a_page_without_sharing_an_id` keeps
them apart. The shortcut keeps its place above the help block because it is one line; this card is
several, so it sits with the other availability cards.

**The card reads a record, not the gateway.** `core/ibkr_login.py` keeps the readings in
`.cache/ibkr_login/state.json` (written `tmp` + `replace`), and the card reads that file and nothing
else. A probe on every Refresh would be a side effect this page must not have, and on a dead gateway
a timeout on every look. So the card's freshness is the job's, and a reading older than 90 minutes is
called out — "no check has run" means the schedule is not running, which is itself the useful fact.

**The probe is market-data safe.** `RC-IBKR-Login-Check` opens a TCP connection to the configured
host and port, sends the TWS API version handshake, and reads the reply. That is all: no account,
position, order or execution is ever asked for, and no request is sent past the handshake. No IBKR
library is a dependency; the handshake is a few lines of `socket` and `struct`, its shape read off
`ib_async` 2.1.0. Three readings, and the card's three states: the connection refused or timed out
(**Login needed** — the gateway is not listening), the port open but the handshake silent (**Port
open, the API is not answering**), and the handshake answered (**Logged in**, with the server version
as the evidence). A reply that arrives but cannot be parsed still counts as answered with the version
unknown: a framing mistake must never read as a false "down".

**No store table, so no schema bump and no live-change gate.** The dashboard process holds the single
DuckDB writer, and a probe meant to run every few minutes must never queue behind it or hold it. The
file survives a restart, which is what is required; it does not survive a `.cache/` wipe, and the card
then reads "no check has run yet" rather than inventing a history. An unreadable or malformed record
reads **unknown**, never "down".

**A weekly login expiry is not a failure.** The job exits 0 whatever it finds, so an expired session
does not turn its scheduler row red for something nobody broke. The state is the output.

**Off until it is switched on.** `RC_IBKR_LOGIN_CHECK` is empty by default: nothing is contacted,
nothing is recorded, and the card says so and names the variable. `RC_IBKR_HOST` and `RC_IBKR_PORT`
then default to `127.0.0.1` and `4001` — loopback, because the gateway's API port should not be
reachable off its own machine.

### 3.2a IBKR news feeds (#727)

Answers "are the broad-tape feeds (BRFG, DJNL) arriving, and if not, why and since when?". A logged-in
gateway is not enough for that: on 11 Nov 2026 the gateway was up all day while both feeds were refused with IBKR error 10197 ("No market data during competing live
session"), and only the unit's journal said so.

**The dashboard reads a record, not the gateway.** The listener (`module_news/tape.py`, the
`life-rc-news-tape` unit) is its own process and opens no DuckDB, so it writes
`.cache/news_tape/state.json` (`module_news/tape_state.py`, written `tmp` + `replace`): on every
connect and disconnect, on every ask and refusal, and with its 5-minute trigger. A headline is written
through at most once a minute.

**It is shown on the Grafana Fetch/Health board, not on this page** (avo, 12 Nov 2026: status lives in
Grafana; the page draws no card for it). The dashboard gives the board two things, both read from the
record and neither opening a socket: the metric `rc_news_feed_state` (section 9), which an alert can
watch, and the `news` field of the board head (`metrics.board_head`), which carries the words (the board
draws the states today; the words are served and not drawn yet, home-server follow-up): one lead
line, the worst feed state in a few words (so a connected gateway with every feed refused does not read
as green), the connection line and for each feed its state:

- **Refused** - IBKR's code and words, since when the streak began, how many times in a row, and when it
  is asked again (every 30 minutes). 10197 is explained in plain words: another session of the same IBKR
  user holds the live market data.
- **Live** - a headline has arrived since the last ask.
- **Subscribed** - asked, not refused within a minute, no headline yet. IBKR sends no confirmation of a
  news subscription, so a quiet feed and a working one look the same until a headline comes.
- **Waiting** - the listener is not connected to the gateway.

A record older than 15 minutes says the listener is probably not running, and no record at all says so
in words: neither reads as a refusal. In the metric a record that old reads `unknown` for every feed, so
a feed does not stay `live` while the listener is dead; with no record there is no `rc_news_feed_state`
series at all, and a record that is there but cannot be read counts under
`rc_metrics_read_errors_total{part="news"}`. `rc_news_tape_written_timestamp_seconds` is when the record
was last written (its age is `time()` minus it); it is absent while there is no record. A listener
started before the record existed writes nothing until it is restarted.

### 3.3 Backups (replaced)

The old card read the nightly backup and its retention rule. The weekly backup of `rcdata/backup.py` replaced that job
(8 Nov 2026); section 2.0 says what its cards show.

### 3.4 Automations panel

`core/automations.py` is the one registry of the scheduled tasks RevenueChaser owns, and the one
installer; its `REGISTRY` is the list of the rows. Three of them: `RC-Relatedness-OffPeak` (weekly Sunday 22:15, `scripts.board_fetch relatedness`: the board's whole-board Fetch queued on the dashboard with the 10 USD cap, #360, #1255), `RC-Relatedness-Score` (weekly Saturday 07:30, after `RC-SEC-Read`, `module_relatedness --score`: the service's new profile answers mirrored and every pair rescored, skipped when nothing is newer — both weekly on avo's word of 20 Nov 2026), `RC-ValueChain-Sync` (daily 04:20, after `RC-SEC-Read`, `module_value_chain --nightly`: the links rebuilt from the SEC layer through the dashboard). Each entry carries its schedule, the tables it
writes, whether it is off-peak gated, a log path under `.cache/logs/` and its run conditions (only the
ones a systemd timer and service honour, #579).

- **Nothing installs itself.** `default_install` only marks a row. Install, Enable, Disable, Remove
  and Run now are buttons on the panel, and Install, Remove and Run now ask for confirmation. Nothing
  installs on import, on dashboard start, on Refresh, on a GET or in a test.
- **Live state is polled, not baked in.** The board is a cached artifact, so the panel reads
  `GET /api/automations` on load, after an action and while a row runs.
  `POST /api/automations/<name>/<action>` takes a registry name and no other argument, and needs the
  header `X-RC-Panel: automations` exactly. Refresh of this board never calls the scheduler.
- **Stop (#165).** Each row carries a `stop` object: `can_stop`, `job_id`, `cancel_url`, `reason`. The only
  stop is the cooperative cancel that already exists (`POST /api/job/<id>/cancel`, #243): where the task queues
  its run in the dashboard (`scripts/board_fetch.py`, the Value Chain and SPX Gamma nights), the row names that
  job's id while it is queued or running, and `cancel_url` is that route. A queued job stops at once, a started
  one at its next checkpoint, never mid-write; a started job whose runner has no checkpoint is left to finish and
  the row says so, because the cancel route would refuse it anyway. A job the server's timer runs in a process of
  its own has **no** stop and the row says why (avo's decision, 20 Nov 2026): there is no `stop` action, no
  `Scheduler.stop` and no privileged verb, so nothing here can land in the middle of a DuckDB write.
- **Row state.** Not installed, disabled, enabled or running; the last result mapped (nought is ok,
  "not run yet" is neutral, running is running, anything else is red); next run, missed runs, and the
  age of the last success read from the task's log.
- **Exit codes.** A task's command exits non-zero when it locked out or failed. Only the Relatedness
  off-peak deferral exits nought. Exit 3 from a nightly writer means another run of that writer held
  its lock: nothing was written, and the next run picks it up.
- **The nightly chain.** An entry with `after=<registry name>` is a chained step: still its own task
  with its own daily time, which is its not-before time. When it starts, including on a catch-up or a
  Run now, it reads the predecessor's log and waits, up to
  `chain_wait_minutes` (default 120), for the predecessor's run of tonight: the newest run that
  started at or after the predecessor's last scheduled time. Exit nought releases the step. Any other
  exit, a step blocked in turn, or no such run in time blocks it: its command does not run, the log
  says `chain: blocked: <why>` and the task exits 5, so the row is red with the reason. A step must
  name an earlier registry entry with no cycles, fall nought to under twelve hours after its
  predecessor on the clock, follow a predecessor that runs daily, and wait a positive time shorter
  than its own time limit. `check_chain` runs on import.
- **Run log.** A task that writes tables leaves one `job_runs` row per run, `running` while its
  command runs and `done` or `error` after it; what the command writes carries that row's run id. The
  backup records none. The **Runs** tab (`/view/runs`) is the reader of that table, dashboard runs and
  scheduled ones together.
- **One scheduler backend.** The panel drives **systemd user timers** (#158), and only when
  `RC_SCHEDULER=systemd-user` is set: by
  default Linux reads every row as unavailable, as before, so a server whose jobs already run as
  system timers is never offered a second schedule. Whether a server opts in is the owner's decision.
  A value that is neither empty nor `systemd-user`, and `systemd-user` on a host with no `systemctl`,
  reads as unavailable too, but says so in one warning line instead of looking like a host with no
  scheduler (#191).
  Install writes `<name>.service` (`Type=oneshot`, the same `automations run <name>` command,
  `TimeoutStartSec` from the time limit) and `<name>.timer` (`OnCalendar=` from the entry's time and
  days, with the service's own `TZ` appended as the zone so the timer and the job read the same clock,
  `Persistent=` from "catches up a missed run") under
  `~/.config/systemd/user/`, then enables the timer; a systemctl failure puts back what it found —
  the files it overwrote get their old text, the files it created go, and a pair it created is
  disabled again so no `timers.target.wants` symlink is left behind.
  The service carries an allowlist of variables, never a copy of the environment (unit files are
  world-readable and `.env` puts the keys there): the three data roots as the dashboard resolved them,
  so a job writes the store and logs the panel reads, and `SPX_GAMMA_DATA_ROOT`, `RAW_STORE_BACKUP_*`
  and `TZ` when set. A host whose provider keys live in a file outside the checkout names that file in
  `RC_UNIT_ENV_FILE` (absolute path): the unit gets one `EnvironmentFile=-<path>` line, so systemd
  reads the values itself and none of them is written into a world-readable unit file. Not mapped: "wakes the PC" (a user timer cannot arm a wake alarm, and asking for
  one leaves it failed) and the restart counts (`Restart=on-failure` would re-run a chained step's
  exit 5 and a busy lock's exit 3, and could repeat provider calls). Enable and Disable switch the
  timer, Run now starts the service without waiting, Remove disables the timer and deletes both files
  even when systemctl cannot be reached. The row reads the timer's next run and the service's last
  exit code from one `systemctl show`; a failed timer is an error row; after the user's systemd
  instance restarted the exit code is gone and the result reads "—", while the last success still
  comes from the log, and its message names the `systemctl --user reset-failed` that clears it, since
  an error row carries no button. A user timer runs only while that user's systemd instance runs, so a server
  that runs logged off needs `loginctl enable-linger <user>` once, by hand.
- **Task names for scripts.** `python -m revenuechaser.core.automations names` prints the registry
  names one per line and never asks the scheduler, so a script that freezes or lists the tasks reads
  them from the registry instead of keeping its own list (#164).
- **Tests** use a fake scheduler; the end-to-end harness installs it, so no test reaches the real
  systemd. The Linux backend is tested through a fake `systemctl` and a temporary unit folder.

### 3.5 Board inputs

A Board inputs card is built from that board's own last rendered payload in `.cache` and never
recomputes the board, so the card and the board cannot disagree. The funnel shown is the one the
board itself emitted. Step kinds are `start`, `drop` (by design, or fixable with a Fetch button),
`note` and `result`, with `start - sum(drops) == result`. A **note** is shown but never counted: it
says something about names still in the funnel, sits between the start and the result, and may carry
a link to where its cause is shown. A note renders with a warning mark, a positive count and that
link, never a button: long store-writing jobs start only from Settings. A board whose payload emits
no funnel never asks for a Refresh to grow one, and a missing artifact reads as not rendered.

The classification universe is avo's own list, the spine's `my_universe` (avo 5 Nov 2026), and the
spine's Tiers A and B whole where the spine holds no such list (PR 2, avo 30 Oct 2026): a security
type is data a board filters on, not a cut of the universe. Each screening board has a type filter
(`OPERATING_ONLY`, a setting on Co-movement, Swing and Fundamentals; `core.universe.BOARD_OPERATING_ONLY`
holds every board's default, the set it read before PR 2). With the filter on, the board states the
three groups — funds and exchange-traded funds, blank cheque companies, and preferred shares, warrants
and units — as by-design drops after *No market cap*; with it off (Co-movement's default) they are notes,
*Kept, of which: …*, the kept names' type mix. Then, when kept names have no established type, the note
*Unknown security type — kept* links to Settings → Identity. A funnel persisted before PR 2 carries no
filter flag and reads as the filter on; one persisted before the type rows has no type rows and no note. The counts come from `universe_counts()`,
and the types are read with a separate query, never a join: a missing table answers with no rows, so
a join would silently empty the universe.

**What this board reads.** Each card lists one line per store table the board reads, in the same
language as the diagram below: the provider, then the dataset that owns the table, then the store
file pill and that dataset's coverage bar. The provider, the dataset's words and the store file come
from the registry index the table above already read, and the coverage cell is the one the dataset's
own table row shows, so the card and the table cannot disagree. The whole card is rendered from the
payload it was given and asks the store nothing.

A store table the registry does not place is said in words rather than left out: *not claimed by any
dataset*, or *claimed by more than one dataset*. Those are different facts, and the line says which.

### 3.6 Identity coverage (replaced)

The identity card of section 2.0 replaced this card (D9).

### 3.7 The data-flow diagram (replaced)

The Provider, Job and Store file diagram of the old inventory is no longer drawn. The flow diagram is the control
board's (section 2.0a).

---

## 4. The universe refetch (removed)

The universe job, its header button and its two routes went with the old store (#860). The builder's `spine/security`
build makes the universe.

### 4.1 Membership

The members are the names the SEC's ticker and exchange file lists on Nasdaq, NYSE, Cboe or the Texas Stock Exchange.
Over-the-counter rows and rows with no exchange are out (`rcdata/build/spine/tier.py`).

---

## 5. The newer-filing check

The builder's `sec/filings` dataset finds and stores new annual and quarterly reports
([`data_architecture.md`](data_architecture.md)). Value Chain's own sync command and its Settings button are gone; a
Value Chain Fetch downloads nothing while the fundamentals layer is served.

A fiscal year that is not a calendar year is not a bug. Compare the accession, never the year in a file name.

**Re-slicing the old corpus** is `python -m revenuechaser.module_value_chain --reslice-apply`: it re-slices every
filing stored in the old corpus from its stored document with no network. Look first with `--reslice-dry-run`.

---

## 6. External research — take or reject

Checked 2026-09-24. None of these replaces our own SEC client and filing picker.

| Source | What it is | Verdict |
|---|---|---|
| [nlpaueb/edgar-crawler](https://github.com/nlpaueb/edgar-crawler) | Download plus structured items for 10-K, 10-Q and 8-K. GPL-3. | **Do not vendor** (licence). We already pick the newest 10-K or 20-F from the submissions list and slice the two items we use. A 10-Q and 8-K item map would be a **new** corpus, not a freshness fix. |
| [pChitral/ETL-SEC-EDGAR-10-k-Filings](https://github.com/pChitral/ETL-SEC-EDGAR-10-k-Filings) | Management discussion to per-ticker comma-separated files. | **Reject.** The wrong section, file-based, and not a DuckDB store. |
| [psachdev/sec_data_downloader](https://github.com/psachdev/sec_data_downloader) | A thin wrapper around a paid filings interface. | **Reject.** We reach SEC directly; no paid proxy. |
| [Hoberg–Phillips Data Library](https://hobergphillips.tuck.dartmouth.edu/) | Academic product-description similarity, 1989 to 2023, annual lag. | **Not a filing fetcher.** Relatedness already profiles the live text. A possible later overlay to validate peers; never the source of truth, and its coverage stops in 2023. |

---

## 7. Not this board

- Merging with Implied Probability, Relatedness or Value Chain.
- Market-cap, sector or theme filters here.
- Scheduling inside the application. Scheduled tasks are systemd user timers, listed on the
  Automations panel.
- Downloading 10-Q or 8-K filings into the corpus.
- A one-click "refresh every dataset" button.
- The market store's datasets (`uw/spot_expiry_strike`, `market_series`; see "The market store" in
  [`data_architecture.md`](data_architecture.md)). Their `dataset_check` rows live in `ops.sqlite` and reach this
  page in PR 2 of the new data system (#206).
- Deleting or moving a backup file from the page.

---

## 8. Still hand-written

The Stage 2 and Stage 3 dataset tables in [`data_architecture.md`](data_architecture.md) are still
written by hand rather than generated from `core/datasets.py`. **Issue #146 is closed** (5 Nov 2026,
as done on its other three asks); the generator was never built, and this sentence used to say the
issue stayed open for it.

It should stay hand-written. Those rows carry writer rules, keys, column lists and reader histories
that `core/datasets.py` does not hold — a generator would replace documentation richer than the
registry. What the registry can own is the part of a row that restates a code value, and the one that
had gone stale is the `DB` column: `core/tests/test_doc_dataset_tables.py` holds every Stage 2 row
against `rawstore.MANIFEST`'s own `"db"` from now on, and carries the measured list of the rows that
still name a file #860 deleted. That list is #1209's work and the test makes it shrink, never grow.

---

## 9. Live in Grafana: `GET /metrics`

The page is the library: what data exists, where it comes from, its settings and the complex presses. The live
view of health and fetch is Grafana on homesrv (avo, 6 Nov 2026), fed by the dashboard's `GET /metrics`
(`module_settings/metrics.py`, Prometheus text format, scraped every 60 s on loopback). It reads only the ops store,
the backup manifests and the IBKR login record, so the route opens no store session. The one serving file it opens
is the live `spine.duckdb`, read-only, for the Tier A rows of type `unknown`, and only once per spine build: the
reading is kept until the builder swaps a new file in.
The builder timer is read in the background at most once a minute. A part that cannot be read leaves its family
empty and counts one `rc_metrics_read_errors_total{part}` (every part starts at 0); a dataset that cannot be read is left
out whole and counted under `datasets`, and the others still report. The scrape itself never fails.

The names are a contract with the Grafana boards; `core/tests/test_doc_constants.py` checks this list against the
code:

| Metric | Labels | What |
|---|---|---|
| `rc_queue_requests` | `status` | build requests queued and running now |
| `rc_run_elapsed_seconds` | `id`, `dataset`, `who` | how long a running request has run; `who` is `systemd`, `claude`, `unknown` or `lost` |
| `rc_run_limit_seconds` | `id`, `dataset` | its unit's time limit, when it has one |
| `rc_provider_calls_today` | `provider` | calls on the New York day |
| `rc_provider_day_cap` | `provider` | our day cap |
| `rc_provider_failures_today` | `provider` | failed calls on the New York day |
| `rc_provider_rate_limited_today` | `provider` | HTTP 429 answers on the New York day |
| `rc_need_reads_today` | `need` | requests answered for a need on the New York day, every process together |
| `rc_dataset_state` | `dataset`, `kind`, `state` | 1 for its state: fresh, unchanged, late, stale, never |
| `rc_dataset_last_check_result` | `dataset`, `kind` | -1 never ran, 0 changed or unchanged, 1 skipped, 2 failed |
| `rc_dataset_checked_timestamp_seconds` | `dataset`, `kind` | the newest check's day |
| `rc_dataset_paused` | `dataset`, `kind` | 1 when its schedule is paused |
| `rc_dataset_mode` | `dataset`, `kind`, `mode` | 1 for the mode the hourly pass runs it in: off, raw, parquet, full |
| `rc_dataset_open_issues` | `dataset`, `kind` | open build issues |
| `rc_dataset_coverage` | `dataset`, `kind` | the share the newest check that built reported (`spine/security`: Tier A with a CUSIP); absent when it reported none |
| `rc_spine_tier_a_unknown_type` | | Tier A rows of security type `unknown` in the live spine (#1334: under 30); absent while there is no spine file |
| `rc_price_revisions_30d` | `source` | bars of the live prices file a later run replaced in the last 30 days (`price_revision`, by `revised_at`); absent while there is no prices file |
| `rc_price_revisions_close_moved_30d` | `source` | of those, the bars whose close moved more than 1 % against the served bar of the same id and day: a restated price, the one number shown red (#1423) |
| `rc_builder_last_run_timestamp_seconds` | | when the builder last started a run |
| `rc_builder_timer_on` | | 1 on, 0 off, absent when not known |
| `rc_backup_newest_timestamp_seconds` | `kind`, `step` | the newest backup of a kind, per backup step (`duckdb`, `boards`, `ops`, `uw-raw`, `edgar-docs`); the old store's files are not reported |
| `rc_switch_on` | `name` | the fetch and backup switches and the eight `file-<kind>` switches |
| `rc_ibkr_state` | `state` | 1 for the gateway's login state: up, silent (port open, API not answering), down, unknown, not_set; any other text reads unknown |
| `rc_news_feed_state` | `feed`, `state` | 1 for an IBKR news feed's state from the listener's record: refused, live, subscribed, waiting, unknown; any other text reads unknown |
| `rc_news_tape_written_timestamp_seconds` | | when the news listener last wrote its record; absent while there is none |
| `rc_news_lane_fresh_timestamp_seconds` | `lane` | when the newest headline of a News lane (`market`, `stocks`, `x`) was fetched; absent for a lane with no row |
| `rc_news_lane_ok_timestamp_seconds` | `lane` | when a News lane last came back with nothing refused; the `market` lane's is the listener's own last write |
| `rc_news_lane_late_after_seconds` | `lane` | how long that lane may go without one, from its own cadence (`market`: the listener's own staleness); the Grafana rule reads it instead of a limit of its own |
| `rc_news_window_newest_timestamp_seconds` | `table` | the newest story of a served news window (`market_news`, `company_news`) in the live market file, 0 when it is empty; read once per market file. These windows may empty without refusing the `market` swap (#2600), so the Grafana rule "RC news window running dry" fires first |
| `rc_threshold` | `name` | the page's alarm thresholds, from `control.py`, so an alert rule does not retype them; the spine health alerts read `spine_coverage_min` (the screen's coverage target), `spine_tier_a_unknown_max` and `spine_issues_rise_share`, the news window alert `news_window_alert_days` |
| `rc_metrics_read_errors_total` | `part` | readers that failed since the dashboard started |
| `rc_metrics_build_seconds` | | what the scrape cost |

`GET /api/settings/status` (`metrics.board_status`) is the status the page used to draw as cards, as JSON for the
Fetch/Health board (#715): `providers` (calls, failures and HTTP 429 today, the week, our day cap, the newest UW
sample), `cross_check` (the stored second-source report per field) and `boards` (each board's newest run against
the files live now). A part that cannot be read is `{"error": ...}` and the others still answer. It opens served
DuckDB files, which the scrape never does, so it is asked when the panel is looked at and is not part of
`/metrics`.

`GET /api/settings/requests?limit=<n>` (`metrics.request_rows`) is the per-request log, newest first by the time
the request was made (at most 1,000 rows an answer): the table the Grafana Logs board flows. It writes the
dashboard's own unwritten rows first, so the page's reads are there at once; the builder's rows arrive at most a
minute after they were made. The daily counters beside it are unchanged.

`GET /api/build/datasets` lists every dataset the builder knows (`name`, `kind`, `attended`, `providers`): the
allow-list for the Grafana buttons.

`GET /api/build/datasets?detail=1` (`metrics.datasets_detail`) adds each dataset's health and fetch settings, and
for the Grafana Jobs board's rows (avo, 23 Nov 2026): `about` (one line of what it fetches, from its
`DatasetCard.about` in `rcdata/needs/screen.py`, else its label), `group` (`build` for the dataset that builds the
served tables, else its cadence) and `order` (its place in its kind's flow: the sources slowest cadence first, each
in registry order, the build last), `took_s` (the own seconds of its last run that was not skipped), `rows`,
`coverage`, `coverage_target`, `checks` and `recent` (Settings' checks and last three checks) and `issue_kinds`
(open build issues by kind, the most first, the newest ten of each, and `issues_url`), and `label` (its short
name on the board, `DatasetCard.short`, else its card's label). `GET /api/build/issues/<dataset>?kind=<kind>`
(`metrics.issue_list`) is the whole open list, of one kind or all, newest first, at most 5,000 rows. A pass fetches its members one after another
and builds the kind once, so a member's run row spans the others' work: each member's step clock reads `waiting`
while another member fetches or builds (`base.WAITING`), and `took_s` is every step but that one
(`base.own_seconds`). A run recorded before `waiting` existed counts its wait in its `parquet` step.

`GET /api/build/served/<kind>` (`newdata.served`) is one served file whole: `schema_version` (the file's own
version row), `build` (`build_id`, `built_at`, `mode` and the manifest and audit numbers), and `tables` and `views`,
each `{name, rows, rows_status, columns: [{name, type}]}`, the build's bookkeeping left out. A **table**'s rows are
counted on the call, which DuckDB answers from metadata in about a millisecond even at 14 million rows
(`rows_status: "counted"`). A **view**'s are not: counting a view runs the view's query, measured 21.26 s cold and
11.63 s warm for `prices.price_bars_daily`, over the 15 s a Grafana call is allowed on its own, so the card gives
`rows: null` with `rows_status: "not_counted"` and the count belongs to `GET /api/build/served/<kind>/count/<name>`
(`newdata.served_count`), which has its own hourly cache entry and a deadline
(`newdata.COUNT_TIMEOUT_S` seconds, a timer that interrupts the connection, because DuckDB has no statement
timeout) and which no board waits for. A count that is interrupted, or a view whose query fails on what it reads,
answers `rows: null` with `rows_status: "not_counted"` rather than a number nobody can trust. For the same reason `build.changed` — how many Parquet
files now differ from the manifest the file was built from — is `null` with `changed_status: "unknown"` unless a
caller asks for the walk (`_build_of(..., scan_parquet=True)`): `dirty.scan` globs every `*.parquet` of the kind
and stats each one twice, which measured 127.07 s cold for `sec_forms`, whose Parquet is one folder per CIK
(#1535, #1549). Unknown is said rather than a zero, because a zero reads as "nothing changed" to whoever is
deciding a swap. A cache miss is computed once: a second caller that arrives during one waits for its answer
instead of starting its own read. The spine adds `tier_rule`,
`identity` (the funnel Settings draws, with `spine/security`'s open issues), `tiers` (`{A, B, C, D}`) and
`my_universe` (Settings' card plus `by_tier`, `entered_names` / `left_names` of its last change day and
`rule_values`, the rules file with its entry and exit floors). `GET /api/build/served/<kind>/sample/<table>`
(`newdata.read_served_sample`) is six real rows of one table or view, newest first where the table has a date
column. Both are one `serving.open_read`, closed before the answer, and read the file at most once an hour per
build. A kind that is not served or a name the file does not hold is 404, a file not built yet 409, a file that
cannot be read right now 503.
