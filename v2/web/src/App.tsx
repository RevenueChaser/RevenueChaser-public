/** The v2 frame, drawn row by row as design contract §6 sets it out, with the generic renderers in the work area.
 *
 * What the frame does **not** have, on purpose: a ticker tape (contract §6 — our data is hourly and a moving
 * tape would lie) and a phone layout (contract §5.1 — the phone is the Android app; a page opened on one only
 * has to stay readable).
 *
 * Real boards have their own views: Settings, the Dashboard, the live screen, and the generic screener
 * (`?view=board&board=<key>`, Fundamentals first). With no view the page opens the screener, so the root
 * shows only what v2 has designed (avo 11 Dec 2026). The sample layout of `screen/fixture.ts`, every panel
 * carrying the contract's `sample` banner, stays at `?view=frame` for the frame's own checks.
 */
import { lazy, Suspense, useMemo, useState } from 'react';

import type { FooterSpec, SortDirection } from './board/envelope';
import { sortFromSearch, searchWithSort } from './state/url';
import {
  AppBar,
  AskBubble,
  CommandBox,
  DetailRail,
  DocumentTabs,
  FilterBar,
  FormatPreview,
  RowCard,
  ScreenToolbar,
  SettingsRail,
  Shell,
  StatusLine,
  ThemeSwitch,
  WatchListMenu,
  WidgetCatalogue,
} from './components';
import { PanelFromSpec } from './screen/BoardScreen';
import { screenFor } from './valuechain/data';
import DashboardScreen from './dashboard/DashboardScreen';
import { boardFrom, nowFromSearch, useSearch } from './components/boards';
import { SettingsScreen } from './settings/SettingsScreen';
import {
  SAMPLE_BOARDS,
  SAMPLE_BUILD,
  SAMPLE_LAYOUT,
  SAMPLE_WATCH_LISTS,
  SAMPLE_WIDGETS,
  SETTINGS_GROUPS,
} from './screen/fixture';

// #1788: the Dashboard is the opening screen, so it is in the first bundle; a lazy chunk put one more round trip
// before its first panel (measured: first /part/ request at ~375 ms). Settings is eager too: lazy, React's Suspense
// throttle held its first paint at ~366 ms (#1788). The other screens arrive with their own view.
const StateGallery = lazy(() => import('./screen/StateGallery').then((m) => ({ default: m.StateGallery })));
// The live screen and its poller arrive only with that view (#1765).
const LiveScreen = lazy(() => import('./live/LiveScreen'));
// The generic screener arrives with its view (R8).
const ScreenerScreen = lazy(() => import('./screener/ScreenerScreen'));
// The Value Chain board draws a graph, not a table (#1796); its screen arrives only with it.
const ValueChainScreen = lazy(() => import('./valuechain/ValueChainScreen'));
// The Co-movement board lists groups, not tickers; its screen arrives with its view.
const ComovementScreen = lazy(() => import('./comovement/ComovementScreen'));
// The Relatedness board shows one company and its 25 closest; its screen arrives with its view.
const RelatednessScreen = lazy(() => import('./relatedness/RelatednessScreen'));
// The SEC 13F board reads its rows in parts; its screen arrives with its view.
const Sec13fScreen = lazy(() => import('./sec13f/Sec13fScreen'));
// The News board is a live read with a poll of its own; its screen arrives with its view.
const NewsScreen = lazy(() => import('./news/NewsScreen'));
// The Implied Probability board is fitted when it is opened; its screen arrives with its view.
const OipdScreen = lazy(() => import('./oipd/OipdScreen'));
const FinancialsScreen = lazy(() => import('./financials/FinancialsScreen'));
// The SPX Gamma board draws one stored day with maps of its own; its screen arrives with its view.
const SpxGammaScreen = lazy(() => import('./spxgamma/SpxGammaScreen'));
// The Earnings Radar board reads the page of the last run; its screen arrives with its view.
const EarningsScreen = lazy(() => import('./earnings/EarningsScreen'));
// The Sector Rotation board draws a map and a treemap of its own; its screen arrives with its view.
const RotationScreen = lazy(() => import('./rotation/RotationScreen'));
// The Credit Report and LEAPS boards are live reads; each screen arrives with its view.
const CreditScreen = lazy(() => import('./credit/CreditScreen'));
const LeapsScreen = lazy(() => import('./leaps/LeapsScreen'));
// The Portfolio board is a live read for its owner's login (#1818); its screen arrives with its view.
const PortfolioScreen = lazy(() => import('./portfolio/PortfolioScreen'));
// The VIX board (v2, part 2 of 2) arrives with its own view.
const VixScreen = lazy(() => import('./vix/VixScreen'));
// The Backtest board (#2325): v2 only; its screen arrives with its view.
const BacktestScreen = lazy(() => import('./backtest/BacktestScreen'));
// The two lists of companies (#3544, #3545): v2 only, one screen; it arrives with its view.
const ListScreen = lazy(() => import('./lists/ListScreen'));
// The Watch lists board (avo 12 Dec 2026) arrives with its view.
const WatchlistsScreen = lazy(() => import('./watchlists/WatchlistsScreen'));
// The Alerts screen (#1238 step 17) arrives with its view.
const AlertsScreen = lazy(() => import('./alerts/AlertsScreen'));

// One company, as every board last stored it (#1238 step 10); its screen arrives with its view.
const TickerScreen = lazy(() => import('./ticker/TickerScreen'));

const FILTERS = [
  { id: 'cap', label: 'Market cap', value: 'any', on: false },
  { id: 'index', label: 'Index', value: 'S&P 500', on: true },
  { id: 'sector', label: 'Sector', value: 'any', on: false },
];

/** The frame sample keeps no views and reads no board (#2187: a greyed press says why). */
const SAMPLE_ONLY = 'The frame sample keeps no saved views and reads no board';

export function App() {
  const search = useSearch();
  const view = new URLSearchParams(search).get('view');
  const nowMs = useMemo(() => nowFromSearch(search), [search]);

  const [board, setBoard] = useState<string>('welcome');
  const [sort, setSort] = useState(() => sortFromSearch(search));
  const [docTabs, setDocTabs] = useState<Array<{ id: string; title: string }>>([]);
  const [activeTab, setActiveTab] = useState('');
  const [watchFor, setWatchFor] = useState<string | null>(null);
  const [lists, setLists] = useState(SAMPLE_WATCH_LISTS);
  const [detail, setDetail] = useState<string | null>(null);
  const [filters, setFilters] = useState(FILTERS);
  const [catalogue, setCatalogue] = useState(false);
  const [setting, setSetting] = useState('theme');

  if (view === 'states') {
    return (
      <Suspense fallback={null}>
        <StateGallery nowMs={nowMs} />
      </Suspense>
    );
  }
  if (view === 'settings') return <SettingsScreen />;
  if (view === 'live') {
    return (
      <Suspense fallback={null}>
        <LiveScreen />
      </Suspense>
    );
  }
  if (view === 'dashboard') return <DashboardScreen />;
  if (view === 'watchlists') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Watch lists board…</p>}>
        <WatchlistsScreen />
      </Suspense>
    );
  }
  if (view === 'alerts') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the alerts…</p>}>
        <AlertsScreen />
      </Suspense>
    );
  }
  if (view === 'ticker') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the ticker page…</p>}>
        <TickerScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'valuechain') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Value Chain board…</p>}>
        <ValueChainScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'relatedness') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Relatedness board…</p>}>
        <RelatednessScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'sec13f') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the SEC 13F board…</p>}>
        <Sec13fScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'news') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the News board…</p>}>
        <NewsScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'oipd') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Implied Probability board…</p>}>
        <OipdScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'financials') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Financials board…</p>}>
        <FinancialsScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'spxgamma') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the SPX Gamma board…</p>}>
        <SpxGammaScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'earnings') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Earnings Radar board…</p>}>
        <EarningsScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'rotation') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Sector Rotation board…</p>}>
        <RotationScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'credit') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Credit Report board…</p>}>
        <CreditScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'portfolio') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Portfolio board…</p>}>
        <PortfolioScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'leaps') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the LEAPS board…</p>}>
        <LeapsScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'comovement') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Co-movement board…</p>}>
        <ComovementScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'backtest') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the Backtest board…</p>}>
        <BacktestScreen />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'list') {
    const list = new URLSearchParams(search).get('board') === 'module_volatility' ? 'module_volatility' : 'module_on_boards';
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the list…</p>}>
        <ListScreen key={list} board={list} />
      </Suspense>
    );
  }
  if (view === 'board' && screenFor(search) === 'vix') {
    return (
      <Suspense fallback={<p className="rc-loading" role="status">Loading the VIX board…</p>}>
        <VixScreen />
      </Suspense>
    );
  }
  if (view === null || view === 'board') {
    return (
      <Suspense fallback={null}>
        <ScreenerScreen key={boardFrom(search)} />
      </Suspense>
    );
  }

  const footer: FooterSpec = {
    source: SAMPLE_LAYOUT.source,
    asof: null,
    nowMs,
    build: SAMPLE_BUILD,
  };

  function applySort(next: { key: string; direction: SortDirection }) {
    setSort(next);
    if (typeof window !== 'undefined' && typeof window.history?.replaceState === 'function') {
      window.history.replaceState(null, '', `${window.location.pathname}${searchWithSort(window.location.search, next)}`);
    }
  }

  function openTicker(ticker: string) {
    const tab = { id: ticker, title: ticker };
    setDocTabs((open) => (open.some((item) => item.id === ticker) ? open : [...open, tab]));
    setActiveTab(ticker);
  }

  const rows = SAMPLE_LAYOUT.panels.reduce(
    (total, panel) => total + (panel.body.kind === 'table' ? panel.body.rows.length : 0),
    0,
  );
  const detailRow =
    detail === null || SAMPLE_LAYOUT.panels[0].body.kind !== 'table'
      ? null
      : SAMPLE_LAYOUT.panels[0].body.rows.find((row) => row.id === detail) ?? null;

  return (
    <Shell
      boards={SAMPLE_BOARDS}
      active={board}
      onSelectBoard={setBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={SAMPLE_BOARDS} onPickBoard={setBoard} onPickTicker={openTicker} />}
          freshness={{ tone: 'amber', label: 'sample' }}
          nowMs={nowMs}
          account="avo"
        />
      }
      documentTabs={
        <DocumentTabs
          tabs={docTabs}
          active={activeTab}
          onSelect={setActiveTab}
          onClose={(id) => setDocTabs((open) => open.filter((tab) => tab.id !== id))}
        />
      }
      toolbar={
        <ScreenToolbar
          name={SAMPLE_LAYOUT.title}
          state="sample"
          count={rows}
          scope={SAMPLE_LAYOUT.scope}
          off={{ LAYOUTS: SAMPLE_ONLY, SAVE: SAMPLE_ONLY, RESET: SAMPLE_ONLY, REFRESH: SAMPLE_ONLY }}
          onAction={(action) => {
            if (action === 'ADD') setCatalogue(true);
          }}
        />
      }
      statusBar={<StatusLine rows={rows} build={SAMPLE_BUILD} asof="sample" />}
      rail={
        <>
          {SAMPLE_LAYOUT.rail?.items.map((item) => (
            <div className="rc-rail-item" key={item.label}>
              <span className="rc-rail-label">{item.label}</span>
              <span className="rc-rail-value" data-tone={item.tone ?? 'neutral'}>
                {item.value}
              </span>
            </div>
          ))}
          <div className="rc-rail-item">
            <span className="rc-rail-label">Theme</span>
            <ThemeSwitch />
          </div>
          <div className="rc-rail-item">
            <span className="rc-rail-label">Formats</span>
            <FormatPreview rules={{ currency: 'USD', alsoInView: ['CAD'], precision: 2, rate: { value: 1.0842, asof: '23:36' } }} />
          </div>
        </>
      }
      detail={
        detailRow === null ? undefined : (
          <DetailRail title={String(detailRow.cells.name ?? detailRow.id)} onClose={() => setDetail(null)}>
            {SAMPLE_LAYOUT.panels[0].body.kind === 'table' && (
              <RowCard columns={SAMPLE_LAYOUT.panels[0].body.columns} row={detailRow} onOpenWatchLists={setWatchFor} />
            )}
          </DetailRail>
        )
      }
      askBubble={<AskBubble onOpen={() => undefined} />}
    >
      <div className="rc-filters">
        <FilterBar
          filters={filters}
          onClear={() => setFilters((current) => current.map((filter) => ({ ...filter, on: false })))}
          onRemove={(id) => setFilters((current) => current.map((filter) => (filter.id === id ? { ...filter, on: false } : filter)))}
          onOpen={(id) => setFilters((current) => current.map((filter) => (filter.id === id ? { ...filter, on: !filter.on } : filter)))}
        />
      </div>
      {SAMPLE_LAYOUT.panels.map((panel) => (
        <PanelFromSpec
          key={panel.id}
          spec={panel}
          footer={footer}
          dataAsof={null}
          sort={panel.body.kind === 'table' ? sort : null}
          onSortChange={applySort}
          onOpenWatchLists={setWatchFor}
          subsetNote={panel.id === 'quotes' ? SAMPLE_LAYOUT.subsetNote : undefined}
          text={{ waitingFor: 'the first board build' }}
        />
      ))}
      {watchFor !== null && (
        <div className="rc-sheet-anchor">
          <WatchListMenu
            ticker={watchFor}
            lists={lists}
            onToggle={(id) => setLists((current) => current.map((list) => (list.id === id ? { ...list, holds: !list.holds } : list)))}
            onNewList={() => undefined}
            onClose={() => setWatchFor(null)}
          />
        </div>
      )}
      {catalogue && (
        <div className="rc-panel" data-rc="catalogue-panel">
          <div className="rc-panel-body">
            <WidgetCatalogue entries={SAMPLE_WIDGETS} onAdd={() => setCatalogue(false)} />
          </div>
        </div>
      )}
      <div className="rc-settings-preview">
        <SettingsRail groups={SETTINGS_GROUPS} active={setting} onSelect={setSetting} />
      </div>
      <button type="button" className="rc-button" onClick={() => setDetail(detail === null ? 'aapl' : null)}>
        {detail === null ? 'Open the detail rail' : 'Close the detail rail'}
      </button>
    </Shell>
  );
}
