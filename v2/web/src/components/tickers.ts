/** The names a ticker box suggests as you type: v1's list, ranked the way v1 ranks it.
 *
 * v2 is a shell (avo, 8 Dec 2026): the names come from v1's own `/api/settings/tickers` (the spine, through the
 * door's proxy) and nothing here decides what a name is. `rankTicker` is v1's combobox order, line for line
 * (`core/static/rc_filters.js` `rank`), so a box in v2 offers what the same letters offer in v1.
 */
import { useCallback, useState } from 'react';

export type TickerName = { ticker: string; name: string };

/** v1's `rank`: exact ticker, ticker prefix, ticker infix, name prefix, a name word, name infix; 9 is no match. */
export function rankTicker(row: TickerName, q: string): number {
  const t = row.ticker.toLowerCase();
  const n = (row.name || '').toLowerCase();
  if (t === q) return 0;
  if (t.startsWith(q)) return 1;
  if (t.indexOf(q) > 0) return 2;
  if (n.startsWith(q)) return 3;
  if (n.includes(` ${q}`)) return 4;
  if (n.includes(q)) return 5;
  return 9;
}

/** The best `limit` names for what is typed, in v1's order (rank, then ticker); nothing for an empty box. */
export function matchTickers(rows: readonly TickerName[], typed: string, limit = 8): TickerName[] {
  const q = typed.trim().toLowerCase();
  if (q === '') return [];
  return rows
    .map((row) => ({ row, k: rankTicker(row, q) }))
    .filter((hit) => hit.k < 9)
    .sort((a, b) => a.k - b.k || a.row.ticker.localeCompare(b.row.ticker))
    .slice(0, limit)
    .map((hit) => hit.row);
}

let names: Promise<TickerName[]> | null = null;

/** v1's names, read once a page (about 5,400 rows) and only when a box is first used; a failed read is tried again. */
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

/** The names, and the call that reads them (on a box's first focus or key). */
export function useTickerNames(): [TickerName[], () => void] {
  const [rows, setRows] = useState<TickerName[]>([]);
  const ask = useCallback(() => {
    void loadTickerNames().then((got) => {
      if (got.length > 0) setRows(got);
    });
  }, []);
  return [rows, ask];
}
