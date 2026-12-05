/** Fetch and build per DuckDB: the v2 Settings section that mirrors the Grafana RC group (#1318).
 *
 * avo, 5 Dec 2026: the RC group of the Grafana board controls fetch and build per DuckDB, and v2 Settings is its
 * mirror. At 14:33 he accepted the mock on one condition: "hepsi ayni yerde olmali" — every column stands in the
 * same place for every DuckDB. So this file turns the dashboard's two answers into one row per file with the same
 * six cells, and `StoresPanel` draws them on one grid of fixed tracks.
 *
 * The two answers, both read through the door's proxy (class Read):
 *
 * - `GET /api/build/kinds` — per served file: the Amsterdam hours its sources are fetched at (`null` is every hour
 *   at `:45`), the next fetch, and its `file-<kind>` switch.
 * - `GET /api/automations` — the registry's tasks with the server timer's own `last_run` and `next_run`
 *   (`managed: "system"` on homesrv). The build time shown is the **timer's** next start, not the registry's text:
 *   on 5 Dec the two differed (prices 06:05 vs 12:25, sec reads 01:10 vs 02:35) and avo said the timer is the
 *   truth ("Mock timer'ı esas alsın").
 */

export type KindRow = {
  kind: string;
  hours: number[] | null;
  next_fetch: string | null;
  error?: string | null;
  switch_on?: boolean;
};

export type AutomationRow = {
  name: string;
  schedule?: string;
  after?: string | null;
  state?: string;
  result_kind?: string;
  last_run?: string | null;
  next_run?: string | null;
};

export type LastRun = { at: string | null; tone: 'ok' | 'bad' | 'running' | 'none' };

export type StoreRow = {
  kind: string;
  /** `07:45, 22:45`, `every hour :45`, or `—` for a file nothing fetches. */
  fetch: string;
  /** The build timer's start, Amsterdam: the next run's time of day, else the registry's own time. */
  build: string;
  /** `night chain 2 of 6`, or `on its own`. */
  order: string;
  last: LastRun;
  /** The file switch, or `null` where the file has none the board may press. */
  on: boolean | null;
  /** Shown on hover: the next fetch and the next build, so the row's times can be checked against the timers. */
  title: string;
};

/** The rows' order (avo's mock, 5 Dec 2026): market first, then the night chain in its own order, then the two
 * files built on their own timers. A served file this list does not name is drawn after them, never dropped. */
export const ORDER = ['market', 'options', 'spine', 'fundamentals', 'ownership', 'sec_forms', 'delisted', 'prices', 'sec_reads'] as const;

/** The files with a switch the board may press (home-server `rcfetch.SWITCHED`). */
export const SWITCHED = new Set(['market', 'spine', 'ownership', 'prices', 'fundamentals', 'options']);

/** Every file's build task: `RC-Build-<Kind>` (`core/automations.py`), and the SEC reads' own task. */
export function buildTask(kind: string): string {
  if (kind === 'sec_reads') return 'RC-SEC-Read';
  return `RC-Build-${kind
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join('-')}`;
}

const TZ = 'Europe/Amsterdam';

function clock(iso: string): string | null {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  return new Intl.DateTimeFormat('en-GB', { timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(ms);
}

function dayClock(iso: string): string | null {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: TZ,
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(ms);
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return `${get('day')} ${get('month')} ${get('hour')}:${get('minute')}`;
}

export function fetchText(kind: KindRow | undefined): string {
  if (kind === undefined) return '—';
  if (kind.error) return 'not readable';
  if (kind.hours === null || kind.hours.length === 0) return 'every hour :45';
  return kind.hours.map((hour) => `${String(hour).padStart(2, '0')}:45`).join(', ');
}

function scheduleClock(schedule: string | undefined): string | null {
  const match = /\b(\d{2}:\d{2})\b/.exec(schedule ?? '');
  return match ? match[1] : null;
}

/** The night chain, followed from its head through each build task's `after`. */
export function chainOf(tasks: ReadonlyMap<string, AutomationRow>): string[] {
  const byAfter = new Map<string, string>();
  for (const task of tasks.values()) {
    if (task.after && task.name.startsWith('RC-Build-') && task.after.startsWith('RC-Build-')) byAfter.set(task.after, task.name);
  }
  const heads = [...byAfter.keys()].filter((name) => !tasks.get(name)?.after);
  if (heads.length !== 1) return [];
  const chain = [heads[0]];
  for (let next = byAfter.get(heads[0]); next !== undefined && !chain.includes(next); next = byAfter.get(next)) chain.push(next);
  return chain;
}

function lastRun(task: AutomationRow | undefined): LastRun {
  if (task === undefined) return { at: null, tone: 'none' };
  if (task.state === 'running' || task.result_kind === 'running') return { at: task.last_run ?? null, tone: 'running' };
  if (!task.last_run) return { at: null, tone: 'none' };
  return { at: task.last_run, tone: task.result_kind === 'red' ? 'bad' : task.result_kind === 'ok' ? 'ok' : 'none' };
}

export function lastText(last: LastRun): string {
  const when = last.at ? dayClock(last.at) : null;
  if (last.tone === 'running') return when ? `running since ${when}` : 'running';
  if (when === null) return 'never ran';
  return last.tone === 'bad' ? `${when} · failed` : last.tone === 'ok' ? `${when} · ok` : when;
}

export function storeRows(kinds: readonly KindRow[], automations: readonly AutomationRow[]): StoreRow[] {
  const byKind = new Map(kinds.map((row) => [row.kind, row]));
  const tasks = new Map(automations.map((row) => [row.name, row]));
  const chain = chainOf(tasks);
  const names = [...ORDER.filter((kind) => byKind.has(kind) || tasks.has(buildTask(kind)))];
  for (const row of kinds) if (!names.includes(row.kind as (typeof ORDER)[number])) names.push(row.kind as (typeof ORDER)[number]);

  return names.map((kind) => {
    const fetched = byKind.get(kind);
    const task = tasks.get(buildTask(kind));
    const at = chain.indexOf(buildTask(kind));
    const build = (task?.next_run ? clock(task.next_run) : null) ?? scheduleClock(task?.schedule) ?? '—';
    const nextFetch = fetched?.next_fetch ? dayClock(fetched.next_fetch) : null;
    const nextBuild = task?.next_run ? dayClock(task.next_run) : null;
    return {
      kind,
      fetch: kind === 'sec_reads' ? '—' : fetchText(fetched),
      build,
      order: task === undefined ? '—' : at >= 0 ? `night chain ${at + 1} of ${chain.length}` : 'on its own',
      last: lastRun(task),
      on: SWITCHED.has(kind) ? fetched?.switch_on !== false : null,
      title: `next fetch ${nextFetch ?? '—'} · next build ${nextBuild ?? '—'}`,
    };
  });
}
