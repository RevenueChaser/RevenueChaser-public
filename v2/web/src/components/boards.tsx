/**
 * The boards v2 can open, in the left rail of every screen (avo 12 Dec 2026: the rail showed only the board it was
 * on). Clicking one opens its own address: a board replaces the view (docs/v2/fincept/v2-visual-spec.md section 2).
 * A board joins this list when its v2 screen is live on the door.
 */
import { useSyncExternalStore } from 'react';
import type { BoardRef } from './shell';

/**
 * A board's mark in the rail: the v1 sidebar's own outline icon (avo 12 Dec 2026: "RC deki V1 simgelerini kullan"),
 * path copied from `NAV_ICONS` in app/dashboard.py, drawn as v1 draws it (24 px box, stroke 1.6, no fill).
 */
function V1Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Watch lists' mark in the rail: a list with a star, so it does not read as Welcome's W. */
export function WatchIcon() {
  return (
    <svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true" focusable="false">
      <path d="M3 5h8M3 10h8M3 15h8" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <path d="M15.5 4.5l1.1 2.2 2.4.3-1.8 1.7.5 2.4-2.2-1.2-2.2 1.2.5-2.4L12 7l2.4-.3z" fill="none" stroke="currentColor" strokeWidth="1.1" strokeLinejoin="round" />
    </svg>
  );
}

const WELCOME = 'M3 11l9-8 9 8M5 10v10h14V10';
const FUNDAMENTALS = 'M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3';
const ASYMMETRIC_GROWTH = 'M3 17l6-6 4 4 8-8M15 7h6v6';
const SWING = 'M3 14l4-6 4 8 4-10 4 6 2-2';
const SETTINGS =
  'M9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2';
const VALUE_CHAIN = 'M10 14l4-4M8 17l-2 2a3 3 0 0 1-4-4l3-3a3 3 0 0 1 4 0M16 7l2-2a3 3 0 0 1 4 4l-3 3a3 3 0 0 1-4 0';
const COMOVEMENT = 'M3 16l5-5 4 3 9-8M3 20l5-4 4 2 9-6';
const RELATEDNESS =
  'M4 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M16 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M10 18a2 2 0 1 0 4 0a2 2 0 1 0-4 0M7 8l4 8M17 8l-4 8M8 6h8';
const SEC_13F = 'M3 21h18M5 21V9l7-5 7 5v12M9 21v-6h6v6';
const LEAPS = 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4';
const NEWS = 'M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2M8 9h5M8 13h5';
const OIPD = 'M3 19h18M4 18c3 0 4-12 8-12s5 12 8 12';
const FINANCIALS = 'M5 20V10M10 20V4M15 20v-8M20 20v-5';
const CREDIT_REPORT = 'M6 3h9l4 4v14H6zM9 10h7M9 14h7M9 18h4';
const SECTOR_ROTATION = 'M20 12a8 8 0 0 1-14 5M4 12a8 8 0 0 1 14-5M18 3v4h-4M6 21v-4h4';
const EARNINGS_RADAR = 'M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12l6-6';
const SPX_GAMMA = 'M3 12c3-6 6-6 9 0s6 6 9 0';
// A bell; v1 has no Alerts tab.
const ALERTS = 'M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 22h4';
// Not a v1 mark: v1 has no VIX tab, and its wave is SPX Gamma's.
const VIX = 'M3 12h3l3-7 4 14 3-7h5';
// Portfolio is a v2 board too (#1818): a briefcase.
const PORTFOLIO = 'M3 8h18v12H3zM9 8V5h6v3M3 13h18M12 12v2';
// Lifecycle too (#65): a fall, a floor and a rise.
const LIFECYCLE = 'M3 4l6 13h6l6-8M17 9h4v4';
// Chart Setups too (#68): two candles.
const CHART_SETUPS = 'M8 3v4M8 15v5M5 7h6v8H5zM17 2v3M17 12v6M14 5h6v7h-6z';
// Backtest too (#2325): a clock that runs backwards.
const BACKTEST = 'M4 12a8 8 0 1 0 3-6.2M4 4v5h5M12 8v4l3 2';
// The two lists of companies (#3544, #3545), v2's own: three sheets on a pile, and a dial.
const ON_BOARDS = 'M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5';
const VOLATILITY = 'M4 18a9 9 0 1 1 16 0M12 15l4-6M7 18h10';

/** The menu in avo's own groups and order (25 Dec 2026, "Yeni gruplar, telefon ve web"), no longer v1's `TABS`: each group
 * is one question. The phone's bottom bar has the same ones (`v2/android/.../ui/Nav.kt`, `NavTest` compares them), and
 * the company page draws its cards in this order. Alerts is no board but a screen. */
export const V2_BOARDS: readonly (BoardRef & { href: string })[] = [
  { key: 'dashboard', name: 'Welcome', group: 'Home', href: '?view=dashboard', icon: <V1Icon d={WELCOME} /> },
  { key: 'module_watchlists', name: 'Watch lists', group: 'Home', href: '?view=watchlists', icon: <WatchIcon /> },
  { key: 'module_portfolio', name: 'Portfolio', group: 'Home', href: '?view=board&board=module_portfolio', icon: <V1Icon d={PORTFOLIO} /> },
  { key: 'alerts', name: 'Alerts', group: 'Home', href: '?view=alerts', icon: <V1Icon d={ALERTS} /> },
  { key: 'module_news', name: 'News', group: 'Market', href: '?view=board&board=module_news', icon: <V1Icon d={NEWS} /> },
  { key: 'module_spx_gamma', name: 'SPX Gamma', group: 'Market', href: '?view=board&board=module_spx_gamma', icon: <V1Icon d={SPX_GAMMA} /> },
  { key: 'module_vix', name: 'VIX', group: 'Market', href: '?view=board&board=module_vix', icon: <V1Icon d={VIX} /> },
  { key: 'module_sector_rotation', name: 'Sector Rotation', group: 'Market', href: '?view=board&board=module_sector_rotation', icon: <V1Icon d={SECTOR_ROTATION} /> },
  { key: 'module_credit_report', name: 'Credit Report', group: 'Market', href: '?view=board&board=module_credit_report', icon: <V1Icon d={CREDIT_REPORT} /> },
  { key: 'module_on_boards', name: 'On several boards', group: 'Screeners', href: '?view=board&board=module_on_boards', icon: <V1Icon d={ON_BOARDS} /> },
  { key: 'module_fundamentals', name: 'Fundamentals', group: 'Screeners', href: '?view=board&board=module_fundamentals', icon: <V1Icon d={FUNDAMENTALS} /> },
  { key: 'module_swing_potential', name: 'Swing Potential', group: 'Screeners', href: '?view=board&board=module_swing_potential', icon: <V1Icon d={SWING} /> },
  { key: 'module_asymmetric_growth', name: 'Asymmetric Growth', group: 'Screeners', href: '?view=board&board=module_asymmetric_growth', icon: <V1Icon d={ASYMMETRIC_GROWTH} /> },
  { key: 'module_lifecycle', name: 'Lifecycle', group: 'Screeners', href: '?view=board&board=module_lifecycle', icon: <V1Icon d={LIFECYCLE} /> },
  { key: 'module_chart_setups', name: 'Chart Setups', group: 'Screeners', href: '?view=board&board=module_chart_setups', icon: <V1Icon d={CHART_SETUPS} /> },
  { key: 'module_leaps', name: 'LEAPS', group: 'Screeners', href: '?view=board&board=module_leaps', icon: <V1Icon d={LEAPS} /> },
  { key: 'module_volatility', name: 'Volatility', group: 'Screeners', href: '?view=board&board=module_volatility', icon: <V1Icon d={VOLATILITY} /> },
  { key: 'module_financials', name: 'Financials', group: 'Company', href: '?view=board&board=module_financials', icon: <V1Icon d={FINANCIALS} /> },
  { key: 'module_earnings_radar', name: 'Earnings Radar', group: 'Company', href: '?view=board&board=module_earnings_radar', icon: <V1Icon d={EARNINGS_RADAR} /> },
  { key: 'module_oipd', name: 'Implied Probability', group: 'Company', href: '?view=board&board=module_oipd', icon: <V1Icon d={OIPD} /> },
  { key: 'module_sec_13f', name: 'SEC 13F', group: 'Company', href: '?view=board&board=module_sec_13f', icon: <V1Icon d={SEC_13F} /> },
  { key: 'module_value_chain', name: 'Value Chain', group: 'Links', href: '?view=board&board=module_value_chain', icon: <V1Icon d={VALUE_CHAIN} /> },
  { key: 'module_relatedness', name: 'Relatedness', group: 'Links', href: '?view=board&board=module_relatedness', icon: <V1Icon d={RELATEDNESS} /> },
  { key: 'module_comovement', name: 'Co-movement', group: 'Links', href: '?view=board&board=module_comovement', icon: <V1Icon d={COMOVEMENT} /> },
  { key: 'module_backtest', name: 'Backtest', group: 'System', href: '?view=board&board=module_backtest', icon: <V1Icon d={BACKTEST} /> },
  { key: 'module_settings', name: 'Settings', group: 'System', href: '?view=settings', icon: <V1Icon d={SETTINGS} /> },
];

/** The screener boards the web draws. `?board=` goes into the door's paths, so anything else falls back to
 * Fundamentals instead of reaching a door path unchecked. */
export const SCREENER_BOARDS: readonly string[] = ['module_fundamentals', 'module_swing_potential', 'module_asymmetric_growth', 'module_lifecycle', 'module_chart_setups'];

/** The jobs that load the shared universe, for every board that reads it (v1 `app/dashboard.py` `_UNIVERSE_JOBS`). */
export const UNIVERSE_JOBS: readonly string[] = ['module_asymmetric_growth', 'swing', 'module_fundamentals'];

export function boardFrom(search: string): string {
  const asked = new URLSearchParams(search).get('board');
  return asked !== null && SCREENER_BOARDS.includes(asked) ? asked : 'module_fundamentals';
}

/** The board an address shows, by `App`'s own routing: Welcome for `view=dashboard`; Watch lists for
 * `view=watchlists`; Alerts for `view=alerts`; Value Chain, Co-movement, Relatedness, SEC 13F, LEAPS, News, Earnings Radar, SPX Gamma, Implied Probability, Financials,
 * Credit Report, Sector Rotation, Portfolio, VIX, Backtest, On several boards and Volatility for `view=board` naming them; with no view, or `view=board`, the screener `boardFrom` picks (Fundamentals for the root or a name it
 * does not draw); '' for any other view. */
export function shownBoard(search: string): string {
  const q = new URLSearchParams(search);
  const view = q.get('view');
  if (view === 'dashboard') return 'dashboard';
  if (view === 'watchlists') return 'module_watchlists';
  if (view === 'alerts') return 'alerts';
  if (view === 'board' && q.get('board') === 'module_value_chain') return 'module_value_chain';
  if (view === 'board' && q.get('board') === 'module_comovement') return 'module_comovement';
  if (view === 'board' && q.get('board') === 'module_relatedness') return 'module_relatedness';
  if (view === 'board' && q.get('board') === 'module_sec_13f') return 'module_sec_13f';
  if (view === 'board' && q.get('board') === 'module_leaps') return 'module_leaps';
  if (view === 'board' && q.get('board') === 'module_news') return 'module_news';
  if (view === 'board' && q.get('board') === 'module_earnings_radar') return 'module_earnings_radar';
  if (view === 'board' && q.get('board') === 'module_spx_gamma') return 'module_spx_gamma';
  if (view === 'board' && q.get('board') === 'module_oipd') return 'module_oipd';
  if (view === 'board' && q.get('board') === 'module_financials') return 'module_financials';
  if (view === 'board' && q.get('board') === 'module_sector_rotation') return 'module_sector_rotation';
  if (view === 'board' && q.get('board') === 'module_credit_report') return 'module_credit_report';
  if (view === 'board' && q.get('board') === 'module_portfolio') return 'module_portfolio';
  if (view === 'board' && q.get('board') === 'module_vix') return 'module_vix';
  if (view === 'board' && q.get('board') === 'module_backtest') return 'module_backtest';
  if (view === 'board' && q.get('board') === 'module_on_boards') return 'module_on_boards';
  if (view === 'board' && q.get('board') === 'module_volatility') return 'module_volatility';
  return view === null || view === 'board' ? boardFrom(search) : '';
}

/**
 * Opens a board from the rail or the command box without reloading the page (avo 12 Dec 2026: a reload flashed the
 * screen): the address changes and `App` draws the board's screen again. A key not in the list, or the board already
 * shown (the root is Fundamentals; a sort in the address stays), does nothing.
 */
export function openBoard(key: string): void {
  const board = V2_BOARDS.find((item) => item.key === key);
  if (board === undefined || shownBoard(window.location.search) === key) return;
  goTo(board.href);
}

/** Opens an address of this app (`?view=...`) without reloading the page; Back returns to the screen as it was. */
export function goTo(href: string): void {
  window.history.pushState(null, '', `${window.location.pathname}${href}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

/** The page of one company (#1238 step 10). */
export const tickerHref = (ticker: string): string => `?view=ticker&ticker=${encodeURIComponent(ticker)}`;
/** Whether the address is this company's own page. */
export function onTickerPage(ticker: string): boolean {
  const q = new URLSearchParams(window.location.search);
  return q.get('view') === 'ticker' && q.get('ticker') === ticker;
}
/** `of: 'row'` is a row of the board that is shown: Back then opens the board on that row again, whatever row the address
 * asked for before. From the search box the board comes back with no row open. Portfolio's address never names a holding. */
export function openTicker(ticker: string, of: 'row' | 'box' = 'box'): void {
  if (onTickerPage(ticker)) return;
  const q = new URLSearchParams(window.location.search);
  const board = shownBoard(window.location.search);
  if (board.startsWith('module_') && board !== 'module_portfolio' && (of === 'row' || q.has('open'))) {
    if (of === 'row') q.set('open', ticker);
    else q.delete('open');
    const rest = q.toString();
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${rest === '' ? '' : `?${rest}`}`);
  }
  goTo(tickerHref(ticker));
}

/** A company the address asks its board to open on (`&open=NWND`, as the ticker page's links have it). */
export const askedFrom = (search: string): string | null => new URLSearchParams(search).get('open')?.trim().toUpperCase() || null;

/** The page's "now", for ages and the clock: `?now=` pins it, so a screenshot of one build is one picture. */
export function nowFromSearch(search: string): number {
  const pinned = Date.parse(new URLSearchParams(search).get('now') ?? '');
  return Number.isFinite(pinned) ? pinned : Date.now();
}

/** The address's query, read again on Back, Forward and `openBoard`, so the page follows it without a reload. */
export function useSearch(): string {
  return useSyncExternalStore(
    (changed) => {
      window.addEventListener('popstate', changed);
      return () => window.removeEventListener('popstate', changed);
    },
    () => window.location.search,
    () => '',
  );
}
