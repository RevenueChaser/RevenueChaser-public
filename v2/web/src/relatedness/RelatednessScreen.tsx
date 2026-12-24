/** The Relatedness board in v2 (claude-coordinator `repos/revenuechaser/board_relatedness/plans/2026-12-23_2135_claude-a_
 * v2-relatedness-board-plan.md`, PR B). v1 (`module_relatedness/report.py`) is the input: one company and the 25 whose
 * business is closest to it. The filters and the search narrow the companies to pick from, never the peer list.
 *
 * The envelope gives the companies, the part `rel-head` what v1 says around them, and each company's peers are in the
 * stored part `peers-<nnn>` of the same run.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { providerHealth } from '../board/health';
import {
  AppBar, Chip, CommandBox, DataTable, FilterBar, Notice, ScreenToolbar, Shell, SkeletonRows, StatusLine, SymbolTile, Tile,
} from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useFocal } from '../components/focal';
import { SuggestBox } from '../components/suggest';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, without } from '../screener/filters';
import { runRefresh } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import {
  allStale, BY_SCORE, classLine, columnsOf, figureText, headOf, marksOf, moreText, namesOf, partKey, peerRows, peersIn, searchWith, STALE, viewFrom,
  type Mark, type Peer, type RelData, type RelHead,
} from './data';
import './relatedness.css';

const BOARD = 'module_relatedness';

type Envelope = { run_id: string; data_asof: string | null; data: RelData };
/** Null is a run from before this screen; 'unread' a part that did not load, or that another run wrote. */
type Head = RelHead | null | 'unread';
type Loaded = { status: 'loading' } | { status: 'no data' } | { status: 'down'; detail: string } | { status: 'ready'; env: Envelope; stored: Head };
/** A company's peers, for one read of the board. */
type Peers = { env: Envelope; ticker: string; list: Peer[] | null };

const url = (path: string) => new URL(`/api/v1/boards/${BOARD}${path}`, window.location.href).href;
const byScore = (sort: Sort) => sort.key === BY_SCORE.key && sort.direction === BY_SCORE.direction;
/** The body, or null when the door has none (404). */
async function read(path: string): Promise<unknown> {
  const r = await fetch(url(path));
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

export default function RelatednessScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [reload, setReload] = useState(0);
  const [again, setAgain] = useState(0);
  const [peers, setPeers] = useState<Peers | null>(null);
  const [all, setAll] = useState(() => viewFrom(address).all);
  const [sort, setSort] = useState<Sort>(() => sortFromSearch(address) ?? BY_SCORE);
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const searchBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    // Side by side, and shown together: the totals belong to one run.
    Promise.all([read(''), read('/part/rel-head').catch(() => 'unread' as const)])
      .then(([body, part]) => {
        if (!live) return;
        if (body === null) return setLoaded({ status: 'no data' });
        const env = body as Envelope;
        const run = (part as { run_id?: string } | null)?.run_id;
        setLoaded({ status: 'ready', env, stored: part === null ? null : run === env.run_id ? headOf(part) : 'unread' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [reload]);

  function refresh() {
    setRefreshing(true);
    setNote(null);
    void runRefresh('module_relatedness/refresh').then((refused) => {
      setRefreshing(false);
      setNote(refused);
      if (refused === null) setReload((n) => n + 1);
    });
  }
  useJobEnds(BOARD, () => setReload((n) => n + 1));

  const env = loaded.status === 'ready' ? loaded.env : null;
  const stored = loaded.status === 'ready' ? loaded.stored : null;
  const head = stored === 'unread' ? null : stored;
  const names = useMemo(() => (env === null ? [] : namesOf(env.data)), [env]);
  const byTicker = useMemo(() => new Map(names.map((n) => [n.ticker, n])), [names]);
  const everyStale = useMemo(() => allStale(names), [names]);
  const meta = useMemo(() => head?.filters ?? { indexes: [...new Set(env?.data.index_sets.flat())].sort(), earnings_mode: 'filter' }, [head, env]);
  const sectors = useMemo(() => (env === null ? undefined : gicsNodes(names)), [env, names]);
  // No Theme on this board (avo 16 Nov 2026): one kept from another board is left alone and does not filter here.
  const { filters, change, search: searchFor, linked, setLinked, notes } = useBoardFilters(BOARD, null, sectors, undefined);
  // v1: typing waits for a 150 ms pause before the list narrows (`renderSoon`).
  useEffect(() => {
    const t = setTimeout(() => searchFor(query), 150);
    return () => clearTimeout(t);
  }, [query, searchFor]);
  const visible = useMemo(() => names.filter((n) => passAll(n, filters, now)), [names, filters, now]);
  const counts = useMemo(() => {
    if (editing === null) return undefined;
    const rest = without(filters, editing);
    return facetCounts(editing, names.filter((n) => passAll(n, rest, now)), meta, now);
  }, [editing, names, filters, meta, now]);

  const [first] = useState(() => viewFrom(address).focal);
  const picker = useFocal({ status: loaded.status, rows: names, visible, asked: first });
  const { focal, away } = picker;

  // A new company opens short again (v1 `onFocal`); the first one keeps what the address says.
  const before = useRef<string | null>(null);
  useEffect(() => {
    if (focal === null) return;
    if (before.current !== null && before.current !== focal) setAll(false);
    before.current = focal;
    setWatchOpen(null);
  }, [focal]);

  useEffect(() => {
    if (focal === null) return;
    const to = searchWithSort(searchWith(window.location.search, { focal, all }), byScore(sort) ? null : sort);
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [focal, all, sort]);

  // Peers are drawn only with the run they were scored in. A part of another run means that the board was built again
  // since this page read it: it is read again, once for each such run.
  const followed = useRef<string | null>(null);
  useEffect(() => {
    if (env === null || focal === null) return;
    let live = true;
    read(`/part/${partKey(focal, env.data.peers_shards)}`)
      .then((part) => {
        if (!live) return;
        const run = (part as { run_id?: string } | null)?.run_id;
        if (part !== null && run !== env.run_id && run !== undefined && followed.current !== run) {
          followed.current = run;
          setReload((n) => n + 1);
        } else setPeers({ env, ticker: focal, list: part !== null && run !== env.run_id ? null : peersIn(part, focal) });
      })
      .catch(() => live && setPeers({ env, ticker: focal, list: null }));
    return () => {
      live = false;
    };
  }, [env, focal, again]);

  // Saved views: the shared filters, the search, the company, the open fold and the sort.
  const views = useScreenViews(
    BOARD,
    () => ({ filters, query, focal, allPeers: all, sort: byScore(sort) ? null : sort }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const q = typeof s.query === 'string' ? s.query : '';
      const by = s.sort as Sort | null | undefined;
      change({ ...filtersFrom(s.filters), q });
      setQuery(q);
      if (typeof s.focal === 'string') {
        picker.ask(s.focal);
        before.current = s.focal; // the view says how its company opens
      } else if (state === null) picker.reset();
      setAll(s.allPeers === true);
      setSort(typeof by?.key === 'string' && (by.direction === 'asc' || by.direction === 'desc') ? { key: by.key, direction: by.direction } : BY_SCORE);
    },
  );

  const main = head?.writer ?? env?.data.writer ?? null;
  const company = picker.row;
  const title = company === undefined || company.name === company.ticker ? '' : ` — ${company.name}`;
  const shown = peers !== null && peers.env === env && peers.ticker === focal ? peers.list : undefined;
  const limit = all ? Infinity : head?.visible_peers ?? 10;
  const rows = useMemo(() => (shown ? peerRows(shown, sort, limit) : []), [shown, sort, limit]);
  const tags = useMemo(() => new Map((shown ?? []).map((p) => [p.peer, p.shared ?? []])), [shown]);
  const columns = useMemo(() => columnsOf(head?.beyond_h ?? 1), [head]);
  const cell = useCallback(
    (column: ColumnSpec, row: Row) =>
      column.key !== 'peer' ? undefined : (
        <span className="rc-rel-peer">
          <span>
            <b>{row.id}</b>
            {String(row.cells.peer).slice(row.id.length)} <Marks marks={marksOf(byTicker.get(row.id), main, everyStale)} />
          </span>
          <span className="rc-rel-tags">
            {tags.get(row.id)?.map((t) => <span key={t}>{t}</span>)}
          </span>
        </span>
      ),
    [byTicker, main, everyStale, tags],
  );

  const health = providerHealth(head?.provider_health);
  const scope = `${visible.length.toLocaleString('en-US')} names`;
  const build = env === null ? 'build —' : `build ${env.run_id.slice(0, 8)}`;

  const body = (() => {
    if (loaded.status === 'loading') return <SkeletonRows widths={['40%', '10%', '10%', '40%']} rows={10} running="Loading the companies…" />;
    if (loaded.status === 'down') return <Notice tone="neg">{`The board did not load (${loaded.detail}). Reload the page.`}</Notice>;
    if (loaded.status === 'no data' || names.length === 0)
      return <Notice>No profiles yet. The weekly Sunday run (RC-Relatedness-OffPeak) copies them from the SEC service.</Notice>;
    if (focal === null) return visible.length > 0 ? null : <Notice>No companies match the current filters.</Notice>;
    if (shown === undefined) return <SkeletonRows widths={['40%', '10%', '10%', '40%']} rows={10} running={`Loading the companies related to ${focal}…`} />;
    if (shown === null)
      return (
        <Notice tone="neg">
          The peers did not load.{' '}
          <button
            type="button"
            className="rc-button"
            onClick={() => {
              followed.current = null; // the newer run may be whole by now
              setPeers(null);
              setAgain((n) => n + 1);
            }}
          >
            Try again
          </button>
        </Notice>
      );
    if (shown.length === 0) return <Notice>No peers.</Notice>;
    return (
      <>
        <p className="rc-rel-sub">1d to 10d: how alike the two prices moved (correlation of moves over that many days).</p>
        <DataTable
          columns={columns}
          rows={rows}
          sort={sort}
          onSortChange={setSort}
          listCount={watch.count}
          onOpenWatchLists={(t) => setWatchOpen(watchOpen === t ? null : t)}
          caption={`${rows.length} of ${shown.length} related companies`}
          formatCell={figureText}
          renderCell={cell}
        />
        {rows.length < shown.length && (
          <button type="button" className="rc-button rc-rel-more" onClick={() => setAll(true)}>
            {moreText(shown.length, rows.length)}
          </button>
        )}
      </>
    );
  })();

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} onPickTicker={picker.ask} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="Relatedness"
            state={refreshing ? 'running' : loaded.status}
            count={visible.length}
            scope={scope}
            off={{ ADD: ADD_LATER, ...views.off, ...(refreshing ? { REFRESH: 'A refresh is running' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              if (action === 'REFRESH') refresh();
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={
        <StatusLine rows={visible.length} running={loaded.status === 'loading' ? 'Loading the companies…' : undefined} build={build} asof={env?.data_asof ?? 'unknown'} />
      }
    >
      <div className="rc-rel" data-rc="relatedness">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {health !== null && <Notice tone="amber">{health}</Notice>}
        {env !== null && head === null && (
          <Notice tone="amber">
            {stored === null ? 'The totals of this run are not stored. Press REFRESH to write them.' : 'The totals of this run did not load. Reload the page.'}
          </Notice>
        )}
        {head && (
          <>
            <p className="rc-rel-sub" data-rc="rel-sub">
              <span>{head.sub}</span>
              <span>{`Last sync: ${head.sync_text}`}</span>
            </p>
            <div className="rc-tile-strip" data-rc="rel-tiles">
              {head.tiles.map((t) => (
                <Tile key={t.key} label={t.label} value={t.value} comparison={t.lines.join(' · ')} />
              ))}
            </div>
          </>
        )}
        {everyStale && (
          <p className="rc-rel-sub" data-rc="rel-stale" title={STALE.title}>
            {`All ${names.length.toLocaleString('en-US')} companies: profiled under an older model/prompt; refreshes on the next run.`}
          </p>
        )}
        <FilterBar
          filters={barFilters(filters, meta, now).filter((f) => f.id !== 'theme' && (f.id !== 'search' || f.on))}
          scope={scope}
          onRemove={(id) => {
            if (id === 'search') setQuery('');
            change(without(filters, id));
          }}
          linked={linked}
          onLinked={setLinked}
          notes={notes}
          onClear={() => {
            change(defaults());
            setQuery('');
            setEditing(null);
          }}
          onOpen={(id) => (id === 'search' ? (setEditing(null), searchBox.current?.focus()) : setEditing(editing === id ? null : id))}
          openId={editing}
          onClose={() => setEditing(null)}
          trail={
            <span className="rc-filter-search">
              <input
                ref={searchBox}
                className="rc-input"
                type="search"
                placeholder="Search ticker or name…"
                aria-label="Search ticker or name"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </span>
          }
        >
          {editing !== null && (
            <FilterEditor id={editing} state={filters} onChange={change} meta={meta} now={now} sectors={sectors ?? {}} themes={{}} counts={counts} onDone={() => setEditing(null)} />
          )}
        </FilterBar>
        <div className="rc-rel-pick" data-rc="rel-pick">
          <span className="rc-rel-label">Ticker</span>
          <SuggestBox {...picker.box} label="Focal company: ticker or name" placeholder="Search ticker or name" />
        </div>
        {away !== null && (
          <Notice tone="amber" detail={focal === null ? undefined : `${focal} stays open.`}>
            {away.hidden ? `${away.ticker} is hidden by your filters.` : `${away.ticker} is not on this board${away.known ? ': it has no business profile.' : '.'}`}
          </Notice>
        )}
        {company !== undefined && (
          <div className="rc-rel-focal" data-rc="rel-focal">
            <h2 aria-label={`Most related to ${company.ticker}${title}`}>
              Most related to <SymbolTile ticker={company.ticker} lists={watch.count(company.ticker)} onOpen={() => setWatchOpen(watchOpen === company.ticker ? null : company.ticker)} />
              <b>{company.ticker}</b>
              {title} <Marks marks={marksOf(company, main, everyStale)} />
            </h2>
            <p>{classLine(company)}</p>
          </div>
        )}
        {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
        {body}
        {head && (
          <details className="rc-rel-help" data-rc="rel-help">
            <summary>What am I looking at?</summary>
            <p>{head.help}</p>
          </details>
        )}
        {env !== null && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {footerLine({ source: 'SEC annual reports · Relatedness job', asof: env.data_asof, nowMs, build })}
          </p>
        )}
      </div>
    </Shell>
  );
}

function Marks({ marks }: { marks: readonly Mark[] }) {
  return marks.map((m) => <Chip key={m.label} label={m.label} title={m.title} tone={m === STALE ? 'amber' : 'neutral'} />);
}
