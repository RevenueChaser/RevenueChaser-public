/** The generic screener (Fundamentals plan step 3), at `?view=board&board=<key>`: a board's `layout` + `data`.
 *
 * The envelope is fetched and its rows are built in the hub's worker (rule R6, `select.ts`); this screen draws the
 * tabs as one segmented control (W5), the open tab's table with the sort in the URL (W20), and a row click opens
 * the detail rail. Filters (step 4), tiles, fold and the rail's sections (step 5) and the watch list (5b) come later.
 */
import { useEffect, useMemo, useState } from 'react';

import type { SortDirection, TableBody } from '../board/envelope';
import {
  AppBar,
  CommandBox,
  DataTable,
  DetailRail,
  Notice,
  RowCard,
  ScreenToolbar,
  SegmentedControl,
  Shell,
  StatusLine,
} from '../components';
import type { FromWorker } from '../hub/messages';
import { searchWithSort, sortFromSearch } from '../state/url';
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
  const tables = (view?.panels ?? []).filter((panel) => panel.body.kind === 'table');
  const open = tables[Math.min(tab, Math.max(tables.length - 1, 0))];
  const body = open?.body as TableBody | undefined;
  const rows = body?.rows ?? [];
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
          count={rows.length}
          scope={view?.scope ?? ''}
          disabled={['LAYOUTS', 'COMPACT', 'REFRESH', 'ADD', 'SAVE', 'RESET']}
          onAction={() => undefined}
        />
      }
      statusBar={
        <StatusLine
          rows={rows.length}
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
        {body !== undefined &&
          (rows.length === 0 ? (
            <Notice>No names matched the rules.</Notice>
          ) : (
            <DataTable
              columns={body.columns}
              rows={rows}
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
