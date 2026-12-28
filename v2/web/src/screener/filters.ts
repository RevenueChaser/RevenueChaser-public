/** The screener's filters as pure functions (Fundamentals plan step 4, row W6).
 *
 * A port of v1's shared filter bar, `core/static/rc_filters.js` (`makeCore`'s predicates, `gicsKeys`, `earnKey`,
 * `weekLabel`, the tree nodes and the trigger texts), plus the two filters the v1 Fundamentals page adds itself
 * (its `report.py`: `rulePasses` over the board's rule chips, and the ticker / company search).
 * Same filters, same order as v1: Rules, Index, Market cap, Sector, Theme, Earnings, then the search. A row passes
 * when it passes every one (`passAll`). Nothing here touches the DOM.
 */
export type RuleState = 'pass' | 'fail' | 'unknown';
/** A board's rule filter: the button's label and help, and its chips, `ticked` for one that is on at open. The rules
 * are the board's own, so its kit brings them. */
export type RuleChips = { label: string; chips: ReadonlyArray<{ key: string; label: string; ticked?: boolean }>; about: string };

/** The fields of one row the filters read, built in the worker beside the table row (the kit's `factOf`). */
export type FilterRow = {
  ticker: string;
  name: string;
  /** The company's other share classes, on a board with one row per company. */
  also?: string[];
  index: string[];
  market_cap: number | null;
  /** The sector path (sector, group, industry, sub-industry); absent on a row the store could not place. */
  gics?: string[];
  sector?: string;
  industry?: string;
  theme_ids: string[];
  /** Unix seconds, milliseconds or an ISO date, as v1's `toDate` reads it. */
  earnings_date: number | string | null;
  /** By rule key; empty on a board with no rule chips. */
  rules: Record<string, RuleState>;
};

/** The filter meta of the board's head part (`core/reporting_common.filters_meta`). */
export type FilterMeta = {
  indexes?: string[];
  index_labels?: Record<string, string>;
  themes?: Record<string, { label?: string; level?: string; parent?: string | null }>;
  earnings_mode?: string;
  floor_mc?: number;
  now?: number | string;
};

export type Choice = { key: string; label: string; level: number };
export const EARN_KEYS = ['any', '0', '1', '2', '3', '4', 'unknown'] as const;
export type EarnKey = (typeof EARN_KEYS)[number];

export type FilterState = {
  rules: Record<string, boolean>;
  index: string;
  mc: { b: string[]; min: number | null; max: number | null };
  gics: Choice | null;
  theme: Choice | null;
  earn: EarnKey;
  earnFilter: boolean;
  q: string;
};

export const MC_BUCKETS = [
  { key: 'micro', label: 'Micro', range: '< $300M', min: 0, max: 300e6 },
  { key: 'small', label: 'Small', range: '$300M – 2B', min: 300e6, max: 2e9 },
  { key: 'mid', label: 'Mid', range: '$2B – 10B', min: 2e9, max: 10e9 },
  { key: 'large', label: 'Large', range: '$10B – 200B', min: 10e9, max: 200e9 },
  { key: 'mega', label: 'Mega', range: '> $200B', min: 200e9, max: Infinity },
] as const;
export const MC_PRESET = { label: '$50M–$5B', min: 50e6, max: 5e9 };
export const GICS_LEVELS = ['sector', 'industry group', 'industry', 'sub-industry'];
export const THEME_LEVELS = ['coarse', 'medium', 'fine'];
export const UNCLASSIFIED = 'Unclassified';
export const UNTHEMED = '__none__';

/** v1 `defaults()`, plus the board's rule chips (Fundamentals: none ticked on open, avo M1) and an empty search. */
export function defaults(rules: RuleChips | null = null): FilterState {
  return {
    rules: Object.fromEntries((rules?.chips ?? []).map((c) => [c.key, c.ticked === true])),
    index: 'all',
    mc: { b: [], min: null, max: null },
    gics: null,
    theme: null,
    earn: 'any',
    earnFilter: false,
    q: '',
  };
}

/** A saved view's filters (#2187), field by field: a field that is missing or not the shape `defaults()` has falls
 * back to its default, so a stale or hand-made view can never break the screen. */
export function filtersFrom(raw: unknown, known: RuleChips | null = null): FilterState {
  const out = defaults(known);
  if (raw === null || typeof raw !== 'object') return out;
  const r = raw as Record<string, unknown>;
  const rules = r.rules as Record<string, unknown> | undefined;
  if (rules !== null && typeof rules === 'object')
    for (const key of Object.keys(out.rules)) if (typeof rules[key] === 'boolean') out.rules[key] = rules[key] as boolean;
  if (typeof r.index === 'string') out.index = r.index;
  const mc = r.mc as Record<string, unknown> | undefined;
  const bound = (v: unknown) => (v === null ? null : typeof v === 'number' && Number.isFinite(v) ? v : undefined);
  if (mc !== null && typeof mc === 'object' && Array.isArray(mc.b) && bound(mc.min) !== undefined && bound(mc.max) !== undefined)
    out.mc = { b: mc.b.filter((b): b is string => MC_BUCKETS.some((known) => known.key === b)), min: bound(mc.min) ?? null, max: bound(mc.max) ?? null };
  const choice = (v: unknown): Choice | null => {
    const c = v as Record<string, unknown> | null;
    return c !== null && typeof c === 'object' && typeof c.key === 'string' && typeof c.label === 'string' && typeof c.level === 'number'
      ? { key: c.key, label: c.label, level: c.level }
      : null;
  };
  out.gics = choice(r.gics);
  out.theme = choice(r.theme);
  if (typeof r.earn === 'string' && (EARN_KEYS as readonly string[]).includes(r.earn)) out.earn = r.earn as EarnKey;
  if (typeof r.earnFilter === 'boolean') out.earnFilter = r.earnFilter;
  if (typeof r.q === 'string') out.q = r.q;
  return out;
}

/* ── dates / earnings weeks (v1, local calendar weeks Mon–Sun) ─────────── */
export function toDate(v: unknown): Date | null {
  if (v === null || v === undefined || v === '') return null;
  if (v instanceof Date) return v;
  if (typeof v === 'number') return new Date(v < 1e12 ? v * 1000 : v);
  const d = new Date(String(v));
  return Number.isNaN(d.getTime()) ? null : d;
}
function monday(d: Date): Date {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
}
/** v1 `earnKey`: the row's earnings week from now: `0`…`3`, `4` for four or more, `past`, or `unknown`. */
export function earnKey(row: Pick<FilterRow, 'earnings_date'>, now: Date): string {
  const d = toDate(row.earnings_date);
  if (!d) return 'unknown';
  const w = Math.round((monday(d).getTime() - monday(now).getTime()) / (7 * 86400000));
  if (w < 0) return 'past';
  return w >= 4 ? '4' : String(w);
}
/** v1 `isoWeek`: ISO-8601 week number, wrapping at 52/53. */
export function isoWeek(d: Date): number {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return Math.ceil(((t.getTime() - y0.getTime()) / 86400000 + 1) / 7);
}
/** v1 `weekLabel`: "This week · W50 (from Dec 7)". */
export function weekLabel(k: string, now: Date): string {
  if (k === 'any') return 'Any date';
  if (k === 'unknown') return 'Date unknown';
  const d = new Date(now);
  d.setDate(d.getDate() + 7 * Number(k));
  const md = monday(d).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  const head = k === '0' ? 'This week' : k === '4' ? 'In 4+ weeks' : `In ${k} wk`;
  return `${head} · W${isoWeek(d)}${k === '4' ? '+' : ''} (from ${md})`;
}

/* ── tree keys ──────────────────────────────────────────────────────────── */
/** v1 `gicsKeys`: every prefix of the sector path, joined with `›`; no path falls back to sector › industry. */
export function gicsKeys(row: Pick<FilterRow, 'gics' | 'sector' | 'industry'>): string[] {
  const p = row.gics ?? [row.sector || UNCLASSIFIED, row.industry || ''];
  const out: string[] = [];
  const acc: string[] = [];
  for (const seg of p) {
    if (!seg) break;
    acc.push(seg);
    out.push(acc.join('›'));
  }
  return out.length ? out : [UNCLASSIFIED];
}
/** v1 `labelCmp`: "Other" / "Unclassified" after every real label, the rest alphabetically. */
export function labelCmp(a: string, b: string): number {
  const ao = /^(other|unclassified)/i.test(a);
  const bo = /^(other|unclassified)/i.test(b);
  if (ao !== bo) return ao ? 1 : -1;
  return a.localeCompare(b);
}

export type TreeNode = { label: string; level: number; parent: string };
export type Tree = Record<string, TreeNode>;

/** v1 `gicsNodes`: the sector tree of the rows at hand. */
export function gicsNodes(rows: readonly FilterRow[]): Tree {
  const nodes: Tree = {};
  for (const r of rows) {
    const ks = gicsKeys(r);
    ks.forEach((k, i) => {
      if (!nodes[k]) nodes[k] = { label: k.split('›').pop() ?? k, level: i + 1, parent: i ? ks[i - 1] : '' };
    });
  }
  return nodes;
}
/** v1 `themeNodes`: the theme catalog as a tree; a parent outside the catalog makes a root. */
export function themeNodes(themes: FilterMeta['themes']): Tree {
  const lv: Record<string, number> = { coarse: 1, medium: 2, fine: 3 };
  const nodes: Tree = {};
  const all = themes ?? {};
  for (const id of Object.keys(all)) {
    const t = all[id];
    nodes[id] = { label: t.label || id, level: lv[t.level ?? ''] || 1, parent: t.parent && all[t.parent] ? t.parent : '' };
  }
  return nodes;
}
/** The children of `parent` ('' for the roots), in v1's order. */
export function childrenOf(nodes: Tree, parent: string): string[] {
  return Object.keys(nodes)
    .filter((k) => nodes[k].parent === parent)
    .sort((a, b) => labelCmp(nodes[a].label, nodes[b].label));
}
/** The keys from the root down to `key`. */
export function pathTo(nodes: Tree, key: string): string[] {
  const out: string[] = [];
  let k = key;
  while (k && nodes[k] && !out.includes(k)) {
    out.unshift(k);
    k = nodes[k].parent;
  }
  return out;
}

/* ── the Index picker's groups (avo 12 Dec 2026: "S&P altında diğer S&P'ye ait olanlar") ── */
const INDEX_FAMILIES = ['S&P', 'Dow Jones', 'Russell', 'Nasdaq'];
/** The indexes by family, read from the start of each shown name, in the registry's order; the rest go to Other. */
export function indexFamilies(keys: readonly string[], name: (key: string) => string): { family: string; keys: string[] }[] {
  const out = new Map<string, string[]>();
  for (const key of keys) {
    const family = INDEX_FAMILIES.find((f) => name(key).startsWith(f)) ?? 'Other';
    out.set(family, [...(out.get(family) ?? []), key]);
  }
  return [...out].map(([family, members]) => ({ family, keys: members }));
}

/* ── predicates (v1 `makeCore`, filter mode unless the meta says "mark") ── */
export function passRules(r: FilterRow, F: FilterState): boolean {
  // v1 `rulePasses`: a row shows when it PASSES every ticked rule; an unknown is not a pass (#386 F2).
  return Object.keys(F.rules).every((k) => !F.rules[k] || r.rules[k] === 'pass');
}
export function passIndex(r: FilterRow, F: FilterState): boolean {
  return F.index === 'all' || r.index.includes(F.index);
}
export function passMc(r: FilterRow, F: FilterState): boolean {
  const c = r.market_cap;
  const m = F.mc;
  if (m.min !== null || m.max !== null) {
    if (c === null) return false;
    if (m.min !== null && c < m.min) return false;
    if (m.max !== null && c >= m.max) return false;
  }
  if (m.b.length) return c !== null && MC_BUCKETS.some((b) => m.b.includes(b.key) && c >= b.min && c < b.max);
  return true;
}
export function passGics(r: FilterRow, F: FilterState): boolean {
  return !F.gics || gicsKeys(r).includes(F.gics.key);
}
export function passTheme(r: FilterRow, F: FilterState): boolean {
  if (!F.theme) return true;
  if (F.theme.key === UNTHEMED) return r.theme_ids.length === 0;
  return r.theme_ids.includes(F.theme.key);
}
export function passEarnings(r: FilterRow, F: FilterState, now: Date, mode = 'filter'): boolean {
  if (F.earn === 'any') return true;
  if (mode === 'mark' && !F.earnFilter) return true; // marks, never removes
  return earnKey(r, now) === F.earn;
}
/** The v1 page's search: the ticker, the company name or another share class holds the text, case ignored. */
export function passSearch(r: FilterRow, q: string): boolean {
  const t = q.trim().toLowerCase();
  return !t || [r.ticker, r.name, ...(r.also ?? [])].some((s) => s.toLowerCase().includes(t));
}
/** Every filter at once: the AND of the predicates above. */
export function passAll(r: FilterRow, F: FilterState, now: Date, mode = 'filter'): boolean {
  return (
    passRules(r, F) &&
    passIndex(r, F) &&
    passMc(r, F) &&
    passGics(r, F) &&
    passTheme(r, F) &&
    passEarnings(r, F, now, mode) &&
    passSearch(r, F.q)
  );
}

/** The state with one filter of the bar taken off: what its own menu counts with (v1 `base(skip)`), and what the × on
 * its chip leaves. */
export function without(F: FilterState, id: string): FilterState {
  switch (id) {
    case 'rules':
      return { ...F, rules: Object.fromEntries(Object.keys(F.rules).map((k) => [k, false])) };
    case 'index':
      return { ...F, index: 'all' };
    case 'mc':
      return { ...F, mc: { b: [], min: null, max: null } };
    case 'gics':
    case 'theme':
      return { ...F, [id]: null };
    case 'earnings':
      return { ...F, earn: 'any' };
    case 'search':
      return { ...F, q: '' };
    default:
      return F;
  }
}

/** Names per choice of one menu, by the menu's own keys plus `all` (v1's count beside every option). `rows` are the
 * rows that pass every other filter, one per ticker. */
export function facetCounts(id: string, rows: readonly FilterRow[], meta: FilterMeta, now: Date): Record<string, number> {
  const counts: Record<string, number> = { all: rows.length };
  const label = (k: string) => meta.index_labels?.[k] ?? k;
  const keysOf = (r: FilterRow): string[] => {
    switch (id) {
      case 'index':
        // A folder counts a name once, however many of the family's indexes carry it.
        return [...r.index, ...indexFamilies(r.index, label).map((f) => `family:${f.family}`)];
      case 'mc':
        return MC_BUCKETS.filter((b) => r.market_cap !== null && r.market_cap >= b.min && r.market_cap < b.max).map((b) => b.key);
      case 'gics':
        return gicsKeys(r);
      case 'theme':
        return r.theme_ids.length ? r.theme_ids : [UNTHEMED];
      case 'earnings':
        return [earnKey(r, now)];
      default:
        return [];
    }
  };
  for (const r of rows) for (const k of new Set(keysOf(r))) counts[k] = (counts[k] ?? 0) + 1;
  return counts;
}

/* ── the words on the bar (v1 trigger texts) ─────────────────────────────── */
export function fmtCap(v: number | null): string {
  if (v === null) return 'n/a';
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  return `$${Math.round(v / 1e6)}M`;
}
export function mcText(F: FilterState): string {
  const parts: string[] = MC_BUCKETS.filter((b) => F.mc.b.includes(b.key)).map((b) => b.label);
  if (F.mc.min !== null || F.mc.max !== null)
    parts.push(`${F.mc.min !== null ? fmtCap(F.mc.min) : '$0'}–${F.mc.max !== null ? fmtCap(F.mc.max) : '∞'}`);
  return parts.join(' + ');
}

export type BarFilter = { id: string; label: string; value: string; on: boolean; about?: string };

/** The bar's buttons, in v1's order, each saying in words what it does. No `rules` leaves the Rules button out: the
 * board has no rule chips, or v1 draws none on this payload (Fundamentals before v6, `report.py` `rules_row`). */
export function barFilters(F: FilterState, meta: FilterMeta, now: Date, rules: RuleChips | null = null): BarFilter[] {
  const ticked = (rules?.chips ?? []).filter((c) => F.rules[c.key]).map((c) => c.label);
  const mc = mcText(F);
  const marked = meta.earnings_mode === 'mark' && !F.earnFilter ? ' (marked)' : '';
  const floor = meta.floor_mc ? ` This board only covers names of ${fmtCap(meta.floor_mc)} and up, so smaller buckets are empty here.` : '';
  return [
    ...(rules === null
      ? []
      : [{ id: 'rules', label: rules.label, value: ticked.length ? ticked.join(' + ') : 'None', on: ticked.length > 0, about: rules.about }]),
    {
      id: 'index',
      label: 'Index',
      value: F.index === 'all' ? 'All' : meta.index_labels?.[F.index] ?? F.index,
      on: F.index !== 'all',
      about:
        "Index constituents, read from the index funds' daily holdings files (the identity spine). Where the menu shows counts, they are names on this board that pass your other filters, not the size of the index.",
    },
    {
      id: 'mc',
      label: 'Market cap',
      value: mc || 'All sizes',
      on: !!mc,
      about: `Latest market value from the prices store's daily market cap. Pick one or more size buckets, or type a custom range in $ millions (min ≤ cap < max).${floor}`,
    },
    {
      id: 'gics',
      label: 'Sector',
      value: F.gics ? `${F.gics.label} · ${GICS_LEVELS[F.gics.level - 1] ?? ''}` : 'All sectors',
      on: !!F.gics,
      about:
        'Up to four GICS levels: sector → industry group → industry → sub-industry, from the identity spine. A level keeps every name under it; names the spine cannot place show as Unclassified.',
    },
    {
      id: 'theme',
      label: 'Theme (10-K)',
      value: !F.theme ? 'All themes' : F.theme.key === UNTHEMED ? 'Unthemed' : `${F.theme.label} · ${THEME_LEVELS[F.theme.level - 1] ?? ''}`,
      on: !!F.theme,
      about:
        "Built by Relatedness from each company's 10-K business description, at three levels (coarse → medium → fine). Only profiled companies have themes; the rest are listed as Unthemed.",
    },
    {
      id: 'earnings',
      label: 'Earnings',
      value: F.earn === 'any' ? 'Any date' : weekLabel(F.earn, now).split(' · ')[0] + marked,
      on: F.earn !== 'any',
      about: `Next reported earnings date, by calendar week (Mon–Sun).${meta.earnings_mode === 'mark' ? ' On this board it marks matching names instead of removing them; tick Filter in the picker to remove the others.' : ''}`,
    },
    { id: 'search', label: 'Search', value: `“${F.q.trim()}”`, on: F.q.trim() !== '' },
  ];
}

/** W6's opening words: `C candidates of the U-name universe`; without U (no head part), `C candidates`. U is the stored
 * universe, not the scanned names (#2176 L3: the live funnel line says how many were scanned). */
export function scopeSentence(c: number, universe: number | null | undefined): string {
  const head = `${c.toLocaleString('en-US')} candidates`;
  return typeof universe === 'number' ? `${head} of the ${universe.toLocaleString('en-US')}-name universe` : head;
}
