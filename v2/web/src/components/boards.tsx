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

const WELCOME = 'M3 11l9-8 9 8M5 10v10h14V10';
const FUNDAMENTALS = 'M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3';
const SETTINGS =
  'M9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2';
const VALUE_CHAIN = 'M10 14l4-4M8 17l-2 2a3 3 0 0 1-4-4l3-3a3 3 0 0 1 4 0M16 7l2-2a3 3 0 0 1 4 4l-3 3a3 3 0 0 1-4 0';

export const V2_BOARDS: readonly (BoardRef & { href: string })[] = [
  { key: 'dashboard', name: 'Welcome', href: '?view=dashboard', icon: <V1Icon d={WELCOME} /> },
  {
    key: 'module_fundamentals',
    name: 'Fundamentals',
    href: '?view=board&board=module_fundamentals',
    icon: <V1Icon d={FUNDAMENTALS} />,
  },
  {
    key: 'module_value_chain',
    name: 'Value Chain',
    href: '?view=board&board=module_value_chain',
    icon: <V1Icon d={VALUE_CHAIN} />,
  },
  { key: 'module_settings', name: 'Settings', href: '?view=settings', icon: <V1Icon d={SETTINGS} /> },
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
