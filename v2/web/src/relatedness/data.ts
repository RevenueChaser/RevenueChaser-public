/** The Relatedness board as the screen reads it (plan claude-coordinator `repos/revenuechaser/board_relatedness/plans/
 * 2026-12-23_2135_claude-a_v2-relatedness-board-plan.md`, sections 1 and 4). v1's page script
 * (`module_relatedness/report.py`) is the input; each rule of it stands here once. Pure. */
import type { ColumnSpec, PriceCell, Row as TableRow, Value } from '../board/envelope';
import { cellText } from '../components/table';
import { compareValues } from '../format/format';
import type { FilterMeta, FilterRow } from '../screener/filters';
import type { Sort } from '../state/url';
import { fnv1a32 } from '../valuechain/pack';

/** One company as the envelope writes it: a key at its common value is left out (`report._embed_companies`). */
export type Company = {
  ticker: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  market_cap?: number;
  earnings_date?: number | string;
  index_set: number;
  gics_codes?: string[];
  gics?: string[];
  stale?: boolean;
  also?: string[];
  /** Only when it is not the run's main writer. */
  writer?: string | null;
};
export type RelData = { companies: Company[]; index_sets: string[][]; writer: string | null; peers_shards: number };

export type Name = FilterRow & { also: string[]; stale: boolean; writer: string | null };

/** The part `rel-head` (`module_relatedness/v2_split.py`): what v1's page says around the rows. */
export type RelHead = {
  tiles: Array<{ key: string; label: string; value: string; lines: string[] }>;
  sync_text: string;
  sub: string;
  help: string;
  /** The run's main writer; a company of another one wears that one's name. */
  writer: string | null;
  visible_peers: number;
  /** The horizon, in days, `beyond_spy` is measured at. */
  beyond_h: number;
  filters: FilterMeta;
  provider_health?: unknown;
};

/** The part body, or null for anything else: the screen then says that the run is older than it. */
export function headOf(part: unknown): RelHead | null {
  const d = (part as { data?: Partial<RelHead> } | null)?.data;
  return d && Array.isArray(d.tiles) && typeof d.visible_peers === 'number' && d.filters ? (d as RelHead) : null;
}

/** v1 `expandCompanies`: the sparse rows back to full ones, in the board's order. */
export function namesOf(data: RelData): Name[] {
  return data.companies.map((c) => ({
    ticker: c.ticker,
    name: c.name || c.ticker,
    index: data.index_sets[c.index_set] ?? [],
    market_cap: c.market_cap ?? null,
    gics: c.gics ?? (c.gics_codes ? [c.sector ?? '', c.industry ?? '', ...c.gics_codes] : undefined),
    sector: c.sector ?? undefined,
    industry: c.industry ?? undefined,
    theme_ids: [],
    earnings_date: c.earnings_date ?? null,
    rules: {},
    also: c.also ?? [],
    stale: c.stale === true,
    writer: c.writer === undefined ? data.writer : c.writer,
  }));
}

/** v1's line under the focal name. */
export function classLine(n: Name): string {
  return [n.sector ?? '', ...(n.industry ? [n.industry] : []), ...(n.also.length ? [`also ${n.also.join(', ')}`] : [])].join(' · ');
}

export type Mark = { label: string; title: string };
export const STALE: Mark = { label: 'stale', title: 'Profiled under an older model/prompt; refreshes on the next run' };

/** v1's two badges of a company. "stale" on every company tells none apart, so the page says that once (`allStale`). */
export function marksOf(n: Name | undefined, main: string | null, everyStale: boolean): Mark[] {
  if (n === undefined) return [];
  const other = n.writer !== null && n.writer !== '' && n.writer !== main;
  return [
    ...(n.stale && !everyStale ? [STALE] : []),
    ...(other ? [{ label: n.writer?.split('/').pop() ?? '', title: `Profile written by ${n.writer}` }] : []),
  ];
}
export const allStale = (names: readonly Name[]) => names.length > 1 && names.every((n) => n.stale);

export type Peer = {
  peer: string;
  name?: string | null;
  score: number | null;
  percentile: number | null;
  n_shared?: number | null;
  shared?: string[] | null;
  move?: Record<string, number | null> | null;
  beyond_spy?: number | null;
};

/** The part a company's peers are in: `peers-` and its shard in three hex digits (`report.peers_part_key`). */
export const partKey = (ticker: string, shards: number) => `peers-${(fnv1a32(ticker) % shards).toString(16).padStart(3, '0')}`;

/** A company's peers from its part; none in the part, or no part at all (404), is a company without peers. */
export function peersIn(part: unknown, ticker: string): Peer[] {
  return (part as { data?: { tickers?: Record<string, { peers?: Peer[] }> } } | null)?.data?.tickers?.[ticker]?.peers ?? [];
}

export const HORIZONS = ['1', '3', '5', '10'];
/** v1's order: the score, highest first. */
export const BY_SCORE: Sort = { key: 'score', direction: 'desc' };

export function columnsOf(beyond: number): ColumnSpec[] {
  const two = { kind: 'number', precision: 2 } as const;
  return [
    { key: 'peer', label: 'Company', kind: 'text' },
    { key: 'score', label: 'Score', ...two },
    { key: 'percentile', label: 'Percentile', kind: 'number', precision: 1 },
    { key: 'n_shared', label: 'Shared', kind: 'number' },
    ...HORIZONS.map((h) => ({ key: `d${h}`, label: `${h}d`, ...two })),
    { key: 'beyond', label: `Beyond SPY ${beyond}d`, ...two },
  ];
}

/** v1 cuts a figure with `toFixed`, which takes 0.175 to 0.17; the table's own form rounds it to 0.18. */
export const figureText = (column: ColumnSpec, value: Value | PriceCell): string =>
  typeof value === 'number' && column.precision === 2 ? value.toFixed(2) : cellText(column, value);

const figure = (v: unknown): Value => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** The peers as table rows in the order asked for, the first `limit` of them. The whole list is sorted, so the fold
 * keeps the highest ones; without a sort it is the stored order. */
export function peerRows(peers: readonly Peer[], sort: Sort, limit: number): TableRow[] {
  const rows = peers.map((p): TableRow => ({
    id: p.peer,
    symbol: p.peer,
    cells: {
      peer: p.name ? `${p.peer} — ${p.name}` : p.peer,
      score: figure(p.score) ?? 0,
      percentile: figure(p.percentile),
      n_shared: figure(p.n_shared),
      ...Object.fromEntries(HORIZONS.map((h) => [`d${h}`, figure(p.move?.[h])])),
      // v1 writes it at the end of the move line, so without a move there is none.
      beyond: HORIZONS.some((h) => figure(p.move?.[h]) !== null) ? figure(p.beyond_spy) : null,
    },
  }));
  return rows.sort((a, b) => compareValues(a.cells[sort.key] as Value, b.cells[sort.key] as Value, sort.direction)).slice(0, limit);
}

/** v1's button under the fold. */
export const moreText = (all: number, shown: number) => `Show all ${all} related companies (${all - shown} more)`;

/** The address keeps the company and the open fold beside the sort (`state/url.ts`). */
export function viewFrom(search: string): { focal: string | null; all: boolean } {
  const q = new URLSearchParams(search);
  return { focal: q.get('focal') || null, all: q.get('all') === '1' };
}
export function searchWith(search: string, to: { focal: string | null; all: boolean }): string {
  const q = new URLSearchParams(search);
  if (to.focal) q.set('focal', to.focal);
  else q.delete('focal');
  if (to.all) q.set('all', '1');
  else q.delete('all');
  return `?${q}`;
}
