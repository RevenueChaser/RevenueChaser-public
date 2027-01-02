/** The SEC 13F board in v2 (claude-coordinator `repos/revenuechaser/board_sec_13f/plans/2026-12-23_2240_claude-a_v2-sec-
 * 13f-board-plan.md`). v1 (`module_sec_13f/report.py`) is the input: what every 13F filer holds of each company, quarter
 * by quarter, and a row's detail; beside that Tickers tab, one filer or type of filer, one ETF, Congress, and the insiders.
 *
 * The board holds about 25,000 rows. The envelope has the first of them in v1's own order; the next page of that order
 * reads the next part. A sort, a filter, a search or the rows with no shares need every row, so they read all parts
 * first: a list ranked over a part of the rows is never shown.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { providerHealth } from '../board/health';
import {
  AppBar, CommandBox, DataTable, DetailRail, Dialog, FilterBar, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine,
} from '../components';
import { askedFrom, nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useNarrow } from '../components/table';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, themeNodes, without, type FilterState } from '../screener/filters';
import { runRefresh } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import {
  boardOrder, canSort, cellOf, columnsOf, emptiesText, isFixed, linesOf, moreText, newestSettled, olderPeriod, ordered, PAGE, sameSort, staleText, tableRow, type Line,
} from './data';
import { Breaks, BREAKS_NOTE, NotReady, TickerRail } from './Detail';
import { Congress } from './Congress';
import { Insiders } from './Insiders';
import { Etfs } from './Etfs';
import { Investors } from './Investors';
import { useBoard, useDetail, useLive, useLookup, useRows } from './load';
import { useSettled } from './parts';
import { placeFrom, placeToSearch, placeToView, TABS, withRemembered, type Place, type Tab } from './tabs';
import './sec13f.css';

const BOARD = 'module_sec_13f';
/** v1's bar on this board: no Earnings. One kept from another board stays kept and does not filter here. */
const noEarnings = (F: FilterState): FilterState => ({ ...F, earn: 'any', earnFilter: false });

export default function Sec13fScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const { loaded, env, part, reload, again } = useBoard();
  const data = env?.data ?? null;
  const head = data?.head ?? null;
  const live = useLive(env, reload);
  const [asked, setAsked] = useState<Sort | null>(() => sortFromSearch(address));
  const [showEmpty, setShowEmpty] = useState(() => new URLSearchParams(address).get('empty') === '1');
  const [query, setQuery] = useState('');
  const [pages, setPages] = useState(1);
  const [editing, setEditing] = useState<string | null>(null);
  const [open, setOpen] = useState(() => askedFrom(address));
  const [breaksOf, setBreaksOf] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const narrow = useNarrow();
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return withRemembered(placeFrom((key) => q.get(key), window.location.hash));
  });
  const go = useCallback((to: Partial<Place>) => setPlace((was) => ({ ...was, ...to })), []);
  const { tab } = place;
  // Read when the tab is first opened, and kept: the answer is of about 1.6 MB.
  const [congressSeen, setCongressSeen] = useState(tab === 'Congress');
  if (tab === 'Congress' && !congressSeen) setCongressSeen(true);
  const congress = useLookup(congressSeen ? 'congress' : null);
  // Two answers: all trades are cut to the newest, the buys and sales are not.
  const [insidersSeen, setInsidersSeen] = useState<ReadonlyArray<Place['insiderTrades']>>([]);
  if (tab === 'Insiders' && !insidersSeen.includes(place.insiderTrades)) setInsidersSeen([...insidersSeen, place.insiderTrades]);
  const sidedTrades = useLookup(insidersSeen.includes('sided') ? 'insiders' : null);
  const allTrades = useLookup(insidersSeen.includes('all') ? 'insiders?trades=all' : null);
  const searchBox = useRef<HTMLInputElement>(null);

  /** The names whose tree the Sector filter shows: every one, or none yet. */
  const [every, setEvery] = useState<Line[] | null>(null);
  const sectors = useMemo(() => (every === null ? undefined : gicsNodes(every)), [every]);
  const themes = useMemo(() => (head === null ? undefined : themeNodes(head.filters.themes)), [head]);
  const { filters: kept, change: keep, search: searchFor, linked, setLinked, notes, waiting } = useBoardFilters(BOARD, null, sectors, themes);
  const filters = useMemo(() => noEarnings(kept), [kept]);
  const change = (next: FilterState) => keep({ ...next, earn: kept.earn, earnFilter: kept.earnFilter });
  // v1: one filter pass per pause of 200 ms in typing.
  useEffect(() => {
    const t = setTimeout(() => searchFor(query), 200);
    return () => clearTimeout(t);
  }, [query, searchFor]);

  const usual = head === null ? null : boardOrder(head);
  const sort = head !== null && usual !== null && (asked === null || !canSort(head, asked.key)) ? usual : asked;
  const usualSort = sort === null || usual === null || sameSort(sort, usual);
  const narrowed = barFilters(filters, {}, now).some((f) => f.on) || waiting;
  /** The list needs every row, not the first of the board's own order. */
  const whole = !usualSort || narrowed || showEmpty;

  // How many index parts the view needs: all, or one more until the pages asked for are full.
  const parts = data?.parts.index.count ?? 0;
  const listed = (data?.row_count ?? 0) - (data?.empty_count ?? 0);
  const [want, setWant] = useState(0);
  const { packs, have, done, failed, retry } = useRows(env, part, Math.min(want, parts));
  const lines = useMemo(() => packs.flatMap(linesOf), [packs]);
  const complete = data !== null && have >= parts;
  const inOrder = useMemo(() => lines.filter((l) => !l.empty), [lines]);
  const asking = data === null ? 0 : whole || editing !== null ? parts : inOrder.length < Math.min(pages * PAGE, listed) ? Math.min(have + 1, parts) : have;
  if (asking > want) setWant(asking);
  if (data !== null && complete && every !== lines) setEvery(lines);
  if (!complete && every !== null) setEvery(null);

  // Another run: its parts are counted from the start.
  const [shownEnv, setShownEnv] = useState(env);
  if (env !== shownEnv) {
    setShownEnv(env);
    setWant(0);
  }

  const passing = useMemo(() => (whole && complete ? lines.filter((l) => passAll(l, filters, now)) : null), [whole, complete, lines, filters, now]);
  const visible = useMemo(() => {
    if (head === null || sort === null) return [];
    if (!whole) return inOrder;
    return ordered((passing ?? []).filter((l) => showEmpty || !l.empty), sort, head);
  }, [head, sort, whole, inOrder, passing, showEmpty]);
  const empties = passing === null ? (data?.empty_count ?? 0) : passing.filter((l) => l.empty).length;
  const total = whole ? visible.length : listed;
  const drawn = useMemo(() => visible.slice(0, pages * PAGE), [visible, pages]);
  const rows = useMemo(() => (head === null ? [] : drawn.map((l) => tableRow(l, head))), [drawn, head]);
  const byTicker = useMemo(() => new Map(drawn.map((l) => [l.ticker, l])), [drawn]);
  const counts = useMemo(() => {
    if (editing === null || !complete || head === null) return undefined;
    const rest = without(filters, editing);
    // A choice counts what the list would show, so the hidden rows with no shares are not in it.
    return facetCounts(editing, lines.filter((l) => (showEmpty || !l.empty) && passAll(l, rest, now)), head.filters, now);
  }, [editing, complete, lines, filters, head, now, showEmpty]);

  // A new list starts at its first page.
  const listKey = JSON.stringify([filters, sort, showEmpty]);
  const [pagedKey, setPagedKey] = useState(listKey);
  if (pagedKey !== listKey) {
    setPagedKey(listKey);
    setPages(1);
  }

  useEffect(() => {
    if (head === null) return;
    const q = new URLSearchParams(searchWithSort(window.location.search, usualSort ? null : sort));
    if (showEmpty) q.set('empty', '1');
    else q.delete('empty');
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [head, sort, usualSort, showEmpty]);

  // The tab and its picks are in the address; v1's `#investors` has done its work once it is.
  const said = useSettled(place, 200);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    placeToSearch(said, q);
    const { pathname, search, hash } = window.location;
    const to = `${pathname}${q.size === 0 ? '' : `?${q}`}${TABS.some((t) => `#${t.toLowerCase()}` === hash) ? '' : hash}`;
    if (to !== `${pathname}${search}${hash}`) window.history.replaceState(window.history.state, '', to);
  }, [said]);

  function refresh() {
    setRefreshing(true);
    setNote(null);
    void runRefresh('module_sec_13f').then((refused) => {
      setRefreshing(false);
      setNote(refused);
      if (refused === null) reload();
    });
  }
  useJobEnds(BOARD, reload);

  // Saved views: the shared filters, the search, the sort, the rows with no shares, and the tab with every tab's picks.
  const views = useScreenViews(
    BOARD,
    () => ({ filters: kept, query, sort: usualSort ? null : sort, showEmpty, ...placeToView(place, head?.defaults) }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const q = typeof s.query === 'string' ? s.query : '';
      const by = s.sort as Sort | null | undefined;
      keep({ ...filtersFrom(s.filters), q }, true);
      setQuery(q);
      setAsked(typeof by?.key === 'string' && (by.direction === 'asc' || by.direction === 'desc') ? { key: by.key, direction: by.direction } : null);
      setShowEmpty(s.showEmpty === true);
      const to = placeFrom((key) => s[key as keyof ScreenState]);
      setPlace((was) => (state === null ? { ...withRemembered(to), tab: was.tab } : to)); // RESET puts the picks back, not the reader
    },
  );

  const toggle = useCallback((ticker: string) => setOpen((was) => (was === ticker ? null : ticker)), []);
  const detail = useDetail(env, part, open);
  const breaks = useDetail(env, part, breaksOf);
  const cols = data?.parts.detail.cols ?? [];
  const beside = open !== null && !narrow;
  const columns = useMemo(() => (head === null ? [] : columnsOf(head, beside)), [head, beside]);
  const newest = head === null ? -1 : newestSettled(head.quarters);

  const cell = useCallback(
    (column: ColumnSpec, row: Row) => {
      const line = byTicker.get(row.id);
      if (line === undefined || head === null) return undefined;
      if (column.key === 'ticker')
        return (
          <>
            <button
              type="button"
              className="rc-13f-open"
              aria-expanded={open === line.ticker}
              onClick={(e) => {
                e.stopPropagation();
                toggle(line.ticker);
              }}
            >
              {line.ticker}
            </button>
            {line.mark && (
              <button
                type="button"
                className="rc-13f-mark"
                aria-label={`Filer breaks for ${line.ticker}`}
                title={`Filers started or stopped reporting ${line.ticker}: open for the list`}
                onClick={(e) => {
                  e.stopPropagation();
                  setBreaksOf(line.ticker);
                }}
              >
                ⚠
              </button>
            )}
          </>
        );
      if (column.key === 'sector') return <span className="rc-13f-sector">{line.sectorName}</span>;
      const figure = cellOf(line, column.key);
      const older = column.key.startsWith('sh_') ? null : olderPeriod(line, newest);
      // An ETF's Value and holders carry their change in the same text ("$58.0B (+3.1%)"): it stands on the second line.
      const [, main, change] = /^(.+) (\(.+\))$/.exec(figure.text) ?? [undefined, figure.text, undefined];
      const under =
        column.subSort !== undefined ? cellOf(line, column.subSort.key) : older !== null ? { text: head.quarters[older].label, tone: 'zero' } : change !== undefined ? { text: change, tone: 'zero' } : null;
      return (
        <span className="rc-13f-cell" data-old={older !== null || undefined}>
          <span data-tone={older === null ? figure.tone : 'zero'} data-fixed={isFixed(line, column.key) || undefined}>{older === null ? main : figure.text}</span>
          {under !== null && <small data-tone={under.tone}>{under.text}</small>}
        </span>
      );
    },
    [byTicker, head, newest, open, toggle],
  );
  const text = useCallback(
    (column: ColumnSpec, row: Row) => {
      const line = byTicker.get(row.id);
      return line === undefined || column.key === 'ticker' || column.key === 'sector' ? undefined : cellOf(line, column.key).text;
    },
    [byTicker],
  );

  const health = providerHealth(head?.provider_health);
  const onTickers = tab === 'Tickers';
  const tiles = useMemo(() => ({ count: watch.count, onOpen: (t: string) => setWatchOpen((was) => (was === t ? null : t)) }), [watch.count]);
  /** The other lists are read live; only the rows and the investor types are of the board's own draw. */
  const ofDraw = onTickers || (tab === 'Investors' && place.mode === 'group');
  const stale = head === null || refreshing ? null : staleText(head, live);
  const scope = data === null ? '' : narrowed ? `${total.toLocaleString('en-US')} of ${data.row_count.toLocaleString('en-US')} names` : `${data.row_count.toLocaleString('en-US')} names`;
  const build = env === null ? 'build —' : `build ${env.run_id.slice(0, 8)}`;
  const loadingAll = whole && !complete;
  const left = total - drawn.length;
  const period = head !== null && newest >= 0 ? head.quarters[newest].label : null;
  const Retry = (
    <Notice tone="neg">
      {`The rows could not be loaded (${failed}). Press REFRESH to rebuild the board. `}
      <button type="button" className="rc-button" onClick={() => (again(), retry())}>
        Try again
      </button>
    </Notice>
  );

  const noBoard = (() => {
    if (loaded.status === 'loading') return <SkeletonRows widths={['20%', '12%', '48%', '20%']} rows={12} running="Loading rows…" />;
    if (loaded.status === 'down') return <Notice tone="neg">{`The board did not load (${loaded.detail}). Reload the page.`}</Notice>;
    if (loaded.status === 'no data') return <Notice>No SEC 13F data stored yet. The hourly builder reads the SEC Form 13F data sets; press REFRESH when they are in.</Notice>;
    return loaded.status === 'old run' ? <Notice tone="amber">The stored run is older than this screen. Press REFRESH to build it again.</Notice> : null;
  })();
  const body = (() => {
    if (noBoard !== null || head === null) return noBoard;
    if (loadingAll) return failed !== null ? Retry : <SkeletonRows widths={['20%', '12%', '48%', '20%']} rows={12} running={`Loading all rows (${done} of ${parts})…`} progress={parts === 0 ? null : done / parts} />;
    if (visible.length === 0) return <Notice>No names match the filters.</Notice>;
    return (
      <>
        <DataTable
          columns={columns}
          rows={rows}
          sort={sort}
          onSortChange={setAsked}
          listCount={watch.count}
          onOpenWatchLists={tiles.onOpen}
          onRowClick={toggle}
          caption={`Total ownership (shares) per quarter, Δ% against the quarter before under it.${period === null ? '' : ` Value, % Out, Net flow and Streak are of ${period}, or of the quarter named under them.`} Dotted line: 5% or more of the number rests on lines the build corrected. A row opens its detail.`}
          renderCell={cell}
          drawnText={text}
        />
        {failed !== null && Retry}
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
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="SEC 13F"
            state={refreshing ? 'running' : loaded.status}
            count={total}
            scope={onTickers || scope === '' ? scope : `${scope} on Tickers`}
            off={{ ADD: ADD_LATER, ...views.off, ...(refreshing ? { REFRESH: 'A refresh is running' } : live?.drawing ? { REFRESH: 'The board is being drawn already' } : {}) }}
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
      statusBar={<StatusLine rows={total} running={loaded.status === 'loading' || loadingAll ? 'Loading rows…' : undefined} build={build} asof={env?.data_asof ?? 'unknown'} />}
      detail={
        open === null || head === null ? undefined : (
          <DetailRail title={open} ticker={open} onClose={() => setOpen(null)}>
            {detail.got.status === 'ready' ? (
              <TickerRail
                key={open}
                ticker={open}
                detail={detail.got.detail}
                cols={cols}
                head={head}
                asof={env?.data_asof ?? null}
                lists={watch.count(open)}
                onWatch={() => setWatchOpen(watchOpen === open ? null : open)}
              />
            ) : (
              <div className="rc-13f-rail">
                <NotReady ticker={open} got={detail.got} onRetry={() => (again(), detail.retry())} />
              </div>
            )}
          </DetailRail>
        )
      }
    >
      <div className="rc-13f" data-rc="sec13f">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {ofDraw && health !== null && <Notice tone="amber">{health}</Notice>}
        {!ofDraw ? null : live?.drawing && !refreshing ? <Notice>The board is being drawn (about 5 minutes). This page reads it again when it is done.</Notice> : stale !== null && <Notice tone="amber">{stale}</Notice>}
        <SegmentedControl label="Tab" options={TABS} selected={tab} onSelect={(t) => go({ tab: t as Tab })} />
        {onTickers && head !== null && (
          <>
            {head.notices.map((n) => <Notice key={n}>{n}</Notice>)}
            <p className="rc-13f-quiet" data-rc="13f-sub">
              {[head.sub, ...head.status.map((s) => s.text)].join(' · ')}
            </p>
            <FilterBar
              filters={barFilters(filters, head.filters, now)
                .filter((f) => f.id !== 'earnings' && (f.id !== 'search' || f.on))
                .map((f) => (head.filters.explain?.[f.id] === undefined ? f : { ...f, about: head.filters.explain[f.id] }))}
              scope={scope}
              onRemove={(id) => {
                if (id === 'search') setQuery('');
                change(without(filters, id));
              }}
              linked={linked}
              onLinked={setLinked}
              notes={notes}
              onClear={() => {
                keep(defaults(), true);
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
                    placeholder="Search ticker or name"
                    aria-label="Search ticker or name"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </span>
              }
            >
              {editing === 'gics' && sectors === undefined && <p className="rc-13f-quiet" role="status">{failed === null ? 'Loading the sectors…' : 'The sectors did not load. Try again below.'}</p>}
              {editing !== null && !(editing === 'gics' && sectors === undefined) && (
                <FilterEditor id={editing} state={filters} onChange={change} meta={head.filters} now={now} sectors={sectors ?? {}} themes={themes ?? {}} counts={counts} onDone={() => setEditing(null)} />
              )}
            </FilterBar>
          </>
        )}
        {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
        {onTickers && body}
        {onTickers && head !== null && !loadingAll && (
          <div className="rc-13f-more">
            {left > 0 && (
              <button type="button" className="rc-button" disabled={drawn.length < pages * PAGE} onClick={() => setPages((n) => n + 1)}>
                {drawn.length < pages * PAGE ? 'Loading rows…' : moreText(left)}
              </button>
            )}
            {(showEmpty || empties > 0) && (
              <button type="button" className="rc-button" onClick={() => setShowEmpty(!showEmpty)}>
                {emptiesText(showEmpty, empties)}
              </button>
            )}
          </div>
        )}
        {tab === 'Investors' && <Investors env={env} part={part} again={again} noBoard={noBoard} watch={tiles} place={place} go={go} />}
        {tab === 'ETFs' && <Etfs defaults={head?.defaults} watch={tiles} place={place} go={go} />}
        {tab === 'Congress' && <Congress answer={congress} now={now} watch={tiles} place={place} go={go} />}
        {tab === 'Insiders' && <Insiders answer={place.insiderTrades === 'all' ? allTrades : sidedTrades} now={now} watch={tiles} place={place} go={go} />}
        {breaksOf !== null && (
          <Dialog
            title={`${breaksOf}: where the filer flow breaks`}
            onDismiss={() => setBreaksOf(null)}
            actions={
              <button type="button" className="rc-button" autoFocus onClick={() => setBreaksOf(null)}>
                Close
              </button>
            }
          >
            <p className="rc-dialog-text">{BREAKS_NOTE}</p>
            {breaks.got.status === 'ready' ? <Breaks breaks={breaks.got.detail.row[4]} /> : <NotReady ticker={breaksOf} got={breaks.got} onRetry={() => (again(), breaks.retry())} />}
          </Dialog>
        )}
        {onTickers && head !== null && (
          <details className="rc-13f-help" data-rc="13f-help">
            <summary>What am I looking at?</summary>
            <p>{head.help}</p>
            {head.legend.map((p) => <p key={p}>{p}</p>)}
          </details>
        )}
        {env !== null && head !== null && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {footerLine({ source: head.source, asof: env.data_asof, nowMs, build })}
          </p>
        )}
      </div>
    </Shell>
  );
}
