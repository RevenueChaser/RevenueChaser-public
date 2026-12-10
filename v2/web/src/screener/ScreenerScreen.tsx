/** The generic screener (Fundamentals plan step 3), at `?view=board&board=<key>`: a board's `layout` + `data`.
 *
 * The envelope is fetched and its rows are built in the hub's worker (rule R6, `select.ts`); this screen draws the
 * tabs as one segmented control (W5), the open tab's table with the sort in the URL (W20), and a row click opens
 * the detail rail. The filter bar (step 4, W6) narrows the open tab's rows with v1's filters (`filters.ts`); its meta
 * and the scanned universe's size come from the layout's head part. Tiles, fold and the rail's sections (step 5) and
 * the watch list (5b) come later.
 */
import { useEffect, useMemo, useRef, useState } from 'react';

import type { SortDirection, TableBody } from '../board/envelope';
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
  StatusLine,
} from '../components';
import type { FromWorker } from '../hub/messages';
import { searchWithSort, sortFromSearch } from '../state/url';
import { FilterEditor } from './editors';
import { barFilters, defaults, gicsNodes, passAll, scopeSentence, themeNodes, toDate, type FilterMeta, type FilterRow } from './filters';
import { GATES, screenerText, type ScreenerView } from './select';

const GATE_LABEL = { rule_of_40: 'Ro40', quality: 'Q', momentum: 'M' } as const;

type Loaded =
  | { status: 'loading' }
  | { status: 'down'; detail: string }
  | { status: 'ready'; view: ScreenerView | null; runId: string; asof: string | null };

/** `Quality-growth 555` — the tab's label carries its row count (W5). */
export function tabLabel(title: string, rows: number): string {
  return `${title} ${rows}`;
}

export default function ScreenerScreen() {
  const search = window.location.search;
  const board = new URLSearchParams(search).get('board') ?? 'module_fundamentals';
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState(0);
  const [sort, setSort] = useState(() => sortFromSearch(search));
  const [selected, setSelected] = useState<string | null>(null);
  const nowMs = useMemo(() => Date.now(), []);
  const [filters, setFilters] = useState(defaults);
  const [editing, setEditing] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [head, setHead] = useState<{ universe: number | null; meta: FilterMeta }>({ universe: null, meta: {} });
  const searchBox = useRef<HTMLInputElement>(null);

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
      else setLoaded({ status: 'ready', view: message.views.screener as ScreenerView | null, runId: message.runId, asof: message.asof });
    };
    worker.postMessage({ board, url: new URL(`/api/v1/boards/${board}`, window.location.href).href, screener: true });
    return () => worker.terminate();
  }, [board]);

  const view = loaded.status === 'ready' ? loaded.view : null;
  const headKey = view?.head;

  // The head part (`fund-head`): the filter meta and `universe_total`. Missing, the filters still work on the rows
  // and the sentence leaves the universe out.
  useEffect(() => {
    if (headKey === undefined) return;
    let live = true;
    fetch(new URL(`/api/v1/boards/${board}/part/${headKey}`, window.location.href).href)
      .then((response) => (response.ok ? response.json() : null))
      .then((part: { data?: { universe_total?: unknown; filters?: FilterMeta } } | null) => {
        const data = part?.data;
        if (!live || !data) return;
        setHead({ universe: typeof data.universe_total === 'number' ? data.universe_total : null, meta: data.filters ?? {} });
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [board, headKey]);

  const tables = (view?.panels ?? []).filter((panel) => panel.body.kind === 'table');
  const open = tables[Math.min(tab, Math.max(tables.length - 1, 0))];
  const body = open?.body as TableBody | undefined;
  const rows = body?.rows ?? [];
  const facts: Record<string, FilterRow> = (open && view?.facts[open.id]) || {};
  const now = useMemo(() => toDate(head.meta.now) ?? new Date(nowMs), [head.meta.now, nowMs]);
  const mode = head.meta.earnings_mode === 'mark' ? 'mark' : 'filter';
  // v1 filters only the main list; the Turnaround tab (no gates, index or theme) shows every row, as v1 does.
  const filtered = open?.id === 'quality-growth';
  const shown = rows.filter((item) => {
    if (!filtered) return true;
    const fact = facts[item.id];
    return fact === undefined || passAll(fact, filters, now, mode);
  });
  const sectors = useMemo(() => gicsNodes(Object.values(facts)), [facts]);
  const themes = useMemo(() => themeNodes(head.meta.themes), [head.meta.themes]);
  const row = selected === null ? undefined : rows.find((item) => item.id === selected);
  const labels = tables.map((panel) => tabLabel(panel.title, (panel.body as TableBody).rows.length));

  function applySort(next: { key: string; direction: SortDirection }) {
    setSort(next);
    window.history.replaceState(null, '', `${window.location.pathname}${searchWithSort(window.location.search, next)}`);
  }

  const boards = [{ key: board, name: view?.title ?? board }];
  return (
    <Shell
      boards={boards}
      active={board}
      onSelectBoard={() => undefined}
      appBar={
        <AppBar
          command={<CommandBox boards={boards} onPickBoard={() => undefined} onPickTicker={() => undefined} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name={view?.title ?? board}
          state={loaded.status}
          count={shown.length}
          scope={view?.scope ?? ''}
          disabled={['LAYOUTS', 'COMPACT', 'REFRESH', 'ADD', 'SAVE', 'RESET']}
          onAction={() => undefined}
        />
      }
      statusBar={
        <StatusLine
          rows={shown.length}
          build={loaded.status === 'ready' ? `build ${loaded.runId.slice(0, 8)}` : 'build —'}
          asof={loaded.status === 'ready' ? loaded.asof ?? 'unknown' : 'unknown'}
        />
      }
      detail={
        row === undefined || body === undefined ? undefined : (
          <DetailRail title={String(row.cells.name ?? row.id)} onClose={() => setSelected(null)}>
            <RowCard columns={body.columns} row={row} formatCell={screenerText} />
            {/* The gate window's verdict (W15); the rules as rows come with step 5. */}
            {GATES.filter((k) => row.cells[`verdict.${k}`] !== undefined).map((k) => (
              <div className="rc-rail-item" key={k}>
                <span className="rc-rail-label">{GATE_LABEL[k]}</span>
                <span className="rc-rail-value">{String(row.cells[`verdict.${k}`])}</span>
              </div>
            ))}
          </DetailRail>
        )
      }
    >
      <div style={{ gridColumn: '1 / -1', minWidth: 0 }} data-rc="screener">
        {loaded.status === 'loading' && <Notice>Loading the scan…</Notice>}
        {loaded.status === 'down' && <Notice tone="neg" detail={loaded.detail}>The scan did not load.</Notice>}
        {loaded.status === 'ready' && view === null && <Notice>This board has no layout yet.</Notice>}
        {labels.length > 1 && (
          <SegmentedControl
            label="Tab"
            options={labels}
            selected={labels[tables.indexOf(open)]}
            onSelect={(option) => {
              setTab(labels.indexOf(option));
              setSelected(null);
            }}
          />
        )}
        {body !== undefined && rows.length > 0 && (
          <FilterBar
            filters={barFilters(filters, head.meta, now)}
            scope={scopeSentence(rows.length, head.universe)}
            onClear={() => {
              setFilters(defaults());
              setQuery('');
              setEditing(null);
            }}
            onOpen={(id) => (id === 'search' ? searchBox.current?.focus() : setEditing(editing === id ? null : id))}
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
              />
            )}
            <div className="rc-filter-row">
              <input
                ref={searchBox}
                type="search"
                placeholder="Search ticker / company"
                aria-label="Search ticker / company"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <span data-rc="names-shown">{shown.length} names shown</span>
            </div>
          </FilterBar>
        )}
        {body !== undefined &&
          (rows.length === 0 ? (
            <Notice>No names matched the rules.</Notice>
          ) : shown.length === 0 ? (
            <Notice>No names match the current filters.</Notice>
          ) : (
            <DataTable
              columns={body.columns}
              rows={shown}
              sort={sort}
              onSortChange={applySort}
              onRowClick={setSelected}
              caption={open.title}
              formatCell={screenerText}
            />
          ))}
      </div>
    </Shell>
  );
}
