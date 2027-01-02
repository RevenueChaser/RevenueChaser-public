/** The part under the Fetch/Health frame (#2190; avo 13 Dec 2026 17:25 "hem dugme hemde bilgisini istiyorum"): v1's
 * Universe and fills (`module_settings/control_render.py` `render_fetch`, `static/control.js`), as data and pure
 * functions. Read from `/api/settings/fetch-extras` (door READ); a press goes to `/api/build/request/<dataset>`
 * (door WRITE) and is followed through `/api/build/queue` (READ), as v1's are. */

export type USet = { key: string; label: string; tier: string; words: string; offered: boolean; n: number | null; on: boolean };
export type UGroup = { key: string; words: string; on: boolean };
export type FunnelStep = { step?: string; n?: number | null; drops?: string | null };
export type Universe = {
  sets: USet[];
  include: UGroup[];
  size: number | null;
  total: number | null;
  as_of: string | null;
  filled: number | null;
  /** The session the filled count is read on (#2269 UXV2B-F5). */
  filled_session?: string | null;
  funnel?: { stocks?: FunnelStep[]; etfs?: FunnelStep[]; added?: number | string | null } | null;
  tickers: Record<string, string[]>;
};
export type FillCell = { key: string; label: string; n: number | null; picked: boolean };
export type FetchDataset = { dataset: string; providers: string[]; calendar: boolean; fill: { cells: FillCell[]; why: string | null; calendar?: boolean } };
export type FetchFile = { name: string; color: string | null; datasets: FetchDataset[] };
export type Calendar = {
  dataset: string;
  provider: string;
  first: string;
  from: string;
  names_per_session?: Record<string, Record<string, number>> | null;
  /** The names with a stored bar on or before each session: what a day is measured against (#3064). */
  names_possible?: Record<string, Record<string, number>> | null;
  /** The market's full holidays, `YYYY-MM-DD`: no session. */
  holidays?: string[];
  missing?: string[];
  groups?: boolean;
  page?: number;
  calls_per_session?: number;
  cap?: number | null;
  used?: number | null;
  sets?: { k: string; label: string; n: number }[];
};
export type FetchExtras = {
  read_at: string | null;
  today: string;
  fill_enabled: boolean;
  fill_off_why: string | null;
  universe: Universe;
  spine: { cadence: string | null; checked_on: string | null } | null;
  identity: Record<string, unknown> | null;
  my_universe: Record<string, unknown> | null;
  files: FetchFile[];
  calendars: Record<string, Calendar>;
};

export const FETCH_EXTRAS_URL = '/api/v1/proxy/api/settings/fetch-extras';
export const REQUEST_URL = '/api/v1/proxy/api/build/request/';
export const QUEUE_URL = '/api/v1/proxy/api/build/queue';

export const pickFetch = (body: Record<string, unknown>): FetchExtras | undefined =>
  body.universe && Array.isArray(body.files) && body.calendars ? (body as unknown as FetchExtras) : undefined;

export const fmt = (n: number | null | undefined) => Number(n ?? 0).toLocaleString('en-US');

/** The calendar's key for a dataset, as v1's `_cal_key`: the slash becomes a dash. */
export const calKey = (dataset: string) => dataset.replace(/\//g, '-');

// ── The universe (v1 control.js 234-333) ─────────────────────────────────────────────────────────────────────────

/** The applied universe: the offered tier sets that are on, the groups, the names typed by hand. */
export type Applied = { on: Record<string, boolean>; include: string[]; hand: string[] };

/** v1's own browser keys, so the same browser on the same origin keeps one choice. */
export const UNIVERSE_KEY = 'rc-ctl-universe';
export const HAND_KEY = 'rc-ctl-hand';
const TICKER = /^[A-Z0-9.\-/]{1,12}$/;

export function offered(u: Universe): USet[] {
  return u.sets.filter((s) => s.offered);
}

/** The universe as the server says, then as this browser applied it (a stored set the page does not offer is
 * ignored; one with no offered set left falls back to the server's). */
export function restoreApplied(u: Universe, read: (key: string) => string | null): Applied {
  const base: Applied = {
    on: Object.fromEntries(offered(u).map((s) => [s.key, s.on])),
    include: u.include.filter((g) => g.on).map((g) => g.key),
    hand: [],
  };
  try {
    const hand = JSON.parse(read(HAND_KEY) ?? '[]') as unknown;
    if (Array.isArray(hand)) base.hand = hand.filter((x): x is string => typeof x === 'string' && TICKER.test(x));
  } catch {
    /* nothing kept */
  }
  try {
    const kept = JSON.parse(read(UNIVERSE_KEY) ?? 'null') as { sets?: unknown; include?: unknown } | null;
    if (kept && Array.isArray(kept.sets) && Array.isArray(kept.include) && offered(u).some((s) => (kept.sets as unknown[]).includes(s.key))) {
      base.on = Object.fromEntries(offered(u).map((s) => [s.key, (kept.sets as unknown[]).includes(s.key)]));
      base.include = u.include.filter((g) => (kept.include as unknown[]).includes(g.key)).map((g) => g.key);
    }
  } catch {
    /* nothing kept */
  }
  return base;
}

export function storeApplied(u: Universe, a: Applied, write: (key: string, value: string) => void): void {
  write(HAND_KEY, JSON.stringify(a.hand));
  write(UNIVERSE_KEY, JSON.stringify({ sets: offered(u).filter((s) => a.on[s.key]).map((s) => s.key), include: a.include }));
}

/** Every offered set, every group and no hand names: the daily run, which a press asks with no scope. */
export function isDefault(u: Universe, a: Applied): boolean {
  return offered(u).every((s) => a.on[s.key]) && a.include.length === u.include.length && a.hand.length === 0;
}

/** A request's scope from a set of picks (v1 `scopeOf`): A as a tier, both parts of B as tier B, one part of B by its
 * names, plus the hand names and the groups. */
export function scopeOf(u: Universe, on: Record<string, boolean>, a: Applied): { tiers: string[]; names: string[]; include: string[] } {
  const tiers: string[] = [];
  let names = [...a.hand];
  if (on.A) tiers.push('A');
  if (on.E && on.R) tiers.push('B');
  else for (const k of ['E', 'R']) if (on[k]) names = names.concat(u.tickers[k] ?? []);
  return { tiers, names, include: [...a.include] };
}

/** "A · operating + B · ETF + CEF · 6,073 names + 2 by hand" */
export function sumWords(u: Universe, on: Record<string, boolean>, hand: readonly string[]): { n: number; words: string } {
  const sets = offered(u).filter((s) => on[s.key]);
  const n = sets.reduce((t, s) => t + (s.n ?? 0), 0);
  const label = sets.length ? sets.map((s) => s.label).join(' + ') : 'no tier set';
  return { n, words: `${label} · ${fmt(n)} names${hand.length ? ` + ${hand.length} by hand` : ''}` };
}

export function sameApplied(a: Applied, b: Applied): boolean {
  const keys = new Set([...Object.keys(a.on), ...Object.keys(b.on)]);
  return [...keys].every((k) => !!a.on[k] === !!b.on[k]) && [...a.include].sort().join() === [...b.include].sort().join() && a.hand.join() === b.hand.join();
}

/** Names typed by hand: split on space, comma or semicolon, upper-cased, kept once, only ticker-shaped. */
export function addNames(hand: readonly string[], typed: string): string[] {
  const out = [...hand];
  for (const raw of typed.split(/[\s,;]+/)) {
    const x = raw.trim().toUpperCase();
    if (x && TICKER.test(x) && !out.includes(x)) out.push(x);
  }
  return out;
}

// ── The Backfill calendar (v1 control.js 338-544) ────────────────────────────────────────────────────────────────

export type DayState = 'future' | 'nosess' | 'notoff' | 'missing' | 'partly' | 'filled';
export type Counts = { filled: number; partly: number; missing: number; notoff: number; offered: number };
const DAY = 864e5;
export const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const MONL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const D = (s: string) => new Date(`${s}T00:00:00Z`);
const key = (d: Date) => d.toISOString().slice(0, 10);
const pad = (n: number) => (n < 10 ? '0' : '') + n;
const lastDay = (y: number, m: number) => new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
export const hd = (s: string) => {
  const d = D(s);
  return `${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
};
export const pct = (a: number, b: number) => (b ? Math.round((a * 1000) / b) / 10 : 0);
/** v1's " (70.0%)" beside a count: one decimal always; nothing without a whole to divide by. */
export const shareOf = (n: unknown, whole: unknown) =>
  typeof n === 'number' && typeof whole === 'number' && whole > 0 ? ` (${((100 * n) / whole).toFixed(1)}%)` : '';
export const yesterday = (today: string) => key(new Date(D(today).getTime() - DAY));

/** The universe's names: the on sets' counts. */
export function uniN(u: Universe, on: Record<string, boolean>): number {
  return offered(u).filter((s) => on[s.key]).reduce((t, s) => t + (s.n ?? 0), 0);
}

/** One day's state: names with a bar that day, counted only in the sets the universe holds. */
export function dayState(c: Calendar, today: string, day: string, on: Record<string, boolean>, names: number): DayState {
  if (day >= today) return 'future';
  const dow = D(day).getUTCDay();
  if (dow === 0 || dow === 6 || c.holidays?.includes(day)) return 'nosess';
  if (day < c.from) return 'notoff';
  if (c.names_per_session) {
    const inSets = (per: Record<string, number> = {}) => Object.keys(per).reduce((n, k) => n + (on[k] ? per[k] : 0), 0);
    const n = inSets(c.names_per_session[day]);
    if (!n) return 'missing';
    const could = c.names_possible?.[day];
    return n >= 0.98 * (could ? inSets(could) : names) ? 'filled' : 'partly';
  }
  return (c.missing ?? []).includes(day) ? 'missing' : 'filled';
}

/** The rule of a day under the calendar's colours. A calendar without names per session knows only its missing days (#3064). */
export const dayRule = (c: Calendar): string =>
  `weekends and market holidays are not sessions${c.names_per_session ? '; a day is filled when 98% of the names with a stored price by then have one' : ''}`;

export function countRange(c: Calendar, today: string, a: string, b: string, on: Record<string, boolean>, names: number): Counts {
  const n = { filled: 0, partly: 0, missing: 0, notoff: 0, offered: 0 };
  for (let d = D(a); d <= D(b); d = new Date(d.getTime() + DAY)) {
    const s = dayState(c, today, key(d), on, names);
    if (s === 'filled' || s === 'partly' || s === 'missing' || s === 'notoff') n[s]++;
  }
  n.offered = n.filled + n.partly + n.missing;
  return n;
}

export function periodState(n: Counts): 'notoff' | 'future' | 'filled' | 'missing' | 'partly' {
  if (!n.offered) return n.notoff ? 'notoff' : 'future';
  if (n.filled === n.offered) return 'filled';
  if (!n.filled && !n.partly) return 'missing';
  return 'partly';
}

export function estimate(c: Calendar, sessions: number, names: number): { calls: number; how: string } {
  if (c.groups) return { calls: Math.ceil((names * sessions) / (c.page || 10000)), how: `${fmt(names)} names × ${fmt(sessions)} sessions ÷ ${fmt(c.page)} bars a page (the code's page size)` };
  const per = c.calls_per_session || 1;
  return { calls: sessions * per, how: `${fmt(sessions)} sessions × ${per} calls a session (the code's estimate)` };
}

export function nights(c: Calendar, calls: number): string {
  if (!c.cap) return 'no day cap';
  const room = Math.max(0, c.cap - (c.used || 0));
  const n = calls <= room ? 1 : 1 + Math.ceil((calls - room) / c.cap);
  return `${n} night${n > 1 ? 's' : ''} under ${c.provider}'s cap of ${fmt(c.cap)} a day (${fmt(c.used)} used today)`;
}

export type Level = { at: 'y' } | { at: 'm'; y: number } | { at: 'd'; y: number; m: number };
export type Cell = { blank: true } | { blank?: false; a: string; b: string; lab: string; kind: 'y' | 'm' | 'd'; y?: number; m?: number };

export function cells(c: Calendar, today: string, level: Level): Cell[] {
  const out: Cell[] = [];
  if (level.at === 'y') for (let y = +c.from.slice(0, 4); y <= +today.slice(0, 4); y++) out.push({ a: `${y}-01-01`, b: `${y}-12-31`, lab: `${y}`, kind: 'y', y });
  else if (level.at === 'm') for (let m = 0; m < 12; m++) out.push({ a: `${level.y}-${pad(m + 1)}-01`, b: `${level.y}-${pad(m + 1)}-${lastDay(level.y, m)}`, lab: MON[m], kind: 'm', m });
  else {
    const lead = (new Date(Date.UTC(level.y, level.m, 1)).getUTCDay() + 6) % 7;
    for (let d = 0; d < lead; d++) out.push({ blank: true });
    for (let d = 1; d <= lastDay(level.y, level.m); d++) {
      const k = `${level.y}-${pad(level.m + 1)}-${pad(d)}`;
      out.push({ a: k, b: k, lab: `${d}`, kind: 'd' });
    }
  }
  return out;
}

/** The picked range: a first press sets the start (and its cell's end until a second press), a second the end; an
 * end before the start swaps them (v1 `Cal.click`). */
export type Range = { a: string | null; b: string | null; aEnd: string | null };
export function pickCell(r: Range, a: string, b: string): Range {
  if (!r.a || r.b) return { a, b: null, aEnd: b };
  if (b < r.a) return { a, b: r.aEnd, aEnd: r.aEnd };
  return { ...r, b };
}

export function rangeOf(c: Calendar, today: string, r: Range): { lo: string; hi: string; picked: boolean; done: boolean } {
  const yest = yesterday(today);
  if (!r.a) return { lo: c.from, hi: yest, picked: false, done: false };
  const end = (r.b || r.aEnd) as string;
  return { lo: r.a < c.from ? c.from : r.a, hi: end > yest ? yest : end, picked: true, done: !!r.b };
}

/** What "Fill this range" sends (v1 `Cal.run`): the dates, and for a calendar by tier set the scope of the ticked
 * sets. */
export function rangeBody(u: Universe, c: Calendar, a: Applied, groups: Record<string, boolean>, lo: string, hi: string): Record<string, unknown> {
  const on = Object.fromEntries((c.sets ?? []).filter((s) => groups[s.k]).map((s) => [s.k, true]));
  const body: Record<string, unknown> = c.groups ? scopeOf(u, on, a) : {};
  body.backfill_from = lo;
  body.backfill_to = hi;
  return body;
}

// ── A press and its request (v1 `queue` / `follow`) ──────────────────────────────────────────────────────────────

export type PressState = { tone: 'q' | 'r' | 'd' | 'p' | 'f'; text: string; raw?: string } | null;

export async function sendRequest(dataset: string, body: unknown, get: typeof fetch = fetch): Promise<{ id: string } | { error: string }> {
  try {
    const response = await get(REQUEST_URL + dataset, {
      method: 'POST',
      headers: body === undefined ? { 'X-RC-Panel': 'v2' } : { 'X-RC-Panel': 'v2', 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let j: { id?: string | number; error?: string } = {};
    try {
      j = (await response.json()) as typeof j;
    } catch {
      /* the status says it */
    }
    if (response.status === 202 && j.id !== undefined) return { id: String(j.id) };
    return { error: j.error ?? `refused · HTTP ${response.status}` };
  } catch {
    return { error: 'could not reach the dashboard' };
  }
}

const nth = (n: number) => n + (n === 1 ? 'st' : n === 2 ? 'nd' : n === 3 ? 'rd' : 'th');

/** One read of the queue for a request: its state words, and whether to read again. */
export function queueState(q: { active?: { id: unknown; status: string; note?: string | null }[]; finished?: { id: unknown; status: string; note?: string | null }[] }, id: string): { state: PressState; again: boolean } {
  const active = q.active ?? [];
  const pos = active.findIndex((x) => String(x.id) === id);
  const row = pos >= 0 ? active[pos] : (q.finished ?? []).find((x) => String(x.id) === id);
  if (!row) return { state: { tone: 'q', text: 'queued · the queue no longer lists it' }, again: false };
  if (row.status === 'queued') return { state: { tone: 'q', text: `queued · ${nth(pos + 1)} in line` }, again: true };
  if (row.status === 'running') return { state: { tone: 'r', text: 'running' }, again: true };
  if (row.status === 'done') return { state: { tone: 'd', text: `done · ${row.note || 'see the queue in the board above'}` }, again: false };
  if (row.status === 'skipped') return { state: { tone: 'p', text: `skipped · ${row.note || 'see the queue in the board above'}` }, again: false };
  return { state: row.note ? { tone: 'f', text: row.status, raw: row.note } : { tone: 'f', text: `${row.status} · see the open problems of its file` }, again: false };
}
