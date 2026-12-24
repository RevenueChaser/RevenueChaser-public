/** The Watch lists board's data for v2 (avo 12 Dec 2026 18:37, "En sonunda RC V2 ye watchlist panosunu ekle").
 *
 * The dashboard is the one source: `GET /api/watchlists/<id>/board` gives the payload the v1 page draws and the
 * board's own column table, and `GET /api/watchlists/<id>/columns/<tab>` a derived tab's numbers, both through the
 * door's proxy. This file only turns them into the table's columns and rows; the numbers are formatted as v1 does.
 */
import type { ColumnSpec, Row, Value } from '../board/envelope';
import { clampPart, MISSING } from '../format/format';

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

/** A map list's hand-written short name (v1's pencil line under each row), the fund's holdings label under it. A
 * column and not a line under the row, because a box is a grid of cells (contract §11). */
export const NOTE_COLUMN: ColumnSpec = { key: 'hand', label: 'Short name', kind: 'text', detailKey: 'lab' };

/** The Price tab's 3-month line (#2392, avo 23 Dec 2026): its cell is the 3M change, so the column sorts by it. */
export const TREND_COLUMN: ColumnSpec = { key: 'p3M', label: '3M', kind: 'percent' };

/** The Price tab's columns, with the line right after the day's change. */
export function withTrend(columns: ColumnSpec[]): ColumnSpec[] {
  const at = columns.findIndex((c) => c.key === 'chg');
  return at < 0 ? columns : [...columns.slice(0, at + 1), TREND_COLUMN, ...columns.slice(at + 1)];
}

/** The tab's columns, with the short name right after the symbol on a map list. */
export function withNote(columns: ColumnSpec[], map: boolean): ColumnSpec[] {
  return map && columns.length > 0 ? [columns[0], NOTE_COLUMN, ...columns.slice(1)] : columns;
}

/** A long date or text value is written `figure · detail` (contract §11, at most 15 characters a part): v1's
 * "2026-12-10 · ibkr" shows the date with its source under it; "list, reports 2026-12-18" its first reason; one long reason is cut at its last word ("reports", the day under it). */
const DETAIL = '~detail';
function split(value: unknown): [Value, Value] {
  if (typeof value !== 'string') return [(value ?? null) as Value, null];
  const at = value.includes(' · ') ? value.indexOf(' · ') : value.indexOf(', ');
  if (at < 0 && clampPart(value) !== value && value.includes(' ')) {
    const word = value.lastIndexOf(' ');
    return [value.slice(0, word), value.slice(word + 1)];
  }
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

const OLD = 'Older than the last finished session';
/** v1's word for a row that can have no numbers: neither a US listing nor a market series. */
const noSource = (r: V1Row) => r.cov !== 'us_equity' && r.cov !== 'market_series';

/** A section's rows for the table, with a derived tab's numbers merged in. `values` is keyed by the symbol as avo
 * wrote it; `byTicker` is the option view's own tab, keyed by ticker. On any other tab a row with no numbers stays
 * empty: a foreign share may have a US share's ticker. The row shows the bare ticker (`t`) with its
 * name under it, or why it has no numbers; `sym` keeps the symbol as stored, which every press sends. A cell's
 * `title.<key>` is v1's hover text: the period of Revenue and EPS, a rating's score, why a date is marked old. */
export function rowsOf(rows: readonly V1Row[], v1: readonly V1Column[], values: Record<string, Record<string, unknown>> = {}, byTicker = false): Row[] {
  return rows.map((r, i) => {
    const merged: Record<string, unknown> = { ...r, ...(values[r.sym] ?? (byTicker ? values[r.t] : undefined) ?? {}) };
    const cells: Row['cells'] = {};
    const partial: string[] = [];
    for (const [key, , , kind] of v1) {
      if (kind === 'date' || kind === 'text') [cells[key], cells[`${key}${DETAIL}`]] = split(merged[key]);
      else cells[key] = (merged[key] ?? null) as Value;
      if (merged[`${key}_old`] === true) {
        partial.push(key);
        cells[`title.${key}`] = OLD;
      }
      const score = merged[key.replace('_label', '')];
      if (kind === 'rating' && typeof score === 'number') cells[`title.${key}`] = cellText('num', score);
      if ((key === 'rev' || key === 'eps') && typeof merged.fb === 'string') cells[`title.${key}`] = merged.fb;
    }
    if (typeof merged.p3M === 'number') cells.p3M = merged.p3M;
    const name = (r.nm ?? r.sym) as string;
    cells.sym = r.sym;
    cells['title.t'] = noSource(r) ? r.sym : name;
    cells.nm = (r.why ?? name) as Value;
    cells['title.nm'] = name;
    cells.unit = (r.unit ?? null) as Value;
    cells.hand = (r.note ?? null) as Value;
    cells.lab = `from holdings: ${r.lab ?? 'no label'}`;
    return {
      id: `${i}:${r.sym}`,
      cells,
      ...(r.cov === 'us_equity' ? { symbol: r.t } : {}),
      ...(partial.length ? { partial } : {}),
      muted: noSource(r),
    };
  });
}

export type Section = Payload['sections'][number];
const noNumbers = (rows: readonly V1Row[]) => rows.filter((r) => Boolean(r.why)).length;

/** The headings v1 draws: a named section's always, the unnamed one's ("Unsorted") only when it holds rows beside
 * named ones; '' draws none. A section none of whose rows has a number says so beside its count. */
export function headings(sections: readonly Section[]): { key: string; label: string; count: string }[] {
  const named = sections.some((s) => s.name !== '');
  return sections.map((s) => {
    const n = s.rows.length;
    return {
      key: s.id,
      label: s.name || (named && n > 0 ? 'Unsorted' : ''),
      count: n > 0 && noNumbers(s.rows) === n ? `${n} · no numbers` : String(n),
    };
  });
}

/** v1's line under the list's name: what is drawn, counted (its symbols, headings, the rows without numbers). */
export function countsLine(data: Payload): string {
  const rows = data.sections.flatMap((s) => s.rows);
  const heads = data.list.job ? 0 : headings(data.sections).filter((h) => h.label !== '').length;
  const empty = noNumbers(rows);
  return [
    `${rows.length} ${rows.length === 1 ? 'symbol' : 'symbols'}`,
    ...(heads ? [`${heads} ${heads === 1 ? 'section' : 'sections'}`] : []),
    ...(empty ? [`${empty} without numbers`] : []),
    ...(data.list.served != null ? [`${data.list.served} with quotes on the newest session`] : []),
  ].join(' · ');
}

/** The list a v2 address asks for: `?list=`, else the dashboard's first. */
export function listFrom(search: string): string {
  return new URLSearchParams(search).get('list') ?? '';
}
