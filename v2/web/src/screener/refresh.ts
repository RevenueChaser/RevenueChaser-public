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

type Answer = { ok?: boolean; error?: string; message?: string; remedy?: string; job_id?: string; job?: { status?: string; error?: string | null } };

async function read(response: Response): Promise<Answer> {
  try {
    return (await response.json()) as Answer;
  } catch {
    return {};
  }
}

/** The dashboard's own words for a refusal: a locked store says who holds it in `message` and what to do in `remedy`
 * (`app/dashboard.py` `_store_locked`). */
const said = (answer: Answer): string | undefined =>
  [answer.message ?? answer.error, answer.remedy].filter((part) => typeof part === 'string').join(' ') || undefined;

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Runs the press to its end: `null` when the job is done, otherwise the sentence for the notice. */
export async function runRefresh(
  /** The dashboard's run route after `/run/`: a screener's is in its kit; Value Chain's is its model-only `/refresh`
   * (avo "5A": the door forwards only that one; its plain run Fetches and stays Guarded). */
  route: string,
  fetchFn: typeof fetch = fetch,
  pause: (ms: number) => Promise<void> = wait,
): Promise<string | null> {
  try {
    const response = await fetchFn(RUN_URL + route, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-RC-Panel': 'v2' },
      body: 'no_fetch=1',
    });
    const started = await read(response);
    if (!response.ok || typeof started.job_id !== 'string') return `Refresh refused: ${said(started) ?? `HTTP ${response.status}`}`;
    for (;;) {
      await pause(POLL_MS);
      const poll = await fetchFn(JOB_URL + encodeURIComponent(started.job_id), { cache: 'no-store' });
      const answer = await read(poll);
      if (!poll.ok) return `Refresh failed: ${said(answer) ?? `HTTP ${poll.status}`}`;
      const status = answer.job?.status ?? '';
      if (status === 'done') return null;
      if (ENDED.includes(status)) return `Refresh failed: ${answer.job?.error ?? status}`;
    }
  } catch (error) {
    return `Refresh failed: ${error instanceof Error ? error.message : String(error)}`;
  }
}
