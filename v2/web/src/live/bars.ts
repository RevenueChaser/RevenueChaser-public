/** The bars of one opened ticker (#1684), polled from the door's `GET /api/v1/bars/<sym>`; daily ones from the prices store.
 *
 * The ingest streams bars only for a ticker a screen marks with `sym=` on its quotes request, so this read never
 * asks IBKR for anything: a 404 means the first answer is still on its way.
 */
import { limited } from './quotes';

export interface Bars {
  /** Bar start, epoch seconds; the columns are aligned. */
  t: number[];
  o: number[];
  h: number[];
  l: number[];
  c: number[];
  v: number[];
  /** The ingest's receipt time, seconds. */
  ts: number;
  /** Why there are no bars for this ticker, in IBKR's own words or the prices store's. */
  error?: string;
  /** With a choice (`indicators.ts`): the minutes of one candle, and when the last candle ends, epoch seconds. */
  tf?: number;
  end?: number | null;
  ind?: Indicator[];
  /** Daily candles: the newest session the store holds of any ticker, as `t`. */
  newest?: number | null;
}

/** One indicator as the door calculated it, its lines aligned with the bars. */
export interface Indicator {
  key: string;
  label: string;
  pane: 'price' | 'own';
  /** The first index from which it is settled; before it the seed still weighs. */
  from: number;
  series: { name: string; kind: 'line' | 'dashed' | 'hist'; v: (number | null)[] }[];
  range?: [number, number];
  guides?: number[];
  /** Why it has no numbers on these candles. */
  note?: string;
}

export const BARS_MS = 5_000;
/** One stored bar's length in seconds: the ingest streams minutes. */
const BAR_S = 60;
/** Until the first answer: a chart just opened should not wait a whole turn for it. */
export const FIRST_BARS_MS = 1_000;
/** A ticker without bars after this many answers (a fifth chart, or past the line cap) is asked for at the slow pace. */
const FIRST_TRIES = 10;

/** True while the last candle runs: its numbers will still move. The ingest wrote it before its end, and that end has
 * not passed by this screen's clock either, with one poll's grace for its last trades: after the close nothing
 * is written any more. */
export function lastIsForming(bars: Bars, nowMs: number): boolean {
  const last = bars.t.at(-1);
  if (last === undefined) return false;
  const end = bars.end ?? last + BAR_S;
  return bars.ts < end && nowMs < end * 1000 + BARS_MS;
}

/** `ask` is the choice (`indicators.ts` `query`); `onRefused` hears why the door does not take it. */
export function startBars(
  sym: string, onBars: (bars: Bars) => void, fetchFn: typeof fetch = fetch, ask = '', onRefused?: (why: string) => void,
): () => void {
  return startStored('bars', BARS_MS, sym, onBars, fetchFn, ask, onRefused);
}

/** A new session is stored once a day; a screen left open shows it within this. */
export const DAILY_MS = 15 * 60_000;
export const DAILY_RETRY_MS = 60_000;
/** The door gives the dashboard this long. */
const DAILY_LIMIT_MS = 15_000;

/** The stored daily candles of one ticker, read by the dashboard (`/api/live/v2/daily`) until `stop()`. It answers each
 * request at once, so a read without an answer is a fault: `onFailed` hears it, and it is tried again each minute. */
export function startDaily(
  sym: string, onBars: (bars: Bars) => void, fetchFn: typeof fetch, ask: string, onRefused: (why: string) => void, onFailed: () => void,
): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let request: ReturnType<typeof limited>;
  const read = async () => {
    request = limited(DAILY_LIMIT_MS);
    let next = DAILY_RETRY_MS;
    try {
      const resp = await fetchFn(`/api/v1/proxy/api/live/v2/daily?ticker=${encodeURIComponent(sym)}${ask}`, { cache: 'no-store', signal: request.signal });
      if (resp.status !== 200 && resp.status !== 400) throw new Error(`daily: ${resp.status}`);
      const got = (await resp.json()) as Bars;
      if (stopped) return;
      if (resp.status === 200) onBars(got);
      else onRefused(got.error ?? 'refused');
      next = DAILY_MS;
    } catch {
      if (!stopped) onFailed();
    }
    request.end();
    if (!stopped) timer = setTimeout(read, next);
  };
  void read();
  return () => {
    stopped = true;
    request.end();
    clearTimeout(timer);
  };
}

/** Poll what the ingest stored for one ticker until `stop()`. `onNew` hears every new answer; a failed read keeps
 * the last one on screen. */
export function startStored<T extends { ts: number }>(
  kind: 'bars' | 'flow',
  everyMs: number,
  sym: string,
  onNew: (stored: T) => void,
  fetchFn: typeof fetch = fetch,
  ask = '',
  onRefused?: (why: string) => void,
): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let since = 0;
  let tries = 0;
  let request: ReturnType<typeof limited>;
  const tick = async () => {
    tries += 1;
    request = limited();
    try {
      const resp = await fetchFn(`/api/v1/${kind}/${encodeURIComponent(sym)}?since=${since}${ask}`, { cache: 'no-store', signal: request.signal });
      if (resp.status === 200) {
        const stored = (await resp.json()) as T;
        if (stopped) return;
        since = stored.ts;
        onNew(stored);
      } else if (resp.status === 400) {
        const { detail } = (await resp.json()) as { detail: string };
        if (!stopped) onRefused?.(detail);
      }
    } catch {
      // The feed line above the table already says the door is away.
    }
    request.end();
    if (!stopped) timer = setTimeout(tick, since === 0 && tries < FIRST_TRIES ? FIRST_BARS_MS : everyMs);
  };
  void tick();
  return () => {
    stopped = true;
    request.end();
    if (timer !== undefined) clearTimeout(timer);
  };
}
