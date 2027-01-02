# Data Architecture — RevenueChaser

> **#860, 15 Nov 2026: the old store files are gone.** `.store/raw.duckdb`, `edgar.duckdb`, `history.duckdb` and
> `.store/prices.duckdb` were removed with every code path to them, in one PR, and no data was moved across. The
> store keeps only the board files, `.store/boards/<board>.duckdb`; the boards read market data from rcdata's
> serving layer under `RC_MARKET_DIR` (its `prices.duckdb` there is a different, new file).
> `core/tests/test_no_old_store.py` fails any code that names an old file, sends a store call to one, or imports a
> module removed with them.
>
> The sections that carried the old layout were rewritten for this one (#1167): **The two data folders**,
> **Storage layout** and its **Result history** note (there is none, and nothing replaced it), the schema stamp
> under **Storage format inside the store**, **Stage 5 — Serving** and the file layout under **Concurrency
> model**. What is left to do is named where it stands: the `DB` column of the Stage 2 and Stage 3 tables is
> stale for the rows that name no `rawstore.MANIFEST` table (#1209), and a mention of one of the four files
> elsewhere below is provenance — the issue or measurement a number came from — not the current design.

This document describes the data pipeline and where data lives at each stage.
Companions: [`data_retrieval.md`](data_retrieval.md) for how data gets in and
out (Fetch vs Refresh), [`e2e_testing.md`](e2e_testing.md) for how that is
verified.

The guiding principle: **one DuckDB file per board for everything the app itself writes**
(`.store/boards/<board>.duckdb`, and `boards/watchlists.duckdb` for avo's own lists), **the market data read
from rcdata's serving layer** under `RC_MARKET_DIR`, which the builder rebuilds from Parquet, **clearable
`.cache/` for regenerable outputs, and files only where files are intrinsically better** (immutable audit
artifacts, downloaded binaries and the raw `edgar_docs/` HTML tree). The three files for raw and derived data
this paragraph used to name, and the fourth for result history, went with #860 — see the banner above.

The Discord archive was a fourth store file until October 2026. It is now its own app
(`discord-archive`), with its own database, schema version and backup, because nothing here ever
read it for analysis.

## Decision note — the needs layer: built (PR #290); filling not yet (avo, 2026-10-29, renamed 2026-11-01)

The bridge between the dashboards and the store is **the needs layer**, `rcdata/needs/`: a board asks for a
named need with `needs.ask(need)`, and the layer serves it from the store with its freshness, coverage and
provenance. It was built in PR #290 (the catalog, the `ask()` envelope, `summary`, the board declarations and the
Settings / Data screen), and renamed from `rcdata.api` / `api.get` in #329 (`GET /needs`,
`GET /needs/<need>`; the old `/api/data` routes are gone). **What is not built is the filling:** `ask()`
accepts only `fill="never"`, so a missing or stale need is reported, never fetched, and nothing enqueues a
fill on demand yet. The order avo set still holds for that part: finish the setup, purge the data, run the
backfill, then add the on-demand fill, so its final shape is settled by real data rather than guessed. The
design it follows is `/mnt/project-files/earnings_bridge/2026-10-29_internal_data_api.md`; earnings dates
are its first use case, not the whole design. Its locking follows the concurrency model below rather
than adding a scheme of its own: a file lock (`core/job_lock.py`) where liveness matters, an
`ops.sqlite` row under `BEGIN IMMEDIATE` for shared state and for collapsing concurrent fill
requests, the existing `Pacer` and `DAY_CAPS` for provider rate and budget, and no leases while
homesrv is the only runtime (avo asked for mutex and semaphore to be worked out; that section of the
design file holds it).

**What a purge loses for good.** The backfill cannot bring these back, so the purge decision has to
cover them first:

- the SPX Gamma raw days (`spx_raw_days` and `spx_raw_files` in `.store/boards/spx_gamma.duckdb`; the old tree
  `<store>/spx_gamma/raw/<date>/` until it is imported): UW serves only recent days (see Storage layout);
- the UW options data observed inside its window (`option_strike`, `option_expiry`, `option_print`,
  the UW rows of `iv_daily`, `er_options`): a past evening cannot be observed again, and the raw
  retention hook already removes the older `option_list/` and `er_options/` raw folders;
- `ibkr_shortable`: IBKR's public short-stock file is one snapshot per read, with no history served;
- the analyst-estimate snapshots behind `estimate_latest`, three a week: a past day's snapshot cannot be
  asked for again;
- `fundamental_revision`: it is the difference between two consecutive monthly Compustat snapshots,
  so without the earlier snapshot the revision cannot be recomputed (unless WRDS serves that
  publication date for the library in question);
- `forecast_ledger` (in `boards/forecast.duckdb`): our own forecasts, which no provider ever served. The
  result history that stood beside it here went with `history.duckdb` (#860); nothing records a board run's
  rows any more — see **Result history** under Storage layout;
- the Drive mirrors (see Backups): they cannot be fetched again either.

## The two data folders — read this first (for future maintainers & AI)

| Folder | Semantics | May you delete it? |
|---|---|---|
| **`.store/`** | **DURABLE.** Everything in `.store` is the source of truth. It holds the **board files** and nothing else — `.store/boards/<board>.duckdb`, one per board, plus `boards/watchlists.duckdb` (avo's own lists), and the tiny `.rc-proc-<pid>` presence markers and `*.lock` job locks beside them (see Concurrency model). The four files this row used to list — `raw.duckdb`, `edgar.duckdb`, `history.duckdb` and `.store/prices.duckdb` — are gone (#860): the market data the boards read is rcdata's serving layer under `RC_MARKET_DIR` (see The market store), so `.store` keeps only what the app itself writes. Raw 10-K/20-F HTML is the one file-based durable artifact, under `edgar_docs/{cik}/{accession}.html.gz`. The board files grow over time and CANNOT be regenerated from the app — losing them loses the watch lists, which nothing can rebuild, and what only accumulates (one Rotation snapshot per date, one Co-movement run per as-of date, the forecast ledger) — and the raw filings. | **NO.** Treat like database files. Back them up (`rcdata backup`, the weekly job: the serving DuckDBs, `boards/*.duckdb`, the ops state, the UW raw files and the SPX Gamma tree, and the `edgar_docs/` tree as a zip; `watchlists.duckdb` also gets a daily copy); never `rm -rf`. |
| **`.cache/`** | **ARTIFACTS.** Fully regenerable outputs: `*_latest.html` dashboards, `*_latest.json` payloads, PNGs, timestamped archives, and downloaded SEC 13F source zips. | **YES.** Delete any time; re-running the relevant module regenerates everything. |

Rule of thumb: if deleting it loses *history* or *ingested* data → it belongs in
`.store/`. If deleting it only costs a re-run → it belongs in `.cache/`.

### Test and harness isolation

Both roots are **relocatable by environment variable**, read once in
`core/config.py`:

| Env var | Overrides | Default |
|---|---|---|
| `RC_STORE_DIR` | `DATA_DIR`, and therefore `rawstore.STORE_DIR` and every board file under `<store>/boards/` | `<repo>/.store` |
| `RC_CACHE_DIR` | `OUTPUT_DIR` / `CACHE_ROOT` | `<repo>/.cache` |
| `RC_EDGAR_DOCS_DIR` | `EDGAR_DOCS_DIR` (raw 10-K/20-F HTML tree) | `<repo>/edgar_docs` |
| `RC_MARKET_DIR` | `MARKET_DIR`: rcdata's serving DuckDB files and `ops.sqlite` — what the boards read (see The market store) | `<repo>/.market` |
| `RC_MARKET_RAW_DIR` | `MARKET_RAW_DIR`: the builder's raw downloads and Parquet, which are fetched again rather than backed up. The default is for imports, reads and the tests: a **fetch** refuses while this variable is unset (#1557) | `<repo>/.market_raw` |
| `RC_BACKTEST_DIR` | `BACKTEST_DIR`: the Backtest board's price file 1998 to 2016 and its self-check (#2325), built by hand from the Parquet above (`module_backtest/panel.py`) and only read by the app; built again rather than backed up | `<repo>/.backtest` |

They are read **at import**, and that is deliberate rather than incidental. Some
twenty module-level constants derive from these roots — `app/runners.py`'s
`*_LATEST`, `core/rawstore.py`'s `STORE_DIR`, every module config's paths — and
several modules re-bind them into their own namespace, so monkeypatching the
origin after import reaches only some of them. Setting the variable before the
first RevenueChaser import is the only redirect that reaches all of it.

Consequences worth knowing:

- The pytest suite sets both in `pytest_configure`, so **no test can touch your
  real `.store/` or `.cache/`**. Before this, a route test hitting `?refresh=1`
  would unlink real rendered boards.
- The end-to-end harness sets them per test and runs the dashboard as a
  subprocess (see [`e2e_testing.md`](e2e_testing.md)).
- Unset, everything resolves to the repo-local defaults exactly as before.

If you add a path constant, derive it from `OUTPUT_DIR`/`DATA_DIR` — never from
`BASE_DIR` directly, or it will escape the redirect. `core/tests/test_store_layout.py`
enforces this.

## Classification (sector and industry) — single source of truth

`core/gics_map.py` is the **only** place sector labels are defined. Since Phase 1 (#265, #266) classification is
**UW's two levels**: the sector is one of UW's own 11 Morningstar names (Basic Materials, Communication Services,
Consumer Cyclical, Consumer Defensive, Energy, Financial Services, Healthcare, Industrials, Real Estate,
Technology, Utilities) and the industry is the provider's text of the same row. The GICS tree (groups,
sub-industries), `resolve_gics`, the industry alias table and `core/identity/gics_tree.py` are gone.

- `canonical_sector(raw)` maps a vendor or older spelling onto the Morningstar name through `SECTOR_ALIASES`
  (the old GICS names `Information Technology`, `Health Care`, `Financials`, `Consumer Discretionary`,
  `Consumer Staples`, `Materials` are adapter keys now); anything else reads `Unclassified`.
  `module_sec_13f/engine.py` re-exports it for legacy imports.
- `sector_path(sector, industry) -> [sector, industry]` is the filter path (`filter_fields()["gics"]`);
  `GicsPath(sector, industry)` is what `core.universe.spine_gics()` / `gics_of()` return. Everything that *reads* a
  stored value treats `Other` and `Unclassified` alike and emits `Unclassified` (`gics_map.UNCLASSIFIED`,
  `is_unclassified`).
- **No other module may define its own sector map.** Vendor strings are adapter keys inside `gics_map` and must
  not be stored or displayed as a sector.
- Non-equity instruments (crypto, indices, macro) are **not** sectors: the 13F universe meta
  (`module_sec_13f/universe_info.py`) carries an asset class for them and their sector is unknown
  (`Unclassified`).
- Every board reads `sector` + `industry` on its cards; `equity_universe` carries them as typed columns
  (`ticker_scores` keeps its old `industry_group` / `sub_industry` columns, written NULL), and the
  `index_tickers` VIEW exposes `name`/`sector` by joining `index_constituents` to `equity_universe`. Screener tabs
  expose a cascading **Sector → Industry** filter through the shared filter bar
  (`core/static/rc_filters.js`, `FILTERS_JS` / `FILTERS_CSS` in `core/reporting_common.py`), which has the two
  levels.
- Rotation board: sector ETF rows (named like the Morningstar sectors) expand to a cap-weighted
  sector → industry tree built from `equity_universe` (`sector_etf_trees`), not a 10-name ETF snapshot;
  theme/region/bond rows keep their ETF holdings.
- The shared universe and its classification come from **the identity spine** (`spine.duckdb`, below), built by the
  builder's `spine/security` dataset. The boards read them through `core/universe.py` (`spine_gics`,
  `filter_fields`). The old identity master (`security_master` in the board store, its refresh job and its
  `POST` route) went with #860.

Schema version `13` (`_SCHEMA_VERSION` in `core/rawstore.py`; v3 added
`industry_group` / `sub_industry`, and `equity_universe` also gained
`industry`; v6 added the identity master tables `security_master`,
`identity_conflicts`, `identity_source_cache` and `identity_runs`, issue #85, and `board_settings`, issue #40; v7 added
`relatedness_profiles.attempts`, issue #114 (that table is retired since #1520); v8 added the `job_runs` table, issue #124 PL5 (it went with `raw.duckdb`; the run log is `job_runs2` in the ops store since #1205, see Jobs below),
`edgar_financials.fetched_at`, issue #161, the `price_bars_daily` table, issue #156, `catalyst_events`, issue #3,
`orphan_designations` / `orphan_lookups`, issue #190, and the shared `forecast_ledger`, issue #128 —
manifest only, no writers yet; #164; v9 added the four SIC columns of `security_master`, issue #272; v10 added the 22 G1 tables of #292 (manifest only, no writers yet); v11 was the history redesign C: 8 `<table>_changes` tables in `raw.duckdb` and `result_runs` plus 16 run-keyed row tables in `history.duckdb` (`core/history.record_run`) — **all of them gone with those files (#860)**, and none replaced; what is left of each is below (change history: the board files' own `history_mode`; result history: none, see Storage layout) — the key rebuild of `price_bars_daily` (`date` becomes `session_date`) and `orphan_lookups` (key `(ticker, session_date)`), and new columns on `theme_runs` and `leaps_flow_prints`; v12 expands the 13F ingest store to non-lossy INFOTABLE rows, adds COVERPAGE/SUMMARYPAGE fields to `sec13f_submissions`, makes `sec13f_holdings` keyed on `(accession, line_no)` and adds the derive-side VALUE-units rescale (#208); v13 adds the nullable `relatedness_profiles.profile_json` / `label_source` (the Relatedness v2 profile, #401; that table is retired since #1520) and the `relatedness_embeddings` table (manifest only, its writer is Step 2)). Adding manifest columns auto-migrates via
`ALTER TABLE ... ADD COLUMN`; the whole manifest (renames, merges, views,
column additions, compressed-column rebuilds) is applied on each process's
first store call — see "Schema on first use" below. `equity_universe.next_earnings_date TEXT` (Phase 1,
#265) is such a column, and so are the six FIGI columns of `security_master` (#267, no bump), its four SIC
columns (#272, the v9 bump), its four identifier columns (`cusip`, `cusip_source`, `isin`, `isin_source`, #127, no bump) and `fetched_at DOUBLE` on `chain_meta`, `leaps_cache`, `rotation_holdings`, `sec13f_security_meta` and `ticker_themes` (#127, no bump; NULL on rows written before the column reads as unknown, never as age 0): they are added by that `ALTER TABLE` on the first store call; the version is a label
written to `migration_manifest`, and the bump is what makes the change a gated one (manual `.store` checkpoint, see
below).

Each store file carries its own schema stamp (#26 PL7-a): a `store_schema` row, key `schema_version`, equal to `_SCHEMA_VERSION`. The ensure path writes it when the row is absent or older than the code, and leaves a newer stamp as stored; an upgrade of an older stamp is a warning and keeps the old value in the same table (`upgraded_from`, `upgraded_at`), so a restored older file leaves a trace. `rawstore.store_schema_mismatch()` lists those (`db`, `file`, `stored`, `code`); a read logs a warning and does not raise. An existing file with no stamp is stamped with the current version on that first ensure — an already-wrong file would be marked current; `schema_drift()` remains the backstop for a retyped column, a changed key or an extra column. The table is additive (`CREATE TABLE` plus one row) in each of the board files (`rawstore._SCHEMA_FILES`, which is `BOARD_DBS`); a board file is made by the schema apply and carries its stamp from birth. It does not bump `_SCHEMA_VERSION` and does not need a Drive checkpoint.

Refusing writes on a mismatch is off (#26 PL7-b). `SCHEMA_REFUSE_WRITES` in `core/store_schema_refuse.py` is `False`. Set `RC_STORE_SCHEMA_REFUSE=1` to refuse a data write when that file's stamp is ahead of this code: newer, or not a version number. A file with no stamp is not refused: the ensure stamps it current. The same check runs before the ensure, so an old checkout never renames, merges or ALTERs a newer file; the ensure then logs one warning and the writes are refused. A refused write is also a skipped `job_runs` row (the run log goes quiet while jobs fail), so read the Server log first. `store_schema_mismatch()` opens the files read-write, so run the gate check with the dashboard stopped or on the fresh backup copy. Readers still only warn. `RC_STORE_SCHEMA_OK=1` is the escape for a deliberate migration: writes are allowed and the warning is suppressed. The exception is `StoreSchemaMismatch`; it names the file, the stored version, the code version and `python -m revenuechaser.rcdata restore --step boards --latest <board> --live`. It does not run at import. Leave the switch off unless that refusal is intended.

## Storage layout

| Path | Contents | Clearable? |
|---|---|---|
| `.store/boards/<board>.duckdb` | **The whole durable store (#860).** A board's own tables, written only by that board's package, incrementally (DECISIONS S9, S16); a MANIFEST table with `"db": "<board>"` lives only there. The board files today (`rawstore.BOARD_DBS`): `news`, `welcome`, `relatedness`, `comovement`, `asymmetric_growth`, `swing_potential`, `fundamentals`, `sector_rotation`, `forecast`, `spx_gamma`, `sec_13f`, `watchlists`, `value_chain`, `credit_report`, `portfolio`, `backtest`. Each is made by the schema apply with its own `store_schema` stamp, and the writer's presence marker sits beside it. One file here is not a board result: `boards/watchlists.duckdb` (#786) holds avo's own watch lists, typed by hand and not regenerable from any source. It sits here for the one writer, the peer lock, the schema stamp and the `boards` backup step, and for nothing else: it is never rebuilt and never written whole | No — durable, and `watchlists.duckdb` is the one that cannot be regenerated |
| `edgar_docs/{cik}/{accession}.html.gz` | Raw 10-K/20-F HTML (the durable raw-document record; keyed by CIK + accession). Dir via `RC_EDGAR_DOCS_DIR` | No — durable; backed up as a tree |
| `.cache/sec_13f/*_form13f.zip` | Downloaded SEC 13F source archives, left by the retired dashboard ingest (G9); the builder keeps its own under `raw/sec/13f_sets/` | Yes — nothing reads them |
| `.cache/` | All regenerable outputs: `*_latest.json`, `*_latest.html` (flat and nested), PNGs, timestamped archives | Yes — delete anytime; re-run regenerates |
| `<RC_STORE_DIR>/spx_gamma/` (override `SPX_GAMMA_DATA_ROOT`; `module_spx_gamma/data/` until S4, #38) | The SPX Gamma board's old data tree: the UW files per date under `raw/<date>/` with their `manifest.json`, `brier.json`, `spx_gamma_gex_history.json` and `latest.json`. Its durable part now lives in `.store/boards/spx_gamma.duckdb` (the five `spx_*` tables, written only by `module_spx_gamma/store.py`; SPX Gamma review 9 Nov 2026, D1-D5), and the tree is that file's import source: `python -m revenuechaser.module_spx_gamma --import-tree [--apply] [--legacy PATH] [--extra-gex FILE ...]` (dashboard stopped) reads it in, a dry run by default, idempotent by key, every file's sha256 checked against its manifest, deleting and moving nothing; with `--apply` it then rebuilds the parsed files, charts and reports of every stored day. The board's regenerable files (a Fetch's `staging/` folder, parsed files, charts, reports, the history pull's `history_pull/` run files) go to `SPX_GAMMA_DATA_ROOT` when set, else `.cache/spx_gamma/` (`config.DATA_ROOT`); `config.TREE_ROOT` is the tree. The tree stays until avo's word after the board file's first verified weekly backup (PR 4) | No — durable until imported and the board file is backed up. Copied by the weekly uw-raw step until PR 4 |

### Result history

**There is none, and nothing replaced it.** `history.duckdb` held `result_runs` (one header row per board run)
and 17 run-keyed row tables that mirrored what each board had just shown; `core/history.record_run` and every
`module_*/history.py` wrote them. The file and all of that code went with #860, so a board's own file now holds
only its **current** rows, and a past run's rows cannot be read back. Two capabilities went with it, and are
named here rather than described as if they still worked:

- **the per-run record of what a board showed** — the Financials board's "render the newest stored run" Refresh
  (#385 FIN-4) and the Rotation / Money Flow "keep the newest complete session" fallbacks read it;
- **the per-run provider-health row** (`result_runs.provider_health`, PH-1).

What remains is the **job run log**: one row per run of every writer in `job_runs2` in the ops store, read by the
**Runs** tab (see Jobs). It records that a job ran, its steps and its outcome — not the rows it produced.

## Pipeline stages

### Stage 1 — External acquisition (network)
Providers pull from Unusual Whales, yfinance, SEC EDGAR (XBRL companyfacts, 13F
ZIPs), FRED, OpenFIGI. Nothing is persisted at this
stage except caches (Stage 2).

> **Every row of the next two tables names a table or a view that exists (#1209).** The `DB` column names the
> file it lives in: a board file for a board's own table, or a serving kind (`spine`, `prices`, `fundamentals`,
> `ownership`, `market`) for a row rcdata serves. A row marked `(VIEW)` is a **bridge view** rcdata creates under
> an old `raw.duckdb` name on purpose (decision D4), so a reader written against the old store keeps working; each
> keeps the old column list, with NULL of the old type where the new source has no value. The caches of the four
> files #860 deleted are not listed one by one any more — the `*(removed)*` and `*(retired with the old files)*`
> rows say where their data went instead. `core/tests/test_doc_dataset_tables.py` holds every row against the code:
> a row may name a `rawstore.MANIFEST` table, a serving table (`rcdata/read.DATASET_OF_TABLE`) or a bridge view,
> and nothing else.

### Stage 2 — Raw caches (written at fetch time)
Cached in the board file of whichever board fetched them (the `DB` column below names it), so re-scans reuse
data instead of re-hitting rate-limited APIs. Each row carries a `fetched_at` timestamp; readers apply a TTL and
refetch on expiry. `no_fetch=True` (model-only mode) reads regardless of age and never touches the network. The
caches that lived in `raw.duckdb` and `edgar.duckdb` went with those files (#860); what a board still needs from
them it reads from rcdata's serving layer instead (see The market store).

| Table | Content | DB | TTL |
|---|---|---|---|
| *(removed)* | The caches of the deleted files, each named in `rawstore.RETIRED_TABLES` with the issue that took its last reader: `ticker_payload_cache`, `swing_ohlc`, `quote_snapshot`, `vendor_valuation`, `sec_company_tickers`, `sec_company_sic`, `sec_exchange_file`, `sec_mf_file`, `sec_submissions_cik`, `sec13f_enrichment`, `sec13f_ticker_names`, `cusip_ticker`, `identity_source_cache`, `leaps_cache` and `leaps_flow_prints`. Their writers went with them (`core/quotes.py`, `core/sec_files.py`, `core/sec_submissions.py`, `core/vendor_data.py` and the rest of `test_no_old_store.REMOVED_MODULES`) | — | — |
| *(retired with the old files)* | The Stage 2 rows #1209 dropped, with what holds the data now. **Gone with no live home:** `catalyst_events`, `orphan_designations` / `orphan_lookups` (the Biotech board was never built, so nothing ever wrote them), `tradewhisperer_*`, `sec13f_edgar_backfill`, `sec13f_filers` (manifest only, never written; the ownership store's `sec13f_filings` is the live record), `source_checks` and `price_checks` (the builder keeps its own per-dataset state in ops, `dataset_check`). **Served elsewhere now:** `edgar_documents` → the gzipped filings under `EDGAR_DOCS_DIR` (`core/edgar_docs.py`) with `filing_item` / `filing_section` for their metadata; `sec13f_security_meta` and `identity_cusip` → the spine's `security` (and `sec13f_cusip_map` for the 13F CUSIP map); `etf_holdings` → the spine's `etf_holdings` and `etf_holdings_nport`, the whole list per fund rather than a top 10; `watchlist` → `wl_list` / `wl_item` in `watchlists.duckdb` and the stock watch list in ops (D5); `earnings_history` → `earnings_reported` / `earnings_report_history`; `macro_series`, `vol_index_daily` and `cftc_cot` → the market store's `market_series` (mapped by name in `rcdata/needs/screen.RETIRING`); `economic_calendar` → the market store's `economic_event` (`public/economic_calendar`, hourly; retired 11 Nov 2026); `ownership_snapshot` → the prices store's `shares_class` for shares outstanding, while the ownership store keeps the filings themselves (`sec13f_ticker_period`, `beneficial_ownership`, `insider_transactions`) instead of Yahoo's two percentages; `vendor_financials` → nothing: the Financials board reads the SEC's own facts (`fundamental_fact`), so a vendor-only card has nothing to render (#860) | — | — |
| `edgar_financials` (VIEW) | **A bridge view (D4), not a cache.** The old companyfacts row per ticker, served by `fundamentals.duckdb` over `fundamental_fact` and `fundamental_company` (`rcdata/build/fundamentals/tables._financial_view`): `annual` and `quarterly` as JSON record lists in the shape `sec_edgar.extract_*` wrote, with `period_ends` / `filed` / `accn` maps, plus `meta`; a field with no value has no key, and a preliminary row (no accession) is left out. The board's own reads go through `core/fundamentals_layer.py`, not this view | fundamentals | — |
| `price_bars_daily` (VIEW) | **A bridge view (D4).** Daily bars per `(ticker, session_date)` in the old column shape, served by `prices.duckdb` over `price_bar_daily` joined to `security_symbol_now`, with the split factor applied to OHLC and volume and the total-return factor to `adj_close` (`adj_source` `prices/adj_factor`); index rows are left out, and `split_ratio` is NULL. `fetched_at` and `run_at` are the serving file's `built_at`, so they age with the build, not with a fetch. Readers (windowed by SQL, K8a): Swing and Fundamentals (#383 R3), Asymmetric Growth's momentum (#380 S4), Co-movement and the Relatedness peer market (`module_comovement/ohlc.py` `price_frame`, #379 D01), and the Earnings Fetch's reaction window (`module_earnings_radar/stored_inputs.ohlc_bars`, #372 E5e) | prices | — |
| `rotation_holdings` | Per-ETF holdings + RS rows for today. `fetched_at DOUBLE` (#127); NULL on older rows is unknown, never 0 | sector_rotation | same-day |
| `equity_universe` (VIEW) | **A bridge view (D4).** The shared US universe in the old column shape, served by `spine.duckdb` over `security` (tiers A and B) with the old membership rule (#264); market cap, price and the quote are NULL of their old type, because they are market data and not identity, and the type filter stays with the reader. The boards' universe is `core/universe.py` over the spine — `RC_UNIVERSE_SOURCE` and the old table's path are gone (#642 PR 6) | spine | — |
| `comov_runs` / `comov_nodes` / `comov_members` / `comov_lag` | Co-movement board: dated return-cluster runs, clusters, members; groups formed a quarter earlier with their held-out-quarter test | comovement | per Fetch run (latest as_of wins); each stored run deletes runs older than 14 days (`config.KEEP_DAYS`), keeping each config hash's newest (review v2 N2) |
| `chain_filings` / `chain_mentions` / `chain_meta` | Value Chain board: latest 10-K/20-F Item 1/4 text + supplier/customer edges. `chain_meta.fetched_at DOUBLE` (#127) is the fetch time; NULL on older rows is unknown, never 0 | value_chain | per fetch (resumable by ticker) |
| `llm_cache` | DeepSeek and EVREN prompt/response cache (Relatedness + Value Chain) | relatedness | none (immutable) |
| `ticker_themes` | Runtime theme SSoT `(ticker, theme_id, theme, level, theme_run_id)`. `fetched_at DOUBLE` (#127) is when the row was written; NULL on older rows is unknown, never 0 | relatedness | per theme run |
| `price_actions` (VIEW) | **A bridge view (D4).** Dividends and splits per `(ticker, ex_date, action)` in the old column shape, served by `prices.duckdb` over `corporate_action` (applied rows only): a cash dividend carries its amount scaled by the split factor, a split its ratio (4.0 = 4-for-1). Read with the bars when a reader adjusts on read (`core/prices.daily_bars`) | prices | — |
| `index_levels_daily` (VIEW) | **A bridge view (D4).** `^GSPC` daily levels, served by `prices.duckdb` over `price_bar_daily` where `security_id = 'index:SPX'`. SPX Gamma read its 8-week candle window from the old table and no longer does (it reads Cboe's `SPX` closes from the market store's `market_series`, `module_spx_gamma/store_reads.py`, D03); the Settings / Data health board reports newest session against latest complete, the row count and the source | prices | — |
| `short_interest` (VIEW) | **A bridge view (D4).** FINRA short interest per `(ticker, settlement_date)` in the old column shape, served by `ownership.duckdb` over `finra_short_interest`, a settlement date visible from the eighth business day after it (`FINRA_VISIBLE_DAY`, #252, which read it a week early). Our own readers take the table and not the view (`rcdata/read.finra_short_interest`, review N3) through the `ownership.short_interest` need: 13F Short% (`module_sec_13f/enrich.py`) and Earnings R5 (`module_earnings_radar/stored_inputs.short_rows`) | ownership | — |
| `estimate_snapshots` (VIEW) | **A bridge view (D4).** The newest analyst estimate per ticker and period in the old D14 shape, served by `fundamentals.duckdb` over `estimate_latest`, with `source_as_of` as `session_date`; the serving layer maps the old name onto `estimate_latest` as well (`rcdata/needs/screen.RETIRING`). Earnings R1 reads `estimate_latest` itself (`module_earnings_radar/store_reads.estimates`, the `0q` row, Alpha Vantage's or else Yahoo's, while its `source_as_of` is at most `MAX_AGE_DAYS` 14 days old, the need `fundamentals.estimates`; the rule is logged only, weight 0). A row whose quarter end (`payload.period_end.endDate`) is not that of the card's report gets no score (`stored_inputs.estimate_quarters`, #3183); a row without one, or whose quarter no source confirms and none speaks against, is scored and says "quarter not confirmed", but where the calendar names a quarter that only the store can settle and the store cannot be asked, there is no score (#3314). The source is narrower than the old nightly job: the build asks Tier A companies only, one ticker per company (the shortest of the symbols the company has not left behind, `tables._company_ticker`), so a calendar name outside Tier A, or the other class of a two-class company, has no R1 row | fundamentals | — |
| `earnings_calendar` (VIEW) | **A bridge view (D4).** The old UW-calendar shape, one row per ticker and report, served by `fundamentals.duckdb` over `earnings_event` joined to `fundamental_company`; what the layer does not hold is NULL (`marketcap`, `expected_move_perc`, the two closes, `item`), and `report_time` is mapped onto the old `premarket` / `afterhours` wording. The rows come from the Alpha Vantage calendar dataset (`alphavantage/earnings_calendar`, weekly since #1249); a board asks for them through the `earnings.next` need | fundamentals | — |
| `news_events` | News board (S9, S16): its own file `.store/boards/news.duckdb`. Writer `module_news/calendar.build`, on the board's Fetch, queued hourly at :15 by `RC-News-Fetch-Hourly` (#1836) through the dashboard (`POST /run/module_news`); incremental from `market.economic_event` rows fetched after the `news_meta` mark `calendar_mark`, and since #807 from `market.fda_event` after the mark `fda_mark` (`type` 'fda', one row a catalyst, `event_ts` its target date at midnight Amsterdam, the real precision in `target_precision`; an FDA row is never a day's highlight): upsert by key (first sighting kept, last sighting, forecast and previous value move forward); a key the newest fetch no longer lists inside that fetch's span gets `retired_at`, never a delete; no new rows retire nothing. `importance` from `core/econ_importance.py` (3 high, 2 medium, 1 low). Key `(event_ts, event, type)`. `event_ts DOUBLE`, `event`, `type`, `importance INTEGER`, `forecast`, `prev`, `reported_period`, `first_seen DOUBLE`, `last_seen DOUBLE`, `retired_at DOUBLE`, `run_id`, `run_at DOUBLE`, and the FDA lane's own `ticker`, `drug`, `catalyst`, `target_text`, `target_precision`, `indication`, `status`, `outcome`, `url` (NULL on an economic row) | news | none |
| `news_earnings` | News board (#886): the report day of every name on the News watch lists in the tab's week (this week Monday to Friday, the coming week at the weekend; avo 7 Dec 2026, choice B) (`module_news/headlines.LISTS`), from `fundamentals.earnings_event` (the Alpha Vantage calendar). Writer `module_news/earnings.build`, on the News board's Fetch (`RC-News-Fetch-Hourly`): it drops every other week first, so the table is the one week the board shows. The pass's own time is the `news_meta` key `earnings_refresh`. One row a name; a confirmed report beats a calendar guess. Key `(week_start, ticker)`. `week_start DATE`, `ticker`, `company`, `report_date DATE`, `report_time`, `confirmed BOOLEAN`, `source`, `run_id`, `run_at DOUBLE` | news | none |
| `news_highlight` | News board: the highlighted release of each Amsterdam day, its most important live `news_events` row (earliest on a tie), with a Turkish template text (`text_source` 'template', no model call). Key `session_date`. `session_date DATE`, `event_ts DOUBLE`, `event`, `type`, `importance INTEGER`, `forecast`, `prev`, `text`, `text_source`, `run_id`, `run_at DOUBLE` | news | none |
| `news_headlines` | News board: Dow Jones headlines (`DJ-N`, `DJ-RT`) from the IBKR Gateway, `module_news/headlines.py` (avo, 9 Nov 2026: "Ibkr kullanalim"): per name of avo's own watch lists and the `stock` and `news` lists (`jobs.stock`, `jobs.news` in `watchlists.duckdb`; avo, 18 Nov 2026: "Hepsini watchliste.duckdb ye bagla"), every name, headlines only, never the article body; 30 names a 5-minute pass in turn after the `news_meta` cursor `headlines_cursor` (each name about hourly, inside IBKR's pacing), each name's headlines of the last 24 h, writing only a story not stored yet or met under a new name; the page's ticker box (job `news_ticker`, client 75) asks one name on a click for its newest 300 headlines of the last 7 days from `DJ-N`, `DJ-RT`, `BRFG` and `BRFUPDN` (`source` Dow Jones or Briefing), stored the same way, its answer kept in `news_meta` as `ticker_ask:<TICKER>`; the same story under several names is one row whose `tickers` lists them. Also the X lane, whose one source is RC's own X reader (`module_news/x_reader.py`, job `news_x_follow`, plan step 5; avo 18 Nov 2026: "sen kendi islemcini kur twitter icin"): `provider` `x-follow` rows from the Following timeline of RC's X account (twifork, cookies `RC_X_AUTH_TOKEN`/`RC_X_CT0` from `/etc/life/secrets.env`): every 30 minutes in the US session, every 4 hours otherwise, at most 5 pages a pass, newest status id and last run in `news_meta` `x_follow_state`; an id already stored is never written again, so its `x_check` survives; `kind` is `option` or `news`. Each row is `headline_id` `x:<status id>`, `published_at` the status id's own time, and for an option post `x_check` (JSON: the contract and what UW's prints of it show around the post, then the next day's open-interest change; `module_news/x_check.py`, avo 11 Nov 2026: "we need to show that option flow from our sources"). avo's Grok "X saatlik özet" mails were the lane's other source (`provider` `grok-x`, fetcher `module_news/x_feed.py`, mark `x_mark`) until 21 Nov 2026, when he had everything Grok removed: the fetcher, the loader, the saved mails and those rows are gone. One row per headline id, upserted. Key `headline_id`. `headline_id`, `provider`, `published_at DOUBLE`, `headline`, `source`, `tickers` (JSON text), `url`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`, `kind`, `option`, `x_check` | news | none |
| `news_meta` | News board bookkeeping: the incremental marks (`calendar_mark` = the newest `raw.economic_calendar.fetched_at` already built). Key `key`. `key`, `value`, `run_at DOUBLE` | news | none |
| `news_reading` | News board (#1234, avo 21 Nov 2026 decision A): the EVREN model's reading of the headline flow, one pass an hour. Writer `module_news/reading.py`, queued hourly at :20 by `RC-News-Reading-Hourly` through the dashboard (`POST /run/news_reading`, the one writer). The window is the clock hour that has just finished, so a second pass of the same hour upserts its own rows. One row per `(window_end, field)`, `field` one of `module_news.reading.FIELDS` (tone, driver, macro, rates, most_named, surprise, watch): a field is a row and not a column so that its source sentence cannot be optional — every row carries `quote`, the words of the headline `headline_id` names, and a field whose quote does not occur in that headline is dropped, never stored. One call an hour, no fee (the writer is the `news.reading` LLM job, EVREN by default); an hour whose reply is cut at the token limit is asked in halves, at most four parts, and stored as one reading (#3389), and a field's `provider` and `model` are those of the part it came from; an hour with no stored headline asks nothing, and a paid writer stores nothing unless the run was started with `paid=1`. Read back by `GET /api/news/reading` and the MCP tool `stored_reading`. Key `(window_end, field)`. `window_end DOUBLE`, `field`, `window_start DOUBLE`, `value`, `quote`, `headline_id`, `source`, `published_at DOUBLE`, `provider`, `model`, `prompt_version`, `headlines INTEGER`, `run_id`, `run_at DOUBLE` | news | none |
| `news_reading_second` | News board (#3044, avo 27 Dec 2026): the second reading of an hour, four hours after it ended, when at least 3 headlines and 25 % of the number first read came in late. Same writer, job and columns as `news_reading`, whose row of the hour stays as it was; never on a paid writer. `GET /api/news/reading` serves it as the hour's reading with the first one in `first`. Key `(window_end, field)`. `window_end DOUBLE`, `field`, `window_start DOUBLE`, `value`, `quote`, `headline_id`, `source`, `published_at DOUBLE`, `provider`, `model`, `prompt_version`, `headlines INTEGER`, `run_id`, `run_at DOUBLE` | news | none |
| `news_sentiment` | News board (plan v5, avo 12 Dec 2026): the sentiment of each non-X headline, positive, neutral or negative. Since 13 Dec 2026 the writer is the LLM job `news.sentiment` (`module_news/sentiment_llm.py`; writer on Settings, EVREN by default), queued hourly at :50 by `RC-News-Sentiment-Hourly` through the dashboard (`POST /run/news_sentiment`, the one writer); at most `MAX_ROWS` headlines a run, newest first; `model_version` is `llm-<prompt>/<model>` and a new prompt reads every headline again in place. `p_pos`, `p_neu`, `p_neg` stay empty (the TF-IDF scorer that filled them was removed). Key `headline_id`. `headline_id`, `label`, `p_pos DOUBLE`, `p_neu DOUBLE`, `p_neg DOUBLE`, `model_version`, `scored_at DOUBLE`, `run_id` | news | none |
| `welcome_snapshot` | Welcome board (S9, S16): its own file `.store/boards/welcome.duckdb`. Writer `module_welcome/build.py`: the last stored close of SPX (`index_levels_daily` `^GSPC`), VIX and MOVE (`vol_index_daily`, newest fetch of a day), US 10-year (`macro_series` `DGS10`), with the change on the session before and a 20-session line (`spark`, JSON text); a row only for a session newer than the series' stored one; `RISK_V1` and `RISK_V1:<input>` are the risk score's log (#1820), written once per day. Key `(series, session_date)`. `series`, `session_date DATE`, `close DOUBLE`, `prev_close DOUBLE`, `change DOUBLE`, `change_pct DOUBLE`, `spark`, `run_id`, `run_at DOUBLE` | welcome | none |
| `welcome_earnings` | Welcome board: the names reporting today and on the next trading day (New York dates), from the newest built session of the options builder's `option_screener_daily` (needs `earnings.next` / `options.screener`, the name from `identity.security` where the row carries none); a name that session drops gets `retired_at`, never a delete. Key `(earnings_date, ticker, report_session)`. `earnings_date DATE`, `ticker`, `report_session`, `full_name`, `expected_move_perc DOUBLE`, `report_time`, `source_session DATE`, `first_seen DOUBLE`, `last_seen DOUBLE`, `retired_at DOUBLE`, `run_id`, `run_at DOUBLE` | welcome | none |
| `welcome_freshness` | Welcome board: **one row per builder file** (avo's D2 of 10 Nov 2026), rolled up from the builder's own run ledger `job_runs2` in ops: its last finished run, last success and last failure. Key `job`, which holds the serving kind (`spine`, `prices`, `fundamentals`, `ownership`, `options`, `market`, `sec_forms`, `sec_reads`), named on the card by `module_welcome.build.FILE_LABELS`. The live file may still hold 17 older rows of dashboard jobs, which the card skips, and the retired `welcome_meta` table; `scripts/purge_welcome_legacy.py --apply` removes both, on avo's word only (#2395). `job`, `last_status`, `last_finished_at DOUBLE`, `last_ok_at DOUBLE`, `last_failed_at DOUBLE`, `last_error`, `run_id`, `run_at DOUBLE` | welcome | none |
| `welcome_breadth` | Welcome board: **market breadth, one row per session** (#1820), over the board universe's operating companies (`core.universe`), from the prices store's daily bars (split basis): the names with a bar, advancers and decliners against the previous bar, names above their 50-session average and within 5 % of their 252-session high, each with the count that could qualify. Writer `module_welcome/build.py`, the newest 20 sessions upserted on each Fetch; read by the Dashboard's breadth widget part (`module_welcome/widgets.py`). Key `session_date`. `session_date DATE`, `universe INTEGER`, `names INTEGER`, `advancers INTEGER`, `decliners INTEGER`, `above_50d INTEGER`, `above_50d_of INTEGER`, `near_high INTEGER`, `near_high_of INTEGER`, `run_id`, `run_at DOUBLE` | welcome | none |
| `credit_report_reports` | Credit report board (#63): one row per weekly report PDF in the inbox, keyed on the sha256 of its bytes; `status` is `waiting` (no reading yet), `ok`, `issues` (a cell was rejected), `other_layout` (not the numbered layout Slice 1 reads; listed, never shown as values) or `unreadable`, with the report date the reading states (the report's key; the issue number is only the label as printed, in `run`). Written only by `module_credit_report/ingest.py` | credit_report | none |
| `credit_report_fields` | Credit report board (#63): one row per cell of a report's reading (`<sha256>.extract.json`, written by the job credit_report.reading on EVREN (`module_credit_report/reader.py`)), checked against the PDF's own page text; a rejected cell keeps its `reason` and no `value`. A changed reading replaces its report's cells in one transaction | credit_report | none |
| `portfolio_reports` | Portfolio board (#1818): one row per day and account of IBKR's Flex report, with the account value, the number of positions and whether the positions add up to the report's own totals (`off_kinds` names the kinds that do not). `account` is "…" and the last three characters. Written only by `module_portfolio/store.py`. Private: no other board, page, metric or log reads it | portfolio | none |
| `portfolio_positions` | Portfolio board: one row per position of a report, the report's own values and no recomputed one; `ticker` is set only for a dollar listing on a US exchange. The same day again replaces the day. Private: no other board, page, metric or log reads it | portfolio | none |
| `portfolio_cash` | Portfolio board: the ending cash per currency of a report. Private: no other board, page, metric or log reads it | portfolio | none |
| `portfolio_values` | Portfolio board: the account value of each day in base currency, from the report's own value section (up to 365 days in one report, written again each time). Private: no other board, page, metric or log reads it | portfolio | none |
| `portfolio_status` | Portfolio board: one row, how the last run ended (`ok`, or a kind and its fixed sentence) | portfolio | none |
| `backtest_runs` | Backtest board (#2325): one row per run of a rule, added on a press of RUN and never changed or deleted, because the number of distinct rules that showed a result (`testable`) sets the bar of every result. `tries_then` is that number right after the run. Written only by `module_backtest/store.py`; the prices it is computed from are under `RC_BACKTEST_DIR` | backtest | none |
| `spx_raw_days` | SPX Gamma board (review 9 Nov 2026, D1): its own file `.store/boards/spx_gamma.duckdb`, written only by `module_spx_gamma/store.py`. One row per stored UW day, inserted with its `spx_raw_files` rows in one transaction; a complete day is replaced only by a forced Fetch. UW serves no history, so a row cannot be fetched again. Key `session_date`. `session_date DATE`, `requested_date`, `api_snapshot_time`, `origin` (fetch / history_pull), `spot DOUBLE`, `zero_dte_expiry`, `file_count INTEGER`, `manifest BLOB` (zlib JSON, the day's whole manifest), `stored_at DOUBLE` | spx_gamma | none |
| `spx_raw_files` | SPX Gamma board: every UW answer of a stored day, byte-exact (zlib text) with its sha256. Key `(session_date, file)`. `session_date DATE`, `file`, `sha256`, `bytes INTEGER`, `body BLOB`, `stored_at DOUBLE` | spx_gamma | none |
| `spx_brier` | SPX Gamma board: the scenario-probability records (Fetch only); a scored row is never changed (SPX-4); average and n are a query, not stored. Key `asof_date`. `asof_date DATE`, `scenario_probs JSON`, `outcome`, `brier DOUBLE`, `rule`, `target`, `bands JSON`, `resolved_on`, `resolved_close DOUBLE`, `updated_at DOUBLE` | spx_gamma | none |
| `spx_gex_daily` | SPX Gamma board: the daily GEX record behind the calendar colours and the deltas, every day kept (D2, no 10-day prune), written by a Fetch only (F2). Key `session_date`. `session_date DATE`, `is_friday_close BOOLEAN` (the last session of its week: a Thursday when the Friday is a holiday, #3046), `spot`, `net_dex`, `net_gex_oi`, `net_vanna`, `live_charm`, `vanna_at_spot`, `charm_live_sum`, `matrix_gex`, `vix` (DOUBLE), `source_chip`, `regime`, `updated_at DOUBLE` | spx_gamma | none |
| `spx_meta` | SPX Gamma board bookkeeping: `latest`, the manifest of the newest day the board shows (was `latest.json`), JSON text. Key `key`. `key`, `value`, `updated_at DOUBLE` | spx_gamma | none |
| `sec13f_board_cells` | 13F board (#732): its own file `.store/boards/sec_13f.duckdb`, written only by `module_sec_13f/store.py`. Per ticker and report period the builder's metrics as filed, read by the board until the ownership build or the New York date changes; a cell stored in a `closed` period is not rewritten (but once, #2860: `store._retake`), and a `(ticker, period)` such a period does not hold yet (a fund the spine named later) is taken once, from `START_QUARTER` (2019) on, and then kept like the rest (#2152). Key `(ticker, period)`. `ticker`, `period DATE`, `shares`, `value`, `holders INTEGER`, `top10_pct`, `hhi`, `new_holders INTEGER`, `exited_holders INTEGER`, `buy_flow`, `sell_flow`, `breadth`, `breadth_chg` (DOUBLE unless named), `complete BOOLEAN`, `closed BOOLEAN`, `stored_at DOUBLE` | sec_13f | none |
| `sec13f_board_breaks` | 13F board: per ticker and settled period, each filer that started or stopped reporting it (from `sec13f_filer_breaks`), kept with its period's cells. Key `(ticker, period, kind, cik)`. `ticker`, `period DATE`, `kind`, `cik`, `filer_name`, `shares DOUBLE`, `stored_at DOUBLE` | sec_13f | none |
| `sec13f_board_meta` | 13F board bookkeeping: `source`, the ownership build stamp and New York date the rows were taken from; `page`, the stamp the page on disk was drawn from (#2787); `retake`, the last time the closed quarters were taken again (#2860); `renamed`, the quarters a company also holds under its new ticker, which no reader shows (#2998); `carried`, the closed quarters only this file has and no close confirms, shown without dollars, also when the build has the quarter again with others (#3149). Key `key`. `key`, `value`, `updated_at DOUBLE` | sec_13f | none |
| `wl_list` | Watch lists (#786, avo 12 Nov 2026): their own file `.store/boards/watchlists.duckdb`, written only by `module_watchlists/store.py`. Not a board result — avo types these and nothing recomputes them, so the file is never rebuilt and never written whole; it rides the `boards` step of the weekly backup. One row per list: its name, avo's free-text description, where it sits among the lists, and `feeds`, the job group it serves (`option` and `stock` for the two job lists since plan v5 step 7g, read by `rcdata.read.watched`; empty for avo's own). Lists come in and go out in TradingView's own one-line export format (`module_watchlists/tradingview.py`): items separated by commas, an item starting with `###` a section heading, everything else a symbol. `python -m revenuechaser.module_watchlists import <file-or-folder>` reads them, a dry run by default that names every symbol with no source yet (#785); `--apply` writes and a re-run adds only what is missing. `export <list_id>` writes a list back out in the same format, order, headings and spelling kept. Key `list_id`. `list_id`, `name`, `description`, `position INTEGER`, `feeds`, `created_at DOUBLE`, `created_by`, `updated_at DOUBLE` | watchlists | none |
| `wl_section` | The ordered headings inside a list (avo's own, e.g. "AI ÇIPLERI — GPU VE ACCELERATOR"); a list with no headings carries one section with an empty name, so a reader never special-cases "no sections". Order is data, not the alphabet. Key `(list_id, section_id)`. `list_id`, `section_id`, `name`, `position INTEGER`, `created_at DOUBLE` | watchlists | none |
| `wl_item` | One symbol on one list. `symbol` is avo's own spelling kept exactly (`NASDAQ:NVDA`, `TVC:US10Y-TVC:US02Y`), because it is what an export writes back out; `exchange` and `ticker` are its parts and `coverage` says where its data comes from here — `us_equity`, `market_series`, `derived` or `unsupported` (#785), read from the spelling alone by `module_watchlists/symbols.py`. An unsupported symbol is kept and shows no data, so the list stays whole. Key `(list_id, symbol)`. `list_id`, `symbol`, `section_id`, `position INTEGER`, `exchange`, `ticker`, `coverage`, `note`, `added_at DOUBLE`, `added_by` | watchlists | none |
| `wl_change` | One row per add or remove, kept when the list itself is deleted, so what a list held is still readable. Key `(list_id, symbol, changed_at, action)`. `list_id`, `symbol`, `action`, `changed_at DOUBLE`, `changed_by`, `note` | watchlists | none |
| `sec_submissions` (VIEW) | **A bridge view (D4).** One row per filing with its 8-K items as one comma-separated text, served by `fundamentals.duckdb` over `filing_item` (`kind = 'item'`), grouped by `(cik, accession)`. Read by the Fundamentals board's corporate events (`module_fundamentals/events.corporate_events`): a card whose filer filed an 8-K carrying item 2.01, 2.06, 3.01, 4.01, 4.02 or 5.01 in the last 365 days shows those item codes — display only, never scored, ranked or frozen | fundamentals | — |

### Stage 3 — Normalized / derived stores
Computed from the raw caches above and from the serving layer, and persisted in the board files.

| Table / VIEW | Derived from | Notes |
|---|---|---|
| `forecast_ledger` | Frozen forecasts of every board (#128 / #62 D-3) | **append-only, first write wins** (nothing is ever updated; don't call `update_columns`/`replace_all`/`delete`/`clear` on it); `forecast_date` = the NY session of the newest complete bar used; `target_date` = the session the forecast resolves on (the forecast date for picks). The derived `forecast_outcomes` table (62b-1, #380 S0) stopped updating in RC-ER0; its rows are kept for rollback |
| `forecast_outcomes` | `forecast_ledger` picks + D01 bars (`price_bars_daily` / `price_actions`, nominal basis) | **derived, keyed upsert** (`latest_cache`): one row per pick and horizon (30 and 90 calendar days). No writer since RC-ER0; rows kept for rollback |
| `forecast_baselines` | the dated universe of a freeze date (`my_universe_changes` in the spine, stocks only) + D01 bars (nominal outcomes, adjusted closes for the volatility) | **derived, keyed upsert** (`latest_cache`, #25 HR-1, added with no schema bump): one row per freeze date, horizon (30 and 90) and basis (`universe`, `vol_decile_1` … `vol_decile_10`). No writer since RC-ER0; rows kept for rollback |
| `earnings_rule_record` | the Earnings Radar's own scoring of every report the calendar gives on one of the last 3 and the next 5 sessions, names a gate threw out included and the gates asked every day (`module_earnings_radar/record.py`, job `earnings_record`; avo, 27 Dec 2026) | **append-only, first write wins** (`history`, like the ledger; added with no schema bump): the first run of a session writes the whole day in one transaction, a later one nothing; a run in the US session, with over 5 % of the names (and more than one) unscored or without a readable SEC statement store, or with a store that answered for no name writes nothing either. It does not start beside a job or a store build; a store built during the run is named in the run's row. One row per company and component: the eight rules `rule1_drivers` .. `rule8_sentiment` with `score`, `weight`, `coverage`, `available`, `contribution`, `flags`, `reasons` and `metrics` (the rule's `raw_metrics`), the three results `direction`, `volatility_edge`, `confidence`, and `card` (in `metrics`: what the card shows, the gates' answer, the calendar's row with the end of the quarter it names and of the estimate's (#3314, empty where the run had none, absent before version 13), the day of the inputs that carry one, and which of them are younger than the session). Subject `_RUN` has one `run` row a day: the days read, the gates' counts of each, the build of every store, the checkout's commit, the names that could not be scored. `forecast_date` is the latest complete New York session. A card whose `day_state` is `out` is no forecast. Key `(forecast_date, subject, component)` |
| `lifecycle_record` | the Lifecycle rows the ledger froze that day (#65) | **append-only, first write wins** (`history`, like the ledger; added with no schema bump): one row per listed company and session, all three columns, written in the ledger's own transaction by `module_lifecycle/freeze.py`. It keeps the company's name, security id and CIK, because a company that leaves the exchange drops out of the served prices, and the figures the rule stood on. Key `(forecast_date, subject)`. A record, not a test: no hit rate is read from it yet |
| `swing_record`, `fundamentals_record`, `ag_record` | the rows a Fetch of Swing, Fundamentals and Asymmetric Growth scored (#3019; avo, 27 Dec 2026) | **append-only, first write wins** (`history`; added with no schema bump), each in its board's own file: one row per scored name and session, also a name that passed nothing, with every column of the board's score table. `core/board_record.py` writes it as the last step of the first complete Fetch of a session. A Fetch writes nothing, and a later one may, when its prices end on another session, when it had no SPY bar of the session, when a new prices store went live meanwhile, when over 1 % of the names could not be scored, or after an outage of the daily bars (over 5 % of the names; under that Swing and Fundamentals leave out a name without the session's bar, and Asymmetric Growth marks it `price_bar_older` in `flags`). A row is known at `recorded_at`, mostly the morning after the session, not at its close: a test enters after that time. `security_id` and `cik` say which company the ticker was, `rule_version` which thresholds, `code_commit` and `builds` which code and stores. The gates are not kept: they follow from the day's raw files (`rcdata/as_known.py`) and the commit. Key `(session_date, ticker)` |
| `chart_setups_record` | the companies the Chart Setups scan listed (#3019) | **append-only, first write wins** (`history`; added with no schema bump), in `forecast.duckdb` because the board has no file of its own: one row per setup and company of the session, with the figures its rules read. Written by `core/board_record.py` under the rules of the row above as the last step of the first complete scan; a scan with a prices outage writes nothing. Matches only: a company without a row had no match or no bar of the session (at most 5 % of the names, else the scan is an outage), and a session without any row had no match at all or was not recorded. `rule_version` hashes the rules. Key `(session_date, setup, ticker)` |
| `value_chain_record` | `chain_mentions` after a Value Chain Fetch (#3019) | **append-only** (`history`; added with no schema bump): one row per supplier or customer link that differs from what the record last said of it, `change` = `first` (it stood when the record began), `added`, `changed` or `removed`. The links of a moment are the newest row of each key up to it, without the removed ones. They are the stored links, more than the board shows: it leaves out filers outside the universe, excluded security types and unnamed parties at each render (`engine._board_payload`), and none of that is a `removed`. A link keeps the `security_id` and `cik` it was recorded with while it comes from the same filing, and when it is `removed`. To read one company's links, take the newest row of each key first and filter on `cik` after. A change made outside a Fetch is recorded by the next one, with that Fetch's time; so is one whose Fetch had a clock not past the last record's. Written by `module_value_chain/record.py`. Key `(src, counterparty, relation, recorded_at)` |
| `relatedness_record` | the peers of a whole Relatedness Fetch, or a `--score` by hand (#3019) | **append-only** (`history`; added with no schema bump): one row per company with its peers and scores, for each run in which any score differs from the last recorded run; mostly the Sunday one. `rule_version` ends in `/tags` for a run without the embedder, whose scores compare with no other. A Refresh stores nothing, so what it rescored is recorded by the next Fetch. Written by `module_relatedness/record.py` under the lock the run scored under; a run whose clock is not past the last record's is not recorded, the next Fetch is. Key `(ticker, recorded_at)` |
| `earnings_report_move` | `forecast_ledger` Earnings Radar cards + the report day and time (`earnings_rule_record`, else the freeze session's `option_screener_daily` row) + D01 bars (nominal basis) | **derived, keyed upsert** (`latest_cache`, like `forecast_outcomes`; added with no schema bump): one row per frozen card, the last close before the report (`anchor_*`, `calendar.trade_by_date`) against the first and the fifth close after it (`move_1`, `move_5`). Key `(forecast_date, subject)`. No writer since RC-ER0; rows kept for rollback |
| `earnings_wide_record` | `earnings_reported` (fundamentals, every company) + the coming report dates of `earnings_event` (a label only) | **append-only, first write wins** (`history`, `change_history`; added with no schema bump): the wide forward record (#1964, R2 first). One row per company each time its rule input changes: the input rows (`inputs`, the newest 12 quarters reported by that night), their `input_sha256`, the live `score()`, `available` and `metrics`, `record_date` the New York day it was first seen. Key `(cik, component, model_version, input_sha256)`. No return or move. No writer since RC-ER0; rows kept for rollback |
| `index_constituents` (VIEW) | **A bridge view (D4), in `spine.duckdb`** over `index_membership`: the current fund-file members (`sp500`, `sp400`, `sp600`, `ndx`, `dow` from DIA's file alone) and `nasdaq`, the listed Nasdaq rows (the old slug meant "listed on Nasdaq") | `index_tickers` is built over this view and `equity_universe` |
| `index_tickers` (VIEW) | **A bridge view (D4), in `spine.duckdb`** over `index_constituents` and `equity_universe` | adds `name` and `sector` to a slug's members; it replaced the old `ticker_registry`, and `core/rawstore.py` no longer defines it — the spine does (`rcdata/build/spine/views.py`) |
| `ticker_scores` | Asymmetric Growth cards (ex-SQLite `tickers.db`) | single writer = market-cap scan; others read-only |
| `fundamentals_scores` / `fundamentals_gates` | Fundamentals scan | typed gates `(ticker, gate, rule_id, passed, actual, unit)` |
| `swing_scores` / `swing_gates` | Swing Potential scan | same gate shape |
| `relatedness_scores` | Relatedness scoring run | each name's top peers. The board's **profiles** are the SEC reading service's `company.profile` answers, read where they are and copied nowhere (#894 step 3b); its own `relatedness_profiles` / `relatedness_attributes` are retired (#1520) |
| `relatedness_embeddings` | Relatedness v2 Step 2 (#401, schema 13) | one vector per ticker and embedding model; written by `module_relatedness/embeddings.py` (#669), made again only when the embedded text changes |
| `relatedness_themes` / `relatedness_theme_tags` / `relatedness_theme_members` / `theme_runs` | NMF over Relatedness | nested fine/medium/coarse themes; pinned run in `run_registry` |
| `rotation_snapshots` | Rotation engine cross-section (up to 78 symbols live, 67 backfilled; D01 weekly closes since #374 M-ROT-2) | one row per ETF per session (time series; `as_of_date` is the session, #283) |
| `sec13f_totals` (VIEW) | **A bridge view (D4), in `ownership.duckdb`** over `sec13f_ticker_period`: per ticker the old JSON `entry`, one object per period with the eleven metrics (`rcdata/build/ownership/serve.METRICS`) | the board reads `sec13f_ticker_period` through `core/ownership.sec13f_totals`, not this view |
| *(retired with the old files)* | The Stage 3 rows #1209 dropped | `sec13f_submissions` / `sec13f_holdings` / `sec13f_cusip_names` / `sec13f_ingested_zips` went with `raw.duckdb` (#860) and had had no writer since G9; the builder keeps the filings and holdings in Parquet and serves them as `sec13f_filings`, `sec13f_filer_holdings` and `sec13f_cusip_map`, and #274 tracks what is left of the retirement. `run_registry` has no non-test reader left: the profile mode, the theme run id and the migration markers live in ops. `company_profile` was a view over `equity_universe` and the three score tables and went with the old store; `core/rawstore.py` defines no view at all now, and the name today belongs to the SEC reader's `company.profile` question (`rcdata/build/sec_reads/company_profile.py`) |

**One session date (#283, ADR-3).** `core/calendar.py` is the only place that turns a run time into a session
date; no table or board does its own `date.today()` or UTC-date cut.
- `session_for(run_at)` (rule B) gives the New York session and a quality: on a trading day from 09:30 ET it is that
  day, `intraday` before 16:30 ET and `complete` from 16:30; before 09:30, on a weekend or on a holiday it is the
  previous trading day, `complete`. A session-keyed writer stores nothing for `intraday` (first write wins on
  `complete`); a run-keyed table keeps every run.
- `to_session_date(value)` is the read helper for old run-time columns (epoch, ISO text, `date`): a value with a time
  goes through `session_for`, a date-only value becomes the latest session on or before it. Naive text is read as New
  York time. `provenance.session_of` is the never-raising wrapper for labels.
- Rule C: the holiday table runs 1993-2028 and raises outside it. 1993-2024 (#348) equals CRSP's trading dates
  (`crsp_a_stock.dsi`) exactly, every year. Sessions before 1993 come from the stored price bars, not from this
  module; the D01 / D03 fill (`core/prices.py`, `CALENDAR_START`) still keeps its pre-2025 rows on SPY's dates. Early-close days count as full days (conservative).
- Not in this slice: Rotation's weekend and holiday rows (wave 5, with #182) and migrating old tables.
- Open items, kept out of this slice so no board display changes: `provenance._day` still reads epoch as the UTC
  date; the move to `provenance.session_of` happens in wave 5 (#182, Rotation and Co-movement), because it changes
  data-date labels (a Saturday fetch would read as Friday). Early-close days (13:00 ET) stay full days on purpose
  (conservative: 13:00-16:30 reads `intraday`); the real close, 13:00 on a half day, is `calendar.market_close`, for screens.

**The forecast-ledger writer (#128).** `core/ledger.py` is the only code that writes `forecast_ledger`,
through `rawstore.write_rows` alone. A board freezes its shown picks at the end of a **Fetch** (`no_fetch=False`;
a Refresh never freezes; Lifecycle has one press, which scans the store anew and so freezes), from `app/runners.py`
(`run_swing`, `run_fundamentals`, `run_asymmetric_growth`, `run_lifecycle`) into
the module's own `freeze.py`, which maps the board to ledger rows. The rule, applied by
`ledger.freeze_board`:
- the data is one complete New York session D, and D is the latest complete session (`core/calendar.py`:
  30 minutes after the 16:00 ET close; early-close days use 16:00, which is conservative);
- a run inside the US session window (09:30–16:30 ET) freezes the session before it (the prices store holds
  complete sessions only; the old refusal there lost every daytime Fetch, #25);
- the payload is real (not a fixture, not "no data", not empty; Swing and Fundamentals need SPY not stale, AG needs
  at most 1% scoring errors);
- Swing and Fundamentals: each shown pick's last D01 bar (`price_bars_daily`, the bars the board scored from since
  #383 R3 C12/K8b) is D and was written after D's close + 30 min (`fetched_at`); SPY's too, read from D01 (the
  `swing_ohlc` fallback went with raw.duckdb, #860). **All or nothing:** one
  shown pick without such a bar refuses the whole board for the day (a thinner board would not be the forecast the
  user saw). A scored name whose last D01 bar is before SPY's newest D01 session (a halt, a Daily Bars gap) drops
  at the scan as `stale_bars` (a data-gap step in the funnel), so it never becomes a pick (#434 review S1); when more
  than 5% of the names lack that bar it is a failed Daily Bars run, none drops and the freeze refuses the day. The note
  names the picks in board rank order, split by cause: *need their D bar* (D01 has no D bar of SPY yet: Daily Bars
  has not run; only this cause says a later Fetch can complete the day, once Daily Bars has run) and *no D bar after
  the close* (SPY has its D bar and the pick has none: a halted name or a Daily Bars gap; a later Fetch will not
  change it unless Daily Bars is run again). D01 is append-only, so a pick's own bar always carries its own
  session's write time and cannot tell the two apart (#434 review S2).
  Lifecycle: the same two checks, and the board must stand on session D itself with prices for at least 95% of its names.
  AG: SPY's D01 bar for that session, written after its close + 30 min (`ledger.d01_has_session`, #380 S4); not the
  universe snapshot behind the quote prices, and not `ohlc_gaps` (one name's gap must not refuse the board).
  The Earnings Radar stopped freezing in RC-ER0; its old `forecast_ledger` rows are kept with the other retired
  tables for rollback (see "The retired forecast-outcome tables" below);
- first write wins per (source, day), not just per row: the key includes `subject`, so the writer checks the whole
  (source, day) under one lock before writing, and a second Fetch the same day writes nothing.

`forecast_date` and `target_date` are `datetime.date` (`rawstore._dedupe` keys on the Python value). `rank` is the
1-based position on the board; `model_version` is `"<SELECTION_VERSION>+<hash of the board's thresholds>"`, pinned by
a golden test per board. `run_id` is the job id (`jobs.current_job_id()`). A freeze outcome (frozen or skipped) is
a *note* (`ledger.add_note`) that `jobs.execute` puts in the job's own `notes` list (`/api/jobs`), never in its
`message`: the dashboard shows `message` in a modal `alert()` (`templates/dashboard.html`, `poll()`), which a Fetch
that freezes every day must not open. `ledger.freeze_board` also logs each outcome as a `forecast ledger: ...` line,
which the Logs tab shows in the Server log. A note is never a `JobMessage`, because `run_universe_refresh` runs three
boards in a row. A job that fails after a board froze appends its notes to its `error` text
(`... (before the error: Froze 4,251 AG rows for 2026-10-02.)`), because the dashboard shows `error` for a failed job.

**The retired forecast-outcome tables (RC-ER0).** `core/outcomes.py`, `core/baselines.py`,
`scripts/forecast_outcomes.py` and `scripts/forecast_baselines.py` were removed in RC-ER0, with the
`RC-Forecast-Outcomes` and `RC-Forecast-Baselines` tasks. `forecast_outcomes`, `forecast_baselines`,
`earnings_report_move` and `earnings_wide_record` stay in the manifest with their rows kept
for rollback; nothing writes them now, so open outcomes stay open and the non-Radar rows stop updating. The
one-off `scripts/purge_earnings_radar_er0.py` removes the Earnings Radar rows and leaves the other sources' rows
alone. The derivations that once filled these tables are in git history.

**Complete bars and the freeze.** The boards score from the prices store and refetch nothing (`load_ohlc` and its cache
went with `raw.duckdb`, #860). `ledger.ohlc_gaps` names every shown pick that has no complete bar of session D. One whose
last bar was written before D's close + 30 min (`ledger.needs_session_refetch`; **option A of #128, chosen by avo on
2026-10-03**) can still be completed: run Daily Bars again, then Fetch. One that was written later and still has no D
bar (halted) cannot. Either way the whole board is refused for that day, with the tickers named.

### Stage 4 — Rendering / outputs (regenerable)
Modules render HTML dashboards and JSON payloads. These are fully regenerable,
so they live in the clearable **`.cache/`** folder (`CACHE_ROOT` in
`core/config.py`):
- `.cache/{module}/{module}_latest.json` and `.cache/{module}_latest.html`
- Nested renders: `.cache/tw/tw_latest.html`, `.cache/sec_13f/sec_13f_latest.html`
- Timestamped archives (e.g. `.cache/earnings/revenue_chaser_{ts}.html`)
- `.cache/earnings_radar/kept/`: the last seven Earnings Radar pages a Fetch replaced (#2873). **Not regenerable**: clearing
  the cache loses them, and with them the way back to an earlier page

### Stage 5 — Serving
The Flask dashboard serves the HTML/JSON from `.cache/` and reads the board files
(`.store/boards/<board>.duckdb`) and rcdata's serving files under `RC_MARKET_DIR` via short-lived
per-request read handles for API endpoints (rotation dates/latest, ticker store, watchlist
toggle, holdings bulk cache). Served pages never hold a DB handle across
requests.

**Refresh ignores the cache and recomputes from the store.** Full contract,
per-board table and the async job model: [`data_retrieval.md`](data_retrieval.md).
This is the general rule for every board backed by downloaded data (SEC 13F, Sector
Rotation, Swing Potential, Fundamentals, Asymmetric Growth, LEAPS, Financials,
Co-movement, Value Chain, Relatedness):
Refresh drops the board's `.cache/` html artifact and re-derives it from the
store with **zero network calls** (Value Chain reads its own
`boards/value_chain.duckdb`). `Fetch`, by contrast, updates the raw data on the store over the
network and then recomputes + re-caches. Boards that genuinely need live data and
hold no downloaded cache (Earnings Radar) keep their "click Fetch to fetch" empty
state. Because the `.cache/` artifact is always regenerable this way, deleting any
of it costs only a re-run — the durable source stays `.store/` (the board files
+ the `edgar_docs/` tree), with the market data behind it rebuildable by the builder.

## Concurrency model
DuckDB allows one *process* to hold a database file at a time (unlike SQLite in
WAL mode, a second process cannot even read it meanwhile — DuckDB's own `.wal`
file is a crash journal, not a concurrency mechanism), but any number of
connections **within** one process — as long as they all use the same
configuration. The scheduled tasks (the nightly backup, Relatedness off-peak and the Value Chain
filing sync, listed in `core/automations.py`; on homesrv each is a systemd timer) and
the dashboard both touch the store files, and inside the dashboard the `app/jobs.py`
worker thread writes while Flask request threads read. So:

- **One file per board, one writer per file (DECISIONS S9, S16).** This replaced the
  split-by-write-pattern layout the rest of this section was written for: `raw.duckdb` held the structured data
  and the identity spine, `edgar.duckdb` the EDGAR content and `prices.duckdb` the daily bars, each with its own
  backup retention, and every board shared the one writer process. Since #860 a board's tables live in
  `boards/<board>.duckdb`, written only by that board's package, so two boards no longer queue behind one
  file lock and a restore touches one board. What a board needs from another board's data it reads through
  rcdata's serving layer, not by joining another file; the cross-file dependency this bullet used to name
  (SIC → `equity_universe` sector backfill) is a Python-level two-step, not a SQL
  join. Raw HTML is the one file-based durable artifact (`edgar_docs/`).
  The Welcome board is the one reader of other boards' stored output, read-only and only through each owner's
  reader, never with SQL of its own: the News calendar (`module_news.store_reads`, #1820) and the four boards
  tiles (#1834 N7): Sector Rotation's strongest fund (`module_sector_rotation.report.strongest_sector`, over its
  `store_reads`), the forecast ledger's newest frozen day (`core.ledger.newest_day`, the ledger's reader for the newest frozen day) and
  the Swing regime from Swing's own `swing-head` part file (`module_swing_potential.head.read`; the first
  cache-to-cache read, since the regime lives in no table).

- Every read/write is `connect → do work → close` per operation, **except inside
  `rawstore.session()`**, which shares one handle across a burst of operations
  on one thread. The dashboard opens a session per request (lazily — a request
  that never touches the store never locks it) and closes it when the request
  ends. No handle is held across a job or between requests. Opening the file
  costs ~100 ms on the live store; an operation on an open one < 1 ms, so a
  board render with ~30 reads drops from ~1 s to ~70 ms.
- **Peers wait, strangers fail fast.** Every RevenueChaser process that opens a
  store drops `.rc-proc-<pid>` beside it (removed at exit; a crashed process's
  file is ignored once its PID is gone). A lock held by one of those peers — the
  dashboard, a scheduled off-peak job, the nightly backup — is waited out with
  the full ~29 s budget, for reads *and* writes, because a peer only ever holds
  the file for one operation or chunk. A lock held by anything else (a VS Code
  DuckDB window, a notebook) fails fast (~0.35 s) with `StoreLockedError` naming
  the remedy, because that holder will not let go.
- **Every handle is opened read-write.** `rawstore.connect(read_only=True)`
  selects the longer retry budget only — it does *not* reach DuckDB. Mixing
  read-only and read-write handles in one process raises
  `ConnectionException: Can't open a connection to same database file with a
  different configuration`, which is how a scan running in the background used
  to 500 the dashboard.
- **Writes are atomic.** `write_rows`, `replace_all` and `transaction()` each
  run in one DuckDB transaction, so a refresh that fails partway can never
  leave a table half-emptied by the `DELETE` side of a replace. Use
  `replace_all` (not `clear()` + `write_rows`) for a full refresh, and
  `transaction()` when several tables must land together.
- **Every dashboard job leaves a `job_runs` row (#282).** `app/jobs.py` upserts one row per job id (`run_id` =
  `job_id` = the id `/api/jobs` shows) when the job starts running and when it ends as `done`, `error` or
  `cancelled` (`_record`, `_set`; a job cancelled while queued gets its row too). An end status is stored
  *before* `/api/job` reports it, so a reader in another process that sees `done` finds the row written and the
  file free. Times are epoch seconds, `params` is the job's parameters as a JSON object, `pid` the dashboard
  process. `app/jobs.py:run_id()` returns the running job's id (else a fresh one); it is per thread, so a writer
  captures it once on the runner thread and passes it down. `app/jobs.py` is the only writer of a dashboard job's
  row, and an upsert sets every column, so a value for `trigger`, `source`, `registry_name` or `counts`
  must travel through the job dict (#83), not be written to the table directly. The write waits at
  most ~0.35 s for a store another process holds (`rawstore.brief_wait`); a skipped or failed write is a
  `job_runs: could not record` warning in the Server log and never changes the job's outcome. The same
  skip can happen while the Settings board is collected: `inventory.collect()` holds one read-write handle per
  store file for about 2 s (`rawstore.session()`, so the ~150 queries open each file once), and in that window
  another process's `brief_wait` block gives up after ~0.35 s instead of waiting the full peer budget. Ordinary
  peer reads and writes are unaffected (they wait up to ~29 s), and so is a scheduled task's own `job_runs` row,
  which is written without the brief wait (`core.automations._record_run`). What can be lost is a peer's
  best-effort read of result history (`app/runners.py`, `core/reporting_common.py`, `module_leaps`,
  `module_sector_rotation`): each already falls back to a warning line, a missing history panel or the board file. So a row can
  stay `running` when the server stopped mid-job, when an end write was skipped, or when the job was evicted
  from the registry first. `app/jobs.reconcile_lost_runs` (#82) closes such a row as `lost`
  (no `finished_at`, outcome unknown) when its `pid` names no process, or when it is older than its bound
  (the module's `deadline_s`, else the scheduled task's time limit, else 6 h) and the pid is gone or reused;
  it runs at dashboard start and at the start of a scheduled writer. The reader is the **Runs** tab
  (`app/runview.py`, `/view/runs`, `GET /api/runs`, #26 PL5-b); it derives nothing from `pid`, and a row
  from before #83 shows no `trigger`. Since #1205 that tab reads **`job_runs2`** in the new store (the table
  above went with raw.duckdb, #860): every run of every writer, the seconds of each step inside it
  (`counts["steps"]`, #1198), the runs of one pass grouped by their chain id (`params["chain"]`), a total per
  day, and the audit of the records themselves — a chain whose own outer run left no row, and a row with no
  chain id. That audit is the RevenueChaser half of home-server's daily count of starts against records: the
  two stores never read each other, so each answers for its own rows.
  Every job now opens the store twice, including jobs that never used it (Money flow, queued after each
  Rotation Fetch).
- **A scheduled task that writes tables leaves a `job_runs` row too (#129 A1).** `core/automations.run_task` runs
  the task's command as a subprocess, so the dashboard never sees it; it upserts the run's own row (`run_id` =
  `job_id`, a fresh 12-hex id; `trigger` `scheduled`; `module`, `source` and `registry_name` the registry name;
  `params` the command's arguments; `pid` the task runner) when the command starts (`running`) and when it ends
  (`done` on exit 0, else `error` with `exit <code>`; a step its chain blocked ends `error` with
  `chain blocked: <why>` and no `started_at`). The command gets the id in `RC_RUN_ID` and the registry name in
  `RC_RUN_SOURCE` (`rawstore.task_run`), so `ledger.new_run_id`, `app/jobs.py:run_id()` and the store's change
  capture stamp that id, and the source, on everything the run writes. **Every** command, table writer or not, also
gets the run's id in `RC_CHAIN_ID` (`ops.CHAIN_ID_ENV`), which the runs it starts keep in their own
`job_runs2.params["chain"]`. A task that writes no table (the backup)
  records no row and gets no id, so it leaves the store as it copied it. A row that cannot be written (the store
  is held past the normal lock wait) is a `job_runs: not recorded` line in the task's log, never a different exit
  code.
- **Cancel and deadline stop a job only at a checkpoint (#243).** Only a job registered `cancellable` (the AG, Swing
  and Fundamentals Fetches among them) accepts a cancel while it runs; any other running job answers 409
  and runs to the end. Cancel of a running job sets its stop token
  (`core/job_control.py`); the runner ends `cancelled` at its next checkpoint, the next ticker in the AG and Swing/Fundamentals pools, which then cancel the tickers not yet started and
  return nothing to persist or freeze. A job's deadline (`jobs.register(deadline_s=...)`, overridable per `submit`;
  none by default, cancellable jobs only) ends it `error` at the next checkpoint once passed. Nothing is interrupted mid-write, so every
  `write_rows` batch stays whole.
- **A reused PID does not keep a job lock (#355).** A `*.lock` file holds `<pid> <token> <start>`, `<start>` being
  the holder's process start time (`core/procs.process_start_time`: the creation time on Windows, `/proc` on Linux).
  A lock is live only while its PID runs and that process started at `<start>`; a lock with the current process's
  PID only while its token is one this process holds. So a crash or a reboot followed by PID reuse, the restarted
  dashboard included, no longer leaves `universe.lock` or `universe_run.lock` held. When a start time is unknown (a
  lock written before #355, access denied) the PID alone decides, as before.
- **An empty `replace_all` is refused (#284).** `replace_all(table, [])` would
  delete every row and write none, which is what a degraded run (no peers, no
  edges, a fetch that returned nothing) produces by accident. It raises
  `RawStoreError` unless the caller passes `allow_empty=True` (keyword only):
  the legacy migration does (`save_watchlist` did, until PR 4 moved it to the
  stock watch list in `ops.sqlite`). A writer whose run produced nothing
  keeps the stored rows and logs why: Relatedness `save_scores` and Value Chain
  `build_edges` do (the latter returns what the store holds).
- **History tables refuse rewrites (#286).** A MANIFEST entry with
  `"history": true` holds the past (the forecast ledger, session snapshots,
  change history). For such a table `replace_all`, `update_columns`, `delete`
  and `clear` raise; raw SQL that rewrites it raises too (`execute`,
  `transaction().execute`, `query`). DuckDB itself reads the SQL (#308): its
  parser types each statement (`extract_statements`) and its binder names the
  operator and the table it writes (`json_serialize_plan`, on the connection
  that runs the text), so no spelling of the name and no comment, literal or
  character can hide a statement from the check. Refused: whatever DuckDB plans
  as `DELETE` (and `TRUNCATE`), `UPDATE`, `DROP`, `CREATE OR REPLACE TABLE`, or a
  merge with an UPDATE or DELETE branch (`MERGE INTO ... THEN UPDATE/DELETE`,
  `INSERT ... ON CONFLICT ... DO UPDATE` and `INSERT OR REPLACE`), and any text
  that names a flagged table but that DuckDB cannot parse or plan (fail
  closed; DuckDB plans every statement of one call before any runs, so a
  statement that needs a table created earlier in the same text is sent as its
  own call). A parameter in a select list must be cast (`?::VARCHAR`): an
  untyped `?` there makes the planner fail, so the text is refused unreadable.
  Measured on DuckDB 1.5.6
  (`.hermes/plans_claude/arch/2026-10-04_308_sql_guard_parser.md`). `write_rows`
  keeps the first row written for a key, whatever the table's `write` mode. The
  flag needs a `key` that is the table's `PRIMARY KEY`. Outside the guard, on
  purpose and listed here: `ALTER`, and a caller that opens its own
  `rawstore.connect()` handle. `forecast_ledger` carries the flag (#286), as do
  the schema-11 change and history tables; its writer (`core/ledger.py`) only
  appends, so the flag changes no write.
- **Every table declares a history mode (#281).** Each MANIFEST entry carries
  `"history_mode"`, one of `event` (dated facts, kept), `session_snapshot` (one
  row per key per NY session), `change_history` (every change of a slow value,
  with `valid_from`), `latest_cache` (latest value only, for data that can be
  fetched or rebuilt again) or `operational` (run stamps and pointers of the
  store itself). `rawstore.HISTORY_MODES` lists the five. It is a label only:
  rawstore does not read it, so it changes no write; the `"history": true` flag
  above is what enforces. Of the 69 tables from before G1: 26 event, 7
  session_snapshot, 15 change_history, 21 latest_cache (the proposal of
  `w4_manifest_results.md` Part A, with `catalyst_events` and `orphan_designations` moved to change_history and
  `orphan_lookups` to event by 06 §4 in schema 11); the 22 G1 tables carry theirs from #292, and the 25 schema-11
  tables plus `forecast_ledger` (#286) are the ones flagged `"history": true`.
  `core/tests/test_manifest_history.py` fails on an entry with no mode, pins
  each pre-G1 table to its agreed mode, and pins each of the 22 G1 entries,
  whole, to `core/tests/ddl292_frozen.py` (a frozen copy of the reviewed
  `ddl_292.md` entries). Changing a G1 table's DDL means changing that copy in
  the same commit, on purpose.
- **The planned/retired flag (#289) is retired.** It marked a MANIFEST table
  with no writer (planned: a writer to come; retired: the writer is gone), so an
  empty table would not read as a broken one. No entry carries either key any
  more, so the flag, its test and its rawstore comment went (#2248 xs3-34-I8).
- **Contention is retried, at two levels.** DuckDB signals it four different
  ways and `core/rawstore.py` handles each:
  | Where | What DuckDB raises | Retried by |
  |---|---|---|
  | another process holds the file | `IOException: could not set lock on file` | `_connect_with_retry` |
  | same-process config clash | `ConnectionException: ... different configuration` | `_connect_with_retry` |
  | two threads attaching at once | `BinderException: unique file handle conflict` | `_connect_with_retry` |
  | two writers on the SAME row | `TransactionException: failed to commit` / `ConstraintException: duplicate key ... violates primary key` | `_retry_write` (operation-level — the loss happens after connect) |

  Anything else fails fast. `transaction()` cannot retry for you: the caller
  owns the block. Use `rawstore.atomic(fn)` instead — it runs `fn(tx)` in one
  transaction and re-runs it on a lost commit race (the Co-movement run writer
  and the Relatedness profile writer use it). Never split one logical write
  into several `write_rows`/`execute` calls: each is its own transaction.
- Long ingests stay chunked so the writer lock is never held for minutes;
  `ingest_zips` clears a zip's own accessions before re-inserting them, so an
  interrupted run resumes without duplicating holdings.
- The registered scheduled tasks are the rows of `core/automations.py` `REGISTRY`; the Settings page lists them with
  their times. The ones with a rule of their own: daily 09:15 (the IBKR Gateway login check RC-IBKR-Login-Check, #162:
  `scripts/ibkr_login_check.py`, one TCP connection and the TWS API version handshake, which writes no table and
  no store file, only its own record under `.cache/ibkr_login/`, and exits 0 whatever it finds — a session that
  expired on its weekly cycle is not a failed job), plus the market-store builder RC-Build hourly at :05 (one
  `rcdata.build run --once` pass over the request queue, unit `life-rc-builder`, 120 min limit) and the weekly
  backup RC-Backup-Weekly, Sunday 03:30 (`rcdata backup`, every step, unit `life-rc-backup-weekly`, 60 min limit;
  avo, 8 Nov 2026), plus
  Monday to Friday 06:30 (the SPX Gamma Fetch RC-SPX-Gamma-Fetch, #291: `module_spx_gamma --nightly`, the
  latest complete session's raw day with all expiries, only once its Cboe SPX close is stored and outside the US
  session, else exit 3; no catch-up; the Fetch itself is queued on the dashboard, `POST /run/spxgamma`, so the
  dashboard stays the one writer, and with the dashboard down the task exits 1).

### Full-refresh vs. incremental tables
The JSON files these tables replaced were rewritten wholesale, so the tables
that mirror a complete snapshot use `replace_all` (an empty batch needs
`allow_empty=True`, #284) — a key absent from the new
payload is **removed**, not left behind: `ticker_scores`,
`fundamentals_scores`/`_gates`,
`swing_scores`/`_gates`. `watchlist` is no longer one of them: the dashboard
adds or removes one ticker per click, on the stock watch list in `ops.sqlite` since PR 4 (`rawstore.toggle_watchlist`). Per-ticker caches (`rotation_holdings`) stay incremental upserts, and
`rotation_snapshots` /
`relatedness_theme_etfs` (per theme) / `comov_nodes` / `comov_members` (per
`as_of` run) replace one group at a time (`group_by` in the manifest; the
per-ticker `relatedness_attributes` was one of them until #1520 retired it). A `"replace"` table **without** `group_by` only clears the exact
keys present in the new batch — rows that vanished from the batch survive — so
any table written one whole run/entity at a time must name that grain in
`group_by`. (`ticker_registry` is now the `index_tickers` VIEW, so it is no
longer a replace-all table.)

### Schema on first use
`ensure_all_tables()` (renames → tables/columns → merges → views → EDGAR-table
move → price-table move to `prices.duckdb`) runs automatically on the first store call of every process — dashboard,
CLI, scheduled job — once per store path. Before this, nothing outside tests
called it, so a fresh or restored store never got its `company_profile` /
`index_tickers` views and those readers silently returned `[]`. A failure (the
store is locked) is logged and retried at most every 30 s, never raised into a
read. The unit suite turns it off (`RC_STORE_AUTO_ENSURE=0`, conftest) because
every test gets a fresh DB; the e2e dashboard turns it back on. A rename whose
new name already exists but is **empty** (a write self-healed it first) now drops
the empty shell and renames; if both hold rows it logs and leaves both.

### Write performance
- Batches of ≥ 64 rows are inserted through a registered DataFrame and one
  `INSERT … SELECT` (with `CAST` to each column's type) instead of
  `executemany`: 50k rows go from ~15 s to ~0.2 s. Values are passed as text and
  cast in SQL, which reproduces exactly what binding the Python value did
  (tested for parity in `core/tests/test_rawstore_storage.py`). Duplicate keys in
  one batch are collapsed the way row-by-row execution resolved them (upsert:
  last wins; append: first wins). Large `update_columns` batches use one
  `UPDATE … FROM`.
- `_ensure_table` is memoised per (file, table) for the life of the process
  (it cost ~40 ms per write).

## `.gitignore`
`.store/`, `.cache/`, `output/`, and `.venv/` remain ignored (code-only repo).

## Storage format inside the store (schema evolution)

The JSON-file legacy data is **not** stored as opaque TEXT blobs. Each raw table
declares real DuckDB column types in `core/rawstore.py`'s MANIFEST
(`docs/plan_store_schema_evolution.md`):

- **Selectable scalar columns** — key/timestamp fields and any field a query
  actually filters on (e.g. `equity_universe.market_cap DOUBLE`,
  `sector TEXT`, `price DOUBLE`, `name TEXT`). These filter in ~ms without
  materialising row payloads.
- **Native `JSON` columns** — the nested `quote` struct and the per-record
  `payload`/`entry` columns of the cache/map tables. Serialized once as JSON on
  write (DuckDB's own Python converter mangles floats inside mixed-type arrays),
  returned by `get`/`get_all` as Python dicts/lists/scalars, and reachable from
  SQL with path expressions (`payload.market_cap::DOUBLE`).

Why not fully typed STRUCT columns everywhere? The per-ticker caches are
genuinely heterogeneous — `ticker_payload_cache`'s `payload` has a different
field set per ticker, and only ~8% of ticker files even carry `market_cap`.
Forcing those through `read_json_auto` yields a `MAP`/`JSON` column anyway, so
they stay one JSON value column per row. Only row-uniform sources become typed
columns; the runtime-written ones keep a JSON column so no provider field is ever
silently dropped. The universe provenance that used to be a synthetic `__meta__`
payload row now lives in `equity_universe_provenance` (one keyed row) so the
universe table itself can be typed.

### The hot-path rule (governing principle)

A field that is **filtered, scanned, or joined across records is a column, never
a JSON blob**:

- **A hot path must never live in JSON.** A query that touches every row (a
  universe scan, a CUSIP→ticker join feeding an aggregation, a
  `max(fetched_at)`) must run on typed scalar columns. If a cold entry *becomes*
  hot (a new board filters on it, a join needs it, a table crosses into "scanned
  often"), promote it to a column — that is an expected, normal migration, not a
  redesign (`_ensure_table` self-heals the column by emitting
  `ALTER TABLE … ADD COLUMN`).
- **Reading a whole JSON table into memory is fine when the table is small**
  (per-record caches, the 13F map files — a few hundred to a few thousand rows,
  built once and keyed-looked-up afterwards). It is **not** fine for big tables
  that are scanned across records; those must be flattened so the scan/join runs
  in DuckDB. Rough rule: if a table is `get_all()`-ed and then filtered/joined
  in Python *and* it is large or frequently read, it should be typed columns.
- **Verifying hot paths is the AI's job at implementation time.** When adding a
  feature that reads the store, check the access pattern: if the new reader
  scans/filters/joins on a field that currently sits in a JSON blob, raise it to
  a column in the same change — do not ship a reader that does the scan in
  Python over JSON. (This document's per-table table is the checklist.)
- **Schema versions ship a downloadable checkpoint.** When `_SCHEMA_VERSION`
  is bumped (a store-format change), the new store must be produced from the
  source tree and published as a downloadable checkpoint (google drive). There is currently no automation for this part, the AI must warn to do this manually. 

### Per-table column format (typed vs JSON)

The source of truth is `core/rawstore.py`'s MANIFEST. **Typed** = real scalar
DuckDB columns (`TEXT` / `DOUBLE` / `INTEGER`), filterable in SQL without
parsing the row. **JSON** = one native `JSON` value column per row (opaque to
schema, reachable with path expressions like `payload.market_cap::DOUBLE`).

| Table | Typed (selectable) columns | JSON column(s) |
|---|---|---|
| `equity_universe` | `ticker`, `market_cap DOUBLE`, `sector`, `industry`, `industry_group`, `sub_industry`, `price DOUBLE`, `name`, `next_earnings_date` (UW's date text; `industry_group` / `sub_industry` are NULL since #265) | `quote` (Yahoo screener quote; NULL for a listed name the screener missed) |
| `equity_universe_provenance` | `key`, `generated_at`, `refreshed_by` | — |
| *(removed)* | The rows that stood here for the **result-history** tables (`result_runs` and its 17 run-keyed row tables), for the 8 `<table>_changes` tables and `etf_holdings_changes`, and for the retired names of `rawstore.RETIRED_TABLES` (`swing_ohlc`, `cusip_ticker`, `identity_source_cache`, `quote_snapshot`, `sec13f_enrichment`, `sec13f_ticker_names`, `sec_company_sic`, `sec_company_tickers`, `sec_exchange_file`, `sec_mf_file`, `sec_submissions_cik`, `ticker_payload_cache`, `vendor_valuation`) were columns of `raw.duckdb`, `edgar.duckdb` and `history.duckdb`, which #860 deleted. They are gone from this table; `core/tests/test_doc_constants.py` fails it if a retired name comes back as a row here, and `core/tests/test_no_old_store.py` fails code that names one. | — |
| `edgar_financials` (edgar DB) | `ticker`, `fetched_at DOUBLE` | `meta`; `annual`, `quarterly` are **zlib-compressed JSON** (`BLOB`, see `compress`) |
| `edgar_documents` (edgar DB) | `accession`, `cik`, `tickers`, `form`, `filed`, `fiscal_year`, `doc_url`, `path`, `sha256`, `bytes_raw`, `bytes_gzip`, `fetched_at`, `source`, `run_at` (#299; added to an existing store by `ALTER TABLE ADD COLUMN`, no bump) | — |
| `chain_filings` (value_chain DB) | `ticker`, `cik`, `form`, `filed`, `accession`, `primary_doc`, `quality`, `fetched_at` | `item_text` is **zlib-compressed text** (`BLOB`) |
| `chain_mentions` / `chain_meta` (value_chain DB) | `src`, `dst_name`, `dst_ticker`, `relation`, `snippet`, `filed`, `share_pct DOUBLE` (the share of the filer's sales a concentration sentence states; NULL on a keyword edge; #387 D7, added by ALTER at the first call), `source` (`profile` / `xbrl` / `regex`, #410; `compustat`, the US government's share off a `GOVDOM` customer row, #1863; NULL on older rows; added by ALTER, no bump), `accession` (the filing the edge was read from), `counterparty` (#2371: the issuer ticker when resolved, else `name:` and the strict name key; key `(src, counterparty, relation)`; NULL on a row stored before it until a sync covers its filer; added by ALTER, no bump) / `key`, `value`, `fetched_at DOUBLE` (#127; NULL on older rows is unknown, never 0; added by ALTER, no bump) | — |
| `comov_runs` / `comov_nodes` / `comov_members` / `comov_lag` | `as_of` + run config (`n_factors`, `null_json`, `oos_json`) + the Fetch's `run_id`, `session_date DATE` (rule B on `as_of`) and `dropped_json` (the run's drop lists; #379 D2, additive, older runs read NULL), `neighbours_json` (#583: each name's "moves with" list, r >= 0.35, up to 10, only on the 252-session 1-day SPY run; additive, NULL otherwise), `view` (`stock` / `all` / `etf`; additive, NULL on older rows reads as `stock`) / `(as_of, cut, cluster_id)` metrics incl. `baseline_r`, `persist_*`, `oos_*` / `(as_of, cut, ticker)`, `core` (was in the matching group a quarter ago; `stability` legacy, no longer written) / `(as_of, cut, ticker)` lagged group + `oos_r`, `oos_base`, `held` | — |
| `rotation_holdings` | `ticker`, `date` (hoisted out of the payload), `fetched_at DOUBLE` (#127; NULL on older rows is unknown, never 0) | `rows` (holdings + RS list) |
| `index_constituents` | `slug`, `ticker` | — |
| `index_tickers` (VIEW) | `slug`, `ticker`, `name`, `sector` | — |
| `ticker_themes` | `ticker`, `theme_id`, `theme`, `level`, `theme_run_id`, `fetched_at DOUBLE` (#127; NULL on older rows is unknown, never 0) | — |
| `fundamentals_scores` / `swing_scores` | per-ticker metric columns (see MANIFEST) | — |
| `fundamentals_gates` / `swing_gates` | `ticker`, `gate`, `rule_id`, `passed`, `actual`, `unit` | — |
| `relatedness_embeddings` | `ticker`, `model`, `dim INTEGER`, `vector BLOB` (a 16-byte hash of the embedded text, then the float32 bytes of `dim` values; raw, not zlib-compressed); `PRIMARY KEY (ticker, model)` (#401, schema 13; writer: `module_relatedness/embeddings.py`, #669) | — |
| `relatedness_scores` | `ticker`, `peer`, `score`: each name's top `config.TOP_PEERS` peers. **The record of what was scored, not a read path** (#594, avo's "tut" of 19 Nov 2026): the board's neighbours come from the run's own `payload["peers"]`, so nothing reads these rows back — it was v1's read path and v2 (#400) recomputes the peers each Fetch. Kept because it is the only durable record of which pair scored what (its history mirror went with `history.duckdb`, #860); #284 stops a run that scored nothing from wiping it. One writer, `module_relatedness/store.save_scores`, from a whole-board Fetch only (avo's decision F of 16 Nov 2026 — a sliced run would retire every pair it did not score) | — |
| `relatedness_themes` / `relatedness_theme_tags` / `relatedness_theme_members` / `relatedness_theme_etfs` | `theme_id` (run id is its prefix), `level`, `parent_id`, `label`, `size` / `tag`, `rank` / `ticker`, `weight`, `rank` / `etf`, `overlap`, `rank`. The members' `rank` (#298) is the place the name holds in the cap-descending classification universe, and `run_rows` reads that table `theme_id, rank NULLS LAST, ticker`: it is the order the naming prompt takes its example companies in, so they are the theme's largest names (avo's B, 19 Nov 2026); additive, added by `ALTER TABLE ADD COLUMN`, no schema bump, and a run written before it reads NULL and sorts last | — |
| `theme_runs` | `id`, `created_at`, `k_fine`, `k_medium`, `k_coarse`, `jaccard`, `is_current`, `session_date DATE`, `run_at DOUBLE` (schema 11); the five nullable validation numbers `val_peer_recall_25`, `val_hand_precision_10`, `val_gics_purity`, `val_etf_recall_medium`, `val_seed_ari` (all `DOUBLE`, #341, `module_relatedness/validation/`; added by `ALTER TABLE ADD COLUMN`, no schema bump; `val_peer_recall_25` = ETF-set mean, denominator `min(25, n-1)`) | — |
| `llm_cache` | `cache_key`, `ticker`, `cik`, `model`, `thinking`, `effort`, `prompt_version`, `input_hash`, `fetched_at`, `status` | `response` |
| `job_runs` | `run_id`, `job_id`, `module`, `lane`, `trigger`, `source`, `pid`, `registry_name`, `queued_at DOUBLE`, `started_at DOUBLE`, `finished_at DOUBLE`, `status` (`queued`/`running`/`done`/`error`/`cancelled`/`lost`, the `app/jobs.py` vocabulary), `error`, `message` | `params`, `counts` |
| `run_registry` | `key`, `value` | — |
| `sec13f_security_meta` | `ticker`, `fetched_at DOUBLE` (#127; NULL on older rows is unknown, never 0) | `entry` (`{name, sector, type}`) |
| `sec13f_totals` | `ticker` | `entry` (`{period: metrics}`) |
| `sec13f_edgar_backfill` | `cik`, `period`, `accession`, `fetched_at` | — |
| `etf_holdings` | `ticker`, `provider` (`uw`/`yfinance`), `fetched_at DOUBLE` (#303) | `entry` (holdings list) |
| `price_bars_daily` | `ticker`, `session_date DATE` (NY session date), `open`/`high`/`low`/`close`/`adj_close`/`volume DOUBLE`, `split_ratio DOUBLE` (always NULL from #156 on; splits are rows of `price_actions`), `adj_source`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, session_date)`; append (first write of a key wins; v10 key was `(ticker, date)`, rebuilt by the first v11 call with the rows kept) | — |
| `catalyst_events` | `ticker`, `event_date DATE`, `date_precision`, `kind`, `title`, `source`, `source_event_id`, `source_url`, `confidence`, `nct_id`, `fetched_at DOUBLE`. Key `(source, source_event_id)` | — |
| `orphan_designations` | `ticker`, `generic_name`, `designation`, `date_designated DATE`, `designation_status`, `approval_status`, `marketing_approval_date DATE` / `trade_name` (the earliest approval), `sponsor`, `fetched_at DOUBLE`. Key `(ticker, generic_name, designation, date_designated)` | `approvals` (every `{marketing_approval_date, trade_name}`) |
| `orphan_lookups` | `ticker`, `session_date DATE`, `sec_name`, `query`, `match` (`matched`/`unmatched`/`no_hits`/`failed`), `provider_status`, `n_rows INTEGER`, `error`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, session_date)` (schema 11; was `(ticker)`) | `candidates` |
| `forecast_ledger` | `source`, `forecast_date DATE`, `subject`, `target_type`, `target_date DATE` (NOT NULL), `frozen_at DOUBLE`, `run_id`, `model_version`, `rank INTEGER`, `score DOUBLE`, `bucket`, `market_cap DOUBLE`, `sector`, `shown_price DOUBLE`, `stop DOUBLE`, `target DOUBLE`. Key `(source, forecast_date, subject, target_type, target_date)`; no outcome columns | `probs` |
| `forecast_outcomes` | The ledger key (`source`, `forecast_date DATE`, `subject`, `target_type`, `target_date DATE` NOT NULL) + `horizon_days INTEGER`, `ref_price DOUBLE`, `mfe DOUBLE`, `mae DOUBLE`, `sessions_seen INTEGER`, `status` (`open`/`closed`/`no_bars`/`split_check`), `computed_at DOUBLE`, `model_version`, `run_id`. Key `(source, forecast_date, subject, target_type, target_date, horizon_days)`; keyed upsert (derived, #380 S0, added after schema 11 with no bump); no writer since RC-ER0, rows kept for rollback | — |
| `forecast_baselines` | `forecast_date DATE`, `horizon_days INTEGER`, `basis` (`universe` or `vol_decile_1` … `vol_decile_10`, 1 the calmest), `n INTEGER` (members with a measurable outcome), `ge20`/`ge10`/`ge5 INTEGER` (cumulative counts of them whose MFE reached 20% / 10% / 5%), `mfe_mean DOUBLE`, `mae_mean DOUBLE`, `vol_lo DOUBLE`, `vol_hi DOUBLE` (the decile's boundaries, `vol_lo` inclusive and `vol_hi` exclusive, NULL at either end), `status` (`open`/`closed`), `computed_at DOUBLE`, `model_version`, `run_id`. Key `(forecast_date, horizon_days, basis)`; keyed upsert (derived, #25 HR-1, added after schema 12 with no bump); no writer since RC-ER0, rows kept for rollback | — |
| `swing_record` / `fundamentals_record` / `ag_record` | `session_date DATE`, the columns of `swing_scores` / `fundamentals_scores` / `ticker_scores` (read off their entries, so a new score column is recorded too), `security_id`, `cik`, `rule_version`, `code_commit`, `run_id`, `recorded_at DOUBLE`. Key `(session_date, ticker)`; append-only, first write wins (`history`, #3019, added with no bump) | `builds` |
| `chart_setups_record` | `session_date DATE`, `setup`, `ticker`, `name`, `sector`, `industry`, `market_cap DOUBLE`, `merger_filed DATE`, `price DOUBLE`, the figures of `module_chart_setups/setups.py` `columns` (each `DOUBLE`), `rule_version`, `security_id`, `cik`, `code_commit`, `run_id`, `recorded_at DOUBLE`. Key `(session_date, setup, ticker)`; append-only, first write wins (`history`, #3019, added with no bump) | `builds` |
| `value_chain_record` | `src`, `counterparty`, `relation`, `change` (`first`/`added`/`changed`/`removed`), `dst_name`, `dst_ticker`, `snippet`, `filed`, `share_pct DOUBLE`, `source`, `accession`, `security_id`, `cik`, `code_commit`, `run_id`, `recorded_at DOUBLE`. Key `(src, counterparty, relation, recorded_at)`; append-only (`history`, #3019, added with no bump) | `builds` |
| `relatedness_record` | `ticker`, `rule_version`, `security_id`, `cik`, `code_commit`, `run_id`, `recorded_at DOUBLE`. Key `(ticker, recorded_at)`; append-only (`history`, #3019, added with no bump) | `peers` (`[{peer, score}, ...]`), `builds` |
| `earnings_rule_record` | `forecast_date DATE`, `subject`, `component` (`rule1_drivers` .. `rule8_sentiment`, `direction`, `volatility_edge`, `confidence`, `card`; `run` under the subject `_RUN`), `earnings_date DATE`, `earnings_time`, `score DOUBLE`, `weight DOUBLE`, `coverage DOUBLE`, `available BOOLEAN`, `contribution DOUBLE`, `model_version`, `run_id`, `frozen_at DOUBLE`. Key `(forecast_date, subject, component)`; append-only, first write wins (`history`, #1250, added after schema 13 with no bump) | `flags`, `reasons`, `metrics` |
| `lifecycle_record` | `forecast_date DATE`, `subject`, `name`, `security_id`, `cik`, `board_column` (`aligned`/`turning`/`desert`), `chart`, `stage`, `fall_now DOUBLE`, `fall_trough DOUBLE`, `fall_with_dividends DOUBLE`, `x_trough DOUBLE`, `base_months INTEGER`, `peak DOUBLE`, `peak_day DATE`, `trough DOUBLE`, `trough_day DATE`, `from_high DOUBLE`, `sma150`/`sma200`/`sma200_before DOUBLE`, `net_income DOUBLE`, `fy_end DATE`, `filed DATE`, `share_change DOUBLE`, `share_note`, `ttm_net_income DOUBLE`, `first_day DATE`, `relisted DATE`, `spin_off DATE`, `odd_prints INTEGER`, `dollar_volume DOUBLE`, `model_version`, `run_id`, `frozen_at DOUBLE`. Key `(forecast_date, subject)`; append-only, first write wins (`history`, #65, added with no bump) | — |
| `earnings_report_move` | `forecast_date DATE`, `subject`, `earnings_date DATE`, `earnings_time`, `date_source` (`rule_record`/`screener`), `anchor_session DATE`, `anchor_close DOUBLE`, `session_1 DATE`, `close_1 DOUBLE`, `move_1 DOUBLE`, `session_5 DATE`, `close_5 DOUBLE`, `move_5 DOUBLE`, `status` (`open`/`closed`/`no_bars`/`split_check`/`no_report_time`/`no_report_date`/`error`), `computed_at DOUBLE`, `model_version`, `run_id`, `resolved_on DATE` (the session of the last close a move used, NULL with none; #1933, so a replay of day D reads only what was known by D). Key `(forecast_date, subject)`; keyed upsert (derived, #1250, added after schema 13 with no bump); no writer since RC-ER0, rows kept for rollback | — |
| `earnings_wide_record` | `cik`, `component` (`rule2_guidance` today), `model_version`, `input_sha256`, `ticker`, `record_date DATE`, `expected_report_date DATE`, `score DOUBLE`, `available BOOLEAN`, `source`, `run_id`, `frozen_at DOUBLE`. Key `(cik, component, model_version, input_sha256)`; append-only, first write wins (`history`, #1964, added after schema 13 with no bump); no writer since RC-ER0, rows kept for rollback | `metrics`, `inputs` |
| `rotation_snapshots` | `as_of_date`, `ticker`, `name`, `"group"`, `close_price`, `rs_*`, `rs_ratio`, `rs_momentum`, `quadrant`, `benchmark`, `generated_at`, `source` (`live` from a Rotation Fetch, `backfill` from a range backfill; added by #374, no schema bump; older rows are NULL). Since M-ROT-2 (#374) both come from one function on D01 weekly closes and `as_of_date` is the latest complete session they end on (no weekend or holiday rows) | — |
| `ticker_scores` | 30 scalar columns (`market_cap DOUBLE`, `sector`, `industry_group`, `sub_industry`, `themes`, `signals`, …), plus `tier INTEGER` (3 Balanced, 2 Strong, NULL none), `flags` (JSON list of the C17/C18 data checks), `model_version` (the AG model version that scored the row), `anchor_fy INTEGER`, `prior_fy INTEGER` and `period_ends` (JSON object: revenue ends of the anchor and two prior years, balance-sheet and cash-flow ends), added by #380 AG W1 with no schema bump (ALTER on the first store call; rows of an older Fetch read NULL and the board shows them under a "scored before" notice) | — |
| `sec13f_submissions` | `accession`, `cik`, `period`, `filing_date`, `type`, `report_type`, `is_amendment`, `amendment_type`, `amendment_no`, `other_managers_count` | — |
| `sec13f_holdings` | `accession`, `line_no`, `cusip`, `cik`, `shares`, `value`, `period`, `putcall`, `sshprnamttype`, `title_of_class`, `investment_discretion`, `other_manager`, `voting_sole`, `voting_shared`, `voting_none`; `PRIMARY KEY (accession, line_no)` | — |
| `sec13f_cusip_names` | `cusip`, `name_norm`, `name_raw`, `count` | — |
| `sec13f_ingested_zips` | `filename`, `ingested_at` | — |
| `security_master` | `ticker`, `cik`, `cik_source`, `exchange`, `name`, `name_source`, `security_type`, `type_source`, `type_asof`, `sector`, `sector_source`, `industry_group`, `group_source`, `industry`, `industry_source`, `sub_industry`, `sub_source`, `gics_asof`, `updated_at`, `figi`, `composite_figi`, `share_class_figi`, `exch_code`, `security_description`, `figi_source`, `sic`, `sic_description`, `sic_group2`, `sic_source`, `cusip`, `cusip_source`, `isin`, `isin_source` (one row per ticker; every field carries its `<field>_source`; since #265 `sector` is one of the 11 Morningstar names, from the S&P 1500 list for its own names, else UW / Yahoo / SIC / type rule (#272), `industry` is UW's text, and `industry_group`, `group_source`, `sub_industry`, `sub_source` are NULL; since #272 `sic` is the 4-digit code (TEXT, leading zero kept), `sic_group2` its two-digit major group and `sic_source` `sec_submissions` or `sec_company_sic`, raw and independent of the sector; since #267 the five FIGI columns are copied from the last good `openfigi` row, never blanked, with `figi_source` `openfigi`; since #127 `cusip` is the OpenFIGI 13F map inverted by ticker (`cusip_source` `openfigi_13f`; two CUSIPs for one ticker keep the newest `valid_from`, then the lowest CUSIP) and `isin` is the ISO 6166 value derived from a digit-leading valid CUSIP (`isin_source` `derived_cusip`; a CINS or a name with no CUSIP is NULL in `isin`, and NULL in both when the map has no CUSIP); nothing reads the FIGI columns yet) | — |
| `identity_conflicts` | `ticker`, `kind`, `field`, `side_a`, `side_b`, `note`, `first_seen`, `last_seen` (key `(ticker, kind, field)`) | — |
| `identity_runs` | `run_id`, `started_at`, `finished_at`, `status` | `sources` (per-source status/counts/error), `counts` |
| `board_settings` | Gone with the old store (#860); saved settings now live in the ops store's `board_setting_change`. Was: `board`, `key`, `value DOUBLE`, `updated_at`, `value_text TEXT` (a text setting, #360: each LLM job's `<JOB>_WRITER` / `<JOB>_MODEL` on the `llm_writers` board, `core/llm_jobs.py`, #404; a row fills `value` or `value_text`; nullable, added by `ALTER TABLE ADD COLUMN`, no schema bump) (key `(board, key)`; only user overrides — defaults are read from the board's config, and a Save is one transaction and a Reset deletes the board's rows in one statement, serialized by a lock; every save, drop and Reset is kept in `board_settings_changes`, a Reset as one change (#306); `core/board_settings.py`, issue #40; read by Co-movement (`module_comovement/settings.py`) and by Swing for its screen/score thresholds (`module_swing_potential/settings.py`, #384 SW-S4), whose stored overrides also feed the forecast ledger's model version) | — |
| `watchlist` | `ticker` (one row per pinned ticker until PR 4; unwritten since, the stock watch list in `ops.sqlite` replaced it) | — |
| `migration_manifest` | `dataset`, `migrated_at`, `schema_version`, `source_count`, `source_bytes`, `source_hash`, `verify` | — |
| `store_meta` | `key`, `value` | — |
| `store_schema` | `key`, `value` (one row, key `schema_version`, this code's `_SCHEMA_VERSION`; the same table is created in every store file on ensure, #26 PL7, no schema bump — not `store_meta`'s ticker-store `schema_version`) | — |
| `price_actions` | `ticker`, `ex_date DATE`, `action`, `value DOUBLE`, `session_date DATE`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, ex_date, action)` | — |
| `index_levels_daily` | `symbol`, `session_date DATE`, `open DOUBLE`, `high DOUBLE`, `low DOUBLE`, `close DOUBLE`, `volume DOUBLE`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(symbol, session_date)`; prices.duckdb (#293) | — |
| `short_interest` | `ticker`, `session_date DATE`, `market_date DATE`, `short_interest DOUBLE`, `si_float DOUBLE`, `total_float DOUBLE`, `days_to_cover DOUBLE`, `fee_rate DOUBLE`, `rebate_rate DOUBLE`, `short_shares_available DOUBLE`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, session_date)` | `payload` |
| `vendor_financials` | `ticker`, `source`, `statement`, `report_type`, `period_end DATE`, `valid_from DATE`, `status`, `revenue DOUBLE`, `gross_profit DOUBLE`, `operating_income DOUBLE`, `ebitda DOUBLE`, `net_income DOUBLE`, `operating_cash_flow DOUBLE`, `total_assets DOUBLE`, `inventory DOUBLE`, `receivables DOUBLE`, `deferred_revenue DOUBLE`, `rpo DOUBLE`, `total_debt DOUBLE`, `interest_expense DOUBLE`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, source, statement, report_type, period_end, run_at)` | `payload` |
| `earnings_history` | `ticker`, `endpoint`, `report_date DATE`, `valid_from DATE`, `status`, `report_time`, `actual_eps DOUBLE`, `eps_estimate DOUBLE`, `surprise_pct DOUBLE`, `expected_move_perc DOUBLE`, `post_earnings_move_1d DOUBLE`, `fiscal_period_end DATE`, `report_type`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, endpoint, report_date, run_at)` | `payload` |
| `estimate_snapshots` | `ticker`, `session_date DATE`, `period`, `eps_est_analysts DOUBLE`, `eps_est_avg DOUBLE`, `eps_est_low DOUBLE`, `eps_est_high DOUBLE`, `eps_est_year_ago DOUBLE`, `eps_est_growth DOUBLE`, `rev_est_analysts DOUBLE`, `rev_est_avg DOUBLE`, `rev_est_low DOUBLE`, `rev_est_high DOUBLE`, `rev_est_year_ago DOUBLE`, `rev_est_growth DOUBLE`, `eps_trend_current DOUBLE`, `eps_trend_7d DOUBLE`, `eps_trend_30d DOUBLE`, `eps_trend_60d DOUBLE`, `eps_trend_90d DOUBLE`, `eps_rev_up_7d DOUBLE`, `eps_rev_up_30d DOUBLE`, `eps_rev_down_7d DOUBLE`, `eps_rev_down_30d DOUBLE`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, session_date, period)` | `payload` |
| `identity_cusip` | `cusip`, `valid_from DATE`, `status`, `ticker`, `figi`, `share_class_figi`, `share_class`, `name`, `exch_code`, `security_type`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(cusip, run_at)` | — |
| `ownership_snapshot` | `ticker`, `session_date DATE`, `source`, `shares_outstanding DOUBLE`, `insider_pct DOUBLE`, `institutional_pct DOUBLE`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(ticker, session_date, source)` | — |
| `earnings_calendar` | `session_date DATE`, `earnings_date DATE`, `ticker`, `report_session`, `sector`, `full_name`, `marketcap DOUBLE`, `expected_move_perc DOUBLE`, `street_mean_est DOUBLE`, `pre_earnings_close DOUBLE`, `post_earnings_close DOUBLE`, `report_time`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(session_date, earnings_date, ticker, report_session)` | `item` |
| `macro_series` | `series_id`, `obs_date DATE`, `source`, `value DOUBLE`, `frequency`, `proxy_for`, `session_date DATE`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(series_id, obs_date, source)` | — |
| `vol_index_daily` | `symbol`, `session_date DATE`, `source`, `open DOUBLE`, `high DOUBLE`, `low DOUBLE`, `close DOUBLE`, `operator`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(symbol, session_date, source)` | — |
| `cftc_cot` | `report_type`, `market`, `report_date DATE`, `release_date DATE`, `open_interest DOUBLE`, `asset_mgr_long DOUBLE`, `asset_mgr_short DOUBLE`, `asset_mgr_change_long DOUBLE`, `lev_money_long DOUBLE`, `lev_money_short DOUBLE`, `lev_money_change_long DOUBLE`, `dealer_long DOUBLE`, `dealer_short DOUBLE`, `dealer_change_long DOUBLE`, `session_date DATE`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(report_type, market, report_date)` | `raw_row` |
| `economic_calendar` | `session_date DATE`, `event_ts DOUBLE`, `event`, `type`, `forecast`, `prev`, `reported_period`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(session_date, event_ts, event, type)` | `raw_row` |
| `news_events` | `event_ts DOUBLE`, `event`, `type`, `importance INTEGER`, `forecast`, `prev`, `reported_period`, `first_seen DOUBLE`, `last_seen DOUBLE`, `retired_at DOUBLE`, `run_id`, `run_at DOUBLE`, and for the FDA lane (#807) `ticker`, `drug`, `catalyst`, `target_text`, `target_precision`, `indication`, `status`, `outcome`, `url`. Key `(event_ts, event, type)` | — |
| `news_highlight` | `session_date DATE`, `event_ts DOUBLE`, `event`, `type`, `importance INTEGER`, `forecast`, `prev`, `text`, `text_source`, `run_id`, `run_at DOUBLE`. Key `session_date` | — |
| `news_headlines` | `headline_id`, `provider`, `published_at DOUBLE`, `headline`, `source`, `tickers`, `url`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`, `kind`, `option`, `x_check`. Key `headline_id` | — |
| `news_earnings` | `week_start DATE`, `ticker`, `company`, `report_date DATE`, `report_time`, `confirmed BOOLEAN`, `source`, `run_id`, `run_at DOUBLE`. Key `(week_start, ticker)` | — |
| `news_meta` | `key`, `value`, `run_at DOUBLE`. Key `key` | — |
| `news_reading` | `window_end DOUBLE`, `field`, `window_start DOUBLE`, `value`, `quote`, `headline_id`, `source`, `published_at DOUBLE`, `provider`, `model`, `prompt_version`, `headlines INTEGER`, `run_id`, `run_at DOUBLE`. Key `(window_end, field)` | — |
| `news_reading_second` | `window_end DOUBLE`, `field`, `window_start DOUBLE`, `value`, `quote`, `headline_id`, `source`, `published_at DOUBLE`, `provider`, `model`, `prompt_version`, `headlines INTEGER`, `run_id`, `run_at DOUBLE`. Key `(window_end, field)` | — |
| `news_sentiment` | `headline_id`, `label`, `p_pos DOUBLE`, `p_neu DOUBLE`, `p_neg DOUBLE`, `model_version`, `scored_at DOUBLE`, `run_id`. Key `headline_id` | — |
| `welcome_snapshot` | `series`, `session_date DATE`, `close DOUBLE`, `prev_close DOUBLE`, `change DOUBLE`, `change_pct DOUBLE`, `spark`, `run_id`, `run_at DOUBLE`. Key `(series, session_date)` | — |
| `welcome_earnings` | `earnings_date DATE`, `ticker`, `report_session`, `full_name`, `expected_move_perc DOUBLE`, `report_time`, `source_session DATE`, `first_seen DOUBLE`, `last_seen DOUBLE`, `retired_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(earnings_date, ticker, report_session)` | — |
| `welcome_freshness` | `job`, `last_status`, `last_finished_at DOUBLE`, `last_ok_at DOUBLE`, `last_failed_at DOUBLE`, `last_error`, `run_id`, `run_at DOUBLE`. Key `job` | — |
| `welcome_breadth` | `session_date DATE`, `universe INTEGER`, `names INTEGER`, `advancers INTEGER`, `decliners INTEGER`, `above_50d INTEGER`, `above_50d_of INTEGER`, `near_high INTEGER`, `near_high_of INTEGER`, `run_id`, `run_at DOUBLE`. Key `session_date` | — |
| `credit_report_reports` | `sha256`, `file_name`, `run`, `report_date DATE`, `pages INTEGER`, `status`, `cells INTEGER`, `rejected INTEGER`, `reason`, `extract_sha256`, `run_id`, `run_at DOUBLE`. Key `sha256` | — |
| `credit_report_fields` | `sha256`, `seq INTEGER`, `section`, `item`, `col`, `printed`, `text`, `value DOUBLE`, `unit`, `asof_date DATE`, `page INTEGER`, `status`, `reason`, `run_id`, `run_at DOUBLE`. Key `(sha256, seq)` | — |
| `portfolio_reports` | `report_date DATE`, `account`, `period_from DATE`, `period_to DATE`, `generated_at`, `base_currency`, `positions INTEGER`, `net_value DOUBLE`, `adds_up BOOLEAN`, `off_kinds`, `run_id`, `run_at DOUBLE`. Key `(report_date, account)` | — |
| `portfolio_positions` | `report_date DATE`, `account`, `conid`, `kind`, `sub_kind`, `symbol`, `name`, `ticker`, `currency`, `fx DOUBLE`, `exchange`, `isin`, `underlying`, `underlying_conid`, `multiplier DOUBLE`, `strike DOUBLE`, `expiry DATE`, `put_call`, `quantity DOUBLE`, `price DOUBLE`, `value DOUBLE`, `value_base DOUBLE`, `cost_price DOUBLE`, `cost DOUBLE`, `pnl DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(report_date, account, conid)` | — |
| `portfolio_cash` | `report_date DATE`, `account`, `currency`, `amount DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(report_date, account, currency)` | — |
| `portfolio_values` | `value_date DATE`, `account`, `cash DOUBLE`, `stock DOUBLE`, `options DOUBLE`, `bonds DOUBLE`, `funds DOUBLE`, `total DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(value_date, account)` | — |
| `portfolio_status` | `id`, `kind`, `said`, `run_id`, `run_at DOUBLE`. Key `id` | — |
| `backtest_runs` | `run_id`, `rule_key`, `rule JSON`, `testable BOOLEAN`, `tries_then INTEGER`, `panel`, `engine INTEGER`, `result JSON`, `curve JSON`, `run_at DOUBLE`. Key `run_id` | — |
| `spx_raw_days` | `session_date DATE`, `requested_date`, `api_snapshot_time`, `origin`, `spot DOUBLE`, `zero_dte_expiry`, `file_count INTEGER`, `manifest BLOB`, `stored_at DOUBLE`. Key `session_date` | — |
| `spx_raw_files` | `session_date DATE`, `file`, `sha256`, `bytes INTEGER`, `body BLOB`, `stored_at DOUBLE`. Key `(session_date, file)` | — |
| `spx_brier` | `asof_date DATE`, `scenario_probs JSON`, `outcome`, `brier DOUBLE`, `rule`, `target`, `bands JSON`, `resolved_on`, `resolved_close DOUBLE`, `updated_at DOUBLE`. Key `asof_date` | — |
| `spx_gex_daily` | `session_date DATE`, `is_friday_close BOOLEAN`, `spot`, `net_dex`, `net_gex_oi`, `net_vanna`, `live_charm`, `vanna_at_spot`, `charm_live_sum`, `matrix_gex`, `source_chip`, `regime`, `vix`, `updated_at DOUBLE`. Key `session_date` | — |
| `spx_meta` | `key`, `value`, `updated_at DOUBLE`. Key `key` | — |
| `sec13f_board_cells` | `ticker`, `period DATE`, `shares`, `value`, `holders INTEGER`, `top10_pct`, `hhi`, `new_holders INTEGER`, `exited_holders INTEGER`, `buy_flow`, `sell_flow`, `breadth`, `breadth_chg`, `complete BOOLEAN`, `closed BOOLEAN`, `stored_at DOUBLE`. Key `(ticker, period)` | — |
| `sec13f_board_breaks` | `ticker`, `period DATE`, `kind`, `cik`, `filer_name`, `shares DOUBLE`, `stored_at DOUBLE`. Key `(ticker, period, kind, cik)` | — |
| `sec13f_board_meta` | `key`, `value`, `updated_at DOUBLE`. Key `key` | — |
| `wl_list` | `list_id`, `name`, `description`, `position INTEGER`, `feeds`, `created_at DOUBLE`, `created_by`, `updated_at DOUBLE`. Key `list_id`; boards/watchlists.duckdb (#786) | — |
| `wl_section` | `list_id`, `section_id`, `name`, `position INTEGER`, `created_at DOUBLE`. Key `(list_id, section_id)` | — |
| `wl_item` | `list_id`, `symbol`, `section_id`, `position INTEGER`, `exchange`, `ticker`, `coverage`, `note`, `added_at DOUBLE`, `added_by`. Key `(list_id, symbol)` | — |
| `wl_change` | `list_id`, `symbol`, `action`, `changed_at DOUBLE`, `changed_by`, `note`. Key `(list_id, symbol, changed_at, action)` | — |
| `source_checks` | `dataset`, `source`, `key`, `checked_at DOUBLE`, `run_id`. Key `(dataset, source, key)` | — |
| `price_checks` | `dataset`, `source`, `key`, `checked_at DOUBLE`, `run_id`. Key `(dataset, source, key)`; prices.duckdb (#156) | — |
| `sec13f_filers` | `accession`, `cik`, `period`, `name`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(accession)` | — |
| `sec_submissions` (edgar DB) | `cik`, `accession`, `form`, `filing_date DATE`, `primary_document`, `items`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(cik, accession)` | — |
| `sec_submissions_cik` (edgar DB) | `cik`, `valid_from DATE`, `status`, `name`, `sic`, `sic_description`, `entity_type`, `source`, `fetched_at DOUBLE`, `run_id`, `run_at DOUBLE`. Key `(cik, run_at)` | `tickers`, `exchanges` |

Notes:
- Several caches are **partially flattened**: the scalar field a query filters
  on was hoisted out of the JSON into a real column
  (`ticker_payload_cache.fetched_at`, `rotation_holdings.date`), while the
  heterogeneous remainder of the record
  stays in the `payload`/`rows` JSON column.
- `ticker_scores.themes` / `signals` (and, since #380 W1, `flags` / `period_ends`) are `TEXT` columns that
  *contain* JSON text (SQLite legacy) — typed columns, JSON values. The runtime theme SSoT is the
  separate `ticker_themes` table, not these blobs.
- `edgar_financials` holds the only large JSON payload left (~146 MB of text,
  ~21 KB per ticker); it is always read per-ticker (`WHERE ticker = ?`), so it is
  not flattened. DuckDB stores string cells that large **uncompressed** (and
  `force_compression='zstd'` does not change that), so `annual`/`quarterly` and
  `chain_filings.item_text` (~169 MB of prose) are zlib-compressed in Python:
  MANIFEST `"compress": {column: "json"|"text"}` on a `BLOB` column; `write_rows`
  compresses, `get`/`get_all` decompress. Raw SQL sees bytes — read those columns
  through `get`/`get_all`. An existing table whose column is still text is rebuilt
  once (in one transaction) by `_ensure_table`; that rebuild also undid the old
  double-JSON-encoding of every `edgar_financials` row (a `_migrate_edgar_tables`
  bug: `query()` returned the JSON as text and `write_rows` encoded it again, so
  `sec_edgar.get_fundamentals` never got a list back and treated the cache as
  empty). On the live store: edgar.duckdb 507 MB → 81 MB after rebuild +
  compaction. The `quote` column is JSON rather than a pinned `STRUCT` so new
  provider fields are never silently dropped.

## The market store (`market/`)

The new data system (#206 F1/D1, #217 F12/D4), built beside the `.store/` files above, which it does not touch. One
**builder** process writes it; the dashboard and the boards only read it, through the library package `rcdata`.
PR 1 lays the skeleton and proves it on the SPX expiry-strike slice and the market-wide series; the views under the
old table names, the routes and the Settings cards come in later PRs.

**Where a board's SQL lives (#217, F12).** A board reads through one reader module of its own, `store_reads.py`,
and carries no `SELECT` and no table name anywhere else. A board on the serving layer reads `rcdata.read` through it
(`module_spx_gamma/store_reads.py`, `module_earnings_radar/store_reads.py`); a board with a file of its own reads that
file through it (`module_news/store_reads.py`, which owns the four `news_*` table names, every read of
`boards/news.duckdb` from any package, and the SQL that cuts the page's three headline lanes). The writes stay with
the code that produces the rows, but they take their table names from the reader, so a rename or a new column is a
change to one file. Each step's `tests/test_store_reads_217.py` pins it: no file but the reader
queries that store, no module of the board spells one of its table names, and every table the manifest files under
that `db` is named in the reader. The strangler is board by board — on `main` at `d349458` there were 83 non-test
`rawstore.query` calls; the News board (PR #1195) took 20 of them plus 3 Welcome-card reads of the same store,
leaving 60.

The Relatedness board is the second step: `module_relatedness/store_reads.py` owns the eleven table names of
`boards/relatedness.duckdb` and the 15 reads of it — 10 in the board, 2 in `module_sector_rotation/theme_focus.py`
and 3 in `core/universe.py`, which held its own copy of the pinned-run lookup and of the
`theme_id = ? OR starts_with(theme_id, ?)` predicate that means "the rows of this run", so the board and the one
Theme vocabulary (ADR-2) now cut a run the same way by construction. 59 non-test `rawstore.query` calls -> 45.

The Co-movement board is the third step: `module_comovement/store_reads.py` owns the four table names of
`boards/comovement.duckdb` and the 13 reads of it — 10 in `module_comovement/engine.py` and 3 in
`module_relatedness/engine.py`, which held the Co-movement board's own rule for picking the run to read (the
newest prices, then the board's default window (#95), then the latest), so the two boards could disagree about
which run is the current one. The dated run is still written in one transaction in `engine._persist`, table names
from the reader. 45 non-test `rawstore.query` calls -> 33.

The last two boards follow. **Welcome** (`module_welcome/store_reads.py`, 5 reads): the four table names already
sat in one module, so what this step took was the SQL, and with it two pairs of reads of the same table that have
to agree — the tile's "newest close per series" and the build's "what do I already hold", and the card's two-day
earnings cut with its `retired_at IS NULL` beside the build's without it (45 -> 41 on its own base).
**Sector Rotation**
(`module_sector_rotation/store_reads.py`, 5 reads): 3 in `store.py`, 1 in `etf_holdings.py` and one in
`core/provenance.py` — the board's **data date**, resolved by SQL three directories from its tables, which is the
shape of the News bug (`news_calendar` never existed, and a read swallows `CatalogException`, so that board's date
had been blank for ever). A date that comes from a board's rows is read by that board. 33 -> 30.

That is every board with a file of its own. What is left under `rawstore.query` is `core`'s own single-purpose
modules (`provenance.py`, `ledger.py`, `ticker_store.py`, `ticker_themes.py`,
`universe.py`), each already the only owner of its tables, where wrapping buys nothing: #217's harm is a rename
touching every file of a board, and that does not apply there.

**The first board on it: SPX Gamma (PR 3, D7).** `module_spx_gamma/store_reads.py` is the board's one reader (D4:
no SQL of its own, no kept connection; a missing day is a "not stored" marker, never an exception or a provider call).
Since #330 it reads through the needs layer, `needs.ask(need, as_of=day)` over `market.spx_expiry_strike`,
`market.spx_greek_expiry_strike`, `market.vix`, `market.cot`, `market.cot_release`, `market.spx_close`, since #1433 `market.economic_calendar` for the week's volatility calendar and, since A5/M35, `options.spx_chain` (its `READS`;
the 0-1 DTE slice and the greek grid come from the evening ThetaData chain `thetadata/spx_chain` (table `spx_chain_expiry_strike`) when it holds the day, else from the two UW datasets, kept as the history of the days before it;
the greek grid feeds the DTE-band walls, falling back to the day's own per-expiry files when the day is not stored, #291). v2's single-stock view (#62) reads `options.daily`, `options.strikes`
and `options.chain`: the levels, the exposure per strike and the contracts the evening chain stores for each option watch-list name. VIX and COT are judged against the day rendered, not
the newest session, with the catalog's lag limits; the closes and the 0-1 DTE slice keep their own rules, and a day
the calendar's holiday table does not cover keeps its rows with the lag left undecided: the 0-1 DTE dollar OI gamma per strike (`call_gamma_oi + put_gamma_oi` over the
expiries 0 and 1 DTE of `spx_gamma_expiry_strike`; a day whose session has not closed reads the previous session's
snapshot kept to the expiries from the day on, decision A3; that is the day's 0 DTE expiry only, labelled "0 DTE only
(previous-session snapshot, <date> <time>)" on the pin line and in the banner, a smaller and conservative sum, review
SF2) for the $10B pin and $200M squeeze tests (review S4; a day without the slice has neither a pin flag nor a squeeze
trigger, avo 28 Oct 2026); the
VIX family (`VIX`, `VIX9D`, `VIX3M`, `VIX6M`, `VIX1Y`, `VVIX`: the newest observation on or before the day, inside
3 sessions); the E-mini TFF report (`cftc:tff:13874A:*`: the newest report released on or before
the day, inside 10 sessions, on CFTC's own release day from the stored schedule (`CFTC_COT_RELEASE_LAG`, #227: days
from each report to its release, keyed on the report's day, fetched weekly; two reports a week since 14 Dec 2026, Monday's out on Wednesday and Wednesday's on Friday, #3020); a report the schedule does not cover
counts as released on Tuesday + 3 days, or since then its own day + 2, an estimate the label marks with "~"; an unreleased report is never judged; the weekly change is this report minus the one nearest to seven days before it, decision A5; None, shown "n/a (gap)", when no report is 5 to 9 days older (#228)); and Cboe's
`SPX` closes for the 8-week window (one column: no open, high, low or volume, decision A6). The job of an accepted
Fetch queues `uw/spot_expiry_strike` and `market_series` with `requested_by` `spx_gamma` (`ops.enqueue_once`) and
renders at once with what is stored.

**Roots** (environment, read in `core/config.py` through `_root()` like `RC_STORE_DIR`; the repo-local defaults
`.market/` and `.market_raw/` are git-ignored, so a checkout, the tests and the cloud never touch a server path):

| Variable | Constant | Holds |
|---|---|---|
| `RC_MARKET_DIR` | `MARKET_DIR` | The serving DuckDB files and `ops.sqlite` (the server's SSD); with `RC_REDIS_URL` set and no `RC_REDIS_NAMESPACE`, also the key of the Redis namespace the ops state lives in |
| `RC_MARKET_RAW_DIR` | `MARKET_RAW_DIR` | `raw/<source>/<dataset>/...` and `parquet/<source>/<dataset>/<partition>/` (the HDD) |
| `RC_MARKET_RAW_MARKER` | `rcdata.build.base.RAW_MARKER_ENV` | Optional: a file name under `RC_MARKET_RAW_DIR` that only the mounted HDD holds; when set, a run without that file refuses before its fetch (#292 N-2). Unset, nothing is checked |

The same gate (`base.raw_disk_problem`, called once in `run_request` before the fetch) also refuses while
`RC_MARKET_RAW_DIR` itself is unset. The marker alone could not: it is read from the same environment file as the
root, so a command run by hand on the server — which sees neither — fell back to `<repo>/.market_raw`, wrote its
raw file and its Parquet partition into the live checkout on the SSD, and still reported success (#1557, measured
26 Nov 2026 on the final `uw/institutions` snapshot). The repo-local default stays the default for an import, a
read and the tests; a fetch into it has to name the path.

**Build memory.** The one read-write connection of a build (`serving.build`) is opened with DuckDB's `memory_limit`
and `threads` from `RC_DUCKDB_THREADS` (default `3`); an empty or invalid value keeps the default. The memory limit
**follows the machine at build start** (`serving.auto_memory_limit`): `RC_DUCKDB_MEMORY_SHARE` (default `0.6`) of
what is still available, held between `RC_DUCKDB_MEMORY_FLOOR` (default `2GB`) and `RC_DUCKDB_MEMORY_CAP`
(default `12GB`). "Available" is the smaller of the kernel's `MemAvailable` and the headroom of the process's own
cgroup v2 limits (`memory.max` / `memory.high` minus `memory.current`, at every level up to the root, because a
limit on a parent slice binds its children): on homesrv the builder runs under a systemd `MemoryMax`, so free host
RAM alone would be a limit the cgroup kills the build for taking. A fixed 5 GB was both too much and too little —
the `sec_forms` build of 19 Nov 2026 was OOM-killed at it while about 10 GB was free. `RC_DUCKDB_MEMORY_LIMIT`
(a DuckDB size such as `5GB`) overrides all of it, and `5GB` stays the fallback for a machine whose free memory
cannot be read. Each build logs the limit it got, its threads and what was available. Over the limit DuckDB spills rather than growing: without
it a connection may take 80 % of the machine's RAM, and the kernel OOM-killed the first `prices/serving` build on
#319's code (request #35, 30 Oct 2026, 7.7 GB peak on a 15 GB server). The spill goes to
`<MARKET_RAW_DIR>/build_tmp/<build file>.tmp` (`serving.spill_dir`, the HDD), never beside the live files on the SSD
(#372: request 71 spilled 47 GB there), and DuckDB removes it when the build closes. `max_temp_directory_size` comes
from `RC_DUCKDB_MAX_TEMP` (default `200GB`), held to 90 % of the spill disk's free space when the build opens
(DuckDB's own default, which a set cap replaces; #379): past it the build fails instead of filling the disk.
`RC_DUCKDB_TEMP_DIR` moves the
spill's parent folder (unset: `<MARKET_RAW_DIR>/build_tmp`).

A build step's own in-memory query connection (`base.scratch_con`, `serving.connect_scratch`) carries the same
adaptive limit, overridden on its own by `RC_DUCKDB_SCRATCH_MEMORY_LIMIT`, and spills into a folder of its own
under `<RC_TMP_HDD_DIR>/duckdb-scratch` (else the raw root), one per connection because two DuckDB instances on one
spill folder write over each other's blocks. A bare `duckdb.connect()` is not allowed in `rcdata/` any more
(`core/tests/test_scratch_connections.py`): it has no limit — DuckDB's own default is 80 % of the machine's RAM —
and no spill folder, so such a step grows until the kernel ends the build. Serving **readers** keep their fixed cap
(`RC_DUCKDB_READ_MEMORY_LIMIT`, default `1GiB`): many run at once, so a share of free memory each would add up to
more than the machine has. That cap, and a spill cap (`RC_DUCKDB_READ_MAX_TEMP`, default `20GB`, held to 90 % of
the spill disk's free space), are applied by `serving.connect_read` itself, so a read that does not go through
`open_read` has them too — `backup._table_fingerprints`, `backup._store_schema`, the swap's own `_verify`,
`restore.restore_live`'s fingerprint check and `build/spine/stage.py` all did run uncapped before 26 Nov 2026, and
a `sec_forms` pack was OOM-killed at 5.55 GB over one of them. Both are instance-wide: a process keeps one DuckDB
instance per path, so the setting one connection makes is read by every connection to that file. Because of the
cap, a whole-row checksum that does not fit is taken in parts (`backup.CHECKSUM_PARTS`, 64 then 256, split by
`rowid % n`); the sum is the same number, so a stored fingerprint stays comparable with a new one. Each dataset's build logs one line with its seconds and
its spill peak (`base.spill_peak`, sampled every 2 s), the measure for moving the spill to the SSD or chunking a kind.
The whole store build, from the build file's opening to its swap, has its own peak in bytes: one log line per build
(`build <kind> (<mode>): ... spill peak N bytes`), `spill_peak=N` at the end of each run's check line,
`spill_peak_bytes` in the run's `job_runs2.counts` and in its measurement line, kept on a failed build too.

**Files.** Serving kinds: `market`, `spine`, `prices`, `delisted`, `ownership`, `fundamentals`, `options`, `sec_forms`, `sec_reads`. Each kind is one
file, `<MARKET_DIR>/<kind>.duckdb`. The identity spine, `spine` (serving schema version `13`), is described under
"The identity spine" below; the prices store, `prices` (serving schema version `1`), under "The prices store"
below; the delisted history, `delisted` (serving schema version `2`), under "The delisted serving layer" after
it; the ownership store, `ownership` (serving schema version `14`), under "The ownership store" below; the
fundamentals layer, `fundamentals` (serving schema version `14`), under "Fundamentals" after it; and the options
data, `options` (serving schema version `11`), under "The options data" after it; and the SEC form reader, `sec_forms` (serving schema version `1`), under "The SEC form reader"; and the SEC reader tool, `sec_reads` (serving schema version `3`), under "The SEC reader tool" last. The nine numbers live in `rcdata/serving_versions.py`, outside the builder's rules fingerprint
(`rcdata/build/dirty.py`), so a bump makes only its own kind's next build whole (#649). The market data,
`market` (serving schema version `10`): `serving_schema_version` (one row: kind, version, build time, build id, build mode),
`spx_gamma_expiry_strike` (key session date, expiry, strike; every numeric field UW serves, typed DOUBLE; provenance
`source`, `source_as_of`, `fetched_at`, `run_id`, `observed`), `spx_greek_expiry_strike` (the same key, the four
greeks per side from `greek-exposure/strike-expiry` for every expiry of the chain, same provenance; where two
option series share an expiry date — SPX and SPXW on a third Friday — UW's two rows for the strike are summed
into one, because its answer has no field to tell the series apart; its `dte` is
UW's **calendar**-day count, while `spx_gamma_expiry_strike.dte` counts NYSE sessions, so the two columns are
different measures of different endpoints and are never substituted) and `market_series` (key series id, observation date,
source; `value`, OHLC for the index files, `frequency`, `session_date`, provenance; since #1908 also SSGA's daily
shares outstanding of the 11 Select Sector SPDRs, `<TICKER>.shares_outstanding` from `navhist-us-en-<ticker>.xlsx`,
which the Sector Rotation board's Net creations reads for those funds; since #1866 also `LCA_H1B.<TICKER>`, the
certified H-1B applications (LCA) of the largest companies a fiscal quarter, on its last day, 0 included, from the
Department of Labor's workbooks by the employer numbers in `rcdata/build/dol_employers.py`: applications, not
hires), `economic_event` (the economic
calendar, hourly: key snapshot day, event time as epoch seconds, event, type and, since market 6 (#1433), `source`;
`forecast`, `prev` and `reported_period` as text; each day is the newest fetch of that New York day, so a same-day
revision is kept; the keyless `public/economic_calendar` builds it (TradingView and the Fed in one run,
`rcdata/build/econ_calendar_sources.py`) from its own Parquet and from UW's frozen folder, whose snapshot days stay
served as they were since UW's calendar was removed on 5 Dec 2026, and `rcdata.read` serves a day's TradingView and
Fed rows instead of UW's when that day has both) and
`fda_event` (the FDA calendar, hourly, market 5 / #807: key snapshot day, target date, ticker, drug and, since
market 6 (#1433), `source`; built by `public/fda_calendar` from its own Parquet and from UW's frozen folder (UW's
FDA calendar was removed on 5 Dec 2026; its stored days stay) (`rcdata/build/fda_calendar_sources.py`: PDUFA dates read by fixed patterns from the companies' 8-Ks found by EDGAR
full-text search, and FDA advisory committee meetings from the Federal Register, whose rows have an empty `ticker`
and the committee as `drug`), and `rcdata.read` serves a day's SEC and Federal Register rows instead of UW's when
that day has them; `catalyst`
(PDUFA Date, Advisory Committee Meeting, ...), `application_status` (UW's own `status`, renamed because
`rcdata.read` stamps a `status` of its own on every row), `indication`, `description`, `notes`, `outcome`,
`outcome_brief`, `source_link`, `has_options`, `marketcap`, and the target date twice — `target_text` as UW served
it and `target_date` the day it resolves to, with `target_precision` (`day`, `quarter`, `half`, `mid`, `late`)
saying what the text really said, because UW writes `2027-Q2` and `2027-LATE` as well as a day and a quarter is
never read as a day; a day is the newest fetch of that New York day like the economic calendar's). Market 3's
`news_headline` (IBKR's Dow Jones headlines, #643) left in market 4: the headlines live only in the News board's
`boards/news.duckdb` (avo's option A, 10 Nov 2026). Market 7 adds `ai_debt` (#1753): TickerInside's AI
infrastructure debt held by US registered funds, key data set, `row_kind` (`total`, `kind`, `borrower`) and `row_key`
(`all`, the kind's key, the borrower's slug); value, funds, borrowers, convertible share, typical rate, `periods_ended`,
and `source` (`snapshot` or `history`: a data set read whole from the newest file keeps its snapshot rows; the history
file fills the others), built by `tickerinside/ai_debt` (`rcdata/build/tickerinside_ai_debt.py`) and read by the Credit
Report board through `market.ai_debt`. Internal only (F34): no value from it goes into this repository. Market 8 adds `ipo_event` (#1855): Finnhub's IPO calendar
by snapshot day, key snapshot day, `ipo_date`, `name`, `calendar_symbol` and `source`; `exchange`, `ipo_status`,
`price_text` as received with `price_low` and `price_high` where it is one number or a range, `shares` and
`total_value`. Built daily by `finnhub/ipo_calendar` (`rcdata/build/finnhub_ipo_calendar.py`, one call for the last
120 and the next 120 days through the Finnhub client of #1854, at most 200 rows an answer; started by hand) and read through
`market.ipo_calendar` by the News board's IPO tab and the Welcome calendar card's IPO line. `calendar_symbol` is the source's text, empty where it gives none, not a spine ticker. A day
is its newest fetch, like the FDA calendar's; an empty or misshapen answer is refused and the served day stays.
No value from it goes into this repository (Finnhub's terms). Market 9 adds `market_news` and `company_news`
(#1857, `rcdata/build/finnhub_news.py`): Finnhub's market stories (hourly, categories general and merger, key
`category` and `news_id`, read through `market.market_news`) and the watch-list names' stories (daily, key `ticker`
and `news_id`, read through `market.company_news` by the list a click on a name opens, never by a lane or the hourly
reading). Each row is a headline, `publisher`, `published_at`, `url` and the source's `summary`; the article is
never fetched. Both tables hold the stories published in the last 7 days and every Parquet day is kept. Market 10 adds
`prediction_market` (#1819): Kalshi's open contracts on Fed decisions (`KXFEDDECISION`) and on CPI and core CPI over 12
months (`KXCPIYOY`, `KXCPICOREYOY`) by snapshot day, key snapshot day, `market_ticker` and `source`; bid, ask and last
price in dollars from 0 to 1, `volume`, `volume_24h`, `open_interest`, the strike, the label and `closes_at`. Built by
`kalshi/macro_odds` (`rcdata/build/kalshi_macro_odds.py`, keyless, three calls a run, never two runs within an hour, a
429 ends the run; started by hand) at the market kind's fetch hours and read through `market.prediction_odds` by the
Implied Probability board only. **Kalshi's permission is personal, non-commercial and for this machine:** no value of
it goes into this repository, a log, an issue, a prompt or a release, so the `market` kind is not rebuilt on GitHub
(`rc-github-rebuild` refuses it), and its need is `board_only`: `GET /needs/market.prediction_odds` answers 403 and
Settings shows the columns without rows. `session_date` comes from
`core/calendar.py` and is empty outside its 1993-2028 table (its rule C: no second calendar). The previous file
stays as `<kind>.prev.duckdb`.

The market kind also holds one dataset with no served table, `tickerinside/archive` (#1945): each night the fund
files and flows files TickerInside changed are kept under `raw/tickerinside/archive/<day>/`, the fund holdings also as
Parquet under `parquet/tickerinside/archive/fund_holdings/`. Internal only (F34); the rule is the module doc of
`rcdata/build/tickerinside_archive.py`. A second one, `finnhub/logo` (#1858, `rcdata/build/finnhub_logo.py`), keeps
each company's logo as received (`nvstly/icons`' or Logo.dev's square one where Finnhub's is a wordmark or missing) under
`raw/finnhub/logo/` and writes the v2 symbol tiles' small PNGs and their `index.json` to `.cache/v2_marks/`
(`config.V2_MARKS_DIR`), which the v2 door serves; a cleared cache is rewritten from the raw files by the next run.

**The swap rule.** A kind is built as a new file `<kind>.<build_id>.duckdb`, from Parquet only (no network), and
checked before it replaces anything: its `serving_schema_version` row, the row count of every table, the run's
`dataset_check` row (a `failed` one refuses the swap), and the live file: every live table must be in the build (except
one the kind's code retired by name, `serving.RETIRED_TABLES`: `prices`' `crsp_unadjusted` since PR 382, `market`'s
`news_headline` since market 4), and
none may empty or lose more than 1% of its rows unless the request says `"allow_shrink": true` (the CLI's
`--allow-shrink`), which relaxes only the asking dataset's own tables (`tables`) and the served tables of its kind its
rows reach, which the dataset declares itself (`feeds`, `base.shrink_scope`): never a table its rows never reach, and
never another source dataset's own table. Until #326 the second half was inferred — every table of a dataset with no
provider was relaxed for every dataset of the kind — so a run on one feeder could let a table its rows never reach
shrink (#293). A request may instead name the tables it lets shrink, `"allow_shrink_tables": [...]` (the CLI's
`--allow-shrink-table T`, repeatable): only those of that scope are relaxed, and every other guard of the kind stays on
(24 Nov 2026: `prices`' `security_symbol` lost 186 bar-less placeholders of ETPs the spine moved to Tier B, 1.47 %, while
the per-security bar check had to stay). A dataset that declares no `feeds` relaxes its own tables only;
`rcdata/tests/test_shrink_scope.py` holds the declarations to their kind: every served table is owned or fed by at
least one dataset, and no declaration names a table of another kind.
A table that serves only its newest sessions (`option_eod`) names its first kept session in the
build file's `serving_window` table, and is compared on the rows inside that window: a session leaving it is not a
loss, a session inside it that lost rows is. That window is read from the Parquet partitions the build found, so the
window itself is compared as well: a build whose windowed table holds fewer sessions than the live file's own window
does is refused (#292 N-4; before it, a build that found one session matched the live file row for row inside its own
one-session window and swapped 20 sessions away). A table whose row count the source or avo chooses rather than
accumulates is named in `serving.SHRINKS_BY_CHOICE` (`my_universe`; `economic_event` since 14 Nov 2026, because UW's
calendar is a forward window and a snapshot day's partition is replaced whole by that day's newest fetch;
`fda_event` since market 5, kept the same way; `ai_debt` since market 7; `ipo_event` since market 8; `market_news` and `company_news` since market 9;
`prediction_market` since market 10; `gleif_isin_lei` since 31 Dec 2026, because GLEIF takes ISINs out of its list): it may
shrink by any amount and still may not empty, except the tables of `serving.EMPTIES_BY_CHOICE` (`market_news`,
`company_news`: a 7-day window of one feed, which a feed stopped for 7 days empties; #2600, avo 21 Dec 2026), whose
alert on the newest story's age fires first. A build also refuses
a missing Parquet root (the raw disk not mounted). `prices` adds a guard of its own before the swap (`rcdata/build/prices/serving.py` `_refuse_shrink`): `price_bar_daily` is compared with the live file **per security id** as well as over the file, so a name it goes on serving with fewer bars refuses the build even when the table grows (#1096, avo 19 Nov 2026). The per-id check has a tolerance of `5` bars (`PER_ID_SHRINK_BARS`), which is what a source restating the last days of one name costs; a shortfall within it is named in the build note instead of refused, and the file total may not shrink at all whatever the per-id counts are. A name no source returns a bar for at all keeps its stored bars, carried over from the live file (#1088). Then the live file is copied to `<kind>.prev.duckdb` under
`serving_prev/` of the raw root (the HDD; `RC_SERVING_PREV_DIR` moves it) and
`os.replace` moves the new file over the live name, so the live name is never missing. A build does not start when the live files' disk has less free space than
`RC_BUILD_MIN_FREE` (10 GiB) or twice the live file (`serving.check_room`, 15 Nov 2026: a full root SSD froze homesrv). Any failure deletes the new
file and leaves the live file byte-identical (test T3, `rcdata/tests/test_serving.py`). The dashboard opens a serving
file read-only on every request (`rcdata.serving.open_read`) and never writes one; serving files are never
compacted, they are rebuilt. Pages only enqueue requests; the builder takes them in order.

**A build's base.** A build file starts either empty (`serving.build(kind)`, every table made from Parquet) or as a
copy of the live file (`serving.build(kind, base="live")`), for a build that replaces only what changed: the rows
already served are in the file, so a dataset can reload what is dirty instead of its whole history. The copy is a
build file like any other — the live file is never opened read-write — so the checks above, the atomic swap, the
`prev` rollback and the shrink guard all hold unchanged. `serving_schema_version.build_mode` records which base the
build really got: `"live"` falls back to `"fresh"` when there is no live file yet, or it was built by another serving
schema version, whose tables are not the ones this code builds — which is what makes a version bump a whole rebuild
without any dataset asking for one.

**What is dirty** (`rcdata/build/dirty.py`). A build on the live copy only pays off when it can say which rows to
reload, so the contract for that answer sits in one module. `full_rebuild_reason(kind)` names the cases where no
dirty set is safe and the kind must be built whole: a live file that is missing or built by another serving schema
version (`serving.live_version`), or a dataset that declares `full_rebuild_reason(ctx)` because its source restated
history (a WRDS monthly refresh, SEC republishing a set). `dirty.of(ds, ctx)` is one dataset's dirty set, a `Dirty`: a dataset
declares `dirty(ctx)`, and a dataset that declares none is `dirty.ALL`, which is why every kind is still built whole
today. A `Dirty` has two axes, because the tables have two shapes: a **cumulative** table only gains rows for new
source days, so what is dirty is a *range* of days; a **restated** table can have an old row changed by new data, so
what is dirty is a *key* whose whole history is rebuilt. A chosen list (`my_universe`) narrows to neither. A `Dirty`
carrying neither axis means everything, so a dataset that forgets to narrow gets the slow, correct answer instead of
a silently partial table; an answer of any other shape raises. The signal a `dirty` is meant to read is `changed_partitions(since)`: the Parquet files written after the live
file's `built_at` stamp. That stamp is written when the build file opens, before any dataset reads Parquet, so a
partition written while a long build runs is newer than the stamp and comes out dirty on the next build instead of
being lost. The signal is the partition's mtime, which a copy or a restore can carry over from another machine; it
becomes a manifest of (path, size, mtime) compared manifest-to-manifest before any kind relies on the dirty set for
data correctness. Which class each served table falls in — cumulative (a day only adds rows), restated (new data
rewrites served rows) or a derivation rebuilt whole — is read from the build code in `docs/dirty_table_classes.md`,
together with the two dependencies (the spine's symbol map, the prices universe) that make a table dirty with no
new source day of its own.

**The audit sample** (#446 step 5, `rcdata/build/audit.py`). A build on the live copy never looks at the rows it
carries over, so a row built wrongly — by a rule that was once wrong, or by a dirty set that missed it — would stay
served until a whole build, and the whole build is what #446 removes. Instead every incremental build re-reads a
small, risk-weighted sample of keys from Parquet and compares them with the file. A dataset declares an
`audit(ctx)` answering with `Subject`s (a served table, its key column, SQL that rebuilds that table's rows for
given keys from Parquet, and optional SQL weighting the keys); a dataset that declares none is not audited, as a
dataset that declares no `dirty` is not built incrementally. The draw is A-Res over the declared weight times how
long ago each key was last audited (`build_audit`, carried in the serving file; a key never audited counts as ten
years old), and `RC_AUDIT_KEYS` sets how many per pass (default 500, `0` off). A difference is **evidence, not a
refusal**: it opens a build issue (`kind = audit`, so the Logs board shows it) and marks the key for the next build
(`build_audit_dirty`, which `dirty.plan` hands to that dataset through `Plan.audited` and `ctx.audited`, for its
own `dirty` to add in its own key space — only the dataset knows what its keys mean), while the file still swaps in —
refusing it would stop the whole flow on one bad key, and the next pass rebuilds those keys anyway.

**What the Settings board shows of all this** (#446 step 8). The Data tab carries one **Serving builds** card,
above the per-file sections: a row per served file saying which base its last build got (`serving_schema_version`),
how many Parquet files its manifest holds and how many differ from the tree right now (`build_manifest`, compared
exactly as `dirty.changes` does), what the last audit round checked and found (`build_audit`), and how many keys
it still owes (`build_audit_dirty`). Every number is read out of the files themselves on each render
(`module_settings/newdata.py`'s `_build_of`, on the connection the page already opens per kind), so there is no
second copy of it anywhere to keep in step. A file that carries none of those tables was built before #446 landed
and reads as a whole build with no manifest, never as an error.

**Whose build code changed** (#814). Build code is a rule: a change to an extraction or a table rule restates rows
that no Parquet file marks as changed, so the build file carries a fingerprint of the code it was built by and a
change to it forces a whole build. That fingerprint used to be one per kind — every Python file in the packages
holding the kind's datasets — which made the first pass after **every** deploy rebuild `ownership/serve` from
scratch: 2,352 s and a 23.8 GB spill, measured on homesrv on 12 Nov 2026, above the 20 GB cap the build line itself
printed. The file now carries one fingerprint per dataset plus one shared (`dirty.fingerprints`, table
`build_rules`). A dataset's own fingerprint covers the files **of its own package that its code reaches**
(`dirty.code_files`, the import graph inside `rcdata/build`, stopping at the shared files), so `ownership/serve` is
restated by an edit to `ownership/common` and not by one to `ownership/regsho`; the package stays the boundary it
always was, so this only ever narrows what a change restates. The shared fingerprint covers `rcdata/serving.py` and
`rcdata/build`'s `base.py` and `dirty.py` — the code every kind's rows depend on — and a change there
is still a whole build of every kind. The registry, `rcdata/build/__init__.py`, counts by what it says of a kind (its
datasets in build order, its retired tables), not by its bytes (#3111): a change to those makes that kind whole, and
no other kind notices. A dataset whose own code changed is everything of itself: its tables are
restated on the live copy and the rest of the kind keeps its dirty set, which the pass's note names
("restated for new build code: ...").

**Which kinds build on the live copy** (#446). `fundamentals` (#554) reloads its dirty companies. `prices`
(`rcdata/build/prices/incremental.py`) rebuilds every served row on or after one day — the first day of each changed
WRDS year partition or Alpaca bar session, and at the latest the day after the live file's newest session — and,
per security, a whole history (a name that joined or left the universe, a changed issuer CIK, PERMNO link or
Compustat alias, or a class that became or stopped being common stock) or the rows from a changed cover's `as_of` or Alpaca action's ex-date, closed over the issuer. The
identity a build used is recorded in the file's own `build_identity` table, bookkeeping like `build_manifest`, so the
next build sees what moved. It reads the WRDS history whole only through
views, for the identity (`_universe`, `_permno_link`, `_gvkey_alias`, `_common_class`), and stages from the January of the year before
that day; a whole build staged forty years of `comp.secd` into TEMP tables (homesrv, 9 Nov 2026: 6 h 12 min, 92 GB
of spill). `wrds_price_diff` is kept from the last whole build, which the monthly WRDS refresh (a new
`comp.sec_split` snapshot) forces; so do a change of `wrds/sec_idhist`, of the build code, and `RC_BUILD_WHOLE=1`.
`ownership` (`rcdata/build/ownership/common.py` `build_keyed`) keys every source table by the partition its rows
come from (`date=`, `half=`, `day=`, carried in each row as `settlement_date`, `list_date`, `snapshot_date`, `half`
or `index_day`): a build on the live copy deletes the rows of each changed, new or gone partition and loads only
those, then names every row's ticker again from the live spine and rewrites the rows whose name moved, so a spine
change reaches rows no partition touched. FINRA, FTD, IBKR, Reg SHO and a Form 4's symbol are named by the row's day
through Compustat's `tic` periods (`rcdata/build/ticker_history.py`): an old symbol inside its period is the current
ticker (`ticker_source` `spine:renamed`), a reused ticker's earlier row goes to that day's holder (`spine:reused`)
or, none known and more than 7 days before the holder's first day, to no one. A new source of the store (N-PORT) declares the same `dirty` and
`build_keyed`. The 13F totals (`ownership/serve`) are still derived whole on a `sec/13f` or `ownership/serve` run
and kept as they are otherwise (whole build of 6 Nov 2026: 91 min).
`market` (`rcdata/build/partitions.py`) reloads each changed Parquet partition: a UW session (`date=`) of
`spx_gamma_expiry_strike` or `spx_greek_expiry_strike`, a source and year of `market_series`; a gone partition only
deletes its rows. `options` is still built whole; `spine` stays whole by design (seconds).

**A whole build the hourly pass does not start** (#446 step 8). A dataset may declare `whole_build_by_hand = True`;
`prices/serving` does. When the plan for such a kind says the build would be whole and **every** member of the pass
is the schedule's own request (`RunContext.scheduled`, `requested_by` `schedule`; one Fetch press among them is a
person asking for it, and a build called any other way is not held at all), `base.build_kind_many` raises
`base.WholeBuildByHand` before the build file is opened, and the request ends `skipped` with the reason on its check
row. Nothing is copied, staged or swapped, so the live file is untouched and the dataset stays due for the next
pass. The reason it holds: when the rule was written, a whole `prices` build took 86 min for the 2010+ volume and
6 h 12 min with the WRDS history (7.5 to 15 min since 15 Dec 2026, read off the server's job log on 29 Dec), against a
builder window of under an hour, while a build on the live copy fits it — so `prices/serving` is
in the scheduled flow (it no longer `starts_by_hand`) and only its whole build waits for a person.
A kind's **own daily build** (`run --build-only --kind prices`, the `life-rc-build-prices` timer) is not the hourly
pass, even though it runs the schedule's requests: `_run_queue` passes `own_timer`, its contexts are not `scheduled`,
and it builds whole when the plan says so (#1413 P-A). It has its own slot and a three-hour limit, and a whole prices
build takes about half an hour since the chunked build; on 5 Dec 2026 the 12:25 timer run was refused in 4 s and the
live file stayed at 3 Dec.

**What each kind's last build did** (#446 step 8). Nothing outside the build could see whether a build had rebuilt
its rows or carried them over: a build's rows and its time were recorded and no more. `rcdata/build/state.py`
answers it from the live files — `serving_schema_version.build_mode` (`live` or `fresh`, with `built_at` and
`build_id`), the row count of `build_manifest`, and the last round of `build_audit` with the keys
`build_audit_dirty` holds for the next build — and `GET /api/build/state` serves one row per kind. It reports the
**last** build, not the next one: asking `dirty.plan` would answer the second question but calls `dirty.scan`,
which stats every Parquet file of the kind, so one request would cost minutes of disk, on every call. Whoever
draws it says so in words, since a kind whose build code changed since its last build is built whole next time
and the file cannot know it yet. Every read is `serving.open_read` (read-only) and the route starts nothing; a
kind that cannot be read is that row's `error` rather than a failed answer, and a table the file does not carry
leaves its cell empty instead of reading as zero.

CFTC COT rows are futures-only: the TFF dataset's `Combined` rows (futures and options) are filtered out; taking
them instead is a later choice.

**Raw and Parquet.** A raw file that exists is never fetched again: it is the resume marker. Raw files and Parquet
partitions are written to `<name>.tmp` and renamed, so a file under its real name is whole (zstd Parquet, row groups
of 100k rows). The SPX slice is one raw file per session: `raw/uw/spot_expiry_strike/<date>/SPX.json.gz`, Parquet
`parquet/uw/spot_expiry_strike/date=<date>/`. An ordinary session is one call (UW's page is at most 500 rows); a
session that fills the page (OPEX and most Thursdays and Fridays: 575 rows on 21 Mar 2025, 683 on 15 Oct 2026) is
paged with `page=1, 2, ...` (0-based, the same `limit`, `date` and `expirations[]`) until a page is shorter than
500, an empty one after a page of exactly 500. Every page is a call against the day cap. The day is written only
when every page arrived, each a `data` list with a row on the session: a failed page, a later page without a
`data` list or stamped wholly on another day fails the day (the client's retry ladder, nothing more), and 20 full
pages (`MAX_PAGES`) fail it with a `truncated` build issue, so no partial day is kept. A key (expiry, strike) on two
pages fails the day too, with a `duplicate_key` issue: pages are offsets into an ordered set, so a repeat means the
answer moved while paging and a row may also have been skipped; the next run asks again. A repeat inside one page
goes, as on a one-page day, to `to_parquet`'s per-key `duplicate_key` issue (the first row kept). A day that keeps
failing is asked again by every run (the hourly one and each backfill pass), at up to 20 calls a run at the
ceiling, until it is fixed. A one-page day's raw file holds UW's body as sent; a paged day's holds
`{"data": <the rows of every page, in order>}`, with each page's row count in `request.pages`. The market series
keep one raw file per fetch with a `.meta.json`
sidecar (as-of date, fetch time, run id, URL without its query) and Parquet per source and year, merged by key with
the newest fetch winning a key.

**The ops state: Redis or `ops.sqlite`** (master plan Order 3). `rcdata/ops.py` is the one surface; which store it
uses is the environment, read on every call. With `RC_REDIS_URL` set (`redis://127.0.0.1:6379/0` on the server)
every function reads and writes Redis (`rcdata/ops_redis.py`): the same tables below, the same rows and ids, the
same answers. The Redis is the `redis` service of the root `docker-compose.yml`: a container with AOF on
(`appendonly yes`, `appendfsync everysec`, `noeviction`), bound to `127.0.0.1` only, its data in
`RC_REDIS_DATA_DIR`, so a restart keeps the day's call counts, the queue and the open issues. After a power cut
`scripts/redis-start.sh` cuts up to 2 MB of damage off the AOF's end and keeps those bytes as `aof-cut-<time>` beside
it; with more damage Redis does not start until a person looks (#2843). Keys sit under
`RC_REDIS_NAMESPACE` (the server sets it, `rc:ops:live`, so a moved or remounted market root keeps its state); unset,
under `rc:ops:<12 hex of sha1 of the resolved RC_MARKET_DIR>`, one namespace per market root, which is how the tests
and the e2e dashboards keep apart. A namespace never written is refused on its first write (`ops.OpsNotCopied`) while
the root's `ops.sqlite` still holds rows: Redis switched on before the copy, or a lost namespace, cannot start the day
from zero calls and empty watch lists; each row is a hash `<ns>:<table>:row:<primary key>` (NULL is a missing field, the column types are the
SQLite DDL's), each table a sorted set of its keys, with the lookups the reads need (the active queue, each
dataset's checks, the open issues per dataset and kind). What SQLite did in one `BEGIN IMMEDIATE` transaction is a
`WATCH` of the tables touched, the reads, and one `MULTI`/`EXEC` that runs again when someone else wrote meanwhile
(at most 25 times, with a jittered backoff; then the store reads as busy).
A caller that waits on a busy store catches `ops.BUSY_ERRORS` (a locked file, a Redis that does not answer).
`python -m revenuechaser.rcdata.ops_copy` copies `ops.sqlite` into an empty namespace once: read-only on the file,
`--dry-run` counts per table and per open issue kind, a namespace with keys is refused unless `--force`, every row is
copied (the price issues stay), and every table is compared with the file afterwards (exit 1 on a difference).
With `RC_REDIS_URL` unset the app runs on `ops.sqlite` as below; that is the rollback, since the file is never
written while Redis is on.

**`ops.sqlite`** (SQLite WAL, `busy_timeout` 5000 ms on every open; `rcdata/ops.py` owns every statement;
ops schema version `3` (Redis keeps the same stamp in `<ns>:ops_schema`); `ensure` upgrades an older file in place, in one transaction, and refuses a file stamped
newer. Rolling back to an older checkout is `DELETE FROM ops_schema WHERE version = <n>` with every ops process
stopped: the older code runs on the newer tables, and the next upgrade leaves alone what is already there (a
history table that has `id`, a `job_runs2` that has `job` and `counts`). Version 3 (#136) added those two columns
by `ALTER`, so nothing is rewritten and the builder's rows keep their values):

| Table | Holds |
|---|---|
| `ops_schema` | The applied ops schema version |
| `build_requests` | The FIFO request queue (queued, running, done, failed, skipped) |
| `dataset_check` | One row per dataset run: changed, unchanged, failed or skipped; rows, added, removed, coverage, calls |
| `build_issues` | A row the builder could not use, with its key, until resolved. After each build also a `names_dropped` row under `session_names/<kind>` for every table and source whose session holds under 90 % of the names of the ten sessions before (`rcdata/session_names.py`, #3168: the tables with their own line or none stand there with the reason) |
| `job_runs2` | One row per run: a builder run (its `dataset`), a scheduled task (`job` = the registry name, `trigger` = `schedule`) or a dashboard job (`job` = its module, `trigger` = `dashboard`), with what the run did in `counts` (#136), the seconds per step in `counts["steps"]`, the rows with a value per shown column of the board a job wrote in `counts["fill"]` (#2910) and the chain id in `params["chain"]`. `ops.runs_between` and `ops.last_builder_run` read the builder's rows only (`dataset IS NOT NULL`); `ops.job_runs` reads the task and dashboard rows |
| `read_log` | Reads per day, process and table (counted in memory, written once a minute) |
| `uw_remaining` | UW's `x-uw-*` rate headers, sampled once a run: `x-uw-daily-req-count` as `daily_req_count`, `daily_remaining_computed` = our cap (`rcdata/caps.py`) minus it, the per-minute window, and `x-uw-token-req-limit` as sent (it is not the daily cap) |
| `provider_calls_daily` | Calls, failures and 429s per provider and New York day, written by the builder (every HTTP request it sends, retries included) **and**, since #166, by the dashboard's own provider clients through `core/providers/spend.py`. One row per provider and day, with no column for which of the two spent it: the quota is the account's. Its unit is the provider's unit in both halves — a request for `uw` and `sec`, a Yahoo read for `yfinance`. One call reaches the row once: the caller that keeps its own book owns it (`UWClient`'s observers, `yfinance.spend_owned_by_caller`; #1277; and `spend.owned_by_caller` around the EVREN asker and the IBKR option jobs). `core/tests/test_provider_calls_counted.py` fails a dashboard file that calls out and reaches no ledger writer. `failures` is the **provider** being the trouble — a transport error, a 429 or a 5xx with the retries spent, or a 403 refusal — in both halves alike; any other 4xx is an answer (the host holds no such object), so it raises without spending a failure (`rcdata/build/base.counts_as_failure`, #1304). `RC_APP_SPEND=0` stops the app half |
| `provider_spend_daily` | What the **paid** writers cost, per provider, model and New York day (#166 item 3): `calls`, `tokens_in`, `tokens_out` and `usd_micros` (millionths of a USD, an integer so a day is a sum of exact numbers). Written by `core/llm_spend.py` after a paid answer, and read by its day cap, which refuses a paid call once the New York day's USD is spent. The money is the published per-token price of `core/llm_prices.py` times those tokens, never the provider's invoice; tokens are recorded either way, so a day can be re-costed. `RC_LLM_SPEND=0` stops the writes and the gate. A counter, so it is not in the ops backup — see `docs/llm_spend.md` |
| `watchlist_option`, `watchlist_stock`, `watchlist_option_changes`, `watchlist_stock_changes` | The two watch lists (D2): ticker, added at, added by (the board), note; and their history, one row per add or remove with an `id` that keeps its order (version 2 added `id` and `note` to the history). No longer read or written since plan v5 step 7g (18 Nov 2026): the two lists are rows of `boards/watchlists.duckdb`; the tables stay until avo retires them |
| `dataset_schedule` | Cadence and pause state per dataset (Pause / Resume on Settings, PR 2) |
| `dataset_slot` | The Amsterdam time a daily or weekly dataset starts at, and a weekly one's weekday (avo, 24 Nov 2026) |
| `kind_fetch_hours` | The Amsterdam hours the storage fetch (`:45`) takes one serving file's sources at, as `7,22` (avo, 24 Nov 2026: a fetch time per DuckDB). No row is every hour, and the row is the only home of a kind's hours; set from Grafana (`POST /api/build/fetch-hours/<kind>`). A slot no pass started at, because the pass before it ran on or the server was off, is taken once by the next pass (#3182) |
| `kind_automation` | The old file-level mode (Settings, 6 Nov 2026): kept, read only by Settings; a one-time deploy step moved it onto each dataset (10 Nov 2026) and nothing writes it since |
| `switch` | The board's two switches (#527): `fetch` stops every fetch, build and RC timer task but the backups and the IBKR login check; `backup` stops the three backups. No row, or `off_at` NULL, is on |
| `dataset_automation` | One source's own automation (#527): `off`, `raw`, `parquet` or `full`; no row is `off`. The only mode the hourly pass reads (avo, 10 Nov 2026) |
| `board_setting_change` | A board's saved settings, append-only (live-funnel plan PR 3): `id`, `change_id` (one per Save or Reset, the set's first row's id), `board`, `key`, `value` (NULL = back to the default), `at`, `by`, `value_text` (#1318, 12 Dec 2026: a text setting, a provider or a model name; `value` is then NULL; added to an older SQLite file by `ensure` with `ALTER TABLE ADD COLUMN` and no schema bump, so a rollback still opens the file and reads a text row as the default). A key's newest row is its override (`core/settings_store.py`, `stored()`); `module_fundamentals` and `llm_writers` read it. Written by `board_settings.save` / `reset` through the dashboard's `/api/settings/board/module_fundamentals` and `/api/settings/llm-writers/save`/`reset` routes (a move to a paid writer needs the Tailscale login and `confirm_paid`); nothing is updated or deleted. Also the v2 screens' saved views (`core/view_store.py`, board `v2_views:<screen>`) and avo's alerts (`core/alert_store.py`: `v2_alerts` the price alerts, `v2_alerts_fired` one row per message; `app/board_alerts.py`: `v2_alerts_board` the board alerts, `v2_alerts_true` the names each held for after the board's last Fetch and what that Fetch was, and per condition on insider and Congress filings (#3256) the tickers of the last 14 days, checked after `RC-Build-Ownership`) |
| `request_log` | The per-request log (#715): one row a read (`kind` `read`), a need ask (`need`) and a provider call (`call`), with the time, the process, what was asked (a table, a need, or the provider and for an HTTP call the method and `host/path`, never the query, a header or a body), the dataset of a build, the answer (an HTTP status, an error's name, `sent`, `failed`) and the milliseconds of an HTTP call. Collected in memory and written with the read log's flush (once a minute and at exit); every write keeps only the newest 100,000 rows (`ops.REQUEST_LOG_KEEP`, about seven days). Not in any backup. `RC_REQUEST_LOG=0` turns it off. Read by `GET /api/settings/requests` |

**How long a run's rows are kept** (avo, 20 Nov 2026: "Bir yil yeterli ama her seyi tuttugundan emin ol, hangi
service yapacak bunu?"; review of 20 Nov 2026, finding R5): `job_runs2`, `build_requests` and `dataset_check` keep
**365 days** (`ops.RUN_ROWS_DAYS`), the same year homesrv keeps its own `ops.db job_runs` rows in
(home-server `docs/job-records.md`), which are the outer record of the same runs. The deleter is **the hourly
builder pass** (`ops.prune_runs`, called beside `ops.prune_issues` at the end of the due step), because it is the
writer of this store: no second writer and no new timer. It is best effort, so a busy store only means the next
hour prunes. Never deleted, whatever its age: a run that has not finished (`finished_at` NULL) and a request still
queued or running — the sweep closes those, not the clock — and, per dataset, the three check rows a board reads as
that dataset's state (the newest, the newest that is not `skipped`, the newest that built), so a dataset that last
built two years ago still reads true. `ops.oldest_run_rows` says how far the kept history reaches, and `RC_PRUNE_RUNS=0` stops the prune deleting anything without a revert (as `RC_REQUEST_LOG=0` stops the request log).

**Day caps** (`rcdata/caps.py`, master plan Order 5, rule 3: only the quotas a provider publishes per day, each with
its source): alphavantage 25 (its free tier, shared by the earnings calendar and the spine's
`alphavantage/listing_status`, #346); UW has none (owner-removed avo 2026-11-10). **Request windows**
(`caps.WINDOWS`, enforced by `base.Pacer`, one pacer per provider and run through `base.run_pacer`): sec 10 a second,
alpaca 200 a minute (Basic plan, historical), openfigi 250 a minute (keyed `/v3/mapping`),
finra 1,200 a minute (synchronous, per IP), lda 14 a minute (no key; the published limit is 15), finnhub 60 a minute (free plan; one pace file under
`RC_MARKET_DIR` shares it between processes, #1854); yfinance none (Yahoo publishes none and the owner removed ours,
avo 2026-11-23). A provider with no published limit (FRED, WRDS, SSGA, iShares, Nasdaq,
Invesco, ARK, Nasdaq Trader, the NYSE threshold file, IBKR's short-stock file and its gateway's 1-day bars) has no
number here; a pacer it keeps is politeness, not a provider limit. Neither table is the provider's own meter: UW's
`x-uw-*` headers are (`uw_remaining`).
a dataset whose providers have all reached their cap for the New York day gets a `skipped` check row and sends
nothing; inside a run every call checks its provider's cap first (one capped provider, FRED among the market series,
is a source failure and the others go on), and the counter is written every 25 calls, at the end, and on SIGTERM (systemd's stop, turned into a clean exit) or Ctrl-C; a keyless call is counted when it is sent, a UW call when its answer arrives (the UW client's observer), so a UW request cut off by a stop is not counted. Only the
builder's calls and the SPX history pull's (`module_spx_gamma/history_pull.py`, whose `max_calls` is held to what is
left of UW's day) are counted: the dashboard's other UW calls are not yet.

The keyless sources send one User-Agent with the contact from `RC_HTTP_CONTACT` (BLS refuses a client without
one; a 403 names the variable in the source's failure note).

**Running it.** `python -m revenuechaser.rcdata.build run [--once] [--dataset X [--as-of D]]`,
`python -m revenuechaser.rcdata.build backfill <dataset> --from <date>` and
`python -m revenuechaser.rcdata.build attended` (the attended datasets' runner, below).

The store takes one writer at a time, so a start whose turn it is not **waits** for it: the gate (a job lock held
on a file it writes, another builder) and the builder lock are one loop. `--wait SECONDS` is how long; a person's
commands (`backfill`, `attended`, and `run --dataset X`) wait 1800 s by default and the hourly pass (`run` with no
dataset) waits none, because its timer brings the next pass anyway. It exits 3 only when the wait runs out, and
names the holder it is waiting for, again whenever that changes.

**One heavy dataset per pass (#812).** A dataset whose own run needs gigabytes of the machine's memory carries
`heavy = True` (`rcdata/build/base.py`, `heavy()`): today `sec/companyfacts`, `fundamentals/tables` and
`ownership/serve`. A batch claims at most one of them, and once a builder process has run one, every other heavy
request stays queued for the next pass, which starts with that process's memory given back; the pass prints one
line saying so. Measured on homesrv on 12 Nov 2026: a `sec/companyfacts` run reached 6.4-6.8 GB resident, and the
kernel OOM-killed the builder twice while it ran beside `fundamentals/tables` of its own kind — both kills with
`constraint=CONSTRAINT_NONE`, the whole machine, so the unit's `MemoryMax` was no protection. A dataset named on
the command line (`run --dataset X`, `backfill`) is a person's own run and keeps its turn whatever its weight.

`attended` refuses a runner with no terminal (`sys.stdin.isatty()`), because an attended dataset is one that must
not start on its own, and it says so and exits 0 when no attended request is queued — or when no dataset declares
`attended` at all — rather than waiting for a turn it has no use for. Since #1361 the set is `delisted/serving`
(#1219) and, for the same reason, `thetadata/report_option_days` (#2963). A person's `backfill <dataset>` and `run --dataset X` run **their own** request for an attended
dataset (`ops.next_request(by="cli")`), never one a page left for `attended`: that would run somebody else's
params. For every other dataset an older queued request still goes first, as it always has.

**Which lock holds which off.** `core/job_lock.WRITES` says which store each writer family writes: `STORE` for the
old store's DuckDB files under `RC_STORE_DIR` (`raw`, `edgar`, `history`, the legacy `prices`) and `MARKET` for the
serving files and `ops.sqlite` under `RC_MARKET_DIR`, the builder's. The gate asks `blocking_holders(name)` —
`holders()` filtered to the families that can meet `name` on a file — so an old-store job (the Relatedness pilot, an
EDGAR sync, a nightly step) no longer makes the market builder wait, while a second builder still does. The grain is
the store and not the single file on purpose: a store is a superset of every family's real file set, so the map can
only refuse too much, never too little. A family with no entry writes `UNKNOWN` and holds everything off, which is
what keeps a new writer from slipping past the gate; `core/tests/test_job_lock_names_pl6a.py` fails when a
documented lock name has no entry.

**The builder as a service (PR 2).** Scheduled jobs run hourly unless avo says otherwise. The registry row
RC-Build (`core/automations.py`) runs `rcdata.build run --once` every hour at :05, with a 120 min limit, as the
systemd unit pair `life-rc-builder.service` / `.timer`. Its build pass leaves the kinds with their own timers (the night chain's
spine, fundamentals, ownership, sec_forms, and options after the ThetaData chain: `due.CHAINED_KINDS`) to them, so a chained kind
never builds ahead of the one before it (#2267); a person's queued request of those kinds still runs. RC-Backup-Weekly runs `rcdata backup` every Sunday at
03:30, with a 60 min limit, as `life-rc-backup-weekly`: every step, into `RAW_STORE_BACKUP_DIR/weekly-v2/<step>/`,
the newest 4 copies of every file kept (avo, 8 Nov 2026; the section **Backups, restore and compaction** has the
steps). It replaced the nightly RC-Build-Backup (04:30, `--subdir market`) and the weekly RC-Build-Backup-Heavy
(`--subdir market-heavy`) on 9 Nov 2026. Run `rcdata backup --only <kind>` by hand before a deploy that touches a
DuckDB file: that copy is tagged manual and kept apart from the weekly ones. The unit pair is installed from the
home-server repository, not from the Settings page: installing it from both would give one unit name a user timer
and a system unit, each firing at 03:30 into the same folder. The old `market/` and `market-heavy/` folders are
not pruned by the weekly run (it only looks inside `weekly-v2/`); removing them is a deliberate step on avo's word.
Each pass first queues what is due (below), then takes the queued
requests in order: those, Fetch and Backfill from Settings, and the CLI's. It skips a paused dataset (`dataset_schedule.paused_at`, a `skipped: paused` check row,
no call). At start it fails a request a dead builder left running, with `lost: pid <n> gone` and a `failed` check
row — or, when the kernel's own log says it killed that pid for memory, with `lost: pid <n> killed by the kernel:
out of memory` (`core/oom.py`, #815: the journal is read by pid, bounded and never fatal, and `RC_OOM_JOURNAL=0`
turns the read off, which is what the test suite runs with). A request whose builder is still alive (a live `.rc-proc` marker of its pid in the market dir) is left
alone. A **dashboard job's** row (no dataset, trigger `dashboard`) is the one the sweep words differently
(#1239): its pid is the dashboard's, so it is closed `interrupted` with **no end time** rather than `failed` with
`builder died` — the end time the sweep could write is only its own clock, which turned four interrupted
`news_headlines` runs into 45-minute ones. A kernel OOM kill stays a failure, whoever ran it. Neither row writes an old `job_runs` row: the builder records its own `job_runs2` rows. The page and the routes only enqueue and read (`docs/data_retrieval.md`, "The
market-store builder's routes").

**Why a pass exited 1, and where that is written (#1119).** The hourly unit runs
`jobrun rc-builder -- python -m revenuechaser.core.automations run RC-Build`, and `run_task` sends the builder's
whole stream to `<OUTPUT_DIR>/logs/RC-Build.log`. `jobrun` keeps only what its child printed, the **last line** of
it as the job's `message`, so a failed pass ends with one summary line on stdout: `pass failed: <reason>;
<reason>`, which carries every failed dataset with its step and exception, the due step's own failures (the one
reason that fails a pass with every dataset run ok), a store that stayed busy, and `not started: <holder>` for an
exit 3. `run_task` echoes a non-zero child as `<entry> exit <rc>: <its last line> (log: <path>)` on its own
stdout, so the jobrun log, the journal and ops.db all name the reason and the log that holds the rest. A failed
check row, the `job_runs2` error and the request's note name the step that raised first — `fetch`, `parquet`,
`backfill`, `build`, `check`, `swap` or `after_swap` (`RunContext.step`) — so an HTTP 504 a fetch got is told from
the same exception class out of a check read.

**Where a run's time went, and whose chain it is.** The same step names also time the run: `RunContext.step` stamps
its clock as it changes, and the seconds per step go into the run's `job_runs2.counts` as `{"steps": {"fetch": 4.0,
"build": 8.0, ...}}` (review of 20 Nov 2026, step 1; the builder path left that column empty, so no schema bump).
`start` is the time before the first named step. Every run row's `params` also carry a `chain`: the id of the run
that started this process (`RC_CHAIN_ID`, which `core/automations.run_task` sets to its own run id for the command
it starts), else the run's own id — so a task row and the dataset runs it caused read as one chain, and a run
nobody started is the root of its own.

**Known limits.** The idle gate is checked when the builder starts, not again before each request: a job that takes
a lock after that runs beside it (both write different files, so nothing breaks). Since the gate only asks about the
files the builder writes, that is now the same answer it would give later — only a second builder, or an undeclared
writer, can change it. DuckDB keeps a database instance per path inside a process, so a reader that holds
a connection open across overlapping requests can keep reading the build it opened while a newer one is swapped
in; `open_read` opens and closes per call so each request sees the file live at its start.

**What is due.** `run` without `--dataset` first queues every due dataset (`rcdata/build/due.py`, requested by
`schedule`), then drains the queue. The request goes in through `ops.enqueue_once`, whose check and insert are one
`BEGIN IMMEDIATE`, so a dataset with a request already queued or running gets no second one and two overlapping
passes queue it once. A dataset whose own automation (`ops.dataset_automation`, set per source on the Settings
Fetch/Health tab) is `off` — the default, no row — is not queued (the file-level `kind_automation` is no longer read,
avo 10 Nov 2026; a one-time step copied each kind's mode onto its datasets at that deploy); `raw` and `parquet` queue the same partial run a Fetch's ▾
asks for, and that run's own `skipped` check then counts as the run for the cadence; `full` queues the whole run. A
person's Fetch is not touched by the setting. A paused dataset is not queued, and `dataset_schedule.next_due`, while later than today in New
York, holds a dataset until that day. `due.EARLIEST_NY_HOUR` holds one until its hour in New York: `wrds/prices` not
before 05:00 there, because the Compustat snapshot holds the session's bar only from the early morning
(WRDS stamps the product 3:40 a.m.; a 01:23 NY snapshot measured here was byte for byte the one before it)
and the dataset runs once a New York day, so an earlier pass would spend the day's run on a snapshot one
session short. Otherwise a dataset never built, or whose last check failed or was skipped,
is due. With cadence `daily` (the default, and what an unknown cadence reads as) it is due once its own
`default_as_of()` reaches the last check's `next_check_due`: the SPX slice after the next session is complete, the
market series (as-of today) on the first pass of each trading day. `weekly` and `monthly` are due 7 and 30 days after
the last check. `wrds/prices` is due again the next day, trading day or not, while the newest session's bar is not in
(Compustat publishes it the morning after). A check with no `next_check_due` (past the calendar's table) is due once the as-of is newer. The
build pass (`--build-only`) takes a dataset for a staged Parquet, also one its own drain staged from a fetch that still waited (#3197), and one that names rules from outside its files
(`rules_state()`: the predecessor pairs of `sec/companyfacts` and `sec/forms`) also when its rules are no longer the
ones its live file was built by (`due.rules_moved`, #3093). A
loop run (`run` without `--once`) does this once, at start. A due-step error (a due check that raised, `ops.sqlite`
locked or Redis not answering while queueing) is printed, the queue is still drained, and the pass exits 1. A second `--once` started while
one runs exits 3 on the `rcdata_build` lock before its due step; `--fetch-only` holds no such lock, so two of
those pass each other and only a second fetch of the *same* dataset waits (`rcdata_fetch_<dataset>`, #1541). A failed or skipped check is retried every hourly
pass with no backoff: for the SPX slice at worst about 24 runs a day, each one UW call plus its retries. A pause
holds a dataset twice: `due.py` does not queue it, and `base.run_request` skips a request of it that was queued
anyway (PR #222).

**Backup.** `python -m revenuechaser.rcdata backup` is the weekly job (RC-Backup-Weekly, Sunday 03:30). It writes
under `<RAW_STORE_BACKUP_DIR>/weekly-v2/<step>/` and refuses an empty `RAW_STORE_BACKUP_DIR` (exit 2, nothing
written). Its `duckdb` step copies each serving file from one open handle, verifies it by row count and
`sum(hash(row))` per table before the rename, and writes the sha256 of every copy to the step's `.manifest.json`,
the newest 4 kept per kind. Its `ops` step keeps only the needed tables (the watch lists and their changes,
`dataset_schedule`, `dataset_slot`, `kind_fetch_hours`, `switch`, `kind_automation`, `dataset_automation`, `job_runs2`, `board_setting_change`; the queue, the read log and the
counters are emptied in the copy) as `ops_<stamp>.sqlite`: on `ops.sqlite` through SQLite's online backup API, built
on local storage and copied once finished; on Redis a snapshot of every table read by one Lua script, filtered,
written into a new ops file in one transaction and compared with it row for row. It restores with
`ops_copy --sqlite <copy>` into an empty namespace (over a damaged one, delete its keys first,
`redis-cli --scan --pattern '<ns>:*' | xargs -r redis-cli del`, since `--force` keeps rows newer than the copy and
its check then fails). The raw files and the Parquet get no copy (avo, 8 Nov 2026: they are fetched again); the
exception is the `uw-raw` step, which keeps the Unusual Whales raw files and the SPX Gamma tree, since no provider
serves them again. `RC_MARKET_RAW_COPY_DIR` is no longer read. The other steps and the retention rule are in
**Backups, restore and compaction**.

### The identity spine (`spine.duckdb`, PR 5)

The second serving kind: who each SEC-file security is, its tier, CIK-CUSIP link, FIGI, GICS and index membership.
Built by the same builder, swapped the same way, read only through `rcdata.read`. Nothing here writes `raw.duckdb`;
the old identity tables there are untouched (D5: they are empty since 27 Oct).

| Dataset | Cadence | Source | Stages |
|---|---|---|---|
| `sec/company_tickers_exchange` | weekly | `www.sec.gov/files/company_tickers_exchange.json`, `If-Modified-Since` from the last copy (a 304 writes nothing). A list shorter than the one in use by more than the swap guard's 1 % is stored but not used until a list fetched 6 or more days later is as short (#3517); until then the older list stays in use and the run note says how old it is | `stg_sec` (the list in use), `stg_sec_all` (every list that was used) |
| `sec/company_tickers_mf` | weekly | `www.sec.gov/files/company_tickers_mf.json`, the same shape and the same `If-Modified-Since` fetch: the fund file, one row per series and share class | `stg_sec_mf` (the newest snapshot only: nothing reads the older ones, which stay in the Parquet tree) |
| `wrds/sec_idhist` | weekly (full snapshot every 30 days) | `comp.company`, `comp.security`, `comp.sec_idhist`; between snapshots only the new listed CIKs | `stg_wrds_company`, `stg_wrds_security`, `stg_wrds_idhist` |
| `wrds/co_hgic` | weekly | `comp.co_hgic`; Compustat Global `comp.g_company`, `comp.g_security` (ISIN lines) and the GICS code names `comp.r_giccd` | `stg_wrds_hgic`, `stg_wrds_g_company`, `stg_wrds_g_security`, `stg_wrds_giccd` |
| `wrds/idxcst_his` | weekly | `comp.idxcst_his` for the S&P 500, 400 and 600 index keys | `stg_wrds_idx` |
| `openfigi/map` | weekly | OpenFIGI `/v3/mapping`, the CUSIPs not mapped yet (a CINS, a letter first, asked as `ID_CINS`), 250 requests a minute per key, one box-wide bucket shared with the dashboard's mapping (125 a minute each when it cannot be used). A second lane asks a `TICKER` job for every Tier A row of the live `security` table with no FIGI **or whose FIGI this lane itself gave** (`wanted_tickers`), with or without a CUSIP: either there is no CUSIP to ask with, or OpenFIGI did not answer for the one there is, and in both cases the type rules have no OpenFIGI security type to read. Measured on the live spine (homesrv, 2 Nov 2026 file read 4 Nov): 321 Tier A rows carry `security_type = 'unknown'` and none of them has a FIGI — 192 with no CUSIP and no gvkey, 129 with both. A `TICKER` answer expires after `ABSENT_RETRY_DAYS` whether it is 'present' or 'absent', unlike a CUSIP's: a ticker is not a stable key, a symbol can move to another issuer, and `figi_ticker_differs` cannot catch that because the asked and answered tickers are equal. So the lane re-asks its own 4 requests once every 90 days. Both lanes share the one 400-request budget, the CUSIPs first | `stg_figi`, `stg_figi_ticker` (the ticker lane, keyed by the ticker asked) |
| `funds/index_holdings` | daily | SSGA SPY/MDY/SPSM, iShares IVV/IJH/IJR (`latest-holdings.csv`) (Vanguard VOO/IVOO/VIOO removed 22 Nov 2026: 401 since 30 Oct), Nasdaq's nasdaq100 list and Invesco QQQ (both vote `ndx`); SSGA DIA (the one `dow` file, no vote; `etf_class` reads it too); one iShares file each, no vote, for 14 Russell indexes (IWB, IWM, IWV, IWC, IWR, IWL, IWF, IWD, IWO, IWN, IWP, IWS, IWY, IWX) and `nasdaq100_top30` (QTOP), 22 Nov 2026; group A of the index inventory (avo, 22 Nov 2026 23:17): the S&P 500, MidCap 400 and SmallCap 600 growth and value indexes voted by SSGA (SPYG, SPYV, MDYG, MDYV, SLYG, SLYV) and iShares (IVW, IVE, IJK, IJJ, IJT, IJS) together, and one file each, no vote, for `sp100` (OEF), `sp500_ex_sp100` (XOEF), `sp900_growth`/`sp900_value` (IUSG, IUSV), `sp1500` (SPTM), `sp_total_market` (ITOT), `sp_hy_dividend_aristocrats` (SDY), `sp500_high_dividend` (SPYD), `dj_us` (IYY), `dj_us_select_dividend` (DVY), `dj_us_select_reit` (RWR); group B, **no request of its own**: the 11 S&P 500 sector indexes (`sp500_<sector>`, the Select Sector SPDRs), 10 S&P Select Industry indexes (`sp_<industry>`, XBI XOP XME KRE XHB XRT KIE KBE KCE XPH) and `sp_transportation` (IYT), and 5 Dow Jones U.S. Select industry indexes (`dj_us_<industry>`, ITA ITB IAK IHI IHF), one file each, whose lines the build reads from the `funds/etf_holdings` Parquet of the same files (`funds.DERIVED`); group C: one ProShares CSV each (`accounts.profunds.com/etfdata/ByFund/<fund>-psdlyhld.csv`) for `sp500_dividend_aristocrats` (NOBL), `sp400_dividend_aristocrats` (REGL) and `sp_technology_dividend_aristocrats` (TDV), and `nasdaq` (Nasdaq Composite) from Nasdaq's stock screener (`/api/screener/stocks?exchange=NASDAQ&download=true`, warrants, rights and units dropped, asked with the browser headers avo approved on 22 Nov 2026); `index_constituents` and `core/index_registry` add the listed Nasdaq rows to it. 51 requests a run | `stg_fund_lines` (group B's lines added at build time), `stg_fund_files` |
| `funds/etf_holdings` | daily | the SPDR workbooks of the 11 sector funds and XBI/XOP/XME/KRE/XHB/XRT/KIE, the iShares `latest-holdings.csv` of SOXX/IBB/ITA/ITB/IGV/IAK, and **TickerInside's `api/v1/fund/<t>.json` whole for the 28 funds whose issuer publishes no keyless file and the 92 ring-1 funds of #354 C6 with no issuer file here** (#1365, avo 22 Nov 2026: UW leaves, #1283, and D3 of #354 keeps holdings off it; plan step B1: a ring-1 fund with an SPDR or iShares file keeps it, AMLP has no fund file and stays the N-PORT Parquet's, a file whose sha256 in `sha256sums.txt.gz` (checked by `manifest.json`) is unchanged is copied from its last day and not asked, and `status.json` `kept_previous` funds are one `source_stale` issue; measured 22 Nov 2026, TickerInside covers 133 of the 133 ring-1 ETFs, 76 from the issuers' own daily files and the rest from each fund's newest N-PORT filing, which is ahead of the quarterly set we hold); on a day TickerInside holds nothing for ARKQ, ARK's own holdings CSV (`ark-ARKQ.csv`, #339; AIRR, SKYY, WCLD and ROBO have no machine-readable issuer file). No key is needed for any daily fund. Its history and flows files are **not** CC BY 4.0: this job does not ask for them, and anything read from them stays internal | none: serves `etf_holdings` itself |
| `alphavantage/listing_status` | weekly, keyed (builder service) | Alpha Vantage `LISTING_STATUS` (CSV, every US listing: `assetType` `ETF` or `Stock`, `ipoDate`), plus one `state=delisted` call whose non-CSV answer is asked once more (`DELISTED_TRIES`, #1418) and, if it answers no list again, is one open `no_rows` build issue (resolved when it answers a list), never a failed run (#346); an active list under 3,000 ETF rows or under 80% of the last snapshot's fails and is not kept; a failed run is due again on the next New York day, not every hourly pass (`due.DAY_CAPPED`, the 25 a day it shares with the calendar), unless the day's raw file is held (a rerun then costs no call); the key is never stored or logged | `stg_av_listing` (the newest snapshot) |
| `sec/ncen` | weekly; every run (Fetch or backfill) holds the last 4 published quarters (a 404 is not yet, the walk goes one quarter further back; a held quarter is never asked again; one held but not typed is typed) | `www.sec.gov/files/dera/data/form-n-cen-data-sets/<YYYY>q<N>_ncen.zip`: `FUND_REPORTED_INFO.tsv` joined to `SECURITY_EXCHANGE.tsv` on `FUND_ID` (the series' name, ticker, fund-type flags, average net assets), `SUBMISSION.tsv` for each filing's CIK and dates (#346) | `stg_ncen` (each series' newest filing, every held quarter), `stg_ncen_filer` (every filer's CIK) |
| `spine/security` | daily | none: builds the served tables from the staging tables | the tables below except `fund` and `etf_holdings` |

The sources load their Parquet into TEMP tables of the build connection (never stored in the file), and all
but one stop there; `sec/company_tickers_mf` also serves `fund` from its own staging, because nothing derives
that table from anything. The kind's datasets build in `DATASETS` order, so `spine/security` builds last. Raw and Parquet follow the market store's
rules (`raw/<source>/<dataset>/...`, `parquet/<source>/<dataset>/...`; a raw file that exists is the resume marker).

**The WRDS datasets.** The three WRDS datasets run in their own interpreter: `wrds` is not in the
builder's venv (on the server it has a venv of its own, because its pandas has no wheel for the builder's Python).
`rcdata/build/spine/wrds_worker.py` runs under `RC_WRDS_PYTHON` (that venv's python, set in the server's env file;
no default), one subprocess per builder process, so one WRDS connection: the login is that venv's
`wrds.Connection` (the user from `WRDS_USERNAME`, which is required, the password from that user's `~/.pgpass`).
The worker streams each answer in chunks to `<table>.jsonl.gz`; the builder types it in DuckDB.
Since #1361 they are **not** `attended`: homesrv's `life` connects with no Duo push, so the hourly pass runs them on
their cadence and a queued Fetch is picked up by it like any other dataset (`attended_names()` holds
`delisted/serving` and `thetadata/report_option_days`, never due on their own: #1219, #2963). Their whole-history build is still
`whole_build_by_hand`, so a person runs
`python -m revenuechaser.rcdata.build backfill wrds/sec_idhist
wrds/co_hgic wrds/idxcst_his openfigi/map`, which starts one worker for the whole process, in a foreground terminal:
the worker may read a WRDS prompt from `/dev/tty`, and a background job that reads its terminal is stopped (SIGTTIN).
A failed login, or no
interpreter at `RC_WRDS_PYTHON`, fails the run and keeps the last snapshot served. A WRDS dataset whose last check `failed` **today** (New York) is not
due again before the next day (`due.WRDS_FAILED_WHY`): no hourly login retry, but at most one retry a day, so a
failure after the WRDS calls — a refused serving swap (#1115) — does not stop a daily dataset writing any check row
at all until a person notices. A person's run (Fetch or CLI) that does not fail clears it at once. `requested_by` `cli` is the CLI's
own mark: a panel header that says `cli` is recorded as `panel:cli`.

**Starts by hand.** Every spine dataset is not due until it has built once (a `changed` or `unchanged` check, from
the CLI or a Fetch), so the first hourly builder pass after a deploy calls no spine source before the by-hand
first build, and a first attempt that failed is not retried every hour.

**Served tables** (`spine` serving schema version `13`). Periods are `valid_from` inclusive, `valid_to` exclusive
(Compustat's inclusive ends are moved one day on), `valid_to` NULL while current.

| Table | Rows |
|---|---|
| `security` | one per ticker of the newest SEC file: CIK, name, exchange, `tier` and `tier_rule`, `security_type` and its source, the Compustat link (`gvkey`, `iid`, `link_source`; an unlinked `etp` row with no composite FIGI takes its `etf` row's Compustat series, link source `etf_series`, #1334 K-A), `cusip`, `isin` and `isin_source` (Compustat's own `ISIN` item of the period in force, derived from the CUSIP only where Compustat has none; #1561), the FIGI fields, the current GICS codes, the bridge `sector` / `industry`, Compustat's company `sic` (spine 6), `country` and `country_source` (spine 10: where the business is, ISO 3166-1 alpha-2 — Compustat's own `comp.company.loc` where the row links to a company, else the SEC submissions header's business address; NULL is unknown, never "not US"), each with its source, and the SEC file's provenance |
| `security_history` | the SEC file's `cik`, `name`, `exchange` per ticker over the stored snapshots; Compustat's identifier history of the linked securities; and the `cusip` and `tic` periods of every other Compustat security, with `ticker` NULL, so ownership can name a 13F CUSIP's period owner that is no listed name today (#1562) |
| `gics_history` | Compustat's GICS periods of the linked companies |
| `index_membership` | the fund-file members (source `funds/index_holdings`) and Compustat's constituents (source `wrds/idxcst_his`, the check) |
| `etf` | the ETF universe, one row per ticker (#346): Alpha Vantage's active `assetType=ETF` rows ∪ N-CEN's `IS_ETF=Y` series ∪ `security`'s `etp` rows, `source` `both` / `av` / `ncen` / `etp`. Every one is stored: no threshold and no `active` column (a board's thresholds are its settings, applied at read time). `name` is N-CEN's, else Alpha Vantage's, else the SEC ticker file's, passing over one that is only a sponsor ("… LLC") or a description of the share (`etf.fund_name`, #3067; an LLC name gives way only to one that says trust, fund, ETF or ETN, #3137). `is_etn` by a name rule (ETN, ETRACS, a dated note, a bank issuer's name), never for a row N-CEN calls an ETF: flagged, kept, not counted as ETFs. `is_cef` for a row the spine types `cef` (Alpha Vantage lists some closed-end funds as `ETF`, e.g. DHY; avo, 1 Nov 2026): flagged, kept, not counted as ETFs. From the series' newest N-CEN: `is_index`, `is_lev_inverse` (`IS_MULTI_INVERSE_INDEX`, or true by a name rule: 2x-5x, -1x, ProShares Ultra/Short, inverse, leveraged, a daily long/short/bull/bear fund; a flag no name backs is not taken when the newest N-PORT report holds no derivative line, no short position and shares and bonds of 90 to 110 % of net assets, `etf.holds_plain`, #3067; only a report of the row's own series, #3137), `is_money_market`, `is_fund_of_funds` (NULL, not false, for a row N-CEN does not hold) and `aum` with `aum_source` (spine 9, #357): `shares_x_close`, the fund's own Compustat shares (`cshoc`) times its close on `aum_as_of` (a count more than 1.5 times off the median of its newest five sessions, with the size off as far, is not taken before its third session: the median count stands in, #3005; of an even number of sessions the newest is left out of the median, #3137; a fund under 50 M USD by both counts takes the newest at once), else `ncen_series`, N-CEN's `DAILY_AVG_NET_ASSETS` (else `MONTHLY_AVG_NET_ASSETS`), an average over the filing's fiscal year for the whole series, `aum_as_of` that year's end); `inception` from AV's `ipoDate`; `is_option_income` by a name rule (option income, covered call, buffer, autocallable, defined or target outcome; premium income, buy-write, put-write, option strategy, managed floor, defined or structured protection); `asset_class` `commodity` for an `etp` row that is no note and whose CIK files no N-CEN at all (a 1933-Act trust: GLD, SLV, USO; a UIT such as SPY files one as an S-6 registrant), applied only once `sec/ncen` holds four quarters. `adv_usd_20d` is the average of the fund's newest 20 **priced Compustat** sessions' dollar volume (`prccd` times `cshtrd`, US dollars only), read from the raw `comp.secd` Parquet — not from the live `prices.duckdb`, which keeps only today's universe, so a fund that is not stored yet could never earn a volume (#357, avo's decision B of 5 Nov 2026). The fund's series is the one whose own newest priced day carries the ticker (Compustat's `tic`, dots read as dashes) within 14 days of Compustat's newest priced day, the larger average winning where two live series claim one ticker; only a fund with all 20 sessions gets a number — fewer sessions leave it NULL, so `my_universe` reports the fund undecided instead of judging it on a short window. **Identity (spine 11, #1334 K-A, avo's SP1 and SP7 of 22 Nov 2026):** `gvkey`, `iid` and `cusip` are that same Compustat series (the CUSIP of its newest priced day; a series with fewer than 20 sessions still names the fund), and TickerInside's `identifiers.json` and `funds.json` (kept by `funds/etf_holdings` each day, CC BY 4.0) give `figi` = `composite_figi` (the US listing's composite FIGI), `cik` and `series_id` **only where empty** (never overwritten), `expense_ratio` (percent, as TickerInside gives it) and `asset_class` through `etf.CATEGORY_ASSET_CLASS` (equity, bond, cash, commodity, crypto, multi_asset, alternative, currency) **only where the commodity rule left it NULL**. A row whose `cik` is filled takes nothing from a TickerInside row under another CIK or none (`etf_cik_conflict` for a conflict); a category the map does not hold leaves `asset_class` NULL (`etf_category_unmapped`). **Third source of `asset_class`**, only where both left it NULL: the fund's newest N-PORT report (the newest of the last four `sec/nport` quarters held, by `series_id`), its lines bucketed as `etf_class` does (`etf_class.BUCKET`, a held fund is `fund`): no class for a leveraged or inverse fund or one with 10 % or more in derivatives; equity, bond or commodity at 60 % of net assets is the class, cash at 60 % only for an N-CEN money market fund; else equity, bond and commodity together at 60 % are `multi_asset`; an option-income fund (by its name) is read only as `equity`, where it holds the shares it writes on; anything else (held funds, unbucketed lines) stays NULL (`etf.nport_class`). **`asset_class_source`** (spine 12, review M3, avo's 5A of 24 Nov 2026) names the writer of each class, NULL where `asset_class` is: `trust_category` or `trust_name` (the trust rule, by TickerInside's trust category or by the name rule), `carbon_name`, `tickerinside_category`, `nport_mix` or `nport_derivative` (a leveraged, inverse or 10 %-derivatives fund read by its largest contracts); each build's note lists the funds whose class changed against the live file (`TICKER old->new by <source>`, at most 30 named). `identity_source` names the sources used (`compustat_secd`, `tickerinside`). Prices still keys ETFs by its own path until its own PR. Still NULL: `focus`, `country`. **No row for a label on a security that is no fund** (avo, 23 Nov 2026): a ticker `security` types an operating company, SPAC, preferred, unit or warrant (`etf.NOT_A_FUND_TYPES`), or `etp` as a listed note or baby bond (`type_source` `compustat_tpci(R)` or `name_rule(note)`, `etf.NOTE_TYPE_SOURCES`), and that the SEC holds no fund record for (no `sec/company_tickers_mf` row, no N-CEN series with the ticker), gets no `etf` row whatever Alpha Vantage's `ETF` label or the spine's `etp` type says (PAM, an ADR; the Oxford Lane notes), and one `etf_label_not_a_fund` issue. Built by `spine/security` (`rcdata/build/spine/etf.py`), after `security` |
| `my_universe` | one row per ticker of **the names RevenueChaser keeps** (avo, 4 Nov 2026): `kind` (`stock` / `etf`), the spine's own `security_type`, `name`, `exchange`, `tier`, the `rule` that let it in (`stock`, `etf_aum`, `etf_adv`, `job_list`, `manual`) with the `reason` behind it, the ETF numbers that rule read (`aum`, `aum_as_of`, `adv_usd_20d`), `entered_on` (the day it first appeared; kept from the live row, not reset by a rebuild) and the source row's provenance. The rule lives in `rcdata/build/spine/my_universe_rules.json` and avo's hand-written adds and removes in `my_universe_manual.json`, both owned by him and changed only by a pull request: a stock is a `security` row of tier A or D typed common, ADR, REIT or MLP (no royalty trust, no BDC, no non-SEC bank; an untyped name stays out, and tier B and C never enter; one that first entered 45 days ago or more and has no trade, a day with a volume in Compustat, Alpaca or Yahoo, in Compustat's 60 newest sessions, or in the 5 newest with a Form 25 filed since 30 days before those 60, is out until Compustat, Alpaca or Yahoo has a trade of it again; a session is a day with at least half of Compustat's usual number of trades, and a company that is new on the ticker has the 45 days too, #3009, #3320); an ETF is an `etf` row that is no ETN and no CEF with `aum` at or over 100M USD, or `adv_usd_20d` (from Compustat's raw `comp.secd`, #357) at or over 10M USD; either number is enough (avo, 18 Nov 2026; before that a known AUM under the floor was the answer whatever the volume). A fund on the Sector Rotation map list or the industry-group list that those two tests left out enters as `job_list` (rule E, avo, 18 Nov 2026); the rule only adds, so a fund taken off a list stays until a remove line takes it out. A delisted name never enters — neither source holds one. One fund is one row: of two kept `etf` rows that carry one `series_id` only one stays (a hand-added row, else the one with a `gvkey`, else the SEC fund file's ticker; avo's 2A, 24 Nov 2026), and a fund whose live series is today on a ticker the live list does not hold was renamed: the new ticker keeps `entered_on` and the exit floor. A 1933-Act trust is `kind` `trust` by `etf.TRUST_SQL`, the trust rule's own condition (no N-CEN row or series, a `security` `etp` row whose CIK files no N-CEN), not by its `asset_class` alone. **The stock filter flag (spine 13, UV02, RC-public #2191, avo 13 Dec 2026):** every `stock` row carries `stock_filter_pass`, `stock_cap`, `stock_adv_usd_20d` and `stock_filter_as_of`: the issuer market cap and the 20-session nominal dollar volume the boards show, read from the live `prices.duckdb` at build start (a cap or newest bar more than 14 days before its newest session, or fewer than 20 sessions, is no number), and whether the stock clears `stocks.filter` in the rules file (cap at or over 50M USD or volume at or over 1M USD, a missing number counting as 0; a stock that passed keeps passing while either number is at or over its exit floor, 40M or 0.8M). A flag, not a membership rule: every stock stays, and only a board whose own Settings switch is on hides a failing one. With no readable prices file every stock keeps its live flag (NULL, "not measured", on a first build); fund rows carry NULL. The spine itself stays unfiltered; this table is what a later store is built from. Built by `spine/security` (`rcdata/build/spine/my_universe.py`), after `security` and `etf` |
| `my_universe_changes` | who entered or left the list, when and why: `ticker`, `kind`, `change` (`entered` / `left`), `reason`, `as_of` (the build day) and `run_id`. A leaver's `reason` names the rule it held under, or, where `my_universe_manual.json` took it out, says so with avo's own reason — his line is the one case where the rules were not applied at all (#444). A renamed fund's old ticker leaves as `renamed to <new>` and the new one enters as `renamed from <old>`; a fund kept once under another ticker leaves as `the same fund as <kept>`. **Append-only across builds:** the live file's rows are carried forward and today's diff against the live `my_universe` is appended, so the Data settings board shows what changed without keeping its own history |
| `etf_class` | one row per ETF of `my_universe` (#1031, avo's decisions of 17 Nov 2026): what the fund is, read from its newest Form N-PORT report in the `sec/nport` Parquet (not from the served `etf_holdings_nport`, which keeps only spine-CUSIP lines). `primary_class` (`sector`, `industry_group`, `industry`, `sub_industry`, `country`, `international`, `broad`, `broad_global`, `diversified`, `low_coverage`, `bond`, `cash`, `commodity`, `crypto`, `real_estate`, `fund_of_funds`, `multi_asset`, `preferred`, `synthetic`, `unclassified`) with its `code` (the GICS code or the country), `label` and a written `reason`; `structure` (`plain`, `leveraged`, `option_income`, `synthetic`), `is_synthetic` and `hidden_by_default` (a board leaves these out unless its filter is on); `asset_class`, `geo`, `country`; `equity_pct` (of net assets) and `coded_pct` (the equity that has a GICS code); the largest `gsector`, `ggroup`, `gind`, `gsubind` each with its share of the coded equity; `benchmark_distance` (sector mix against IVV); `manual` (a line of `etf_class_manual.json` corrected it); `source` (dataset and quarter), `as_of` (the report's day), `since` (the build day the label first held). A fund with no N-PORT report (a unit trust: SPY, MDY, DIA) is read from its issuer's daily file in `funds/index_holdings`, and `source` names that file's day; with neither it is `unclassified` and says why: a label is never typed by hand. A holding the spine does not hold (a foreign share) is coded by its ISIN from Compustat Global (`wrds/co_hgic`), and a GICS code's `label` is the source's name (`comp.r_giccd`). With no N-PORT Parquet in a build the live rows are carried forward. In `serving.SHRINKS_BY_CHOICE`, because its row count follows `my_universe` |
| `etf_class_changes` | which fund's label entered, changed or left, when and why: `ticker`, `change` (`entered` / `changed` / `left`), `was`, `now`, `reason`, `as_of` (the build day), `run_id`. Append-only across builds, like `my_universe_changes`. A fund keeps its live label while it still holds with every cut 10 points lower, so a fund on a cut does not write a row every quarter |
| `etf_theme` | the ETF theme list (spine 8, avo's G of 18 Nov 2026): one row per fund of the theme section of avo's `map` watch list whose `etf_class` label names no GICS branch (`diversified`, `international`): `ticker`, `theme` (the fund's registered name, the issuer's own words) with `theme_source`, the fund's `primary_class` and `geo`, `as_of` (the report the label was read from), `run_id`. A themed fund that sits in one branch (SMH, KRE, XBI) is described by its `etf_class` row and is not here |
| `etf_holdings` | every holding of each ETF of `funds/etf_holdings`, per day: `as_of`, `etf`, `provider`, `ticker`, `cusip`, `name`, `weight` (the relatedness peer sets' source), and (spine 11, plan v4 B2) `holdings_as_of` and `source_layer` where the source states them (TickerInside gives the day its list is of -- an issuer file's own date, or a fund's newest SEC filing, which can be months old -- and which layer served it), NULL otherwise and on a day typed before #1366. **Read order (#1365 T4):** `read.etf_holdings` and `read.etf_holding_tickers` read each fund from its best source among its days within `read.HOLDINGS_FRESH_DAYS` (7) of its newest day -- the issuer's own file, then TickerInside's daily layer, then its N-PORT layer, then Unusual Whales -- and the newest day of that source; each row says its `provider`, `source_layer` and `as_of`; `etf_holdings_nport` comes after all of them, in the board. **Unserved lines (#1365 T6):** a line with no ticker of its own is stored in Parquet and not served; each build's note gives `unmapped_pct` (their share of each fund's newest day's weight) and the count by reason: `foreign` (`7203.JP`, `6954 JT`), `preferred` (`.PFD`), `no key`, `other` |
| `fund` | one per share class of the newest SEC fund file: `cik`, `series_id`, `class_id`, the normalised `ticker` and the file's `ticker_raw`, `is_etf` with the `is_etf_source` that decided it, and the file's provenance. `security`'s counterpart: an ETF is a series of a trust, so it has no row of its own in the equity file (the ETF rule, and the two exceptions, below). The kind's only source-owned served table, and the one no other spine dataset feeds (`feeds`, #326), so `allow_shrink` relaxes it for `sec/company_tickers_mf` alone: an empty `fund` refuses the swap for every spine dataset until that one is run, which is the ordinary way out |

**The ETF rule** (`rcdata/build/spine/sec_tickers_mf.py`). The fund file carries no "this is an ETF" field, so
`is_etf` is a rule and says so in `is_etf_source` (`length_rule_v1`): a symbol of five letters ending in X is
the classic open-end mutual-fund share class and is not an ETF. Measured 30 Oct 2026 over the file's 28,614
rows: 22,797 such share classes, leaving 5,811 ETF candidates — the same order as a third-party count of US
ETFs (5,394), which is the only corroboration there is. The rule reads the **normalised** ticker, because 25 of
the symbols are written lower case. It is wrong in both directions, and only one of them is visible to a reader filtering on
`is_etf`: a **fund** whose symbol is not five letters ending in X is in the ETF set (`AAAX`,
`QINSQ`), and an **ETF** whose symbol is five letters ending in X is outside it and so outside
every filter — the error to weigh when the second signal (the ticker trading on an exchange, or
the N-CEN ETF field) is chosen. A symbol that does not parse (`(NWAGX)`, `n/a`, the empty string) is dropped and counted in the
run's note.

**The ETF universe is `etf`** (#346). Before it, a reader took `fund` plus `security`'s `etp` rows: SPY is a unit
investment trust and GLD a commodity trust, so neither has a series and a class in the fund file, and both are rows
of the equity file (GLD, SLV and USO are its `etp` rows). `etf` carries those `etp` rows itself, so a reader after
the ETF universe reads `etf`, never `fund` alone.

**A shrinking list is not a broken build.** `my_universe` is in `rcdata/serving.SHRINKS_BY_CHOICE`: the swap guard's
1 % shrink limit does not apply to it, because a smaller list is the intended outcome of avo editing the rules or
removing a name by hand, and a request-wide `allow_shrink` would relax every other table of the kind with it. The
"a table may not empty" guard still applies — a universe of no names is a bug whoever edited what. And because that
exemption is the only swap-time guard the table had, `my_universe.py` guards the names that entered on their dollar
volume itself, **per fund**: `adv_usd_20d` is NULL for *unknown* and never for zero, so a fund of the live list
that the rule can no longer measure — no `aum` **and** no `adv_usd_20d` today, the case where the rule would in
fact have read the volume — is held on its live row, with no `left` row, and every held fund the manual file did
not then remove is one `my_universe_etf_volume_lost` issue (avo's decision B, #424). A fund N-CEN now prices under
the floor is answered by that AUM and leaves. A volume that is present and under the floor is the
rule's answer and that fund leaves as before. When no `etf` row has a volume at all the source itself is gone and
the build is refused outright: a missing or unreadable Compustat `secd` Parquet is an input outage, not a change of
the rules. The check is per fund because a table-wide one masked the loss: IBIT is on Nasdaq and GLD, SLV, SPY and
DIA are not, so IBIT's volume alone passed it while the Arca funds were dropped.
A live `etf_adv` fund the `etf` table holds **no row for at all** today is held the same way, per fund, and every
such fund the manual file did not then remove is one `my_universe_etf_row_gone` issue (avo's decision A, #432):
`etf` is the union of three sources (Alpha Vantage's listing, N-CEN's `IS_ETF` series, the spine's `etp` rows), so a
fund one of them alone carries — GLD, SLV, USO and the bitcoin trusts file no N-CEN — is missing from the whole
table when that source comes back short, and the `left` row that followed was irreversible. The check asks the whole
`etf` table, so a fund whose row is there and is today flagged an ETN or a CEF is the rule's answer and leaves. An
`etf_aum` fund that vanished is held too, but only while Compustat still prices its ticker (a priced day at most 14
days before its newest) and `security` types it nothing else (#2757: QQQ left on 22 Dec 2026 because Alpha Vantage's
list dropped it for four days), with its AUM measured again from shares times close; a fund that closed stops being
priced and leaves.

**Tier rule v11** (`rcdata/build/spine/tier.py`): A = listed on Nasdaq, NYSE, Cboe or TXSE (v5) and not an excluded type
(`core.identity.types.EXCLUDED_TYPES`; an untyped name stays); B = listed, excluded type (v6, #1334 K-B: a note or
baby bond named by its SEC title, "notes due" / "senior notes", is `etp`); C = OTC, in the SEC file or
(v3, #962) by the linked Compustat security's current `exchg` 19 while the SEC file still names an exchange, or
(v6, #1334 K-G) a linked security Compustat lists as inactive (`secstat` not `A`) with a deletion date (`dldtei`) on
or before the SEC row's `source_as_of`; D = no
exchange, in the SEC file **and** by the linked Compustat security. Where the SEC file's exchange is empty, that
security's `exchg` stands in for it (v4, #1334 draft K-D: 11 NYSE, 14 Nasdaq, 21 Cboe BZX only, the codes whose SEC
name the rule reads as listed; CFR, IBOC and TXCP are S&P 400 members and were Tier D on a blank SEC exchange
alone).
So Tier A is not every listed name: listed is A and B. v10 (#2750): a common or untyped name whose Compustat SIC is
6770 or 9995 (Compustat's code for a blank check) is a `spac`, so Tier B and out of `my_universe`, unless Compustat gives it
an operating GICS sector or its stored SEC filing list holds an 8-K item 5.06 (it is no shell any more). A name
with no stored list yet is a `spac` too (#3009), unless the live spine already types that company common under 9995
and out of the sector `Shell/SPAC` (a merged one whose list went missing). A company that is no shell any more by its
filing list or the live spine loses the sector `Shell/SPAC` too (#3080): the SEC's SIC then gives the sector, else it is
`Unclassified`. `sec/filings` keeps
reading the filing lists of these names, so that item brings a merged company back.
The type comes from `core.identity.types.classify_type` over
OpenFIGI's types and the name (no SEC submissions); a name those leave untyped takes, in order, its ticker's type (a
warrant, unit or right: `-WT`, `-UN`, `-RI`, or a Nasdaq fifth letter W, U, R (over the counter W only); a right is typed warrant; v9, #1334 K-B: P, O, N, M a preferred, G, Z an exchange-traded note; not L, which holds GOOGL), Compustat's
`tpci` of its linked security (`0` common, `F` ADR, `%` ETF, `R` exchange-traded debt, `1` and `G` preferred, `4` unit; others type nothing), then `etp` from its SEC name (ETF
or ETN, a commodity, currency or crypto pool, a pool sponsor's trust, a bank that issues ETNs) or from a Cboe listing;
those two never type the issuers' or Cboe's own shares (JPM, DB, BMO, CBOE). v2 (2026-10-28) types 288 of the 480 Tier A names the first live build left with no Compustat link.

**The link.** CIK -> Compustat companies -> the security whose `tic` is the SEC ticker (`BRK.B` -> `BRK-B`), else
the only active US security of a CIK with one SEC ticker; otherwise no link and no CUSIP.

**Membership** (working choice): a fund file counts on a day when it parsed and holds at least its index's floor;
a name is a member when more than half of the counting files hold it. Each day's lines are matched against that
day's SEC snapshot (the newest on or before it), by CUSIP, then by ticker, then by the ticker without its class
dash; a ticker match is refused when the line's CUSIP is known (Compustat) to belong to another security. A line
the day's snapshot does not match is looked for in the snapshots of the next 21 days (the weekly file's lag and one
missed week), but only by a ticker the SEC
file had not held by that day (a new joiner, a rename the files write first) or held under the same CIK (a name the
file dropped and took back): a later row of a ticker under another CIK is its next owner. A member that later leaves the SEC file keeps its periods,
and a period's CIK is that of the snapshot its last day's lines matched. Compustat constituents get a ticker only through the link (never Compustat's current `tic` alone).

**Build issues** live in `ops.sqlite` `build_issues` (D6), dataset `spine/security`, synced after each swap
(`ops.sync_issues`: found again stays open, gone is resolved). Kinds: `source_never_run`, `tier_a_no_wrds_link`,
`etf_cik_conflict` and `etf_category_unmapped` (spine 11, below), `etf_label_not_a_fund` (a fund label on a ticker `security` types a non-fund, with no SEC fund record: no `etf` row; the `etf` row above), `etf_ticker_sources_disagree` (key: the series; the SEC fund file renames an N-CEN series and Compustat still prices N-CEN's ticker and not the file's: N-CEN's ticker kept), `etf_series_id_shared` (key: the series; two `etf` rows carry one series, `my_universe` keeps one: a hand-added row, else the one with a `gvkey`, else the fund file's ticker), `etf_series_file_disagrees` (an `etf` row's series is none the fund file lists for its ticker as an ETF and the series rule cannot settle it: kept; the rule — newest N-PORT wins, else the file's series where the CUSIP issuer code changed after N-CEN's period under another CIK, else a fund silent 150 days with no Compustat series is dead and takes no AUM — names each row it settles in a build note), `linked_by_ticker` and `ticker_link_cik_differs` (K-C: a name linked by its ticker alone, link source `tic_nocik`, to
the one active US Compustat security of that ticker whose company has no CIK; one whose company CIK is another is
refused), `linked_cik_moved` (#1601: the exception to that refusal, link source `tic_cikmoved`: the one other-CIK
candidate links when its CIK is in no row of the SEC file, the SEC row's CIK has no Compustat company and the names
share a word, as a re-domiciled de-SPAC whose new CIK Compustat has not taken yet: AGLT; or, #2919, the daily `secd` file has that security under the ticker on a US exchange, as after a reverse merger that changed the name too: SLTE, was FULC), `linked_by_ticker_name_differs` (such a link whose SEC name and Compustat `conm` share no word once legal
forms and 1-character tokens are dropped: the link stays, the issue is a warning; 18 of 208 on 23 Nov 2026), `tier_a_compustat_inactive` (K-G), `fell_over_the_counter` (#2944, link source `tic_former`: a listed SEC ticker still unlinked takes the one active line of its CIK that carried the ticker before and trades over the counter now under one the SEC file does not list, when the daily file prices nobody under the old ticker; the row is Tier C: CSTE, LVWR), `compustat_renamed` (#1750: the SEC ticker of a security whose newest Compustat ticker, by the daily `secd` file (#2747, a ticker on a listed exchange only; of two securities on it the one priced last; its exchange code then replaces the name file's, so a renamed stock that fell to OTC is Tier C) or else the open `TIC` period, is another one the SEC file lists under the same CIK; the link goes to that newer ticker's row, as RLYB to AVZO and BKHA to VESI on 23 Nov 2026, and this row keeps none, nor OpenFIGI's answer for the old ticker, so it is no second stock of the universe), `sec_list_short` (#3517: the newest SEC ticker list lost more than the swap guard's 1 % at once and waits for the next weekly list; keyed by its day, the message names the list in use), `wrds_snapshot_not_armed` (K-C and K-G run only when the newest
`snapshot=` partition of `wrds/sec_idhist` is whole and as of `FRESH_SNAPSHOT_FROM`, 23 Nov 2026, or later; otherwise
they do nothing and this one issue says so),
`tier_a_no_cusip`, `tier_a_no_figi`, `tier_a_no_figi_by_ticker` (a Tier A name with no FIGI from either
lane opens exactly one of these two, so `issues_open` never counts it twice: the name holds a CUSIP and the
`tier_a_no_figi` message names both lanes' states, or it holds none and the `_by_ticker` kind takes it),
`figi_by_ticker_with_cusip` (the CUSIP, and the ISIN derived from it, came from Compustat while the FIGI came
from a `TICKER` job, because OpenFIGI did not answer for that CUSIP; nothing checks the two name the same
security, so the row is named rather than trusted silently), `tier_a_no_gics`, `figi_ticker_differs`,
`cusip_shared`, `cik_many_gvkeys`,
`index_key_empty`, `fund_file_short`, `member_not_in_sec`, `member_not_tier_a`, `membership_files_disagree`, `membership_wrds_differs`, `etf_class_manual_unknown` (a line of `etf_class_manual.json` naming a ticker that is no ETF of `my_universe`), `my_universe_etf_undecided` (the funds with no AUM and no 20-session dollar volume yet **that the manual file says nothing about** — it is built after the manual adds and removes, #444 — one issue naming them, keyed `etf`; nothing is reported before N-CEN has answered at all), `my_universe_etf_volume_lost` (the live list's `etf_adv` funds Compustat gives no volume for today, held on their live numbers instead of dropped, one issue naming them, keyed `etf`), `my_universe_etf_row_gone` (the live list's `etf_adv` funds the `etf` table holds no row for at all today, held on their live numbers instead of dropped, one issue naming them, keyed `etf`), `my_universe_etf_dead` (the ETFs whose AUM is N-CEN's only, with no 20-session Compustat volume and no Alpaca or Yahoo bar in 45 days, `my_universe.DEAD_DAYS`: no members, one issue naming them, keyed `etf`; avo, 2 Dec 2026), `my_universe_stock_unpriced` (the stocks that first entered 45 days ago or more and do not trade: no trade in 60 sessions, or in 5 with a Form 25 filed; no members, one issue naming them and why, keyed `stock`; when more than `my_universe.MAX_UNPRICED` members (not counted: one without a trade in 60 sessions that Compustat still prices) would leave at once a price file is short and none of these leaves, one issue with their number, keyed `short_file`; #3009, #3320), `my_universe_manual_unknown` (a manual line naming a ticker the spine does not hold), `my_universe_both_kinds` (the stock rule and the ETF rule both claim a ticker; kept as the stock), `my_universe_list_unknown` (the funds on the map list or the industry-group list that the `etf` table does not hold, one issue naming them, keyed `etf`).
A rule needing a source that has never run is not applied; that source is one `source_never_run` row.
`index_key_empty`: an index key with no `comp.idxcst_his` rows in a run that answered rows for another.
A WRDS raw value its schema cannot type (a DATE or INTEGER column) is typed to null and recorded as a `value_untyped` issue of that WRDS dataset, keyed `<table>.<column>`, with the row count; it is a one-off row of its run, not synced.

**The bridge (D4).** Views in `spine.duckdb` under the old names, with the old columns in the old order:
`equity_universe` (the listed rows, Tier A and B), `security_master`, `index_constituents` (current fund-file
members, `dow` from DIA's file among them, plus `nasdaq` = listed on Nasdaq) and `index_tickers`. Market cap, price, quote and SIC are
NULL: the spine holds no market data.

**Reading it.** `rcdata.read.universe(tiers=("A",))`, `rcdata.read.identity(tickers)`, `rcdata.read.membership(index,
on, source)`. `core/universe.py` and `core/index_registry.py` read only them since #642 PR 6 (market cap and price
from the prices store, `rcdata.read.latest_market`, each from the old `equity_universe` by ticker where the prices
store has none; quote from the old table; a spine name left untyped takes `security_master`'s type; the index badges
and the filter's index list from the current fund-file members, `nasdaq` from the listed names on Nasdaq). `RC_UNIVERSE_SOURCE` and the old-store universe path are gone: no spine file, or a last `spine/security`
build that failed, gives the boards no names, and the Settings Identity card says why ("Boards read").

### The prices store (`prices.duckdb` in `RC_MARKET_DIR`, PR 7)

The third serving kind: daily bars, corporate actions, the adjustment factors, shares per class, float and market cap,
keyed on the security. Not the old `.store/prices.duckdb` (#156, `RC_STORE_DIR`), which
went with #860; the two files shared a name and nothing else. Built by the same builder, swapped the same way, read
only through `rcdata.read`.

| Dataset | Cadence | Source | Stages |
|---|---|---|---|
| `alpaca/bars` | daily | **the tester, never served** (2 Nov 2026 master plan, item 3): Alpaca `/v2/stocks/bars`, `timeframe=1Day`, feed `sip`, `adjustment` `raw` and `all`, 100 symbols a request, the last 5 complete sessions re-read (the `all` window one session earlier); the daily run asks only the names `prices.tester` finds at risk (a split or `ajexdi` change, an empty `trfd`, a dividend or spin-off going ex, an open `price_gap_no_action`, an exchange move, a close under $5, over the last 10 days); a named request asks what it names | `stg_alpaca_bars`, `stg_alpaca_bar_revisions` |
| `alpaca/corporate_actions` | daily | Alpaca `/v1/corporate-actions`, every symbol, processed from 14 days back to 90 days ahead (a cash dividend is processed on its payable date, weeks after it goes ex; an action is applied once its ex-date has a session, one with no ratio or amount is an issue at once) | `stg_alpaca_actions` |
| `sec/cover_shares` | daily | The SEC daily master index (10-K, 10-Q, 20-F, 40-F and their -T forms of the last 7 days), each filer's submissions file, the filing's inline-XBRL instance: `dei:EntityCommonStockSharesOutstanding` per class member; and, with no request, the cover count history of `sec/companyfacts`'s stored raw (`parquet/sec/cover_shares_dei/cik=<CIK>/`) | `stg_sec_cover`, `stg_sec_dei` |
| `yfinance/float` | never after 28 Dec 2026 (`due.SOURCE_ENDS`, avo, #3182) | Yahoo `floatShares` (`yfinance` `get_info`), the old check of `tradingview/float`; its stored rows stay served. A run a person starts still asks every Tier A name a run, not paced, stopped by a 401 or 429 | `stg_yahoo_float` |
| `yfinance/bars` | daily | Yahoo daily bars (`yfinance` `history`, `period=max`, OHLC made nominal from Yahoo's splits) of the scope's names with no Compustat `secd` bar on a served exchange in the 14 days before Compustat's newest one (a Compustat over 5 sessions old stops the run; funds whose ticker Compustat prices and `class:` ids are not asked); served only on a session Compustat has no row of the security (F28, avo 24 Nov 2026), with Yahoo's splits and dividends (a fund's capital gains included) on those days (D2); when the spine or Compustat later gives the name its own id, the fetch's old id moves to it (N2, avo's D1); a run Yahoo refuses before its last name opens the issue `yahoo_refused`, which the next daily run that Yahoo answers to its last name closes, and a run that read none is `failed` and tried once more an hour later (#3529) | `stg_yahoo_bars` |
| `tradingview/float` | daily | TradingView's public stock scanner (`scanner.tradingview.com/america/scan`, no key), one request a run for the float of every US listing, `float_shares_outstanding` and `total_shares_outstanding` of each Tier A name; a ticker on two venues keeps the row that is not OTC (replaced `uw/total_float`, #1473). A second request brings the EPS estimate of the quarter reported next, typed into `parquet/tradingview/estimates/` for the source test only (#3290); no build reads it, and a failure of it is a note, never a failed float | `stg_tv_float` |
| `wrds/prices` | daily (avo, 3 Nov 2026) | Compustat `comp.secd` from 1983 (its earliest priced day, 1983-12-30) on exchg 11, 12, 14, 17, 21 (NYSE, NYSE American, Nasdaq, NYSE Arca, BATS BZX); a day on 24 (read as NYSE Texas, 24 Nov 2026) is served too with the row's dividend columns, and `comp.sec_divid` per year, CRSP `crsp.dsf_v2` per year to 2025 (stocks and ETFs, from 1983), `comp.sec_split` and `crsp_a_stock.stkdelists` whole; no CCM link (`wrds_history.PERMNO_LINK`) | `stg_wrds_secd`, `stg_wrds_dsf`, `stg_wrds_divid`, `stg_wrds_split`, `stg_wrds_revisions` |
| `prices/serving` | daily | none: builds the served tables from the staging tables; the history is Compustat's (priority 1), CRSP's only on its fallback days, Yahoo's (priority 3) only where Compustat has no row, never Alpaca's | the tables below |

**A stored `comp.secd` row is a session only when it carries a price (#423).** Compustat ships its year partition
with its own forward-dated calendar placeholders: measured read-only on 5 Nov 2026, 1,128 rows over 929 tickers,
`datadate` from 2026-11-03 to 2026-12-31, `prccd` and `cshtrd` NULL. Nothing but the NULL price marks them apart, so
`max(datadate)` over the raw partitions answers up to two months past the last real session — and does it again with
every new year partition. The stored file stays a faithful copy of what WRDS answered; the rule lives in
`rcdata/build/secd.py` instead: `secd.PRICED` / `secd.PRICED_USD` is the filter every reader uses, and
`secd.last_session()` is the day a freshness check, a "data as of" label or a window bound must ask for.

**The one primary source (avo, 3 Nov 2026: the whole history and what follows from Compustat).** A served bar is
Compustat's `comp.secd` bar, a priced day up to today on which the security was on exchg 11, 12, 14, 17 or 21 by
`comp.sec_idhist`'s dated EXCHG periods (`SECD_LISTED`; `secd.exchg` is today's code; before 1998 the first known
exchange; a bar the live file already serves stays when a newer name snapshot says the security had left the exchange by
that day, `UNLISTED_DAYS`), from 1983-12-30 (its earliest priced day,
`wrds_history.COMPUSTAT_START`), with its splits from `comp.sec_split` and, where that has none, from a change of
`ajexdi` within one answer (`AJEXDI_SPLITS`), and its dividends from the secd row itself (`div`, `divd`, `divsp`;
`div` is the day's total, the special row part of it, the regular row `div - divsp`; `comp.sec_divid` only where
the row has none; one dividend dated on two days of one `comp.sec_divid` record date is the later row, and a dividend
on a split day is measured against the close on its own share basis, #2556). Its return (`COMP_RETURN`, flagged by `COMP_RETURN_BASIS` and counted
in the build note) is `prccd / ajexdi * trfd` over the previous session's (homesrv: p95 0.000055 % from CRSP's
`dlyret` on dividend days, against 1.5 % for the price alone), and on a day without `trfd` the price plus that day's
cash distribution: an empty `trfd` means no distribution (homesrv, 3 Nov 2026: `trfd` empty on 26.88 % of the priced
rows of 2010-2025; there the price-only return matches CRSP's `dlyret` within 0.01 % on 97.69 % of 4,069,937 matched
days, as the formula does on its rows). **CRSP serves no bar at all** (avo, 4 Nov 2026): the store holds today's
universe, so no delisted name is in it and the earlier narrow fallback — a delisted security's final `dsf_v2` days,
its `stkdelists` delisting bar, and the whole history of a security Compustat never priced — has no name left to
serve. `crsp_a_stock.stkdelists` is still fetched and nothing in the serving build reads it, and
`wrds_price_diff`'s `crsp_delisting_returns` row is gone with it. CRSP is the cross-check: of every Compustat close (`crsp_vs_compustat`) and
of the splits (`CRSP_SPLITS`, `dlycumfacpr` steps): one no Compustat or Alpaca split is within 3 days of is a
`split_only_crsp` issue, and the gap it explains is no `price_gap_no_action` (Order 4: 1,167 such
issues on homesrv, 22 Tier A; Compustat's `ajexdi` now carries most of those splits). Because it stands in for the gap,
the issue is decided by the served close's move across its ex-date: a jump of 1.9 times or more says *Compustat lacks
this split* and the served history is wrong there, so **that split alone is applied, from CRSP, as source
`wrds/crsp`** — the one exception to "CRSP serves nothing" (avo, 21 Nov 2026 on #661; measured on the live file that
day: 80 of 691, e.g. TNXP's 27 Nov 2018 close served as 0.4156 where its 1:10 reverse split makes it 4.1560). One the
served close does not jump across is a CRSP factor step the served bars do not show (611 of the 691): never
applied, because applying it would move a history that is already right, and since 5 Dec 2026 only counted in the
build note, not raised as an issue (avo, "P-E evet", #1413 P-E: 615 stood open as noise). One Compustat or Alpaca **already
records at the same ratio** (within 1 %) up to 7 days away is one split the two sources date apart, not two:
`split_crsp_restated`, applied **once** (#661; NVDA's 2-for-1 is Compustat's 12 Sep 2001, the first planned date,
and CRSP's 17 Sep 2001, the real ex-date, and applying both made its oldest `split_factor` 1/960 where 1/480 is
right). **Which of the two days carries it is the served bars' answer** (avo, 22 Nov 2026: the real ex-date wins).
The basis changed between the two bars the jump is measured across, so a day outside that gap is not the day it
changed: there CRSP's row is the applied one and the other source's is left in `corporate_action` unapplied, named
`action_not_applied` with the reason `restated by CRSP`, and the bars between the two days come onto the right
basis. Where both days fall in the same gap the bars cannot tell them apart and no bar's basis moves either way,
so the other source's row stays the applied one. The build note `split_only_crsp: N applied as wrds/crsp ..., R the
same split another source dates within 7 days at the same ratio (M of them applied from wrds/crsp as the real
ex-date ...), ... ` carries every count. A CRSP
split with no served bar of the security on both sides within 7 days touches no served bar: counted in the note, not
named (review M6 of #382: build 4 named 1,056 with no way to tell the two apart). **Alpaca is the tester**: its
bars write `alpaca_close_differs` and `adjustment_differs` issues, compared in every serving build, so a session is
checked again once Compustat's update brings it.

**The universe** (`rcdata/build/prices/universe.py`, the one place that rule lives; avo, 4 Nov 2026). What the
store keeps, and what the daily fetches ask for, is **today's universe**: the spine's `my_universe` table when it
has one (avo's own list, 7,363 tickers, which the spine's build resolves from its rule files and his by-hand
additions and removals), and until that table exists the rule itself — the `universe.STOCK_TIERS` names (Tier A,
listed on Nasdaq, NYSE or Cboe, and Tier D, no exchange in the SEC file) of a `universe.STOCK_TYPES` type (ordinary
shares, ADRs, REITs, MLPs; 5,349 on 4 Nov 2026) and the spine's ETFs with `aum` at or over
`universe.ETF_MIN_AUM` = 100 million (2,071; leveraged and inverse funds in, ETNs, closed-end funds and an unknown
AUM out). A SPAC, warrant, unit, right, preferred or closed-end fund is out, and so are a BDC, a royalty trust, a
non-SEC bank (each of them an operating type the identity master keeps, but not one the store keeps) and a Tier A
name with no type yet. Tier B (a listed excluded type) and Tier C (over the counter) are out whatever the type
says. One part of avo's approved rule is **not** in this module: he keeps an ETF whose AUM is unknown when its
20-day average daily dollar volume is at or over 10 million, and that branch is the `my_universe` build's
(`spine/my_universe.py`, #417), which reads the volume from Compustat's **raw** `comp.secd` Parquet
(`spine/etf.adv_usd_20d`, #421), not from this store: a store cut to the universe holds no bar of a fund outside it,
so a new fund could never earn a volume here (review M4 of #382, avo's decision B of 5 Nov 2026). **Nothing
delisted is in it**, because the list is read from the live spine. Kept beside it
(`universe.kept_beside`): the benchmarks (SPY, DIA, QQQ), the rotation ETFs and the stock watch list, which the
boards read from the store, and the other listed classes of a universe issuer that the SEC covers name
(`cover_classes`, Berkshire's A shares). The serving build turns that list into the `_universe` table before
anything else and filters Alpaca's, Compustat's and CRSP's rows through it, so nothing outside it is written. A
universe ETF the spine cannot route to Compustat (no `security` row, or one without a `gvkey`) is found by the ticker
its Compustat series carries on that series' newest priced day, if that day is within
`universe.ETF_TIC_RECENT_DAYS` (14) of Compustat's newest one; a series the spine holds under another ticker stays
out, and a stock is never linked this way (review M3 of #382: Alpaca serves no bar, so such a fund had none). **One
series per ticker** is stored, the one priced most recently, then the larger dollar volume; more than one is the
`universe_etf_ticker_shared` issue (review D1 of #420). A fund is a ticker of the spine's `etf` table or one
`my_universe` holds as an `etf`, and tickers compare upper case with `-` for `.` (D5, NIT 2). The
whole-tier rule it replaced (`DEFAULT_TIERS = ("A", "B")`, 7,670 names, avo 30 Oct 2026) carried every SPAC,
warrant, preferred and untyped name with it and still missed the funds the spine's `security` table does not hold.
The acceptance "Tier A sessions complete >= 99%" is the bars
dataset's coverage: Tier A names with a bar on the asked session over the Tier A names asked, against that real
count; Tier B's own coverage is reported beside it and is not part of the acceptance, because an OTC or fund name
may have no Alpaca bar.

**Survivorship bias: the store is biased on purpose, and it is reversible (#441).** Because the universe is read
from the live spine, the store holds no row of a company that delisted in the past. avo was told and accepted it on
5 Nov 2026 ("Bu senin tercihin ise sorun yok"), so this is a property of the store, not a bug to fix.

- **Harmless for everything the boards show:** the history of today's names, co-movement and relatedness between
  today's names, the charts. The missing names are not part of the question those answer.
- **Harmful and silent for anything measuring the past:** a backtest, AG-score validation, a forecast-ledger hit
  rate. The bad outcomes of companies that died are absent, so a number computed from this store comes out better
  than reality, with nothing warning about it.
- **The delisted history is already on disk**, because the filter is applied only in the serving build
  (`_universe`, `rcdata/build/prices/serving.py`) and **the WRDS fetch has no universe filter at all**:
  `crsp.dsf_v2` is asked with a date range alone (every share type), `comp.secd` by exchange — today's code or any
  dated `comp.sec_idhist` EXCHG period, so a name that was once listed is still fetched — and CRSP's delisting
  table `crsp_a_stock.stkdelists` whole (`rcdata/build/prices/wrds_history.py`, `TABLES`). All of it is under
  `parquet/wrds/prices/<table>/`.
- **Since #1219 there is a served layer for it:** `delisted.duckdb`, its own serving kind, built from that same
  Parquet (avo, 20 Nov 2026: "Delistedler icin ayri katman."). See "The delisted serving layer" below. It is the
  answer to "when it matters": read it, union it with `price_bar_daily` **deliberately** in the study's own query,
  and say in the issue or doc that the measurement used it.
- **Never widen the served universe for a one-off measurement** — no WRDS call and no change to the served store is
  needed, and a widened store would change what every board reads.

**A request's own scope (#265).** A queued request carries what it asks for, so a fill does not mean editing the
code: `{"tiers": ["A", "B"], "names": ["KO"], "include": ["anchors"], "mode": "backfill", "from": ..., "to": ...}`.
A request that names nothing is the daily run: today's universe, the benchmarks and rotation ETFs, the stock watch
list and the Tier A issuers' other listed classes. A request that names `tiers` keeps the tier reading, because
that is what it asked for. **A request that names something gets only what it names**
(avo's Karar 82, 30 Oct 2026): its `tiers`, its `names` (a name the spine does not hold is asked under
`sym:<ticker>`), and whichever of the three groups it lists in `include` — `anchors` (the benchmarks and the
rotation ETFs), `watchlist`, `cover_classes`. So `tiers=["B"]` is 2,015 names, not 2,015 plus every Tier A
issuer's other class plus about 70 ETFs. A narrowed run leaves `coverage` empty on its check row and says so in a
note, because the acceptance is read off that number and a one-name fill is not the universe's share. `rcdata.build.base.parse_scope` is the one reader of it and
`RunContext.scope` is how a dataset sees it; the Fetch route (`POST /api/build/request/<dataset>`) takes the same
keys from its JSON body or query string. Three datasets narrow their fetch to it today: `alpaca/bars` (tiers and
names), `yfinance/float` and `tradingview/float` (a name list; otherwise the scope's Tier A names, because a fund has
no float). Every other dataset asks its names elsewhere (the SEC's daily index, a whole-market file, a calendar
day) and records `scope ignored: ...` on its check row rather than fetching something else;
`rcdata/tests/test_build_scope.py` names each one with the reason.

**The security id** (`rcdata/build/prices/__init__.py`, `security_id`): `<gvkey>:<iid>` when the spine links the name
to Compustat, else `figi:<composite FIGI>`, else `cik:<CIK>:<TICKER>`, else `sym:<TICKER>`; a WRDS bar with no spine
row keeps `<gvkey>:<iid>`. A CRSP PERMNO takes, with no CCM link, the spine security of its CUSIP (CRSP's 8 characters against the spine's first 8), else of its ticker on CRSP's last day when no other PERMNO had it, else the Compustat `<gvkey>:<iid>` of its CUSIP, else `permno:<PERMNO>` (`wrds_history.PERMNO_LINK`, with its measured coverage). A source row stores its provider's facts and the
id of its fetch day; the build resolves each row against the live spine on (ticker, CIK), so a spine change re-keys
the history at the next build without a refetch.

**Bars.** A bar is keyed on the New York session date (`core/calendar.py`; Alpaca stamps a daily bar at midnight New
York, in UTC), and only a complete session is stored (16:30 New York or later). A row that is no session, outside the
calendar's years, outside the asked window or fetched before its session was complete is a run issue, not a row. The
re-read keeps every changed open, high, low, close or volume of a stored bar as a revision (`price_revision`). A
Compustat row with no price (`prccd` NULL; homesrv held 1,128 such rows dated after the newest session, 5 Nov 2026) is
no bar, no newest day and no revision when it later gets a price or goes. Bars are stored **nominal**; the factors are
applied on read.

**Served tables** (`prices` serving schema version `1`). Periods are `valid_from` inclusive, `valid_to` exclusive.

| Table | Rows |
|---|---|
| `price_bar_daily` | one nominal bar per security and session (key `security_id`, `session_date`): Compustat's (only USD rows), never CRSP's and never Alpaca's, and the S&P 500 level from the market store's Cboe Parquet (`index:SPX`); `shares_outstanding` is a WRDS bar's own (`cshoc`); `vwap` and `trade_count` stay empty, as Compustat has neither (avo 21 Dec 2026, #1413 P-G: the columns are kept), and `cik` is filled on Yahoo rows only |
| `corporate_action` | Alpaca's actions of the store's securities (resolved to the security that traded under the action's symbol nearest its date, else the spine's ticker) and Compustat's splits (`comp.sec_split`, else an `ajexdi` change) and dividends (the `comp.secd` row's, else `comp.sec_divid`'s) where Alpaca has none of that kind that day; CRSP's `dlycumfacpr` splits are a cross-check and are applied, as source `wrds/crsp`, only where neither source has the split and the served close jumps 1.9 times or more across it (#661); an Alpaca split of 2.5 times or more stands on the session the closes show it (#2648); `ratio` new over old shares, `amount` per share, `applied` and `not_applied_why` |
| `adj_factor` | per security, the periods between two ex-dates and their `split_factor` (the product of `1 / ratio` of every later split and stock dividend) and `tr_factor` (that, times `1 - amount / close before the ex-date` of every later cash dividend, the close at most 7 days before) |
| `shares_class` | `outstanding` per class from the SEC covers (an unlisted class keyed `class:<CIK>:<member>`, and so is an ADR issuer's count of ordinary shares) and, for a single-class issuer, every past cover's count from its company facts (source `sec/companyfacts`), `float` from TradingView (the main one) and from Yahoo (its check) |
| `security_symbol` | the symbols a security traded under and when |
| `market_cap_daily` | close times shares per security and session (the bar's own shares, else a WRDS source's of that session, else the newest cover on or before it moved over the splits between); `issuer_market_cap` sums the issuer's listed common classes, each at its newest cap at most 14 days old (a class with no bar that session still counts), by the spine's `security_type`, else Compustat's `tpci`: a preferred, note, unit, warrant or fund share keeps its own row and `market_cap` and is not in the sum, and an issuer with no common class with a cap has NULL (#2987); a Compustat class the spine lacks (BRK-A) is the issuer's of the spine classes that share its gvkey. A share count of 0 is none; an ADR has no cap until an ADS ratio is read (#711): both keep their row, `market_cap` and `shares` NULL, `shares_source` `zero_count` or `adr_no_ratio` (S18: the store narrows nothing). |
| `price_revision` | the values a later read replaced: Alpaca's re-read and the monthly WRDS refresh, with `revised_at` and `revised_by` |
| `wrds_price_diff` | the WRDS difference report, one row per comparison: CRSP against Compustat and each against Alpaca on the closes of the sessions both have, and each WRDS source's own day return (Compustat's `COMP_RETURN`, CRSP's `dlyret`) against the store's on consecutive sessions; a difference over 1 bp counts; on the `wrds/prices` Settings card |

**The bridge (D4).** Views under the old `.store/prices.duckdb` names with the old columns: `price_bars_daily`
(split-adjusted OHLC, `adj_close` total-return adjusted, both to today, `fetched_at` the build time so the old reader
applies no split a second time), `price_actions` (splits and dividends, the amount in today's share basis) and
`index_levels_daily` (`^GSPC`).

**The two big tables' key.** `price_bar_daily` and `market_cap_daily` are the only tables with a row per security
**and** session, and DuckDB holds a `PRIMARY KEY`'s index in memory for the whole `INSERT`: the scratch build of
3 Nov 2026 ran the 5 GB `memory_limit` out after 4 h 51 min writing `price_bar_daily`. With the store cut to
today's universe the index fits, so **the key stays on** (avo, 4 Nov 2026) and the measured build decides;
`RC_PRICES_NO_PRIMARY_KEY=1` writes those two without it and checks their key with one grouped query instead
(`serving.duplicate_keys`, a `duplicate_key` build issue), so a build that still does not fit needs no code change.

**A whole build in chunks (#654).** A whole build used to stage forty years of `comp.secd`, `crsp.dsf` and
`comp.sec_divid` as TEMP tables and spilled about 80 GB (homesrv, 10 Nov 2026). It now runs the WRDS history in
`RC_PRICES_CHUNKS` chunks (default 16; `1` is the old single pass): the identity (`_universe`, the PERMNO link, the
gvkey aliases) is built whole over the WRDS years read through views, then each contiguous range of security ids
stages only its own series and PERMNOs and adds its bars and WRDS actions; the market caps are built per issuer
bucket from the served tables, and the difference report and the Alpaca close check in a second pass over the chunks
(`serving.Chunked`). Every history computation is per security, so the served tables are those of the single pass;
the build note logs each pass's time and peak spill.

A CRSP ticker link (rule 3) needs, for a spine `gvkey:iid` with a CUSIP, a Compustat row of it on CRSP's last day,
and for an ETF an inception day on or before it (review M1).

**Build issues** (dataset `prices/serving`, synced after each swap): `source_never_run`, `crsp_ticker_link` (the CRSP
PERMNO linked to a spine security, no ETF, by ticker alone: one issue per security, its PERMNO named), `stock_bars_stopped` (a universe stock, by security id, with
no bar in the 30 days before the newest session, #2662), `tier_a_no_bar`
and `tier_a_no_shares` (a Tier A name **of the stored universe** with no bar, or no market cap, on the newest served
session: an untyped or excluded Tier A name is left out of the store on purpose; an ADR is `adr_no_ratio` instead: no
market cap until an ADS ratio is read, #711), `universe_etf_no_bar` (a universe
fund, a ticker of the spine's `etf` table or an `etf` of `my_universe`, with no bar on the newest served session;
key: the ticker), `universe_etf_ticker_shared` (more than one recent Compustat series carries a routeless universe
fund's ticker: one is stored, the one priced most recently, then the larger dollar volume; key: the ticker),
`etf_identity_disagrees` (a universe fund whose spine `etf` row gives a gvkey:iid while a prices path -- its spine
`security` row, its ticker series or its CUSIP alias -- claims another, or whose ticker has two spine `etf` rows with
a gvkey:iid; found only, nothing served changes, #1585), `etf_identity_unclaimed` (a universe fund whose spine `etf`
gvkey:iid no prices path claims; key: the ticker),
`price_gap_no_action` (the split-adjusted close moved by 1.9 times or more, either way, within 7
days, with no split; `price_gap_warrant` when the spine types the security a warrant or a unit, or its ticker's exchange suffix marks a warrant, right, unit or preferred; `price_gap_spike` when the close is back within three sessions; `price_gap_real_move` for a split-sized gap whose known share counts do not move by its inverse, #661), `split_only_crsp` (a split CRSP's `dlycumfacpr` records and no Compustat or Alpaca split is
within 3 days of, between two served bars at most 7 days apart, **and the served close does not jump across it**: a
CRSP factor step the served bars do not show, named and never applied; key security:session), `split_applied_crsp`
(the same candidate where the served close **does** jump 1.9 times or more across it: Compustat lacks the split and
the served history was wrong there, so it is applied from CRSP as source `wrds/crsp` -- the one CRSP row that is
served -- and stays named so the exception is visible; key security:session; #661, avo 21 Nov 2026),
`split_crsp_restated` (that candidate where Compustat or Alpaca already records the same split at the same ratio,
within 1 %, up to 7 days away: one split the two sources date apart, applied once, on the day the served bars
change basis -- CRSP's, where the other source's day is outside the gap the jump is measured across, and then that
row is held back unapplied; the other source's, where both days fall in the same gap; key security:session; #661,
NVDA's 2-for-1 of Sep 2001, avo 22 Nov 2026), `split_ratio_unexplained` (an **applied** split, reverse split or stock dividend whose ratio the served raw closes across its ex-date do not show: the move and 1/ratio 1.5 times or more apart, between two served bars at most 7 days apart with no second split between them. Named only: nothing is dropped and no factor changes; key security:session; #1333 drafts P-D and P-E),
`split_traded_other_day` (a split of 2.5 times or more with an ex-date since 22 Dec 2025 that the raw closes show on
another session within 30 days: an Alpaca row is applied from that session, its `ex_date` the traded day, another
source's is left as recorded; one no close shows is held back unapplied, named `action_not_applied`,
as is Alpaca's second row of one split on one day, also with a rounded ratio (within 1 %, #2717); key security:recorded ex-date; `prices/split_days.py`, #2648, avo 23 Dec 2026), `adjustment_differs` (the store's total-return day return more than 1 bp from Alpaca's own, or
more than half a cent on each of Alpaca's cent-rounded adjusted closes, the exact bound, where that is larger: about
1.5 bp at $70, 5 bp at $20, 50 bp at $2, so below a few dollars of adjusted close a dividend-sized gap hides in it;
checked on every served bar Alpaca, the tester, has a bar for), `alpaca_close_differs` (the tester: a Compustat or CRSP
close more than 1 bp and half a cent from Alpaca's close of the session; key security:session:source),
`dividend_not_applied` (one that went ex on or before its security's first served bar adjusts no served bar:
counted in the build note, not named; review D6 of #420; or an Alpaca cash dividend dated twice whose close does not
show it on this ex-date and the same amount stands on another within 14 days, #2483; an Alpaca cash dividend Alpaca
itself replaced, withdrew or repeated is held back too, judged by Compustat's total of the day, and only counted in the build
note, #3236: `serving._withdrawn_dividends`), `action_not_applied` (a
spin-off, unit split or
rights distribution), `cover_class_unmapped`,
`cover_adr_ordinary` (an ADR's issuer's cover counts ordinary shares, not ADSs: kept under `class:`, no cap from it),
`float_above_outstanding` (TradingView's float over 1.05 times the shares outstanding),
`duplicate_key` (a table written without its `PRIMARY KEY` holds a key value twice; key table:value),
`float_sources_disagree` and `shares_disagree_yahoo` (the two comparisons with Yahoo's float and `sharesOutstanding`:
ended 28 Dec 2026 with that read, kept as kinds so the open ones close). Run issues of
the sources: `not_a_session`, `symbol_refused`, `action_undated`, `no_inline_xbrl`, `submissions_missing`,
`filing_not_in_submissions`, `instance_unreadable`, `wrds_column_empty` (a WRDS answer with rows and none of a
column the store needs, keyed `<table>.<column> <year>`; not asked of a year before its first session has ended, and
closed when a later answer has the column), `wrds_no_access` (a CRSP library the WRDS login cannot read, keyed by the schema: missing
from `information_schema.columns`, lacking a column a query names, or refused with `InsufficientPrivilege`; CRSP is
skipped for the run and the history is Compustat's alone). Before any data query `wrds/prices` asks
`information_schema.columns` once and fails the run when a Compustat table or a Compustat column a query names is
missing.

**Attended (WRDS).** `wrds/prices` runs on the spine's WRDS worker (`RC_WRDS_PYTHON`, `WRDS_USERNAME`) from the CLI
only: `python -m revenuechaser.rcdata.build backfill wrds/prices`. One query per table and year; a backfill asks the
two snapshot tables, then the years newest first, skips a year partition that exists with no query (a `comp.secd`
year asked with an older query, the exchange filter or the columns before, is asked again; its old answer is renamed
`.superseded-<run id>`, never deleted); the whole history is about 130 queries, asked in one session (WRDS publishes no query
quota, so `wrds` has no day cap; a run that hits one anyway keeps and serves the years it has). The daily run asks
the last two years again and keeps every bar value it replaces as a revision; the year before the current one only
once its partition is 28 days old, when it is missing, and every day of January (#1413 P-B,
`OLDER_YEAR_REFRESH_DAYS`). The long history run is Phase 8, after
PR 21. `backfill wrds/prices --dry-run` prints each query it would ask (why, expected rows), the query count and the
expected rows, with no login. Every query names its columns (no `SELECT *`).

**Reading it.** `rcdata.read.security_ids(tickers)`, `rcdata.read.bars(security_ids, start, end, basis)` (`nominal`,
`split`: today's share basis, `total_return`: the cash dividends taken out too; each row says its basis and factors),
`rcdata.read.actions(...)`, `rcdata.read.shares(..., measure)`, `rcdata.read.market_cap(...)`, and
`rcdata.read.latest_market(tickers)`: per ticker its newest nominal close and market cap (the class's own and the
issuer's sum over its listed common classes), each only when it is at most 14 days before the store's newest session. The
spine universe takes its market cap and price from it (`core/universe.py`): the issuer's cap for a company, as
Yahoo's was, a fund's own (one trust's CIK files many funds), and the old `equity_universe` value by ticker where the
prices store has none.

**The price boards' reads (G3: PR 8, 9, 11).** By ticker, each name's bars under every symbol its security traded as
(`security_symbol`, the current symbol the name): `rcdata.read.ticker_bars(tickers, start, end, basis)` (a frame),
`last_sessions`, `first_sessions`, `newest_session`, `changed_at` (the newest `fetched_at` of the names' bars and actions),
`bar_sessions` and `bar_facts` (first and last session, the sessions, and the flat-close candidates, where an ex-date
counts as a move). `peak_facts(tickers, session)` is the Lifecycle board's read (#65): one aggregate over every stored bar up
to `session` with the highest close, the lowest close after it, the averages and the year's high, on the `split` basis; a one-day
print far from both neighbours and the shares before a hole of more than 90 days do not count. **Co-movement** and the Relatedness peer market cluster `total_return` closes over two years back
from the store's newest session (`module_comovement/ohlc.py`; method 3). **Sector Rotation** and **Money Flow** read
`split` closes and volumes, and the 11 macro series from `market_series` by `(series_id, source)` (FRED's yields and
oil, Cboe's VVIX, Yahoo's MOVE and wheat; `core/rotation_reference.py`; Yahoo's AUD/JPY, copper and gold are the Welcome risk score's, #1820), so a Fetch asks no provider for them; the
range backfill stays ETF-only. **Asymmetric Growth** scores its momentum from `split` bars up to SPY's newest session
(`SELECTION_VERSION` 8, after G6's 7); its freeze anchor still asks D01 until the ledger moves (G4). Until the history run (Run H)
the store holds only the bars from the prices layer's deploy day on, so a two-year window or a 52-week high is short
and the boards say so (too few sessions, momentum unknown) rather than reading the empty old D01. On a day without a
trade (`volume` 0) Compustat's high and low are the ask and the bid; the table keeps them, and `ticker_bars` and
`core/prices.py` `daily_bars` give the close for both (`read.traded_range`, #3009).

### The delisted serving layer (`delisted.duckdb`, #1219)

avo, 20 Nov 2026: **"Delistedler icin ayri katman."** The prices store holds today's universe and nothing else, so
anything measuring the past reads a survivorship-biased history (the note above, #441). This kind is the layer that
answers it, in a **file of its own**: nothing is merged into `price_bar_daily`, because a widened served universe
would change what every board reads. A study unions the two deliberately, in its own query.

**One dataset, `delisted/serving`** (`rcdata/build/delisted/serving.py`). It **fetches nothing**: it reads the
Parquet the `wrds/prices` fetch already wrote — `crsp.dsf_v2` (every share type, asked by date range alone),
`crsp_a_stock.stkdelists` (whole) and `comp.secd` (the CUSIP link only), all under `parquet/wrds/prices/<table>/`.
No new provider call and no new WRDS login. **Attended**, like the WRDS datasets: never due on its own, one backfill
from the Parquet on disk and then with their monthly run
(`python -m revenuechaser.rcdata.build backfill delisted/serving`).

**Keyed on PERMNO.** Every row's `security_id` is `permno:<PERMNO>` — never a ticker, and never a live security id.
A dead company's ticker and a live one's are **two securities** (ticker reuse), so no reader may join on ticker
alone: `delisted_security_symbol` carries each ticker with the session range it was in use, and
`delisted_security` carries the Compustat `gvkey`/`iid` (its newest header CUSIP against a `comp.secd` CUSIP) and
the CIK where the live spine holds that `gvkey:iid`. Identity stays out of `my_universe`.

**Served tables** (`delisted` serving schema version `2`). The history starts at `HISTORY_FROM`, the fetch's own
start (1983-12-30), which is avo's default to change.

| Table | Rows |
|---|---|
| `delisted_security` | one row per delisted PERMNO (key `security_id`): its newest CRSP delisting (date, price, return, and why: `delisting_code`, CRSP's raw `<delactiontype>/<delreasontype>`, and `delisting_reason`, a label derived from it, #1293), its `gvkey`/`iid`, CIK and header CUSIP where the link exists, its last ticker, and the first and last priced session and session count its bars span |
| `delisted_security_symbol` | the tickers it traded under, each with the contiguous session range it was in use (`valid_from`..`valid_to`, **both inclusive**; a dead security has no open-ended range, unlike `security_symbol`). A ticker it held, lost and held again is two rows |
| `delisted_price_bar_daily` | **the columns of `price_bar_daily`**, nominal, from `crsp.dsf_v2`: a negative `dlyprc` read `abs` (CRSP's bid/ask midpoint), `shares_outstanding` from `shrout` in thousands, `cik` always NULL |
| `delisted_corporate_action` | **the columns of `corporate_action`**: the splits CRSP's cumulative price factor records (`dlycumfacpr`, ratio new over old shares, compared only within one answer) and the ordinary cash dividends (`dlyorddivamt`) |

**Append-only**, so the ordinary shrink guard (`serving.MAX_SHRINK`) is the whole rule and **no table of this kind is
ever in `SHRINKS_BY_CHOICE`**: a shrink is a build from a partial Parquet tree and refuses the swap. Its own serving
version, its own `prev` file and its own backup step, so a bad `delisted` build cannot touch live prices. No
`PRIMARY KEY` is written (the bars are a row per security and session, and DuckDB holds a key's index in memory for
the whole insert); a repeated key fails the build instead.

**Read** through `rcdata.read.delisted_securities` / `delisted_symbols` / `delisted_bars` / `delisted_actions`, and
through the needs layer as `market.delisted_security` and `market.delisted_price_bar` (`fill="never"`), so its
readers are visible in the registry and on Settings. **No live board reads it**: the measuring paths only — the
forecast-ledger hit rate, AG-score validation, a later backtest, and a survivorship note on a historical statistic.
Both needs have **no day column**: this is a history and deliberately behind (the CRSP subscription ends at
`wrds_history.CRSP_LAST_YEAR` and the build is monthly), so it is present or absent, never stale.

**Adding a serving kind touches nine registries**, found the hard way while adding this one, every one of them
held to `serving.KINDS` by a test: `rcdata/serving_versions.py` (the version), `rcdata/build/__init__.py`
(`DATASETS`), `rcdata/scaffold.py` (`SCHEMA_OF_KIND`, so an empty file can be created), `rcdata/ops.py`
(`FILE_KINDS`, the file's own switch), `rcdata/needs/screen.py` (the dataset card, `FILES`, `NO_TIER_WORDS` and a
`WRITTEN_COLUMN` per served table), `module_settings/needs_tab.py` (`SERVED_FILES`),
`module_settings/control.py` (`FILE_COLORS`, indexed for every key of `screen.FILES`),
`module_welcome/build.py` (`FILE_LABELS`), and this document. Backup, restore and the build-state route read
`serving.KINDS` themselves and need nothing.

**Not here yet.** CRSP's own day return
(`dlyret`) is on disk but not served, because the bar table is exactly `price_bar_daily`'s columns. Share type is
not fetched, so this layer cannot yet tell a dead stock from a dead fund (avo's default was "stocks first, funds
later"); every delisted PERMNO is served and the reader cuts on its own. Fundamentals for dead names are later too.

### The ownership store (`ownership.duckdb`, PR 16)

The fourth serving kind: who is short a name, who fails to deliver it, who holds it at quarter end and who trades it
from inside. Built by the same builder, swapped the same way, read only through `rcdata.read`; it reads the spine and
never writes it. Nothing here writes `raw.duckdb`: the old 13F, short and insider tables stay until the boards move
(G9) and the old writers retire (G10).

| Dataset | Cadence | Source | Served table |
|---|---|---|---|
| `finra/short_interest` | daily | FINRA's consolidated short interest API (keyless), one settlement date at a time, pages of 5,000 rows checked against `record-total` | `finra_short_interest` |
| `regsho/threshold` | daily | Nasdaq's `nasdaqth<day>.txt` and NYSE's threshold download (NYSE, NYSE American, NYSE Arca); a day with no list is a 404 or, at Nasdaq, a redirect to its not-found page | `regsho_threshold` |
| `ibkr/shortable` | daily | IBKR's public short-stock file (`usa.txt`, FTP, no account): borrow fee, rebate, shares available | `ibkr_shortable` |
| `sec/ftd` | daily | The SEC's fails-to-deliver halves (`cnsfails<YYYYMM><a/b>.zip`) | `sec_ftd` |
| `sec/13f` | daily | The SEC's Form 13F data sets (the first fill), then 13F-HR and 13F-HR/A through the EDGAR daily index | `sec13f_filings` (holdings stay in Parquet) |
| `sec/13f_sets_listed` | daily (asks only while a set is awaited) | The SEC's Form 13F data-set page: which sets are published, read once a day from the day after a filing deadline until a listed set covers it (#732); nothing is downloaded | `sec13f_data_sets` |
| `sec/form4` | daily | The SEC's Insider Transactions data sets (the first fill), then Form 4 and 4/A through the EDGAR daily index | `insider_transactions` |
| `sec/13dg` | daily | Schedules 13D and 13G, old (`SC 13G`) and new (`SCHEDULE 13G`, XML since 2024-12-18) names | `beneficial_ownership` |
| `sec/13f_list` | weekly (a held quarter is not asked again) | The SEC's Official List of Section 13(f) Securities, one text file per quarter since 2020 Q1 (`13flist<yyyy>q<n>.txt`, fixed width; a `*D*` row was deleted), typed to `parquet/sec/13f_list/part-0.parquet` (#926) | none: `ownership/serve` reads the Parquet for the `cusip_not_listed` issue and to tell a share that became reportable from a buy (#2664) |
| `sec/nport` | monthly, newest listed quarter only (a held set is not asked again) | The SEC's Form N-PORT data sets (`<yyyy>q<n>_nport.zip`, about 440 MB, streamed to disk): every fund's series and holdings, typed to `parquet/sec/nport/quarter=<set>/` (`fund.parquet`, `holdings.parquet`) (#354). **What the one held quarter says about the ETF set (#354 C6, measured 21 Nov 2026, read-only, 3.6 s):** the ETF review's five rules together (`my_universe`; equity ≥ 80 % of net assets; not leveraged/inverse, option-income, fund-of-funds or money-market; ≤ 250 lines with one sector ≥ half the equity weight, or ≤ 60 equity names; `adv_usd_20d` ≥ 25 M) pass **133** of 2,857 universe ETFs — 204 at a 10 M floor, 89 at 50 M, 59 at 100 M — with ADV the binding rule (383 removed alone), narrowness next (204) and the structure rule removing 5. Counted **under a GICS reading** of the sector rule, the review naming Morningstar sectors we do not hold; the review's "150 to 300" was an estimate and is superseded. 444 universe ETFs have no report in 2026q3 and so fail by absence (SPY, QQQ, DIA, MDY among them, as unit trusts with no `series_id`). Only 2026q3 is held, so the set's quarter-to-quarter churn is unmeasured (#354 C7). **D3 is set and it asks Unusual Whales for nothing (avo, 22 Nov 2026):** a fund with no issuer file is read from this Parquet and the older quarters are downloaded too (#354 C7), so the counts above select nothing and stay a measurement, and `RC_ETF_HOLDINGS_SWEEP` stays off for good (removing its code belongs to the UW migration, #1283). The 28 funds UW served are read from TickerInside instead (#1365), and behind that a fund whose daily list is missing falls back to its newest N-PORT report (`read.etf_holdings` → `etf_holdings_nport`, #354 C5), so the reading order is the fund's own issuer file, then TickerInside's file for it, then this Parquet | `etf_holdings_nport` (the spine ETFs' newest report, long-equity positions whose CUSIP is a spine ticker), `etf_holdings_nport_history` (every typed quarter, every long-equity holding, #1441) |
| `house/ptr` | daily (at most 150 reports a run) | The House Clerk's year index (`<year>FD.zip`) and each electronic Periodic Transaction Report (`ptr-pdfs/<year>/<DocID>.pdf`), read with `pdftotext -layout`; the parser is adapted from anabolic-capital/congress-trades (MIT); paper filings are listed, never asked (#1616) | `house_ptr` |
| `senate/ptr` | daily (at most 150 reports a run) | The Senate's eFD search (PTRs filed in the year, 100 a page) and each electronic report's HTML table, through the isolated VPN proxy (`RC_SENATE_PROXY`, the agreement accepted per session); the parser is adapted from anabolic-capital/congress-trades (MIT); paper reports are listed, never asked (#1616) | `senate_ptr` |
| `lda/lobbying` | daily (at most 200 pages a run) | The Senate Office of Public Records' LDA.gov API, no key: every filing of the eight newest ended quarters in posting order, 25 a page and 15 pages a minute, going on from the last full stored page. The Parquet keeps the quarterly reports, terminations and amendments; the newest filing of a registrant and client is the `effective` one. A client is named a ticker by its cleaned company name or `lobbying.ALIASES` (#1864) | `lobbying_filing` |
| `gleif/lei` | weekly | GLEIF's ISIN-to-LEI map and the Level 1 golden copy, two free keyless CC0 bulk files streamed to raw; the Parquet keeps every ISIN and, of Level 1, the LEIs the map names (#1596). A list under 90 % of the last stored one's rows is not stored (`gleif.MIN_SHARE`) |
| `sec/adv` | quarterly (a held monthly file is not asked again) | The SEC's monthly Form ADV files, one for registered advisers (`ia<date>.zip`, ~17,000) and one for exempt reporting advisers (`-exempt`, ~7,000), linked newest first from one page: per adviser its CRD, SEC and CIK numbers, name, and the Schedule D 7.B.(1) sums (any and how many hedge, PE, real estate, securitized, VC, liquidity and other funds, private gross assets, 5F(2)(c) RAUM). Each 13F filer's newest own CRD and SEC number is read from the 13F raw files on disk (every data set's `COVERPAGE`, then the EDGAR cover pages after the newest set): no 13F schema change, no extra call. Parquet `sec/adv/adviser` and `sec/adv/filer`, no served table: `ownership/serve` reads them for our institution labels (#1653) | none |
| `ownership/serve` | daily | none: derives the 13F totals from the 13F tables and the spine | the four 13F tables below |

**A filing day that is late** (`sec/13f`, `sec/form4`, `sec/13dg`; #3407): a day EDGAR was open that is not finished
although a newer day's index is there is named on the run and has one open `filing_day_open` row in `build_issues`
(key: the day), until it is read. A day without an index is asked again for 14 days (`edgar.LATE`) and then written off.

**Starts by hand.** Every ownership dataset is not due until it has built once, so the first hourly pass after a
deploy calls no source before the server thread's first runs (after a backup).

**The 13F first fill** (avo, 28 Oct 2026): `python -m revenuechaser.rcdata.build backfill sec/13f --from
2025-01-01`; the live store has since been filled from the sets back to 2013q2 (measured 23 Nov 2026: 54 quarters),
and the board shows 2019q1 on (`module_sec_13f/engine.py` `START_QUARTER`, avo 22 Nov 2026, #1442). The backfill reads the SEC's Form 13F data-set page (`RC_FORM13F_INDEX_URL`), downloads each set whose
filing window meets the range (one zip of about 100 MB per three months, kept under `raw/sec/13f_sets/`, downloaded
once and asked again on a later backfill with `If-Modified-Since`), and types its 13F-HR and 13F-HR/A into the same
day partitions the EDGAR walk writes, marking those days done up to the set's newest filing; the walk then reads the
forms only for the days after it (the hourly runs, 15 minutes each). A set the SEC publishes again reopens the days
it had filled; the days the walk finished stay the walk's. A backfill shorter than 20 weekdays (a re-walk of a few
days) reads the forms only and asks nothing of the sets. On
real data (28 Oct 2026) a set took about 30 seconds: 01jun2026-31aug2026 holds 9,900 13F-HR and 13F-HR/A with 3.8
million holdings. Filings from 2025-01-01 make Q4 2024 the first quarter served, so Q1 2025 has its flows. SEC
requests share `core/sec_throttle.py`'s bucket (9 a second) with every other SEC caller; when it cannot be used each
of the SEC processes (`sec_throttle.SEC_PROCESSES`, six) spaces itself at its share, so together they stay at 10.

**The 13F totals** (`ownership/serve`; the rules in `rcdata/build/ownership/serve.py`): per filer and report period
the amendment walk (`NEW HOLDINGS` adds, any other amendment replaces); long equity only; each CUSIP named through the
spine's dated Compustat history, then its current CUSIP (refused for a period in which Compustat gives the CUSIP to
another security), then its OpenFIGI map behind the reused-ticker guard (#236); VALUE off by 1,000 found from the 13F's own consensus prices and rescaled both ways
(alsanvolkan/RevenueChaser#208); flows and `breadth_chg` against the calendar quarter before; a quarter whose filing deadline passed before the store's
first 13F day is not served; `filing_deadline` (period end + 45 days, rolled past weekends and Washington's
Birthday) says when a quarter is complete; `exited_confidential` and `exited_no_filing` count the exits that may not
be sales.

**The institution map** (frozen since F31, avo 5 Dec 2026: the `uw/institutions` dataset and its fetch are gone; its
last snapshots stay as Parquet under `parquet/uw/institutions/` and `ownership/serve` loads them into `uw_institution` and
`uw_institution_succession` on every build, `rcdata/build/ownership/uw_frozen.py`. As it was read: #775; owner's decisions
A and B of 12 Nov 2026: UW's tags may be stored, and the read was quarterly). The key is the CIK, which `sec13f_filer_period` already carries per quarter, so an
investor-type slice of a 13F metric needs no per-ticker provider call. Each read is kept whole as its own snapshot
(`snapshot_date`), so a slice can say which snapshot it rests on. Paging is by `limit=500` and `page=N` until a
short or empty page; UW orders the list by value, so a CIK on two pages is kept once (its first row) and counted in
a `moved` build issue, and over 1% of the rows repeating fails the run rather than keeping a moved list. Successions
are read from **both** sides UW names — an institution's `succession.predecessors` and its own
`succession.succeeded_by` — because they do not cover the same pairs: on 12 Nov 2026 only two rows of the whole list
carried a `succeeded_by`, while HPS Investment Partners → BlackRock (effective 2025-09-30) was in BlackRock's
`predecessors` alone.

**Served tables** (`ownership` serving schema version `14`; 14 since #3167: `sec13f_corrected`; 13 since #1925: `via_parent_usd` in `fund_debt_holding`, debt named through a GLEIF parent; 12 since #1891: `etf_class_share` and `series_balance` in `etf_holdings_nport` and its history, `class_share` in `mf_holdings_nport`; 11 since #1925: `fund_debt_holding`; 10 since #1678: `etf_passive_ownership`; 9 since #1674 and #1679: `fund_private_holding`, `mf_holdings_nport` and `mf_ticker_ownership`; 8 since #1653 and #1448: `sec13f_filer_type` and `fund_swap_exposure`; 7 since #1447, #1449 and #1450: `sec13f_option_exposure`, `sec13f_option_holders`, `sec13f_filer_options`, `sec13f_prn_par`, `sec13f_prn_holders`, `sec13f_reported_by` and `sec13f_late_reveals`; 6 since #1441: `etf_holdings_nport_history` and long equity only in `etf_holdings_nport`; 5 since #253 and #788: split-adjusted flows,
`sec13f_type_sector`, `sec13f_type_flow`, `sec13f_filer_style` (#779), `sec13f_filer_holdings` (#928) and `etf_holdings_nport` (#354); 4 since #760: `sec13f_type_holdings`; 3 since #775:
`uw_institution` and `uw_institution_succession`; 2 since #732: the continuing-filer flows and `sec13f_filer_breaks`):

| Table | Rows |
|---|---|
| `finra_short_interest` | one per settlement date and symbol: short interest, the previous one, average daily volume, days to cover, the spine ticker |
| `regsho_threshold` | one per list day, market and symbol |
| `ibkr_shortable` | one per snapshot session and symbol: fee, rebate, shares available (`available_capped` above 10,000,000) |
| `sec_ftd` | one per settlement date, CUSIP and symbol as the SEC wrote them |
| `house_ptr` | one per transaction on a House member's PTR (owner, asset, type, dates, amount band, the spine ticker), or one `paper` / `missing` / `no_text` / `no_transaction` row per report |
| `senate_ptr` | one per transaction on a senator's PTR (owner, asset, asset type, type, date, amount band, the spine ticker), or one `paper` / `missing` / `no_transaction` row per report |
| `lobbying_filing` | one per quarterly lobbying report of LDA.gov (registrant, client, `income` of an outside firm or `expenses` of an in-house filer, posting day, `effective`, `whole` (false while the quarter's list is not read to its end), the spine ticker or none). `expenses` already hold what was paid to outside firms, so the two are never added (#1864) |
| `gleif_isin_lei` | one per ISIN of GLEIF's newest map: its LEI and that entity's legal name, status, registration status, country and category. Today's entity of the ISIN: a grouping key, and a name only where the CUSIP's period is current (#1596) |
| `sec13f_filings` | one per 13F-HR and 13F-HR/A: period, filed, amendment and its type, `confidential_omitted`, `value_scale`, `origin` (`edgar` or `set:<zip>`), status |
| `insider_transactions` | one per Form 4 transaction (or one `unparsed` / `no_transaction` row per filing) |
| `beneficial_ownership` | one per Schedule 13D/G reporting person (or one `header_only` / `unparsed` row per filing) |
| `sec13f_cusip_map` | one per CUSIP and period: its ticker and `map_source` (`compustat/owner` when Compustat's one owner of the CUSIP in the period named it, #278; `compustat/owner_dated` when that owner has no spine row and its own `tic` names it, #1562: its newest one for its whole history, #3198, else the one in force then, each unless another company carries the symbol then or later, #3149; `line_moved` for a line its company replaced, AstraZeneca's ADS until the end of 2025, whose shares are counted in the new line's units, #1749), or the refused `candidate_ticker` |
| `sec13f_filer_period` | one per filer and period: names, value, `median_ratio`, `value_factor`, `confidential_omitted` |
| `sec13f_ticker_period` | one per ticker and period: shares, value, holders, top-10 % and HHI (a filer family counts as one holder there, #925: the 13F's List of Other Included Managers guarded by the firm word, plus the sibling filers of a firm in `serve.FAMILY_FIRMS`, which is what joins two filers of one firm that name each other nowhere; a family's key is its largest filer by book), new / exited holders, buy / sell flow (the quarter before put on the quarter's share basis with the prices store's split factor at each quarter end, #253; as filed where the prices store does not place the ticker), breadth and its change, `prev_period`, `filing_deadline`. The period is the calendar quarter end; a filing's period that is not one (09-29 for the September quarter) counts in its quarter, and `sec13f_filings` keeps it as written |
| `sec13f_periods` | one per period: filers, value, value mapped, `coverage`, unmapped CUSIPs, refused value, rescaled filers |
| `sec13f_filer_breaks` | one per ticker, settled period and filer that started (`started`: no report in the quarter before) or stopped (`stopped`: none in the quarter) reporting it, with its shares; the flows leave these filers out (#732). A filer UW lists as succeeded in the quarter it stops (`uw_institution_succession`, newest snapshot), whose successor reports that quarter, is its successor in the quarter before: one filer across the hand-over, no stop and no start (#776). A row of kind `reportable` with no filer marks a quarter in which the ticker's share entered the SEC's 13(f) list, came back to it or left it while still trading: no flow is known (#2664, #2849) |
| `sec13f_type_holdings` | one per investor type, period and rank: the type's 25 largest tickers (`TYPE_TOP`) by the value its filers hold, each with its `share` (%) of the type's mapped portfolio, and one row with `ticker` NULL for the rest, so a quarter's shares add up to 100; `type_value`, `type_filers` and the `uw_institution` `snapshot_date` its types come from. `holders` and `type_filers` count filer families, so one firm counts once (#925). A type is a tag UW gives the filer's CIK in the newest snapshot (a filer can carry several), plus `all` for every filer (#760) |
| `sec13f_type_sector` | one per investor type, period and sector: the value the type's filers hold in that sector (the spine's `sector` of each ticker, today's for every quarter; `Unclassified` where the spine has none), its `share` (%) of the type's mapped portfolio, `tickers`, `filers` (filer families, one firm once, #925) and the `snapshot_date` its types come from (#788) |
| `sec13f_type_flow` | one per investor type and period: dollars `bought` and `sold` and the `net`, per filer and ticker the split-adjusted change in shares against the quarter before at the quarter's 13F price (value over shares), over the type's `filers` that reported both quarters, as the ticker flows are (#788) |
| `sec13f_filer_style` | one per filer of the newest settled quarter holding 5 or more names, over that quarter and the 7 before it: `quarters` reported, `names` and `value` now, `turnover` (median over its quarter pairs of half the summed change of each name's weight in its book), `top10_share`, and `held_share` (its value in names held every quarter it reported). Data only until the single-investor view (#928) (#779) |
| `sec13f_filer_holdings` | one per filer, period and one of its 25 largest named tickers by value (a ticker's CUSIPs summed): `shares`, `value`, `weight` in percent of the filer's whole long-equity book and `rank`; plus one row with no ticker for the rest of the book, unnamed CUSIPs included, so a quarter's weights add up to 100. One investor's holdings over time (#928) |
| `sec13f_corrected` | one per ticker, period and filer with a line the build corrected (`serve._far_rows`): `shares` and `value` of those lines as every other table counts them, `filed_shares` and `filed_value` as filed (a filer's own VALUE factor alone is no correction: `filed_value` is read with it or as it stands in the filing, whichever is nearer `value`; a value within 5 % of it is no correction and has no row), and `how`: `value`, `shares` or `swapped` (300 times or more off the CUSIP's price), `near value` or `near shares` (3 to 300 times). The board marks a filer's number that differs from the filed one, and a ticker's total when 5 % or more of it stands on such lines (#3167) |
| `sec13f_filer_type` | one per 13F filer, type and origin (#1653): UW's frozen tags of the newest `uw_institution` snapshot (`uw/frozen`) and our own labels: `hedge_fund`, `private_equity`, `venture_capital`, `real_estate_funds`, `securitized`, `liquidity` from the filer's adviser in Form ADV (`hedge_fund` only when private funds are its business: an exempt reporting adviser, or private gross assets at least half its 5F(2)(c) RAUM; avo, 6 Dec 2026), joined by the CRD on its 13F cover, else its SEC number, else the ADV `CIK#` (`sec/adv`); `public_companies` (the filer's CIK is a listed issuer in the spine, Financial Services left out) and `biotech` (10 or more names and half its newest quarter's mapped value in SIC 2834/2835/2836/8731) (`derived/13f`); `13d_filer` (a Schedule 13D on 3 or more issuers since 2021; not UW's `activist`) (`derived/13d`). `as_of` is UW's snapshot day or the build's day. The type tables read the same set, one row per filer and tag | `ownership/serve` |
| `fund_swap_exposure` | one per swap line of a registered fund in the newest typed N-PORT quarter (#1448): each series' newest report of the quarter (a set holds up to three monthly reports), USD swaps with exactly one reference (`DESC_REF_OTHER`; an index or basket stays out) that today's spine names by CUSIP, else ISIN. `notional_usd` signed, `side` the sign of the notional (positive long, negative short; right on all 571 rows of the single-stock funds whose name states a direction), `swap_kind` from the legs (`total_return`: one Other and one Floating leg; `credit_or_rate`: a Fixed leg; else `other`), `share_of_net_assets` the absolute notional over the series' net assets (the board's levered cut is 50 %, avo 4 Dec 2026). Public with a lag of about 60 days | `sec/nport` |
| `fund_private_holding` | one per private company two or more registered fund series hold in the newest N-PORT quarter that has `private.parquet` (#1674): each series' newest report of the quarter, holdings at fair-value level 3, `EC`/`EP`/`OTHER`, restricted or "PP" in the name or title, summed per `company_key` (`rcdata.private_names.company_key`: the name before its share-class or series text, without its legal form, plus a list of proven second spellings, each with its source; a new one rebuilds the table, #3023). A key that a holding of the same reports names as a spine-listed share (by CUSIP) is left out. `funds`, `value_usd` (the funds' own marks, not a price), `period_from`/`period_to` (report dates), `filed_last`, `lines`, `company_name` (the spelling with the most value) and every spelling in `issuer_names`. Read by the Value Chain board's chip |
| `fund_debt_holding` | one per listed company and N-PORT quarter (#1925), every typed quarter with `debt.parquet` (the `DEBT_SECURITY` member: maturity, coupon type, rate, default, convertible): each fund's newest report of the quarter (its series, else its registrant's CIK) ending no earlier than two months before the quarter's first day (2026q2: from 1 Feb; #3017), or up to 62 days before it when it was filed within 64 days of its date (a deadline that fell on a weekend, #3156), its long holdings with a debt row and a value other than 0, without shares (`EC` with no maturity, #3104) and mortgage-backed securities (`ABS-MBS`, a claim on a pool of loans and not the company's borrowing; the other `ABS-*` kinds stay, some mortgage pools and CLOs among them; #3018), named by the stock of the CUSIP-6 (its own, else the one of its tickers' SEC registrant, the CIK), else of the LEI (not one that GLEIF's ISINs and names and the bonds' own names give to another company, #3155), else of the issuer's one ACTIVE GLEIF ultimate parent, else direct parent (`gleif/lei` `parent.parquet`, the newest Relationship Record; an LEI that file leaves out keeps its last stored link for reports up to the day it was last in one, #3465; #1925; a parent whose LEI one ticker carries comes before one that several carry); a listed note's or preferred's ticker names only what none of these gives a stock; a share over the counter is its registrant's listed stock (HBCYF is HSBC), or with none listed the first by ticker (NSANF for Nissan, #3155), a listed name with no type stands for a registrant with no typed stock, and two share classes are one row under the first by ticker (GOOG; #3018). `funds`, `value_usd`, `via_parent_usd` (the part named through a parent), `straight_usd`, `convertible_usd`, `period_from`/`period_to`, `lines`, `issuer_names`. A vehicle with no LEI, or whose parent no spine ticker names, names no company |
| `mf_holdings_nport` | one per mutual fund series and ticker in the newest typed N-PORT quarter (#1679): each series' newest report of the quarter, not a spine ETF and not older than 9 months before the quarter's newest report, whose newest N-CEN row is not an ETF, a money market fund or a fund of funds. `kind` is `index` or `active` by N-CEN's `is_index`, `unknown` with no N-CEN row. Long equity a spine ticker holds (CUSIP, else ISIN), a security's lines summed: `shares`, `value_usd`, `pct_of_net_assets`, `lines`. **A mixed series (#1891)**, a spine ETF series whose newest N-CEN filing also lists unlisted (mutual-fund) classes, is served too (never a money market fund or a fund of funds), with `class_share` = 1 minus its ETF classes' dated shares and `shares` and `value_usd` times it (`class_share` 1 for every other series; a mixed report with no share is left out); `pct_of_net_assets` is the series' weight, the ETF table's too, never summed across the two | `sec/nport` |
| `mf_ticker_ownership` | one per ticker and `kind` (#1679): `funds`, `shares` and `value_usd` of `mf_holdings_nport` summed, `report_date` the newest report among them | `sec/nport` |
| `etf_passive_ownership` | one per ticker of TickerInside's newest ETF ownership ledger (#1678, `tickerinside/ownership`): `pct_etf`, a lower bound of the stock's shares held by the covered US ETFs (their summed shares over the SEC filing's shares outstanding), `funds` counted, `basis` (`company`: every class; `class`: that class's shares only), `as_of` the file's day. Keys that are no US ticker stay in Parquet. CC BY 4.0: a screen that shows it links tickerinside.com | `tickerinside/ownership` |
| `sec13f_option_exposure` | one per ticker, period, `put_call` (`PUT`/`CALL`) and `market_maker` (the filer's name matches `sec13f_extras.MARKET_MAKERS`): `filers`, underlying `shares` and `value` (the underlying's fair value, the filer's VALUE factor applied), `contracts_read` (lines written in contracts, read times 100). Exposure only: never a put/call ratio, a volume or a leverage, never added to the long book (#1447) |
| `sec13f_option_holders` | one per ticker, period and filer (`cik`, `filer_name`, `market_maker`): `call_shares`, `call_value`, `put_shares`, `put_value` (underlying shares and dollars, read as `sec13f_option_exposure` reads them) and `contracts_read`; from 2019q1, where the board starts (#1447) |
| `sec13f_filer_options` | one per filer, period and `put_call`: `names` and `value` of its option lines, `market_maker` (#1447) |
| `sec13f_prn_par` | one per ticker and period: the principal (`PRN`, mostly convertibles) on its issuer's debt lines, `par`, `value`, `filers`, `cusips`; the issuer is the CUSIP's first six characters when exactly one spine ticker has them. Shown beside FINRA short interest, never subtracted (#1450) |
| `sec13f_prn_holders` | one per ticker, period, filer (`cik`, `filer_name`) and note (`cusip`, `name_of_issuer`, `title_of_class`): `par` and `value`, the lines `sec13f_prn_par` sums; from 2019q1, where the board starts (#1450) |
| `sec13f_reported_by` | one per filer, period and cover-page manager (List of Other Managers Reporting for this Manager), plus one row for a `13F COMBINATION REPORT` that names none: `report_type`, `partial` (a combination report), `manager_cik`, `manager_name`. Who files, not how much (#1449) |
| `sec13f_late_reveals` | one per `NEW HOLDINGS` amendment filed after its quarter's deadline by a filer whose earlier report for the quarter omitted holdings in confidence: `filed`, `days_late`, `names`, long-equity `value`, `top_issuer` (#1450) |
| `etf_holdings_nport` | one per spine ETF (`etf.series_id`, no ETN) and position of its newest Form N-PORT report in the newest typed quarter, only positions whose CUSIP is one spine ticker's current CUSIP, long equity only (`asset_cat` `EC`, `payoff_profile` `Long`, #1441): `etf_ticker`, `ticker`, `cusip`, `balance`, `currency_value`, `pct_of_net_assets`, `asset_cat`, the report's date and accession (`sec/nport`, #354 C2). **A mixed series (#1891, ownership 12)** serves each listed ETF class's part: `balance` and `currency_value` times `etf_class_share` (the ETF's Compustat shares times close on its newest priced day at most 7 days before the report date, of the Compustat series carrying the ticker that day, over the series' N-PORT net assets, capped at 1 with one `nport_class_share_capped` issue above 1.05; 1 for a pure ETF series; 0 and no row before the class's first priced day; NULL, figures whole and one `nport_class_share_missing` issue otherwise with no such day), the raw figure in `series_balance`; `pct_of_net_assets` is the series' weight, unchanged, and is not summed with `mf_holdings_nport`'s |
| `etf_holdings_nport_history` | one per spine ETF, typed N-PORT quarter (2019q4 on) and holding of that quarter's newest report, long equity only, the lines of one security summed (`lines`; keyed by CUSIP, else ISIN, else name): `etf_ticker`, `series_id`, `quarter`, `report_date`, `filed`, `accession`, `ticker` (the spine's current CUSIP owner, NULL for a foreign or private holding), `cusip`, `isin`, `issuer_name`, `country`, `balance`, `currency_value`, `pct_of_net_assets`, `etf_class_share`, `series_balance` (a mixed series' ETF class part, as `etf_holdings_nport`, #1891). `read.etf_holdings_history` names a CUSIP through `sec13f_cusip_map` of the report's quarter first, as 13F does (`sec/nport`, #1441) |
| `uw_institution` | one per snapshot day and CIK: `name`, `short_name`, `tags` (sorted), `is_hedge_fund`, the report and filing dates, total and share value, `succeeded_by_cik` with its `succeeded_by_report_date`, and `current_holder_cik` |
| `uw_institution_succession` | one per snapshot day, predecessor CIK, successor CIK and `effective_report_date`, with both names and `origin` (`predecessors`, `succeeded_by` or `both`) |
| `sec13f_data_sets` | one per 13F data set the SEC page ever listed: `name`, `first_day`, `last_day`, `url`, `first_seen`; a period is `closed` once a listed set's window holds its filing deadline (#732) |

**The bridge (D4).** Views under the old `raw.duckdb` names: `sec13f_totals` (ticker, `entry` JSON keyed by period
with the old metric keys) and `short_interest` (one row per ticker and session: the newest FINRA short interest
published before it, a settlement date counting from the eighth business day after it because FINRA publishes it
on the seventh after the close (#252), and that session's IBKR fee, rebate and shares available; `si_float` and `total_float` are
NULL).

**Build issues** (`ownership/serve`): `spine_missing`, `cusip_owner_differs`, `cusip_unmapped_large`,
`line_replaced` (a ticker that went from two 13F holders or fewer to 50 or more while an unnamed CUSIP with the same
first word in its name lost nine in ten of about as many: a candidate for `LINE_MOVES`, only reported, #2997),
`filings_unparsed`, `value_rescaled` (the 50 filer-quarters whose VALUE rescale, by 1,000 or 1,000,000, or down by 10
or 100 (#934), moved the most dollars, keyed `cik|period`, with the median ratio and the names it rests on),
`value_row_replaced` (the 50 holdings, keyed `cik|period|cusip`, whose value lay 300 times or more from the 13F's own
price, or 3 times where the filer's own quarters beside it have its share count (#2959), and was read at that price,
#780; never above 3,000 times its filing's cover total, #932), `share_row_replaced`
(the 50 holdings, same key, whose share count and not the value was wrong by 300 times or more (3 where the filer's own
quarters or its report's total show it, #2959): read as value over price, or with the two columns swapped back, #2850) and `value_suspect`
(the 50 largest filer-quarters left as filed whose median ratio lies over 3 or under 1/3: VALUE or share counts
wrong, listed and not changed; avo, 16 Nov 2026) and `cusip_not_listed` (per period from 2020 Q1 on, keyed by the
period: the CUSIPs and dollars not on that quarter's SEC 13(f) list, `sec/13f_list`, with the largest as the example;
marked, nothing dropped, #926).

**Reading it.** `rcdata.read.holders_13f(tickers, periods)`, `periods_13f()` (both with `complete`),
`finra_short_interest(tickers, start, end)`, `shortable(tickers, session)`, `threshold_list(on)`,
`fails_to_deliver(tickers, start, end)`, `insider_transactions(tickers, start, end)` and
`beneficial_ownership(tickers, start, end)` (each with the dataset's last check as `status` and a filing's own as
`parse_status`).

**Known limits.** The IBKR file is not reachable from the cloud (no FTP egress): its format is checked by the first
server run. Cboe's threshold list is a JavaScript page and is not read. FINRA's revisions are caught for the newest two
stored settlement dates only, which every daily run fetches again (#252). A quarter's flows across a stock split are put on one share basis (#253, the table above); only a ticker the prices store does not place keeps the shares as filed. A store built before
the served-quarter rule shrinks once on its next derive (`allow_shrink`).

### Fundamentals (`fundamentals.duckdb`, PR 12)

The fifth serving kind: what each Tier A company reported, when, and in which filing. Built by the same builder,
swapped the same way, read only through `rcdata.read`. The companies are the spine's Tier A names (their CIKs,
gvkeys and GICS codes), so the spine is built first. Nothing here writes `raw.duckdb` or the old `edgar_financials`
cache; since #642 PR 6 the boards never read that cache: no layer reads as no rows, and the board says why.

| Dataset | Cadence | Source | Stages |
|---|---|---|---|
| `sec/companyfacts` | daily | `data.sec.gov/api/xbrl/companyfacts/CIK*.json`, re-read on the day the SEC daily index shows a statement filing (10-K, 10-Q, 20-F, 40-F and their amendments, and a 6-K that carries tagged figures by the stored filing list, #3435) whose accession the stored facts do not hold; a new Tier A name up to 9,000 a run. A 10-Q or 10-K the answer still lacks is looked for in its co-filers' answers (below). A report the answer lacks (a 20-F or 40-F also where it has no balance sheet line of it, #3473) is read from its own XBRL (`own_xbrl.py`, #2174, #2975; for a 40-F, a 20-F without a figure in its main document, or the newest amendment with figures of a 20-F (#3436) or 40-F (#3473) without any, and a 10-Q or 10-K no co-filer's answer holds either (#3364), the SEC's extracted `<name>_htm.xml`, fetched once beside the stored report; `own_xbrl.json` beside the company's Parquet names it) until the SEC's answer carries it, asked again every 30 days. A company the SEC has no answer of at all (404) is typed from its own 20-F or 40-F alone, each row with the stamps of that file (#3473) | `stg_sec_facts`, `stg_sec_company` |
| `sec/filings` | daily | `data.sec.gov/submissions/CIK*.json` when the daily index shows a new filing; the primary document of the newest 10-K (else 20-F) and DEF 14A, fetched once each; the list's company header (SEC SIC, state of incorporation, business address) | `stg_sec_filings`, `stg_sec_documents`, `stg_sec_segments`, `stg_sec_customers`, `stg_sec_header` |
| `alphavantage/earnings_transcripts` | daily | Alpha Vantage `EARNINGS_CALL_TRANSCRIPT`, one request per (ticker, fiscal quarter) for the quarters `earnings_report_history` says were reported in the last 400 days and that are not already on disk (`ALPHAVANTAGE_API_KEY`). The provider's day cap bounds the run, so a backfill climbs by what is left of it each day and the raw file is the resume marker; a refusal (`Note`/`Information`/`Error Message`) keeps nothing and the name is asked again. An extra key is closed once its 25 calls of the day are used and rests 24 hours after its last call or a "per day" refusal (`av_keys.ready`, marks under `raw/alphavantage/keys/`); the day counter holds only requests sent. An `EARNINGS` label that did not move is asked weekly, daily around a report. Outside the watch lists, quarters reported before a company's first price bar go last. Before its other work the run asks `EARNINGS_ESTIMATES` for every company of the universe in three rounds a week, on New York Monday, Thursday and Sunday (a company with an empty answer once in 30 days), and keeps each raw answer and one Parquet file per ask day, `parquet/alphavantage/earnings_estimates/day=<day>/part-0.parquet`, with the day in every row; the main source of `estimate_latest` (`av_estimates.serve`) | `stg_av_transcript` |
| `finnhub/earnings_calendar` | daily | Finnhub `/calendar/earnings`, the next 28 days, one request a run through the shared Finnhub pacer (`FINNHUB_API_KEY`); the report day and its hour (`bmo` / `amc` / `dmh`, stored as `pre-market` / `post-market` / `during-market`). Since #1860 (avo, 9 Dec 2026) the first source of the coming report day the Earnings Radar and Welcome calendars serve, Alpha Vantage the fallback; every daily snapshot is kept for the source measurement. Terms: personal use, no Finnhub data in this repository | `stg_finnhub_calendar` |
| `nasdaq/earnings_calendar` | daily | Nasdaq `api.nasdaq.com/api/calendar/earnings`, one request per weekday of the next 28 days with the approved browser headers; the report day and its hour. A cross-check, not served: every daily snapshot is kept for the EC02 calendar measurement (avo, 10 Dec 2026) | none |
| `alphavantage/earnings_calendar` | weekly | Alpha Vantage `EARNINGS_CALENDAR`, three months ahead, one request a run (`ALPHAVANTAGE_API_KEY`); weekly since 21 Nov 2026 (avo), a failed run still due again the next New York day | `stg_av_calendar` |
| (frozen) `uw/earnings` | never | **Removed 5 Dec 2026** (avo: "UW hic kullanilmasin. kodu da kaldir"): no dataset asks UW for fundamentals any more. The rows it fetched up to 30 Nov 2026 stay served ("kalsın", option A): `fundamentals/tables` stages `parquet/uw/earnings/` itself through `uw_frozen.stage`, never written again; last source of `earnings_reported` and of `earnings_report_history` | `stg_uw_earnings` |
| `alphavantage/earnings` | daily | Alpha Vantage `EARNINGS`, one request per company that reported within the last 10 days (an `earnings_event` row) and has no answer since; the free key's 25 a day, shared with the transcripts and the spine (`ALPHAVANTAGE_API_KEY`). Each quarter's `fiscalDateEnding`, reported EPS, estimate and surprise as served; first source of `earnings_reported` (#1643) | `stg_av_earnings` |
| `yfinance/earnings` | weekly | yfinance `get_earnings_dates`, one request per company whose answer is 30 days old or missing: report day, Yahoo's reported EPS, estimate and surprise. No period end: `fundamentals/tables` takes the quarter of `earnings_report_history` whose report day is within 3 days; second source of `earnings_reported` (#1643). Two rows of one day in one answer: the one with a reported EPS, then a fixed order (`ROW_ORDER`, #2718) | `stg_yf_earnings` |
| `yfinance/estimates` | daily | Yahoo's `earningsTrend` per company, its shortest ticker, in three rounds a week on New York Monday, Thursday and Sunday, the days of Alpha Vantage's estimates (avo, 28 Dec 2026); 5 failures in a row stop the run and the next day's run asks the rest (#2636). Each answer keeps the day every period ends when Yahoo gives it (`period_end`, in the raw file and in `payload`), because `0q` does not say which quarter it is | `stg_yf_estimates` |
| `finnhub/recommendation` | daily | Finnhub `/stock/recommendation`, one request per company whose newest answer is 30 days old or missing (its shortest ticker in Finnhub's spelling), through the shared Finnhub pacer; a run stops asking after 20 minutes and the next day's run goes on, so a whole sweep takes about five days; an answer under another symbol (`TSM` -> `2330.TW`) is taken when it is another class of the company or when the source's own profile (`/stock/profile2`, one more request) names that symbol and the company's name; a name the source refuses is asked again after 7 days; 5 outages in a row stop the run | `stg_fh_recommendation` (every snapshot) -> `recommendation_trend` |
| `yfinance/upgrades` | daily | Yahoo's dated analyst actions, a company's whole history in one request, asked again after 7 days; a run asks 1,200 companies at most (Yahoo refused the first run at its 3,515th in 378 s, 31 Dec 2026) and the next day's goes on; the first "Too Many Requests" ends the run; a symbol Yahoo does not cover (404) is an answer without rows; after 10 other failures in a row NVDA is asked too: if it answers, the names are parked for 7 days, else the run stops. Yahoo answers nothing for a company that left the market. A Parquet day holds only the rows no earlier day holds (#3449) | `stg_yf_upgrades` |
| `sec/earnings_releases` | monthly | The SEC's `submissions.zip` (1.58 GB, 31 Dec 2026), every filer's filing list in one file: the 8-K and 8-K/A rows with item 2.02 are kept, the zip is deleted (#3449). A list under 99 % of the last one's rows is refused (the swap's own limit); one download a New York day, also after a failure | `stg_sec_releases` |
| `yfinance/fx` | daily | Yahoo's daily close of `<CUR>USD=X` per currency in `fx_rates.CURRENCIES` (USD per unit), the whole history the first time, then from 7 days before the newest stored day. Since #1181 it fills the days `wrds/exrt` does not hold | `stg_yf_fx` |
| `sec/fsds` | monthly | The SEC's quarterly Financial Statement Data Sets zip, the newest quarter published | `stg_sec_fsds` |
| `wrds/fundq` | monthly | `comp.fundq`, the Tier A gvkeys, ten years | `stg_wrds_fundq`, `stg_wrds_fundq_revision` |
| `wrds/funda` | monthly | `comp.funda`, the Tier A gvkeys, ten years | `stg_wrds_funda`, `stg_wrds_funda_revision` |
| `wrds/segments` | monthly | `comp_segments_hist_daily.wrds_segmerged`, `seg_customer` and `seg_geo` (GEOSEG, #1351), five years, the newest source date per key where the table has one | `stg_wrds_segments`, `stg_wrds_customers`, `stg_wrds_seg_geo` |
| `wrds/exrt` | monthly | `comp.exrt_dly`, the whole history of `fx_rates.CURRENCIES` and USD. Every row is quoted from GBP, so USD per unit is the cross `exratd(GBP->USD) / exratd(GBP->CUR)` (#1181, step H). **The rate a non-USD filer's values are converted at wherever Compustat has the day** (`fx_rates.held_rates`; DECISIONS F3); `yfinance/fx` fills the days it lacks, which are the newest ones between two monthly snapshots. The check note counts the pairs of the newest year that agree with Yahoo within 1% | `stg_wrds_exrt_raw`, `stg_wrds_exrt` |
| `wrds/audit` | monthly | Audit Analytics' three event feeds in `audit_audit_comp`, whole: `feed39_financial_restatements`, `feed20_nt` (late-filing notices) and `feed17_director_and_officer_chan`. Only the event's own columns are asked (key, `company_fkey`, filing day and form, what happened); no person's name and no disclosure text. `company_fkey` is the CIK (measured 20 Nov 2026, #1181 step C), and the feeds run about two months behind. The flag columns are text in the snapshot; their coding was measured on the first one (20 Nov 2026: every `res_*` and `is_*` flag is 0 or 1, `action` 17 words), and `audit_flag` serves our companies' rows. The check note counts each feed's rows, keys and our companies in it | `stg_wrds_restatements`, `stg_wrds_late_filings`, `stg_wrds_officer_changes` |
| `fundamentals/tables` | daily | none: builds the served tables, the views, the peer groups and the build issues from the staging tables | the tables below |

**A builder that was down still reads what was filed meanwhile.** `sec/companyfacts` and `sec/filings` read the
SEC daily index of the last 7 days, or back to the day after their last whole run when that is longer ago (the run
writes `raw/sec/<name>/_scanned.json` at its end; without one, the day after the oldest newest read), at most 120
days back. A widened or capped window is said in the run's note.

**A joint report is read from the co-filer's facts when the company's own answer lacks it** (#2743,
`rcdata/build/fundamentals/co_filer.py`). The SEC can list a report filed by a parent and its subsidiary under the
subsidiary alone: NextEra's two 10-Qs of July and October 2026 were only in Florida Power & Light's answer. For each 10-Q and 10-K of the
last 400 days that is on the company's filing list and not in its facts, the run asks the other companies the daily
index names for the same accession, and takes the us-gaap facts of that accession only. They are taken only when they
are the company's own: at least 20 values of periods the company's own answer holds can be compared with what it had
reported itself by the report's filing day (later filings only for a period it had not reported by then; when such a
filing restated the period, the older report is refused), 60 % of them are the same number (or the report is rounded to
a larger unit than the company's earlier ones and the value is that one rounded; never for net income, equity and
minority values), so are more than half of its net income, equity and minority values together, and at least half of its
net income values alone, one of the newest period among them (compared under the other net income tag when the same tag
has none). Net income has its own rule because a partnership's equity and minority interest can be its parent's exactly:
of 437 older reports that co-filers had filed for themselves, each held against the parent's own answer cut at the
report's newest period end, 81 pass the 60 %, and of the 296 with a net income value to compare not one has the
parent's. Held against the parent's whole later answer, 9 are taken: NW Natural's reports of 2018 and Southwest Gas' of
2016 and 2017, filed before the holding company had a history of its own, which it later filed as its own; the search
does not reach back to them. Otherwise nothing is stored and a `co_filer_refused` issue says why. The facts are kept
beside the raw answer, with the co-filer's CIK (`raw/sec/companyfacts/<cik>/co_filer/`). The company's own answer wins,
fact by fact, from the company's next re-read on which it holds the report; a report the daily index lists under the
company's own CIK is asked for again each day of its first week. A row carries the read day of the answer it came from
(once the own answer holds a report, all of that report's rows carry the own read's day). A co-filer's answer that
cannot be read is passed over and asked again by the next run; a report the index of its day does not list at all gets
an issue and waits like one that was not found; a refusal by the SEC (401, 403), its answer that we ask too fast (429),
the day cap, or five failed requests, ends the search and never the run. Where such
a report restates the year or its nine months alone (DLR, AIV, SWX, SR), the fourth quarter nobody files is taken from
the two figures as they stood before that (`sec_edgar._difference`, #2973). Foreign forms are not covered (#2174).

**Every value carries its filing.** A served fact has its accession, filed date and form; a value the SEC
extraction (`core/providers/sec_edgar.py`, so a value here is the value the boards read today) keeps no provenance
for gets the newest fact of its concepts on the period end, and a value still without one is not served. Total debt
is a long-term line plus a current line, each debt line of the balance sheet read once, whichever tags the filer
uses (`LongTermDebtNoncurrent`, `LongTermDebtAndCapitalLeaseObligations` or `LongTermNotesPayable`; then `DebtCurrent`,
else the current portion plus `ShortTermBorrowings` or `CommercialPaper`; a long-term line that includes its current
portion plus the short-term line; no total without a long-term line; #239, measured on the real-data check of
2026-10-28 in PR 249; convertible notes due within the year are the current line when no other current line is
tagged, and are added beside a whole long-term line only when that line is below them, #264). When the filer
tags none of those lines at all, a second pass reads the balances it may tag instead (`SeniorNotes`,
`ConvertibleDebt`, `SecuredDebt`, `NotesPayable`, `LongTermLoansPayable`, `LinesOfCreditCurrent` and their
neighbours, `rcdata/build/fundamentals/facts.py` `FALLBACK_*`), in the same three slots. One line of each ladder
is taken, the largest positive one and never a sum (which of these tags overlap is not readable from the facts); a
zero line is passed over for a positive one of the same ladder, because a `total_debt` of 0 reads as debt-free
while a NULL does not, but it keeps its slot when a positive current line stands beside it, which is the filer
saying nothing is due beyond the year (OKTA's `ConvertibleDebtNoncurrent` 0 next to 350 m of convertible notes);
a second-pass total of 0 is never served; a current line alone is still not the whole; and the pass runs only where the first one gives nothing.
`LongTermNotesAndLoans` (ORCL's 10-Q, whose 10-K tags `LongTermNotesPayable`; #3098) goes ahead of a smaller whole
line, which is then a single issue. `NotesAndLoansPayableCurrent` is its current part where the other current lines
are smaller or missing (SWBI), instead of them and never on top, and is read beside no other line. Neither is read beside `Deposits`, because a bank tags the loans it
gave with them.
Before the next checks, two large lines of a US GAAP filer that takes no deposits are read where a small one answered
(#3371: Friedman Industries' note of 3.5 m for 105 m). A whole `LongTermDebt` more than 10 % above the total stands in
for the long-term and current lines where the difference is another debt line of the sheet, or where it is more than half
as large again; not where the difference is a discount the filer names or where it is the sum of a table of payments with
the interest in it. A larger long-term credit line is added. Neither may bring the debt above all the filer owes.
Debts of several kinds (convertible notes, secured loans, notes, a credit line: `LATER_MAIN`, `LATER_DEBT`) are added only
where the filer's own sheet proves that they stand beside each other (#3471, Lumentum 2019): they and some of its other
lines are, to the dollar, all it owes beyond the year, and no other set of them is. The nearest sheet within 400 days that
proves the same lines speaks for a day whose own does not close. Their parts due within the year are added.
The year and the quarter that ends it then have one total, the year's where both are proven (Applied Optoelectronics 2024).
A bank has no line for its whole debt, so before all of this its balance sheet is asked (#3371): the total is the sum of
its borrowing tags (`BANK_BORROWINGS`: overnight funds, repurchase agreements, Federal Home Loan Bank advances, notes,
subordinated debt) that equals, to the thousand, its liabilities less its deposits less some of its other liabilities
(`BANK_OTHER`), when only one such sum exists. Else the lines answer as for every filer. That deposits are no debt and
overnight money is, is our own choice.
A total that another debt line of the same balance sheet exceeds by more than 10 % is only a part (#2658): the filer's
own `DebtLongtermAndShorttermCombinedAmount` is then the total (GS; not where the difference is its `Deposits`, #3371), and beside a larger `NotesAndLoansPayable`,
`UnsecuredDebt` or `DebtCurrent` it stays unknown (DE), unless the report of that `LongTermDebt` and `DebtCurrent` gives a
current portion of 0: then the two are added (CTVA, #2733). A quarter's second-pass total gives way to the yearly
balance sheet (#2857): on the same day it is the year's where that is larger, and it is unknown when the newest yearly total of the last 400
days is at least twice as large (ORCL's one note issue), but not where its repayments less its new loans are that fall within 5 % (#3479: XPEL). A year's second-pass total is unknown in that case only
where a US GAAP filer's repayments, its debt turned into shares and the fall of its liabilities all leave no room for the
drop (#3318: InterGroup). A yearly total that is itself too large judges neither: a quarterly sheet of that day does (#3376: CISO). An IFRS filer's `Borrowings` holds its short-term ones, so the
larger of the two is served, never the sum (#2853). A line the pick left out (an IFRS filer's bonds or current portion)
is added, and a current portion two US GAAP lines both hold is taken out, only where the filer's own figures prove it:
`Borrowings`, the liabilities from financing, or the combined amount, with `LongTermNotesAndLoans`
as a proof of the long-term part (#3119, #3154). Last, a total above everything the filer owes on that day (its
liabilities, or its assets less its equity, the largest any report gives) counts a debt that stands under two tags once
(NEOGEN), and is unknown, never 0, in every other case (#3187: the limit of a credit line under a debt tag); the lines keep
their own fields. A total of 0 beside liabilities subject to compromise is unknown too (#3324: Wolfspeed). A year's figures that a later annual report copied from the year beside it are left out, so the earlier report
serves that year again (#3246); where another figure of that year is right, only the copied ones go (#3358). Before any of this a quarter that a filer tagged with another period's flow or the wrong sign is
replaced by the difference of its cumulative figures, or left out (#3120; with the whole table of a report that dates
three such quarters a year off, #3248: the newest figure of another report under any tag of the field takes the place), and `Revenues` gives way to the whole revenue
where the filer's figures show it is only a side line of it (#2992; before 2018 the whole stands under a sales tag,
#3392), and `Revenues` in place of the revenue from
contracts with customers from the first fiscal year in which it stands beside every one of those, a bank's gross interest income
excepted (#3213). A quarter that a later report gives anew under another tag is served from there where that figure alone
makes the four quarters the year (#3300). A 10-Q that the SEC's figures stamp as a year gives its quarter, a balance of
a day after an annual report's year is not served, and a whole balance sheet with such a day gets the year's end (#3398).
A bank's revenue is its net interest income plus its noninterest income, both from one report, and its own
total where that says the same; a small tag or a total that still holds the interest it pays is not served, and a bank
has no gross profit (`bank_revenue.py`, #3222; it reverses option B of #54). A bank is a company with an SIC code of
6000 to 6199, or with deposits of at least a tenth of its balance sheet (Goldman Sachs). The tags of
`facts.WRONG_TAGS`, which one report put on another line, are not read (#3185).
A `LineOfCredit` that never moves while the filer pays no interest is the size of the line, no debt, and is not read
(#3491: Taylor Devices).
Measured over the board's 2,131 anchor years on 13 Nov 2026: 157 years gain a total, 0 change value
and 0 are lost (#737). A tag that is a schedule or a contra item
(`FinanceLeaseLiabilityUndiscountedExcessAmount`, `DebtInstrumentCarryingAmount`, `LongTermDebtMaturities...`) is
not read, although edgartools' mapping files it under its debt lines. EPS (basic and diluted) is read too. An accession the SEC's XBRL API does not hold yet after the re-read is asked again
by the next day's run (the run's note says `pending`), so a statement reaches the served table on its filing day or
the day after, never months late (the Fundamentals review's F3).

**Preliminary quarters: none.** The Unusual Whales preliminary-quarters dataset, which served a quarter UW had
and the SEC did not, was removed on 12 Nov 2026 (#659): the assumption it rested on did not hold, UW's fundamentals being Alpha
Vantage's. `fundamental_fact` keeps its `preliminary` column and the CHECK that goes with it — they are the
table's shape, and changing it would bump the serving version and rebuild every file — but nothing writes a
preliminary row any more.

**WRDS is a check, not a served value.** Monthly on the spine's one WRDS worker (one login per builder process).
Since #1361 the datasets are not `attended`: the hourly pass runs them on their cadence, because homesrv's `life`
login gets no Duo push. The whole-history snapshot is still `whole_build_by_hand`, so a person runs
`python -m revenuechaser.rcdata.build backfill wrds/fundq wrds/funda
wrds/segments wrds/exrt wrds/audit` in a foreground terminal on the server. Each monthly `fundq` / `funda` snapshot is compared with the
one before: every value that changed for a period both hold is a `fundamental_revision` row (a restatement, or a
correction at Compustat; a new period is not one). The check notes count revenue, net income and diluted EPS that
agree with the SEC's facts (Compustat's millions times a million, within 0.5%, EPS within a cent, period ends within
7 days). `funda` is compared with the value the year's own report first gave (`first_value`), because Compustat
keeps that one where the SEC serves a later restatement or split-adjusted figure (#277; on the whole universe that
closes 3.9 points of the annual revenue gap, so it is not the whole story). Two groups are left out of the count,
because their disagreement is a definition difference and not an error (#277, measured 21 Nov 2026): **GICS sector
40** out of the revenue count only — a financial's served revenue is its tagged `Revenues`, a net figure, against
Compustat's gross `revt`, and the sector agreed on only 51.5% of its annual revenue pairs against ~86% for the rest
— and a filer whose statements are not read from us-gaap (`fundamental_company.us_gaap` False) out of all four,
since our value is then another taxonomy's total. Utilities (74.5%) and Real Estate (66.9%) are **not** left out:
they need their own Compustat item per line, which is open work, and the quarterly table stays the one to read a
plan's acceptance numbers off. The note of each
WRDS dataset's newest run is its card's WRDS difference slot on Settings (`docs/data_health.md`). Compustat segments
are served beside the annual report's inline XBRL ones, each row with its `source`; a Compustat customer's share is
its sales over the SEC's annual revenue of that year, NULL when there is none or the ratio is above 1. The first
real run (2026-10-29, PR 249) found no `srcdate` in `seg_customer`, so `wrds/segments` reads WRDS's own catalog
(`information_schema.columns`, one more query) before its tables: a
column the code can do without that WRDS lacks is not asked and the note says so, and a table in none of its
libraries, or without a column it needs, fails the run naming what WRDS has.

`wrds/firm_ratio` (WRDS's Financial Ratios Suite, `debt_at` against the SEC's total debt over total assets) was
dropped on 5 Nov 2026, avo's decision: it served no table, only that agreement note, and the same real run found no
`wrds_finratio` library for it. The SEC's own as-filed values (`sec/fsds`) are the check that stands.

**The FSDS check** (`sec/fsds`). The SEC's quarterly data sets hold every XBRL value filed in the quarter. The
Tier A companies' own values (no co-registrant, no dimension) of revenue, net income, total assets and diluted EPS
are compared with the served facts of the same period (within 0.5%, EPS within a cent); the note counts them per
field. A difference is a note to look at, not an error: the served value may come from a later filing that restated
the period.

**Starts by hand.** Every fundamentals dataset is not due until it has built once, as the spine's are, so the first
hourly pass after a deploy calls no source before the by-hand backfill.

**Served tables** (`fundamentals` serving schema version `14`):

| Table | Rows |
|---|---|
| `fundamental_company` | one per Tier A ticker: the spine's identity and GICS codes, the SEC filer's name and kind (`is_us`, `us_gaap`, non-USD units), the newest facts read and statement filed, and `submissions_as_of`, the day its filing list was last read ("no 8-K event" means something only after it, the Fundamentals review's F2); from that list's header (#645, version 3) `sic`, `sic_description`, `state_of_incorporation` (EDGAR's code) and its description, `business_state` (a US state or Canadian province) and `business_country` (ISO 3166-1 alpha-2 from EDGAR's state-or-country code, `rcdata/build/fundamentals/edgar_codes.py`) |
| `fundamental_fact` | one per company, field, period type and period end: value, unit, accession, filed, form, `derived`, `preliminary`, source; and the first-reported value of the same tag and span with its accession and filed date (`first_value`, `first_accn`, `first_filed`; #277 A2, version 3; NULL on a derived row and on a net income computed from two tags). The fields include `income_tax_expense`, `pretax_income` and `interest_expense` (#645 G1). `cost_of_revenue`, `cost_of_revenue_ex_da` and a derived `gross_profit` are left out where the cost tag is only one part of the cost of sales: more than 25 % of revenue went to operating costs the income statement does not name, in that year and the nearest other one that can be checked (not asked of an IFRS filer; `partial_cost.py`, #2989; UnitedHealth, CenterPoint, Accel); a gross profit the filer reports is never touched by this rule (one beside the revenue of another group of companies is left out by `sec_edgar._keep_one_group`, #3140). `net_income` is the part of the company's own shareholders in every period: `NetIncomeLoss`, else `ProfitLoss` less the minority owners' part, under its plain tag or else under the other tags of `sec_edgar._MINORITY_SETS`, of which the line the EPS stands on says which to take (#3035), else `ProfitLoss` alone, where that line shows the same figure, for a filer that never shows the two more than 2 % apart, for a period whose nearest neighbours on both sides that show both have them that close (#2981), and for periods newer than the last one with `NetIncomeLoss` or a part taken off (#2894); a tag that no such line proves is not taken off where the filer's two profits are equal beside it in more quarters than it explains their difference (ManpowerGroup); a period of the group's that ends within 45 days of one of the shareholders' own is left out (#3091), unless the filer's revenue or total assets stand on that end (Eastern, 30 December 2023); a filed `NetIncomeLoss` gives way where the filer's own figures contradict it together: the line its EPS stands on is `ProfitLoss`, or that less a minority part, and EPS times the share count gives it and not the filed line (Fusemachines), unless the year would no longer fit its quarters; it is `derived` then where it is that less a minority part, and a fourth quarter nobody files takes the filing of the newest figure it is computed from; Vivid Seats' shareholders' line is read from the minority owners' plain tag, where it files it since its 10-K of 2022 (#3001); the whole group's profit is `net_income_incl_minority`, and Earnings Radar R7 reads it. A share count filed in thousands or millions, or as many times too large, is put right where net income over EPS and the cover page or the filer's other periods prove it, is `derived` then, and the run's note counts them (#3000). An amount that one report gives a thousand or a million times too small or too large gives way to the other report's, or is put right and `derived` where only a report of another form has it (`wrong_unit.py`, #3092). A loss per share that a report files as a profit gets its minus back where that report's own net income over its own share count is the same number, and is `derived` then (`turned_eps.py`, #3369; TMC, Ivanhoe Electric). A tax, a profit or an operating cash flow with the wrong sign is served with the one the report's other lines prove, from another report that has it right or else turned and `derived` (`turned_lines.py`, #3354; Crown Castle, GoodRx). A quarter's flow is the newest 10-Q's figure; one that a later 10-K, 8-K or 10-Q (or an amendment of one) files as a note for the same days takes its place where only it lets the year's four filed quarters add up (to the year as it stands now first). Where both do, or a quarter is missing, it does too, unless it is doubtful: the same figure rounded, in thousands, with the other sign or as nothing, or the year to date under the quarter's dates; and where both do, unless two 10-Qs gave the first figure (`sec_edgar._corrections`, #3140); a fourth quarter nobody files is then the year less the three corrected ones. The periods a company reported before it changed between US GAAP and IFRS have the period types `annual_old_standard` and `quarterly_old_standard` (#3141, version 13; typed into a Parquet file of their own, `part-1.parquet`, which older code does not read): no board reads them, so no growth is worked out across the change |
| `filing_item` | one per filing and 8-K item (`kind` `item`). The document texts went with the cut (#858): this layer cuts nothing, `sec/forms` is the one cutter and serves them as `filing_section`. The `kind` column stays, with `item` its only value. A company that moved to a new SEC number also has its old number's filings up to the day it moved (`successor_ciks.csv` or the 8-K12B; #3099). `accepted_at` (version 12, #2825): when EDGAR accepted the filing, in UTC, from the submissions list's `acceptanceDateTime` |
| `earnings_event` | one per report: a coming one from the calendar (`confirmed` false) or one that happened (an 8-K with item 2.02, `confirmed` true, its accession kept) |
| `earnings_reported` | one per company and reported quarter: the EPS the company itself reported, with the source's consensus and surprise as served: Alpha Vantage first, then Yahoo (its report day matched to `earnings_report_history`), then the frozen UW rows (fetched up to 30 Nov 2026, never again since 5 Dec 2026) for a quarter neither has within 7 days (#1643); an EPS beyond 100,000 dollars a share, either way, is never served (Yahoo's split-scaled values and UW's +-999,999.9999 placeholders, measured 5 Dec 2026), so the quarter falls to the next source. **Not** a `fundamental_fact` row -- it has no filing behind it, and its basis is usually the company's adjusted (non-GAAP) figure, so `source` is on every row (avo, 5 Nov 2026) |
| `earnings_report_history` | one per company and fiscal quarter (version 5, #1181): the day the quarter's results were made public. The 8-K item 2.02 **release day** (`filing_item.report_date`, not its filing day) is the truth for a past quarter (#1414 G-7, 5 Dec 2026): per Compustat quarter, the release within 120 days after the quarter's end nearest Compustat's `rdq` is served as `sec/filings`, unless it lies on another quarter's `rdq` and not on this one's (a day off counts, #3418); where Compustat has no usable day, the first release, but one within 15 days after the quarter's end gives way to the first within 10 days before the quarter's own 10-Q or 10-K (`EARLY_DAYS`, `REPORT_FILING_DAYS`, #3080), unless that one is the next quarter's, and a release so given to a late quarter dates no other (#3210); with no release, `rdq` (`wrds/fundq`), unless it is more than 120 days after the quarter's end (the 10-K's day, not served). A release on the `rdq` day keeps the row Compustat's. Alpha Vantage's `reportedDate` (`alphavantage/earnings`, its `fiscalDateEnding`) for a quarter neither has within 7 days (#1649), but without a reported EPS only when a stored filing shows the report (an 8-K item 2.02 or a 6-K within 5 days of the day, or that quarter's 10-Q, 10-K, 10-QT, 10-KT, 20-F or 40-F): else it is an expected day that passed (#3308); the frozen UW report day (`uw/earnings`, no fetch since 5 Dec 2026) for a quarter none of the three has, never one on or before the quarter's own end (a placeholder). `source` on every row says which, `gvkey` the Compustat company (NULL on an SEC, Alpha Vantage or UW row). `fiscal_year` and `fiscal_quarter` (version 7, #1214) are Compustat's `fyearq` and `fqtr`, NULL on a UW row: the label Alpha Vantage asks a transcript by, which no date arithmetic produces for a company whose fiscal year does not end in December. Past dates only: a coming report is `earnings_event`. Read with `rcdata.read.earnings_report_history` |
| `earnings_transcript` | one per turn of an earnings call, in the order spoken (version 7, #1214; `alphavantage/earnings_transcripts`): `ticker`, `quarter` (the company's **fiscal** quarter, `YYYYQn`, which is how Alpha Vantage labels a call -- measured 21 Nov 2026), `seq`, `speaker`, `title`, `content`, and `provider_sentiment`, the provider's own per-turn number, kept as it came and read by nothing. **The halves are not stored apart**, because the provider sends no prepared-remarks / Q&A field: the first analyst turn is the boundary and the caller splits there (`module_earnings_radar/rules/transcript_split.py`). One request per (ticker, fiscal quarter), bounded by the provider's day cap, so coverage climbs day by day and a company without a stored call simply has none yet. Read with `rcdata.read.earnings_transcript` |
| `fiscal_calendar` | one per company (#1870; `alphavantage/earnings`): Alpha Vantage's fiscal calendar from its free `EARNINGS` answer, what premium `OVERVIEW`'s `FiscalYearEnd` and `LatestQuarter` would say: `fiscal_year_end_month` (the most common month of `annualEarnings[1..3]`), `latest_period_end`, `latest_report_date`, and `latest_label`, that quarter as Alpha Vantage labels it (`YYYYQn`, the year the fiscal year ends in), and `previous_label`, the reported quarter before it (#1872). A newest quarter that has no EPS, no such filing and no day in `earnings_report_history` is not out, so the company's newest reported quarter stands: by `earnings_report_history`, else an Alpha Vantage quarter with an EPS, else a 10-Q, 10-K, 20-F or 40-F (#3308). The transcript fetch asks calls under this label; Compustat keeps the earnings history (avo, 7 Dec 2026). Read with `rcdata.read.fiscal_calendar` |
| `audit_flag` | one per event Audit Analytics recorded for a company of ours (version 6, #1181 step C; `wrds/audit`): `kind` is `restatement`, `late_filing` (the NT forms) or `officer_change`; `event_key` the feed's own key, `person_key` the officer feed's opaque person number (never a name); `file_date` and `form` the filing; `effective_date` and `action` (Appointed, Resigned, ...) on an officer change; `period_start` and `period_end` the restated span, or the period a late filing is late for; `flags` the list of what the feed marked 1 (restatement: `accounting`, `adverse`, `clerical_error`, `fraud`, `improves`, `other`, `quarterly_only`, `sec_investigation`; officer change: `board_member`, `c_level`, `ceo`, `cfo`, `chair`, `coo`, `interim`, `president`). **A history, not a fresh flag:** the feeds end about two months before the pull, so a company's newest events are `filing_item` first. Read with `rcdata.read.audit_flags` |
| `fundamental_revision` | one per Compustat value that changed between two monthly snapshots |
| `source_difference` | one per value that is not the SEC's (version 11, #2207): Compustat's revenue, net income, diluted EPS and total debt (`source` `wrds/fundq`, `wrds/funda`) and the reported EPS a feed gave (`earnings_reported`'s `source`), each beside `sec_value`, by the agreement notes' own rule (`wrds_fund.agreement`). `reason` is the first one the stored numbers prove: `currency` (only one at least 25 % from the dollar: a EUR or CHF filer's converted values stay without a reason), `restatement` (the SEC's other version of the period), `fiscal_shift` (the period before or after), `leases` (debt with the lease liabilities, or another debt line), `split`, `per_share` (net income agrees, EPS does not), `net_income` (EPS is off by the ratio the net income is off by, which has its own row), `adjusted_eps` (two feeds give the same non-GAAP number). **NULL is a mismatch nothing explains: the list to look into.** Nothing served changes by it. Read with `rcdata.read.source_differences` (`rcdata/build/fundamentals/differences.py`) |
| `segment_revenue` | revenue by business segment, product or country (`axis`), from the annual report's inline XBRL (its newest year) and from Compustat; `report_tables` (#1048, version 4): the tables of the report, as role ids of the filing's definition linkbase (`<ticker>-<date>_def.xml`, or the schema file `<ticker>-<date>.xsd` when the filing lists no `_def.xml` and embeds its linkbases there, #1066; fetched beside the document, `rcdata/build/fundamentals/linkbase.py`), in which the row's member stands on the row's axis, NULL for a Compustat row and for a filing with no linkbase stored. `rcdata.read.segment_sets(rows, total)` (pure) gives the member sets one table declares together that sum to the revenue within 2%. `revenue_split` (version 10, #2208) labels the annual report's **product** rows, because a report tags parents beside their children and the flat list then counts revenue twice: `part` (the rows that add up to the company's revenue: sum these), `overlap` (the same money seen another way), `over` / `under` (no set adds up; the whole list misses on that side, `under` often because the report tags only some products), NULL on every other row and where that period has no revenue or its currency no rate. The two are compared in the filing's own currency (`rcdata/build/fundamentals/segment_split.py`) |
| `customer_share` | a major customer's share of revenue (or of receivables, `benchmark`), from `ConcentrationRiskPercentage1` and from Compustat |
| `estimate_latest` | the newest analyst estimates per company and period: Alpha Vantage's where its newest answer of at most 14 days has an EPS estimate for the first quarter the company has not reported yet, else Yahoo's, never both in one company, and `source` says which (`av_estimates.serve`; avo, 28 Dec 2026, #3271); named by the company's one ticker (`tables._company_ticker`; every snapshot stays in Parquet); after a new SEC number the old one's row stays only for a period the new one has none for (#3117; `recommendation_trend` too) |
| `recommendation_trend` | the analyst rating counts per company and month (strong buy, buy, hold, sell, strong sell; #1856): the newest answer of each month whose five counts are whole numbers, so a bad or empty answer replaces nothing and the months accumulate past the four the source serves. A month whose `source_as_of` lies inside it is still being restated. No value from it goes into this repository (Finnhub's terms) |
| `analyst_action` | one per company, second and firm (version 14, #3449): the grade before and after, the action, and the price target before and after, NULL where Yahoo has none. `graded_at` is UTC, `graded_on` its day in New York. `source_as_of` is the day this store first saw the row as it stands, so a row Yahoo dropped later is still here. `ticker` is NULL for a company that left and whose ticker is another company's now |
| `earnings_release` | one per company and 8-K or 8-K/A with item 2.02 (version 14, #3449), since 23 August 2004, companies that left the market included (`ticker` NULL, joined by `cik` to `delisted_security`): `accepted_at` is the second EDGAR accepted it, in UTC, `accepted_ny` the same in New York. A press release may be on the wire before its 8-K, so this is the latest moment the results were public |
| `peer_group` | each company's 10 nearest companies on the GICS ladder (sub-industry, industry, industry group, sector), the closest annual revenue first within a rung |

**Views** under the old names, with the old shapes, for the boards' move: `edgar_financials` (one row per ticker,
`annual` and `quarterly` as JSON lists of records as `sec_edgar.extract_*` writes them, the SEC's rows only),
`sec_submissions` (one row per filing, the 8-K items as one text), `earnings_calendar` (the old calendar columns; what
this layer does not have is NULL) and `estimate_snapshots` (`session_date` the day it was asked). `fundamental_quarter`
is one row per company and quarter with a column per field.

**Build issues** live in `ops.sqlite` `build_issues`, dataset `fundamentals/tables`, synced after each swap. Kinds:
`source_never_run`, `statement_older_than_120_days`, `annual_statement_older_than_400_days` (an annual-only filer,
also one that moved to IFRS and whose last us-gaap statement is years old), `no_statement`, `no_us_gaap_facts`, `fact_jumps_100x` (an annual `revenue` or `total_assets` fact at least 100 times its own neighbouring fiscal year's, either way, the newest filing of each year: a unit or tag error in the source, named and never dropped; key cik:field:fiscal_year; #1333 draft G-5) `eps_over_1000` (an EPS fact over 1,000 dollars a share, either way: a per-share figure in the wrong unit; same key) and `duplicate_key` (a served table holding more than one row for its declared key, `TABLE_KEYS`: `filing_item` cik, accession, item; `earnings_event` cik, report_date, source; `customer_share` cik, period_end, customer, source; `estimate_latest` cik, ticker, period; one finding per table, named and never dropped; key the table; #1414 G-12). Three kinds are about a ticker whose SEC number changed (#2950, `rcdata/build/fundamentals/cik_moves.py`): `cik_joined` (the filings prove both numbers are one company, so the older figures are served under the new one; key `old>new`, open until the pair is written into `rcdata/build/successor_ciks.csv`), `cik_needs_a_look` (they do not, so nothing was joined; key `old>new`, or `?>new` where the ticker changed the same day (#3383); settled by a row there, `join` empty or `no`) and `annual_figures_lost` (a ticker had annual figures before the build and has none after it; key the ticker, open while that is so). A source dataset records its
own row-level problems (`missing_key`, `fetch_failed`) under its name.

**Reading it.** `rcdata.read.statements(cik, period_type, n, fields)`, `rcdata.read.earnings_events(cik, start, end)`,
`rcdata.read.estimates(tickers)`, `rcdata.read.analyst_actions(tickers, start, end)`,
`rcdata.read.earnings_releases(ciks, start, end)`, `rcdata.read.filing_text(cik, item)`, `rcdata.read.segments(cik, axis, source)`,
`rcdata.read.customers(cik)`, `rcdata.read.peers(cik)`, `rcdata.read.recommendation(ticker)` (the newest month of its
company) and `rcdata.read.revisions(cik, since)`; for many companies
at once `rcdata.read.statements_many(ciks, annual_years, quarters)`, `rcdata.read.fundamental_companies(tickers)`,
`rcdata.read.filing_items(ciks, form, since)`, `rcdata.read.filing_texts(ciks, item)` (which since #858 reads
`filing_section`, the one cutter's table, under its old name and row shape; `filing_text` and `filing_documents`
likewise) and
`rcdata.read.customer_shares(ciks, *benchmarks)` (each source's newest period, when within 31 days of the company's newest: Compustat dates a 52-week year at the month's end, #2637) and `rcdata.read.segments_many(ciks, axis)` (a Compustat geographic
segment with one area is served under that area's member, `country:US` like the annual report's own, or
`region:<code>` for a Compustat region code; one spanning several areas keeps `GEOSEG <sid>`, #1351). Every row carries its provenance and `status`, the newest check of
the dataset its own row came from (a segment row from Compustat reads `wrds/segments`' check, one from the annual
report `sec/filings`'), or `never_checked`, or `status_unknown` when `ops.sqlite` cannot be read (#228).

**The boards on the layer (G6, build plan PR 13-15 and 20).** `core/fundamentals_layer.py` rebuilds the old
`edgar_financials` record shape from `fundamental_fact`, so a board keeps its rules and reads current rows. There is
no switch since #642 PR 6: the boards read the layer only (a failed newer check keeps the last good build), and
without `fundamentals.duckdb` or a first `sec/companyfacts` build they read no rows and `fundamentals_layer.source_state()`
says why. Relatedness and Value Chain alone still read Value Chain's `chain_filings` corpus while the layer is not
served (`fundamentals_layer.reads_layer`). Their filing text on the layer is the SEC form reader's since #858: one
cut, in `filing_section`. What each board reads there:

| Board | Reads on the layer |
|---|---|
| Fundamentals | The statements, and on each card the filing and read days (F3); the 8-K flag from `filing_item`, its checked day the newer of the filing list's read day and `sec/filings`' newest good check (F2); ROIC, gross margin and net debt on the trailing year when the quarters give one (TTM, else the fiscal year, the basis named on the card) |
| Asymmetric Growth | Growth, acceleration, margins, free cash flow, runway and dilution on three trailing years a year apart when the 10-Qs give them, else the fiscal years, one basis per card (`period_ends.basis`; review SF-4) |
| Financials | The SEC's annual statements, the newest five, and **nothing else** — Yahoo was dropped with #645 (avo 10 Nov 2026, option B), so the board makes no provider call at all and a name the fundamentals layer holds no annual year for gets **no model**, the source line saying so (`module_financials/run.NO_SEC_DATA`). A line the SEC facts do not carry stays empty, so the engines' labelled default shows; EBITDA is operating income plus depreciation; the years end on the newest year with revenue. The source line names this filer's own gaps: the tax rate when no year's tax provision over pre-tax income is believable, and the interest expense when the newest year has none (the facts carry all three concepts since #645 G1, so neither is a constant gap; a bank's P/E model reads neither, so it has none). The company name is the SEC entity name, else the spine's row, else the ticker. The price, market cap, shares and beta come from the prices store (`module_financials/market_inputs.py`: the newest close, at most 14 days before today like the rate, its session named on the card and in the source line; the issuer's market cap, a fund's or a trust's its own; the cap over the price as the class-equivalent shares, only when both are of one session; and a 5-year monthly beta of split-adjusted price returns on `index:SPX`, at least 36 months) and nothing stands in for one it does not give — the source line names it as not stored. The enterprise value is the store's bridge (market cap plus total debt minus cash of the newest stored fiscal year), the same one the peers use since #286, so target and comps are on one basis; the peers' EBITDA is operating income plus depreciation and the basis line names the derivation and the shares' side. The risk-free rate is `market_series` DGS10, at most 14 days old. Quick Remarks is the shared `ticker_scores` card alone; a name no Asymmetric Growth Fetch has scored gets an empty section |
| Relatedness | The newest annual report text `sec/filings` serves (Value Chain's splitter and cap, so the same filing gives the same input hash) and the layer's CIK; a profile's cache key and the payload carry the filing it was read from (CIK, accession, form, filed) |
| Value Chain | The newest annual report's business section the SEC form reader serves (`sec/forms`, `filing_section`; `read.form_business`, #841), which is both the corpus its edges are read out of and the filing list the board shows - on the layer the board cuts nothing of its own and no longer reads `sec/filings`' `filing_item`. Plus the annual report's XBRL major customers (`customer_share`, share of revenue): a customer the alias list names is a `customer` edge with its share, or without one when the only share is of a part of the revenue (#3086); a sentence that states the same customer keeps its text and gains the share; an anonymised customer is no edge |

The trailing year (`core/trailing_year.py`) is the fiscal year plus the newest year to date minus the same months a
year earlier, each flow all or nothing, the balance sheet the quarter's.

### The options data (`options.duckdb`, G8)

The sixth serving kind (build plan PR 18): SPX and the option watch list (D2), the screener set of every reporting
name, and the earnings set of the evening. Built by the same builder, swapped the same way, read only through
`rcdata.read`. The tables (`rcdata/build/options/tables.py`; every one carries the provenance `source`,
`source_as_of`, `fetched_at`, `run_id`, `observed`, and the per-strike, per-expiry and print tables a `set_name`,
`list` or `earnings`, and `big` in the print table, that is part of their key):

| Table | Key | Holds |
|---|---|---|
| `option_eod` | session date, option symbol | The chain at the close: every contract of SPX and the list names, and of the earnings set's names on their evenings (the 12 expiries with the most open interest 1 to 365 days out, no greeks; avo's F2, 18 Nov 2026), its quotes, IV, greeks, open interest and its change, volume by side, charm and vanna; the last 30 sessions (the Parquet keeps every one). `cross_volume` is a spec field UW has not sent yet (NULL on all 19,774 rows of the first real run, 2026-10-28) |
| `option_strike` | session date, ticker, set, strike | Spot exposures by strike (the four greeks for calls and puts by OI, volume, bid and ask) and the greek exposure by strike |
| `option_expiry` | session date, ticker, set, expiry | Contracts, open interest and volume per expiry, greek exposure by expiry, the day's flow per expiry, the IV term structure |
| `option_daily` | session date, ticker | The GEX levels, the day's option volume and premium, IV rank, and the chain's size |
| `option_print` | session date, ticker, set, print id | The last 50 prints of the session, with `tags`, `nbbo_bid`/`nbbo_ask`, the side volumes, `multi_vol`, `upstream_condition_detail` and `report_flags`; `side` (`ask`, `bid` or `mid`: UW's side tag, else the side of the quote's midpoint the price is on, NULL without either) and `package` (a multi-leg or stock-tied trade condition); the rule is `core/option_prints.py`, the same one the Earnings Radar R5 lean reads from the live tape. Since #2018 ThetaData's trades too (`thetadata/option_trades`; a session it holds is its alone): the last 50 per name, and as set `big` the 50 largest by premium, with ThetaData's condition number in `upstream_condition_detail` and no greeks, tags or side volumes |
| `option_flow_daily` | session date, ticker | The day's option trades of SPX and the served names from ThetaData (`thetadata/option_trades`, options 10, #2018), calls and puts apart: volume and premium at the ask, at the bid, at the midpoint, without a side, and in packages (these five add up to the total), the premium of trades under 10 contracts, and the number of trades. Cancelled trades are out; sweeps are not marked. The side is the quote's midpoint rule, not Unusual Whales' label |
| `report_option_day` | security, report day, group, session date | The option buying and selling before each past earnings report (options 11, #2963): for each of the ten sessions up to the one before the report, the bullish and bearish dollars of the trades of 10 contracts and $10,000 or more, short-dated and LEAPS apart, with packages (`up`, `down`) and single prints alone (`s_up`, `s_down`). A row only for a session with such a trade. Empty until the load is started by hand |
| `report_option_cover` | security, report day, session date | Every session asked for those reports (options 11, #2963): `read`, and `reason` when it was not (no close on `t0`, no data, unknown symbol, no ticker that day). It tells "no big trade" from "not read". Read with the table above through `rcdata.read.report_option_days` by the Earnings Radar's "Moves around earnings" |
| `iv_daily` | session date, ticker, source, days | Implied volatility per tenor: UW's interpolated IV (observed by the daily run) and IBKR's 30-day IV year (backfilled, `observed` false) |
| `option_screener_daily` | session date, ticker | Every name reporting in the next 28 days, its report date and session, the calendar item's `expected_move_perc`, `street_mean_est`, `pre_earnings_close`, `post_earnings_close`, `report_time` and `full_name` (`marketcap` the calendar's when the screener has none), its screener row (or `screened` false), and whether it passes the Earnings Radar gates; `dollar_option_volume` is the day's call plus put premium as UW served it (NULL when not served, which fails the gate), not volume x 100 |
| `er_options` | session date, ticker | The earnings set: one row per name and evening (each of the two before its report), with the report date it was fetched for |
| `option_far_print` | session date, print id | The market's far-dated prints (183 days or more, $50k premium or more, every underlying): the print fields of `option_print` plus `next_earnings_date`; the last 5 sessions (the Parquet keeps every one). **The end of the session, not all of it** — the feed is newest-first and a session's three pages hit the 3 x 500 ceiling (#730 item 4). It was the LEAPS scan's input; that scan is switched off (#730) |
| `earnings_tape` | session date, ticker, report date | `/earnings/{ticker}` of an earnings-set name on its evening: one row per report UW lists (EPS and estimate, expected move, the pre- and post-earnings moves, the straddle returns). A name fetched again lists its reports again, so a reader takes the newest session it holds **for that name** — a name is only in the set on the two evenings before its report, so one `max(session_date)` over the table would drop every other name. Read by the Earnings Radar board since #644 (need `earnings.tape`, reader `module_earnings_radar/stored_inputs.earnings_tape`), which asked `/earnings/{t}` live per scored name before that; served newest report first, the order UW's own answer has, because `rows[0]` is the upcoming event. A name whose newest session is more than one session old, or whose event is today or the next trading day, stays live |
| `option_far_contract` | session date, option symbol | The market's far-dated contracts of a session (#746): every contract the contract screener returns at 183 days or more and $50k premium or more, every underlying, with its volume by side, multi-leg volume, premium and the open interest at the session's start; then, read from the name's chain the next morning, `oi_next` and `oi_change`, `opened_share` (`oi_change / volume`, raw, not clipped; `out_of_range` when the change is larger than the volume), `ask_share`, `multileg_share`, and the `roll` flag with its `roll_partner`. `oi_status` is `pending`, `matched`, `stale` or `missing`; only `matched` rows carry the open-interest numbers. Sources `uw`, `ibkr` and `thetadata` (since 10 Dec 2026); a session is served from the first of thetadata, ibkr, uw it holds rows of. Every session is served. No label, no score |
| `option_expiry_liquidity` | session date, ticker, expiry | The nightly Alpaca chain (`alpaca/option_chain`) summed per name and expiry (options 4): the day's call and put volume, open interest (one session late, as Alpaca serves it; NULL, not 0, for a side without a contract that has one: the gate and the liquidity label then read it as unknown, #3211) and premium (`day_volume x day_vwap x 100`, the close when no VWAP; a contract that did not trade on the session adds nothing), the spot, and the call and put mid at the at-the-money strike (nearest the spot with both mids). The last 5 sessions. The Earnings Radar reads it (need `options.liquidity`, reader `module_earnings_radar/stored_inputs.liquidity_rows`) for every calendar name UW has no screener row for: the gates' volume, open interest and premium, and the expected move = 0.85 x (ATM call + put mid) over the spot of the first expiry that holds the report, while that report is still to come |
| `spx_chain_expiry_strike` | session date, expiry, strike | The evening SPX and SPXW chain from IBKR (`ibkr/spx_chain`, options 5), both classes summed on a shared strike: per side the open interest, the day's volume, the open-interest-weighted IV, and the exposures `*_gamma_oi = gamma x OI x spot^2` (UW's spot-exposure convention) and `*_gex`, `*_delta`, `*_charm`, `*_vanna` x OI x 100 (UW's greek-exposure convention; charm and vanna ours, Black-Scholes on IBKR's IV), puts' gamma negative; `dte` in NYSE sessions and `dte_days` in calendar days; the spot; the contracts behind the row and how many had the model's gamma; `oi_date`, the session whose close the open interest is (options 7; NULL on IBKR rows); `call_pm_iv` and `put_pm_iv`, the IV of SPXW alone, which settles at the close while SPX settles at the open (options 9, #3015; NULL where no SPXW is listed and on rows typed before). From `thetadata/spx_chain` too (same columns; a session it holds is served from it alone). Every session. The SPX Gamma board's source instead of UW's two tables (need `options.spx_chain`) |
| `vix_chain_expiry_strike` | session date, expiry, strike | The evening VIX and VIXW chain from ThetaData (`thetadata/vix_chain`, options 8, avo 18 Dec 2026), with `spx_chain_expiry_strike`'s columns, both classes summed on a shared strike. Greeks are ThetaData's 17:15 ones, computed on the index level, so the exposures are indicative (a VIX option prices off its own future); none in 2016. The spot is the Cboe VIX close, else ThetaData's `underlying_price`. Every session from 2016-01-04. The v2 VIX board's source; its at-the-money volatility comes from the 16:14 New York quotes (13:14 on a half day) in the contract Parquet (`thetadata_vix_chain`), on each expiry's own forward (#3002) |
| `option_quote` | session date, option symbol | The nightly Alpaca chain (`alpaca/option_chain`, options 6, #2001) projected for the Option watch + earnings names (option watch list and names reporting within 28 days or reported in the last 30, minus SPX): `bid`, `ask`, `quote_at`, `quote_stale`, `last_price`, `volume`, `open_interest` (NULL stays NULL), `oi_date`, `spot`, `quote_cutoff` (16:15 New York for ETFs in that session's `plan.json.gz`, else 16:00 New York; 13:15 and 13:00 on a half day, #2867), and our `iv`, `delta`, `gamma`. From `thetadata/option_chain` too (plan v3.2 step 2: the same columns, `quote_at` the cutoff asked for; a session it holds, typed only once its whole evening is in, is served from it alone, Alpaca otherwise). The last 30 sessions. The Implied Probability board's source instead of `option_eod` (need `options.quotes`). The Earnings Radar reads the at-the-money pair of the evening before a report that is out (`read.straddles_before`, #2822) |

**Datasets.** All are daily and `starts_by_hand` (no automatic first run: the first one is started from the CLI or
Settings). Unusual Whales ended in December 2026, so its `uw/` datasets below fetch nothing any more; their stored days
stay served:

- `uw/option_list`: SPX and the option watch list, read at each run through `rcdata.read.watched("option")`. Per
  name and session: `expiry-breakdown`, then per expiry `option-contracts` (500 a page) and `greeks`; the stats
  (`spot-exposures/strike`, `greek-exposure/strike` and `/expiry`, `flow-per-expiry`, `volatility/term-structure`,
  `gex-levels`, `options-volume`, `interpolated-iv`, `iv-rank`) and `flow-recent`. Only in the observed window
  (from 30 minutes after the close until the next open, `core/calendar.py`): UW serves the chain and the prints of
  the current session only, so there is no backfill. A run stops starting names after 35 minutes and the next run
  goes on; a paged answer that moves between pages, or reaches the page ceiling, fails that name for the run
  instead of storing part of it.
- `uw/option_screener`: the earnings calendar of the next 28 days (`raw/uw/earnings_calendar/`, premarket and
  afterhours, 100 a page), the screener row of every name on it (`/screener/stocks`, 100 names a call), and the
  earnings set: once per name an evening, on each of the two evenings before its report, each name that passes the Earnings Radar gates and
  is not on the option list gets spot exposures by strike, GEX levels, term structure, options volume, the last
  50 prints, its earnings tape (`/earnings/{ticker}`) and, since avo's F2 (18 Nov 2026, for the Implied Probability
  board), its chain: `expiry-breakdown`, then `option-contracts` (no greeks) for the 12 expiries with the most open
  interest 1 to 365 days out, into `option_eod`. Once a session it also asks
  `/option-trades` for the market's far prints (`min_dte` 183, `min_premium` 50,000, 500 a call), paged back with
  `older_than` (UW ignores `page`), at most 3 calls.
- `uw/far_contracts` (#746, avo's universe "A: Tum piyasa" of 12 Nov 2026): in a session's observed window the
  sweep, `/screener/option-contracts` with `min_dte` 183 and `min_premium` 50,000, `type` call then put, 250 a
  page from page 0 until a short page, and never after 06:00 New York the next morning (UW's open-interest update
  would already show in it); from 07:30 New York on the next trading day until 06:00 the trading day after (before
  UW's next update), each swept ticker's chain, `/stock/{ticker}/option-contracts` with `min_dte` 175 (UW counts it from the day
  of the read), 500 a page. Every returned row is checked against its filter, because UW drops a parameter it does
  not honour without an error: a sweep row that breaks it fails the run, a chain row fails that name. A chain row counts only when its `prev_oi`
  equals the sweep's `open_interest`; a name UW has not updated yet is asked again by the next run, and a chain that
  breaks its filter or is refused fails that name only. About 420 to
  435 UW calls a session (10 for the sweep, one or two a ticker). The rule is the module doc of
  `rcdata/build/options/uw_far_contracts.py`. Since #746 step 6 it only adds its Parquet: `option_far_contract` is
  built by `ibkr/far_contracts`, from both folders.
- `ibkr/far_contracts` (#746 step 6, avo 5 Dec 2026 "hepsi ibkr den olsun"): on a session's evening after the close
  (16:15 to 23:45 New York), `reqMktData` with generic tick 101 for every contract of the IBKR contract list
  (`RC_IBKR_CONTRACTS`, default `options_contracts/contracts_all.csv` beside the market raw root) that expires 183
  days or more after the session, 90 at a time, read-only, client id 93. Each contract's open interest (the start of
  the session) and the session's volume go to `raw/ibkr/far_contracts/<D>/snapshot.jsonl.gz`, resumable. A session's
  `option_far_contract` rows (volume > 0) read the next session's snapshot for `oi_next`; source `ibkr`. Only these
  sessions count toward the LEAPS board's 20. The rule is the module doc of
  `rcdata/build/options/ibkr_far_contracts.py`.
- `ibkr/earnings_straddle` (#1640 part 2): on a session between 15:00 and 15:50 New York (12:00 and 12:50 on a half
  day; live quotes, before the close), for every name reporting in the next two sessions (`earnings_event`), the stock's quote and the call and
  put at the strike nearest the spot in the first expiry that holds the report's move, from the IBKR contract list;
  read-only, client id 94. Expected move = (call mid + put mid) / spot. Raw
  `raw/ibkr/earnings_straddle/<D>/straddles.jsonl.gz`, resumable; Parquet `er_straddle` under
  `parquet/ibkr/earnings_straddle/`. Not served yet: the served table and Earnings Radar's read of it are #1640
  part 3b. The rule is the module doc of `rcdata/build/options/ibkr_earnings_straddle.py`.
- `alpaca/option_chain` (#1947, decision F34, avo 7 Dec 2026): every night from 16:35 New York until 09:15 of the
  next session, the whole option chain of every `my_universe` name from Alpaca's free `indicative` feed, paced only by
  the run's shared Alpaca pacer (Alpaca's 200 calls a minute; avo 10 Dec 2026). Three steps, each kept raw under
  `raw/alpaca/option_chain/<D>/` and resumable: the contract list (`/v2/options/contracts` on the paper host, `RC_ALPACA_TRADING_BASE`, 100 names a
  call: which contracts exist, open interest and close price with their own dates; the open interest is one session
  late), the spot (`/v2/stocks/bars`, SIP daily close of D), and the chain (`/v1beta1/options/snapshots/{name}`, 1,000
  a page, every page). Parquet `alpaca_option_chain` under `parquet/alpaca/option_chain/`, one file per name and
  session. A snapshot contract that is not in the contract list is dropped (a stale ghost); the day's volume and
  prices are D's only when the `dailyBar` is dated D; `quote_stale` marks a quote more than 15 minutes older than the
  name's close (16:00, 16:15 for an ETF; 13:00 and 13:15 on a half day) or not of D. `iv`, `delta`, `gamma` are **ours** (`greeks_by = 'ours'`):
  Black-76 from the mid, r 4 %, no dividend, expiry at that day's close. Alpaca's own IV and greeks are kept beside them
  as `alpaca_iv`, `alpaca_delta`, `alpaca_gamma`, `alpaca_theta`, `alpaca_vega`, `alpaca_rho`, to compare (avo 8 Dec
  2026); they are Alpaca's, computed at the pull time, filled on about 62.5 %, never used in place of ours.
  A name Alpaca does not list (a 400/422 "invalid underlying symbols: X", CRMT on 8 Dec 2026, #1954) is left out of
  its batch, kept in `refused.json.gz` and named in the check note, and the batch is asked again without it.
  `my_universe` is 8,195 names (7 Dec 2026 night: 6,137 calls, 66 minutes at the old 95 a minute; about 31 at 200).
  A run asks for at most 45 minutes, well inside the hourly storage fetch's 120-minute limit; a run that stops on it
  with names left keeps the session due, so the next hourly pass goes on (#2033). It is a `long_read`, so a run by
  hand with `--no-duckdb` holds only its own fetch lock. A stage-only run carries the night's report as its note.
  The contracts are not served; their per-expiry sums are, as `option_expiry_liquidity`. **Known limits** (claude-coordinator `store_options/nightly_chain/logs/`, M31
  and M32): delta is within 0.02 of IBKR's on about 81-88 % of contracts, because IBKR uses its own IV and ours comes
  from the mid (with IBKR's IV the same formula gives 94-95 %); 0DTE IV is not comparable with IBKR's, whose expiry
  clock is about 16:15-16:22 New York; volume is checked against the UW tape (4 Dec: 98.1 % within 5 %, never larger),
  not against IBKR, which counts more than the tape on small contracts; the quote is a free derivative of OPRA, not
  the NBBO; an ETF's options trade to 16:15 while its spot is the 16:00 close; SPX and SPXW are not on Alpaca. The
  rule is the module doc of `rcdata/build/options/alpaca_chain.py`.
- `ibkr/spx_chain` (A5 / M35, avo 9 Dec 2026): every evening from 16:16 to 18:00 New York, the SPX and SPXW option
  chain within +-10 % of the spot from the IBKR gateway, read-only, client 95: the delayed SPX index as the spot
  (market data type 3; no Cboe index subscription is held, the delayed close is final after the close; SPY x 10 is
  kept as a check), the expiries of both classes (`reqSecDefOptParams`), every listed contract of an expiry
  (`reqContractDetails`) and its quote, 80 contracts per 12 s with generic ticks 100, 101, 106 and the model greeks.
  Raw under `raw/ibkr/spx_chain/<D>/` (`spot`, `plan`, `contracts/<class>_<expiry>`, `snapshot.jsonl.gz`, `done`),
  resumable within the evening. Parquet `ibkr_spx_chain` (one row a contract) and `spx_chain_expiry_strike` (one row
  an expiry and strike, both classes summed: open interest, volume, IV, and the exposures in UW's two conventions,
  `*_gamma_oi = gamma x OI x spot^2` and `*_gex`/`*_delta` x OI x 100, puts' gamma negative; charm and vanna are
  ours, Black-Scholes on IBKR's IV) under `parquet/ibkr/spx_chain/`; the per-strike rows are served (options 5). `ibkr/far_contracts`
  waits while it reads, so the two never share the gateway's lines. The rule is the module doc of
  `rcdata/build/options/ibkr_spx_chain.py`.
- `thetadata/spx_chain` (ThetaData plan v3.2 step 1, F36): from 17:20 New York on session D, the whole SPX and SPXW
  chain from the local ThetaData Terminal through the gate (`rcdata/build/thetadata.py`): per class the 16:15 quote
  (`at_time/quote`, every expiration), the open interest (stamped D 06:30, the close of the session before D, so
  `oi_date` is that session), the day's EOD row and ThetaData's EOD greeks, and the SPX index's EOD close as the
  spot (the intraday index is not on the FREE index tier). The session is done only when every answer is a 200 with
  rows. IV, delta and gamma are ours (Black-76 on the 16:15 mid, as `alpaca/option_chain`), ThetaData's where a
  contract has no mid. Parquet `thetadata_spx_chain` (one row a contract) and `spx_chain_expiry_strike` (the IBKR
  evening's own aggregation) under `parquet/thetadata/spx_chain/`; `ibkr/spx_chain` builds the served table from
  both folders, and a session ThetaData holds is served from it alone (owner `thetadata`). The rule is the module
  doc of `rcdata/build/options/thetadata_spx_chain.py`.
- `thetadata/vix_chain` (avo 18 Dec 2026): from 17:20 New York on session D, the whole VIX and VIXW chain from
  ThetaData: per class the quote a minute before the options close (16:14, 13:14 on a half day; #3002), the open
  interest, the EOD row and ThetaData's EOD greeks (no greeks of ours: a VIX option prices off its own future, so Black-76 on the index level is wrong; ThetaData's greeks use the
  index level too, so the exposures are indicative). The spot is the stored Cboe VIX close (`market_series` `VIX`),
  else ThetaData's `underlying_price`. History from 2016 by `backfill` (seeded from the 14 Dec 2026 pull). Parquet
  `thetadata_vix_chain` and `vix_chain_expiry_strike` (the SPX table's columns) under `parquet/thetadata/vix_chain/`;
  `vix_chain_expiry_strike` is served (options 8). The rule is the module doc of `rcdata/build/options/thetadata_vix_chain.py`.
- `thetadata/option_trades` (#2018, plan v3.2 step 4b): from 06:00 New York the day after session D, every option trade of SPX,
  the option watch list and the names reporting in the next 28 days, with the bid and ask at the trade: one
  `trade_quote` call a root (about 280), midnight to 17:15. It waits for `thetadata/option_chain`'s list of the session.
  Not the same evening: for the current day the Terminal gives quotes that may be from after the trade
  (an answer with such quotes is not kept), so a session is served one build later than the evening chain's. The raw answers under
  `raw/thetadata/option_trades/<D>/` are the only copy of the whole tape; Parquet `option_print` and
  `option_flow_daily` under `parquet/thetadata/option_trades/`. The rule is the module doc of
  `rcdata/build/options/thetadata_option_trades.py`.
- `thetadata/far_contracts` (avo 10 Dec 2026): from 17:20 New York on session D, the far-dated contracts of the
  whole market from ThetaData: the evening's contract list (one call) gives every root (about 6,400; until #3161 only
  those with a contract 183 days or more after D, about 4,500 from 17 Dec), then per root the open interest of D (the close of the session before D, the figure
  IBKR's snapshot read as the start of D) and D's end-of-day row, every expiration at once, four in flight. Raw
  under `raw/thetadata/far_contracts/<D>/` (`list`, `oi`, `eod`, `done`); answers fetched by hand for roots a done
  session was not asked lie beside it, one file per root, under `raw/thetadata/far_contracts_missing/<D>/{oi,eod}/`, and
  are read with it. A root that errors on every pass ends the session without it once the evening is over (at most 10 such
  roots, asked twice in that pass), as an open build issue (`root_unanswered`) until its late answers are there. Its rows are `ibkr/far_contracts`'s rule over
  D's far contracts with volume (source `thetadata`); `option_far_contract` serves a session from ThetaData first,
  then IBKR, then UW (`tables.Table.owner` as an order). Measured on 9 Dec: 85 s against IBKR's 5 h 50 min, OI equal
  on 98.8 %, IBKR's evening volume 0 on 22,113 contracts that traded. The rule is the module doc of
  `rcdata/build/options/thetadata_far_contracts.py`.
  The year before its first evening (5 Dec 2025 to 4 Dec 2026, open interest and end-of-day rows of the whole market) is
  stored under `parquet/thetadata/leaps_history/{oi,eod}/date=<D>/` and read by
  `rcdata/build/options/thetadata_leaps_history.py` as the same rows. It is not served: `option_far_contract` holds none of
  it, because the LEAPS test (#746) runs before anybody looks at it (#2016). The evenings begin on 10 Dec 2026, so 7 to
  9 Dec are in neither unless a Fetch with a date range asked `thetadata/far_contracts` for them.
  ThetaData writes a share class without its dash (`BRKB`): the three `thetadata/` chain datasets store the spine's ticker
  (`BRK-B`, `spine_names` there) and keep ThetaData's root in the contract symbol and in `raw/` (#2824).
- `thetadata/report_option_days` (#2963): no provider call. It loads two finished files of the Earnings Radar backtest
  BT06, `days.10.parquet` and `cover.10.parquet`, from `raw/thetadata/report_option_days/` into `report_option_day` and
  `report_option_cover`, each written whole. `load.json` beside them must name the two sha256 and the ledger row that
  says BT06 was run or stopped; without it, or with another file, the run fails and writes nothing. It is `attended`: only
  a person starts it, and never with `--no-duckdb` (such a run holds no builder lock), for a corrected pair too, which
  may hold fewer rows (`SHRINKS_BY_CHOICE`). The rule is the module doc of `rcdata/build/options/report_option_days.py`.
- `thetadata/iv_history` (#2019; avo 13 Dec 2026: IV rank from ThetaData alone): the year before the evening
  chain's first session (2025-11-01 to 2026-12-10), per root the evening chain served and per month one
  `option/history/eod` (`expiration=*`) and one `stock/history/eod`; our IV of the strikes nearest the close in the
  expiries the 30-day rule picks, then that rule, into `iv_daily` with source `thetadata` (one series with the
  evening chain's rows, which win a shared day). Resumable within a 45-minute budget per pass.
- `thetadata/option_chain` (plan v3.2 step 2, #2015; avo 10 Dec 2026: the whole market, "B"; 11 Dec, after the
  500-root measurement, "B": only the Option watch + earnings names are asked): from 17:20 New York on session D, the evening's
  contract list (one call) gives every optionable root. The Option watch + earnings names (about 220) are asked per root, every
  expiration at once and four in flight: the quote at the root's cutoff (`option/at_time/quote`, 16:15 New York for
  an ETF of `my_universe`, else 16:00; 13:15 and 13:00 on a half day), the open interest of D (the close of the session before D) and
  `option/history/greeks/eod` (the day's bar, the closing bid and ask, ThetaData's greeks and IV, the underlying's
  price). Every other root asks nothing: it reads `thetadata/far_contracts`' whole-market `eod` and `open_interest`
  of D, with the closing bid and ask (measured 11 Dec: `greeks/eod` about two minutes a root, some 41 hours for the
  whole market). On the day a cash distribution lowers a root's strikes the open interest still carries the strikes of the evening
  before: it is moved to the session's own strikes, which every row and price carries, when one amount gives every contract its
  row, and left empty when an amount fits better than none but not every contract. On the first session after a split
  or spin-off that moves the old contracts to `<ROOT>1`, `<ROOT>` still gets their open interest: it is left empty when it is a
  copy of that root's (#3227). One raw file per served root and endpoint under `raw/thetadata/option_chain/<D>/<stem>/` (empty
  for a 472), so a pass stopped by its 45-minute budget or a failed root goes on where it stopped; `done` once every
  served root holds its three files and far_contracts of D is done; after the evening at most 10 roots that were asked
  and gave no answer are kept as no data, each an open build issue (`root_unanswered`). Late answers of far_contracts are typed on the next
  pass, those roots alone. A session with under 95 % of the IV names of the session before is an open build issue
  (`names_dropped`). Only a done session is typed: Parquet
  `thetadata_option_chain` (one file per root, one row per contract: the cutoff quote and its own time for a served
  root, the closing bid and ask for the others (`quote_kind`), `quote_stale`, the bar, OI with `oi_date`, the spot
  as the Alpaca chain's close or the median `underlying_price`, our IV, delta and gamma on the mid, ThetaData's
  where a contract has no mid), and the Option watch + earnings names into `option_quote` with `quote_at` the cutoff.
  `option_quote` serves a session from ThetaData first, then Alpaca. The
  check note compares the two on the Option watch + earnings names (contracts in both, equal OI, mid within 5 %, equal volume).
  Alpaca keeps fetching as the check and stays `option_expiry_liquidity`'s source.
- `uw/iv_history`: UW's interpolated IV (days 1 to 365) of every session since 2024-01-04, per name, written to
  `iv_daily` as source `uw` (a back-fill while UW is paid; avo 2 Dec 2026). Names: the Option watch + earnings list, then `RC_UW_IV_NAMES`
  (option-volume order); the `uw_parallel` archive (`RC_UW_IV_ARCHIVE`) seeds a name at no call. One call per name and
  session, resumable on the raw file, at most 1,000 a minute.
- `ibkr/iv_history`: one year of IBKR's daily 30-day option implied volatility per name of the Option watch + earnings list (SPX, the
  option watch list and the names reporting in the next 28 days on `earnings_event`; #1640), kept growing: a new name
  gets its year, a known name whose raw file is older than the latest complete session gets a `1 M` catch-up whose
  rows are upserted. Through `core/providers/ibkr_tws.py`, a minimal TWS socket client that sends
  only the handshake, `startApi` and `reqHistoricalData`: market data only, never an account, a position or an
  order (`ib_async`'s connect asks for the positions, so it is not used). 6 requests a minute, one at a time:
  politeness, not a provider limit (IBKR's 60 in 10 minutes binds bars of 30 s or less, not these 1-day bars).

The first week's raw size per list name is in each `uw/option_list` check note ("raw N KB a name"), the plan's F5
measure. Read through `rcdata.read`: `option_chain`, `option_strikes`, `option_expiries`, `option_daily`,
`option_prints`, `option_flow`, `iv_history`, `option_screener`, `earnings_options`, `earnings_tape`, `far_contracts`, `far_contract_sessions`, `far_prints`; a row of the earnings set carries
`uw/option_screener`'s status, an IBKR row of `iv_daily` `ibkr/iv_history`'s.

**The cards' earnings date (G6).** The next earnings date on the Asymmetric Growth, Fundamentals and Swing cards and
their earnings-week filter come from `core/earnings_dates.py`: the served calendars of `fundamentals.earnings_event`
(`calendar_next_dates`: Finnhub's, then Alpha Vantage's), and over them `option_screener_daily`'s newest session while it
is within the `earnings.next` need's `max_lag` (`stored_next_dates`; frozen since 4 Dec 2026). Only a date on or after
today (New York) counts, and a failed read is logged and gives no date. `universe.filter_fields` gives every other board
(Relatedness, Value Chain, Co-movement, Financials, Implied Probability) the served calendars' date; until #3021 it read
Asymmetric Growth's `ticker_scores`, so a name that board does not score had no date. It keeps an answer until the
fundamentals file or the day changes, never an empty one.

**The Earnings Radar calendar (#1860, 9 Dec 2026).** The Radar asks no provider: its job is registered with
`requires_uw=False`. `app/runners._fetch_calendar_days` reads only the served calendar of
`fundamentals.earnings_event` through `module_earnings_radar/stored_inputs.av_calendar_items` (Finnhub's first, then
Alpha Vantage's; a report with no time of day goes under `afterhours` as "Other"). A report the calendar still waits for
although its 10-Q, 10-K, 20-F or 40-F was filed in the ten days before, or a result of the awaited period is stored with a filing by it (`_awaited_results`), carries the filing day (`reports_already_filed`: `filing_item`,
the same period only, an 8-K alone moves nothing; #2830) and that filing's hour (`filed_at`) where no 8-K with results came
in the ten days before it (#2990). Where a calendar names the period it awaits (Alpha Vantage's
does, and Finnhub's row takes it from there), that period's filing counts at any distance, as long as the calendar's day is at most 100 days after the period's end
(#2890); an 8-K with results more than ten days before the filing is said on the card (`results_date`), and is the report's
own day only where `earnings_reported` holds a result on it. The report stays on the page of the calendar's day too when only that day was asked for. A `(report day, report session)`
pair the store does not cover has no events and is counted as `missing` in `input_sources["calendar"]`. The
`option_screener_daily` calendar reader (E5a, #273) and the watch-list augmentation (#1138), which read that table as a
calendar and asked UW for the rest, were removed: the table is frozen since 4 Dec 2026, and the served calendar
already lists names with no time of day.

**UW calls a session** (`rcdata/build/options/__init__.py`, the plan's arithmetic: list names x (chain + stats +
prints) + screener pages + earnings-set names + far-print pages). A list name is 11 calls plus 2 per expiry plus one
per extra page; an earnings-set name 6 plus its chain (one `expiry-breakdown` and one call per expiry, 12, plus extra pages); the far prints at most 3; the screener one per 100 reporting names; the calendar one per day and report session plus
one per extra 100 names. With the planning numbers (25 expiries and 5 extra pages a name, SPX 400, 2,500 reporting
names, 150 in the earnings set: assumptions until the first week's real counts replace them) that is 3,343 calls
with SPX alone, 9,943 with 100 list names and 36,343 with 500, and UW has no day cap since avo removed it on
2026-11-10 (`rcdata/caps.py`); the other UW datasets spend the same UW day. The real count is per request, in `provider_calls_daily`, the builder's and the dashboard's together (#166).

**Raw retention.** A hook after each `options` swap (`rcdata/build/options/raw_retention.py`) removes the
per-session raw folders of `raw/uw/option_list/` and `raw/uw/er_options/` older than the retention, once one is
set: `RC_RAW_RETENTION_DAYS`, else the `dataset_schedule` row `retention_days` (`rcdata/retention.py`). It ships
unset, so nothing is removed and the Settings card keeps its warning. The Parquet, the calendar, the screener
answers and the IBKR raw files (the marker that a name has its year) are never removed.

### The SEC form reader (`sec_forms.duckdb`, #757)

One dataset, `sec/forms`, and two served tables (`sec_forms` serving schema version `1`). It **fetches nothing**:
`sec/filings` has already stored every document it reads — the newest annual report of each company of the
universe, its Annual Information Form exhibits, and the newest proxy — so this dataset's `fetch` is the cut itself,
and what it returns is the stale companies' documents for `to_parquet_all` to cut. Value Chain, Relatedness and the
Earnings Radar read it.

**Why a kind of its own.** A 10-K's text runs from 160,000 to 870,000 characters, so the stored annual reports are
roughly 2.7 GB of text, and a schema bump rebuilds a kind whole (#649). Inside `fundamentals.duckdb` that text
would be rebuilt every time the Fundamentals board's numbers changed.

**Why one dataset and not two.** `dirty.dataset_dir` is `parquet/<source>/<name>` split on the first `/` only and
the build manifest scans exactly those folders, so two datasets writing into one `parquet/sec/forms/` would leave
both manifests empty and the served tables would freeze after the first build with every test green. One dataset,
one folder, two Parquet files (`sections.parquet`, `notes.parquet`) per `cik=<cik>` partition.

**Served tables.**

- `filing_section` — one row per (filing, document, section): `cik`, `accession`, `document`, `form`,
  `filing_date`, `report_date`, `section` (`whole`, `proxy`, `business`, `release`), `text`, `chars`, `quality`,
  `start_char`, `end_char` (where the section sits in `whole`; NULL for an uncut row and for a cut the rule
  altered), `method` (`uncut`, `header`, `aif` — how it was found, so a weak method can be withdrawn alone),
  `rules_version`, and the provenance `source_as_of`, `fetched_at`, `run_id`.
  A `business` row's `quality` may carry suspect flags after the label — `ok;suspect:S2,S4` — so **read it
  through `sec_sections.base()`, never by comparing the whole string** (#835). The flags are the ones the row's
  `rules_version` defines for the cutter that made the row: `sec_sections.Rule.item_signals` for a `header`
  row, `Rule.aif_signals` for an `aif` one. The two are not the same list — S3 and S6 ask a 10-K item question
  that an Annual Information Form has no answer to, so a correctly cut AIF read `ok;suspect:S2,S3` until #838
  split them. Two caveats, both of the same shape: the flags were added to this table while `ours-1` kept its
  name, and #838 changed `ours-1`'s AIF set under the same name, and the layer re-cuts a company only when its
  documents change or the version string moves — so `ours-1` rows written before those changes carry no flags,
  or the item set's answer for an AIF, and are indistinguishable from rows written after. The population becomes uniform when `SECTIONS_VERSION` next moves and re-cuts everything. `document` is in the key because one
  accession can hold more than one document this cuts: a 40-F's AIF exhibit is a second one.
- `filing_note` — one row per (filing, document, text block), from the filer's own inline-XBRL text blocks
  (`rcdata/sec_notes.py`): `concept` as filed, `taxonomy`, `local_name`, `kind` (`disclosure`, `table`, `policy`),
  `seq`, `top_level` and `parent_seq` (filers tag a note and then its subsections, so the same sentence belongs to
  two or three blocks; a character count that is not to be tripled sums the top-level rows), `context_ref`,
  `period_end`, `text`, `chars`, `rules_version`, and the same provenance.

**How the build loads it.** One `INSERT` per batch of `sec_forms.forms.LOAD_BATCH` (100) company partitions,
in `cik` text order and each batch sorted by `cik, accession, document`, so the rows land in the order one global
sort gave them. Not one statement over the whole tree: that sort carried the corpus' whole text at once — on
20 Nov 2026 the live file held 14,142 `filing_section` rows with 4.1 GB of text — and DuckDB pins a sort's string
blocks, so it had nothing to evict and the spill folder did not save it. Three builds in a row failed on
`failed to pin block of size 612.0 KiB (4.5 GiB/4.5 GiB used)`, the first after 6,590 s, while the day's work was
62 new sections (#1177). The peak of the batched load is a batch of companies' filings, whatever the corpus grows
to.

**The staleness rule.** `dirty.py` reloads Parquet into DuckDB; it does not cut. So the rule is `fetch`'s own: a
company is stale when the `(accession, document)` pairs on disk differ from the ones its `sections.parquet` holds,
or when any of its rows was written by another cutter version. That covers the three cases nothing else triggers —
our own rule version changing, a new proxy or 40-F exhibit appearing, and a document re-fetched under a new
accession. A filing that legitimately yields **no** note rows (no inline XBRL: 0.6 % of the stored annual reports)
does not read as stale on every run, which comparing expected rows against stored rows would have done. The
dataset's check reports rows per `rules_version`, so a half-migrated table is visible rather than inferred.

**Which cutter version.** Sections are cut by `rcdata/sec_sections.py` at `ours-2` and notes read at `notes-1`,
and every row carries the version that wrote it. `ours-2` (#755, #756, pinned here by #845) lifts the
200,000-character cap on the business section — so no row is labelled `capped` — fixes the five item defects, and
carries its own 40-F rule: six start titles and ten stop titles instead of one each, a contents test and a body
minimum in place of the cap, and a label (ok / overrun / missing) read through `cut_aif_business_q`. It was pinned
before the first full cut, because moving the version re-cuts every company in one build and that pass is paid
once. The Value Chain board (`module_value_chain/splitter.py`) pins the version `chain_filings` and `filing_item`
are cut at; neither table carries a version column, so that pin moves on its own change, with its own re-slice.
#847 moved it to `ours-2` as well, which is why the `capped` label and the `filing_item` CHECK that refuses `ok`
at the cap now follow `filings.caps_text()` rather than being written in: `ours-2` caps nowhere, so a long and
correct section is stored whole and `ok`. The stored rows were cut by `ours-1` until `reslice.apply` rewrites
them, which rides the first full SEC cut as one run; `filing_item` is re-cut by the fundamentals build. Since #841
the pin is no longer what the Value Chain board reads its text through: its corpus is `filing_section`, which
carries `rules_version` on every row, so the pin is what a row is compared against, and a row cut with another
version is read and logged rather than dropped.

`ours-3` exists in `VERSIONS` and **nothing reads it**: it is `ours-2` with one start guard added (#407 case (a),
a 20-F cross-reference written as its own line being taken for the start of Item 4), and moving a pin onto it is
its own change with a re-slice and the owner's before/after look, exactly as moving onto `ours-2` was.

**The `release` section** (#1214) is the one that is not a periodic report's: the EX-99.1 earnings press release
of the newest 8-K carrying item 2.02, stored whole and uncut, one row per filing. `sec/filings` fetches it beside
the documents it already fetches, typing the exhibit from the filing's `-index-headers.html` and never from its
file name (measured: on 22 filings a raw regex over those HTML-escaped tags matched 0, `html.unescape` matched 21,
and an `ex99` name filter matched 14). The Earnings board's R8 reads it through
`module_earnings_radar.store_reads.release_texts`, which drops a release filed on or after the report date being
scored, because the board scores before the print.

**Needs.** `sec.whole`, `sec.business`, `sec.proxy`, `sec.release` and `sec.note`, each with its own reader and
`ask_required` (the text is gigabytes: nothing is answered unless a company is named). The four section needs
share one table keyed by `cik`, so each carries a `where` on its own `section`; without it a summary would read
its state off another section's rows. `max_lag` is 400 **days** for the annual report's three and the notes, not
sessions: an annual report is up to fifteen months old by design. `sec.release` is 200 days, a reported quarter's
own bound.

### The SEC reader tool (`sec_reads.duckdb`)

One dataset, `sec/reads`, and one served table (`sec_reads` serving schema version `3`). Plans:
claude-coordinator `repos/revenuechaser/store_sec_reads/plans/2026-11-15_1119_sec-reader-tool-plan.md` and
`repos/revenuechaser/store_sec_reads/plans/2026-11-15_1722_revenuechaser_sec-reading-service-board-needs-plan.md`. `sec/forms` **cuts** a filing; this layer
**asks** a model about it, for every board, so no board keeps its own prompt pool, caps or answers table.

**A question is declared once** (`rcdata/build/sec_reads/questions.py`, `register`): its id and owner, the
companies (`scope`), their text (`inputs`), the system prompt and its `prompt_version`, the parser, the chunk size
(60,000 characters by default) and the writer (EVREN or the DeepSeek API; DeepSeek is always its Flash model). A
board adds one entry and reads the answers through `rcdata.read.sec_reads(ciks, question)` or the need `sec.read`.
`rcdata/build/__init__.py` registers the questions, and registration order is run order: `business.locate` and
`company.profile` (`sec_reads/company_profile.py`), then `company.customers` (#2928; `sec_reads/customers.py`, prompt,
evidence and comparison in `rcdata/customer_shares.py`): each customer's share of revenue as the annual report's text
states it, stored with the shares the same filing tags. A board reads it through `rcdata.read.confirmed_customer_shares`,
which gives only the shares that the tag or Compustat's row repeats; the Value Chain board shows no other share of a
profile's customer, and shows it before a Compustat row's own (#3304). Then `debt.note` (#737; `sec_reads/debt_note.py`, prompt and parse
in `rcdata/sec_debt_note.py`), which the Fundamentals board reads through `core/fundamentals_layer.py`. Then `earnings.call` (#1915; `sec_reads/earnings_call.py`, prompt, parse and check in
`rcdata/call_read.py`): the newest stored earnings call and its quarter's release, read into fixed fields whose every
item is checked against the sentence it quotes (`Question.check`); no board shows it before its 30-call audit. A
transcript can be stored under the company's own name for its quarter, a year below the fiscal calendar's; `rcdata/call_quarter.py`
says which quarter of the calendar it is, from the quarter's release and the call's opening (#2719). Since
`earnings.call-5` (#2719) one reading serves the News call card and Earnings Radar's call tone: the guide, at most three
main numbers against last year, management's reason, the risks, the questions left unclear,
and management's tone before and in its answers. The code, never the model, writes on each item who said it (`speaker`,
`role`; the `role` of a management change is the officer's post). After it and `earnings.against`, `earnings.call_second` (#2719; `sec_reads/earnings_second.py`, prompt, parse and check in
`rcdata/call_second.py`) asks once more about each reason and about the guide's direction of that reading; the card shows
a reason only when it is confirmed and a direction only when both name the same one. `earnings.call_third` and
`earnings.call_special` (#2719; `sec_reads/earnings_special.py`, prompts, parses and checks in `rcdata/call_special.py`) read the call
without the release for what lifted or lowered the quarter and does not repeat, and look once more at each item found; `settle` gives
the items both agree on. DeepSeek alone writes them, a paid writer, so they are asked only when a request's `reread` names them. No board shows them and they carry no weight. `earnings.missed` (#3513; `sec_reads/earnings_missed.py`, prompt, parse and check in
`rcdata/call_missed.py`) gives the whole call once more with the first reading's answer as a summary and asks what an owner must know and
does not find there, for the watch lists' companies; no board shows it before ten calls are counted against their full text. `earnings.against` (#1932;
`sec_reads/earnings_against.py`, prompt, parse and check in `rcdata/against_read.py`): the same call and release read
for the evidence against the quarter only, each item quoted and checked the same way, never a score; no board shows it
since #2889. Then the analysts' hard questions (#2889; `sec_reads/earnings_hard.py`, prompts, parse and check in
`rcdata/hard_questions.py`): `earnings.hard.all` and `earnings.hard.five` read the analysts' turns twice and
`earnings.hard` asks each turn both kept once more; the News card shows it, for the companies whose call was read
before 26 Dec 2026 03:04 Amsterdam. The Value
Chain board reads `company.profile` the same way (#894 step 4, `module_value_chain/engine._service_profiles`),
keyed by the CIK its own corpus row states, so both share classes of one issuer see one answer. Each further
question is its own change. **Each is written by its own chosen writer** (`core/llm_jobs.py`, jobs `sec_reads.*`, #404), read once per
process so one run asks every question through one writer. The default is still the switch (`questions.PROVIDER`):
EVREN, the gate with no fee, unless the process names DeepSeek (`RC_SEC_READS_PROVIDER=deepseek`), which gives each
question its own call cap (avo, 19 Nov 2026: `debt.note` moved off the paid writer with the other two). A stored
`ok` answer is current whoever wrote it, so changing the pair asks nothing again.

**One asker** (`asker.py`), one pool per provider: EVREN 1 request at a time (`evren.MAX_WORKERS`: a model takes one since 13 Dec 2026; an over-limit 429 is waited out by its `Retry-After`), DeepSeek 8. The HTTP clients are
`core/providers`' own, called with `use_cache=False`, so `llm_cache` gets nothing from the tool. On homesrv the
calls go through LiteLLM by unit setting (the clients' base URL from the environment), not by code. The asker
refuses to start while the Relatedness board's model job holds its `relatedness` lock (one model job at a time),
and stops a run after 15 minutes of asking, leaving the rest stale for the next run, so a queued pass never holds
the builder lock for hours; a long read runs fetch-only (`--no-duckdb`) under its own lock instead. Since the
build-lock split (option A, avo 25 Nov 2026, #1532) that route is the pass's own: the dataset declares
`long_read`, so a pass stages it fetch-only and queues the short `build_only` turn on its next round instead of
fetching and building in one. The data it stages is built within `due.STAGE_GAP_MAX_H` hours (24), and a build
does not start while a `heavy` dataset is being fetched beside it (`base.heavy_fetch_problem`, the condition avo
set when he accepted the memory risk of two processes). That condition reads the `rcdata_fetch_<dataset>` locks,
so it holds only because the hourly `--fetch-only` pass takes one per dataset of each batch; until #1541 the pass
took none, and the condition could fire for a fetch run by hand alone. A fetch-only run reads its slice from
`RC_SEC_READS_SLICE_S` (seconds) when it is set, because the 15-minute default exists for the builder lock it
does not hold: at 15 minutes and EVREN's one request at a time (the cap then), a 316-company backlog takes about a hundred
passes (`debt.note`, 25 Nov 2026). A run that builds ignores the variable, and so does a value that is not a
positive number of seconds; the run's note says that it kept the default and why.

**Served table.** `read_answer` — one row per (question, prompt version, company, filing, document, input hash,
provider, model): `filing_date`, `status` (`ok`, `partial`, `empty`, `no_text`), `attempts`, `answer` (the parsed
JSON), `raw` (the replies, one per chunk), `missing_chunks`, `rules_version` (the cutter version of the text), and
`fetched_at` (when it was asked) and `run_id`; since version 2 also `form` and `input_kind` (what was read, so a
fallback shows), `calls`, `tokens_in` and `tokens_out` (what the key has cost over every attempt) and `error` (how
the last unusable call failed -- or, on a `no_text` row, which has no call, why the question found no text for
that company: the question's own words -- for `debt.note`, `sec_debt_note.why_skipped`'s, plus the four reasons
that come before a note is chosen, which `why_skipped` cannot tell apart because `choose` has already dropped
those rows (`no note rows`, `no annual form`, `no top-level note`, `no allowed note name`), #1419. A question that
names no reason leaves it empty, and a `no_text` row stored without a reason, or with one that is no longer the
reason it would be given, is written once more with it at no call, so the companies skipped before #1419 are
explained too); since version 3 `report_date` (the period the filing reports on). The input hash is the hash of the system prompt and the question's staleness text:
the text sent, or `Input.hash_text` when a question leaves its context lines out of it, so a changed context does
not pay for the answer again. An `ok` answer on (question, prompt version, company, input hash) is current
**whoever wrote it**: changing a question's writer asks nothing again, and the reader serves every writer's rows,
an answer under the question's current prompt version first, then the newest filing. Every call writes one row to the request log (the
question, the company, the chunk, and `ok`, `unusable reply` or the error with its words). One asker at a time,
whoever started the run (the lock `sec_reads_ask`, and for each EVREN request the lock `evren_turn`, which an hourly News job takes in between); a question is finished and in Parquet before the next one is
planned, so registration order is run order. Inside one question the companies are asked by CIK, unless it names an `order`:
`earnings.call` asks the watch lists first, then every company by its next report day (#2719). A question with
`stamp_reading` keeps in its answer when, by which run and by which model it was read (`answer.read`); a recheck moves
`fetched_at` and `run_id` and leaves that alone. A recheck also leaves a row alone, counted `text_moved`, when its text
moved or, for `earnings.call`, when it marked a previous promise or its officer change carries other 8-K 5.02 lines
(`Question.same_context`, #3340). A writer that is down (a 429 after the client's own retries, a 5xx, a capacity
refusal waited out) skips that writer's questions and does **not** fail the run (`reads.outage`): every company stays
stale for the next pass and the note names the writer, because a failed run exits 1 and the chain behind it does not
run that night. A rejected key still fails it, and a run whose first five replies are all unusable stops as failed and
stores none of them; a key at three attempts is tried once more after 30 days; and nothing is asked while the
live table holds more `ok` answers than the Parquet tree (a lost tree must not start a full re-read). **No mass
re-read without the owner's word:** a run asks by itself only a company's new filing and a retry; a DeepSeek question at most
200 companies a day (`RC_SEC_READS_DAY_CAP`; the owner's number, 16 Nov 2026), going on the next day, and an
EVREN question with no day cap, because EVREN has no quota; a changed prompt, a re-cut text, a question's first pass and more than `NEW_COMPANY_LIMIT` (100) companies with no answer at all in one run (a change of scope, not a company's first report) wait for a request that says `"reread": true` (the
CLI's `--reread`), or `"reread": ["debt.note"]` (`--reread debt.note`) for the named questions only. The run writes and converts every answer inside the ask lock and hands the builder no raw file.
**The daily check runs at night:** the dataset's day starts at 19:00 New York (`reads.DUE_FROM_NY`), so the hourly
pass that finds it due is 19:05 New York, 01:05 Amsterdam (the owner, 16 Nov 2026), once its file's automation is on
and a first run was started by hand. The Settings page and the Grafana RC Fetch board show that next pass and the
dataset's `limits` line (EVREN no day cap, DeepSeek 200 companies a day).
**It is also a job of its own:** the registry row RC-SEC-Read (`core/automations.py`, unit `life-rc-sec-read`, daily
01:10 Amsterdam, 90 min limit) runs `rcdata.build run --once --dataset sec/reads`, so the check has a row on the
Settings page and on the Grafana Jobs board, and it runs whatever the file's automation says. 01:10 is five minutes
after the hourly pass, so the two never start together.
A question's
input may carry its own ready user messages (`Input.messages`) when a plain 60,000-character slice is not what
its prompt sends. A transient error (a timeout, a 5xx) gives up on that company only, with no attempt counted,
and stops the run at the fifth such company. A question may name `max_calls`, the most calls one run sends for it
(a DeepSeek question must); the companies past it wait for the next run. An unusable reply is counted on its key; after three the company waits for a new
filing or prompt, and a `partial` answer is never replaced by an `empty` one. Parquet: one partition per question,
`parquet/sec/reads/question=<id>/answers.parquet`, plus one raw file per run under `raw/sec/reads/`; the Parquet
tree is the durable copy of the answers.
A run stores what it has every 10 minutes (`asker.KEEP_S`) and when it ends, so a power cut costs minutes of answers (#3504).

### A past day, for backtests (`rcdata/as_known.py`, #3019)
The stores keep no history of their own figures: a served row is today's version of the past, and `first_value` follows
today's rules too. The raw files are the record. SEC company facts and Compustat keep every day's answer in a file of its
own, and a later day's read never touches it, so `as_known.facts(ciks, day)` and `as_known.prices(ids, first, day)`
give what our store knew before `day` opened (exchange rates excepted: those are today's): SEC facts for any day
(before a company's own first read, 5 Nov 2026 at the earliest, by the filing date: what the public knew), Compustat
closes and share counts from 28 Oct 2026. Only backtests read it. What a board showed on that day also needs the code of
that day, so the commits on `main` are part of the record. A change that deletes or overwrites raw files loses the past
for good.

## Migration
- **In-store schema evolution (ongoing).** `docs/plan_store_schema_evolution.md`
  documents which columns are selectable vs JSON, and why. `_ensure_table` in
  `core/rawstore.py` self-heals a store that predates a MANIFEST column: it
  emits `ALTER TABLE … ADD COLUMN` for anything missing, so a schema addition
  never turns into a silent no-op + `Binder Error` on the next write. The store
  is **durable, not disposable** — do not delete it. A live store
  is upgraded in place by `_ensure_table`. It fixes only the missing column. A
  retyped column, a changed `PRIMARY KEY` and a live column the MANIFEST no
  longer has are **not** migrated; they are recorded and logged once per
  process (#285) and listed by `rawstore.schema_drift()` (`db`, `table`, `kind`
  = `type` / `key` / `extra_column`, `column`, `live`, `manifest`). The schema
  apply of a process (`ensure_all_tables`, the first store call, read-write)
  also keeps what it saw in `store_meta`, key `schema_drift` (#312): value
  `{"recorded_at": <UTC>, "drift": [<those dicts>]}`, written only when the
  list differs from the stored one, so a store with drift gets the row, a
  store whose drift is gone gets an empty list, and a fresh or unchanged store
  writes nothing. It is the latest record, not a history (the log keeps that);
  a failed write is logged and never fails the store call, and with
  `RC_STORE_AUTO_ENSURE=0` nothing is written. Nothing migrates by
  itself, with one exception the log names: a table whose `compress` columns
  are still text is rebuilt from the MANIFEST right after the check, which
  replaces every difference it found (an extra column's data is dropped) and
  removes that table's records from `schema_drift()`.
  `core/tests/test_rawstore_schema_drift.py` also builds a fresh store
  from the MANIFEST and fails when a table's `PRIMARY KEY` differs from its
  declared `key` (the replace-mode tables without a constraint are listed
  there).

## Backups, restore and compaction
- **One weekly job (avo, 8 Nov 2026)** — `python -m revenuechaser.rcdata backup`, registry row RC-Backup-Weekly
  (Sunday 03:30, unit `life-rc-backup-weekly` from the home-server repository, 60 min limit). Everything goes to the
  HDD under `RAW_STORE_BACKUP_DIR` (an empty value is refused: exit 2, nothing written) as `weekly-v2/<step>/`, one
  folder and one `.manifest.json` per step (the sha256, size and table fingerprints of every copy kept, the step's
  `last_run`, `last_ok` and `last_error`). Of every file the newest 4 copies stay, the oldest deleted only after
  the new copy verified. Nothing leaves the machine. Raw downloads and Parquet are not copied: they are fetched
  again. A step that fails is logged and the other steps still run; the exit code is then 1. A failed copy leaves
  nothing (no `.tmp`, no manifest entry) and prunes nothing. The steps, in the order they run:
  - `duckdb` — the DuckDB files the builder writes from Parquet (`serving.KINDS`), each copied from one open handle
    of the live file, verified by row count and `sum(hash(row))` per table, then renamed. `rcdata backup
    --only <kind>` takes a copy by hand before a deploy; it is tagged `manual`, kept on its own count (1) and never
    costs a weekly copy.
  - `boards` — the board-result DuckDBs the dashboard writes live: `raw`, `edgar`, `history` and `prices` while they
    exist, and every `<RC_STORE_DIR>/boards/<board>.duckdb` (DECISIONS S6). Each is first `CHECKPOINT`ed through
    `rawstore`'s peer-lock budget (a dashboard holding the file is waited out), so the `.wal` is in the main file,
    then copied and verified like a `duckdb` copy; the manifest records the file's `store_schema` version.
  - `ops` — the operational state, only the tables worth keeping: the watch lists (`watchlist_*` and their changes),
    `dataset_schedule`, `dataset_slot`, `kind_fetch_hours`, `switch`, `kind_automation`, `dataset_automation`, `job_runs2`, `board_setting_change`. The queue, the read log, the
    counters and the check rows are left empty in the copy. On `ops.sqlite` SQLite's online backup API, built on
    local storage and copied once finished; on Redis a filtered snapshot written in one transaction and compared row
    for row.
  - `uw-raw` — the raw files no provider serves again: `<MARKET_RAW_DIR>/raw/uw/` (Unusual Whales keeps no history)
    and the SPX Gamma tree, into `uw-raw/<ISO week>/`. A file unchanged since last week's folder is hard-linked to
    that copy, so four weeks cost one copy plus the new days; a new or changed file is copied and verified by size
    and SHA-256; a file modified in the last 10 minutes waits for the next run; a `.json` that is not valid JSON
    never replaces a copy that is. The newest 4 week folders stay.
  - `edgar-docs` — the `edgar_docs/` tree as one verified zip (member CRCs and the document count); an unchanged
    tree (same `stat` fingerprint in the zip comment) keeps the newest zip instead of zipping again.
- **One daily step (avo, 17 Nov 2026, decision C of the spine classification plan)** — `rcdata backup --only
  watchlists-daily`, never part of the weekly run: a copy of `boards/watchlists.duckdb` (avo's own lists, which
  nothing rebuilds) into `weekly-v2/watchlists-daily/`, checkpointed and verified like a `boards` copy, tagged
  `daily`, the newest 7 kept. A day the file is unchanged (its table fingerprints equal the newest daily copy's)
  writes no copy and still records a good run. The weekly `boards` copy of the same file goes on. Its card row is
  red once the last good run is older than 2 days. It runs every day at 03:10 (avo, 18 Nov 2026) as registry row
  RC-Backup-Watchlists-Daily (unit `life-rc-backup-watchlists-daily` from the home-server repository, 15 min limit),
  held by the Backup switch like the weekly job.
- **What shows it** — the Data/Health "Weekly backups" card (each step's last good run and the error of a failed
  one, the newest copy of every file and how many are kept; amber past 8 days, red past 15) and the Health strip's
  backup alert; the home-server health board and Grafana read the same manifests per step.
- **Restore** — `python -m revenuechaser.rcdata restore --step <step> (--file <name> | --latest [KIND])
  (--into <dir> | --live)`. Every restore first verifies the copy against its manifest (sha256, size, the recorded
  table fingerprints or the kept tables' row counts); an unknown or changed copy is refused and nothing is written.
  `--into <dir>` writes the verified copy there (a `uw-raw` week as the whole folder) and touches nothing live.
  `--live` puts a `duckdb` or `boards` copy in place of its live file: it refuses while a RevenueChaser process
  uses that store or a `<name>.duckdb.wal` lies beside the target (#214: DuckDB would replay it on top of the
  restored file), keeps the current file as `<name>.duckdb.pre-restore`, copies and fingerprints the result.
  `ops --live` is a step by hand: on Redis `python -m revenuechaser.rcdata.ops_copy --sqlite <copy>` into an EMPTY
  namespace (emptying one is a delete and needs avo's word); on `ops.sqlite` copy the file into place with the
  dashboard stopped. `uw-raw` and `edgar-docs` are restored `--into` a folder and moved (or unzipped) by hand.
- **The drill** — `python -m revenuechaser.rcdata restore-check` (unit `life-rc-restore-check`, the first Sunday of
  the month 02:30) restores the newest `ops` copy and the newest board copy into a scratch folder, verifies both the
  way a restore does, removes what it wrote and exits 2 on any mismatch; the home-server health board shows it.
  Once a quarter, by hand (about 30 minutes): restore the newest `boards` and `duckdb` copies `--into` a scratch
  folder, start a dashboard on it (`RC_STORE_DIR` and `RC_MARKET_DIR` pointed there, another port) and open the
  Relatedness and Settings boards.
- **The start gate (#212)** — no live write without a fresh verified backup. `rcdata/backup.py`
  `stale_problem()` reads `weekly-v2/duckdb/.manifest.json`'s `last_ok` (stamped only by a run in which every copy
  verified) and answers one sentence when the newest verified copy is older than `backup.STALE_DAYS`, or when
  there is none. `rcdata/build/base.py` `backup_problem()` is the builder's name for it: the CLI reads it once
  before the writer turn and exits 3 without touching the store (a stale copy never becomes fresh by waiting), and
  `POST /api/build/request/<dataset>` refuses a Settings Fetch or Backfill press with 409 so nothing sits in the
  queue that the builder would refuse. A fetch-only run is not gated: it opens no serving file. That is both
  `--no-duckdb` and the hourly `--fetch-only` pass, which took the gate and the builder lock until #1541 and so
  lost a `:45` window whenever any job lock was held (a refused tick writes no check row, and `due._fetch_hour`'s
  one retry fires only on a `failed` row).
  Pause, Resume, the switches and the timer are not gated either — they only stop writes. Silent where no backup
  folder is configured (a developer's machine, CI) and where `RC_BUILD_BACKUP_GATE=0` turns it off.
- **What is not pruned** — the old `market/`, `market-heavy/`, `weekly/`, `spx_gamma_mirror/` and snapshot files
  the retired nightly jobs left in `RAW_STORE_BACKUP_DIR` (about 55 GB on 8 Nov 2026) are not touched by the weekly
  job, which only looks inside `weekly-v2/`. Removing them is a deliberate step on avo's word.
- **Compaction** — DuckDB re-uses freed blocks but never shrinks the file, so
  every `replace_all`/DELETE leaves it larger than its data. With the dashboard
  and scheduled jobs stopped: `python -m revenuechaser.scripts.compact_store`
  (applies the manifest first, then `COPY FROM DATABASE` into a fresh file,
  verifies row counts, swaps; the old file stays as `<name>.duckdb.pre-compact`
  until you delete it). On the live store: raw 591 → 429 MB, edgar 507 → 81 MB.

## Traps found in the field

Each of these cost a wrong result or a wrong report once and stood only in a work note (claude-coordinator cleanup of
29 Nov 2026). They are written here so the next change reads them with the code.

### A provider field that describes the document, read as if it described the row

`fp` in SEC companyfacts is the fiscal period of the **filing**, not of the fact. `_annual_facts`
(`core/providers/sec_edgar.py`, `rcdata/build/fundamentals/facts.py`) gated on `fp == "FY"`, so a filer whose 10-K
stamps a quarter there lost every annual fact of every field, not one year of one tag (#105). The fix (PR #1165,
`3bb9ce94`) fills such a year add-only: only where no tag reports that year under `fp: "FY"`, only from
`_ANNUAL_FORMS`, only over 330 days, newest filing per year. `form`, `filed` and `frame` are the same family: before
filtering on any of them, check whether the value belongs to the document or to the row.

### The reporting currency is a strict majority, never the presence of a currency

A filer that reports in its own currency and is not an IFRS filer (FTS, TRP, EMA in CAD; MFG, LGPS, PCLA, LAWR in
JPY) lost every money fact, because only the `USD` unit was read (#105, PR #1332). `reporting_currency` and
`gaap_in_usd` (`rcdata/build/fundamentals/facts.py`) convert such a filer with the IFRS reader's own rates: a flow at
the mean daily rate of its span, a balance at its last day's rate (avo, 15 Nov 2026). The gate is a **strict
majority** of the money facts an annual report carries. A plurality is not a majority: a filer split three ways
states no reporting currency and nothing is converted. The reason is the per-period rule that lets the reporting
currency win: converting a currency a domestic filer merely mentions would let that one figure take the span of a
real USD fact.

A filer that **moved to USD** is the other side of that rule (#2840). When its newest annual report is mostly in USD, a
USD figure of any report that is mostly in USD is its own figure: it wins over a converted one of the same report or of
an older one. KMDA's 2024 revenue, tagged in ILS by mistake, was served as 2.7 bn beside the 161 m of its next report. A
USD figure in a report that is mostly in another currency stays a translation, however late it is filed. A
converted debt line and one the filer restated in USD since are not summed: the total is unknown.

### Setting a dataset's start time can silently drop its hold

The one surface that sets a start time is `POST /api/build/schedule/<dataset>/cadence`. It is not a slot-only route:

- `cadence` is required, so a slot change must send the dataset's current cadence back or it changes the cadence.
- `next_due` left out of the body becomes empty and the handler calls `ops.schedule_set(dataset, cadence, hold or
  None)`: **an absent `next_due` deletes an existing hold.** Read it first and send it back unchanged.
- `at` left out leaves the start as it is; `at: ""` drops the `dataset_slot` row, which is also the rollback. `day`
  matters only for a weekly cadence.

Read the current values with `ops.slot_get(<dataset>)`, not from the dashboard JSON: `GET /api/build/datasets?detail=1`
has no `slot` key and exposes the slot as `start_at` and `start_day`, so a reader that looks for `slot` reports
"slot null" for a dataset whose slot is set (this happened on 26 Nov 2026). The write lands in the ops store, not in
a serving DuckDB, so the backup it needs is an ops backup. On homesrv the live ops store is Redis (`RC_REDIS_URL`);
`ops.sqlite` there has no `dataset_slot` table, and `ops.slot_get()` reads whichever backend is selected.

### The fetch hour gate, as the journal shows it

A serving file's fetch hours live only in its own `kind_fetch_hours` row (#1531). The hour gate writes one of two
lines: `hour gate kind_fetch_hours HH,HH` for a dataset it lets through, and `not due (... is fetched at HH:45 ...
(kind_fetch_hours))` for one it refuses. A row that does not parse raises: a fetch never falls back to hourly. A
failed fetch gets one retry the hour after. The hourly `--fetch-only` pass runs outside the build gate (#1550).

