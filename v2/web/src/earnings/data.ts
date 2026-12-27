/** Earnings Radar as v2 draws it: what `/api/earnings/v2` answers (`module_earnings_radar/v2_split.py`, v1's written page
 * as data), and which columns, rows and order a choice shows. The words and figures are v1's; `v1.test.ts` runs v1's own
 * page script beside them. Pure. */
import type { ColumnSpec, Row as TableRow } from '../board/envelope';
import { compareValues } from '../format/format';
import { passAll, without, type FilterMeta, type FilterRow, type FilterState, type RuleChips } from '../screener/filters';
import type { Sort } from '../state/url';

export type Tone = 'pos' | 'neg' | 'amber' | 'sky' | 'muted';
export type Said = { t: string; tone?: Tone; tip?: string };
/** `cut`: the EPS numbers change basis between the quarter before and this one. `nofile`: no SEC filing near the result's day. */
export type Chip = Said & { cut?: boolean; nofile?: boolean };
export type Level = { key: string; kind: 'put' | 'magnet' | 'spot' | 'flip' | 'call'; name: string; strike: string; tip: string; tick: number; at: number };
/** A cell in v1's words, with the parts v1 draws. */
export type Cell = Said & {
  sub?: string;
  badge?: boolean;
  marks?: Said[];
  fill?: number;
  pips?: number;
  of?: number;
  lit?: Tone;
  bars?: Array<Said & { h: number }>;
  chips?: Chip[];
  tag?: string;
  line?: { points: Array<[number, number]>; base: number; from: string; now: string; at: string; to: string };
  levels?: Level[];
};
export type Quarter = {
  q: string;
  date: string;
  implied: number | null;
  actual: number | null;
  eps_actual: number | null;
  eps_est: number | null;
  revenue_actual: number | null;
  revenue_est: number | null;
  words: { eps: string; est: string; surprise: string; actual: string; implied: string; revenue: string };
};
export type Figures = { move: Array<[string, string]>; eps: Array<[string, string]>; revenue: Array<[string, string]> };
export type Card = {
  tiles: Array<{ label: string; value: string; tone: Tone; note: string }>;
  rules: Array<{ rule: string; role: string; tone: '' | 'pos' | 'neg'; why: string }>;
  radar: Array<{ label: string; v: number }>;
  structure: Array<{ k: string; v: string; tone?: Tone }>;
  quarters: Quarter[];
  /** By the number of quarters shown; empty with no quarter. */
  figures: Record<Window, Figures>;
  /** Why stored revenue is held back; absent where it is shown or none is stored. */
  noRevenue?: string;
};
export type Name = { ticker: string; name: string; session: string; passes: string[]; sort: Record<string, number | string>; cells: Record<string, Cell>; card: Card };
export type Part = { t: string; tone?: Tone; strong?: boolean };
export type Block = { kind: 'head'; text: string } | { kind: 'note'; lines: string[] } | { kind: 'table'; head: string[]; rows: string[][] };
export type Column = { id: string; label: string; group: string; sort: string; tip: string };
type Common = { message: string; hint: string; last_sync: string; asof: string | null };
/** The page of the last run; `empty` is a run with no event or no card, and then it may have no boxes either. */
export type Page = Common & {
  state: 'page' | 'empty';
  sub?: string;
  notices?: string[];
  help?: string;
  gates?: Part[][];
  columns?: Column[];
  groups?: Record<string, string>;
  views?: Array<{ key: string; name: string; columns: string[] }>;
  chips?: Array<{ key: string; label: string }>;
  /** `closed`: v1 opens the page with this section folded. */
  sections?: Array<{ title: string; count: string; rows: Name[]; closed?: boolean }>;
  folds?: Array<{ title: string; blocks: Block[] }>;
  kit?: { rows: Array<Partial<FilterRow> & { ticker: string; name: string }>; meta: FilterMeta };
};
export type Answer = Page | (Common & { state: 'none' | 'old' });

/** The narrowest scale a GEX profile is drawn on (the table's), and what one character of a strike takes there, in pixels. */
const SCALE = 214;
const CHARACTER = 6.5;

/** Where each level's words stand on the scale, in percent: over its own tick, moved only as far as its neighbours' words need.
 * v1 keeps them 16 % apart whatever they say, and there "277.50" and "281.00" run together (#2852). */
export function placed(levels: readonly Level[]): number[] {
  const order = levels.map((_, i) => i).sort((a, b) => levels[a].tick - levels[b].tick);
  const wide = ({ strike, name }: Level) => CHARACTER * Math.max(...[strike, ...name.split(' ')].map((w) => w.length));
  const gaps = order.slice(1).map((n, k) => (((wide(levels[n]) + wide(levels[order[k]])) / 2 + 4) / SCALE) * 100);
  const room = Math.min(1, 100 / gaps.reduce((a, b) => a + b, 1));
  const at = order.map((n) => levels[n].tick);
  for (let k = 1; k < at.length; k++) at[k] = Math.max(at[k], at[k - 1] + gaps[k - 1] * room);
  for (let k = at.length - 1; k >= 0; k--) at[k] = Math.min(at[k], k === at.length - 1 ? 100 : at[k + 1] - gaps[k] * room);
  return levels.map((_, i) => at[order.indexOf(i)]);
}

/* ── what is picked ───────────────────────────────────────────────────── */
export const TABS = ['scan', 'earnings', 'gex', 'full'] as const;
export type Tab = (typeof TABS)[number];
/** v1's Full table is over twice as wide as the page, so its columns stand in three sets, by v1's own column groups. */
export const SETS = [
  { key: 'decision', name: 'Identity & Decision', groups: ['identity', 'decision'] },
  { key: 'earnings', name: 'Earnings Setup & Hunter', groups: ['earnings', 'hunter'] },
  { key: 'gex', name: 'GEX & Liquidity', groups: ['gex'] },
] as const;
export type SetKey = (typeof SETS)[number]['key'];
export type Window = '4' | '8';
export type Place = { tab: Tab; page: SetKey; window: Window };
export const HOME: Place = { tab: 'scan', page: 'decision', window: '8' };
export function placeFrom(get: (key: string) => unknown): Place {
  const one = <T extends string>(key: keyof Place, all: readonly T[], home: T): T => all.find((v) => v === get(key)) ?? home;
  return { tab: one('tab', TABS, HOME.tab), page: one('page', SETS.map((s) => s.key), HOME.page), window: one('window', ['4', '8'] as const, HOME.window) };
}

/** v1's five chips over the table; what each keeps is worked out with the page (`passes`). */
export const CHIPS: RuleChips = {
  label: 'Show',
  chips: [
    { key: 'score6', label: 'Score ≥ 6' },
    { key: 'accel', label: 'Accelerating' },
    { key: 'bull', label: 'Bullish lean' },
    { key: 'liq', label: 'Liquid' },
    { key: 'wl', label: 'Watchlist' },
  ],
  about: '',
};

/* ── columns ──────────────────────────────────────────────────────────── */
/** What stays in the table beside an open name: its own part lists every column. */
const BESIDE = ['ticker', 'price', 'bias', 'action'];
/** The columns a choice shows. The name stands under its ticker, so it is no column of its own. */
export function idsOf(d: Page, { tab, page }: Place): string[] {
  const all = d.columns ?? [];
  const inView = d.views?.find((v) => v.key === tab)?.columns ?? [];
  const set = SETS.find((s) => s.key === page) as (typeof SETS)[number];
  const ids = tab === 'full' ? ['ticker', 'price', ...all.filter((c) => (set.groups as readonly string[]).includes(c.group)).map((c) => c.id)] : inView;
  return [...new Set(ids)].filter((id) => id !== 'name' && all.some((c) => c.id === id));
}
/** The report's day and session, the last day to trade before it (v1's Trade By), and v1's words on both: why the day is not
 * the calendar's (#2830), and how the last day is counted. */
export const reportOf = ({ cells: { datetime, tradeBy } }: Name) => {
  const by = `trade by ${tradeBy.t}`;
  return { day: datetime.t, by, tip: [datetime.tip, `${by}.`, tradeBy.tip].filter(Boolean).join(' ') };
};
export function columnsOf(d: Page, place: Place, hidden: readonly string[], beside: boolean): ColumnSpec[] {
  const shown = beside ? BESIDE : idsOf(d, place).filter((id) => id === 'ticker' || !hidden.includes(id));
  return shown.flatMap((id) => {
    const c = d.columns?.find((x) => x.id === id);
    if (c === undefined) return [];
    return [{ key: id, label: c.label, kind: 'text' as const, firm: id !== 'ticker', sortable: id === 'ticker' || c.sort !== '', ...(id === 'ticker' ? { detailKey: 'name' } : {}) }];
  });
}

/* ── rows ─────────────────────────────────────────────────────────────── */
export type Item = { name: Name; fact: FilterRow; row: TableRow };
/** Every name with its table row (a cell's value is what it sorts by, as on v1's row) and what the filters read. */
export function itemsOf(d: Page): Item[] {
  const kit = new Map((d.kit?.rows ?? []).map((r) => [r.ticker, r]));
  return (d.sections ?? []).flatMap((section, i) =>
    section.rows.map((name) => {
      const k = kit.get(name.ticker);
      const cells: TableRow['cells'] = { ticker: name.ticker, name: name.name };
      for (const c of d.columns ?? []) if (c.sort !== '') cells[c.id] = name.sort[c.sort] ?? null;
      return {
        name,
        row: { id: name.ticker, symbol: name.ticker, group: `s${i}`, cells },
        fact: {
          ...k,
          ticker: name.ticker,
          name: k?.name ?? name.name,
          index: k?.index ?? [],
          market_cap: k?.market_cap ?? null,
          theme_ids: k?.theme_ids ?? [],
          earnings_date: null,
          rules: Object.fromEntries(CHIPS.chips.map((c) => [c.key, name.passes.includes(c.key) ? 'pass' : 'fail'])),
        },
      };
    }),
  );
}
/** This board has no earnings-week filter, as v1: one kept for the other boards is not read here. */
export const keeps = (item: Item, F: FilterState, now: Date): boolean => passAll(item.fact, without(F, 'earnings'), now);
export const filtering = (F: FilterState): boolean => {
  const own = without(F, 'earnings');
  return own.index !== 'all' || own.mc.b.length > 0 || own.mc.min !== null || own.mc.max !== null || own.gics !== null || own.theme !== null || own.q.trim() !== '' || Object.values(own.rules).some(Boolean);
};
/** The rows as the table stands: its sections in v1's order, sorted within each, so the keys walk what is on screen. */
export function ordered(items: readonly Item[], sort: Sort | null): Item[] {
  const at = (item: Item) => Number(item.row.group?.slice(1));
  return [...items].sort((a, b) => at(a) - at(b) || (sort === null ? 0 : compareValues(a.row.cells[sort.key] as string, b.row.cells[sort.key] as string, sort.direction)));
}
/** v1's header press: down, up, then the page's own order again. `next` is what the table asks for. */
export const pressed = (now: Sort | null, next: Sort): Sort | null => (now?.key === next.key && now.direction === 'asc' ? null : next);

/** The sections that are folded: v1's own until one is pressed. One a search finds a name in is open, as v1. */
export function foldedOf(d: Page, shown: readonly Item[], pressed: Record<string, boolean>, q: string): Set<string> {
  const found = new Set(q.trim() === '' ? [] : shown.map((item) => item.row.group));
  return new Set((d.sections ?? []).flatMap((s, i) => (!found.has(`s${i}`) && (pressed[`s${i}`] ?? s.closed === true) ? [`s${i}`] : [])));
}
/** The groups with their counts: "3/12" while something is filtered. */
export function groupsOf(d: Page, shown: readonly Item[], filtered: boolean): Array<{ key: string; label: string; count: string }> {
  return (d.sections ?? []).map((section, i) => {
    const n = shown.filter((item) => item.row.group === `s${i}`).length;
    return { key: `s${i}`, label: section.title, count: filtered ? `${n}/${section.rows.length}` : `${section.rows.length}` };
  });
}

/* ── the keys (v1's page script): the next row, and the board's own presses ─ */
export function step(shown: readonly Item[], open: string | null, by: 1 | -1): string | null {
  const i = shown.findIndex((item) => item.name.ticker === open);
  return shown[Math.min(shown.length - 1, Math.max(0, i + by))]?.name.ticker ?? null;
}

/* ── the report move chart ────────────────────────────────────────────────── */
/** v1's scale: 0 in the middle, the largest move or implied move on it and 15% over. */
export const reach = (quarters: readonly Quarter[]): number => 1.15 * Math.max(1, ...quarters.flatMap((q) => [Math.abs(q.implied ?? 0), Math.abs(q.actual ?? 0)]));
/** v1's `yAxisLabels`: round steps of 1, 2, 5 or 10, about five over the scale. */
export function ticks(max: number): number[] {
  const raw = (2 * max) / 5;
  const size = 10 ** Math.floor(Math.log10(raw));
  const by = (raw / size <= 1 ? 1 : raw / size <= 2 ? 2 : raw / size <= 5 ? 5 : 10) * size;
  const out: number[] = [];
  for (let v = Math.ceil(-max / by) * by; v <= max + 1e-9; v += by) out.push(v === 0 ? 0 : v);
  return out;
}
