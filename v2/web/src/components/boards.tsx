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

export const V2_BOARDS: readonly (BoardRef & { href: string })[] = [
  { key: 'dashboard', name: 'Welcome', href: '?view=dashboard' },
  { key: 'module_fundamentals', name: 'Fundamentals', href: '?view=board&board=module_fundamentals', icon: <FundIcon /> },
  { key: 'module_value_chain', name: 'Value Chain', href: '?view=board&board=module_value_chain' },
];

/**
 * Opens a board from the rail or the command box without reloading the page (avo 12 Dec 2026: a reload flashed the
 * screen): the address changes and `App` draws the board's screen again. A key not in the list does nothing.
 */
export function openBoard(key: string): void {
  const board = V2_BOARDS.find((item) => item.key === key);
  if (board === undefined || `?${new URLSearchParams(window.location.search)}` === board.href) return;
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
