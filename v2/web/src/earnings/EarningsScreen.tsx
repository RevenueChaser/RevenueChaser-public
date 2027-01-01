/** The Earnings Radar board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0750_claude-a_v2-
 * earnings-radar-plan.md`). v1 (`module_earnings_radar/report.py`) is the input: the companies that report on a day, each
 * with a trade card. The Fetch scores them and writes v1's page; this screen reads that page as data, and REFRESH reads it
 * again and scores nothing. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { readLive } from '../board/live';
import { AppBar, CommandBox, DataTable, DetailRail, FilterBar, Notice, PanelFooter, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { AddMenu, hiddenFrom, useHidden } from '../components/add';
import { askedFrom, nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { FilterEditor } from '../screener/editors';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, themeNodes, without } from '../screener/filters';
import { useBoardFilters } from '../screener/filterState';
import { runJob } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import { CellView } from './Cells';
import {
  CHIPS, columnsOf, filtering, foldedOf, groupsOf, HOME, idsOf, itemsOf, keeps, ordered, placeFrom, pressed, reportOf, SETS, step, TABS,
  type Answer, type Block, type Name, type Page, type Part, type Place,
} from './data';
import { FetchDays } from './FetchDays';
import { NameRail } from './Rail';
import { dayOf, leadOf, plainPage, underLead } from './words';
import './earnings.css';

const BOARD = 'module_earnings_radar';
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };
const said = (e: unknown) => (e instanceof Error ? e.message : String(e));
const isPage = (a: Answer | null): a is Page => a !== null && (a.state === 'page' || a.state === 'empty');

export default function EarningsScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const [turn, setTurn] = useState(0);
  useJobEnds(BOARD, () => setTurn((n) => n + 1));
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  const go = useCallback((to: Partial<Place>) => setPlace((was) => ({ ...was, ...to })), []);
  const [sort, setSort] = useState<Sort | null>(() => sortFromSearch(address));
  const [hidden, setHidden] = useHidden(BOARD);
  const [from] = useState(() => askedFrom(address));
  const [open, setOpen] = useState(from);
  const [away, setAway] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [sheet, setSheet] = useState<string | null>(null);
  const [note, setNote] = useState<{ ok: boolean; said: string } | null>(null);
  /** The sections pressed open or shut on this page. */
  const [pressedOn, setPressedOn] = useState<Record<string, boolean>>({});
  const [picking, setPicking] = useState(false);
  const [fetching, setFetching] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    readLive<Answer>(turn === 0 ? 'earnings/v2' : 'earnings/v2?refresh=1')
      .then((body) => {
        if (!live) return;
        setAnswer(body);
        setPressedOn({});
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: said(e) }));
    return () => {
      live = false;
    };
  }, [turn]);

  const d = useMemo(() => (isPage(answer) ? plainPage(answer) : null), [answer]);
  const items = useMemo(() => (d === null ? [] : itemsOf(d)), [d]);
  const sectors = useMemo(() => (d === null ? undefined : gicsNodes(items.map((i) => i.fact))), [d, items]);
  const themes = useMemo(() => (d === null ? undefined : themeNodes(d.kit?.meta.themes)), [d]);
  const { filters, change, search, linked, setLinked, notes } = useBoardFilters(BOARD, CHIPS, sectors, themes);
  const shown = useMemo(() => ordered(items.filter((i) => keeps(i, filters, now)), sort), [items, filters, now, sort]);
  const byTicker = useMemo(() => new Map(items.map((i) => [i.name.ticker, i.name])), [items]);
  const name = open === null ? undefined : shown.find((i) => i.name.ticker === open)?.name;
  const columns = useMemo(() => (d === null ? [] : columnsOf(d, place, hidden, name !== undefined)), [d, place, hidden, name]);
  const groups = useMemo(() => (d === null ? [] : groupsOf(d, shown, filtering(filters))), [d, shown, filters]);
  const folded = useMemo(() => (d === null ? new Set<string>() : foldedOf(d, shown, pressedOn, filters.q)), [d, shown, pressedOn, filters.q]);
  const onScreen = useMemo(() => shown.filter((i) => !folded.has(i.row.group as string)), [shown, folded]);
  const meta = d?.kit?.meta ?? {};
  const counts = useMemo(() => {
    if (editing === null) return undefined;
    const base = without(filters, editing);
    return facetCounts(editing, items.filter((i) => keeps(i, base, now)).map((i) => i.fact), meta, now);
  }, [editing, filters, items, meta, now]);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    (Object.keys(HOME) as Array<keyof Place>).forEach((key) => (place[key] === HOME[key] ? q.delete(key) : q.set(key, place[key])));
    const to = searchWithSort(`?${q}`, sort);
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [place, sort]);

  // The earnings week is the other boards' filter: this one does not show it, so it never changes it either.
  const put = useCallback((next: typeof filters) => change({ ...next, earn: filters.earn, earnFilter: filters.earnFilter }, true), [change, filters.earn, filters.earnFilter]);
  // A name the filters took out is closed, as in v1; clearing them does not open it again.
  useEffect(() => {
    if (open === null || name !== undefined || items.length === 0) return;
    setOpen(null);
    // Said only of the company the address asked for: its reader pressed nothing here.
    if (open === from) setAway(open);
  }, [open, name, items, from]);

  const views = useScreenViews(
    BOARD,
    () => ({ ...place, sort, filters, hidden }),
    (state: ScreenState | null) => {
      const by = state?.sort as Sort | null | undefined;
      setPlace(placeFrom((key) => state?.[key]));
      setSort(typeof by?.key === 'string' && (by.direction === 'asc' || by.direction === 'desc') ? by : null);
      setHidden(hiddenFrom(state?.hidden));
      put(filtersFrom(state?.filters, CHIPS));
    },
  );

  // v1's keys: j and k walk the rows on screen, Enter opens the first, Escape closes, 1 to 4 pick the view, / goes to the search.
  // Set in the same step as the rows are drawn: a passive effect would leave a moment where a key meets the old, empty list.
  useLayoutEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const at = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || at?.closest?.('input, textarea, select, [role="dialog"], [role="menu"], .rc-toolbar details[open]')) return;
      const tab = TABS[Number(e.key) - 1];
      if (e.key === 'j') setOpen(step(onScreen, open, 1));
      else if (e.key === 'k') setOpen(step(onScreen, open, -1));
      else if (e.key === 'Escape') setOpen(null);
      else if (e.key === 'Enter' && open === null && !at?.closest?.('button, a, summary')) setOpen(step(onScreen, null, 1));
      else if (tab !== undefined) go({ tab });
      else if (e.key === '/') {
        e.preventDefault();
        document.getElementById('rc-er-search')?.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onScreen, open, go]);

  const run = async (route: string, body: Record<string, string>, word: string, what: string) => {
    setPicking(false);
    setNote(null);
    setFetching(`${what}: queued…`);
    const ended = await runJob(route, new URLSearchParams(body).toString(), word, (status) => setFetching(`${what}: ${status}…`));
    if (ended.said !== null) setNote({ ok: ended.ok, said: ended.said });
    if (ended.ok) setTurn((n) => n + 1);
    setFetching(null);
  };
  const fetchDays = (days: string[]) => run('earnings', { dates: days.join(',') }, 'Fetch', `Fetch of ${days.length === 1 ? days[0] : `${days.length} days`}`);
  const putBack = (page: string) => run('earnings/put-back', { page }, 'Put back', 'The page before this one');
  const fetchButton = (
    <button type="button" className="rc-button" aria-haspopup="dialog" disabled={fetching !== null} onClick={() => setPicking(true)}>
      {fetching === null ? 'Fetch…' : 'Fetching…'}
    </button>
  );

  const scope = `${shown.length} of ${items.length} names`;
  const cell = (column: ColumnSpec, row: Row) => {
    const n = byTicker.get(row.id) as Name;
    if (column.key !== 'ticker') return <CellView cell={n.cells[column.key]} />;
    // A Fetch of several days mixes them under one tier, and v1 has the day in Full only: it stands under the name, because
    // no view has room for one more column at 1187 px (#2383).
    const { day, tip } = reportOf(n);
    const dated = !columns.some((c) => c.key === 'datetime');
    return (
      <span className="rc-er-company" data-open={row.id === open ? true : undefined} title={dated ? tip : undefined}>
        <CellView cell={n.cells.ticker} />
        <span className="rc-er-name" title={n.name}>{n.name}</span>
        {dated && <small>{day}</small>}
      </span>
    );
  };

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
            name="Earnings Radar"
            state={loaded.status}
            count={shown.length}
            scope={d === null || d.asof === null ? '' : `data of ${dayOf(d.asof)}`}
            off={{ ...(items.length === 0 ? { ADD: 'No table is on screen to add a column to' } : {}), ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The board is being read' } : {}) }}
            layouts={views.layouts}
            add={
              <AddMenu
                label="Columns"
                items={d === null ? [] : idsOf(d, place).slice(1).map((id) => ({ id, label: d.columns?.find((c) => c.id === id)?.label ?? id }))}
                hidden={hidden}
                onToggle={(id, show) => setHidden(show ? hidden.filter((key) => key !== id) : [...hidden, id])}
              />
            }
            onRefused={(reason) => setNote({ ok: false, said: reason })}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') setTurn((n) => n + 1);
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={shown.length} running={fetching !== null ? fetching : loaded.status === 'loading' ? 'Reading the board…' : undefined} build="last run" asof={answer?.asof ?? 'unknown'} />}
      detail={
        d === null || name === undefined ? undefined : (
          <DetailRail title={name.ticker} ticker={name.ticker} onClose={() => setOpen(null)}>
            <NameRail key={name.ticker} d={d} name={name} window={place.window} onWindow={(w) => go({ window: w })} lists={watch.count} onLists={setSheet} />
          </DetailRail>
        )
      }
    >
      <div className="rc-er" data-rc="earnings" data-open={name !== undefined || undefined}>
        {note !== null && <Notice tone={note.ok ? 'amber' : 'neg'}>{note.said}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {away !== null && name === undefined && !shown.some((i) => i.name.ticker === away) && (
          <Notice>{byTicker.has(away) ? `${away} is hidden by your filters.` : `${away} is not on this board.`}</Notice>
        )}
        {loaded.status === 'down' && (
          <Notice tone="neg">{answer === null ? `The board did not load (${loaded.detail}). Press REFRESH to try again.` : `The board below was read before; it could not be read now (${loaded.detail}).`}</Notice>
        )}
        {answer === null && loaded.status === 'loading' && <SkeletonRows widths={['24%', '10%', '26%', '40%']} rows={12} running="Reading the board…" />}
        {d?.notices?.map((n, i) => <Notice key={i} tone="amber">{n}</Notice>)}
        {answer !== null && answer.message !== '' && (
          <Notice>
            <strong>{answer.message}</strong> {answer.hint}
          </Notice>
        )}
        {answer !== null && items.length === 0 && <div className="rc-fetch">{fetchButton}</div>}
        {picking && <FetchDays now={now} onFetch={(days) => void fetchDays(days)} onPutBack={(page) => void putBack(page)} onClose={() => setPicking(false)} />}
        {items.length === 0 && d?.gates !== undefined && d.gates.length > 0 && <Gates lines={d.gates} />}
        {items.length > 0 && d !== null && (
          <>
            <header className="rc-er-lead" data-rc="earnings-lead">
              <h2>{leadOf(items.map((i) => i.name))}</h2>
              <p>{underLead(d)}</p>
              {d.gates !== undefined && d.gates.length > 0 && (
                <details>
                  <summary>Limits and names</summary>
                  <Gates lines={d.gates} />
                </details>
              )}
            </header>
            <FilterBar
              filters={barFilters(filters, meta, now, CHIPS).filter((f) => f.id !== 'earnings' && (f.on || (f.id !== 'search' && f.id !== 'rules')))}
              scope={scope}
              onRemove={(id) => change(without(filters, id))}
              linked={linked}
              onLinked={setLinked}
              notes={notes}
              onClear={() => {
                put(defaults(CHIPS));
                setEditing(null);
              }}
              onOpen={(id) => setEditing(editing === id || id === 'search' || id === 'rules' ? null : id)}
              openId={editing}
              onClose={() => setEditing(null)}
              lead={
                <span className="rc-er-pick">
                  <SegmentedControl label="View" options={(d.views ?? []).map((v) => v.name)} selected={d.views?.find((v) => v.key === place.tab)?.name ?? ''} onSelect={(v) => go({ tab: d.views?.find((x) => x.name === v)?.key as Place['tab'] })} />
                  {place.tab === 'full' && (
                    <SegmentedControl label="Columns" options={SETS.map((s) => s.name)} selected={SETS.find((s) => s.key === place.page)?.name ?? ''} onSelect={(v) => go({ page: SETS.find((s) => s.name === v)?.key })} />
                  )}
                  {CHIPS.chips.map(({ key, label }) => (
                    <button key={key} type="button" className="rc-chip" data-on={filters.rules[key]} aria-pressed={filters.rules[key]} onClick={() => change({ ...filters, rules: { ...filters.rules, [key]: !filters.rules[key] } })}>
                      {label}
                    </button>
                  ))}
                </span>
              }
              trail={
                <span className="rc-filter-search">
                  {fetchButton}
                  <input id="rc-er-search" className="rc-input" type="search" placeholder="Search ticker / name" aria-label="Search ticker / name" value={filters.q} onChange={(e) => search(e.target.value)} />
                </span>
              }
            >
              {editing !== null && (
                <FilterEditor id={editing} state={filters} onChange={change} meta={meta} now={now} sectors={sectors ?? {}} themes={themes ?? {}} rules={null} counts={counts} onDone={() => setEditing(null)} />
              )}
            </FilterBar>
            <DataTable
              columns={columns}
              rows={shown.map((i) => i.row)}
              groups={groups}
              folded={folded}
              onFold={(group) => setPressedOn((was) => ({ ...was, [group]: !folded.has(group) }))}
              sort={sort}
              onSortChange={(next) => setSort(pressed(sort, next))}
              onRowClick={(id) => setOpen(open === id ? null : id)}
              openRow={open ?? undefined}
              listCount={watch.count}
              onOpenWatchLists={setSheet}
              caption="Companies that report, by tier"
              // The words where no cell is drawn: a card's head on a narrow pane.
              formatCell={(column, value) => (column.key === 'ticker' ? `${String(value)} ${byTicker.get(String(value))?.name ?? ''}`.trim() : '')}
              renderCell={cell}
              fill
            />
            <p className="rc-er-quiet">Keys: j / k next and previous name · Enter the first · Esc closes · 1 to 4 the view · / the search</p>
          </>
        )}
        <div className="rc-er-folds">
          {d?.folds?.map((f) => <Fold key={f.title} title={f.title} blocks={f.blocks} />)}
          {d?.help !== undefined && (
            <details data-rc="earnings-help">
              <summary>What am I looking at?</summary>
              <p>{d.help}</p>
              {d.columns?.filter((c) => c.tip !== '').map((c) => <p key={c.id}>{`${c.label}: ${c.tip}`}</p>)}
            </details>
          )}
        </div>
        {answer !== null && <PanelFooter source={answer.last_sync === '' ? 'Earnings Radar' : answer.last_sync.replace(/(\d{4}-\d\d-\d\d)T(\d\d:\d\d):[\d.]+\+00:00/, '$1 $2 UTC')} asof={answer.asof} nowMs={nowMs} build="last run" />}
        {sheet !== null && <WatchSheet key={sheet} ticker={sheet} watch={watch} onClose={() => setSheet(null)} />}
      </div>
    </Shell>
  );
}

/** v1's "Filter Gates" box: how many names went in, how many were scored, and which were not and why. */
function Gates({ lines }: { lines: Part[][] }) {
  return (
    <section className="rc-er-gates" data-rc="earnings-gates" aria-label="Filter Gates">
      {lines.map((line, i) => (
        <p key={i}>
          {line.map((part, j) => (part.strong ? <b key={j}>{part.t}</b> : <span key={j} data-tone={part.tone}>{part.t}</span>))}
        </p>
      ))}
    </section>
  );
}

function Fold({ title, blocks }: { title: string; blocks: Block[] }) {
  return (
    <details data-rc="earnings-fold">
      <summary>{title}</summary>
      {blocks.map((b, i) =>
        b.kind === 'head' ? (
          <h3 key={i}>{b.text}</h3>
        ) : b.kind === 'note' ? (
          b.lines.map((line) => <p key={line}>{line}</p>)
        ) : (
          <table key={i} className="rc-er-table">
            <thead>
              <tr>{b.head.map((h) => <th key={h} scope="col">{h}</th>)}</tr>
            </thead>
            <tbody>
              {b.rows.map((row) => (
                <tr key={row[0]}>{row.map((text, j) => (j === 0 ? <th key={j} scope="row">{text}</th> : <td key={j}>{text}</td>))}</tr>
              ))}
            </tbody>
          </table>
        ),
      )}
    </details>
  );
}
