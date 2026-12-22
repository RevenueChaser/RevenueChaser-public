/** The generic screener (Fundamentals plan step 3), at `?view=board&board=<key>`: a board's `layout` + `data`.
 *
 * The envelope is fetched and its rows are built in the hub's worker (rule R6, `select.ts`); this screen draws the
 * tabs as one segmented control (W5), the open tab's table with the sort in the URL (W20), and a row click opens
 * the detail rail. The filter bar (step 4, W6) narrows the open tab's rows with v1's filters (`filters.ts`); its meta
 * and the scanned universe's size come from the layout's head part. Step 5 adds the SCAN panel and problems (W2, W3),
 * the "About these figures" fold (W4), the rail's fixed sections (W14, W15), v1's state texts (W18), the Turnaround
 * pool (W16) and the footer line (W19, `FundParts.tsx`, `fund.ts`). Step 5b: the symbol tile opens the watch-list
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
import { barFilters, defaults, filtersFrom, gicsNodes, indexFamilies, passAll, scopeSentence, themeNodes, toDate, type FilterMeta, type FilterRow } from './filters';
import {
  LOADING_TEXT,
  NO_FILTER_MATCH_TEXT,
  NO_LIVE_FUNNEL_TEXT,
  NO_MATCH_TEXT,
  NO_TURN_TEXT,
  PRE_V6_TEXT,
  TURN_NOTE,
  didNotLoadText,
  fundFooter,
  noDataText,
  poolButton,
  preV6,
} from './fund';
import { V2_BOARDS, boardFrom, openBoard } from '../components/boards';
import { AboutFold, RailSections, RulesSection, ScanPanel, screenerCell, ThresholdSliders } from './FundParts';
import { clean, DEFAULT_PROFILE, loadActive, loadProfiles, thresholdsOf } from './profiles';
import { AddMenu, hiddenFrom, useHidden } from '../components/add';
import { useScreenViews, type ScreenState } from '../components/views';
import { columnsAt, funnelAt, SECTOR_COLUMN, type FundMatrix, matrixChecked, movedSliders, screenerText, type ScreenerView, slidersFrom } from './select';
import { useWatchLists, WatchSheet } from './watch';

type Obj = Record<string, unknown>;

type Loaded =
  | { status: 'loading' }
  | { status: 'down'; detail: string }
  | { status: 'ready'; view: ScreenerView | null; runId: string; asof: string | null; cost: Cost };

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

/** v1 filters only its main list, the first table panel (Fundamentals' Quality-growth); another tab shows every row
 * and draws no filter bar, so a bar is never on screen with its filters ignored. */
export function filtersApply(tables: readonly PanelSpec[], open: PanelSpec | undefined): boolean {
  return open !== undefined && open === tables[0];
}

/** A sort carries over to another tab only when that tab has the column (`price.d1` by its head key). */
export function sortFor(sort: Sort | null, columns: readonly ColumnSpec[]): Sort | null {
  if (sort === null) return null;
  const head = sort.key.split('.')[0];
  return columns.some((c) => c.key === head) ? sort : null;
}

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
  const search = window.location.search;
  const board = boardFrom(search);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState(0);
  const [sort, setSort] = useState(() => sortFromSearch(search));
  const [selected, setSelected] = useState<string | null>(null);
  const nowMs = useMemo(() => Date.now(), []);
  const [filters, setFilters] = useState(defaults);
  const [editing, setEditing] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [headData, setHeadData] = useState<Obj | null>(null);
  // The live funnel's input (`fund-matrix`): asked for once the thresholds open or move; null until it loads and checks.
  const [matrixPart, setMatrix] = useState<unknown>(null);
  // The matrix was asked for and its answer is in, or failed: until then a moved slider is only waiting (#2176 L19).
  const [matrixAnswered, setMatrixAnswered] = useState(false);
  const [wantMatrix, setWantMatrix] = useState(false);
  const [countries, setCountries] = useState<Record<string, Obj> | null>(null);
  const countriesAsked = useRef(false);
  const [showPool, setShowPool] = useState(false);
  const searchBox = useRef<HTMLInputElement>(null);
  const watch = useWatchLists();
  const [watchFor, setWatchFor] = useState<string | null>(null);
  const onList = (ticker: string) => watch.held.has(ticker);
  // Every request this screen sends the door: the envelope, the watch lists, then the head and countries parts.
  const requests = useRef(2);
  const wide = useWide();
  // REFRESH (D7 = B): while the job runs the toolbar reads `running`; when it is done the envelope and head reload.
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  // The board's sub-sections on the top strip (avo 10 Dec 2026): the screener, then Rules.
  const [section, setSection] = useState<'screener' | 'rules'>('screener');
  // The profile in use last time comes back (avo 11 Dec 2026); Default is the scan's own thresholds.
  // null is Default: the thresholds the last scan ran with, known once the head loads.
  const [picked, setThresholds] = useState<Record<string, number> | null>(() => {
    const profiles = loadProfiles();
    const active = loadActive(profiles);
    return active === DEFAULT_PROFILE ? null : thresholdsOf(active, profiles);
  });

  function refresh() {
    setRefreshing(true);
    setRefreshNote(null);
    void runRefresh().then((note) => {
      setRefreshing(false);
      setRefreshNote(note);
      if (note === null) setReload((n) => n + 1);
    });
  }

  // v1: typing waits for a 150 ms pause before the rows are filtered again (`renderSoon`).
  useEffect(() => {
    const timer = setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 150);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const worker = new Worker(new URL('../hub/worker.ts', import.meta.url), { type: 'module' });
    worker.onmessage = (event: MessageEvent<FromWorker>) => {
      const message = event.data;
      if (message.kind === 'down') setLoaded({ status: 'down', detail: message.detail });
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
    return () => worker.terminate();
  }, [board, reload]);

  const view = loaded.status === 'ready' ? loaded.view : null;
  const headKey = view?.head;

  // The head part (`fund-head`): the filter meta and `universe_total`. Missing, the filters still work on the rows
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

  // The scan's own thresholds (`fund-head.thresholds`, a saved setting or config): the sliders' Default.
  const start = useMemo(() => slidersFrom(headData?.thresholds), [headData]);
  const thresholds = picked ?? start;
  const moved = movedSliders(thresholds, start).length > 0;
  const askMatrix = wantMatrix || moved;
  useEffect(() => {
    if (headKey !== 'fund-head' || !askMatrix) return;
    let live = true;
    requests.current += 1;
    fetch(new URL(`/api/v1/boards/${board}/part/fund-matrix`, window.location.href).href)
      .then((response) => (response.ok ? response.json() : null))
      .then((part: { data?: unknown } | null) => {
        if (live) setMatrix(part?.data ?? null);
      })
      .catch(() => undefined)
      .finally(() => {
        if (live) setMatrixAnswered(true);
      });
    return () => {
      live = false;
    };
  }, [board, headKey, reload, askMatrix]);
  // Checked against the scan's own thresholds, so a scan that ran at saved settings still loads.
  const matrix = useMemo<FundMatrix | null>(() => (matrixPart === null ? null : matrixChecked(matrixPart, start)), [matrixPart, start]);
  const scanFunnel = useMemo(() => (matrix === null ? null : funnelAt(matrix, start)), [matrix, start]);
  const nowFunnel = useMemo(() => (matrix === null ? null : moved ? funnelAt(matrix, thresholds) : scanFunnel), [matrix, moved, thresholds, scanFunnel]);

  const universe = headData?.universe_total;
  const head = {
    universe: typeof universe === 'number' ? universe : null,
    meta: (headData?.filters ?? {}) as FilterMeta,
  };
  const tables = (view?.panels ?? []).filter((panel) => panel.body.kind === 'table');
  const open = tables[Math.min(tab, Math.max(tables.length - 1, 0))];
  const body = open?.body as TableBody | undefined;
  const rows = body?.rows ?? [];
  const facts: Record<string, FilterRow> = (open && view?.facts[open.id]) || {};
  const now = useMemo(() => toDate(head.meta.now) ?? new Date(nowMs), [head.meta.now, nowMs]);
  const mode = head.meta.earnings_mode === 'mark' ? 'mark' : 'filter';
  // v1 filters only the main list; the Turnaround tab (no gates, index or theme) shows every row, as v1 does.
  const filtered = filtersApply(tables, open);
  // Memoised: a keystroke in the search box renders before its 150 ms pause, and must not filter and sort again.
  const cardRails = (open && view?.rails[open.id]) || undefined;
  // One rule for the list and for the Index menu's counts: the menu counts with the index filter left out (v1 `base("index")`).
  const keeps = useCallback(
    (item: (typeof rows)[number], F: typeof filters) => {
      if (!filtered) return true;
      const fact = facts[item.id];
      // avo 11 Dec 2026: a moved threshold slider filters the list too ("slider değişince ne oluyor görebileyim").
      // With the matrix, the list is what the scan would keep at these thresholds (decision F1). Without it the list
      // stays as scanned (#2176 L6: any other rule would not be the scan's) and a line over it says so (L19).
      const card = cardRails?.[item.id];
      if (nowFunnel !== null && moved && card !== undefined && !nowFunnel.cards.has(item.id)) return false;
      return fact === undefined || passAll(fact, F, now, mode);
    },
    [filtered, facts, now, mode, cardRails, nowFunnel, moved],
  );
  const shown = useMemo(() => rows.filter((item) => keeps(item, filters)), [rows, keeps, filters]);
  // avo 12 Dec 2026 ("ekle"): each index in the menu with its count, as v1 shows it.
  const indexCounts = useMemo(() => {
    if (editing !== 'index') return undefined;
    const counts: Record<string, number> = { all: 0 };
    const label = (k: string) => head.meta.index_labels?.[k] ?? k;
    for (const item of rows) {
      if (!keeps(item, { ...filters, index: 'all' })) continue;
      counts.all += 1;
      const mine = facts[item.id]?.index ?? [];
      for (const k of mine) counts[k] = (counts[k] ?? 0) + 1;
      // A folder counts a name once, however many of the family's indexes carry it.
      for (const f of indexFamilies(mine, label)) counts[`family:${f.family}`] = (counts[`family:${f.family}`] ?? 0) + 1;
    }
    return counts;
  }, [editing, rows, keeps, filters, facts, head.meta.index_labels]);
  const sectors = useMemo(() => gicsNodes(Object.values(facts)), [facts]);
  const themes = useMemo(() => themeNodes(head.meta.themes), [head.meta.themes]);
  const pool = (open && view?.pools[open.id]) || [];
  const row = selected === null ? undefined : [...rows, ...pool].find((item) => item.id === selected);
  const rail = (open && selected !== null && view?.rails[open.id]?.[selected]) || null;
  const noData = noDataText(headData);
  const isTurn = body?.rowsFrom === 'turnaround';
  const barOn = body !== undefined && rows.length > 0 && filtered;

  // The countries part (`fund-countries`), fetched once, on the first row click (plan step 2b).
  function openRow(id: string) {
    setSelected(id);
    const part = body?.detail?.part;
    if (part === undefined || countriesAsked.current) return;
    countriesAsked.current = true;
    requests.current += 1;
    // A refused or failed answer is asked again on the next row click, never kept as "no countries".
    fetch(new URL(`/api/v1/boards/${board}/part/${part}`, window.location.href).href)
      .then((response) => {
        if (response.ok) return response.json();
        countriesAsked.current = false;
        return null;
      })
      .then((p: { data?: { tickers?: Record<string, Obj> } } | null) => {
        if (p !== null) setCountries(p?.data?.tickers ?? {});
      })
      .catch(() => (countriesAsked.current = false));
  }
  const labels = tables.map((panel) => tabLabel(panel.title, (panel.body as TableBody).rows.length));
  const allColumns = useMemo(() => (body === undefined ? [] : columnsAt(body.columns, wide)), [body, wide]);
  // The first column names the row: it is not in ADD's list and always shows (#2198).
  // One list for the board's tabs: a column taken off is off on every tab that has it.
  const [hidden, setHidden] = useHidden(board);
  const columns = useMemo(() => allColumns.filter((c, index) => index === 0 || !hidden.includes(c.key)), [allColumns, hidden]);
  const tableRows = useMemo(() => (showPool ? [...shown, ...pool] : shown), [showPool, shown, pool]);

  function applySort(next: { key: string; direction: SortDirection } | null) {
    setSort(next);
    window.history.replaceState(null, '', `${window.location.pathname}${searchWithSort(window.location.search, next)}`);
  }

  // A column the board no longer has is not saved: the server would refuse a bad id, and with it the whole view.
  // Before the board is here nothing is known yet, so the list is saved as it is.
  const known = (key: string) => tables.length === 0 || [SECTOR_COLUMN, ...tables.flatMap((panel) => (panel.body as TableBody).columns)].some((c) => c.key === key);

  // Saved views (#2187, avo "4B", "7A"): tab, sort, filters, search and the threshold sliders.
  const views = useScreenViews(
    board,
    () => ({ tab: open?.title ?? '', sort, filters, query, thresholds: picked, hidden: hidden.filter(known) }),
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
      const next = filtersFrom(s.filters);
      const q = typeof s.query === 'string' ? s.query : '';
      setFilters({ ...next, q });
      setQuery(q);
      setThresholds(s.thresholds !== null && typeof s.thresholds === 'object' ? clean(s.thresholds) : null);
      setHidden(hiddenFrom(s.hidden));
    },
  );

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
        // A sort on a column the next tab lacks would sort nothing and stay in the URL: it is dropped.
        if (sort !== null && sortFor(sort, (tables[next]?.body as TableBody | undefined)?.columns ?? []) === null) applySort(null);
      }}
    />
  );

  // A screener board not in the v2 list (Swing, Asymmetric Growth) still shows itself in the rail.
  const boards = V2_BOARDS.some((item) => item.key === board) ? V2_BOARDS : [...V2_BOARDS, { key: board, name: view?.title ?? board }];
  // The threshold sliders, on the list and on the Rules tab alike: one state, so a move on either shows on both.
  // On the Rules tab (`rules`) the sliders count cards, as the table under them does: no universe funnel there.
  const slidersFor = (rails: Record<string, Obj>, rules = false) => (
    <ThresholdSliders
      open={rules}
      cards={Object.values(rails)}
      at={thresholds}
      start={start}
      overrides={(headData?.setting_overrides ?? undefined) as Record<string, number> | undefined}
      onChange={setThresholds}
      shown={filtered ? shown.length : null}
      onOpen={rules ? undefined : () => setWantMatrix(true)}
      live={
        !rules && matrix && scanFunnel && nowFunnel
          ? {
              scan: scanFunnel,
              now: nowFunnel,
              n: matrix.n,
              universe: head.universe,
              entering: matrix.tickers.filter((t, i) => matrix.exit[i] !== 'k' && nowFunnel.cards.has(t)),
            }
          : null
      }
    />
  );
  const mainRails = (tables[0] && view?.rails[tables[0].id]) || {};
  return (
    <Shell
      boards={boards}
      active={board}
      onSelectBoard={openBoard}
      sections={{
        items: [
          { key: 'screener', name: view?.title ?? board },
          { key: 'rules', name: 'Rules' },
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
          name={view?.title ?? board}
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
              hidden={hidden}
              onToggle={(id, show) => setHidden(show ? hidden.filter((key) => key !== id) : [...hidden, id])}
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
          running={loaded.status === 'loading' ? LOADING_TEXT : undefined}
          build={loaded.status === 'ready' ? `build ${loaded.runId.slice(0, 8)}` : 'build —'}
          asof={loaded.status === 'ready' ? loaded.asof ?? 'unknown' : 'unknown'}
          cost={costItems(loaded.status === 'ready' ? loaded.cost : null, requests.current, heapMb())}
        />
      }
      detail={
        row === undefined || body === undefined ? undefined : (
          <DetailRail title={String(row.cells.name ?? row.id)} onClose={() => setSelected(null)}>
            <RowCard columns={body.columns} row={row} formatCell={screenerText} renderCell={screenerCell} onList={onList} onOpenWatchLists={setWatchFor} />
            <RailSections row={rail} countries={countries?.[row.id] ?? null} nowMs={nowMs} />
          </DetailRail>
        )
      }
    >
      {section === 'rules' ? (
        <div style={{ gridColumn: '1 / -1', minWidth: 0 }} data-rc="screener">
          <RulesSection
            rails={mainRails}
            head={headData}
            at={thresholds}
            start={start}
            sliders={view !== null && Object.keys(mainRails).length > 0 ? slidersFor(mainRails, true) : undefined}
          />
        </div>
      ) : (
      <div style={{ gridColumn: '1 / -1', minWidth: 0 }} data-rc="screener">
        {loaded.status === 'loading' && <SkeletonRows widths={SKELETON_WIDTHS} rows={12} running={LOADING_TEXT} />}
        {refreshNote !== null && <Notice tone="neg">{refreshNote}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && <Notice tone="neg">{didNotLoadText(loaded.detail)}</Notice>}
        {loaded.status === 'ready' && view === null && <Notice>This board has no layout yet.</Notice>}
        {view !== null && <ScanPanel head={headData} />}
        {preV6(headData) && <Notice tone="amber">{PRE_V6_TEXT}</Notice>}
        {labels.length > 1 && !barOn && tabs}
        {isTurn && <p data-rc="turn-note">{TURN_NOTE}</p>}
        {barOn && (
          <FilterBar
            // The search box is on the row, so an empty search needs no chip (Dell measure, 10 Dec 2026: Search "").
            filters={barFilters(filters, head.meta, now, !preV6(headData)).filter((f) => f.id !== 'search' || f.on)}
            scope={scopeSentence(rows.length, head.universe)}
            onClear={() => {
              setFilters(defaults());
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
                onChange={setFilters}
                meta={head.meta}
                now={now}
                sectors={sectors}
                themes={themes}
                indexCounts={indexCounts}
                onDone={() => setEditing(null)}
              />
            )}
          </FilterBar>
        )}
        {view !== null && !isTurn && filtered && cardRails && slidersFor(cardRails)}
        {filtered && moved && matrixAnswered && matrix === null && <Notice tone="amber">{NO_LIVE_FUNNEL_TEXT}</Notice>}
        {body !== undefined &&
          (noData !== null ? (
            <Notice>{noData}</Notice>
          ) : isTurn && rows.length === 0 && pool.length === 0 ? (
            <Notice>{NO_TURN_TEXT}</Notice>
          ) : rows.length === 0 && !isTurn ? (
            <Notice>{NO_MATCH_TEXT}</Notice>
          ) : shown.length === 0 && !isTurn ? (
            <Notice>{NO_FILTER_MATCH_TEXT}</Notice>
          ) : (
            <DataTable
              columns={columns}
              rows={tableRows}
              // A sort by a column that is not on screen would order the rows with nothing to show why.
              sort={sortFor(sort, columns)}
              onSortChange={applySort}
              onRowClick={openRow}
              onList={onList}
              onOpenWatchLists={setWatchFor}
              caption={open.title}
              formatCell={screenerText}
              renderCell={screenerCell}
            />
          ))}
        {isTurn && pool.length > 0 && (
          <button type="button" className="rc-button" onClick={() => setShowPool(!showPool)}>
            {poolButton(showPool, pool.length)}
          </button>
        )}
        {watchFor !== null && (
          <WatchSheet ticker={watchFor} lists={watch.lists} onToggle={watch.toggle} refused={watch.refused} onClose={() => setWatchFor(null)} />
        )}
        {view !== null && <AboutFold head={headData} />}
        {loaded.status === 'ready' && body !== undefined && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {fundFooter({ shown: shown.length, total: rows.length, head: headData, asof: loaded.asof, nowMs, runId: loaded.runId })}
          </p>
        )}
      </div>
      )}
    </Shell>
  );
}
