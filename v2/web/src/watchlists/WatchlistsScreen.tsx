/** The Watch lists board in v2 (avo 12 Dec 2026 18:37: "En sonunda RC V2 ye watchlist panosunu ekle"; 19:39: "Ayni
 * tasarimi tutarsin, sadece v2 teması ve daha once yapılan boardlardan fikir alirsin").
 *
 * v1's design (`module_watchlists/board.py` `render_html`) in v2's frame and theme: the head is the list picker (avo's
 * own lists, then those the jobs read), the list's description, the prices' date and Export; under it the column
 * sets (the row density is the toolbar's slider since #2187); then one table, each section under its own header row, sorted within itself. The data is
 * the dashboard's (`data.ts`), read through the door's proxy. The symbol tile opens the watch-list sheet, whose tick
 * is v1's own press. Edits are v1's own presses too (avo 19:53, "düzenlemeyi de ekle"): the add box with its
 * section, a new section, a section's rename, rows and sections moved by drag, a list made, renamed or described.
 * On a map list each row's hand-written short name is edited with its pencil, and a section header's + points the add
 * box at that section. Since avo froze v1 (13 Dec 2026 00:24, "V2 de herseyi yap, v1 i dondur") the removals are
 * here too: a row's ×, a section's delete and the list menu's Delete list, each behind a confirm, as on v1. Each
 * answer carries the list's payload again, so the board redraws from what was stored.
 */
import { useEffect, useMemo, useRef, useState } from 'react';

import { AppBar, CommandBox, DataTable, Dialog, Notice, Panel, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, Sparkline, StatusLine } from '../components';
import { SuggestBox, type Suggestion } from '../components/suggest';
import { useScreenViews, type ScreenState } from '../components/views';
import { V2_BOARDS, nowFromSearch, openBoard, useSearch } from '../components/boards';
import type { ColumnSpec, Row, Value } from '../board/envelope';
import { MISSING, plainDays } from '../format/format';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { cellText, columnsOf, countsLine, headings, listFrom, PROXY, rowsOf, toneOf, TREND_COLUMN, withNote, withTrend, type Board, type ListRef } from './data';
import { WatchHelp } from './WatchHelp';
import './watchlists.css';

export const BOARD = 'module_watchlists';
/** The id asked for when the address names no list: the dashboard then opens its first one. */
const FIRST = 'first';
/** The read-only "Option watch + earnings" view (`board.py` SET_VIEW_ID): it is an error while the option list cannot be
 * read, and the other lists still open. */
const OPTION_VIEW = 'jobs.option-earnings';
const NO_LIST = 'no watch list yet';

type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready'; board: Board };
type Values = Record<string, Record<string, unknown>>;
const NO_VALUES: Values = {};
const NO_COLUMNS: Board['columns'][string] = [];
/** `stale`: numbers read before an edit, drawn until the new ones are in. */
type TabState = { status: 'loading'; values?: Values } | { status: 'down'; detail: string } | { status: 'ready' | 'stale'; values: Values };
const valuesOf = (state: TabState | undefined) => (state !== undefined && 'values' in state ? state.values : undefined);

/** A refusal's words. A locked store answers its reason in `message` and what to do in `remedy` (`app/dashboard.py`
 * `_store_locked`). */
function whyOf(body: Record<string, unknown>, status: number): string {
  const why = [body.message ?? body.error ?? body.detail, body.remedy].filter((part) => typeof part === 'string').join(' ').replace(/\.$/, '');
  return why || `HTTP ${status}`;
}

function get(path: string): Promise<Record<string, unknown>> {
  return fetch(new URL(`${PROXY}/${path}`, window.location.href).href, { cache: 'no-store' }).then(async (r) => {
    const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
    if (!r.ok || body.ok !== true) throw new Error(whyOf(body, r.status));
    return body;
  });
}

/** One of v1's edit presses through the door: the answer is the list's payload, or the refusal's words. */
function post(path: string, body: unknown): Promise<Board['payload']> {
  return fetch(new URL(`${PROXY}/${path}`, window.location.href).href, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'watchlists' },
    body: JSON.stringify(body),
  }).then(async (r) => {
    const answer = (await r.json().catch(() => ({}))) as { ok?: boolean; payload?: Board['payload']; list_id?: string };
    if (!r.ok || answer.ok !== true) throw new Error(whyOf(answer, r.status));
    return answer.payload ?? ({ list: { id: answer.list_id } } as unknown as Board['payload']);
  });
}

/** v1's `prompt()` and `confirm()`, in v2's dialog: one line of text, or nothing on Cancel. `empty` lets OK send an
 * empty line; `question` asks a yes or no instead of a line. */
type Ask = { title: string; value: string; done: (text: string) => void; empty?: boolean; question?: string };
/** The row's × column, at the far right as on v1 (avo, 12 Nov 2026). */
const REMOVE: ColumnSpec = { key: 'x', label: '', kind: 'text', sortable: false };
function AskText({ ask, onClose }: { ask: Ask; onClose: () => void }) {
  const [text, setText] = useState(ask.value);
  const ok = () => {
    onClose();
    if (text.trim() || ask.empty || ask.question !== undefined) ask.done(text.trim());
  };
  return (
    <Dialog
      title={ask.title}
      onDismiss={onClose}
      actions={
        <>
          <button type="button" className="rc-button" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="rc-button" data-variant="primary" onClick={ok}>
            OK
          </button>
        </>
      }
    >
      {ask.question !== undefined ? (
        <p className="rc-wl-question">{ask.question}</p>
      ) : (
        <input
          className="rc-input rc-wl-ask"
          aria-label={ask.title}
          value={text}
          autoFocus
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && ok()}
        />
      )}
    </Dialog>
  );
}

/** Opens a list by its id; '' opens the dashboard's first one, with no `list=` in the address to look up. */
function openList(id: string) {
  window.history.pushState(null, '', `${window.location.pathname}?view=watchlists${id && `&list=${encodeURIComponent(id)}`}`);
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
        <span className="rc-wl-caret" aria-hidden="true">▾</span>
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
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const asked = listFrom(address);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [tab, setTab] = useState<string | null>(null);
  const [tabs, setTabs] = useState<Record<string, TabState>>({});
  const [watchFor, setWatchFor] = useState<string | null>(null);
  const watch = useWatchLists('watchlists');
  const [ask, setAsk] = useState<Ask | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  // The save on its way, of the list on screen: one at a time, and another list starts free of it. The ref is what a
  // press reads, since a question answered late still holds the press of an older drawing.
  const [busy, setBusy] = useState(false);
  const saving = useRef<object | null>(null);
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<Suggestion[]>([]);
  const [into, setInto] = useState<string | null>(null);
  const searchSeq = useRef(0);
  // Bumped when another list opens and when a press is stored: an answer started before it is from an older board
  // (a tab's numbers, a press on the list left behind) and is dropped instead of drawn over the newer one.
  const gen = useRef(0);
  // REFRESH (#2187) reads the list again; a view that opens another list sets its tab once that list is in.
  const [reload, setReload] = useState(0);
  const pendingTab = useRef<string | null>(null);

  useEffect(() => {
    let live = true;
    gen.current += 1;
    setLoaded({ status: 'loading' });
    setTabs({});
    setTab(pendingTab.current);
    pendingTab.current = null;
    setRefusal(null);
    setInto(null);
    setAsk(null); // an open question is about the list left behind
    saving.current = null; // and so is a save on its way
    setBusy(false);
    get(`${encodeURIComponent(asked || FIRST)}/board`)
      .then((body) => live && setLoaded({ status: 'ready', board: body as unknown as Board }))
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [asked, reload]);

  const board = loaded.status === 'ready' ? loaded.board : null;
  const data = board?.payload ?? null;
  const shownTab = tab ?? data?.tab ?? 'price';
  const listId = data?.list.id ?? '';

  // Price rides the first payload and asks for its 3M lines after it (#2392); every other tab is asked for once, the
  // first time it is opened (v1 does the same).
  const part = shownTab === 'price' ? 'trend' : shownTab;
  useEffect(() => {
    if (data === null || (tabs[part] !== undefined && tabs[part].status !== 'stale')) return;
    const g = gen.current;
    const put = (state: TabState) => g === gen.current && setTabs((t) => ({ ...t, [part]: state }));
    setTabs((t) => ({ ...t, [part]: { status: 'loading', values: valuesOf(t[part]) } }));
    get(`${encodeURIComponent(listId)}/columns/${encodeURIComponent(part)}`)
      .then((body) => put({ status: 'ready', values: (body.values ?? {}) as Values }))
      .catch((e: unknown) => put({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
  }, [data, listId, part, tabs]);

  const v1 = board?.columns[shownTab] ?? board?.columns.price ?? NO_COLUMNS;
  const onMap = data?.list.map === true;
  const removable = data !== null && data.list.job !== 'view';
  const columns = useMemo(() => [...withNote(shownTab === 'price' ? withTrend(columnsOf(v1)) : columnsOf(v1), onMap), ...(removable ? [REMOVE] : [])], [v1, onMap, removable, shownTab]);
  const kinds = useMemo(() => new Map([[TREND_COLUMN.key, 'pct'], ...v1.map(([key, , , kind]): [string, string] => [key, kind])]), [v1]);
  const tabState = shownTab === 'price' ? null : tabs[shownTab];
  const partState = tabs[part];
  const values = valuesOf(partState) ?? NO_VALUES;
  const rows = useMemo(
    () => (data?.sections ?? []).flatMap((s) => rowsOf(s.rows, v1, values, shownTab === 'options').map((r) => ({ ...r, id: `${s.id}:${r.id}`, group: s.id }))),
    [data, v1, values, shownTab],
  );

  const formatCell = (column: ColumnSpec, value: Value | object) =>
    column.key === 't' ? String(value ?? '') : cellText(kinds.get(column.key) ?? 'text', value as Value);
  const renderCell = (column: ColumnSpec, row: Row, text: string) => {
    if (column.key === 'p3M' && shownTab === 'price') {
      const line = values[String(row.cells.sym)]?.line;
      if (line === undefined && partState?.status === 'loading') return <span aria-hidden="true" />;
      const label = `3M ${cellText('pct', row.cells.p3M as Value)}`;
      return Array.isArray(line) ? (
        <span title={label}>
          <Sparkline points={line as number[]} label={label} />
        </span>
      ) : undefined;
    }
    if (column.key === 'x') {
      const sym = String(row.cells.sym);
      return (
        <button
          type="button"
          className="rc-icon-button rc-wl-x"
          aria-label={`Remove ${sym}`}
          title="Take it off this list"
          onClick={() => setAsk({ title: 'Remove symbol', value: '', question: `Take ${sym} off this list?`, done: () => press('symbol/remove', { symbol: sym }) })}
        >
          ×
        </button>
      );
    }
    if (column.key === 'hand') {
      const sym = String(row.cells.sym);
      const note = row.cells.hand == null ? '' : String(row.cells.hand);
      return (
        <button
          type="button"
          className="rc-wl-note"
          title={`Short name of ${sym}, written by hand. Click to change it.`}
          onClick={() => setAsk({ title: `Short name of ${sym}`, value: note, empty: true, done: (text) => press('symbol/note', { symbol: sym, note: text }) })}
        >
          ✎ {note || 'no short name'}
        </button>
      );
    }
    // The row's own unit, only where it has one: a yield's %, the reverse repo's B (v1, on the Price tab).
    if (column.key === 'last' && row.cells.unit && text !== MISSING)
      return (
        <>
          {text}
          <span className="rc-wl-unit">{String(row.cells.unit)}</span>
        </>
      );
    const tone = toneOf(kinds.get(column.key) ?? '', row.cells[column.key] as Value);
    return tone === null ? undefined : <span className="rc-td-tone" data-tone={tone}>{text}</span>;
  };

  // A long list's column is sized by its widest cell: for the 3M column that is the line, not the figure it sorts by.
  const drawnText = (column: ColumnSpec, row: Row) => (column.key === 'p3M' && Array.isArray(values[String(row.cells.sym)]?.line) ? '\u2500'.repeat(12) : undefined);

  const footer = { source: 'Watch lists · prices and statements stores', asof: data?.session ?? null, nowMs, build: 'live read' };
  const count = data?.counts.symbols ?? 0;
  const tabLabels = data?.tabs ?? [];
  const view = data?.list.job === 'view';
  const counts = data === null ? '' : countsLine(data);
  const jobList = data !== null && data.list.job !== '';

  // Saved views (#2187, avo "4B"): which list and which column set.
  const views = useScreenViews(
    'module_watchlists',
    () => ({ list: listId, tab: shownTab }),
    (state: ScreenState | null) => {
      if (state === null && asked !== '') return openList('');
      const next = state !== null && typeof state.list === 'string' ? state.list : listId;
      const want = state !== null && typeof state.tab === 'string' ? state.tab : null;
      if (next !== listId && next !== '') {
        pendingTab.current = want;
        openList(next);
      } else setTab(want);
    },
  );
  const sectionOf = (id: string) => data?.sections.find((sec) => sec.id === id);
  const groups = useMemo(() => headings(data?.sections ?? []), [data]);
  // The default is the first named section; the unnamed one (section "_") is labelled Unsorted (#2269 UXV2B-F3).
  const intoId =
    into !== null && data?.sections.some((sec) => sec.id === into)
      ? into
      : (data?.sections.find((sec) => sec.name)?.id ?? data?.sections[0]?.id ?? null);

  /** One save at a time: a press made meanwhile is refused in words. `done` gets the answer and whether the list it was
   * pressed on is still the one on screen. */
  function save(path: string, body: unknown, done: (answer: Board['payload'], here: boolean) => void) {
    if (saving.current !== null) return setRefusal('the change before it was still being saved. Make this one again');
    const mine = (saving.current = {});
    setBusy(true);
    setRefusal(null);
    const g = gen.current;
    post(path, body)
      .then((answer) => {
        void watch.reload(); // the tile's menu counts the same lists
        done(answer, g === gen.current);
      })
      .catch((e: unknown) => {
        const why = e instanceof Error ? e.message : String(e);
        setRefusal(g === gen.current || data === null ? why : `${data.list.name}: ${why}`);
      })
      .finally(() => {
        if (saving.current !== mine) return;
        saving.current = null;
        setBusy(false);
      });
  }

  /** The open list's board drawn again after a change. */
  function draw(next: Board) {
    gen.current += 1;
    setLoaded({ status: 'ready', board: next });
    // The 3M lines are on the first tab: they stay up while they are read again, so an edit does not blank or re-sort them.
    setTabs(({ trend }): Record<string, TabState> => {
      const old = valuesOf(trend);
      return old === undefined ? {} : { trend: { status: 'stale', values: old } };
    });
  }

  /** A press, then the board drawn again from the payload it answers with; a refusal is said above the table. */
  function press(path: string, body: unknown) {
    if (board === null) return;
    save(path ? `${encodeURIComponent(listId)}/${path}` : encodeURIComponent(listId), body, (payload, here) => {
      if (here) draw({ ...board, payload }); // else another list opened meanwhile: its board stays
    });
  }

  /** A press in the tile's menu changed the lists (#3379): the table and the picker are read again under it. */
  function follow() {
    if (board === null) return;
    const g = gen.current;
    const still = () => g === gen.current && saving.current === null; // a save on its way brings its own board
    get(`${encodeURIComponent(listId)}/board`)
      .then((body) => still() && draw(body as unknown as Board))
      .catch((e: unknown) => still() && views.setNote(`The change is stored, but this table could not be read again: ${e instanceof Error ? e.message : String(e)}`));
  }
  const menu: typeof watch = {
    ...watch,
    toggle: async (...pressed) => {
      const refused = await watch.toggle(...pressed);
      if (refused === null) follow();
      return refused;
    },
    create: async (...typed) => {
      const made = await watch.create(...typed);
      if (made) follow();
      return made;
    },
  };

  function search(text: string) {
    setQuery(text);
    setFound([]); // Enter adds the first suggestion: never one found for the letters before these
    const seq = ++searchSeq.current;
    if (!text.trim()) return;
    fetch(new URL(`${PROXY}/search?q=${encodeURIComponent(text.trim())}`, window.location.href).href, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { rows: [] }))
      .then((d: { rows?: { symbol: string; ticker: string; name: string; exchange: string }[] }) => {
        if (seq === searchSeq.current)
          setFound((d.rows ?? []).map((row) => ({ id: row.symbol, label: row.ticker, detail: [row.name, row.exchange].filter(Boolean).join(' · ') })));
      })
      .catch(() => undefined);
  }

  function add(symbol: string) {
    if (busy) return; // the press would be refused: what was typed stays in the box
    search('');
    press('symbol/add', { symbol, ...(intoId !== null && !jobList ? { section_id: intoId } : {}) });
  }

  /** v1's drop: the row's section, then that section's order with the row in its new place (symbols as written). */
  function moveRow(rowId: string, group: string, before: string | null) {
    const target = sectionOf(group);
    const moved = rows.find((r) => r.id === rowId);
    if (target === undefined || moved === undefined) return;
    const symbol = String(moved.cells.sym);
    const order = target.rows.map((r) => r.sym).filter((sym) => sym !== symbol);
    const at = before === null ? -1 : order.indexOf(String(rows.find((r) => r.id === before)?.cells.sym));
    order.splice(at < 0 ? order.length : at, 0, symbol);
    press('symbol/move', { symbol, section_id: target.id, order });
  }

  function moveSection(group: string, before: string | null) {
    if (data === null) return;
    const order = data.sections.map((sec) => sec.id).filter((id) => id !== group);
    const at = before === null ? -1 : order.indexOf(before);
    order.splice(at < 0 ? order.length : at, 0, group);
    press('sections/order', { order });
  }

  function listMenu(what: 'rename' | 'describe' | 'new' | 'delete') {
    if (what !== 'new' && data === null) return;
    if (what === 'rename' && data !== null) setAsk({ title: 'List name', value: data.list.name, done: (name) => press('', { name }) });
    if (what === 'describe' && data !== null)
      setAsk({ title: 'Description', value: data.list.description, empty: true, done: (description) => press('', { description }) });
    if (what === 'delete' && data !== null)
      setAsk({
        title: 'Delete list',
        value: '',
        question: `Delete "${data.list.name}" and its ${data.counts.symbols} symbols?`,
        done: () =>
          save(`${encodeURIComponent(listId)}/delete`, {}, (_, here) => {
            if (here) openList('');
            else if (saving.current !== null) return; // a save on the list opened since: its own answer carries the lists
            setReload((n) => n + 1); // the first list's address may already be the open one; the picker loses the name
          }),
      });
    if (what === 'new')
      setAsk({
        title: 'New list name',
        value: '',
        done: (name) => save('new', { name }, (made) => openList(made.list.id)),
      });
  }

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="Watch lists"
            state={loaded.status}
            count={count}
            scope={counts}
            off={{
              ...(view ? { ADD: "This list is the jobs' view; add symbols on the list it shows" } : {}),
              ...(loaded.status === 'loading' ? { REFRESH: 'The list is loading' } : busy ? { REFRESH: 'A change is being saved' } : {}),
              ...views.off,
            }}
            layouts={views.layouts}
            onRefused={views.setNote}
            onAction={(action) => {
              if (action === 'REFRESH') {
                setReload((n) => n + 1);
                void watch.reload(); // the tile's menu shows the same lists
              } else if (action === 'ADD') document.querySelector<HTMLInputElement>('[data-rc="wl-add"] input')?.focus();
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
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
        {loaded.status === 'down' &&
          (loaded.detail === NO_LIST ? (
            <Notice detail="A watch list is yours, not downloaded: nothing fetches one. Import your TradingView exports with `python -m revenuechaser.module_watchlists import <folder> --apply`, or make an empty list here, and this board shows it with its sections and Price columns.">
              No watch list yet.
            </Notice>
          ) : asked === OPTION_VIEW ? (
            <Notice tone="neg" detail={`${loaded.detail}. Press Refresh to try again; the other lists open as usual.`}>
              The option list could not be read right now.
            </Notice>
          ) : (
            <Notice tone="neg" detail="Your lists are kept. Press Refresh to try again.">
              {`The watch list could not be read: ${loaded.detail}`}
            </Notice>
          ))}
        {loaded.status === 'down' && loaded.detail !== NO_LIST && asked !== '' && (
          <button type="button" className="rc-button rc-wl-first" onClick={() => openList('')}>
            Open the first list
          </button>
        )}
        {data === null && refusal !== null && <Notice tone="neg">{`Not saved: ${refusal}`}</Notice>}
        {loaded.status === 'down' && loaded.detail === NO_LIST && (
          <button type="button" className="rc-button rc-wl-first" onClick={() => listMenu('new')}>
            New list
          </button>
        )}
        {data !== null && (
          <>
            <div className="rc-wl-head" data-rc="wl-head">
              <ListPicker lists={data.lists} current={listId} name={data.list.name} />
              <p className="rc-wl-desc">
                {[data.list.description, counts].filter(Boolean).join(' · ')}
              </p>
              <span className="rc-wl-stamp">{data.session ? `Prices as of ${plainDays(data.session)}` : 'No stored prices yet'}</span>
              {!view && !jobList && (
                <a className="rc-button rc-wl-export" href={`${PROXY}/${encodeURIComponent(listId)}/export.txt`} download>
                  Export
                </a>
              )}
              <details className="rc-board-overflow rc-wl-more" data-rc="wl-list-menu">
                <summary className="rc-button" aria-label="List menu">⋯</summary>
                <ul className="rc-board-overflow-list" role="menu">
                  {(jobList ? (['new'] as const) : data.list.fed ? (['rename', 'describe', 'new'] as const) : (['rename', 'describe', 'new', 'delete'] as const)).map((what) => (
                    <li key={what}>
                      <button
                        type="button"
                        className="rc-board-overflow-row"
                        role="menuitem"
                        onClick={(e) => {
                          e.currentTarget.closest('details')?.removeAttribute('open');
                          listMenu(what);
                        }}
                      >
                        {{ rename: 'Rename list', describe: 'Edit description', new: 'New list', delete: 'Delete list' }[what]}
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            </div>
            {asked !== '' && data.asked !== null && <Notice tone="amber">{`No watch list "${data.asked}": showing ${data.list.name}.`}</Notice>}
            <div className="rc-wl-bar" data-rc="wl-bar">
              <SegmentedControl
                options={tabLabels.map((t) => t.label)}
                selected={tabLabels.find((t) => t.key === shownTab)?.label ?? ''}
                onSelect={(label) => {
                  const key = tabLabels.find((t) => t.label === label)?.key ?? 'price';
                  // A tab whose numbers could not be read is asked for again when it is pressed again.
                  const read = key === 'price' ? 'trend' : key;
                  if (tabs[read]?.status === 'down') setTabs(({ [read]: _, ...rest }) => rest);
                  setTab(key);
                }}
                label="Column set"
              />
            </div>
            <Panel
              title={data.list.name}
              count={count}
              description={data.list.description || 'One of your watch lists, as the v1 board shows it.'}
              honestScope="Every press is v1's own route; a removal asks first, and the store keeps each change in its history."
              footer={footer}
            >
              {!view && (
                <div className="rc-wl-add" data-rc="wl-add">
                  <SuggestBox
                    value={query}
                    onChange={search}
                    suggestions={found}
                    onPick={(item) => add(item.id)}
                    onEnterFree={(text) => text.trim() && add(text.trim())}
                    label="Add a symbol"
                    placeholder="Add a symbol — type a ticker or a name"
                  />
                  {!jobList && data.sections.length > 0 && (
                    <label className="rc-wl-into">
                      into
                      <select className="rc-input" value={intoId ?? ''} onChange={(e) => setInto(e.target.value)}>
                        {data.sections.map((sec) => (
                          <option key={sec.id} value={sec.id}>
                            {sec.name || 'Unsorted'}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {!jobList && (
                    <button
                      type="button"
                      className="rc-button"
                      onClick={() => setAsk({ title: 'New section name', value: '', done: (name) => press('section/add', { name }) })}
                    >
                      + Section
                    </button>
                  )}
                  {busy && <span className="rc-wl-busy" role="status">Saving…</span>}
                </div>
              )}
              {refusal !== null && <Notice tone="neg">{`Not saved: ${refusal}`}</Notice>}
              {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
              {tabState?.status === 'down' && <Notice tone="neg">{`${tabState.detail}. The numbers could not be read. Press the tab to try again.`}</Notice>}
              {part === 'trend' && partState?.status === 'down' && <Notice tone="neg">{`The 3M lines could not be read: ${partState.detail}. Press the Price tab to try again.`}</Notice>}
              {tabState?.status === 'loading' && <SkeletonRows widths={['20%', '30%', '20%']} rows={4} running="Reading the numbers for this tab…" />}
              {count === 0 && groups.every((g) => g.label === '') ? (
                <Notice>{view ? 'This list is empty.' : 'This list is empty. Type a ticker above to add one.'}</Notice>
              ) : (
                <DataTable
                  key={listId}
                  caption={data.list.name}
                  columns={columns}
                  rows={rows}
                  groups={groups}
                  fill
                  formatCell={formatCell}
                  renderCell={renderCell}
                  evenRows={!onMap}
                  drawnText={drawnText}
                  listCount={watch.count}
                  onOpenWatchLists={(t) => setWatchFor((now) => (now === t ? null : t))}
                  onMove={jobList ? undefined : moveRow}
                  onMoveGroup={jobList ? undefined : moveSection}
                  groupActions={
                    jobList
                      ? undefined
                      : (group) => (
                          <>
                            <button
                              type="button"
                              className="rc-icon-button rc-wl-sec-edit"
                              aria-label={`Add into ${sectionOf(group)?.name || 'Unsorted'}`}
                              title="Add the next symbol to this section"
                              onClick={() => setInto(group)}
                            >
                              +
                            </button>
                            <button
                              type="button"
                              className="rc-icon-button rc-wl-sec-edit"
                              aria-label={`Rename ${sectionOf(group)?.name || 'Unsorted'}`}
                              title="Rename section"
                              onClick={() => {
                                const sec = sectionOf(group);
                                if (sec !== undefined)
                                  setAsk({ title: 'Section name', value: sec.name, done: (name) => press('section/rename', { section_id: sec.id, name }) });
                              }}
                            >
                              ✎
                            </button>
                            <button
                              type="button"
                              className="rc-icon-button rc-wl-sec-edit"
                              aria-label={`Delete ${sectionOf(group)?.name || 'Unsorted'}`}
                              title="Delete section"
                              onClick={() =>
                                setAsk({
                                  title: 'Delete section',
                                  value: '',
                                  question: 'Delete this section? Its symbols move to the first section.',
                                  done: () => press('section/delete', { section_id: group }),
                                })
                              }
                            >
                              ×
                            </button>
                          </>
                        )
                  }
                />
              )}
            </Panel>
            <WatchHelp />
          </>
        )}
        {ask !== null && <AskText ask={ask} onClose={() => setAsk(null)} />}
        {watchFor !== null && (
          <WatchSheet key={watchFor} ticker={watchFor} watch={menu} onClose={() => setWatchFor(null)} />
        )}
      </div>
    </Shell>
  );
}
