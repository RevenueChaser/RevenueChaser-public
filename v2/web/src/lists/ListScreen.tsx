/** A live list of companies: "On several boards" (#3544) and "Volatility" (#3545). One screen draws both, because the server says
 * every column, pick and word (`app/live_list.py`). It is a live read: no job draws it, and REFRESH reads it again. */
import { useCallback, useEffect, useMemo, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { readLive } from '../board/live';
import { AppBar, CommandBox, DataTable, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine, Tile } from '../components';
import { nowFromSearch, openBoard, openTicker, useSearch, V2_BOARDS } from '../components/boards';
import { useJobEnds } from '../components/jobs';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { footerLine, MISSING } from '../format/format';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import { ANY, HOME, optionOf, placeFrom, placeToSearch, placeToView, QUERY_MAX, shownRows, sortOf, tableRow, wordOf, type Answer, type Place } from './data';
import './lists.css';

const ROUTES = { module_on_boards: 'on-boards/v2', module_volatility: 'volatility/v2' } as const;
export type ListBoard = keyof typeof ROUTES;
type Status = 'loading' | 'ready' | 'down';

export default function ListScreen({ board }: { board: ListBoard }) {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const name = V2_BOARDS.find((b) => b.key === board)?.name ?? '';
  const [turn, setTurn] = useState(0);
  useJobEnds(board, () => setTurn((n) => n + 1));
  const [status, setStatus] = useState<Status>('loading');
  const [down, setDown] = useState<string | null>(null);
  // What was read before stays on the screen while it is read again.
  const [d, setD] = useState<Answer | null>(null);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  const go = (to: Partial<Place>) => setPlace((was) => ({ ...was, ...to }));
  const [by, setBy] = useState<Sort | null>(() => sortFromSearch(address));
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const watch = useWatchLists(panelName(board));

  useEffect(() => {
    let live = true;
    setStatus('loading');
    readLive<Answer>(ROUTES[board])
      .then((body) => {
        if (!live) return;
        setD(body);
        setDown(null);
        setStatus('ready');
      })
      .catch((e: unknown) => {
        if (!live) return;
        setDown(e instanceof Error ? e.message : String(e));
        setStatus('down');
      });
    return () => {
      live = false;
    };
  }, [board, turn]);

  const shown = useMemo(() => (d === null ? [] : shownRows(d, place, watch.lists)), [d, place, watch.lists]);
  const rows = useMemo(() => shown.map(tableRow), [shown]);
  const byId = useMemo(() => new Map(shown.map((c) => [c.t, c])), [shown]);
  const sort = d === null ? null : sortOf(d, by);

  // What is picked is in the address.
  useEffect(() => {
    if (d === null) return;
    const q = new URLSearchParams(searchWithSort(window.location.search, by === null || sort !== by ? null : by));
    placeToSearch(place, q);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [d, place, by, sort]);

  const views = useScreenViews(
    board,
    () => ({ ...placeToView(place), sort: by }),
    (state: ScreenState | null) => {
      const s = state?.sort as Sort | null | undefined;
      setPlace(state === null ? HOME : placeFrom((key) => state[key]));
      setBy(typeof s?.key === 'string' && (s.direction === 'asc' || s.direction === 'desc') ? { key: s.key, direction: s.direction } : null);
    },
  );

  const word = useCallback((column: ColumnSpec, row: Row) => {
    const c = byId.get(row.id);
    return c === undefined ? undefined : wordOf(c, column.key);
  }, [byId]);
  const cell = useCallback((column: ColumnSpec, row: Row) => {
    const text = word(column, row);
    const v = row.cells[column.key];
    if (text === MISSING) return <span className="rc-ls-none">{text}</span>;
    if (d === null || column.key !== d.scale || typeof v !== 'number') return column.key === d?.sort.key ? <b className="rc-ls-lead">{text}</b> : text;
    return (
      <span className="rc-ls-scale">
        <progress max={100} value={v} aria-label={`${column.label} ${text} of 100`} />
        <b>{text}</b>
      </span>
    );
  }, [word, d]);

  const reading = status === 'loading' ? 'Reading the list…' : undefined;
  return (
    <Shell
      boards={V2_BOARDS}
      active={board}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: status === 'ready' ? 'pos' : status === 'down' ? 'neg' : 'amber', label: status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name={name}
            state={status}
            count={rows.length}
            scope={d?.scope ?? ''}
            off={{ ADD: ADD_LATER, ...views.off, ...(status === 'loading' ? { REFRESH: 'The list is being read' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') setTurn((n) => n + 1);
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={rows.length} running={reading} build="live read" asof={d?.asof ?? 'unknown'} />}
    >
      <div className="rc-ls" data-rc="list">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {down !== null && <Notice tone="neg">{d === null ? `The list did not load (${down}). Press Refresh to try again.` : `The rows below were read before; the list could not be read now (${down}).`}</Notice>}
        {d === null && status === 'loading' && <SkeletonRows widths={['24%', '10%', '26%', '40%']} rows={12} running={reading} />}
        {d !== null && (
          <>
            {d.strip.length > 0 && (
              <div className="rc-ls-strip" data-rc="list-strip">
                {d.strip.map((s) => <Tile key={s.label} label={s.label} value={s.value} comparison={s.note ?? undefined} tone={s.warn ? 'warn' : undefined} />)}
              </div>
            )}
            {d.message !== null ? (
              <Notice>{d.message}</Notice>
            ) : (
              <>
                <div className="rc-ls-pick">
                  {d.picks.map((p) => (
                    <SegmentedControl key={p.key} label={p.label} options={p.options.map((o) => o.label)} selected={optionOf(p, place).label} onSelect={(v) => go({ [p.key]: p.options.find((o) => o.label === v)?.key ?? 'all' })} />
                  ))}
                  <select className="rc-input" aria-label="My lists" value={place.list ?? ''} onChange={(e) => go({ list: e.target.value === '' ? null : e.target.value })}>
                    <option value="">All companies</option>
                    <option value={ANY}>On any of my lists</option>
                    {watch.lists.map((x) => <option key={x.id} value={x.id}>{`${x.name} · ${x.count}`}</option>)}
                    {/* A list kept in an address or a view before the lists are read, or gone since. */}
                    {place.list !== null && place.list !== ANY && !watch.lists.some((x) => x.id === place.list) && <option value={place.list}>{place.list}</option>}
                  </select>
                  <input className="rc-input" type="search" aria-label="Search a company" placeholder="Ticker or name" maxLength={QUERY_MAX} autoComplete="off" spellCheck={false} value={place.query} onChange={(e) => go({ query: e.target.value })} />
                </div>
                <p className="rc-ls-quiet">{d.caution}</p>
                {rows.length === 0 ? (
                  <Notice>{place.list !== null && watch.status === 'reading' && watch.lists.length === 0 ? 'Reading your lists…' : 'No company fits these choices.'}</Notice>
                ) : (
                  <DataTable
                    columns={d.columns}
                    rows={rows}
                    sort={sort}
                    onSortChange={setBy}
                    listCount={watch.count}
                    onOpenWatchLists={(t) => setWatchOpen(watchOpen === t ? null : t)}
                    onRowClick={(t) => openTicker(t)}
                    caption={d.title}
                    renderCell={cell}
                    drawnText={word}
                    fill
                  />
                )}
              </>
            )}
          </>
        )}
        {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
        {d !== null && (
          <>
            <details className="rc-ls-help" data-rc="list-help">
              <summary>What am I looking at?</summary>
              {d.help.map((p) => <p key={p}>{p}</p>)}
            </details>
            <p className="rc-panel-footer" data-rc="panel-footer">{footerLine({ source: d.source, asof: d.asof, nowMs, build: 'live read' })}</p>
          </>
        )}
      </div>
    </Shell>
  );
}
