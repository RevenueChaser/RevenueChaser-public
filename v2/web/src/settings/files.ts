/** What v1 draws of the served files and of their control, as data (`module_settings/v2_parts.py`, built with the Data
 * flow): `/api/settings/files` for the Database page, `/api/settings/control` for Fetch/Health. The words come from the
 * server; the example rows are read from `/api/settings/sample/<table>` when a table opens. */
import { plainDays } from '../format/format';

export type Column = readonly [name: string, type: string];
export type Build = {
  file: string;
  mode: string;
  mode_note: string | null;
  built: string;
  parquet: string;
  audit: string;
  audit_found: string | null;
  audit_at: string | null;
  differs: boolean;
  owed: string | null;
};
export type Step = {
  step: number;
  label: string;
  dataset: string;
  state: string;
  role: string;
  role_words: string;
  cadence: string;
  next: string;
  limits: string | null;
  checked: string;
  source_as_of: string;
  sources: string[];
  from: { step: number; dataset: string }[];
  tables: string[];
  raw: string;
  parquet: string;
};
export type Reader = { group: string; board: string; tables: string[]; needs: string[]; planned: boolean; writes: string | null; also_reads: string[] };
export type SampleHead = { table: string; built: boolean; notes: string[]; columns: { name: string; type: string; from: string | null }[] };
export type FileTable = { name: string; columns: Column[] };
export type ServedFile = {
  name: string;
  words: string;
  path: string;
  roots: { raw: string; parquet: string; ssd: string };
  walked: string;
  steps: Step[];
  tables: FileTable[];
  readers: { line: string; boards: Reader[] };
  samples: SampleHead[];
};
export type BoardFile = { name: string; path: string; also: string[]; words: string; tables: FileTable[] };
export type FilesPart = {
  read_at: string | null;
  builds: { live: string; owed: string; rows: Build[] };
  files: ServedFile[];
  board_files: { line: string; files: BoardFile[] };
};

export type Health = {
  dataset: string;
  coverage: { share: number | null; target: number | null; text: string; ok: boolean | null } | null;
  open: number;
  issues: { kind: string; detail: string; key: string; since: string }[];
  runs: { when: string | null; result: string | null; as_of: string | null; rows: string; calls: string; note: string | null }[];
};
export type StockFilter = { name: string; label: string; on: boolean | null; words: string };
export type ControlPart = {
  read_at: string | null;
  errors: { table: string; where: string; error: string }[];
  gateway: { state: string; ok: boolean; words: string; login: boolean };
  filters: StockFilter[];
  walked: string;
  files: { name: string; open: number; datasets: Health[] }[];
};

const API = '/api/v1/proxy/api/';
export const FILES_URL = `${API}settings/files`;
export const CONTROL_URL = `${API}settings/control`;
const LOGIN_URL = `${API}settings/ibkr-login`;

export const pickFiles = (body: Record<string, unknown>): FilesPart | undefined =>
  Array.isArray(body.files) && body.builds !== undefined && body.board_files !== undefined ? (body as unknown as FilesPart) : undefined;
export const pickControl = (body: Record<string, unknown>): ControlPart | undefined =>
  Array.isArray(body.files) && Array.isArray(body.filters) && body.gateway !== undefined ? (body as unknown as ControlPart) : undefined;

/** One table as the page shows it: a line a column, with where its values come from and the example rows beside it. A
 * table without an example block shows its columns alone. */
export function structure(file: ServedFile): { name: string; built: boolean; sampled: boolean; notes: string[]; columns: { name: string; type: string; from: string | null }[] }[] {
  return file.tables.map((table) => {
    const sample = file.samples.find((s) => s.table === table.name);
    return sample
      ? { name: table.name, built: sample.built, sampled: true, notes: sample.notes, columns: sample.columns }
      : { name: table.name, built: true, sampled: false, notes: [], columns: table.columns.map(([name, type]) => ({ name, type, from: null })) };
  });
}

export type Sample = { columns: string[]; rows: unknown[][] };
type Said<T> = { data: T } | { error: string };

async function ask<T>(url: string, pick: (body: Record<string, unknown>) => T | undefined, init: RequestInit, get: typeof fetch): Promise<Said<T>> {
  try {
    const response = await get(url, { cache: 'no-store', ...init });
    const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    const data = response.ok ? pick(body) : undefined;
    return data !== undefined ? { data } : { error: typeof body.error === 'string' ? body.error : `HTTP ${response.status}` };
  } catch {
    return { error: 'could not reach the dashboard' };
  }
}

/** Five rows of one table. `kept`: this hour's rows when the dashboard has them; without it the file is read again. */
export const readSample = (table: string, kept: boolean, get: typeof fetch = fetch): Promise<Said<Sample>> =>
  ask(`${API}settings/sample/${encodeURIComponent(table)}${kept ? '?cached=1' : ''}`, (body) =>
    Array.isArray(body.columns) && Array.isArray(body.rows)
      ? { columns: (body.columns as { name: string }[]).map((c) => c.name), rows: body.rows as unknown[][] }
      : undefined, {}, get);

/** An example cell: an empty one says so, a list or an object as its text. */
export const cellWords = (value: unknown): string =>
  value === null || value === undefined ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);

/** The gateway's login address, asked at the press; anything that is not a web address is refused. */
export const readLogin = (get: typeof fetch = fetch): Promise<Said<string>> =>
  ask(LOGIN_URL, (body) => (typeof body.url === 'string' && /^https?:\/\//.test(body.url) ? body.url : undefined), { method: 'POST', headers: { 'X-RC-Panel': 'v2' } }, get);

/** One board's stock filter turned on or off, v1's own switch route; the answer is the state asked for, once the store took it. */
export const pressFilter = (name: string, on: boolean, get: typeof fetch = fetch): Promise<Said<boolean>> =>
  ask(`${API}build/switch/${encodeURIComponent(name)}`, (body) => (body.ok === true ? on : undefined), {
    method: 'POST',
    headers: { 'X-RC-Panel': 'v2', 'Content-Type': 'application/json' },
    body: JSON.stringify({ on }),
  }, get);

// ── The scheduled tasks (`/api/automations`, v1's Automations) ─────────────────────────────────────────────────────

export type Automation = {
  name: string;
  label: string;
  description: string;
  command: string;
  schedule: string | null;
  settings: string | null;
  tables_written?: string[];
  offpeak_gated?: boolean;
  managed?: string | null;
  unit?: string | null;
  log_path: string;
  log_tail?: string[];
  state: string;
  result_kind?: string;
  result_text?: string | null;
  last_run?: string | null;
  next_run?: string | null;
  missed_runs?: number;
  last_success_age?: string | null;
};
export type Automations = { available: boolean; rows: Automation[] };
export const AUTOMATIONS_URL = `${API}automations`;
export const pickAutomations = (body: Record<string, unknown>): Automations | undefined =>
  Array.isArray(body.rows) ? (body as unknown as Automations) : undefined;

type Tone = 'neutral' | 'pos' | 'amber' | 'neg';
const STATES: Record<string, [string, Tone]> = {
  not_installed: ['Not installed', 'neutral'],
  disabled: ['Disabled', 'amber'],
  enabled: ['Enabled', 'pos'],
  running: ['Running', 'amber'],
  unavailable: ['Scheduler unavailable', 'amber'],
  error: ['Scheduler error', 'neg'],
};
const RESULTS: Record<string, Tone> = { ok: 'pos', running: 'amber', warn: 'amber', red: 'neg' };
export const stateOf = (row: Automation): [string, Tone] => STATES[row.state] ?? [row.state, 'neutral'];
export const resultTone = (row: Automation): Tone => RESULTS[row.result_kind ?? ''] ?? 'neutral';

/** The clock of a schedule: "after <task>" and the list of days stand in the opened row (v1 `autoWhen`). */
export const clockWords = (row: Automation): string =>
  (row.schedule ?? '').replace(/\s*,\s*after .*$/, '').replace(/^weekly\s+.*?\s(\d{1,2}:\d{2}\s+\(local\))$/, 'weekly $1');
/** The scheduler's stamp as date and clock (v1 `autoNext`). */
export const stampWords = (stamp: string | null | undefined): string => plainDays(stamp?.includes('T') ? stamp.replace('T', ' ').slice(0, 16) : (stamp ?? ''));
