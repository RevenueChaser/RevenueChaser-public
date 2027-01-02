/** A list of companies as the server makes it (`app/live_list.py`): "On several boards" (#3544) and "Volatility" (#3545). Every
 * word and figure comes drawn in `words`; here stand only which rows are shown, and the address. Pure. */
import type { ColumnSpec, Row as TableRow, Value } from '../board/envelope';
import { MISSING } from '../format/format';
import type { Sort } from '../state/url';

export type Test = { key: string; min?: number; max?: number; none?: boolean };
export type Pick = { key: 'tab' | 'page'; label: string; options: Array<{ key: string; label: string; test: Test | null }> };
export type Company = { t: string; name: string | null; etf: boolean; cells: Record<string, Value>; words: Record<string, string> };
export type Answer = {
  title: string;
  asof: string | null;
  scope: string;
  caution: string;
  /** Why there is no row at all; null where there is one. */
  message: string | null;
  strip: Array<{ label: string; value: string; note: string | null; warn: boolean }>;
  columns: ColumnSpec[];
  /** The column drawn on a scale of 0 to 100. */
  scale: string | null;
  sort: Sort;
  picks: Pick[];
  rows: Company[];
  help: string[];
  source: string;
};

/** The list choice "On any of my lists"; no list id holds a plus. */
export const ANY = '+any';
/** What the reader picked: an option of each pick, a watch list, a search. */
export type Place = { tab: string; page: string; list: string | null; query: string };
export const HOME: Place = { tab: 'all', page: 'all', list: null, query: '' };
const LIST_ID = /^[A-Za-z0-9_:+-]+(\.[A-Za-z0-9_:+-]+)*$/; // the door's own rule for a piece of a path
const OPTION = /^[a-z0-9]{1,12}$/;
export const QUERY_MAX = 40;

/** From an address or a saved view; what does not fit is left at its default. */
export function placeFrom(read: (key: string) => unknown): Place {
  const said = (key: string) => String(read(key) ?? '');
  const option = (key: string) => (OPTION.test(said(key)) ? said(key) : 'all');
  return { tab: option('tab'), page: option('page'), list: LIST_ID.test(said('list')) && said('list').length <= 60 ? said('list') : null, query: said('query').slice(0, QUERY_MAX) };
}
export const placeToView = (p: Place): Record<string, unknown> => Object.fromEntries(Object.entries(p).filter(([, v]) => v !== null));
/** The address says each choice that is not the default. */
export function placeToSearch(p: Place, q: URLSearchParams): void {
  for (const key of Object.keys(HOME) as Array<keyof Place>) {
    const v = p[key];
    if (v === HOME[key] || v === null) q.delete(key);
    else q.set(key, v);
  }
}

export function passes(test: Test | null, c: Company): boolean {
  if (test === null) return true;
  const v = c.cells[test.key];
  if (typeof v !== 'number') return test.none === true;
  return v >= (test.min ?? -Infinity) && v <= (test.max ?? Infinity);
}
/** The option picked, or the first one for a name the pick does not have. */
export const optionOf = (pick: Pick, place: Place) => pick.options.find((o) => o.key === place[pick.key]) ?? pick.options[0];

export function shownRows(d: Answer, place: Place, lists: ReadonlyArray<{ id: string; tickers: readonly string[] }>): Company[] {
  const tests = d.picks.map((p) => optionOf(p, place).test);
  const mine = place.list === null ? null : new Set(lists.filter((l) => place.list === ANY || l.id === place.list).flatMap((l) => l.tickers));
  const asked = place.query.trim().toLowerCase();
  return d.rows.filter((c) => tests.every((t) => passes(t, c)) && (mine === null || mine.has(c.t)) && (asked === '' || c.t.toLowerCase().startsWith(asked) || (c.name ?? '').toLowerCase().includes(asked)));
}

export const tableRow = (c: Company): TableRow => ({ id: c.t, symbol: c.t, etf: c.etf, cells: { ...c.cells, name: c.name } });
export const wordOf = (c: Company, key: string): string => (key === 't' ? c.t : (c.words[key] ?? MISSING));
/** The sort asked for where the list has that column, else its own. */
export const sortOf = (d: Answer, asked: Sort | null): Sort => (asked !== null && d.columns.some((c) => c.key === asked.key && c.sortable !== false) ? asked : d.sort);
