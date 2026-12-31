/** The generic screener's data side: a board's `layout` plus its envelope `data` become table rows, in the worker.
 *
 * Shared by every screener board: what one board adds to a row comes in as its kit (`kit.ts`; `boards.ts` has them by
 * board), so nothing here names a board, a rule or a list of one (Swing plan F16; `seam.test.ts` holds it). The
 * formatters are v1's own (`report.py`: `usd`, `fmtPct`). One change from v1, on purpose: a missing
 * value shows "—" (contract §11) where v1 printed "N/A".
 */
import type { ColumnSpec, Layout, PanelSpec, PriceCell, Row, TableBody, Value } from '../board/envelope';
import { isMissing, MISSING } from '../format/format';
import type { FilterRow } from './filters';
import type { DataKit, Payload, WideColumn } from './kit';

/** v1 `usd`: `$` and `B` with two decimals, `M` / `K` with one, whole dollars below. A trillion
 * is `$4.43T`, not v1's `$4430.00B`. `symbol` is another
 * currency's (the Countries table's `money`). */
export function usd(v: number, symbol = '$'): string {
  const a = Math.abs(v);
  const s = `${v < 0 ? '-' : ''}${symbol}`;
  if (a >= 1e12) return `${s}${(a / 1e12).toFixed(2)}T`;
  if (a >= 1e9) return `${s}${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${s}${(a / 1e6).toFixed(1)}M`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(1)}K`;
  return `${s}${Math.round(a)}`;
}

/** v1 `fmtPct`: a fraction as a percentage with one decimal, no sign. */
export function fmtPct(v: number): string {
  return `${(v * 100).toFixed(1)}%`;
}

/** v1 `pts` (Turnaround's Ro40 change): signed, one decimal; a fall too small to print is "0.0", not "-0.0". */
export function pts(v: number): string {
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)}`.replace(/^-0\.0$/, '0.0');
}

/** v1 `priceMoves` (D2) for a move already in percent: `+` from zero up, one decimal as `fmtPct`; missing is "—" in its place. */
export function move(v: number | null): string {
  return v === null ? MISSING : `${pts(v)}%`;
}

/** A cell's string on a screener, in v1's number forms; a missing value is "—" in its place
 * (FU12; contract §11 "Same order, same place"), where v1 printed "N/A". */
export function screenerText(column: ColumnSpec, value: Value | PriceCell): string {
  if (typeof value === 'object' && value !== null) return '';
  if (isMissing(value)) return MISSING;
  if (typeof value !== 'number') return String(value);
  switch (column.kind) {
    case 'currency':
      return usd(value);
    case 'percent':
      return fmtPct(value);
    case 'number':
      return value.toFixed(column.precision ?? 0);
    default:
      return String(value);
  }
}

/** The Sector column a board adds at 1884 px (W8; at 1187 the sector is in the detail rail). */
export const SECTOR_COLUMN: ColumnSpec = { key: 'sector', label: 'Sector', kind: 'text' };
/** W8: when wide, the kit's `extra` columns take their places, each only where the table has no such column yet and has
 * the one it follows. */
export function columnsAt(columns: ColumnSpec[], wide: boolean, extra: readonly WideColumn[] = [SECTOR_COLUMN]): ColumnSpec[] {
  const added = wide && columns.length > 0 ? extra.filter((x) => !columns.some((c) => c.key === x.key) && (x.after === undefined || columns.some((c) => c.key === x.after))) : [];
  if (added.length === 0) return columns;
  const home = (x: WideColumn) => x.after ?? columns[0].key;
  return columns.flatMap((c) => [c, ...added.filter((x) => home(x) === c.key).map(({ after: _after, ...column }) => column)]);
}

/** The table's columns, with the second lines the rows carry and the board's full headings. */
export function columnsFor(body: TableBody, { detail, names = {} }: Pick<DataKit, 'detail' | 'names'>): ColumnSpec[] {
  return body.columns.map((c) => ({ ...c, label: names[c.key] ?? c.label, ...(c.detailKey === undefined && detail[c.key] ? { detailKey: detail[c.key] } : {}) }));
}

export function value(v: unknown): Value {
  if (typeof v === 'boolean') return v ? '✓' : '—'; // v1 `yn`: a no is a value, not a missing one
  if (typeof v === 'number' || typeof v === 'string') return v;
  return null;
}

export function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

/** Payload rows → table rows, one cell per column key; anything missing is `null`. */
export function rowsFor(body: TableBody, data: unknown, nowMs: number, kit: DataKit, from = body.rowsFrom): Row[] {
  const list = from === undefined ? null : (data as Payload | null)?.[from];
  if (!Array.isArray(list)) return body.rows;
  const pool = Object.values(kit.pools).includes(from ?? '');
  const [day, week] = kit.moves;
  return (list as Payload[]).map((c, index) => {
    const cells: Row['cells'] = {};
    for (const column of body.columns) {
      const v = c[column.key];
      if (column.kind === 'price') {
        // The stack prints 1D and 1W as percentages; the payload holds them as fractions (v1 `priceMoves`).
        const d1 = num(c[day]);
        const w1 = num(c[week]);
        cells[column.key] = { price: num(v), d1: d1 === null ? null : d1 * 100, w1: w1 === null ? null : w1 * 100 };
      } else {
        cells[column.key] = value(v);
      }
      if (column.detailKey !== undefined) cells[column.detailKey] = value(c[column.detailKey]);
    }
    if (!('sector' in cells)) cells.sector = value(c.sector); // W8's 1884 px column reads it
    Object.assign(cells, kit.rowCells(c, cells, from, nowMs));
    const partial = kit.marks.filter(([flag, key]) => c[flag] && key in cells).map(([, key]) => key);
    const ticker = typeof c.ticker === 'string' ? c.ticker : null;
    return {
      id: ticker ?? `row-${index}`,
      symbol: ticker ?? undefined,
      cells,
      ...(partial.length ? { partial } : {}),
      ...(pool ? { muted: true } : {}),
    };
  });
}

export function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
}

/** Each table row's filter fields, by the row's id (`rowsFor`'s: the ticker, else `row-<n>`). */
export function factsFor(body: TableBody, data: unknown, factOf: DataKit['factOf']): Record<string, FilterRow> {
  const list = body.rowsFrom === undefined ? null : (data as Payload | null)?.[body.rowsFrom];
  const out: Record<string, FilterRow> = {};
  if (Array.isArray(list))
    (list as Payload[]).forEach((c, index) => {
      out[typeof c.ticker === 'string' ? c.ticker : `row-${index}`] = factOf(c);
    });
  return out;
}

export type ScreenerView = {
  title: string;
  scope: string;
  source: string;
  /** The head part's key: the filter meta and the scanned universe's size. */
  head?: string;
  panels: PanelSpec[];
  /** Per table panel id, its rows' filter fields by row id. */
  facts: Record<string, Record<string, FilterRow>>;
  /** Per table panel id, what the detail rail reads of each row (W14), by row id. */
  rails: Record<string, Record<string, Payload>>;
  /** Per table panel id, the muted pool rows (W16). */
  pools: Record<string, Row[]>;
};

/** A column whose cells carry a W17 mark gets a `*` in its header. */
function starred(columns: ColumnSpec[], rows: Row[]): ColumnSpec[] {
  const marked = new Set(rows.flatMap((r) => r.partial ?? []));
  return columns.map((c) => (marked.has(c.key) ? { ...c, label: `${c.label} *` } : c));
}

/** The envelope version this page reads (`board/envelope.ts`); the APK refuses any other in `parseScreener`. */
export const SCHEMA_VERSION = 1;

/** Why an envelope must not be drawn, as the did-not-load detail; null when its version is the one this page reads. */
export function versionProblem(envelope: { schema_version?: unknown }, board: string): string | null {
  if (envelope.schema_version === SCHEMA_VERSION) return null;
  return `${board} sent envelope schema_version ${String(envelope.schema_version)}; this page reads ${SCHEMA_VERSION}`;
}

/** The worker's `select` for a screener board: the layout's table panels with their rows filled in. */
export function selectScreener(envelope: { layout?: Layout | null; data?: unknown }, nowMs: number, kit: DataKit): ScreenerView | null {
  const layout = envelope.layout;
  if (!layout) return null;
  const data = kit.unpack === undefined ? envelope.data : kit.unpack(envelope.data);
  const facts: ScreenerView['facts'] = {};
  const rails: ScreenerView['rails'] = {};
  const pools: ScreenerView['pools'] = {};
  const panels = layout.panels.map((panel) => {
    if (panel.body.kind !== 'table') return panel;
    const body = { ...panel.body, columns: columnsFor(panel.body, kit) };
    const rows = rowsFor(body, data, nowMs, kit);
    facts[panel.id] = factsFor(panel.body, data, kit.factOf);
    const poolKey = kit.pools[body.rowsFrom ?? ''];
    if (poolKey !== undefined) pools[panel.id] = rowsFor(body, data, nowMs, kit, poolKey);
    rails[panel.id] = {};
    // A pool row opens the rail too (W16), so its payload row is read as the list's are.
    const lists: Array<[string | undefined, Row[]]> = [[body.rowsFrom, rows], ...(poolKey !== undefined ? [[poolKey, pools[panel.id]] as [string, Row[]]] : [])];
    for (const [from, drawn] of lists) {
      const list = (data as Payload | null)?.[from ?? ''];
      if (Array.isArray(list))
        (list as Payload[]).forEach((c, index) => {
          rails[panel.id][drawn[index]?.id ?? `row-${index}`] = Object.fromEntries(kit.railKeys.filter((k) => k in c).map((k) => [k, c[k]]));
        });
    }
    return { ...panel, body: { ...body, columns: starred(body.columns, rows), rows } };
  });
  return { title: layout.title, scope: layout.scope, source: layout.source, head: layout.head, panels, facts, rails, pools };
}

