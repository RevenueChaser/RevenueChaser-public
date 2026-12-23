/** The Value Chain board in v2 (RC-public #1796 step 3, #1769 steps 2-3; plan claude-coordinator
 * `repos/revenuechaser/board_value_chain/plans/archived/2026-12-11_1816_claude-b_v2-value-chain-screen-plan.md`, v7).
 *
 * v1 (`module_value_chain/report.py`) is the input: a picker over the companies with the shared filters, the
 * focal company's graph and its evidence. The envelope gives the companies; each graph is the stored part
 * `graph-<xx>` (FNV-1a shard), so nothing is computed per request. The chart draws v1's capped, ranked subset at
 * fixed positions (`pack.ts`); the evidence list holds every link. v1's five tiles, its status notes, the theme filter
 * and the run's help sentences come from the part `vc-head` (#2094, plan `2026-12-13_0950_claude-b_vc-head-part-plan.md`
 * v2); without it (not built yet, or any failure) the screen draws none of them and keeps its fixed help.
 */
import { V2_BOARDS, nowFromSearch, openBoard, useSearch } from '../components/boards';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  AppBar,
  CommandBox,
  FilterBar,
  Notice,
  Panel,
  ScreenToolbar,
  Shell,
  SkeletonRows,
  StatusLine,
  SymbolTile,
  Tile,
} from '../components';
import { SuggestBox } from '../components/suggest';
import { useTickerNames } from '../components/tickers';
import { providerHealth } from '../board/health';
import { FilterEditor } from '../screener/editors';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, themeNodes, without } from '../screener/filters';
import { useBoardFilters } from '../screener/filterState';
import { runRefresh } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import {
  filingLine, firstFocal, graphIn, headOf, metaOf, partKey, pickerList, rowOf, rowsOf, syncText, unnamedNote,
  type Graph, type VcData, type VcHead,
} from './data';
import {
  EVIDENCE_PAGE,
  chartOf,
  dualRole,
  fundText,
  fundTitle,
  hasShare,
  missingReason,
  moreText,
  rankLinks,
  sentence,
  snippetText,
  shareText,
  sourceLine,
  suspicious,
  focalRelation,
  type Link,
} from './links';
import { pack } from './pack';
import { MARK } from '../valuechain/marks';
import './valuechain.css';

const NetworkGraph = lazy(() => import('../components/graph'));

const BOARD = 'module_value_chain';
const HELP =
  "A link is a customer or supplier that a company's latest annual report (10-K, 20-F or 40-F) names. " +
  "Customers come from the filing's XBRL tags, or from Compustat when the filing tags none; links read from the company " +
  'profile (an LLM reading of the same report) are marked as such. The arrow shows the direction: a supplier sells to ' +
  'the focal company, a customer buys from it. A 2-hop edge is one step further out: a supplier or a customer of a ' +
  "first-hop company. A percentage on an edge is the share of the filer's sales for that customer; those edges are " +
  'listed first, largest share first. A supplier link carries no share. A customer is linked only when its name ' +
  `resolves to a listed company; an unnamed one ("Customer A") gives no link, and the company's row says how many ` +
  "it has. The US government is one customer. When a share is Compustat's and not the filing's, the row says so. " +
  'A link is what the filing states, not a confirmed relationship.';

/** v1's help with the run's two sentences (`vc-head.help`): how profile links are served and what Fetch does. */
function helpText(head: VcHead | null): string {
  if (head === null) return HELP;
  return HELP.replace('are marked as such.', head.help.profile).replace(
    'A link is what the filing states, not a confirmed relationship.',
    `${head.help.fetch}; Refresh redraws the board from the stored links with no network call.`,
  );
}

type Envelope = { run_id: string; data_asof: string | null; data: VcData };
/** `no data` is the door's answer before the job's first run (404): v1's empty board, not a failure. */
type Loaded = { status: 'loading' } | { status: 'no data' } | { status: 'down'; detail: string } | { status: 'ready'; env: Envelope };
type GraphState = { status: 'loading' } | { status: 'failed' } | { status: 'ready'; graph: Graph };

/** Width the evidence panel needs beside the graph, and the gap between the two (plan G2). */
const EVIDENCE_MIN = 360;
const PANEL_GAP = 16;
/** The graph panel around the canvas: its body padding (--sp-3 a side) and its 1 px border. */
const PANEL_CHROME = 2 * 12 + 2;

let measureCtx: CanvasRenderingContext2D | null = null;
function measureLabel(text: string): number {
  if (measureCtx === null) measureCtx = document.createElement('canvas').getContext('2d');
  if (measureCtx === null) return text.length * 8;
  measureCtx.font = '12.5px Inter, system-ui, sans-serif';
  return measureCtx.measureText(`${MARK.supplier} ${text}`).width;
}

function mark(name: string) {
  if (typeof performance !== 'undefined' && typeof performance.mark === 'function') performance.mark(name);
}

export default function ValueChainScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [head, setHead] = useState<VcHead | null>(null);
  const health = providerHealth(head?.provider_health);
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const searchBox = useRef<HTMLInputElement>(null);
  const [focal, setFocal] = useState<string | null>(null);
  // A company asked for by a pick or a saved view, until the rows answer; `away` is one the board could not open.
  const [asked, setAsked] = useState<string | null>(null);
  const [away, setAway] = useState<string | null>(null);
  const [names, askNames, namesFailed] = useTickerNames();
  const [pickText, setPickText] = useState('');
  const [graphs, setGraphs] = useState<Record<string, GraphState>>({});
  const parts = useRef(new Map<string, Promise<unknown>>());
  // The link itself, not its row: a row number from the last company would mark a row of the next one.
  const [selectedLink, setSelectedLink] = useState<Link | null>(null);
  const [nodeInfo, setNodeInfo] = useState<string | null>(null);
  const [allEvidence, setAllEvidence] = useState(false);
  const [fontsReady, setFontsReady] = useState(false);
  const [areaWidth, setAreaWidth] = useState(0);
  const area = useRef<HTMLDivElement>(null);
  const watch = useWatchLists(panelName(BOARD));
  const [watchOpen, setWatchOpen] = useState(false);
  // REFRESH (#2187, as Fundamentals' D7 = B): v1's model-only run, then the envelope, head and parts reload.
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  function refresh() {
    setRefreshing(true);
    setRefreshNote(null);
    void runRefresh('module_value_chain/refresh').then((note) => {
      setRefreshing(false);
      setRefreshNote(note);
      if (note === null) {
        parts.current.clear();
        setGraphs({});
        setReload((n) => n + 1);
      }
    });
  }

  // Saved views (#2187, avo "4B"): filters, search, the focal company and the evidence list's length.
  const views = useScreenViews(
    BOARD,
    () => ({ filters, query, focal, allEvidence }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const q = typeof s.query === 'string' ? s.query : '';
      change({ ...filtersFrom(s.filters), q }, true);
      setQuery(q);
      if (typeof s.focal === 'string') setAsked(s.focal);
      else if (state === null) {
        setFocal(null);
        setAway(null);
      }
      // shortcut: a view that also moves the focal company opens its evidence list short, because the focal change
      // resets "show all" after this; carry it through that effect if avo wants the long list kept.
      setAllEvidence(s.allEvidence === true);
    },
  );

  useEffect(() => {
    let live = true;
    void (document.fonts?.ready ?? Promise.resolve()).then(() => live && setFontsReady(true));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    let live = true;
    fetch(new URL(`/api/v1/boards/${BOARD}`, window.location.href).href)
      .then((r) => (r.ok || r.status === 404 ? (r.ok ? r.json() : null) : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((env: Envelope | null) => {
        if (live) setLoaded(env === null ? { status: 'no data' } : { status: 'ready', env });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    // Beside the envelope, not after it: the head has its own part (#2094). Any failure means no head.
    fetch(new URL(`/api/v1/boards/${BOARD}/part/vc-head`, window.location.href).href)
      .then((r) => (r.ok ? r.json() : null))
      .then((part: unknown) => live && setHead(headOf(part)))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [reload]);

  useEffect(() => {
    const el = area.current;
    if (el === null || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(([entry]) => setAreaWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, [loaded.status]);

  const data = loaded.status === 'ready' ? loaded.env.data : null;
  const rows = useMemo(() => (data ? rowsOf(data) : []), [data]);
  // Indexes from the rows (as before); only the theme catalogue comes from the head.
  const meta = useMemo(() => ({ ...(data ? metaOf(data) : {}), ...(head ? { themes: head.filters.themes } : {}) }), [data, head]);
  const themes = useMemo(() => (head === null ? undefined : themeNodes(head.filters.themes)), [head]);
  const sectors = useMemo(() => (data === null ? undefined : gicsNodes(rows)), [data, rows]);
  const { filters, change, search: searchFor, linked, setLinked, notes } = useBoardFilters(BOARD, null, sectors, themes);
  // v1: typing waits for a 150 ms pause before the list narrows (`renderSoon`).
  useEffect(() => {
    const t = setTimeout(() => searchFor(query), 150);
    return () => clearTimeout(t);
  }, [query, searchFor]);
  const visible = useMemo(() => rows.filter((r) => passAll(r, filters, now)), [rows, filters, now]);
  // Each choice in an open menu with its count, its own filter left out (v1 `base`).
  const counts = useMemo(() => {
    if (editing === null) return undefined;
    const base = without(filters, editing);
    return facetCounts(editing, rows.filter((r) => passAll(r, base, now)), meta, now);
  }, [editing, rows, filters, meta, now]);
  const byTicker = useMemo(() => new Map(rows.map((r) => [r.ticker, r.company])), [rows]);

  const focalText = focal !== null && byTicker.has(focal) ? `${focal} — ${byTicker.get(focal)?.name || focal}` : '';

  // v1 `rebuildOptions`: a focal company filtered out gives way to the first visible one.
  useEffect(() => {
    if (data === null) return;
    if (focal !== null && visible.some((r) => r.ticker === focal)) return;
    const next = focal === null ? firstFocal(data, visible) : visible[0]?.ticker ?? null;
    setFocal(next);
  }, [data, visible, focal]);

  // The full ticker list, once the board is there: the box needs it to know a ticker that is not on this board (#2677).
  useEffect(() => {
    if (data !== null) askNames();
  }, [data, askNames]);

  // A name that is not here is said, and the open company stays (#2627). A board that did not load says only that.
  useEffect(() => {
    if (loaded.status === 'loading' || asked === null) return;
    if (data === null) {
      setAway(loaded.status === 'no data' ? asked.trim().toUpperCase() : null);
      setAsked(null);
      return;
    }
    const row = rowOf(visible, asked);
    if (row !== undefined) setFocal(row.ticker);
    if (row === undefined || row.ticker === focal) setPickText(focalText);
    setAway(row === undefined ? asked.trim().toUpperCase() : null);
    setAsked(null);
  }, [loaded.status, data, visible, asked, focal, focalText]);

  // The words are for one pick: once its row can be seen they are over, also when a filter hides it again.
  useEffect(() => {
    if (away !== null && rowOf(visible, away) !== undefined) setAway(null);
  }, [away, visible]);

  useEffect(() => {
    if (focal === null) return;
    setPickText(focalText);
    setSelectedLink(null);
    setNodeInfo(null);
    setAllEvidence(false);
  }, [focal, focalText]);

  const loadGraph = useCallback(
    (ticker: string) => {
      if (data === null) return;
      const key = partKey(data, ticker);
      setGraphs((g) => ({ ...g, [ticker]: { status: 'loading' } }));
      let p = parts.current.get(key);
      if (p === undefined) {
        // A shard no ticker falls into is not written (404): every company in it has no links (plan G4).
        p = fetch(new URL(`/api/v1/boards/${BOARD}/part/${key}`, window.location.href).href).then((r) =>
          r.status === 404 ? null : r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)),
        );
        parts.current.set(key, p);
      }
      p.then((part) => {
        mark('vc-part-parsed');
        setGraphs((g) => ({ ...g, [ticker]: { status: 'ready', graph: graphIn(part, ticker) } }));
      }).catch(() => {
        // Each ticker keeps its own state, so a late answer for an earlier pick fills only that pick (v1's
        // `FOCAL === ticker`); a failed shard is asked again on the next pick or on Try again.
        parts.current.delete(key);
        setGraphs((g) => ({ ...g, [ticker]: { status: 'failed' } }));
      });
    },
    [data],
  );

  useEffect(() => {
    if (focal !== null && graphs[focal] === undefined) loadGraph(focal);
  }, [focal, graphs, loadGraph]);

  const gs = focal === null ? undefined : graphs[focal];
  const graph = gs?.status === 'ready' ? gs.graph : null;
  const ranked = useMemo(() => (graph ? rankLinks(graph.links) : []), [graph]);
  const chart = useMemo(() => chartOf(ranked), [ranked]);
  const drawn = useMemo(() => new Set(chart.links), [chart]);
  const dual = useMemo(() => (focal ? dualRole(focal, ranked) : new Set<string>()), [focal, ranked]);
  const packed = useMemo(
    () => (graph && focal && fontsReady && chart.links.length ? pack(chart.links, focal, graph.positions, measureLabel) : null),
    [graph, focal, fontsReady, chart],
  );
  const side = packed !== null && areaWidth > 0 && packed.width + PANEL_CHROME + PANEL_GAP + EVIDENCE_MIN <= areaWidth;

  const onDrawn = useCallback(() => {
    mark('vc-drawn');
    try {
      performance.measure('vc-draw', 'vc-part-parsed', 'vc-drawn');
    } catch {
      /* a mark missing on a cached part: the open-time mark still stands */
    }
  }, []);

  const at = selectedLink === null ? -1 : ranked.indexOf(selectedLink);
  const selected = at < 0 ? null : at;
  const firstPage = useMemo(() => ranked.slice(0, EVIDENCE_PAGE), [ranked]);
  const shownEvidence = allEvidence ? ranked : firstPage;
  const evidenceRefs = useRef(new Map<number, HTMLElement>());
  const onEdge = useCallback(
    (id: string) => {
      const link = chart.links[Number(id.slice(1))];
      const i = ranked.indexOf(link);
      if (i < 0) return;
      // A second click on the picked ribbon clears it (avo 12 Dec 2026, "Tekrar tıklayınca secim gider").
      if (link === selectedLink) {
        setSelectedLink(null);
        return;
      }
      if (!firstPage.includes(link)) setAllEvidence(true);
      setSelectedLink(link);
      requestAnimationFrame(() => evidenceRefs.current.get(i)?.scrollIntoView({ block: 'nearest' }));
    },
    [chart, firstPage, ranked, selectedLink],
  );
  // v1's hover on a private company: the funds' own mark, under its name.
  const marks = useMemo(() => new Map(ranked.flatMap((l) => (l.private_mark ? [[l.dst, fundText(l.private_mark)] as const] : []))), [ranked]);
  const onNode = useCallback((id: string) => setNodeInfo([id, marks.get(id)].filter(Boolean).join(' · ')), [marks]);
  const selectedEdge = selected === null ? null : (() => {
    const i = chart.links.indexOf(ranked[selected]);
    return i < 0 ? null : `e${i}`;
  })();

  const env = loaded.status === 'ready' ? loaded.env : null;
  const footer = {
    source: 'SEC filings, Compustat · Value Chain job',
    asof: env?.data_asof ?? null,
    nowMs,
    build: env ? `build ${env.run_id.slice(0, 8)}` : 'build —',
  };
  const focalCompany = focal ? byTicker.get(focal) : undefined;
  const filing = filingLine(focalCompany);
  const typed = pickText === focalText ? '' : pickText.trim();
  const { suggestions, foot, unpicked } = useMemo(
    () => pickerList(visible, rows, names, typed, focal, namesFailed),
    [visible, rows, names, typed, focal, namesFailed],
  );
  const missing = selected === null ? null : missingReason(ranked[selected], ranked, drawn);

  const graphBody = (() => {
    if (loaded.status === 'down')
      return <Notice tone="neg" detail={`${loaded.detail}. Reload the page to try again; the stored links are kept.`}>Could not load the Value Chain board.</Notice>;
    if (loaded.status === 'loading') return <SkeletonRows widths={['30%', '40%', '30%']} rows={8} running="Loading the Value Chain board…" />;
    if (focal === null)
      return (
        <Notice>
          {rows.length
            ? 'No companies match the current filters.'
            : 'No companies with supplier / customer links yet. Fetch reads them from the stored SEC filings.'}
        </Notice>
      );
    if (gs === undefined || gs.status === 'loading') return <Notice>{`Loading ${focal}…`}</Notice>;
    if (gs.status === 'failed')
      return (
        <Notice tone="neg">
          {`Could not load ${focal}'s links.`}{' '}
          <button type="button" className="rc-button" onClick={() => loadGraph(focal)}>
            Try again
          </button>
        </Notice>
      );
    if (!ranked.length) return <Notice>No supplier / customer edges found for this company.</Notice>;
    return null;
  })();

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} onPickTicker={setAsked} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="Value Chain"
            state={refreshing ? 'running' : loaded.status}
            count={visible.length}
            scope={`${visible.length.toLocaleString('en-US')} names`}
            off={{ ADD: ADD_LATER, ...views.off, ...(refreshing ? { REFRESH: 'A refresh is running' } : {}) }}
            layouts={views.layouts}
            onRefused={setRefreshNote}
            onAction={(action) => {
              if (action === 'REFRESH') refresh();
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={
        <StatusLine
          rows={visible.length}
          running={loaded.status === 'loading' ? 'Loading the Value Chain board…' : undefined}
          build={footer.build}
          asof={env?.data_asof ?? 'unknown'}
        />
      }
    >
      <div className="rc-vc" data-rc="valuechain" ref={area}>
        <p className="rc-vc-sub" data-rc="vc-sub">
          <span>Supplier / customer edges stated in the latest 10-K / 20-F</span>
          {(data !== null || loaded.status === 'no data') && <span>{`Last sync: ${syncText(data?.as_of ?? null)}`}</span>}
        </p>
        {refreshNote !== null && <Notice tone="neg">{refreshNote}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {health !== null && <Notice tone="amber">{health}</Notice>}
        {head !== null && (
          <>
            <div className="rc-tile-strip" data-rc="vc-tiles">
              {/* v1's words win over `Tile.comparison`'s "data, never a description" here: parity with v1 (#2094). */}
              {head.tiles.map((t) => (
                <Tile key={t.label} label={t.label} value={t.value} comparison={t.detail} tone={t.warn ? 'warn' : undefined} />
              ))}
            </div>
            {head.notes.map((n) => (
              <Notice key={n} tone="amber">{`⚠ ${n}`}</Notice>
            ))}
          </>
        )}
        <div className="rc-vc-legend" data-rc="vc-legend">
          <span><span className="rc-vc-mark" data-kind="supplier">{MARK.supplier}</span> <b>Supplier</b> — sells to the focal company</span>
          <span><span className="rc-vc-mark" data-kind="focal">{MARK.focal}</span> <b>Focal</b> — the company you picked</span>
          <span><span className="rc-vc-mark" data-kind="customer">{MARK.customer}</span> <b>Customer</b> — buys from the focal company</span>
          <span><span className="rc-vc-dual" aria-hidden="true" /> <b>Both</b> — named as supplier and customer</span>
        </div>
        <FilterBar
          filters={barFilters(filters, meta, now).filter((f) => (f.id !== 'theme' || head !== null) && (f.id !== 'search' || f.on))}
          scope={`${visible.length.toLocaleString('en-US')} names`}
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
        <div className="rc-vc-pick" data-rc="vc-pick">
          <span className="rc-vc-pick-label">Ticker</span>
          <SuggestBox
            value={pickText}
            onChange={setPickText}
            suggestions={suggestions}
            onPick={(s) => setAsked(s.id)}
            onFirstUse={askNames}
            unpicked={unpicked}
            foot={foot}
            label="Focal company: ticker or name"
            placeholder="Search ticker or name"
          />
          {focal !== null && (
            <span className="rc-vc-focal" data-rc="vc-focal">
              <SymbolTile ticker={focal} lists={watch.count(focal)} onOpen={() => setWatchOpen((open) => !open)} />
              <span>{filing.text}</span>
              {filing.warn !== null && <span className="rc-vc-chip" data-tone="amber">{filing.warn}</span>}
            </span>
          )}
          {watchOpen && focal !== null && (
            <WatchSheet key={focal} ticker={focal} watch={watch} onClose={() => setWatchOpen(false)} />
          )}
        </div>
        {away !== null && (
          <Notice tone="amber" detail={focal === null ? undefined : `${focal} stays open.`}>
            {rowOf(rows, away) !== undefined
              ? `${away} is hidden by your filters.`
              : `${away} is not on this board${rowOf(names, away) === undefined ? '.' : ': it has no supplier or customer link.'}`}
          </Notice>
        )}
        <div className="rc-vc-panels" data-side={side ? 'true' : 'false'} data-rc="vc-panels">
          <Panel
            title="Supply chain"
            scope={focal ?? undefined}
            description="The focal company's suppliers and customers as its own and other companies' annual reports name them."
            honestScope="The strongest 40 links at most, as v1 draws them; every link is in the evidence list."
            subsetNote={chart.note || undefined}
            footer={footer}
          >
            {graphBody}
            {graphBody === null && packed !== null && (
              <Suspense fallback={<SkeletonRows widths={['30%', '40%', '30%']} rows={6} running={`Drawing ${focal}…`} />}>
                <div className="rc-vc-graph-scroll">
                  <NetworkGraph packed={packed} dual={dual} marks={marks} selectedEdge={selectedEdge} onEdge={onEdge} onNode={onNode} onDrawn={onDrawn} />
                </div>
              </Suspense>
            )}
            {nodeInfo !== null && <p className="rc-vc-nodeinfo" data-rc="vc-nodeinfo" role="status">{nodeInfo}</p>}
            {missing !== null && (
              <p className="rc-vc-nodeinfo" role="status">
                {missing === 'pair' ? 'Not drawn: a pair both companies state is drawn once.' : 'Not drawn: past the 40 strongest links.'}
              </p>
            )}
          </Panel>
          <Panel
            title="Evidence"
            count={ranked.length || undefined}
            description="Each link with the sentence, the filing's own words and where it came from."
            honestScope="A link is what the filing states, not a confirmed relationship."
            footer={footer}
          >
            {graphBody !== null ? null : (
              <ol className="rc-vc-evidence" data-rc="vc-evidence">
                {shownEvidence.map((l) => [l, ranked.indexOf(l)] as const).map(([l, i]) => (
                  <li
                    key={i}
                    ref={(el) => {
                      if (el) evidenceRefs.current.set(i, el);
                      else evidenceRefs.current.delete(i);
                    }}
                    className="rc-vc-edge"
                    data-on={selected === i ? 'true' : 'false'}
                    onClick={() => setSelectedLink(selected === i ? null : l)}
                    onKeyDown={(e) => {
                      if (e.key !== 'Enter' && e.key !== ' ') return;
                      e.preventDefault();
                      setSelectedLink(selected === i ? null : l);
                    }}
                    tabIndex={0}
                    aria-current={selected === i ? 'true' : undefined}
                  >
                    <div className="rc-vc-edge-head">
                      <span className="rc-vc-rel" data-kind={focalRelation(l) === 'supplier' ? 'supplier' : 'customer'}>
                        {focalRelation(l)}
                      </span>
                      <span className="rc-vc-sentence">{sentence(l)}</span>
                      {hasShare(l) && <span className="rc-vc-chip" data-tone="share">{shareText(l)}</span>}
                      {l.private_mark && (
                        <span className="rc-vc-chip" data-tone="fund" title={fundTitle(l.private_mark)}>
                          {fundText(l.private_mark)}
                        </span>
                      )}
                      {l.hop === 2 && <span className="rc-vc-chip">2-hop</span>}
                      {suspicious(l) && <span className="rc-vc-chip" data-tone="amber">{`⚠ ${suspicious(l)}`}</span>}
                    </div>
                    <div className="rc-vc-snip">{snippetText(l)}</div>
                    <div className="rc-vc-meta">{sourceLine(l, byTicker.get(l.src) ?? undefined)}</div>
                  </li>
                ))}
              </ol>
            )}
            {graphBody === null && !allEvidence && ranked.length > firstPage.length && (
              <button type="button" className="rc-button" data-rc="vc-more" onClick={() => setAllEvidence(true)}>
                {moreText(firstPage, ranked)}
              </button>
            )}
            {graphBody === null && unnamedNote(focalCompany) && <p className="rc-vc-note">{unnamedNote(focalCompany)}</p>}
          </Panel>
        </div>
        <details className="rc-vc-help" data-rc="vc-help">
          <summary>What am I looking at?</summary>
          <p>{helpText(head)}</p>
        </details>
      </div>
    </Shell>
  );
}
