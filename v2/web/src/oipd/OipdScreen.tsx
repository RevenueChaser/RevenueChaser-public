/** The Implied Probability board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0230_claude-a_
 * v2-implied-probability-news-plan.md`). v1 (`module_oipd/report.py`) is the input: one name's stored option chain, what
 * it implies about the price at each expiry, and where the open interest's exposure stands. As in v1 the chain is fitted
 * when a name is opened: no job draws the board, and REFRESH fits it again. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import {
  AppBar, Banner, ChartBlock, CommandBox, FilterBar, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine, SymbolTile, Tile,
} from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useFocal } from '../components/focal';
import { PairList } from '../components/panel';
import { SuggestBox } from '../components/suggest';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine, MISSING, plainDays } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsNodes, passAll, themeNodes, without } from '../screener/filters';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import {
  cumulativeChart, densityChart, expects, fanChart, figures, fitLine, greeks, listed, num, odds, placeFrom, plain, quantiles, skewRows, smileChart, tabOf, THIN, tiles, titleOf, unreliable,
  type Answer, type Expiry, type Measure, type Name, type Place,
} from './data';
import { useOdds } from './odds';
import { OddsView } from './Odds';
import './oipd.css';

const BOARD = 'module_oipd';
/** The name v1 opens on (`module_oipd/config.py` `DEFAULT_TICKER`). */
const FIRST = 'SPY';
const VIEWS = { prob: 'Probability', map: 'Expiry map', odds: 'Fed & CPI' } as const;
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };

/** What the dashboard takes for a ticker (`app/dashboard.py` `_TICKER_RE`). */
const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,9}$/i;
/** `again` fits the chain anew, where the dashboard would give the answer it kept. */
function read(ticker: string | null, again: boolean): Promise<Answer> {
  const asked = new URLSearchParams({ ...(ticker === null ? {} : { ticker }), ...(again ? { refresh: '1' } : {}) }).toString();
  return readLive<Answer>(`oipd/v2${asked && `?${asked}`}`);
}

export default function OipdScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const [first] = useState(() => new URLSearchParams(address).get('ticker'));
  const [want, setWant] = useState<string | null>(first !== null && TICKER.test(first) ? first : null);
  const [turn, setTurn] = useState(0);
  const fitted = useRef(0);
  // The job wrote the store: read the new answer, without the new fit a REFRESH asks for.
  useJobEnds(BOARD, () => {
    fitted.current = turn + 1;
    setTurn(turn + 1);
  });
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [d, setD] = useState<Answer | null>(null);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  const [day, setDay] = useState<string | null>(() => new URLSearchParams(address).get('expiry'));
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const searchBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    const again = turn !== fitted.current;
    fitted.current = turn;
    read(want, again)
      .then((body) => {
        if (!live) return;
        setD(body);
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [want, turn]);

  // The filters and the search narrow the names to pick from, never what is fitted; the open name stays, as in v1.
  const names = useMemo(() => listed(d?.universe ?? []), [d]);
  const meta = useMemo(() => d?.filters ?? { earnings_mode: 'filter' }, [d]);
  const sectors = useMemo(() => (d === null ? undefined : gicsNodes(names)), [d, names]);
  const themes = useMemo(() => (d === null ? undefined : themeNodes(meta.themes)), [d, meta]);
  const { filters, change, search: searchFor, linked, setLinked, notes } = useBoardFilters(BOARD, null, sectors, themes);
  useEffect(() => {
    const t = setTimeout(() => searchFor(query), 150);
    return () => clearTimeout(t);
  }, [query, searchFor]);
  const passing = useMemo(() => names.filter((n) => passAll(n, filters, now)), [names, filters, now]);
  const open = want ?? d?.ticker;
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
    (rows: readonly Name[]) => rows.find((n) => n.ticker === open)?.ticker ?? rows.find((n) => n.ticker === FIRST)?.ticker ?? null,
    [open],
  );
  const picker = useFocal({ status: d === null ? (loaded.status === 'down' ? 'down' : 'loading') : 'ready', rows: names, visible, asked: first, first: opening });
  const { focal, away } = picker;
  useEffect(() => {
    if (focal === null || focal === open) return;
    setWant(focal);
    setDay(null);
    setWatchOpen(null);
  }, [focal, open]);

  const thin = useMemo(() => new Set(names.filter((n) => n.dim === true).map((n) => n.ticker)), [names]);
  const box = { ...picker.box, suggestions: picker.box.suggestions.map((s) => (thin.has(s.id) ? { ...s, why: THIN } : s)) };

  // Only the open name's own numbers are drawn; a failed read keeps the last ones of the same name.
  const own = d !== null && d.ticker === open ? d : null;
  const shown = useMemo(() => own && plain(own), [own]);
  const expiry = shown?.expiries.find((e) => e.date === day) ?? shown?.expiries[0];
  const says = shown === null || expiry === undefined ? null : expects(shown, expiry);
  const map = shown?.map ?? null;
  const measure = map?.measures.find((m) => m.key === place.measure) ?? map?.measures[0];
  // The odds are about no ticker, so they show whatever became of the chain; a chain with no fit has its map alone.
  const tab = shown === null || place.tab === 'odds' ? place.tab : map === null ? 'prob' : shown.error !== null ? 'map' : place.tab;
  const [oddsTurn, setOddsTurn] = useState(0);
  const odds = useOdds(tab === 'odds', oddsTurn);
  const onOdds = tab === 'odds';
  const status = onOdds ? (odds.loading ? 'loading' : odds.failed !== null ? 'down' : 'ready') : loaded.status;

  const near = shown?.expiries[0]?.date;
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const put = (key: string, value: string | null | undefined) => (value == null ? q.delete(key) : q.set(key, value));
    put('tab', place.tab === 'prob' ? null : place.tab);
    put('measure', place.measure);
    if (shown !== null) {
      put('ticker', shown.ticker === FIRST ? null : shown.ticker);
      put('expiry', expiry === undefined || expiry.date === near ? null : expiry.date);
    }
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [shown, place, expiry, near]);

  // Saved views: the name, the filters and the view; never the expiry, which is a day and not a way to look.
  const views = useScreenViews(
    BOARD,
    () => ({ filters, query, focal, tab: place.tab, ...(place.measure === null ? {} : { measure: place.measure }) }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const q = typeof s.query === 'string' ? s.query : '';
      change({ ...filtersFrom(s.filters), q }, true);
      setQuery(q);
      setPlace(placeFrom((key) => s[key]));
      picker.ask(typeof s.focal === 'string' ? s.focal : FIRST);
    },
  );

  const scope = `${passing.length.toLocaleString('en-US')} names`;
  const running = loaded.status === 'loading' ? `Fitting the stored chain${open === undefined ? '' : ` of ${open}`}…` : undefined;

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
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
            name="Implied Probability"
            state={status}
            count={passing.length}
            scope={scope}
            off={{ ADD: ADD_LATER, ...views.off, ...(status === 'loading' ? { REFRESH: onOdds ? 'The odds are being read' : 'The chain is being fitted' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') (onOdds ? setOddsTurn : setTurn)((n) => n + 1);
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={passing.length} running={onOdds ? undefined : running} build="live read" asof={(onOdds ? odds.odds?.asof : shown?.asof) ?? 'unknown'} />}
    >
      <div className="rc-op" data-rc="oipd">
        <SegmentedControl
          label="View"
          options={Object.values(VIEWS)}
          selected={VIEWS[tab]}
          off={{
            ...(shown !== null && map === null ? { [VIEWS.map]: 'No expiry map for this name' } : {}),
            ...(map !== null && shown?.error != null ? { [VIEWS.prob]: 'The chain of this name could not be fitted' } : {}),
          }}
          onSelect={(v) => setPlace((was) => ({ ...was, tab: v === VIEWS.odds ? 'odds' : v === VIEWS.map ? 'map' : 'prob' }))}
        />
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {onOdds ? (
          <OddsView {...odds} />
        ) : (
          <>
            {loaded.status === 'down' && (
              <Notice tone="neg">
                {shown === null ? `The board did not load (${loaded.detail}). Press Refresh to try again.` : `The numbers below were read before; the chain could not be read now (${loaded.detail}).`}
              </Notice>
            )}
            {shown !== null && (
              <p className="rc-op-sub" data-rc="oipd-sub">
                <span>{shown.sub}</span>
                <span>{`Last sync: ${shown.sync}`}</span>
              </p>
            )}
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
                <div className="rc-op-pick" data-rc="oipd-pick">
                  <span>Ticker</span>
                  {focal !== null && <SymbolTile ticker={focal} lists={watch.count(focal)} onOpen={() => setWatchOpen(watchOpen === focal ? null : focal)} />}
                  <SuggestBox {...box} label="Name to fit: ticker or name" placeholder="Search ticker or name" />
                  {shown !== null && (
                    <span className="rc-op-price">
                      <b>{shown.share_price}</b> Share price
                    </span>
                  )}
                </div>
              </>
            )}
            {away !== null && (
              <Notice tone="amber" detail={focal === null ? undefined : `${focal} stays open.`}>
                {away.hidden
                  ? `${away.ticker} is hidden by your filters.`
                  : `${away.ticker} is not on the option list nor in the newest served chain. Add it on the Watch lists board; its chain comes with the next session's build.`}
              </Notice>
            )}
            {watchOpen !== null && <WatchSheet key={watchOpen} ticker={watchOpen} watch={watch} onClose={() => setWatchOpen(null)} />}
            {shown === null && loaded.status === 'loading' && <SkeletonRows widths={['24%', '26%', '24%', '26%']} rows={10} running={running} />}
            {shown !== null && shown.error !== null && <Notice tone="neg">{shown.error}</Notice>}
            {shown !== null && shown.error !== null && map === null && <p className="rc-op-quiet">Nothing to show yet.</p>}
            {shown !== null && shown.error === null && expiry !== undefined && (
              <>
                {says !== null && <p className="rc-op-says" data-rc="oipd-says">{says}</p>}
                <div className="rc-tile-strip" data-rc="oipd-boxes">
                  {tiles(shown, expiry).map((b) => <Tile key={b.label} label={b.label} value={b.value} comparison={b.line} />)}
                </div>
                {shown.options.words !== null && <Notice tone="neg">{shown.options.words}</Notice>}
                {shown.warnings.length > 0 && (
                  <Banner>
                    {shown.warnings.map((w) => <span key={w} className="rc-op-warning">{w}</span>)}
                  </Banner>
                )}
              </>
            )}
            {map !== null && measure !== undefined && tab === 'map' && (
              <section className="rc-op-panel" data-rc="oipd-map">
                <header>
                  <h2>Expiry map</h2>
                  <SegmentedControl label="Measure" options={map.measures.map((m) => m.label)} selected={measure.label} onSelect={(v) => setPlace((was) => ({ ...was, measure: map.measures.find((m) => m.label === v)?.key ?? null }))} />
                </header>
                <p className="rc-op-quiet">{map.note}</p>
                <ExpiryMap m={measure} />
              </section>
            )}
            {shown !== null && shown.error === null && tab === 'prob' && expiry !== undefined && (
              <>
                <div className="rc-op-wide">
                  <section className="rc-op-panel">
                    <h2>Probability fan</h2>
                    {shown.fan === null ? <p className="rc-op-quiet">Every fitted expiry is flagged, so no fan is drawn.</p> : <Fan d={shown} />}
                    <p className="rc-op-quiet" data-rc="oipd-fit">{fitLine(shown)}</p>
                  </section>
                  <SkewTable d={shown} at={expiry.date} />
                </div>
                <div className="rc-op-days" role="group" aria-label="Expiry">
                  <span>Expiry</span>
                  {shown.expiries.map((e) => (
                    <button key={e.date} type="button" className="rc-button" aria-pressed={e === expiry} data-muted={e.density_flag || undefined} onClick={() => setDay(e.date)}>
                      {tabOf(e)}
                    </button>
                  ))}
                </div>
                <OneExpiry e={expiry} d={shown} />
              </>
            )}
            {shown !== null && (
              <>
                <details className="rc-op-help" data-rc="oipd-help">
                  <summary>What am I looking at?</summary>
                  <p>{shown.help}</p>
                </details>
                <p className="rc-panel-footer" data-rc="panel-footer">
                  {footerLine({ source: shown.source, asof: shown.asof, nowMs, build: 'live read' })}
                </p>
              </>
            )}
          </>
        )}
      </div>
    </Shell>
  );
}

function Fan({ d }: { d: Answer }) {
  const body = useMemo(() => (d.fan === null ? null : fanChart(d.fan, d.spot)), [d]);
  return body === null ? null : <ChartBlock body={body} dataAsof={d.asof} height={320} label="Market-implied price fan" />;
}

/** What a put costs above a call as far from the price, by expiry; the picked one is marked. */
function SkewTable({ d, at }: { d: Answer; at: string }) {
  const rows = skewRows(d);
  if (rows.length === 0) return null;
  return (
    <section className="rc-op-panel" data-rc="oipd-skew">
      <h2>Put minus call volatility</h2>
      <table className="rc-op-skew" aria-label="Put minus call volatility by expiry">
        <thead><tr><th scope="col">Expiry</th><th scope="col">Put</th><th scope="col">Call</th><th scope="col">Gap, pts</th></tr></thead>
        <tbody>
          {rows.map((r) => <tr key={r.date} aria-current={r.date === at || undefined}><th scope="row">{r.day}</th><td>{r.put}</td><td>{r.call}</td><td>{r.gap}</td></tr>)}
        </tbody>
      </table>
      <p className="rc-op-quiet">{`The put and the call nearest 25 delta, close of ${d.asof === null ? MISSING : plainDays(d.asof)}. Above zero the put is the dearer one.`}</p>
    </section>
  );
}

/** One expiry: its eight figures, its three charts, the odds of a typed price, the quantiles and the Greeks. */
function OneExpiry({ e, d }: { e: Expiry; d: Answer }) {
  const [typed, setTyped] = useState('');
  useEffect(() => setTyped(d.spot === null ? '' : num(d.spot)), [d.ticker, d.spot]);
  const charts = useMemo(() => ({ density: densityChart(e), cumulative: cumulativeChart(e), smile: smileChart(e) }), [e]);
  const flat = greeks(e);
  const flagged = unreliable(e);
  return (
    <section className="rc-op-panel" data-rc="oipd-expiry">
      <h2>{titleOf(e)}</h2>
      <dl className="rc-op-figures" data-muted={e.density_flag || undefined}>
        {figures(e, d.spot).map((f) => (
          <div key={f.label}>
            <dt>{f.label}</dt>
            <dd data-tone={f.tone}>{f.value}</dd>
            <dd className="rc-op-quiet">{f.line}</dd>
          </div>
        ))}
      </dl>
      {e.past_quotes && <p className="rc-op-quiet" data-rc="oipd-past-quotes">{e.past_quotes}</p>}
      <div className="rc-op-halves">
        <div>
          <h3>Risk-neutral distribution</h3>
          <ChartBlock body={charts.density} dataAsof={d.asof} height={180} label="Density by price at expiry" />
          <ChartBlock body={charts.cumulative} dataAsof={d.asof} height={150} label="Cumulative probability by price at expiry" />
        </div>
        <div>
          <h3>SVI volatility smile</h3>
          <ChartBlock body={charts.smile} dataAsof={d.asof} height={382} label="Implied volatility by log strike over forward" />
        </div>
      </div>
      <div className="rc-op-odds">
        <label htmlFor="rc-op-x">Chance of ending below</label>
        <input id="rc-op-x" className="rc-input" type="number" step="any" placeholder="price" value={typed} onChange={(ev) => setTyped(ev.target.value)} />
        <output htmlFor="rc-op-x">{odds(e, typed)}</output>
      </div>
      <div className="rc-op-halves">
        <div>
          <h3>Quantiles</h3>
          <PairList rows={quantiles(e)} muted={e.density_flag} />
          {flagged !== null && <p className="rc-op-quiet">{flagged}</p>}
        </div>
        <div>
          <h3>ATM Greeks (Black-76)</h3>
          {flat === null ? <p className="rc-op-quiet">No ATM Greeks.</p> : <PairList rows={flat} />}
        </div>
      </div>
      <p className="rc-op-quiet" data-rc="oipd-disclaimer">{d.disclaimer}</p>
    </section>
  );
}

function ExpiryMap({ m }: { m: Measure }) {
  const spot = (
    <tr key="spot" className="rc-op-spot">
      <td colSpan={m.expiries.length + 1}>{m.spot}</td>
    </tr>
  );
  const rows = m.rows.map((r) => (
    <tr key={r.strike}>
      <th scope="row">{r.strike}</th>
      {r.cells.map(([text, step, lead], i) => (
        <td key={m.expiries[i].day} data-step={step === 0 ? undefined : step} data-lead={lead || undefined}>
          {lead && <span aria-label="largest of its expiry">★ </span>}
          {text}
        </td>
      ))}
    </tr>
  ));
  return (
    <>
      <div className="rc-tile-strip">
        {m.tiles.map((t) => <Tile key={t.label} label={t.label} value={t.value} comparison={t.lines} />)}
      </div>
      <table className="rc-op-map rc-steps">
        <caption>{m.caption}</caption>
        <thead>
          <tr>
            <th scope="col">Strike $</th>
            {m.expiries.map((e) => (
              <th key={e.day} scope="col">
                {e.day} <small>{e.dte}d</small>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{[...rows.slice(0, m.spot_at), spot, ...rows.slice(m.spot_at)]}</tbody>
        <tfoot>
          <tr>
            <th scope="row">All strikes</th>
            {m.totals.map((v, i) => <td key={m.expiries[i].day}>{v}</td>)}
          </tr>
        </tfoot>
      </table>
      <p className="rc-op-quiet">{m.shown}</p>
      <p className="rc-op-quiet" data-tone={m.low ? 'amber' : undefined}>{m.gaps}</p>
    </>
  );
}
