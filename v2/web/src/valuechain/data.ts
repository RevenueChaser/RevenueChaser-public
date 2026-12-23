/** The Value Chain envelope as the screen reads it (plan v7 step 3): picker rows for the shared filters, the
 * filing facts v1 shows beside the focal company, and the graph part a ticker lives in. Pure. */
import type { Suggestion } from '../components/suggest';
import { matchTickers, pickerFoot, type TickerName } from '../components/tickers';
import type { FilterMeta, FilterRow } from '../screener/filters';
import type { Link } from './links';
import { graphPartKey } from './pack';

export type Company = {
  ticker: string;
  name: string;
  sector?: string;
  industry?: string;
  market_cap?: number | null;
  earnings_date?: number | string | null;
  form?: string | null;
  filed?: string | null;
  quality?: string | null;
  unnamed_customers?: number | null;
  index_set: number;
  gics_codes?: string[];
  gics?: string[];
  theme_ids: string[];
};

export type VcData = {
  as_of: string | null;
  companies: Company[];
  index_sets: string[][];
  theme_run: string | null;
  default_focal: string | null;
  graph_part_prefix: string;
  graph_shards: number;
};

export type Row = FilterRow & { company: Company };

/** The job strips the one pinned theme run from each id (`report.board_payload`); the catalogue keys keep it. */
export function fullThemeIds(ids: readonly string[], run: string | null): string[] {
  if (!run) return [...ids];
  return ids.map((id) => (id.startsWith(`${run}:`) ? id : `${run}:${id}`));
}

/** `vc-head` (#2094): v1's tiles, notes and run-dependent help sentences, and the filter meta with the themes. */
export type VcHead = {
  tiles: Array<{ value: string; label: string; detail: string; warn: boolean }>;
  notes: string[];
  help: { profile: string; fetch: string };
  filters: FilterMeta;
  /** The calls of the last sync, when it recorded them; a Refresh makes none and leaves it out. */
  provider_health?: unknown;
};

/** The part body (`{data: ...}`, as `fund-head`), or null for anything else: the screen then draws no head. */
export function headOf(part: unknown): VcHead | null {
  const d = (part as { data?: Partial<VcHead> } | null)?.data;
  if (!d || !Array.isArray(d.tiles) || !Array.isArray(d.notes) || !d.help || !d.filters) return null;
  return d as VcHead;
}

/** One picker row per company, in the envelope's order; `index_set` read through `index_sets`. */
export function rowsOf(data: VcData): Row[] {
  return data.companies.map((c) => ({
    ticker: c.ticker,
    name: c.name || c.ticker,
    index: data.index_sets[c.index_set] ?? [],
    market_cap: typeof c.market_cap === 'number' ? c.market_cap : null,
    gics: c.gics ?? (c.sector ? [c.sector, c.industry ?? '', ...(c.gics_codes ?? [])] : undefined),
    sector: c.sector,
    industry: c.industry,
    theme_ids: fullThemeIds(c.theme_ids ?? [], data.theme_run),
    earnings_date: c.earnings_date ?? null,
    rules: {},
    company: c,
  }));
}

/** The index filter's choices: every index a company is in, sorted (v1's meta lists them the same way). */
export function metaOf(data: VcData): FilterMeta {
  const all = new Set<string>();
  for (const set of data.index_sets) for (const name of set) all.add(name);
  return { indexes: [...all].sort(), earnings_mode: 'filter' };
}

/** v1 `options()`: the default company when it is in the list, else the first row. */
export function firstFocal(data: VcData, visible: readonly Row[]): string | null {
  if (data.default_focal && visible.some((r) => r.ticker === data.default_focal)) return data.default_focal;
  return visible[0]?.ticker ?? null;
}

/** v1's combobox lists this many names. */
export const PICKS = 100;

/** The row a ticker names, however its share class is written (BRK.B, BRK-B). */
export function rowOf<T extends TickerName>(rows: readonly T[], ticker: string): T | undefined {
  const key = (t: string) => t.trim().toUpperCase().replace(/[./]/g, '-');
  return rows.find((r) => key(r.ticker) === key(ticker));
}

/** v1's picker: the ranked names among the filtered ones, and in words what the list leaves out. An untouched box
 * (`typed` empty) lists every name, the open company first, so Enter keeps it. An exact ticker the list cannot hold
 * stands first and says why, so Enter never takes a name that only contains it (LMT, CLMT; #2677). Without the full
 * ticker list (`names` empty) nobody can say whether what is typed is another ticker (SPY, SYRE), so no row is picked. */
export function pickerList(
  visible: readonly Row[], rows: readonly Row[], names: readonly TickerName[], typed: string, focal: string | null,
  failed = false,
): { suggestions: Suggestion[]; foot: string[]; unpicked?: boolean } {
  const open = visible.filter((r) => r.ticker === focal);
  const found = typed === '' ? [...open, ...visible.filter((r) => r.ticker !== focal)] : matchTickers(visible, typed, Infinity);
  const suggestions = found.slice(0, PICKS).map((r) => ({ id: r.ticker, label: r.ticker, detail: r.name }));
  if (typed === '') return { suggestions, foot: pickerFoot(found.length, 0, PICKS) };
  const hidden = matchTickers(rows, typed, Infinity).length - found.length;
  if (rowOf(visible, typed) !== undefined) return { suggestions, foot: pickerFoot(found.length, hidden, PICKS) };
  const kept = rowOf(rows, typed);
  const away = kept ?? rowOf(names, typed);
  if (away === undefined) {
    const lines = pickerFoot(found.length, hidden, PICKS);
    if (names.length > 0) return { suggestions, foot: lines };
    const wait = failed ? 'The full ticker list did not load: choose a row, Enter takes none' : 'Loading the full ticker list…';
    return { suggestions, foot: [...lines, wait], unpicked: true };
  }
  const why = kept ? 'hidden by your filters' : 'not on this board';
  return {
    suggestions: [{ id: away.ticker, label: away.ticker, detail: `${away.name} · ${why}` }, ...suggestions],
    foot: pickerFoot(found.length + 1, kept ? hidden - 1 : hidden, PICKS),
  };
}

/** v1's "Last sync" (`report._friendly`): a sync time, not a market close; an empty store says so. */
export function syncText(asOf: string | null): string {
  if (!asOf) return 'no sync yet';
  const day = new Date(`${asOf.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(day.getTime())) return asOf;
  return day.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: '2-digit', year: 'numeric', timeZone: 'UTC' });
}

export function partKey(data: VcData, ticker: string): string {
  return graphPartKey(ticker, data.graph_part_prefix, data.graph_shards);
}

export type Graph = { links: Link[]; positions: Record<string, { x: number; y?: number }> };

/** A part's graph for `ticker`; a part or a ticker that is not there is a company with no links (v1's empty text). */
export function graphIn(part: unknown, ticker: string): Graph {
  const tickers = (part as { data?: { tickers?: Record<string, Graph> }; tickers?: Record<string, Graph> } | null) ?? {};
  const map = tickers.data?.tickers ?? tickers.tickers ?? {};
  const g = map[ticker.toUpperCase()];
  return g ? { links: g.links ?? [], positions: g.positions ?? {} } : { links: [], positions: {} };
}

/** v1's focal line: `form · filed DATE · text: ok`, or the warning chip's words when the item was not read whole. */
export function filingLine(c: Company | undefined): { text: string; warn: string | null } {
  if (c === undefined) return { text: '', warn: null };
  const q = c.quality || '';
  const head = c.form ? `${c.form} · filed ${c.filed ?? ''}` : '';
  if (q.split(';')[0] === 'ok') return { text: head ? `${head} · text: ok` : 'text: ok', warn: null };
  return { text: head, warn: q ? `text: ${q} — item not fully extracted` : null };
}

/** v1: "Also N unnamed customer(s): the filing does not name it/them." */
export function unnamedNote(c: Company | undefined): string {
  const n = c?.unnamed_customers || 0;
  if (!n) return '';
  return `Also ${n}${n === 1 ? ' unnamed customer: the filing does not name it.' : ' unnamed customers: the filing does not name them.'}`;
}

/** Which screen draws `?view=board&board=<key>`: a board with its own screen, else the generic screener. The
 * envelope still says `renderer: "generic"` for Value Chain (no job change in #1796), so the key decides. */
export function screenFor(search: string): 'valuechain' | 'comovement' | 'vix' | 'screener' {
  const board = new URLSearchParams(search).get('board');
  if (board === 'module_vix') return 'vix';
  if (board === 'module_comovement') return 'comovement';
  return board === 'module_value_chain' ? 'valuechain' : 'screener';
}
