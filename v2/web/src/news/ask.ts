/** "Get headlines" (v1 `tqAsk`, `tqWait`): asks IBKR for one stock's headlines and follows the ask to its end. When
 * another stock's ask is running (409) it follows that one, then asks once for this one. */
import { JOB_URL, RUN_URL } from '../screener/refresh';

const LOOKS = 120;
type Reply = { job_id?: string; error?: string; message?: string; detail?: string; job?: { status?: string; error?: string | null } };
const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Null when the ask ended (what IBKR said is stored with the headlines) or nobody waits for it any more (`alive`), else
 * the sentence for the box. */
export async function askHeadlines(ticker: string, alive: () => boolean, pause: (ms: number) => Promise<void> = wait, again = false): Promise<string | null> {
  let r: Response;
  let started: Reply;
  try {
    r = await fetch(`${RUN_URL}news_ticker`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'news' },
      body: JSON.stringify({ ticker }),
    });
    started = (await r.json().catch(() => ({}))) as Reply;
  } catch {
    return 'Could not reach the dashboard.';
  }
  if (typeof started.job_id !== 'string') return started.message ?? started.error ?? started.detail ?? 'The request did not start.';
  for (let n = 0; n <= LOOKS; n += 1) {
    if (!alive()) return null;
    const job = await fetch(JOB_URL + encodeURIComponent(started.job_id), { cache: 'no-store' })
      .then(async (x) => ((await x.json()) as Reply).job)
      .catch(() => null);
    if (job?.status === 'done' || job?.status === 'error' || job?.status === 'cancelled') {
      if (!alive()) return null;
      if (r.status === 409) return again ? "IBKR was busy with another stock: press 'Get headlines' again." : askHeadlines(ticker, alive, pause, true);
      return job.status === 'done' ? null : `The request failed: ${job.error ?? job.status}`;
    }
    await pause(job === null ? 2000 : 1000);
  }
  return "IBKR has not answered yet: press 'Get headlines' again later.";
}
