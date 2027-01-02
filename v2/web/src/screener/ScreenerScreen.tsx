/** The generic screener (Fundamentals plan step 3), at `?view=board&board=<key>`: a board's `layout` + `data`. What is one
 * board's own (texts, parts, sliders, refresh route) comes from its kit (`kit.ts`, `kits.ts`), never from an import here.
 *
 * The envelope is fetched and its rows are built in the hub's worker (rule R6, `select.ts`); this screen draws the
 * tabs as one segmented control (W5), the open tab's table with the sort in the URL (W20), and a row click opens
 * the detail rail. The filter bar (step 4, W6) narrows the open tab's rows with v1's filters (`filters.ts`); its meta
 * and the scanned universe's size come from the layout's head part. Step 5 adds the SCAN panel and problems (W2, W3),
 * the "About these figures" fold (W4), the rail's fixed sections (W14, W15), v1's state texts (W18), the Turnaround
 * pool (W16) and the footer line (W19), all from the kit. Step 5b: the symbol tile opens the watch-list
 * sheet, on the main table, the Turnaround rows and the rail's card (W11, `watch.tsx`). Step 6: the status bar
 * carries the screen's cost (R10), and a list over 200 rows is windowed by `DataTable` (R4).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { ColumnSpec, PanelSpec, SortDirection, TableBody } from '../board/envelope';
import {
  AppBar,
  CommandBox,
  DataTable,
  DetailRail,
  FilterBar,
  Notice,
  RowCard,
  ScreenToolbar,
  SegmentedControl,
  Shell,
  SkeletonRows,
  StatusLine,
} from '../components';
import type { FromWorker } from '../hub/messages';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import { FilterEditor } from './editors';
import { runRefresh } from './refresh';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, scopeSentence, themeNodes, toDate, without, type FilterMeta, type FilterRow, type FilterState } from './filters';
import { useNarrow } from '../components/table';
import { useBoardFilters } from './filterState';
import { UNIVERSE_JOBS, V2_BOARDS, askedFrom, boardFrom, openBoard } from '../components/boards';
import type { ScreenKit } from './kit';
import { SCREEN_KITS } from './kits';
import { AddMenu, hiddenFrom, useHidden } from '../components/add';
import { useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { ScreensRail, criteriaOf } from './ScreensRail';
import { columnsAt, type ScreenerView } from './select';
import { panelName, useWatchLists, WatchSheet } from './watch';

type Obj = Record<string, unknown>;

type Loaded =
  | { status: 'loading' }
  /** The door has no envelope yet (404); `why` is the sentence, null until the job list answered. */
  | { status: 'no data'; why: string | null }
  | { status: 'down'; detail: string }
  | { status: 'ready'; view: ScreenerView | null; runId: string; asof: string | null; cost: Cost };

/** v1 `core/scan_quality.py` `no_data_message("universe_loading")`; the jobs that load it are `UNIVERSE_JOBS`. */
const UNIVERSE_LOADING_TEXT = 'Loading universe… the board fills in when the universe job finishes.';
const JOB_POLL_MS = 5000;

const ask = (path: string) => fetch(`/api/v1/proxy/api/${path}`, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))));

/** Whether a job that loads the universe is queued or running; a job list that cannot be read says no. */
const universeJob = () =>
  ask('jobs')
    .then(({ jobs = [] }: { jobs?: Array<{ module?: string; status?: string }> }) =>
      jobs.some((job) => UNIVERSE_JOBS.includes(job.module ?? '') && ['queued', 'running'].includes(job.status ?? '')))
    .catch(() => false);
/** Whether there is no universe yet; a store that cannot be read has none either, as in v1 (`_universe_loading`). */
const noUniverse = () => ask('settings/tickers').then(({ tickers = [] }: { tickers?: unknown[] }) => tickers.length === 0).catch(() => true);

type Cost = { doorMs: number; workerMs: number; wireBytes: number };

/** The budgets the status bar marks amber over (plan section 3.4, R10; F4's 300 kB gzip envelope). */
const BUDGET = { doorMs: 50, wireKb: 300, heapMb: 300 };

function heapMb(): number | null {
  // Chromium only (`performance.memory` is not standard); elsewhere the item says so.
  const memory = (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory;
  return memory === undefined ? null : memory.usedJSHeapSize / 1_048_576;
}

/** The status bar's cost items (R10): requests, the door's latency, the worker's time, the envelope, the heap. */
export function costItems(cost: Cost | null, requests: number, heap: number | null) {
  const kb = cost === null ? null : cost.wireBytes / 1024;
  return [
    { label: 'requests', value: String(requests) },
    { label: 'door', value: cost === null ? '—' : `${Math.round(cost.doorMs)} ms`, over: cost !== null && cost.doorMs > BUDGET.doorMs },
    { label: 'worker', value: cost === null ? '—' : `${Math.round(cost.workerMs)} ms` },
    // 0 bytes is a 304 from the browser's cache: nothing crossed the wire.
    { label: 'envelope', value: kb === null ? '—' : kb === 0 ? 'cached' : `${Math.round(kb)} kB`, over: kb !== null && kb > BUDGET.wireKb },
    { label: 'JS heap', value: heap === null ? 'not given by this browser' : `${Math.round(heap)} MB`, over: heap !== null && heap > BUDGET.heapMb },
  ];
}

/** `Quality-growth 555` — the tab's label carries its row count (W5). */
export function tabLabel(title: string, rows: number): string {
  return `${title} ${rows}`;
}

/** v1 filters only its main list, the first table panel (Quality-growth); another tab shows every row
 * and draws no filter bar, so a bar is never on screen with its filters ignored. `every`: the kit's `filterEveryTab`. */
export function filtersApply(tables: readonly PanelSpec[], open: PanelSpec | undefined, every = false): boolean {
  return open !== undefined && (every || open === tables[0]);
}

/** A sort carries over to another tab only when that tab has the column (`price.d1` by its head key). */
export function sortFor(sort: Sort | null, columns: readonly ColumnSpec[]): Sort | null {
  if (sort === null) return null;
  const head = sort.key.split('.')[0];
  return columns.some((c) => c.key === head) ? sort : null;
}

const NO_RAILS: Record<string, Obj> = {};
const NONE_KEPT: Record<'screens' | 'rail', readonly string[]> = { screens: [], rail: [] };
const POOL_GROUPS = [{ key: '', label: '' }, { key: 'pool', label: '' }];

/** W8: the 1884 px laptop has room for the Sector column. */
const WIDE = '(min-width: 1884px)';
function useWide(): boolean {
  const [wide, setWide] = useState(() => window.matchMedia?.(WIDE).matches ?? false);
  useEffect(() => {
    const list = window.matchMedia?.(WIDE);
    if (list === undefined) return;
    const on = () => setWide(list.matches);
    list.addEventListener('change', on);
    return () => list.removeEventListener('change', on);
  }, []);
  return wide;
}

/** The skeleton's columns while the layout is not in yet: W8's eleven at 1187 px (contract §8, plan X3). */
const SKELETON_WIDTHS = ['4%', '14%', '12%', '8%', '8%', '10%', '10%', '7%', '9%', '6%', '6%'];

export default function ScreenerScreen() {
  const board = boardFrom(window.location.search);
  const kit = SCREEN_KITS[board];
  return kit === undefined ? <Notice>This board is not drawn in v2 yet.</Notice> : <Screener key={board} board={board} kit={kit} />;
}

export function Screener({ board, kit }: { board: string; kit: ScreenKit }) {
  const search = window.location.search;
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState(0);
  const [sort, setSort] = useState(() => sortFromSearch(search));
  const [selected, setSelected] = useState<string | null>(null);
  // The company of the address: its list and its row open once the board is there; `away` is one no list holds.
  const [asked, setAsked] = useState(() => askedFrom(search));
  const [away, setAway] = useState<string | null>(null);
  const nowMs = useMemo(() => Date.now(), []);
  const [editing, setEditing] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [headData, setHeadData] = useState<Obj | null>(null);
  // The rows' entries by ticker, per detail part of a run: a refreshed run reads its parts again.
  const [details, setDetails] = useState<Record<string, Record<string, Obj>>>({});
  const detailsAsked = useRef(new Set<string>());
  const [showPool, setShowPool] = useState(false);
  const searchBox = useRef<HTMLInputElement>(null);
  const watch = useWatchLists(panelName(board));
  const [watchFor, setWatchFor] = useState<string | null>(null);
  const toggleWatch = (ticker: string) => setWatchFor((now) => (now === ticker ? null : ticker));
  // Every request this screen sends the door: the envelope, the watch lists, then the head and detail parts.
  const requests = useRef(2);
  const wide = useWide();
  const narrow = useNarrow();
  // REFRESH (D7 = B): while the job runs the toolbar reads `running`; when it is done the envelope and head reload.
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  // The board's sub-sections on the top strip (avo 10 Dec 2026): the screener, then Rules.
  const [section, setSection] = useState<'screener' | 'rules'>('screener');
  function refresh() {
    setRefreshing(true);
    setRefreshNote(null);
    void runRefresh(kit.refresh).then((note) => {
      setRefreshing(false);
      setRefreshNote(note);
      if (note === null) setReload((n) => n + 1);
    });
  }
  useJobEnds(board, () => setReload((n) => n + 1));

  useEffect(() => {
    let live = true;
    // The board fills in by itself: while a job that can write it runs, look again, and load once it has ended.
    async function waitForRun() {
      let none = true;
      for (let waited = false; ; waited = true) {
        const running = await universeJob();
        // Once there is a universe there is no need to read its whole list again.
        if (running && none) none = await noUniverse();
        if (!live) return;
        if (waited && !running) return setReload((n) => n + 1);
        setLoaded({ status: 'no data', why: running && none ? UNIVERSE_LOADING_TEXT : kit.noRun });
        if (!running) return;
        await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
      }
    }
    const worker = new Worker(new URL('../hub/worker.ts', import.meta.url), { type: 'module' });
    worker.onmessage = (event: MessageEvent<FromWorker>) => {
      const message = event.data;
      if (message.kind === 'down' && message.code === 404) {
        setLoaded({ status: 'no data', why: null });
        void waitForRun();
      } else if (message.kind === 'down') setLoaded({ status: 'down', detail: message.detail });
      else
        setLoaded({
          status: 'ready',
          view: message.views.screener as ScreenerView | null,
          runId: message.runId,
          asof: message.asof,
          cost: { doorMs: message.doorMs, workerMs: message.parseMs + message.selectMs, wireBytes: message.wireBytes },
        });
    };
    worker.postMessage({ board, url: new URL(`/api/v1/boards/${board}`, window.location.href).href, screener: true });
    return () => {
      live = false;
      worker.terminate();
    };
  }, [board, reload, kit]);

  const view = loaded.status === 'ready' ? loaded.view : null;
  const headKey = view?.head;

  // The head part: the filter meta and `universe_total`. Missing, the filters still work on the rows
  // and the sentence leaves the universe out.
  useEffect(() => {
    if (headKey === undefined) return;
    let live = true;
    requests.current += 1;
    fetch(new URL(`/api/v1/boards/${board}/part/${headKey}`, window.location.href).href)
      .then((response) => (response.ok ? response.json() : null))
      .then((part: { data?: Obj } | null) => {
        if (live && part?.data) setHeadData(part.data);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [board, headKey, reload]);

  const main = view?.panels.find((panel) => panel.body.kind === 'table');
  const mainRails = (main && view?.rails[main.id]) || NO_RAILS;
  const tuning = kit.useTuning?.({ board, headKey, head: headData, rails: mainRails, reload, onRequest: () => (requests.current += 1) });

  const universe = headData?.universe_total;
  const head = {
    universe: typeof universe === 'number' ? universe : null,
    meta: (headData?.filters ?? {}) as FilterMeta,
  };
  const tables = (view?.panels ?? []).filter((panel) => panel.body.kind === 'table');
  const open = tables[Math.min(tab, Math.max(tables.length - 1, 0))];
  const body = open?.body as TableBody | undefined;
  // v1 filters only the main list; a side list (no gates, index or theme) shows every row, as v1 does.
  const filtered = filtersApply(tables, open, kit.filterEveryTab);
  const retune = filtered ? tuning?.rows : undefined;
  const rows = useMemo(() => (body === undefined ? [] : retune === undefined ? body.rows : retune(body.rows)), [body, retune]);
  const facts: Record<string, FilterRow> = (open && view?.facts[open.id]) || {};
  // The menus list the names the filters apply to (the main list's, or every tab's) and the run's themes; undefined until
  // they are in (`useBoardFilters`).
  const every = kit.filterEveryTab ? view?.facts : undefined;
  const mainFacts = tables[0] && view?.facts[tables[0].id];
  const sectors = useMemo(
    () => (mainFacts === undefined ? undefined : gicsNodes(Object.values(every === undefined ? mainFacts : Object.assign({}, ...Object.values(every))))),
    [mainFacts, every],
  );
  const themes = useMemo(() => (headData === null ? undefined : themeNodes(head.meta.themes)), [headData, head.meta.themes]);
  const { filters, change, search: searchFor, linked, setLinked, notes } = useBoardFilters(board, kit.rules, sectors, themes);
  // v1: typing waits for a 150 ms pause before the rows are filtered again (`renderSoon`).
  useEffect(() => {
    const timer = setTimeout(() => searchFor(query), 150);
    return () => clearTimeout(timer);
  }, [query, searchFor]);
  const now = useMemo(() => toDate(head.meta.now) ?? new Date(nowMs), [head.meta.now, nowMs]);
  const mode = head.meta.earnings_mode === 'mark' ? 'mark' : 'filter';
  // Memoised: a keystroke in the search box renders before its 150 ms pause, and must not filter and sort again.
  const cardRails = (open && view?.rails[open.id]) || undefined;
  const cards = tuning?.cards ?? null;
  const outdated = kit.outdated(headData);
  // One rule for the list and for the menus' counts: a menu counts with its own filter left out (v1 `base`).
  const keeps = useCallback(
    (item: (typeof rows)[number], F: FilterState) => {
      if (!filtered) return true;
      const fact = facts[item.id];
      if (cards !== null && cardRails?.[item.id] !== undefined && !cards.has(item.id)) return false;
      // An old payload draws no rule filter, so none may hide a row (v1 `METHODS_ON`).
      return fact === undefined || passAll(fact, outdated === null ? F : without(F, 'rules'), now, mode);
    },
    [filtered, facts, now, mode, cardRails, cards, outdated],
  );
  const shown = useMemo(() => rows.filter((item) => keeps(item, filters)), [rows, keeps, filters]);
  // avo 12 Dec 2026 ("ekle"): each choice in an open menu with its count, as v1 shows it.
  const counts = useMemo(() => {
    if (editing === null) return undefined;
    const base = without(filters, editing);
    return facetCounts(editing, rows.filter((item) => keeps(item, base)).flatMap((item) => facts[item.id] ?? []), head.meta, now);
    // `head.meta` is rebuilt every render; its data is `headData`.
  }, [editing, rows, keeps, filters, facts, headData, now]);
  useEffect(() => {
    if (asked === null || view === null) return;
    setAsked(null);
    const lists = view.panels.filter((panel) => panel.body.kind === 'table');
    const holds = (list: readonly { id: string }[] | undefined) => list?.some((item) => item.id === asked) === true;
    const main = lists.findIndex((panel) => holds((panel.body as TableBody).rows));
    const at = main >= 0 ? main : lists.findIndex((panel) => holds(view.pools[panel.id]));
    if (at < 0) return setAway(asked);
    setTab(at);
    setSelected(asked);
    if (main < 0) setShowPool(true);
  }, [asked, view]);
  const pool = (open && view?.pools[open.id]) || [];
  const row = selected === null ? undefined : [...rows, ...pool].find((item) => item.id === selected);
  const rail = (open && selected !== null && view?.rails[open.id]?.[selected]) || null;
  const noData = kit.noData(headData);
  const side = kit.sideLists[body?.rowsFrom ?? ''];
  const barOn = body !== undefined && rows.length > 0 && filtered;

  // The selected row's detail part: the row's own where the board splits it (Swing), else the layout's one.
  const part = rail === null || !body?.detail ? null : kit.detailPart === undefined ? body.detail.part : kit.detailPart(rail);
  const runId = loaded.status === 'ready' ? loaded.runId : null;
  const detailKey = part === null || runId === null ? null : `${runId}/${part}`;
  // Fetched once a run, on the first click of a row in it (plan step 2b), and again for the open row after a Refresh.
  useEffect(() => {
    const asked = detailsAsked.current;
    if (detailKey === null || asked.has(detailKey)) return;
    asked.add(detailKey);
    requests.current += 1;
    // A refused or failed answer is asked again on the next row click, never kept as "no detail".
    fetch(new URL(`/api/v1/boards/${board}/part/${part}`, window.location.href).href)
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error(`HTTP ${response.status}`))))
      .then((p: { run_id?: string; data?: { tickers?: Record<string, Obj> } }) => {
        // A Fetch that landed since the table was read: its rules never stand under this run's scores.
        // The table is read again, so that both come from the newer run.
        if (p.run_id !== undefined && p.run_id !== runId) {
          setReload((n) => n + 1);
          throw new Error('a part of another run');
        }
        setDetails((now) => ({ ...now, [detailKey]: p.data?.tickers ?? {} }));
      })
      .catch(() => asked.delete(detailKey));
    // `selected` is here for the retry: another row of the same part asks again after a failure.
  }, [board, part, runId, detailKey, selected]);
  const labels = tables.map((panel) => tabLabel(panel.title, (panel.body as TableBody).rows.length));
  // Beside the open detail rail a 1187 px table has no room for every column: some step aside so that the others stand
  // whole (avo 23 Dec 2026), and the rail says them in full.
  // The phone's cards have a line for each column, so they keep them all.
  const railOpen = row !== undefined && !wide && !narrow;
  // One list for the board's tabs: a column taken off is off on every tab that has it.
  const [hidden, setHidden] = useHidden(board);
  // The stepped-aside columns ADD brought back, beside the saved screens and beside the detail; for this visit only.
  const [kept, setKept] = useState(NONE_KEPT);
  // A column the board no longer has is not saved: the server would refuse a bad id, and with it the whole view.
  // Before the board is here nothing is known yet, so the list is saved as it is.
  const known = (key: string) => tables.length === 0 || [...kit.wide, ...Object.values(kit.added ?? {}).flat(), ...tables.flatMap((panel) => (panel.body as TableBody).columns)].some((c) => c.key === key);

  // Saved views (#2187, avo "4B", "7A"): tab, sort, filters, search and the threshold sliders.
  const captured = (): ScreenState => ({ tab: open?.title ?? '', sort, filters, query, thresholds: tuning?.saved ?? null, hidden: hidden.filter(known) });
  const views = useScreenViews(
    board,
    captured,
    (state: ScreenState | null) => {
      const s = state ?? {};
      const at = tables.findIndex((panel) => panel.title === s.tab);
      setTab(at < 0 ? 0 : at);
      setSelected(null);
      const sorted = s.sort as { key?: unknown; direction?: unknown } | null | undefined;
      applySort(
        sorted && typeof sorted.key === 'string' && (sorted.direction === 'asc' || sorted.direction === 'desc')
          ? { key: sorted.key, direction: sorted.direction }
          : null,
      );
      const q = typeof s.query === 'string' ? s.query : '';
      change({ ...filtersFrom(s.filters, kit.rules), q }, true);
      setQuery(q);
      tuning?.restore(s.thresholds);
      setHidden(hiddenFrom(s.hidden));
      setKept(NONE_KEPT);
    },
  );

  // The saved screens stand beside the table once there is one (#2388); the open detail rail takes their place at 1187 px.
  const hasScreens = body !== undefined && views.names.length > 0 && noData === null;
  const railBeside = hasScreens && !railOpen;
  // At 1187 px some columns make room for the saved screens. ADD lists them unticked, and a tick brings one back.
  const steps = hasScreens && !wide && !narrow ? kit.besideScreens?.[body.rowsFrom ?? ''] : undefined;
  const aside = useMemo(() => (steps ?? []).filter((key) => !kept.screens.includes(key)), [steps, kept]);
  // The same beside the open detail, which takes more room: the web's added columns step aside there too.
  const railSteps = useMemo(() => {
    const from = body?.rowsFrom ?? '';
    return railOpen ? [...(kit.besideRail?.[from] ?? []), ...(kit.added?.[from] ?? []).map((c) => c.key)] : [];
  }, [railOpen, body, kit]);
  const off = useMemo(
    () => [...hidden, ...(railBeside ? aside : railSteps.filter((key) => !kept.rail.includes(key)))],
    [hidden, railBeside, aside, railSteps, kept],
  );
  const allColumns = useMemo(
    () => (body === undefined ? [] : [...columnsAt(body.columns, wide, kit.wide), ...(kit.added?.[body.rowsFrom ?? ''] ?? [])]),
    [body, wide, kit],
  );
  // The first column names the row: it is not in ADD's list and always shows (#2198).
  const columns = useMemo(() => allColumns.filter((c, index) => index === 0 || !off.includes(c.key)), [allColumns, off]);
  // A sort by a column that is off, or that this width has no room for, would order the rows with nothing to show why.
  // Opening the detail rail never changes the sort, on or off: the rows must not move under the click that opened it.
  const sortHead = sort?.key.split('.')[0] ?? '';
  const sortShows = ![...hidden, ...aside].includes(sortHead) && allColumns.some((c) => c.key === sortHead);
  // The pool stays under the list whatever the sort (v1): two groups with no header, each sorted within itself.
  const withPool = showPool && pool.length > 0;
  const tableRows = useMemo(() => (withPool ? [...shown, ...pool.map((item) => ({ ...item, group: 'pool' }))] : shown), [withPool, shown, pool]);

  function applySort(next: { key: string; direction: SortDirection } | null) {
    setSort(next);
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${searchWithSort(window.location.search, next)}${window.location.hash}`);
  }

  // The tabs sit on the filter bar's row when the bar is drawn (avo 10 Dec 2026: compact upper panels), else alone.
  const tabs = (
    <SegmentedControl
      label="Tab"
      options={labels}
      selected={labels[tables.indexOf(open)]}
      onSelect={(option) => {
        const next = labels.indexOf(option);
        setTab(next);
        setSelected(null);
        setAway(null);
        // A sort on a column the next tab lacks would sort nothing and stay in the URL: it is dropped.
        if (sort !== null && sortFor(sort, (tables[next]?.body as TableBody | undefined)?.columns ?? []) === null) applySort(null);
      }}
    />
  );

  // Without an envelope the board still has its name.
  const title = view?.title ?? V2_BOARDS.find((item) => item.key === board)?.name ?? board;
  // A screener board not in the v2 list still shows itself in the rail.
  const boards = V2_BOARDS.some((item) => item.key === board) ? V2_BOARDS : [...V2_BOARDS, { key: board, name: title }];
  const listed = filtered ? shown.length : null;
  return (
    <Shell
      boards={boards}
      active={board}
      onSelectBoard={openBoard}
      sections={{
        items: [
          { key: 'screener', name: title },
          ...(tuning?.rules === undefined ? [] : [{ key: 'rules', name: 'Rules' }]),
        ],
        active: section,
        onSelect: (key) => setSection(key === 'rules' ? 'rules' : 'screener'),
      }}
      appBar={
        <AppBar
          command={<CommandBox boards={boards} onPickBoard={openBoard} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
        <ScreenToolbar
          name={title}
          state={refreshing ? 'running' : loaded.status}
          count={shown.length}
          scope={view?.scope ?? ''}
          off={{
            ...(noData !== null || rows.length + pool.length === 0 || section === 'rules' ? { ADD: 'No table is on screen to add a column to' } : {}),
            ...views.off,
            ...(refreshing ? { REFRESH: 'A refresh is running' } : {}),
          }}
          layouts={views.layouts}
          add={
            <AddMenu
              label="Columns"
              items={allColumns.slice(1).map((c) => ({ id: c.key, label: c.label }))}
              hidden={off}
              onToggle={(id, show) => {
                const beside = railOpen ? 'rail' : 'screens';
                setKept({ ...kept, [beside]: show ? [...kept[beside], id] : kept[beside].filter((key) => key !== id) });
                // An untick of a column that steps aside here only lets it do so again; it stays on at other widths.
                if (show || !(railBeside ? steps : railSteps)?.includes(id)) setHidden(show ? hidden.filter((key) => key !== id) : [...hidden, id]);
              }}
            />
          }
          onRefused={setRefreshNote}
          onAction={(action) => {
            if (action === 'REFRESH') refresh();
            else views.onPress(action);
          }}
        />
        {views.dialog}
        </>
      }
      statusBar={
        <StatusLine
          rows={shown.length}
          running={loaded.status === 'loading' ? kit.loading : undefined}
          build={loaded.status === 'ready' ? `build ${loaded.runId.slice(0, 8)}` : 'build —'}
          asof={loaded.status === 'ready' ? loaded.asof ?? 'unknown' : 'unknown'}
          cost={costItems(loaded.status === 'ready' ? loaded.cost : null, requests.current, heapMb())}
        />
      }
      detail={
        row === undefined || body === undefined ? undefined : (
          <DetailRail title={String(row.cells.name ?? row.id)} ticker={row.symbol} onClose={() => setSelected(null)}>
            <RowCard columns={body.columns} row={row} formatCell={kit.cellText} renderCell={kit.renderCell} listCount={watch.count} onOpenWatchLists={toggleWatch} />
            {(tuning?.rail ?? kit.rail)(rail, (detailKey !== null && details[detailKey]?.[row.id]) || null, nowMs, headData)}
          </DetailRail>
        )
      }
    >
      {section === 'rules' && tuning?.rules !== undefined ? (
        <div style={{ gridColumn: '1 / -1', minWidth: 0 }} data-rc="screener">
          {tuning.rules(mainRails, listed)}
        </div>
      ) : (
      <div style={{ gridColumn: '1 / -1', minWidth: 0 }} data-rc="screener">
        {loaded.status === 'loading' && <SkeletonRows widths={SKELETON_WIDTHS} rows={12} running={kit.loading} />}
        {refreshNote !== null && <Notice tone="neg">{refreshNote}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {away !== null && <Notice>{`${away} is not on this board.`}</Notice>}
        {loaded.status === 'down' && <Notice tone="neg">{kit.didNotLoad(loaded.detail)}</Notice>}
        {loaded.status === 'no data' && loaded.why !== null && <Notice>{loaded.why}</Notice>}
        {loaded.status === 'ready' && view === null && <Notice>This board has no layout yet.</Notice>}
        {view !== null && (tuning?.scan ?? kit.scan)(headData, nowMs)}
        {outdated !== null && <Notice tone="amber">{outdated}</Notice>}
        {labels.length > 1 && !barOn && tabs}
        {side !== undefined && <p data-rc="turn-note">{side.note}</p>}
        {barOn && tuning?.lead}
        {barOn && (
          <FilterBar
            // The search box is on the row, so an empty search needs no chip (Dell measure, 10 Dec 2026: Search "").
            filters={barFilters(filters, head.meta, now, outdated === null ? kit.rules : null).filter((f) => f.id !== 'search' || f.on)}
            scope={scopeSentence(rows.length, head.universe)}
            onRemove={(id) => {
              if (id === 'search') setQuery('');
              change(without(filters, id));
            }}
            linked={linked}
            onLinked={setLinked}
            notes={notes}
            onClear={() => {
              change(defaults(kit.rules), true);
              setQuery('');
              setEditing(null);
            }}
            onOpen={(id) => (id === 'search' ? (setEditing(null), searchBox.current?.focus()) : setEditing(editing === id ? null : id))}
            openId={editing}
            onClose={() => setEditing(null)}
            lead={labels.length > 1 ? tabs : undefined}
            trail={
              <span className="rc-filter-search">
                <input
                  ref={searchBox}
                  className="rc-input"
                  type="search"
                  placeholder="Ticker / company"
                  aria-label="Search ticker / company"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </span>
            }
          >
            {editing !== null && (
              <FilterEditor
                id={editing}
                state={filters}
                onChange={change}
                meta={head.meta}
                now={now}
                sectors={sectors ?? {}}
                themes={themes ?? {}}
                rules={kit.rules}
                counts={counts}
                onDone={() => setEditing(null)}
              />
            )}
          </FilterBar>
        )}
        {body !== undefined && noData === null && kit.tabHead?.(body.rowsFrom, headData, nowMs)}
        {view !== null && side === undefined && filtered && cardRails && tuning?.sliders(cardRails, listed)}
        {filtered && tuning !== undefined && tuning.note !== null && <Notice tone="amber">{tuning.note}</Notice>}
        <div className="rc-screens-grid" data-rail={railBeside}>
        {railBeside && (
          <ScreensRail
            views={tuning === undefined ? views : { ...views, saved: Object.fromEntries(Object.entries(views.saved).map(([name, view]) => [name, { ...view, screen: { ...view.screen, thresholds: tuning.own(view.screen.thresholds) } }])) }}
            criteria={(state) => criteriaOf(state, kit, head.meta, now, tables[0]?.title ?? '')}
            now={captured()}
            count={shown.length}
          />
        )}
        {body !== undefined &&
          (noData !== null ? (
            <Notice>{noData}</Notice>
          ) : side !== undefined && rows.length === 0 && pool.length === 0 ? (
            <Notice>{side.empty}</Notice>
          ) : rows.length === 0 && side === undefined ? (
            <Notice>{kit.noMatch}</Notice>
          ) : shown.length === 0 && side === undefined ? (
            <Notice>{kit.noFilterMatch}</Notice>
          ) : (
            <DataTable
              columns={columns}
              rows={tableRows}
              groups={withPool ? POOL_GROUPS : undefined}
              sort={sortShows ? sort : null}
              onSortChange={applySort}
              onRowClick={(id) => {
                setSelected(id);
                setAway(null);
              }}
              openRow={selected ?? undefined}
              listCount={watch.count}
              onOpenWatchLists={toggleWatch}
              caption={open.title}
              fill
              formatCell={kit.cellText}
              renderCell={kit.renderCell}
              drawnText={kit.drawnText}
            />
          ))}
        </div>
        {side !== undefined && pool.length > 0 && (
          <button type="button" className="rc-button" onClick={() => setShowPool(!showPool)}>
            {kit.poolButton(showPool, pool.length)}
          </button>
        )}
        {watchFor !== null && (
          <WatchSheet key={watchFor} ticker={watchFor} watch={watch} onClose={() => setWatchFor(null)} />
        )}
        {view !== null && kit.about(headData)}
        {loaded.status === 'ready' && body !== undefined && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {kit.footer({ from: body.rowsFrom, shown: shown.length, total: rows.length, head: headData, asof: loaded.asof, nowMs, runId: loaded.runId })}
          </p>
        )}
      </div>
      )}
    </Shell>
  );
}
