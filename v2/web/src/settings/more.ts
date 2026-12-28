/** The Database page's lower parts (#2190), v1's `_database_more` under the LLM writers: the need catalog, the
 * routes and the Board inputs. Read through the door (`/api/settings/needs`, `/api/settings/board-inputs`, both
 * READ), from the dashboard's flow cache. Nothing here sends a press. */
import { DAY_ONLY, dayText } from '../format/format';

export type NeedRow = {
  need: string;
  kind: string | null;
  table: string | null;
  dataset: string | null;
  day_column: string | null;
  max_lag: number | null;
  unit: string | null;
  ask_param: string | null;
  ask_required: boolean;
  declared: string[];
  planned: string[];
  state: string;
  newest_day: string | null;
  lag: number | null;
  rows: number | null;
  keys: number | null;
  error: string | null;
};
export type NeedRoute = { method: string; path: string; what: string; example?: string };
export type Needs = { read_at: string | null; catalog: NeedRow[]; counts: Record<string, number>; readers_error: string | null; routes: NeedRoute[] };

export type BoardRead = { from: string; name: string | null; table: string | null; to: string | null; planned: boolean; note: string | null };
export type SettingField = {
  key: string;
  label?: string;
  kind?: string;
  value: unknown;
  default?: unknown;
  overridden?: boolean;
  range?: string;
  choices?: unknown[][] | null;
};
export type FunnelStep = { key?: string; label?: string; count?: number | null; kind?: string; by_design?: boolean; link?: { tab?: string; label?: string } | null };
export type BoardCard = {
  key: string;
  label: string;
  state: string;
  error: string | null;
  as_of: string | null;
  price_basis: string | null;
  params: string[];
  window: Record<string, string | null>;
  funnel_steps: FunnelStep[];
  reads: BoardRead[];
  settings?: { inputs?: SettingField[]; fine?: SettingField[]; derived?: { label?: string; value?: unknown } | null };
};

/** `builtAt`, `rebuilding`, `staleError`: the age of the dashboard's model, whether a newer one is on its way, and why the last
 * rebuild failed. */
export type PartState<T> = { status: 'loading' } | { status: 'ready'; data: T; builtAt: string | null; rebuilding: boolean; staleError: string | null } | { status: 'down' } | { status: 'failed'; detail: string };

export const NEEDS_URL = '/api/v1/proxy/api/settings/needs';
export const BOARD_INPUTS_URL = '/api/v1/proxy/api/settings/board-inputs';

/** One part: a 504 or no answer is the door saying the dashboard is down; a 503 carries the dashboard's own line. */
export async function readPart<T>(url: string, pick: (body: Record<string, unknown>) => T | undefined, get: typeof fetch = fetch): Promise<PartState<T>> {
  try {
    const response = await get(url, { cache: 'no-store' });
    if (response.status === 504) return { status: 'down' };
    const body = (await response.json()) as Record<string, unknown>;
    const data = response.ok ? pick(body) : undefined;
    if (data === undefined) return { status: 'failed', detail: typeof body.error === 'string' ? body.error : `HTTP ${response.status}` };
    return {
      status: 'ready',
      data,
      builtAt: typeof body.built_at === 'string' ? body.built_at : null,
      rebuilding: body.rebuilding === true,
      staleError: body.stale === true ? String(body.error ?? 'unknown error') : null,
    };
  } catch {
    return { status: 'down' };
  }
}

export const pickNeeds = (body: Record<string, unknown>): Needs | undefined =>
  Array.isArray(body.catalog) && Array.isArray(body.routes) ? (body as unknown as Needs) : undefined;
export const pickBoards = (body: Record<string, unknown>): BoardCard[] | undefined =>
  Array.isArray(body.boards) ? (body.boards as BoardCard[]) : undefined;

/** The states a need can be in, v1's order (`needs_tab.STATES`). */
export const STATES = ['fresh', 'stale', 'missing', 'unreadable'] as const;
/** The served files, in the order v1 groups the catalog by (`needs_tab.SERVED_FILES`); anything else is `other`. */
export const SERVED_FILES = ['spine', 'prices', 'delisted', 'fundamentals', 'sec_forms', 'sec_reads', 'ownership', 'options', 'market'] as const;
const PROBLEM = ['unreadable', 'missing', 'stale'];

export function isProblem(row: NeedRow): boolean {
  return PROBLEM.includes(row.state) || !(STATES as readonly string[]).includes(row.state);
}

/** v1's grouping (#527): one group a served file, `other` last; the groups holding a stale, missing or unreadable
 * need first (each keeps the file order), and inside a group those rows lead in that order. */
export function catalogGroups(rows: readonly NeedRow[]): { file: string; rows: NeedRow[]; open: boolean }[] {
  const fileOf = (r: NeedRow) => ((SERVED_FILES as readonly string[]).includes(r.kind ?? '') ? (r.kind as string) : 'other');
  const rank = (r: NeedRow) => {
    const i = PROBLEM.indexOf(r.state);
    return i < 0 ? PROBLEM.length : i;
  };
  const groups = [...SERVED_FILES, 'other']
    .map((file) => ({ file, rows: rows.filter((r) => fileOf(r) === file).sort((a, b) => rank(a) - rank(b)) }))
    .filter((g) => g.rows.length > 0)
    .map((g) => ({ ...g, open: g.rows.some(isProblem) }));
  return [...groups.filter((g) => g.open), ...groups.filter((g) => !g.open)];
}

/** "≤ 2 sessions", or what a need with no date column is judged by (`needs_tab._fresh_rule`). */
export function freshRule(row: NeedRow): string {
  if (row.day_column === null) return 'no date: present or absent';
  const unit = row.unit === 'sessions' ? 'session' : 'day';
  return `≤ ${row.max_lag ?? '—'} ${unit}${row.max_lag === 1 ? '' : 's'}`;
}

export function lagWords(row: NeedRow): string | null {
  if (row.lag === null || row.lag === 0 || !['fresh', 'stale'].includes(row.state)) return null;
  const unit = row.unit === 'sessions' ? 'session' : 'day';
  return `${row.lag} ${unit}${row.lag === 1 ? '' : 's'} behind`;
}

export function countWords(rows: readonly NeedRow[]): string {
  const n = (s: string) => rows.filter((r) => r.state === s).length;
  const extra = ['missing', 'unreadable'].filter((s) => n(s) > 0).map((s) => ` · ${s} ${n(s)}`).join('');
  return `${rows.length} need${rows.length === 1 ? '' : 's'} · fresh ${n('fresh')} · stale ${n('stale')}${extra}`;
}

/** A setting's value as v1 writes it: a choice by its label, a number with its own digits, empty as "—". */
export function fieldValue(field: SettingField, value: unknown = field.value): string {
  if (value === null || value === undefined || value === '') return '—';
  const choice = field.choices?.find((c) => String(c[0]) === String(value));
  if (choice) return String(choice[1]);
  return typeof value === 'number' ? value.toLocaleString('en-US', { maximumFractionDigits: 6 }) : String(value);
}

/** The words a board card says for a state that is not "ok" (v1 `_board_card`). */
export function stateNote(card: BoardCard): { tone: 'neutral' | 'neg'; text: string } | null {
  if (card.state === 'not_rendered') return { tone: 'neutral', text: `${card.label} has not been rendered yet.` };
  if (card.state === 'no_funnel') return { tone: 'neutral', text: 'Rendered before funnel reporting.' };
  if (card.state === 'invalid' || card.state === 'error') return { tone: 'neg', text: `${card.label}: ${card.error ?? card.state}` };
  return null;
}

/** The one example the door opens: the catalog. An ask of a need is counted in the dashboard's request log, so its
 * example is printed and is no link. */
export const tryHref = (route: NeedRoute): string | null => (route.example === '/needs' ? `/api/v1/proxy${route.example}` : null);

/** v1's strip (`control_render.STALE_MINUTES`): how old the page's read may be before it says so. */
export const STALE_MINUTES = 60;
export function readAge(readMs: number, nowMs: number): { clock: string; stale: boolean } {
  const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', hour: '2-digit', minute: '2-digit' }).format(readMs);
  return { clock, stale: nowMs - readMs >= STALE_MINUTES * 60_000 };
}

/** A run time as avo reads it: day, month and Amsterdam clock ("13 Dec, 04:23"); a bare day has no clock ("11 Dec",
 * "11 Dec 2025" in another year). */
export function whenWords(iso: string | null, nowMs = Date.now()): string | null {
  if (!iso) return null;
  if (DAY_ONLY.test(iso)) return dayText(Date.parse(iso), nowMs);
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(ms);
}
