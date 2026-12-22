/** The shared filters' memory (v1 `core/static/rc_filters.js` `mount`: `save`, `load`, `sanitize`).
 *
 * Index, market cap, sector, theme and earnings are kept in this browser: under one key for every board while "Same
 * filters on every board" is on (v1's default), under the board's own key when it is off. They are also in the address
 * (`#f=…`), which wins on load, so a copied link opens the same names. A board's own rule chips and the search stay out,
 * as in v1.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';

import { defaults, filtersFrom, UNTHEMED, type FilterState, type RuleChips, type Tree } from './filters';

export const SHARED_KEY = 'rc.filters.v1';
export const LINKED_KEY = 'rc.filters.linked';

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null; // storage blocked: the filters still work, they are just not kept
  }
}
function write(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* as above */
  }
}

/** The kept text as a state; null when there is none or it is not JSON. */
function parse(text: string | null | undefined, rules: RuleChips | null): FilterState | null {
  if (!text) return null;
  try {
    return { ...filtersFrom(JSON.parse(text), rules), q: '' };
  } catch {
    return null;
  }
}

function fromAddress(): string | null {
  const kept = /^#f=(.*)$/.exec(window.location.hash);
  try {
    return kept && decodeURIComponent(kept[1]);
  } catch {
    return null;
  }
}

const keyOf = (board: string, linked: boolean) => (linked ? SHARED_KEY : `${SHARED_KEY}.${board}`);

function save(board: string, linked: boolean, { index, mc, gics, theme, earn, earnFilter }: FilterState): void {
  const text = JSON.stringify({ v: 1, index, mc, gics, theme, earn, earnFilter });
  write(LINKED_KEY, linked ? '1' : '0');
  write(keyOf(board, linked), text);
  window.history.replaceState(window.history.state, '', `${window.location.pathname}${window.location.search}#f=${encodeURIComponent(text)}`);
}

/** What of a kept state makes sense on this board (v1 `sanitize`), and in words what was dropped. A tree that is not
 * in yet (`undefined`) leaves its filter off without a word: nothing on screen could show or clear it. */
export function fit(F: FilterState, sectors: Tree | undefined, themes: Tree | undefined): { state: FilterState; notes: string[] } {
  const notes: string[] = [];
  let { gics, theme } = F;
  if (gics !== null && sectors?.[gics.key] === undefined) {
    if (sectors !== undefined) notes.push(`Saved sector “${gics.label}” has no names on this board, so it was cleared.`);
    gics = null;
  }
  if (theme !== null && (themes === undefined || (theme.key !== UNTHEMED && themes[theme.key] === undefined))) {
    if (themes !== undefined) notes.push(`Saved theme “${theme.label}” no longer exists, so it was cleared.`);
    theme = null;
  }
  return { state: gics === F.gics && theme === F.theme ? F : { ...F, gics, theme }, notes };
}

export function useBoardFilters(board: string, rules: RuleChips | null, sectors: Tree | undefined, themes: Tree | undefined) {
  const [linked, setLinkedState] = useState(() => read(LINKED_KEY) !== '0');
  const [kept, setKept] = useState<FilterState>(
    () => parse(fromAddress(), rules) ?? parse(read(keyOf(board, linked)), rules) ?? defaults(rules),
  );
  const { state: filters, notes } = useMemo(() => fit(kept, sectors, themes), [kept, sectors, themes]);

  // Another tab changed the shared filters: this one follows, keeping its own rules and search.
  useEffect(() => {
    if (!linked) return;
    const follow = (e: StorageEvent) => {
      const next = e.key === SHARED_KEY ? parse(e.newValue, rules) : null;
      if (next !== null) setKept((now) => ({ ...next, rules: now.rules, q: now.q }));
    };
    window.addEventListener('storage', follow);
    return () => window.removeEventListener('storage', follow);
  }, [linked, rules]);

  /** A press: shown at once and kept. A theme the board cannot show yet stays kept for the other boards. */
  function change(next: FilterState) {
    const whole = themes === undefined && next.theme === null ? { ...next, theme: kept.theme } : next;
    setKept(whole);
    save(board, linked, whole);
  }
  function setLinked(on: boolean) {
    setLinkedState(on);
    save(board, on, kept);
  }
  const search = useCallback((q: string) => setKept((now) => (now.q === q ? now : { ...now, q })), []);

  return { filters, change, search, linked, setLinked, notes };
}
