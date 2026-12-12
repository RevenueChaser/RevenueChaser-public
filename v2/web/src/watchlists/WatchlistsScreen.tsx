/** The Watch lists board in v2 (avo 12 Dec 2026 18:37: "En sonunda RC V2 ye watchlist panosunu ekle"; 19:39: "Ayni
 * tasarimi tutarsin, sadece v2 teması ve daha once yapılan boardlardan fikir alirsin").
 *
 * v1's design (`module_watchlists/board.py` `render_html`) in v2's frame and theme: the head is the list picker (avo's
 * own lists, then those the jobs read), the list's description, the prices' date and Export; under it the column
 * sets and the row density; then one table, each section under its own header row, sorted within itself. The data is
 * the dashboard's (`data.ts`), read through the door's proxy. The symbol tile opens the watch-list sheet, whose tick
 * is v1's own press. Not here: adding, moving, renaming and removing, which the door does not forward.
 */
import { useEffect, useMemo, useState } from 'react';

import { AppBar, CommandBox, DataTable, Notice, Panel, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { V2_BOARDS, openBoard, useSearch } from '../components/boards';
import type { ColumnSpec, Row, Value } from '../board/envelope';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { cellText, columnsOf, listFrom, PROXY, rowsOf, toneOf, type Board, type ListRef } from './data';
import './watchlists.css';

export const BOARD = 'module_watchlists';
/** The id asked for when the address names no list: the dashboard then opens its first one. */
const FIRST = 'first';
const DENSITY = { Compact: 'compact', Default: 'default' } as const;

type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready'; board: Board };
type Values = Record<string, Record<string, unknown>>;
const NO_VALUES: Values = {};
const NO_COLUMNS: Board['columns'][string] = [];
type TabState = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready'; values: Values };

function get(path: string): Promise<Record<string, unknown>> {
  return fetch(new URL(`${PROXY}/${path}`, window.location.href).href, { cache: 'no-store' }).then(async (r) => {
    const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
    if (!r.ok || body.ok !== true) throw new Error(typeof body.error === 'string' ? body.error : `HTTP ${r.status}`);
    return body;
  });
}

function openList(id: string) {
  window.history.pushState(null, '', `${window.location.pathname}?view=watchlists&list=${encodeURIComponent(id)}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

/** v1's list picker: avo's own lists, then under a caption the lists the jobs read. */
function ListPicker({ lists, current, name }: { lists: readonly ListRef[]; current: string; name: string }) {
  const own = lists.filter((l) => !l.job && !l.fed);
  const jobs = lists.filter((l) => l.job || l.fed);
  const row = (l: ListRef) => (
    <li key={l.id}>
      <button
        type="button"
        className="rc-board-overflow-row rc-wl-pick-row"
        role="menuitem"
        aria-current={l.id === current ? 'true' : undefined}
        onClick={(e) => {
          e.currentTarget.closest('details')?.removeAttribute('open');
          openList(l.id);
        }}
      >
        <span>{l.name}</span>
        <span className="rc-wl-pick-count">{l.symbols ?? '—'}</span>
      </button>
    </li>
  );
  return (
    <details className="rc-board-overflow rc-wl-pick" data-rc="wl-picker">
      <summary className="rc-wl-pick-name">
        {name}
        <span aria-hidden="true"> ▾</span>
      </summary>
      <ul className="rc-board-overflow-list rc-wl-pick-list" role="menu">
        {own.map(row)}
        {jobs.length > 0 && (
          <li className="rc-wl-pick-cap" role="presentation">
            Read by the jobs
          </li>
        )}
        {jobs.map(row)}
      </ul>
    </details>
  );
}

export default function WatchlistsScreen() {
  const nowMs = useMemo(() => Date.now(), []);
  const asked = listFrom(useSearch());
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState<string | null>(null);
  const [tabs, setTabs] = useState<Record<string, TabState>>({});
  const [density, setDensity] = useState<'compact' | 'default'>('compact');
  const [watchFor, setWatchFor] = useState<string | null>(null);
  const watch = useWatchLists();

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    setTabs({});
    setTab(null);
    get(`${encodeURIComponent(asked || FIRST)}/board`)
      .then((body) => live && setLoaded({ status: 'ready', board: body as unknown as Board }))
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [asked]);

  const board = loaded.status === 'ready' ? loaded.board : null;
  const data = board?.payload ?? null;
  const shownTab = tab ?? data?.tab ?? 'price';
  const listId = data?.list.id ?? '';

  // Price rides the first payload; every other tab is asked for once, the first time it is opened (v1 does the same).
  useEffect(() => {
    if (data === null || shownTab === 'price' || tabs[shownTab] !== undefined) return;
    setTabs((t) => ({ ...t, [shownTab]: { status: 'loading' } }));
    get(`${encodeURIComponent(listId)}/columns/${encodeURIComponent(shownTab)}`)
      .then((body) => setTabs((t) => ({ ...t, [shownTab]: { status: 'ready', values: (body.values ?? {}) as Values } })))
      .catch((e: unknown) => setTabs((t) => ({ ...t, [shownTab]: { status: 'down', detail: e instanceof Error ? e.message : String(e) } })));
  }, [data, listId, shownTab, tabs]);

  const v1 = board?.columns[shownTab] ?? board?.columns.price ?? NO_COLUMNS;
  const columns = useMemo(() => columnsOf(v1), [v1]);
  const kinds = useMemo(() => new Map(v1.map(([key, , , kind]) => [key, kind])), [v1]);
  const tabState = shownTab === 'price' ? null : tabs[shownTab];
  const values = tabState?.status === 'ready' ? tabState.values : NO_VALUES;
  const rows = useMemo(
    () => (data?.sections ?? []).flatMap((s) => rowsOf(s.rows, v1, values).map((r) => ({ ...r, id: `${s.id}:${r.id}`, group: s.name }))),
    [data, v1, values],
  );

  const formatCell = (column: ColumnSpec, value: Value | object) =>
    column.key === 't' ? String(value ?? '') : cellText(kinds.get(column.key) ?? 'text', value as Value);
  const renderCell = (column: ColumnSpec, row: Row, text: string) => {
    const tone = toneOf(kinds.get(column.key) ?? '', row.cells[column.key] as Value);
    return tone === null ? undefined : <span className="rc-td-tone" data-tone={tone}>{text}</span>;
  };

  const footer = { source: 'Watch lists · prices and statements stores', asof: data?.session ?? null, nowMs, build: 'live read' };
  const count = data?.counts.symbols ?? 0;
  const tabLabels = data?.tabs ?? [];
  const view = data?.list.job === 'view';
  const scope = data === null ? '' : `${count} symbols in ${data.counts.sections} sections`;

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} onPickTicker={setWatchFor} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name="Watch lists"
          state={loaded.status}
          count={count}
          scope={scope}
          disabled={['LAYOUTS', 'COMPACT', 'REFRESH', 'ADD', 'SAVE', 'RESET']}
          onAction={() => undefined}
        />
      }
      statusBar={
        <StatusLine
          rows={count}
          running={loaded.status === 'loading' ? 'Loading the watch list…' : tabState?.status === 'loading' ? 'Reading the numbers for this tab…' : undefined}
          build={footer.build}
          asof={data?.session ?? 'unknown'}
        />
      }
    >
      <div className="rc-wl" data-rc="watchlists">
        {loaded.status === 'loading' && <SkeletonRows widths={['20%', '30%', '20%', '30%']} rows={8} running="Loading the watch list…" />}
        {loaded.status === 'down' && (
          <Notice tone="neg" detail="Lists are edited in v1; this screen only reads them.">
            {`The watch list could not be read: ${loaded.detail}`}
          </Notice>
        )}
        {data !== null && (
          <>
            <div className="rc-wl-head" data-rc="wl-head">
              <ListPicker lists={data.lists} current={listId} name={data.list.name} />
              <p className="rc-wl-desc">
                {data.list.description}
                {data.list.served !== null && ` · ${data.list.served} with quotes on the newest session`}
              </p>
              <span className="rc-wl-stamp">{data.session ? `Prices as of ${data.session}` : 'No stored prices yet'}</span>
              {!view && (
                <a className="rc-button rc-wl-export" href={`${PROXY}/${encodeURIComponent(listId)}/export.txt`} download>
                  Export
                </a>
              )}
            </div>
            {asked !== '' && data.asked !== null && <Notice tone="amber">{`No watch list "${data.asked}": showing ${data.list.name}.`}</Notice>}
            <div className="rc-wl-bar" data-rc="wl-bar">
              <SegmentedControl
                options={tabLabels.map((t) => t.label)}
                selected={tabLabels.find((t) => t.key === shownTab)?.label ?? ''}
                onSelect={(label) => setTab(tabLabels.find((t) => t.label === label)?.key ?? 'price')}
                label="Column set"
              />
              <span className="rc-wl-dens">
                Rows
                <SegmentedControl
                  options={Object.keys(DENSITY)}
                  selected={density === 'compact' ? 'Compact' : 'Default'}
                  onSelect={(o) => setDensity(DENSITY[o as keyof typeof DENSITY])}
                  label="Row density"
                />
              </span>
            </div>
            <Panel
              title={data.list.name}
              count={count}
              description={data.list.description || 'One of your watch lists, as the v1 board shows it.'}
              honestScope="Read only here: add, move, rename and remove on the v1 board."
              footer={footer}
            >
              {tabState?.status === 'down' && <Notice tone="neg">{`This tab's numbers could not be read: ${tabState.detail}`}</Notice>}
              {tabState?.status === 'loading' && <SkeletonRows widths={['20%', '30%', '20%']} rows={4} running="Reading the numbers for this tab…" />}
              {count === 0 ? (
                <Notice>This list has no symbols yet.</Notice>
              ) : (
                <DataTable
                  key={listId}
                  caption={data.list.name}
                  columns={columns}
                  rows={rows}
                  grouped
                  density={density}
                  formatCell={formatCell}
                  renderCell={renderCell}
                  onList={(t) => watch.held.has(t)}
                  onOpenWatchLists={setWatchFor}
                />
              )}
            </Panel>
          </>
        )}
        {watchFor !== null && (
          <WatchSheet ticker={watchFor} lists={watch.lists} onToggle={watch.toggle} refused={watch.refused} onClose={() => setWatchFor(null)} />
        )}
      </div>
    </Shell>
  );
}
