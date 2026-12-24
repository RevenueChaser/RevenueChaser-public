/** The LEAPS board in v2 (claude-coordinator `repos/revenuechaser/board_leaps/plans/2026-12-24_0110_claude-a_v2-leaps-credit-plan.md`).
 * v1 (`module_leaps/board.py`) is the input: one session's far-dated contracts, how much of a day's volume opened
 * positions, the same summed by name, and Unusual Whales' single prints while there were any. As in v1 the board is
 * read from the store when it is opened: no job draws it, and REFRESH reads it again. */
import { useCallback, useEffect, useMemo, useState } from 'react';

import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import { AppBar, Chip, CommandBox, DataTable, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { footerLine } from '../format/format';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import {
  ANY, barOf, columnsOf, flagsOf, floorOf, floorText, HOME, int, listed, placeFrom, placeToSearch, placeToView, PRODUCTS, SIDES, sortOf, tableRow, textOf, VIEWS, whyOf,
  type Answer, type Contract, type Place, type Session,
} from './data';
import './leaps.css';

const BOARD = 'module_leaps';
const LEVERAGED = ['Leveraged funds hidden', 'Leveraged funds shown'] as const;
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'no data'; message: string; hint: string } | { status: 'ready' };

/** The board's answer; a locked store says its reason and what to do about it (`app/dashboard.py` `_store_locked`). */
async function read(session: string | null): Promise<Answer> {
  const r = await fetch(new URL(`/api/v1/proxy/api/leaps/v2${session === null ? '' : `?session=${encodeURIComponent(session)}`}`, window.location.href).href);
  const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  const why = [body.message ?? body.error, body.remedy].filter((part) => typeof part === 'string').join(' ').replace(/\.$/, '');
  if (!r.ok || body.ok !== true) throw new Error(why || `HTTP ${r.status}`);
  return body as unknown as Answer;
}

export default function LeapsScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const [asked, setAsked] = useState(() => new URLSearchParams(address).get('session'));
  const [turn, setTurn] = useState(0);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  // The session on screen stays while another one, or the same one again, is read.
  const [d, setD] = useState<Session | null>(null);
  const [help, setHelp] = useState<string[]>([]);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  /** Reads the session even if it is the one asked for last: that read may have failed. */
  const pickSession = (day: string) => {
    setAsked(day);
    setTurn((n) => n + 1);
  };
  const go = useCallback((to: Partial<Place>) => setPlace((was) => ({ ...was, ...to })), []);
  const [by, setBy] = useState<Sort | null>(() => sortFromSearch(address));
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    read(asked)
      .then((body) => {
        if (!live) return;
        setHelp(body.help);
        setD(body.session === null ? null : body);
        setLoaded(body.session === null ? { status: 'no data', message: body.message, hint: body.hint } : { status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [asked, turn]);

  const l = useMemo(() => (d === null ? null : listed(d, place, watch.lists)), [d, place, watch.lists]);
  // A search that found its rows in another group stays there, as in v1.
  if (l !== null && l.moved) go({ product: l.product });
  const sort = d === null ? null : sortOf(d, place.tab, by);
  const columns = useMemo(() => (d === null ? [] : columnsOf(d, place.tab)), [d, place.tab]);
  const rows = useMemo(() => (d === null || l === null ? [] : l.rows.map((r, i) => tableRow(l, r, i, d))), [d, l]);
  const byId = useMemo(() => new Map(l === null ? [] : l.rows.map((r, i) => [rows[i].id, r])), [l, rows]);

  // What is picked is in the address: a session only where it is not the newest one.
  const newest = d?.sessions[0].date;
  useEffect(() => {
    if (d === null) return;
    const q = new URLSearchParams(searchWithSort(window.location.search, by === null || sort !== by ? null : by));
    placeToSearch(place, q);
    if (d.session === newest) q.delete('session');
    else q.set('session', d.session);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [d, newest, place, by, sort]);

  // Saved views: every choice but the session, which is a day and not a way to look.
  const views = useScreenViews(
    BOARD,
    () => ({ ...placeToView(place), sort: by }),
    (state: ScreenState | null) => {
      const s = state?.sort as Sort | null | undefined;
      setPlace(state === null ? HOME : placeFrom((key) => state[key]));
      setBy(typeof s?.key === 'string' && (s.direction === 'asc' || s.direction === 'desc') ? { key: s.key, direction: s.direction } : null);
    },
  );

  const cell = useCallback(
    (column: ColumnSpec, row: Row) => {
      const r = byId.get(row.id);
      if (r === undefined || l === null || d === null) return undefined;
      if (column.key === 't' && l.view === 'Names')
        return (
          <button
            type="button"
            className="rc-lp-open"
            title={`Show the contracts of ${r.t}`}
            onClick={() => go({ tab: 'Contracts', query: r.t })}
          >
            {r.t} ›
          </button>
        );
      if (column.key === 'sides') return <span>{String(row.cells.sides)}</span>;
      if (column.key === 'flags')
        return (
          <span className="rc-lp-flags">
            {flagsOf(l, r).map((f) => (
              <Chip key={f.text} label={f.text} tone={f.warn ? 'amber' : 'neutral'} />
            ))}
          </span>
        );
      if (column.key !== 'share') return undefined;
      const c = r as Contract;
      const why = whyOf(c, d.source);
      if (why !== null) return <span className="rc-lp-why" data-tone={why.warn ? 'amber' : undefined}>{why.short}</span>;
      const { left, width } = barOf(c.share as number);
      const text = textOf('share', c.share);
      return (
        <span className="rc-lp-share">
          <span className="rc-lp-track" role="img" aria-label={`Opened share ${text} on a scale from minus 1 to plus 1`}>
            <s />
            <i style={{ left: `${left}%`, width: `${width}%` }} />
          </span>
          <b>{text}</b>
        </span>
      );
    },
    [byId, l, d, go],
  );
  const format = useCallback((column: ColumnSpec, value: Value | PriceCell) => textOf(column.key, value), []);
  /** What `cell` draws where it is longer than the cell's own text. */
  const drawn = useCallback(
    (column: ColumnSpec, row: Row) => {
      const r = byId.get(row.id);
      if (r === undefined || l === null || d === null) return undefined;
      if (column.key === 'flags') return flagsOf(l, r).map((f) => f.text).join('    ');
      if (column.key === 'share') return whyOf(r as Contract, d.source)?.short ?? '-'.repeat(20);
      return undefined;
    },
    [byId, l, d],
  );

  const labels = PRODUCTS.map(([key, name]) => `${name} ${int(l?.counts[key] ?? 0)}`);
  const sides = SIDES.map(([, name]) => name);
  const running = loaded.status === 'loading' ? 'Loading rows…' : undefined;

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} onPickTicker={(t) => go({ query: t })} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="LEAPS"
            state={loaded.status}
            count={rows.length}
            scope={d?.scope ?? ''}
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The board is being read' } : {}) }}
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
      statusBar={<StatusLine rows={rows.length} running={running} build="live read" asof={d?.session ?? 'unknown'} />}
    >
      <div className="rc-lp" data-rc="leaps">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && (
          <Notice tone="neg">{d === null ? `The board did not load (${loaded.detail}). Press REFRESH to try again.` : `The rows below were read before; the board could not be read now (${loaded.detail}).`}</Notice>
        )}
        {loaded.status === 'no data' && (
          <Notice>
            <strong>{loaded.message}</strong> {loaded.hint}
          </Notice>
        )}
        {d === null && loaded.status === 'loading' && <SkeletonRows widths={['24%', '10%', '26%', '40%']} rows={12} running="Loading rows…" />}
        {d !== null && l !== null && sort !== null && (
          <>
            <Collected d={d} />
            <div className="rc-lp-pick">
              <select className="rc-input" aria-label="Session" value={d.session} onChange={(e) => pickSession(e.target.value)}>
                {d.sessions.map((s) => <option key={s.date} value={s.date}>{s.label}</option>)}
              </select>
              <SegmentedControl label="View" options={VIEWS} selected={place.tab} onSelect={(v) => go({ tab: v as Place['tab'] })} />
              <SegmentedControl label="Product" options={labels} selected={labels[PRODUCTS.findIndex(([key]) => key === l.product)]} onSelect={(v) => go({ product: PRODUCTS[labels.indexOf(v)][0] })} />
              <SegmentedControl label="Side" options={sides} selected={sides[SIDES.findIndex(([key]) => key === place.side)]} onSelect={(v) => go({ side: SIDES[sides.indexOf(v)][0] })} />
              <SegmentedControl label="Leveraged funds" options={LEVERAGED} selected={LEVERAGED[place.leveraged ? 1 : 0]} onSelect={(v) => go({ leveraged: v === LEVERAGED[1] })} />
              {place.tab === 'Prints' && (
                <SegmentedControl label="Smallest premium" options={d.print_floors.map(floorText)} selected={floorText(floorOf(d, place))} onSelect={(v) => go({ floor: d.print_floors.find((f) => floorText(f) === v) ?? null })} />
              )}
              <select className="rc-input" aria-label="My lists" value={place.list ?? ''} onChange={(e) => go({ list: e.target.value === '' ? null : e.target.value })}>
                <option value="">All names</option>
                <option value={ANY}>On any of my lists</option>
                {watch.lists.map((x) => <option key={x.id} value={x.id}>{`${x.name} · ${int(x.count)}`}</option>)}
                {/* A list kept in an address or a view before the lists are read, or gone since. */}
                {place.list !== null && place.list !== ANY && !watch.lists.some((x) => x.id === place.list) && <option value={place.list}>{place.list}</option>}
              </select>
              <input
                className="rc-input"
                type="search"
                aria-label="Search a ticker"
                placeholder="Ticker"
                maxLength={20}
                autoComplete="off"
                spellCheck={false}
                value={place.query}
                onChange={(e) => go({ query: e.target.value.trim().toUpperCase() })}
              />
            </div>
            <p className="rc-lp-counts" data-rc="leaps-counts">
              {l.strip.map((c) => (
                <span key={c.label} data-tone={c.warn ? 'amber' : undefined}>
                  <b>{int(c.n)}</b> {c.label}
                </span>
              ))}
              <span>{l.source}</span>
            </p>
            {l.empty !== null ? (
              <Notice>{place.list !== null && watch.status === 'reading' && watch.lists.length === 0 ? 'Reading your lists…' : l.empty}</Notice>
            ) : (
              <DataTable
                key={l.view}
                columns={columns}
                rows={rows}
                sort={sort}
                onSortChange={setBy}
                listCount={watch.count}
                onOpenWatchLists={(t) => setWatchOpen(watchOpen === t ? null : t)}
                caption={`${l.view}, session of ${d.session}`}
                formatCell={format}
                renderCell={cell}
                drawnText={drawn}
              />
            )}
            {l.product !== 'index' && l.counts.index > 0 && (
              <button type="button" className="rc-button" onClick={() => go({ product: 'index' })}>
                {`Index products (SPX, SPXW, RUT, VIX) ${int(l.counts.index)} ›`}
              </button>
            )}
          </>
        )}
        {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
        {help.length > 0 && (
          <details className="rc-lp-help" data-rc="leaps-help">
            <summary>What am I looking at?</summary>
            {help.map((p) => <p key={p}>{p}</p>)}
          </details>
        )}
        {d !== null && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {footerLine({ source: d.source_line.replace('Source: ', ''), asof: d.session, nowMs, build: 'live read' })}
          </p>
        )}
      </div>
    </Shell>
  );
}

/** How far the collecting is; v1 ranks nothing by the opened share until it is done and tested (#746 step 6). */
function Collected({ d }: { d: Session }) {
  if (!d.collecting) return <p className="rc-lp-quiet">{d.tested ? `${d.stored} sessions stored.` : `${d.stored} sessions stored, not tested yet: raw numbers only.`}</p>;
  return (
    <p className="rc-lp-collect" title={`Raw numbers only until ${d.min_sessions} sessions are stored and tested.`}>
      <b>Collecting</b>
      <progress max={d.min_sessions} value={d.stored} aria-label={`${d.stored} of ${d.min_sessions} sessions stored`} />
      <span>{`${d.stored} / ${d.min_sessions} sessions`}</span>
    </p>
  );
}
