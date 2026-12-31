/**
 * The dashboard's jobs on every screen, v1's sidebar badges, run line and status strip (SH3, SH4, SH8, SH19 to SH21):
 * a badge on each board a job writes, one line at the foot that names the running job, and the board read again when a
 * job that writes it has ended. v1 covered the board while a job ran; here the board stays readable.
 *
 * `JobsProvider` stands at the root of the page and asks `/api/jobs`: every 2 seconds while a job runs, as v1, every 15
 * otherwise, and never while the page is hidden. A screen drawn without it shows none of this and asks nothing.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { amsterdamTime, plainDays } from '../format/format';
import { JOB_STARTED, JOB_URL, ownJobs } from '../screener/refresh';
import { Dialog } from './primitives';

export type Job = {
  id: string;
  module: string;
  status: string;
  produces?: string[];
  phase?: string | null;
  started_at?: string | null;
  cancellable?: boolean;
  cancel_requested?: boolean;
  error?: string | null;
  message?: string | null;
};
export type Facts = {
  data_as_of: string | null;
  last_run?: string | null;
  timer?: { last_run: string; kind: string; text: string; on: boolean } | null;
};
type Said = { ok: boolean; text: string };
type Lane = { jobs: readonly Job[]; said: Said | null; tickers: number | null; ask: (job: Job) => void; hush: () => void };

const API = '/api/v1/proxy/api/';
const JOB_ENDED = 'rc-job-ended';
const BUSY_MS = 2_000;
const IDLE_MS = 15_000;

const active = (job: Job) => job.status === 'queued' || job.status === 'running';
/** v1's Welcome tab is v2's dashboard. */
const boardOf = (tab: string) => (tab === 'module_welcome' ? 'dashboard' : tab);
const tabOf = (board: string) => (board === 'dashboard' ? 'module_welcome' : board === 'settings' ? 'module_settings' : board);
export const writes = (job: Job, board: string) => (job.produces ?? []).some((tab) => boardOf(tab) === board);

/** v1's badge: its word, its title, and whether a press may cancel the job. */
export function badgeOf(job: Job): { text: string; title: string; cancel: boolean } {
  if (job.status === 'queued') return { text: 'queued ✕', title: 'Queued: press to cancel', cancel: true };
  if (job.cancel_requested === true) return { text: 'stopping…', title: 'Stopping at the next safe point', cancel: false };
  if (job.cancellable !== true) return { text: 'running…', title: 'Running: this job cannot stop early', cancel: false };
  return { text: 'running… ✕', title: 'Running: press to cancel (it stops at the next safe point)', cancel: true };
}

/** v1's overlay sentence: the running job first, else the first one that waits, and how many more there are. */
export function runLine(jobs: readonly Job[], nowMs: number): string {
  const job = jobs.find((j) => j.status === 'running') ?? jobs[0];
  if (job === undefined) return '';
  const more = jobs.length > 1 ? ` · +${jobs.length - 1} more` : '';
  if (job.status === 'queued') return `Queued behind another job…${more}`;
  const what = job.phase && job.phase !== job.module ? `${job.module} · ${job.phase}` : job.module;
  const s = Math.round((nowMs - Date.parse(job.started_at ?? '')) / 1000);
  const since = !(s >= 0) ? '' : s < 90 ? ` · ${s}s` : ` · ${Math.floor(s / 60)}m ${s % 60}s`;
  return `Running ${what}${since}${job.cancel_requested === true ? ' · stopping at the next safe point' : ''}${more}`;
}

const LaneContext = createContext<Lane | null>(null);
export const useLane = () => useContext(LaneContext);

/** Reads the board again when a job that writes it has ended. A job this screen started itself is its own to follow,
 * until the screen is left. */
export function useJobEnds(board: string, reread: () => void, alsoOwn = false): void {
  useEffect(() => {
    const ended = (event: Event) => {
      const job = (event as CustomEvent<Job>).detail;
      if (writes(job, board) && (alsoOwn || !ownJobs.has(job.id))) reread();
    };
    window.addEventListener(JOB_ENDED, ended);
    return () => window.removeEventListener(JOB_ENDED, ended);
  });
  useEffect(() => () => ownJobs.clear(), []);
}

async function get<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(API + path, { cache: 'no-store' });
    return response.ok ? ((await response.json()) as T) : null;
  } catch {
    return null; // the lane keeps what it has; the board says itself when the door is down
  }
}

export function JobsProvider({ children }: { children: ReactNode }) {
  const [jobs, setJobs] = useState<readonly Job[]>([]);
  const [said, setSaid] = useState<Said | null>(null);
  const [tickers, setTickers] = useState<number | null>(null);
  const [asked, ask] = useState<Job | null>(null);

  useEffect(() => {
    let turn = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Jobs that ended before the page opened are old news; `null` until the first answer.
    let seen: Set<string> | null = null;
    let ran: readonly Job[] = [];
    const look = async () => {
      const mine = ++turn;
      clearTimeout(timer);
      if (document.hidden) return;
      const list = (await get<{ jobs?: Job[] }>('jobs'))?.jobs;
      if (mine !== turn) return;
      if (list !== undefined) {
        const over = list.filter((job) => !active(job));
        // The list keeps the last 50 jobs: one that fell off it while the page was hidden has ended too.
        const gone = ran.filter((job) => !list.some((j) => j.id === job.id)).map((job) => ({ ...job, status: 'done' }));
        for (const job of [...gone, ...(seen === null ? [] : over.filter((j) => seen?.has(j.id) === false))]) {
          if (job.status === 'cancelled') continue;
          const own = ownJobs.has(job.id);
          if (job.status !== 'done') {
            if (!own) setSaid({ ok: false, text: `${job.module}: run failed: ${job.error ?? 'unknown'}` });
          } else {
            if (job.message && !own) setSaid({ ok: true, text: job.message });
            window.dispatchEvent(new CustomEvent(JOB_ENDED, { detail: job }));
          }
        }
        ran = list.filter(active);
        seen = new Set(over.map((job) => job.id));
        setJobs(ran);
      }
      timer = setTimeout(() => void look(), list?.some(active) === true ? BUSY_MS : IDLE_MS);
    };
    const again = () => void look();
    again();
    void get<{ count?: number }>('universe').then((body) => setTickers(body?.count ?? null));
    window.addEventListener(JOB_STARTED, again);
    document.addEventListener('visibilitychange', again);
    return () => {
      turn = -1;
      clearTimeout(timer);
      window.removeEventListener(JOB_STARTED, again);
      document.removeEventListener('visibilitychange', again);
    };
  }, []);

  const cancel = async (job: Job) => {
    ask(null);
    let error: string | null = null;
    try {
      const response = await fetch(`${JOB_URL}${encodeURIComponent(job.id)}/cancel`, { method: 'POST', headers: { 'X-RC-Panel': 'v2' } });
      const body = (await response.json().catch(() => ({}))) as { ok?: boolean; error?: string; detail?: string };
      if (body.ok !== true) error = body.error ?? body.detail ?? `HTTP ${response.status}`;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
    setSaid(error === null ? null : { ok: false, text: `Cannot cancel: ${error}` });
    window.dispatchEvent(new Event(JOB_STARTED)); // look now, not at the next tick
  };

  const hush = useCallback(() => setSaid(null), []);
  const lane = useMemo<Lane>(() => ({ jobs, said, tickers, ask, hush }), [jobs, said, tickers, hush]);
  return (
    <LaneContext.Provider value={lane}>
      {children}
      {asked !== null && (
        <Dialog
          title={asked.status === 'running' ? 'Cancel this running job?' : 'Cancel this queued job?'}
          onDismiss={() => ask(null)}
          actions={
            <>
              <button type="button" className="rc-button" onClick={() => ask(null)}>Keep it</button>
              <button type="button" className="rc-button" data-variant="primary" onClick={() => void cancel(asked)}>Cancel the job</button>
            </>
          }
        >
          <p className="rc-dialog-text">{`${asked.module}${asked.status === 'running' ? ': it stops at the next safe point; work already written stays.' : ''}`}</p>
        </Dialog>
      )}
    </LaneContext.Provider>
  );
}

/** The badge under a board's name in the rail, while a job that writes the board waits or runs. */
export function JobBadge({ board }: { board: string }) {
  const lane = useLane();
  const job = lane?.jobs.find((j) => writes(j, board));
  if (lane === null || job === undefined) return null;
  const badge = badgeOf(job);
  return badge.cancel ? (
    <button type="button" className="rc-job-badge" data-rc="job-badge" title={badge.title} onClick={() => lane.ask(job)}>{badge.text}</button>
  ) : (
    <span className="rc-job-badge" data-rc="job-badge" title={badge.title}>{badge.text}</span>
  );
}

const day = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', day: 'numeric', month: 'short' }).format(new Date(iso));

/** The strip under the status bar: what runs, then v1's header facts of the open board. */
export function JobLane({ board }: { board: string }) {
  const lane = useLane();
  const on = lane !== null;
  const [read, setRead] = useState<{ board: string; facts: Facts } | null>(null);
  const [turn, setTurn] = useState(0);
  useJobEnds(board, () => setTurn((n) => n + 1), true);
  useEffect(() => {
    if (!on || board === '') return;      // a page of no board (the ticker page) has no data date to ask for (#3367)
    let live = true;
    void get<Facts>(`data_asof/${encodeURIComponent(tabOf(board))}?timer=1`).then((facts) => live && facts !== null && setRead({ board, facts }));
    return () => {
      live = false;
    };
  }, [on, board, turn]);
  if (lane === null) return null;
  const facts = read?.board === board ? read.facts : null;
  const cancel = lane.jobs.find((job) => badgeOf(job).cancel && job.status === 'running') ?? lane.jobs.find((job) => badgeOf(job).cancel);
  return (
    <div className="rc-joblane" data-rc="job-lane" data-live={lane.jobs.length > 0 || lane.said !== null || undefined}>
      {lane.jobs.length > 0 && <span className="rc-statusbar-running" role="status">{runLine(lane.jobs, Date.now())}</span>}
      {cancel !== undefined && <button type="button" className="rc-button" title={badgeOf(cancel).title} onClick={() => lane.ask(cancel)}>Cancel</button>}
      {lane.said !== null && (
        <span className="rc-joblane-said" data-tone={lane.said.ok ? 'amber' : 'neg'} role="status">
          {lane.said.text} <button type="button" className="rc-icon-button" aria-label="Close" onClick={lane.hush}>×</button>
        </span>
      )}
      <span className="rc-statusbar-spacer" />
      <span>US-listed only</span>
      {lane.tickers !== null && <span>Universe: {lane.tickers === 0 ? 'not fetched yet' : `${lane.tickers.toLocaleString('en-US')} tickers cached`}</span>}
      {facts !== null && (
        <span data-rc="data-date" title={facts.data_as_of ? 'Newest data this board is computed against' : 'This board reads the store and has no single data date'}>
          Data: {plainDays(facts.data_as_of ?? 'n/a')}
        </span>
      )}
      {facts?.last_run && <span>Last run: {day(facts.last_run)} {amsterdamTime(Date.parse(facts.last_run))}</span>}
      {facts?.timer && (
        <span data-rc="timed-run" data-tone={facts.timer.kind === 'ok' || facts.timer.kind === 'running' ? undefined : facts.timer.kind === 'red' ? 'neg' : 'amber'}>
          Last timed run: {day(facts.timer.last_run)} {amsterdamTime(Date.parse(facts.timer.last_run))} · {facts.timer.text}
        </span>
      )}
    </div>
  );
}
