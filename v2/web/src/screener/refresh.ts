/** The toolbar's REFRESH press (owner decision D7 = B, 10 Dec 2026), for the board whose route the caller names.
 *
 * v1's own job route through the door's proxy: `POST /run/<module>` with `no_fetch=1` (model only, no
 * network, as v1's "Refresh Tab"), then `GET /api/job/<id>` until the job ends. A refusal or a failed job comes back
 * as the dashboard's own words, so the screen can say why (contract §8: never a silent no-op).
 */
export const RUN_URL = '/api/v1/proxy/run/';
export const JOB_URL = '/api/v1/proxy/api/job/';
const POLL_MS = 2000;
const ENDED = ['done', 'error', 'cancelled'];

type Answer = { ok?: boolean; error?: string; detail?: string; job_id?: string; job?: { status?: string; error?: string | null; message?: string | null } };
/** How a job ended: whether it is done, and what there is to say (a failure's sentence, or the job's own message). */
/** The jobs this page started: their screen says how they end and reads itself again, so the job lane does not. */
export const ownJobs = new Set<string>();
/** Told to the job lane (`components/jobs.tsx`), so that it looks now. */
export const JOB_STARTED = 'rc-job-started';
export type Ended = { ok: boolean; said: string | null };

async function read(response: Response): Promise<Answer> {
  try {
    return (await response.json()) as Answer;
  } catch {
    return {};
  }
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Runs the press to its end: `null` when the job is done, otherwise the sentence for the notice. */
export async function runRefresh(
  /** The dashboard's run route after `/run/`: a screener's is in its kit; Value Chain's is its model-only `/refresh`
   * (avo "5A": the door forwards only that one; its plain run Fetches and stays Guarded). */
  route: string,
  fetchFn: typeof fetch = fetch,
  pause: (ms: number) => Promise<void> = wait,
  /** The press in a word, for its refusals ("Refresh refused: ..."). */
  word = 'Refresh',
  /** The job's status at every look: `queued`, `running`. */
  onStatus?: (status: string) => void,
): Promise<string | null> {
  const ended = await runJob(route, 'no_fetch=1', word, onStatus, fetchFn, pause);
  return ended.ok ? null : ended.said;
}

/** Starts the job of `route` with `body` and follows it to its end. */
export async function runJob(
  route: string,
  body: string,
  word: string,
  onStatus?: (status: string) => void,
  fetchFn: typeof fetch = fetch,
  pause: (ms: number) => Promise<void> = wait,
  /** A refusal that names the job already running is that job's to follow, as v1's Recount does. */
  join = false,
): Promise<Ended> {
  const failed = (said: string): Ended => ({ ok: false, said });
  try {
    const response = await fetchFn(RUN_URL + route, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-RC-Panel': 'v2' },
      body,
    });
    const started = await read(response);
    const joined = join && response.status === 409;
    if (!(response.ok || joined) || typeof started.job_id !== 'string') return failed(`${word} refused: ${started.error ?? started.detail ?? `HTTP ${response.status}`}`);
    ownJobs.add(started.job_id);
    globalThis.dispatchEvent?.(new Event(JOB_STARTED));
    for (;;) {
      await pause(POLL_MS);
      const poll = await fetchFn(JOB_URL + encodeURIComponent(started.job_id), { cache: 'no-store' });
      const answer = await read(poll);
      if (!poll.ok) return failed(`${word} failed: ${answer.error ?? `HTTP ${poll.status}`}`);
      const status = answer.job?.status ?? '';
      onStatus?.(status);
      if (status === 'done') return { ok: true, said: answer.job?.message ?? null };
      if (ENDED.includes(status)) return failed(`${word} failed: ${answer.job?.error ?? status}`);
    }
  } catch (error) {
    return failed(`${word} failed: ${error instanceof Error ? error.message : String(error)}`);
  }
}
