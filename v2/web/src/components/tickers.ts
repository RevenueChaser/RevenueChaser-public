/** The names a ticker box suggests as you type: v1's list, ranked the way v1 ranks it.
 *
 * v2 is a shell (avo, 8 Dec 2026): the names come from v1's own `/api/settings/tickers` (the spine, through the
 * door's proxy) and nothing here decides what a name is. `rankTicker` is v1's combobox order
 * (`core/static/rc_filters.js` `rank`) plus a typo step.
 */
import { useCallback, useState } from 'react';

/** `also`: the company's other share classes, on a board that shows one row a company (BRK-A's row has BRK-B; #3053). */
export type TickerName = { ticker: string; name: string; also?: string[] };

/** One typo apart: a letter changed, added, dropped, or two neighbours swapped (APPL for AAPL). */
export function oneTypo(a: string, b: string): boolean {
  if (a === b || Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && a[i] === b[i]) i += 1;
  if (a.length === b.length) {
    return a.slice(i + 1) === b.slice(i + 1) || (a[i] === b[i + 1] && a[i + 1] === b[i] && a.slice(i + 2) === b.slice(i + 2));
  }
  return a.length > b.length ? a.slice(i + 1) === b.slice(i) : a.slice(i) === b.slice(i + 1);
}

/** v1's `rank` (exact ticker, ticker prefix, ticker infix, name prefix, a name word, name infix; 9 is no match),
 * with one step v1 lacks: a ticker one typo from what was typed (3+ letters). It is lifted above the names only
 * when its own name matches too (APPL: AAPL "Apple", before every "Applied ..."; live check 8 Dec 2026, AADX came
 * first); a typo alone (OVID for nvid) comes after every name match, so NVIDIA keeps the top. Another share class
 * of the row ranks as its own ticker does. */
export const rankTicker = (row: TickerName, q: string): number => Math.min(...[row.ticker, ...(row.also ?? [])].map((t) => rankOne(t.toLowerCase(), row, q)));

function rankOne(t: string, row: TickerName, q: string): number {
  const n = (row.name || '').toLowerCase();
  if (t === q) return 0;
  if (t.startsWith(q)) return 1;
  if (t.indexOf(q) > 0) return 2;
  const typo = q.length >= 3 && oneTypo(t, q);
  const name = n.startsWith(q) ? 3 : n.includes(` ${q}`) ? 4 : n.includes(q) ? 5 : 9;
  if (typo) return name < 9 ? 2.5 : 6;
  return name;
}

/** The best `limit` names for what is typed, in v1's order (rank, then ticker); nothing for an empty box. */
export function matchTickers<T extends TickerName>(rows: readonly T[], typed: string, limit = 8): T[] {
  const q = typed.trim().toLowerCase();
  if (q === '') return [];
  return rows
    .map((row) => ({ row, k: rankTicker(row, q) }))
    .filter((hit) => hit.k < 9)
    .sort((a, b) => a.k - b.k || a.row.ticker.localeCompare(b.row.ticker))
    .slice(0, limit)
    .map((hit) => hit.row);
}

/** The lines under a board's own picker (v1 `combobox`): what the list leaves out, or why it is empty. `matches` are the
 * names found, `hidden` the ones the board's filters keep away. */
export function pickerFoot(matches: number, hidden: number, limit: number): string[] {
  const n = (v: number) => v.toLocaleString('en-US');
  return [
    ...(matches === 0 ? [hidden > 0 ? 'No matches' : 'No matches — try fewer letters'] : []),
    ...(matches > limit ? [`Showing ${limit} of ${n(matches)} — keep typing to narrow`] : []),
    ...(hidden > 0 ? [`${n(hidden)} more match but are hidden by your filters`] : []),
  ];
}

let names: Promise<TickerName[]> | null = null;

/** v1's names, read once a page (about 8,200 rows) and only when a box is first used; a failed read is tried again. */
export function loadTickerNames(get: typeof fetch = fetch): Promise<TickerName[]> {
  names ??= get('/api/v1/proxy/api/settings/tickers', { cache: 'no-store' })
    .then((response) => (response.ok ? response.json() : Promise.reject(new Error(`HTTP ${response.status}`))))
    .then((body: { tickers?: TickerName[] }) => body.tickers ?? [])
    .catch(() => {
      names = null;
      return [];
    });
  return names;
}

/** For tests: forget the names read so far. */
export function forgetTickerNames() {
  names = null;
}

/** The names, the call that reads them (on a box's first focus or key), and whether the last read gave none. */
export function useTickerNames(): [TickerName[], () => void, boolean] {
  const [rows, setRows] = useState<TickerName[]>([]);
  const [failed, setFailed] = useState(false);
  const ask = useCallback(() => {
    void loadTickerNames().then((got) => {
      if (got.length > 0) setRows(got);
      setFailed(got.length === 0);
    });
  }, []);
  return [rows, ask, failed];
}
