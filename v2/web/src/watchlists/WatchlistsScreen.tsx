/** The Watch lists board in v2 (avo 12 Dec 2026 18:37: "En sonunda RC V2 ye watchlist panosunu ekle").
 *
 * v1 (`module_watchlists/board.py`) is the input and stays the one place a list is edited: this screen reads a
 * list's board and its tabs through the door's proxy (`data.ts`) and draws them with the shared table. The lists are
 * the board's own sections on the top strip, the tabs are the panel's segmented control, and each section of the list
 * is one table under its name. The symbol tile opens the watch-list sheet, whose tick is v1's own press.
 * Not here, on purpose: adding, removing, moving or renaming (the door forwards none of those presses).
 */
import { useEffect, useMemo, useState } from 'react';

import { AppBar, CommandBox, DataTable, Notice, Panel, ScreenToolbar, Shell, SkeletonRows, StatusLine } from '../components';
import { V2_BOARDS, openBoard, useSearch } from '../components/boards';
import type { ColumnSpec, Row, Value } from '../board/envelope';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { cellText, columnsOf, listFrom, PROXY, rowsOf, toneOf, type Board } from './data';

export const BOARD = 'module_watchlists';
/** The id asked for when the address names no list: the dashboard then opens its first one. */
const FIRST = 'first';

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

export default function WatchlistsScreen() {
  const nowMs = useMemo(() => Date.now(), []);
  const asked = listFrom(useSearch());
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState<string | null>(null);
  const [tabs, setTabs] = useState<Record<string, TabState>>({});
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
  const sections = useMemo(
    () => (data?.sections ?? []).map((s) => ({ id: s.id, name: s.name, rows: rowsOf(s.rows, v1, values) })),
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
  const lists = (data?.lists ?? []).map((l) => ({ key: l.id, name: l.symbols === null ? `${l.name} (—)` : `${l.name} (${l.symbols})` }));
  const scope = data === null ? '' : `${count} symbols in ${data.counts.sections} sections`;

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      sections={data === null ? undefined : { items: lists, active: listId, onSelect: openList }}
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
          <Panel
            title={data.list.name}
            count={count}
            description={data.list.description || 'One of your watch lists, as the v1 board shows it.'}
            honestScope="Read only here: add, remove, move and rename on the v1 board."
            segmented={{
              options: tabLabels.map((t) => t.label),
              selected: tabLabels.find((t) => t.key === shownTab)?.label ?? '',
              onSelect: (label) => setTab(tabLabels.find((t) => t.label === label)?.key ?? 'price'),
              label: 'Column set',
            }}
            footer={footer}
            banner={
              asked !== '' && data.asked !== null ? (
                <Notice tone="amber">{`No list "${data.asked}"; showing ${data.list.name}.`}</Notice>
              ) : undefined
            }
            subsetNote={
              data.list.served !== null ? `${data.list.served} of ${count} with quotes on the newest session.` : data.list.description || undefined
            }
          >
            {tabState?.status === 'down' && <Notice tone="neg">{`This tab's numbers could not be read: ${tabState.detail}`}</Notice>}
            {tabState?.status === 'loading' && <SkeletonRows widths={['20%', '30%', '20%']} rows={4} running="Reading the numbers for this tab…" />}
            {count === 0 && <Notice>This list has no symbols yet.</Notice>}
            {sections
              .filter((s) => s.rows.length > 0)
              .map((s) => (
                <DataTable
                  key={`${listId}:${s.id}`}
                  caption={`${s.name} · ${s.rows.length}`}
                  columns={columns}
                  rows={s.rows}
                  formatCell={formatCell}
                  renderCell={renderCell}
                  onList={(t) => watch.held.has(t)}
                  onOpenWatchLists={setWatchFor}
                />
              ))}
          </Panel>
        )}
        {watchFor !== null && (
          <WatchSheet ticker={watchFor} lists={watch.lists} onToggle={watch.toggle} refused={watch.refused} onClose={() => setWatchFor(null)} />
        )}
      </div>
    </Shell>
  );
}
