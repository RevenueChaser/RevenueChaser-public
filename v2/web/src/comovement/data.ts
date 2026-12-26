/** The Co-movement board as pure functions (claude-coordinator `repos/revenuechaser/board_comovement/plans/2026-12-23_2005_
 * claude-a_v2-comovement-board-plan.md`, PR B): the packed rows unpacked, one level's groups under the filters, and every
 * sentence v1's page script writes (`module_comovement/report.py`), in v1's words. `data.test.ts` holds each of them
 * against what v1's own page printed for the same invented runs (`comovement.sample.json`). Nothing here touches the DOM. */
import type { Suggestion } from '../components/suggest';
import { matchTickers, pickerFoot } from '../components/tickers';
import { earnKey, fmtCap, passAll, weekLabel, type FilterMeta, type FilterRow, type FilterState } from '../screener/filters';

export type Persist = { new?: boolean; jaccard?: number; oos_r?: number | null; oos_base?: number | null; held?: boolean | null };

export type Setting = { view: string; benchmark: string; horizon: number; window: number };

export type ControlOption = { value: string; label: string; hint: string | null; title: string | null; disabled: boolean };
export type Control = { key: string; label: string; info: string; now: string | null; selected?: string; options?: ControlOption[] };

export type FunnelRow = { kind: string; label: string; n: number; link?: { tab?: string; anchor?: string; label?: string } };

/** `module_comovement/v2_split.head`: what v1's page holds outside the group rows, as plain text. */
export type Head = {
  setting: Setting;
  prices_through: string | null;
  sync_text: string;
  sub: string;
  limits: string;
  funnel_line: Array<{ label: string; n: number | null; after: string | null }>;
  clustered: number | null;
  about: Array<{ key: string; title: string; text: string | null; funnel?: FunnelRow[] }>;
  help: string;
  alerts: string[];
  controls: Control[];
  lock_reason: string | null;
  /** Below this many sessions the horizon is one day. */
  short_window: number;
  cuts: string[];
  cut_words: string[];
  applied: boolean;
  etf_used: string | null;
  oos: Record<string, { held: number; total: number }>;
  oos_info: string;
  oos_note: string | null;
  co_none: string;
  co_rule: { min_r: number; min_n: number; top: number };
  beta_share: number;
  tight_r: number;
  empty_text: string;
  provider_health?: unknown;
  /** In the envelope only: the same for every setting. */
  filters?: FilterMeta;
};

type PackedGroup = {
  cut: string; cluster_id: string; cluster_label: string; mean_corr: number | null; baseline_r: number | null;
  persist: Persist | null; no_shared: boolean; catchall: boolean; catchall_pct: number | null; last_residual_pct: number | null;
};

/** The envelope's `data`, and a setting's part (`report._pack_rows` plus `head`). */
export type CoData = {
  groups: Record<string, PackedGroup>;
  name_keys: string[];
  vocab: unknown[];
  names: unknown[][];
  /** `[cluster_id, name index, core]`. */
  members: Array<[string, number, boolean | null]>;
  co?: number[][];
  head?: Head;
};

export type Name = FilterRow & { sector: string; industry: string };
export type Member = { row: Name; core: boolean | null };
export type Group = {
  id: string; cut: string; label: string; mean: number | null; noise: number | null; persist: Persist | null;
  noShared: boolean; last: number | null; catchPct: number | null; members: Member[];
};
export type Board = {
  /** In the payload's order, every level. */
  groups: Group[];
  /** Each clustered name once; every level holds the same names. */
  names: Name[];
  /** The "moves with" lists by ticker; null when the run carries none. */
  co: Map<string, Array<[string, number]>> | null;
};

/** The name fields written as places in `vocab` (`report._VOCAB_KEYS`). */
const VOCAB_KEYS = ['sector', 'industry', 'gics', 'theme_ids', 'index'];

export function unpack(data: CoData): Board {
  const word = (at: unknown) => (at === null ? null : data.vocab[at as number]);
  const names = data.names.map((packed) => {
    const row = Object.fromEntries(
      data.name_keys.map((key, i) => {
        const v = packed[i];
        return [key, !VOCAB_KEYS.includes(key) ? v : Array.isArray(v) ? v.map(word) : word(v)];
      }),
    );
    return { ...row, rules: {} } as unknown as Name;
  });
  const groups = new Map<string, Group>();
  for (const [id, at, core] of data.members) {
    let group = groups.get(id);
    if (group === undefined) {
      const g = data.groups[id];
      group = {
        id, cut: g.cut, label: g.cluster_label, mean: g.mean_corr, noise: g.baseline_r, persist: g.persist, noShared: g.no_shared,
        last: g.last_residual_pct, catchPct: g.catchall ? g.catchall_pct : null, members: [],
      };
      groups.set(id, group);
    }
    group.members.push({ row: names[at], core });
  }
  const co = data.co === undefined ? null : new Map(data.co.map(([of, ...pairs]) => {
    const list: Array<[string, number]> = [];
    for (let i = 0; i < pairs.length; i += 2) list.push([names[pairs[i]].ticker, pairs[i + 1] / 1000]);
    return [names[of].ticker, list] as const;
  }));
  return { groups: [...groups.values()], names, co };
}

/* ── the four settings ─────────────────────────────────────────────────── */
/** The settings' places in the address, so a reload or a sent link keeps them. */
const ADDRESS = { u: 'view', m: 'benchmark', h: 'horizon', w: 'window' } as const;

export function settingFrom(search: string): Setting | null {
  const q = new URLSearchParams(search);
  const [view, benchmark, horizon, window] = Object.keys(ADDRESS).map((k) => q.get(k));
  return cleanSetting({ view, benchmark, horizon: Number(horizon), window: Number(window) });
}

/** The four values go into a door path, so only plain words and whole numbers pass; the dashboard knows which exist. */
export function cleanSetting(raw: unknown): Setting | null {
  const s = (raw ?? {}) as Record<string, unknown>;
  const word = (v: unknown): v is string => typeof v === 'string' && /^[a-z]{1,12}$/.test(v);
  const count = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v > 0 && v < 10000;
  return word(s.view) && word(s.benchmark) && count(s.horizon) && count(s.window)
    ? { view: s.view, benchmark: s.benchmark, horizon: s.horizon, window: s.window }
    : null;
}

/** The address with these places changed and nothing else; a default (`setting` null: the board's own) is left out. */
export function searchWith(search: string, to: { setting?: Setting | null; level?: number; only?: boolean }): string {
  const q = new URLSearchParams(search);
  const put = (key: string, value: string | null) => (value === null ? q.delete(key) : q.set(key, value));
  const { setting, level, only } = to;
  if (setting !== undefined) for (const [key, field] of Object.entries(ADDRESS)) put(key, setting === null ? null : String(setting[field]));
  if (level !== undefined) put('level', level === 0 ? null : String(level));
  if (only !== undefined) put('only', only ? '1' : null);
  return `?${q.toString()}`;
}

export const onlyFrom = (search: string) => new URLSearchParams(search).get('only') === '1';

export function levelFrom(search: string): number {
  const level = Number(new URLSearchParams(search).get('level'));
  return Number.isInteger(level) && level > 0 && level < 10 ? level : 0;
}

export const sameSetting = (a: Setting, b: Setting) =>
  a.view === b.view && a.benchmark === b.benchmark && a.horizon === b.horizon && a.window === b.window;

const path = (s: Setting, by: string) => [s.view, s.benchmark, s.horizon, s.window].join(by);
/** `v2_split.part_key`. */
export const partKey = (s: Setting) => `co-v-${path(s, '-')}`;
export const variantRoute = (s: Setting) => `module_comovement/variant/${path(s, '/')}`;

/** What a press on one control asks for: the others stay, but a window under the short line has 1-day returns only. */
export function pressed(now: Setting, key: string, value: string, shortWindow: number): Setting {
  const next =
    key === 'view' ? { ...now, view: value }
    : key === 'market' ? { ...now, benchmark: value }
    : key === 'horizon' ? { ...now, horizon: Number(value) }
    : { ...now, window: Number(value) };
  return next.window < shortWindow ? { ...next, horizon: 1 } : next;
}

/** A setting in the controls' own words. */
export function settingWords(s: Setting, controls: readonly Control[]): string {
  const value: Record<string, string> = { view: s.view, market: s.benchmark, horizon: String(s.horizon), window: String(s.window) };
  return controls
    .filter((c) => c.options !== undefined && value[c.key] !== undefined)
    .map((c) => {
      const o = c.options?.find((option) => option.value === value[c.key]);
      return o === undefined ? value[c.key] : optionText(o);
    })
    .join(' · ');
}
export const optionText = (o: ControlOption) => (o.hint ? `${o.label} ${o.hint}` : o.label);

/* ── one level under the filters ───────────────────────────────────────── */
export const isResidual = (head: Head) => head.setting.benchmark !== 'off' && head.applied;

/** v1 `core.active`: a filter that can drop a name is on; earnings only marks until its own Filter is ticked. */
export function narrows(F: FilterState): boolean {
  return F.index !== 'all' || F.mc.b.length > 0 || F.mc.min !== null || F.mc.max !== null || F.gics !== null || F.theme !== null || (F.earn !== 'any' && F.earnFilter);
}
/** v1 `core.mark`: the amber dot. */
export const marked = (row: FilterRow, F: FilterState, now: Date) => F.earn !== 'any' && earnKey(row, now) === F.earn;
export const passes = (row: FilterRow, F: FilterState, now: Date) => passAll(row, { ...F, q: '' }, now, 'mark');

export type Level = {
  /** Tightest first. A filter keeps a group for any of its names and never takes a name out of it. */
  shown: Group[];
  /** Residual board: the passing names of the groups with no shared move, drawn as one last row. */
  loose: Member[];
  names: number;
  groups: number;
};

export function levelOf(board: Board, cut: string, residual: boolean, pass: ((row: Name) => boolean) | null): Level {
  const kept = board.groups
    .filter((g) => g.cut === cut && (pass === null || g.members.some((m) => pass(m.row))))
    .sort((a, b) => (b.mean || 0) - (a.mean || 0));
  const passing = (g: Group) => (pass === null ? g.members : g.members.filter((m) => pass(m.row)));
  const shown = residual ? kept.filter((g) => !g.noShared) : kept;
  const loose = residual ? kept.filter((g) => g.noShared).flatMap(passing) : [];
  const names = new Set([...shown.flatMap(passing), ...loose].map((m) => m.row.ticker)).size;
  return { shown, loose, names, groups: shown.length + (loose.length > 0 ? 1 : 0) };
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;
export const countText = (level: Level) => `${plural(level.names, 'name')} in ${plural(level.groups, 'group')}`;
export const looseText = (n: number, etf: string | null) => `No shared move beyond ${etf ?? 'the market'} · ${plural(n, 'name')}`;
export const LOOSE_NOTE =
  'These names did not move together more than the groups the same method finds in shuffled, pure-noise returns.';
export const NO_MATCH = 'No group has a name that passes these filters.';

/** Raw board: one group with more than `share` of the shown names is the market, not a theme. */
export function betaWarning(shown: readonly Group[], residual: boolean, share: number): string | null {
  if (residual || shown.length === 0) return null;
  const all = shown.reduce((n, g) => n + g.members.length, 0);
  const top = shown.reduce((a, b) => (b.members.length > a.members.length ? b : a));
  const n = top.members.length;
  if (n / all <= share) return null;
  return `⚠ ${top.label} holds ${n} of ${all} names (${Math.round((100 * n) / all)}%) — that is the whole market moving together (beta), not a theme. Switch Remove market to S&P 500 (SPY).`;
}

export function oosText(head: Head, cut: string): string | null {
  const o = head.oos[cut];
  if (o === undefined || !isResidual(head)) return null;
  return `Out-of-sample: ${o.held} of ${o.total} groups formed a quarter ago still moved together over the last quarter (vs random names).`;
}

/* ── a group in words ──────────────────────────────────────────────────── */
export type Segment = { key: string; label: string; n: number; note: string | null; title: string; industries: Array<{ name: string; rows: Name[]; pick: boolean }> };

const unknown = (v: string) => v === '' || v === 'Unclassified' || v === 'Other';

/** By industry: the two largest, the other industries together, and the names with none, so the parts add up. */
export function composition(members: readonly Member[]): Segment[] {
  const by = new Map<string, Name[]>();
  const none: Name[] = [];
  for (const { row } of members) {
    if (unknown(row.industry || '')) none.push(row);
    else {
      const rows = by.get(row.industry);
      if (rows === undefined) by.set(row.industry, [row]);
      else rows.push(row);
    }
  }
  const order = [...by].sort(([a, x], [b, y]) => y.length - x.length || (a < b ? -1 : 1));
  const part = (key: string, label: string, note: string | null, industries: Segment['industries']): Segment => {
    const n = industries.reduce((sum, i) => sum + i.rows.length, 0);
    return { key, label, n, note, title: `${n} ${key === 'other' ? 'other names' : label}${note === null ? '' : ` · ${note}`}`, industries };
  };
  const out = order.slice(0, 2).map(([name, rows], i) => part(`s${i}`, name, null, [{ name, rows, pick: true }]));
  const rest = order.slice(2);
  if (rest.length > 0)
    out.push(part('other', 'other', `${rest.length}${rest.length === 1 ? ' industry' : ' industries'}`, rest.map(([name, rows]) => ({ name, rows, pick: true }))));
  if (none.length > 0) out.push(part('none', 'unclassified', 'no industry', [{ name: 'No industry', rows: none, pick: false }]));
  return out;
}
export const segmentText = (s: Segment) => `${s.n} ${s.label}${s.note === null ? '' : ` (${s.note})`}`;

export function whyText(label: string): string {
  return /^Cluster /.test(label)
    ? 'No industry or theme is over-represented enough here, so the group keeps a neutral number instead of a made-up label.'
    : `Named ${label}: the share and ×lift in the name are against all grouped names at this level (BH q < 0.01).`;
}

export const rText = (g: Pick<Group, 'mean'>) => `r ${g.mean === null ? '—' : g.mean.toFixed(2)}`;
export const barWidth = (r: number | null) => (r === null ? 0 : Math.max(2, Math.min(100, Math.round(r * 100))));
export const tickAt = (noise: number) => Math.max(0, Math.min(100, Math.round(noise * 100)));

const MEASURED = '1-day groups vs the S&P 500 at the default, 6-month and 1-year windows';
/** What stands after the bar. */
export function noiseText(g: Group, residual: boolean): string {
  if (!residual) return 'raw correlation, market included';
  return g.noise === null ? `vs noise: not evaluated — a Fetch measures ${MEASURED}` : `vs noise ${g.noise.toFixed(2)}`;
}
export function tightAbout(g: Group, head: Head): string | null {
  if (!isResidual(head)) return null;
  const tick = g.noise === null ? '' : ' Amber tick = what pure-noise groups of this size reach.';
  return `Average pairwise correlation (r, from 0 = unrelated to 1 = move in lockstep) of ${head.setting.horizon}-day returns after removing ${head.etf_used}. Not a percentage.${tick}`;
}
export const catchText = (g: Group) => `catch-all: ${g.catchPct}% of names`;
export const CATCH_TAIL = ' · weak shared move, not a theme';

export type Stability = { badge: string | null; tone: 'pos' | 'sky' | 'neutral'; text: string; same: number | null };
export function stability(p: Persist | null, locked: boolean): Stability {
  if (p === null) return { badge: null, tone: 'neutral', text: locked ? 'not evaluated (short window)' : `not checked — a Fetch checks ${MEASURED}`, same: null };
  if (p.new) return { badge: 'new this quarter', tone: 'sky', text: 'no group a quarter ago shared half its names', same: null };
  const same = Math.round((p.jaccard || 0) * 100);
  const kept = `${same}% same names as a quarter ago`;
  const measured = p.oos_r == null || p.oos_base == null ? '' : ` · last quarter r ${p.oos_r.toFixed(2)} vs random names ${p.oos_base.toFixed(2)}`;
  if (p.held === true) return { badge: '✓ held out-of-sample', tone: 'pos', text: kept + measured, same };
  if (p.held === false) return { badge: '✗ did not hold out-of-sample', tone: 'neutral', text: kept + measured, same };
  return { badge: null, tone: 'neutral', text: kept, same };
}

export const moveText = (last: number) => `${last >= 0 ? '▲ +' : '▼ '}${last.toFixed(1)}`;
export const moveAgainst = (head: Head) => `log pts ${isResidual(head) ? `vs ${head.etf_used}` : '(raw, market included)'} · average of the group’s members`;

/** The names in v1's order: the ones that pass first. `only` leaves the others out. */
export function chipsOf(g: Group, pass: ((row: Name) => boolean) | null, only: boolean): Array<Member & { dim: boolean }> {
  const all = g.members.map((m) => ({ ...m, dim: pass !== null && !pass(m.row) }));
  return [...all.filter((m) => !m.dim), ...(only ? [] : all.filter((m) => m.dim))];
}
/** Dashed: joined since a quarter ago. A catch-all group says nothing about who joined it. */
export const joined = (m: Member, g: Group | null, residual: boolean) => m.core === false && !(residual && g !== null && g.catchPct !== null);

export function earningsText(row: FilterRow, now: Date): string {
  const k = earnKey(row, now);
  return k === 'unknown' ? 'date unknown' : k === 'past' ? 'reported recently' : weekLabel(k, now).split(' · ')[0].toLowerCase();
}

/** A name's tooltip, line by line. */
export function nameLines(m: Member, themes: FilterMeta['themes'], now: Date): string[] {
  const { row } = m;
  const industry = [...(row.gics ?? [])].reverse().find((v) => !unknown((v ?? '').trim())) ?? 'No industry';
  const fine = row.theme_ids.map((id) => themes?.[id]).filter((t) => t?.level === 'fine').map((t) => t?.label);
  return [
    `${row.ticker} — ${row.name}`,
    `${industry} · ${fmtCap(row.market_cap)}`,
    ...(row.index.length > 0 ? [row.index.map((x) => (x === 'Nasdaq Composite' ? 'Nasdaq-listed' : x)).join(' · ')] : []),
    `Theme: ${fine.length > 0 ? fine.join(', ') : 'none (not profiled)'}`,
    `Earnings: ${earningsText(row, now)}`,
    ...(m.core === false ? ['Joined this group since a quarter ago'] : []),
  ];
}

/* ── Find ──────────────────────────────────────────────────────────────── */
const PICKS = 100;

/** The names of the open level that pass the filters, each with its group. */
export function findList(board: Board, cut: string, pass: ((row: Name) => boolean) | null, typed: string): { suggestions: Suggestion[]; foot: string[] } {
  const groupOf = new Map(board.groups.filter((g) => g.cut === cut).flatMap((g) => g.members.map((m) => [m.row.ticker, g.label] as const)));
  const rows = pass === null ? board.names : board.names.filter(pass);
  const all = typed === '' ? [...rows].sort((a, b) => a.ticker.localeCompare(b.ticker)) : matchTickers(rows, typed, Infinity);
  const hidden = typed === '' || pass === null ? 0 : matchTickers(board.names, typed, Infinity).length - all.length;
  return {
    suggestions: all.slice(0, PICKS).map((r) => ({ id: r.ticker, label: r.ticker, detail: `${r.name} · ${groupOf.get(r.ticker) ?? ''}` })),
    foot: pickerFoot(all.length, hidden, PICKS),
  };
}

export function foundText(row: Name, group: Group, word: string): string {
  return `${row.ticker} (${row.name}) is in ${group.label} at the ${word} level, with ${plural(group.members.length - 1, 'other name')}.`;
}
export function movesWith(board: Board, ticker: string, head: Head): string {
  return moversText(board.co !== null, board.co?.get(ticker), head);
}
/** `run`: whether the run carries the lists at all; `list`: this name's, absent when it has too few. */
export function moversText(run: boolean, list: ReadonlyArray<[string, number]> | null | undefined, head: Pick<Head, 'co_none' | 'co_rule'>): string {
  if (!run) return head.co_none;
  const { min_r: r, min_n: n, top } = head.co_rule;
  if (!list?.length) return `Moves with: No reliable co-movers (fewer than ${n} names at r ≥ ${r}).`;
  return `Moves with (r ≥ ${r}, up to ${top}): ${list.map(([t, v]) => `${t} ${v.toFixed(2)}`).join(' · ')}`;
}
