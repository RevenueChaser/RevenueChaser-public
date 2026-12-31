/** The SEC 13F board as the screen reads it (claude-coordinator `repos/revenuechaser/board_sec_13f/plans/2026-12-23_2240_
 * claude-a_v2-sec-13f-board-plan.md`, sections 3 and 4). v1's page script (`module_sec_13f/report.py`) is the input; each
 * rule of it stands here once. Every number on the screen is the server's own text. Pure. */
import type { ChartBody, ColumnSpec, Row as TableRow, Value } from '../board/envelope';
import { compareValues } from '../format/format';
import type { FilterMeta, FilterRow } from '../screener/filters';
import type { Sort } from '../state/url';
import { fnv1a32 } from '../valuechain/pack';

/** Rows column by column (`module_sec_13f/v2_split.pack`): the envelope's first ones and each `ix-<nnn>` part. */
export type Pack = {
  start: number;
  ticker: string[];
  name: string[];
  sectors: string[];
  sector: number[];
  /** The place in `head.quarters` of the quarter a row's snapshot is of. */
  last: Array<number | null>;
  mark: number[];
  /** Per column the rows whose total stands on lines the build corrected (#3167); none in a run from before. */
  fixed?: Record<string, number[]>;
  /** `[texts, sort values, tones]`, no tones where every one is `zero`. */
  cells: Record<string, [string[], Array<number | null>, string[]?]>;
  index: string[][];
  market_cap: Array<number | null>;
  gics_paths: string[][];
  gics: Array<number | null>;
  theme_ids: string[][];
  filter_name: Record<string, string>;
};

export type Quarter = { key: string; label: string; arriving: boolean };
export type Head = {
  head_version: number;
  sub: string;
  status: Array<{ state: string; text: string }>;
  notices: string[];
  help: string;
  legend: string[];
  quarters: Quarter[];
  arriving_mark: string;
  default_sort: string;
  stats: Array<{ key: string; label: string; table: boolean }>;
  filters: FilterMeta & { explain?: Record<string, string> };
  source: string;
  stamp: string | null;
  provider_health?: unknown;
  types: Array<{ tag: string; label: string; filers: number | null }>;
  defaults: { filer: string; etf: string; type: string };
};
export type BoardData = {
  head: Head;
  row_count: number;
  empty_count: number;
  first: Pack;
  parts: { index: { prefix: string; count: number; rows: number }; detail: { prefix: string; buckets: number; cols: string[] } };
};
export type Envelope = { run_id: string; data_asof: string | null; data: BoardData };

/** False for a run from before this screen, which held other rows and no head. */
export const isBoard = (data: unknown): data is BoardData =>
  Array.isArray((data as Partial<BoardData> | null)?.head?.quarters) && (data as Partial<BoardData>).first !== undefined;

/* ── the rows ──────────────────────────────────────────────────────────── */
/** One row: what the filters read, and where its cells are. `shown` is the name v1 draws; `name` the one it searches. */
export type Line = FilterRow & { shown: string; sectorName: string; last: number | null; mark: boolean; empty: boolean; pack: Pack; at: number };

const known = new WeakMap<Pack, Line[]>();
export function linesOf(pack: Pack): Line[] {
  const before = known.get(pack);
  if (before !== undefined) return before;
  const marks = new Set(pack.mark);
  const shares = Object.keys(pack.cells).filter((k) => k.startsWith('sh_'));
  const lines = pack.ticker.map((ticker, at): Line => ({
    ticker,
    shown: pack.name[at],
    name: pack.filter_name[at] ?? pack.name[at],
    sectorName: pack.sectors[pack.sector[at]] ?? '',
    index: pack.index[at],
    market_cap: pack.market_cap[at],
    gics: pack.gics[at] === null ? undefined : pack.gics_paths[pack.gics[at] as number],
    theme_ids: pack.theme_ids[at],
    earnings_date: null,
    rules: {},
    last: pack.last[at],
    mark: marks.has(at),
    // v1 `isEmptyRow`: no 13F shares in any quarter shown.
    empty: !shares.some((k) => pack.cells[k][1][at]),
    pack,
    at,
  }));
  known.set(pack, lines);
  return lines;
}

export type Drawn = { text: string; value: number | null; tone: string };
export function cellOf(line: Line, key: string): Drawn {
  const [texts, values, tones] = line.pack.cells[key] ?? [[], []];
  return { text: texts[line.at] ?? '—', value: values[line.at] ?? null, tone: tones?.[line.at] ?? 'zero' };
}

/** Whether 5% or more of the number stands on lines the build corrected (`report.CORRECTED_MARK`). */
export const isFixed = (line: Line, key: string) => line.pack.fixed?.[key]?.includes(line.at) ?? false;

/** The place of the newest quarter that is not still arriving; -1 without one. */
export const newestSettled = (quarters: readonly Quarter[]) => quarters.map((q) => q.arriving).lastIndexOf(false);

/** One table, one period (contract §11): the quarter a row's snapshot is of, where it is older than the newest settled one.
 * Such a figure is drawn muted with its quarter, and sorts as missing. */
export const olderPeriod = (line: Line, newest: number): number | null => (line.last !== null && line.last < newest ? line.last : null);

const isQuarterKey = (key: string) => key.startsWith('sh_') || key.startsWith('ch_');

export function valueOf(line: Line, key: string, newest: number): Value {
  if (key === 'ticker') return line.ticker;
  if (key === 'sector') return line.sectorName || null;
  if (!isQuarterKey(key) && olderPeriod(line, newest) !== null) return null;
  return cellOf(line, key).value;
}

/** v1's order: the newest settled quarter's shares, the most first. The server sends the rows in it. */
export const boardOrder = (head: Head): Sort => ({ key: head.default_sort, direction: 'desc' });
export const sameSort = (a: Sort, b: Sort) => a.key === b.key && a.direction === b.direction;

export function ordered(lines: readonly Line[], sort: Sort, head: Head): Line[] {
  if (sameSort(sort, boardOrder(head))) return [...lines];
  const newest = newestSettled(head.quarters);
  // Each value once: 25,000 rows ask for it some 30 times each while they are ordered.
  const values = new Map(lines.map((l) => [l, valueOf(l, sort.key, newest)]));
  return [...lines].sort((a, b) => compareValues(values.get(a) ?? null, values.get(b) ?? null, sort.direction));
}

/** Seven quarters fit beside the sector; with two still arriving there are eight, and the sector stands under the name. */
const sectorUnderName = (head: Head) => head.quarters.length > 7;

/** The columns; beside an open detail the sector and the snapshot give way, because the detail shows both. */
export function columnsOf(head: Head, beside: boolean): ColumnSpec[] {
  const mark = (q: Quarter) => q.label + (q.arriving ? head.arriving_mark : '');
  return [
    { key: 'ticker', label: 'Ticker', kind: 'text', detailKey: 'name', ...(!beside && sectorUnderName(head) ? { subSort: { key: 'sector', label: 'Sector', about: 'Sector' } } : {}) },
    ...(beside || sectorUnderName(head) ? [] : [{ key: 'sector', label: 'Sector', kind: 'text' } as const]),
    ...head.quarters.map((q, i): ColumnSpec => ({
      key: `sh_${q.key}`,
      label: mark(q),
      kind: 'number',
      // The first quarter shown has none before it to compare with.
      ...(i > 0 ? { subSort: { key: `ch_${q.key}`, label: 'Δ%', about: `${mark(q)} Δ%` } } : {}),
    })),
    ...(beside ? [] : head.stats.filter((s) => s.table).map((s): ColumnSpec => ({ key: s.key, label: s.label, kind: 'number' }))),
  ];
}
/** A sort key of an address or a saved view that this run still has; a quarter leaves the board as new ones come. */
export const canSort = (head: Head, key: string) => columnsOf(head, false).some((c) => c.key === key || c.subSort?.key === key);

export function tableRow(line: Line, head: Head): TableRow {
  const newest = newestSettled(head.quarters);
  const under = sectorUnderName(head) && line.sectorName !== '' ? `${line.shown} · ${line.sectorName}` : line.shown;
  const cells: Record<string, Value> = { ticker: line.ticker, name: under, sector: line.sectorName || null };
  for (const key of Object.keys(line.pack.cells)) cells[key] = valueOf(line, key, newest);
  return { id: line.ticker, symbol: line.ticker, cells };
}

/** v1's paging. */
export const PAGE = 100;
const count = (n: number) => n.toLocaleString('en-US');
export const moreText = (left: number) => `Show ${Math.min(PAGE, left)} more (${count(left)} left)`;
export const emptiesText = (showing: boolean, n: number) => (showing ? 'Hide rows with no 13F shares' : `Show ${count(n)} rows with no 13F shares`);

/* ── one row's detail ──────────────────────────────────────────────────── */
export type Cell = [text: string, value: number | null, tone: string, title?: string];
/** v1's payload row in full: ticker, name, sector, cells, breaks, whether it wears the mark. */
export type FullRow = [string, string, string, Cell[], Array<[quarter: string, lines: Array<[string, string[]]>]>, boolean];
export type Series = { labels: string[]; shares: number[]; price: Array<number | null> | null; value: Array<number | null>; holders: number[] };
/** One marked quarter's corrected lines, in the server's words: `[filer, as filed, "shares" or "value", as used]`. */
export type Corrected = { title: string; note: string; rows: Array<[filer: string, filed: string, of: string, used: string]> };
export type Detail = { row: FullRow; series: Series; corrected?: Corrected[] };

export const detailKey = (ticker: string, { prefix, buckets }: BoardData['parts']['detail']) =>
  `${prefix}${(fnv1a32(ticker) % buckets).toString(16).padStart(3, '0')}`;

export function detailIn(part: unknown, ticker: string): Detail | null {
  const d = (part as { data?: { rows?: Record<string, FullRow>; series?: Record<string, Series>; corrected?: Record<string, Corrected[]> } } | null)?.data;
  const row = d?.rows?.[ticker];
  const series = d?.series?.[ticker];
  return row === undefined || series === undefined ? null : { row, series, corrected: d?.corrected?.[ticker] ?? [] };
}

export type Stat = { key: string; label: string; text: string; tone: string; note: string };
/** The snapshot figures with v1's hover notes. What every note opens with, the quarter, is said once (`period`). */
export function statsOf(detail: Detail, cols: readonly string[], head: Head): { period: string; stats: Stat[] } {
  const cell = (key: string) => detail.row[3][cols.indexOf(key)];
  const period = head.stats.map((s) => /^as of [^;]+/.exec(cell(s.key)?.[3] ?? '')?.[0]).find((p) => p !== undefined) ?? '';
  return {
    period,
    stats: head.stats
      .filter((s) => cell(s.key) !== undefined)
      .map((s) => {
        const [text, , tone, title = ''] = cell(s.key);
        return { key: s.key, label: s.label, text, tone, note: period !== '' && title.startsWith(period) ? title.slice(period.length).replace(/^; /, '') : title };
      }),
  };
}

export type QuarterLine = { label: string; shares: string; change: string; tone: string };
/** The quarters shown, newest first, each with v1's hover: the exact count, and the one filed before a split. */
export function quarterLines(detail: Detail, cols: readonly string[], head: Head): QuarterLine[] {
  const cell = (key: string) => detail.row[3][cols.indexOf(key)];
  return [...head.quarters].reverse().map((q) => {
    const shares = cell(`sh_${q.key}`);
    const change = cell(`ch_${q.key}`);
    return { label: q.label + (q.arriving ? head.arriving_mark : ''), shares: shares?.[3] ?? shares?.[0] ?? '—', change: change?.[0] ?? '', tone: change?.[2] ?? 'zero' };
  });
}

/* ── the charts ────────────────────────────────────────────────────────── */
export type Panel = { title: string; body: ChartBody };

/** A quarter still arriving is a part of itself: its label wears the mark, the holders' line goes on dashed into it, and
 * the method line says so (v1's hatched bar and note). A price is not filed by anyone, so it stays one line. */
function panel(series: Series, mark: string, title: string, name: string, values: Array<number | null>, how: { bars: boolean; filed?: boolean; decimals?: number; method: string }): Panel {
  const arriving = series.labels.map((l) => l.endsWith(mark));
  const from = arriving.indexOf(true);
  const names = series.labels.filter((_, i) => arriving[i]).map((l) => l.slice(0, -mark.length));
  const filed = how.filed ?? true;
  const late = filed && names.length > 0 ? ` ${mark} ${names.join(', ')} still arriving: filed so far, not a drop.` : '';
  const split = filed && !how.bars && from > 0;
  // The legend shows the last bar's number, and that bar is not the whole of its quarter yet.
  const soFar = filed && how.bars && arriving[arriving.length - 1] ? `${name} (filed so far)` : name;
  return {
    title,
    body: {
      kind: 'chart',
      xKind: 'value',
      yLabel: '',
      mark: how.bars ? 'bars' : 'line',
      t: series.labels.map((_, i) => i),
      categories: series.labels.map((l) => l.replace(/^20(\d\d) /, '$1 ')),
      series: split
        ? [
            { name, c: values.map((v, i) => (i < from ? v : null)) },
            { name: `${name} (filed so far)`, partialFrom: from, c: values.map((v, i) => (i >= from - 1 ? v : null)) },
          ]
        : [{ name: soFar, c: values }],
      method: how.method + late,
      compactTicks: true,
      legend: 'last',
      decimals: how.decimals ?? 0,
    },
  };
}

/** v1's four panels, one y-axis each; the rail draws the shares and the holders. */
export function panelsOf(ticker: string, s: Series, mark: string): Panel[] {
  return [
    panel(s, mark, `${ticker} — 13F shares (today's share basis)`, 'Shares', s.shares, { bars: true, method: "Shares held by every 13F filer, each quarter on today's share basis." }),
    ...(s.price === null ? [] : [panel(s, mark, 'Close (same basis)', 'Price', s.price, { bars: false, filed: false, decimals: 2, method: "The close at the quarter's end, on the same share basis." })]),
    panel(s, mark, 'Market value held ($)', 'Value ($)', s.value, { bars: true, method: 'The value the filers reported.' }),
    panel(s, mark, 'Holders', 'Holders', s.holders, { bars: false, method: 'Filers that reported the name.' }),
  ];
}

/* ── v1's number forms of the row extras (`report.EXTRAS_JS`) ──────────── */
export function money(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—';
  const a = Math.abs(v);
  if (a >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (a >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  return a >= 1e6 ? `$${(v / 1e6).toFixed(0)}M` : `$${(v / 1e3).toFixed(0)}K`;
}
export function shares(v: number | null | undefined): string {
  if (!v) return '';
  const a = Math.abs(v);
  return `${a >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : a >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : String(Math.round(v))} sh`;
}
export function quarterOf(iso: string | null | undefined): string {
  return iso ? `${iso.slice(0, 4)} Q${Math.ceil(Number(iso.slice(5, 7)) / 3)}` : '';
}

/* ── staleness ─────────────────────────────────────────────────────────── */
export type Live = { stamp: string | null; drawing: boolean };
/** v1 draws itself again after a build or on a new day; v2 says so and leaves the press to the reader. */
export function staleText(head: Head, live: Live | null): string | null {
  if (live === null || live.stamp === null || live.stamp === head.stamp) return null;
  return head.stamp === null
    ? 'It is not known of which ownership build these rows are. REFRESH redraws this page (about 5 minutes).'
    : 'A newer ownership build (or a new day) is in the store. REFRESH redraws this page (about 5 minutes).';
}
