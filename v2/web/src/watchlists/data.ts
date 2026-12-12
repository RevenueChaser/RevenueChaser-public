/** The Watch lists board's data for v2 (avo 12 Dec 2026 18:37, "En sonunda RC V2 ye watchlist panosunu ekle").
 *
 * The dashboard is the one source: `GET /api/watchlists/<id>/board` gives the payload the v1 page draws and the
 * board's own column table, and `GET /api/watchlists/<id>/columns/<tab>` a derived tab's numbers, both through the
 * door's proxy. This file only turns them into the table's columns and rows; the numbers are formatted as v1 does.
 */
import type { ColumnSpec, Row, Value } from '../board/envelope';
import { MISSING } from '../format/format';

export const PROXY = '/api/v1/proxy/api/watchlists';

/** v1's column: key, label, the header's unit ("$", "%" or none) and how a cell is written. */
export type V1Column = [key: string, label: string, unit: string | null, kind: string];
export type V1Row = Record<string, Value | boolean | undefined> & { sym: string; t: string; cov: string };
export type ListRef = { id: string; name: string; symbols: number | null; job: boolean; fed: string };
export type Payload = {
  lists: ListRef[];
  list: { id: string; name: string; description: string; job: string; served: number | null; fed?: string; map?: boolean };
  sections: { id: string; name: string; rows: V1Row[] }[];
  counts: { symbols: number; sections: number; unsupported: number };
  session: string | null;
  tabs: { key: string; label: string }[];
  tab: string;
  asked: string | null;
};
export type Board = { payload: Payload; columns: Record<string, V1Column[]> };

/** The sort and alignment kind of v1's cell kinds; v1's own writing of the figure is `cellText` below. */
const KIND: Record<string, ColumnSpec['kind']> = { num: 'number', pct: 'percent', signed: 'number', big: 'currency' };

/** The table's columns for one tab: the unit said once in the header, as v1 does. The symbol column carries the
 * company name (or why the row has no number) as its second line; a date or text cell its second part (`DETAIL`). */
export function columnsOf(v1: readonly V1Column[]): ColumnSpec[] {
  return v1.map(([key, label, unit, kind]) => ({
    key,
    label: unit ? `${label} ${unit}` : label,
    kind: KIND[kind] ?? 'text',
    ...(kind === 'sym' ? { detailKey: 'nm' } : kind === 'date' || kind === 'text' ? { detailKey: `${key}${DETAIL}` } : {}),
  }));
}

/** A map list's hand-written short name (v1's pencil line under each row), the fund's holdings label under it. */
export const NOTE_COLUMN: ColumnSpec = { key: 'hand', label: 'Short name', kind: 'text', detailKey: 'lab' };

/** The tab's columns, with the short name right after the symbol on a map list. */
export function withNote(columns: ColumnSpec[], map: boolean): ColumnSpec[] {
  return map && columns.length > 0 ? [columns[0], NOTE_COLUMN, ...columns.slice(1)] : columns;
}

/** A long date or text value is written `figure · detail` (contract §11, at most 15 characters a part): v1's
 * "2026-12-10 · ibkr" shows the date with its source under it; "list, reports 2026-12-18" its first reason. */
const DETAIL = '~detail';
function split(value: unknown): [Value, Value] {
  if (typeof value !== 'string') return [(value ?? null) as Value, null];
  const at = value.includes(' · ') ? value.indexOf(' · ') : value.indexOf(', ');
  return at < 0 ? [value, null] : [value.slice(0, at), value.slice(at + (value[at + 1] === '·' ? 3 : 2))];
}

const RATING: Record<string, string> = { strong_buy: 'Strong buy', buy: 'Buy', neutral: 'Neutral', sell: 'Sell', strong_sell: 'Strong sell' };

function fixed(n: number, digits: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** One cell as v1 writes it (`module_watchlists/board.py` `cell()`): a true minus, two places, K/M/B/T. */
export function cellText(kind: string, value: Value | boolean | undefined): string {
  if (value === null || value === undefined || value === '') return MISSING;
  if (kind === 'rating') return RATING[String(value)] ?? String(value);
  if (typeof value !== 'number') return String(value);
  const sign = value < 0 ? '−' : '';
  if (kind === 'big') {
    const a = Math.abs(value);
    const [size, unit] = a >= 1e12 ? [1e12, 'T'] : a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e3 ? [1e3, 'K'] : [1, ''];
    return `${sign}${fixed(a / size, 2)}${unit}`;
  }
  return `${sign}${fixed(Math.abs(value), 2)}${kind === 'pct' ? '%' : ''}`;
}

/** The colour of a signed cell, as v1's `pos` / `neg`; the ratings by their word. */
export function toneOf(kind: string, value: Value | boolean | undefined): 'pos' | 'neg' | null {
  if (kind === 'rating') return value === 'buy' || value === 'strong_buy' ? 'pos' : value === 'sell' || value === 'strong_sell' ? 'neg' : null;
  if ((kind === 'pct' || kind === 'signed') && typeof value === 'number' && value !== 0) return value > 0 ? 'pos' : 'neg';
  return null;
}

/** A section's rows for the table, with a derived tab's numbers merged in. `values` is keyed by the symbol as avo
 * wrote it, except the option view's own tab, which keys by ticker. A `<key>_old` mark is drawn as a stale cell. */
export function rowsOf(rows: readonly V1Row[], v1: readonly V1Column[], values: Record<string, Record<string, unknown>> = {}): Row[] {
  return rows.map((r, i) => {
    const merged: Record<string, unknown> = { ...r, ...(values[r.sym] ?? values[r.t] ?? {}) };
    const cells: Row['cells'] = {};
    const partial: string[] = [];
    for (const [key, , , kind] of v1) {
      if (kind === 'date' || kind === 'text') [cells[key], cells[`${key}${DETAIL}`]] = split(merged[key]);
      else cells[key] = key === 't' ? r.sym : ((merged[key] ?? null) as Value);
      if (merged[`${key}_old`] === true) partial.push(key);
    }
    cells.nm = (r.nm ?? r.why ?? null) as Value;
    cells.hand = (r.note ?? null) as Value;
    cells.lab = (r.lab ?? null) as Value;
    return {
      id: `${i}:${r.sym}`,
      cells,
      ...(r.cov === 'us_equity' ? { symbol: r.t } : {}),
      ...(partial.length ? { partial } : {}),
      muted: r.cov !== 'us_equity' && r.last == null,
    };
  });
}

/** The list a v2 address asks for: `?list=`, else the dashboard's first. */
export function listFrom(search: string): string {
  return new URLSearchParams(search).get('list') ?? '';
}
