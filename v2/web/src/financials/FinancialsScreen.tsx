/** The Financials board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0545_claude-a_v2-financials-
 * plan.md`). v1 (`module_financials/reporting/`) is the input: one company's stored scores and its five models. The models
 * are computed when a name is opened: no job draws the board, and REFRESH computes them again. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, Banner, CommandBox, FilterBar, Notice, ScreenToolbar, Shell, SkeletonRows, StatusLine, SymbolTile, Tile } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useFocal } from '../components/focal';
import { SuggestBox } from '../components/suggest';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, themeNodes, without, type FilterRow } from '../screener/filters';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { Model, QuickRemarks } from './Parts';
import { StatementCharts } from './StatementCharts';
import { filterRows, plain, type Answer, type Names } from './data';
import './financials.css';

const BOARD = 'module_financials';
/** The company v1 opens on while no report was made (`module_financials/v2_split.py` `DEFAULT_TICKER`). */
const FIRST = 'AAPL';
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };

/** What the dashboard takes for a ticker (`app/dashboard.py` `_TICKER_RE`). */
const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,9}$/;
/** A name outside the board's cut has no field a filter reads. */
const BARE: Omit<FilterRow, 'ticker' | 'name'> = { index: [], market_cap: null, theme_ids: [], earnings_date: null, rules: {} };
const why = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function FinancialsScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const [first] = useState(() => {
    const asked = new URLSearchParams(address).get('ticker')?.toUpperCase() ?? '';
    return TICKER.test(asked) ? asked : FIRST;
  });
  const [open, setOpen] = useState(first);
  const [turn, setTurn] = useState(0);
  const computed = useRef(0);
  // The job wrote the store: read the new answer, without the new models a REFRESH asks for.
  useJobEnds(BOARD, () => {
    computed.current = turn + 1;
    setTurn(turn + 1);
  });
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [d, setD] = useState<Answer | null>(null);
  const [list, setList] = useState<Names | null>(null);
  const [listDown, setListDown] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const searchBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    // `refresh` computes the models anew, where the dashboard would give the answer it kept.
    const again = turn !== computed.current;
    computed.current = turn;
    readLive<Answer>(`financials/v2?ticker=${encodeURIComponent(open)}${again ? '&refresh=1' : ''}`)
      .then((body) => {
        if (!live) return;
        setD(body);
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: why(e) }));
    return () => {
      live = false;
    };
  }, [open, turn]);

  useEffect(() => {
    let live = true;
    readLive<Names>('financials/v2/names')
      .then((body) => live && (setList(body), setListDown(null)))
      .catch((e: unknown) => live && setListDown(why(e)));
    return () => {
      live = false;
    };
  }, [turn]);

  // Only the open company's own numbers are drawn; a failed read keeps the last ones of the same company.
  const own = d !== null && d.ticker === open ? d : null;
  const shown = useMemo(() => own && plain(own), [own]);

  // The filters and the search narrow the names to pick from, never the statements. The open company is always among
  // them, as in v1, also when the board's own cut leaves it out.
  const company = shown?.company ?? open;
  const names = useMemo<readonly FilterRow[]>(() => {
    const rows = list === null ? [] : filterRows(list);
    return list === null || rows.some((n) => n.ticker === open) ? rows : [{ ticker: open, name: company, ...BARE }, ...rows];
  }, [list, open, company]);
  const meta = useMemo(() => list?.meta ?? { earnings_mode: 'filter' }, [list]);
  const sectors = useMemo(() => (list === null ? undefined : gicsNodes(names)), [list, names]);
  const themes = useMemo(() => (list === null ? undefined : themeNodes(meta.themes)), [list, meta]);
  const { filters, change, search: searchFor, linked, setLinked, notes } = useBoardFilters(BOARD, null, sectors, themes);
  useEffect(() => {
    const t = setTimeout(() => searchFor(query), 150);
    return () => clearTimeout(t);
  }, [query, searchFor]);
  const passing = useMemo(() => names.filter((n) => passAll(n, filters, now)), [names, filters, now]);
  const visible = useMemo(() => {
    const kept = names.find((n) => n.ticker === open);
    return kept === undefined || passing.includes(kept) ? passing : [kept, ...passing];
  }, [names, passing, open]);
  const counts = useMemo(() => {
    if (editing === null) return undefined;
    const rest = without(filters, editing);
    return facetCounts(editing, names.filter((n) => passAll(n, rest, now)), meta, now);
  }, [editing, names, filters, meta, now]);

  const opening = useCallback(
    (rows: readonly FilterRow[]) => rows.find((n) => n.ticker === open)?.ticker ?? null,
    [open],
  );
  const picker = useFocal({ status: list === null ? (listDown === null ? 'loading' : 'down') : 'ready', rows: names, visible, asked: first, first: opening });
  const { focal, away } = picker;
  useEffect(() => {
    if (focal === null || focal === open) return;
    setOpen(focal);
    setWatchOpen(null);
  }, [focal, open]);

  useEffect(() => {
    if (shown === null) return;
    const q = new URLSearchParams(window.location.search);
    if (shown.ticker === FIRST) q.delete('ticker');
    else q.set('ticker', shown.ticker);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [shown]);

  // Saved views: the company and the filters.
  const views = useScreenViews(
    BOARD,
    () => ({ filters, query, focal }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const q = typeof s.query === 'string' ? s.query : '';
      change({ ...filtersFrom(s.filters), q }, true);
      setQuery(q);
      picker.ask(typeof s.focal === 'string' ? s.focal : FIRST);
    },
  );

  const scope = `${passing.length.toLocaleString('en-US')} of ${names.length.toLocaleString('en-US')} names match`;
  const running = loaded.status === 'loading' ? `Computing the models of ${open}…` : undefined;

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
            name="Financials"
            state={loaded.status}
            count={passing.length}
            scope={scope}
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The models are being computed' } : {}) }}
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
      statusBar={<StatusLine rows={passing.length} running={running} build="live read" asof={shown?.as_of ?? 'unknown'} />}
    >
      <div className="rc-fin" data-rc="financials">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && (
          <Notice tone="neg">
            {shown === null ? `The board did not load (${loaded.detail}). Press Refresh to try again.` : `The numbers below were read before; the models could not be computed now (${loaded.detail}).`}
          </Notice>
        )}
        {shown !== null && (
          <p className="rc-fin-sub" data-rc="financials-sub">
            <span>
              <b>{shown.company}</b> {shown.ticker} · {shown.sub}
            </span>
            {shown.filed !== null && <span>{`Statements filed ${shown.filed}`}</span>}
          </p>
        )}
        {listDown !== null && <Notice tone="neg">{`The list of names could not be read (${listDown}). Press Refresh to try again.`}</Notice>}
        {names.length > 0 && (
          <>
            <FilterBar
              filters={barFilters(filters, meta, now).filter((f) => f.id !== 'search' || f.on)}
              scope={scope}
              onRemove={(id) => {
                if (id === 'search') setQuery('');
                change(without(filters, id));
              }}
              linked={linked}
              onLinked={setLinked}
              notes={notes}
              onClear={() => {
                change(defaults(), true);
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
                <FilterEditor id={editing} state={filters} onChange={change} meta={meta} now={now} sectors={sectors ?? {}} themes={themes ?? {}} counts={counts} onDone={() => setEditing(null)} />
              )}
            </FilterBar>
            <div className="rc-fin-pick" data-rc="financials-pick">
              <span>Ticker</span>
              {focal !== null && <SymbolTile ticker={focal} lists={watch.count(focal)} onOpen={() => setWatchOpen(watchOpen === focal ? null : focal)} />}
              <SuggestBox {...picker.box} label="Company: ticker or name" placeholder="Search ticker or name" />
            </div>
          </>
        )}
        {away !== null && (
          <Notice tone="amber" detail={focal === null ? undefined : `${focal} stays open.`}>
            {away.hidden
              ? `${away.ticker} is hidden by your filters.`
              : `${away.ticker} is not among this board's names.`}
          </Notice>
        )}
        {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
        {shown === null && loaded.status === 'loading' && <SkeletonRows widths={['24%', '26%', '24%', '26%']} rows={10} running={running} />}
        {shown !== null && (
          <>
            <div className="rc-tile-strip" data-rc="financials-facts">
              {shown.facts.map((f) => <Tile key={f.label} label={f.label} value={f.value} comparison={f.note === '' ? undefined : f.note} />)}
            </div>
            <p className="rc-fin-quiet" data-rc="financials-source">{`Source: ${shown.source}`}</p>
            <QuickRemarks r={shown.remarks} />
            {shown.warnings.length > 0 && (
              <Banner>
                {shown.warnings.map((w) => <span key={w} className="rc-fin-warning">{w}</span>)}
              </Banner>
            )}
            {shown.history !== undefined && <StatementCharts key={shown.ticker} d={shown.history} ticker={shown.ticker} />}
            {shown.sections.map((s) => <Model key={s.key} s={s} watch={{ count: watch.count, open: setWatchOpen }} />)}
            <details className="rc-fin-help" data-rc="financials-help">
              <summary>What am I looking at?</summary>
              <p>{shown.help}</p>
            </details>
            <p className="rc-fin-quiet" data-rc="financials-disclaimer">{shown.disclaimer}</p>
            <p className="rc-panel-footer" data-rc="panel-footer">
              {footerLine({ source: shown.source, asof: shown.as_of, nowMs, build: 'live read' })}
            </p>
          </>
        )}
      </div>
    </Shell>
  );
}
