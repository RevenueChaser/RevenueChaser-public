/**
 * The boards v2 can open, in the left rail of every screen (avo 12 Dec 2026: the rail showed only the board it was
 * on). Clicking one opens its own address: a board replaces the view (docs/v2/fincept/v2-visual-spec.md section 2).
 * A board joins this list when its v2 screen is live on the door.
 */
import { useSyncExternalStore } from 'react';
import type { BoardRef } from './shell';

/** Fundamentals' mark in the rail (avo 10 Dec 2026: an icon instead of the letter): a filing sheet with rising bars. */
export function FundIcon() {
  return (
    <svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true" focusable="false">
      <path d="M4 2.5h8.5l3.5 3.5v11.5H4z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
      <path d="M7 15v-3M10 15V9.5M13 15V7.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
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

export const V2_BOARDS: readonly (BoardRef & { href: string })[] = [
  { key: 'dashboard', name: 'Welcome', href: '?view=dashboard' },
  { key: 'module_fundamentals', name: 'Fundamentals', href: '?view=board&board=module_fundamentals', icon: <FundIcon /> },
  { key: 'module_value_chain', name: 'Value Chain', href: '?view=board&board=module_value_chain' },
  { key: 'module_watchlists', name: 'Watch lists', href: '?view=watchlists', icon: <WatchIcon /> },
];

/** The screener boards the web draws (Android's `SCREENERS`). `?board=` goes into the door's paths, so anything else
 * falls back to Fundamentals instead of reaching a door path unchecked. */
export const SCREENER_BOARDS: readonly string[] = ['module_fundamentals', 'module_swing_potential', 'module_asymmetric_growth'];
export function boardFrom(search: string): string {
  const asked = new URLSearchParams(search).get('board');
  return asked !== null && SCREENER_BOARDS.includes(asked) ? asked : 'module_fundamentals';
}

/** The board an address shows, by `App`'s own routing: Welcome for `view=dashboard`; Watch lists for
 * `view=watchlists`; Value Chain for `view=board`
 * naming it; with no view, or `view=board`, the screener `boardFrom` picks (Fundamentals for the root or a name it
 * does not draw); '' for any other view. */
export function shownBoard(search: string): string {
  const q = new URLSearchParams(search);
  const view = q.get('view');
  if (view === 'dashboard') return 'dashboard';
  if (view === 'watchlists') return 'module_watchlists';
  if (view === 'board' && q.get('board') === 'module_value_chain') return 'module_value_chain';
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
  window.history.pushState(null, '', `${window.location.pathname}${board.href}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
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
