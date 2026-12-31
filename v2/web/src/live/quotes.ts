/** The live quotes, kept outside React (#1765, plan section 4 rule 7).
 *
 * The door pushes frames over `GET /api/v1/quotes/stream`; where it cannot, one poller asks the door `GET /api/v1/quotes?since=<seq>&list=<id>&board=<key>` once a second (#1764): the
 * answer is the quotes that moved since `seq`, or 204. The poll also tells the door what this screen needs live
 * (Brain, 6 Dec 2026 19:15): the ingest builds the set from it, so there is no subscribe call and nothing to
 * replay on reconnect. Frames land in a buffer and are applied once per animation frame; each price cell
 * subscribes to its own symbol (`useSyncExternalStore`), so a quote that moved repaints its row and nothing else.
 */
import { useSyncExternalStore } from 'react';

export interface Quote {
  last?: number;
  bid?: number;
  ask?: number;
  vol?: number;
  ts: number; // the ingest's receipt time, seconds
  seq: number;
}

export interface Feed {
  state: 'live' | 'down' | 'stale';
  since: string;
  lines_used: string;
  last_error: string;
  not_live: Record<string, string>;
  /** False on a New York holiday; the door knows the calendar, this screen only the clock. */
  trading_day?: boolean | null;
  /** When today's session ends, epoch seconds: 13:00 in New York on a half day. Null without a session. */
  closes?: number | null;
  /** The two sessions before today, the newest first (`2026-12-23`): a day's change is measured from the one before it. */
  prior?: readonly [string, string] | null;
}

export interface Frame {
  seq: number;
  feed: Feed;
  quotes: Record<string, Quote>;
}

export const POLL_MS = 1_000;
/** A request without an answer by then has failed: a network that went silently would leave it open for minutes. */
export const LIMIT_MS = 5_000;
/** A hidden tab gets no animation frame; past this many waiting frames they are applied at once. */
const MAX_WAITING = 64;
const NO_FEED: Feed = { state: 'down', since: '', lines_used: '', last_error: '', not_live: {} };

type Listener = () => void;

export class QuoteStore {
  seq = 0;
  feed: Feed = NO_FEED;
  /** `true` once the door answered at all; before that the screen says it is connecting, not that the feed is down. */
  reached = false;
  private quotes = new Map<string, Quote>();
  private bySymbol = new Map<string, Set<Listener>>();
  private feedListeners = new Set<Listener>();
  private pending: Frame[] = [];
  private scheduled = false;

  constructor(private readonly schedule: (flush: () => void) => void = defaultSchedule) {}

  quote(sym: string): Quote | undefined {
    return this.quotes.get(sym);
  }

  /** A frame from the door; applied on the next animation frame together with any others that arrived. */
  push(frame: Frame): void {
    this.pending.push(frame);
    if (this.pending.length >= MAX_WAITING) this.flush();
    else if (!this.scheduled) {
      this.scheduled = true;
      this.schedule(() => this.flush());
    }
  }

  flush(): void {
    this.scheduled = false;
    const frames = this.pending;
    this.pending = [];
    if (frames.length === 0) return;
    const moved = new Set<string>();
    for (const frame of frames) {
      // An old, empty answer. A feed that is not live is news at any number: Redis was emptied and counts again.
      if (frame.seq < this.seq && this.feed.state === 'live' && frame.feed.state === 'live' && Object.keys(frame.quotes).length === 0) continue;
      this.seq = frame.seq;
      this.feed = frame.feed;
      for (const [sym, q] of Object.entries(frame.quotes)) {
        const old = this.quotes.get(sym);
        // Never step a cell back to an older quote. A lower number with a later time is new: Redis was emptied and counts again.
        if (old !== undefined && old.seq >= q.seq && old.ts >= q.ts) continue;
        this.quotes.set(sym, q);
        moved.add(sym);
      }
    }
    this.reached = true;
    for (const sym of moved) this.bySymbol.get(sym)?.forEach((fn) => fn());
    this.feedListeners.forEach((fn) => fn());
  }

  subscribe(sym: string, fn: Listener): () => void {
    let set = this.bySymbol.get(sym);
    if (set === undefined) this.bySymbol.set(sym, (set = new Set()));
    set.add(fn);
    return () => {
      set.delete(fn);
    };
  }

  subscribeFeed(fn: Listener): () => void {
    this.feedListeners.add(fn);
    return () => {
      this.feedListeners.delete(fn);
    };
  }
}

function defaultSchedule(flush: () => void): void {
  if (typeof requestAnimationFrame === 'function') requestAnimationFrame(flush);
  else setTimeout(flush, 0);
}

export function useQuote(store: QuoteStore, sym: string): Quote | undefined {
  return useSyncExternalStore(
    (fn) => store.subscribe(sym, fn),
    () => store.quote(sym),
  );
}

export function useFeed(store: QuoteStore): { feed: Feed; reached: boolean } {
  const feed = useSyncExternalStore(
    (fn) => store.subscribeFeed(fn),
    () => store.feed,
  );
  return { feed, reached: store.reached };
}

/** What a screen needs live: a watch list, a board, the one ticker it opened (which also gets its bars), and that
 * ticker again as `flow` while its option flow is on screen. */
export interface Need {
  list?: string | null;
  board?: string | null;
  sym?: string | null;
  flow?: string | null;
}

/** The URL one poll or stream asks: the store's `seq`, and what this screen needs live. */
export function quotesUrl(seq: number, need: Need, path = '/api/v1/quotes'): string {
  const q = new URLSearchParams({ since: String(seq) });
  if (need.list) q.set('list', need.list);
  if (need.board) q.set('board', need.board);
  if (need.sym) q.set('sym', need.sym);
  if (need.flow) q.set('flow', need.flow);
  return `${path}?${q.toString()}`;
}

/** The signal of one request, aborted after `ms`; `end()` closes it, answered or not. */
export function limited(ms = LIMIT_MS): { signal: AbortSignal; end: () => void } {
  const request = new AbortController();
  const timer = setTimeout(() => request.abort(), ms);
  return {
    signal: request.signal,
    end: () => {
      clearTimeout(timer);
      request.abort();
    },
  };
}

/** Poll until `stop()`. One request at a time; a failed one is the feed being away for this screen, not a crash. */
export function startPolling(
  store: QuoteStore,
  need: () => Need,
  fetchFn: typeof fetch = fetch,
): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let request: ReturnType<typeof limited>;
  // After a failure everything is asked for again: a 204 would leave the down feed made up here on screen (#2352 PD-rc-a-2-F3).
  // That feed may also come from the poll before this one, for another ticker.
  let failed = store.feed.state !== 'live';
  const down = (why: string): Frame => {
    failed = true;
    const { trading_day, closes, prior } = store.feed; // the calendar still holds while the door is away
    return { seq: store.seq, feed: { ...NO_FEED, trading_day, closes, prior, last_error: why }, quotes: {} };
  };
  const tick = async () => {
    request = limited();
    let frame: Frame | null = null;
    try {
      const resp = await fetchFn(quotesUrl(failed ? 0 : store.seq, need()), { cache: 'no-store', signal: request.signal });
      if (resp.status === 200) frame = (await resp.json()) as Frame;
      failed = false;
      if (resp.status !== 200 && resp.status !== 204) frame = down(`door ${resp.status}`);
    } catch {
      frame = down('door unreachable');
    }
    request.end();
    if (stopped) return; // the stream speaks now, or the screen is gone: this answer is late
    if (frame !== null) store.push(frame);
    timer = setTimeout(tick, POLL_MS);
  };
  void tick();
  return () => {
    stopped = true;
    request.end();
    if (timer !== undefined) clearTimeout(timer);
  };
}

/** The door sends a frame at least every 10 s, so a longer silence is a dead stream, not a quiet market. */
export const SILENCE_MS = 15_000;

/** How long the poll stands in before the stream is asked for again. */
export const STREAM_RETRY_MS = 30_000;

/** Listen until `stop()`. The door ends each stream after 300 s and the browser reconnects by itself, with the last
 * frame's id. A refused (503) or silent stream hands over to the poll, and is asked for again every `STREAM_RETRY_MS`. */
export function startStream(store: QuoteStore, need: Need, poll: typeof startPolling = startPolling): () => void {
  if (typeof EventSource === 'undefined') return poll(store, () => need);
  let source: EventSource;
  let stopPoll: (() => void) | undefined;
  let timer: ReturnType<typeof setTimeout>;
  const fallBack = () => {
    clearTimeout(timer);
    source.close();
    stopPoll ??= poll(store, () => need);
    timer = setTimeout(listen, STREAM_RETRY_MS);
  };
  const wait = () => {
    clearTimeout(timer);
    timer = setTimeout(fallBack, SILENCE_MS);
  };
  const listen = () => {
    const mine = (source = new EventSource(quotesUrl(store.seq, need, '/api/v1/quotes/stream')));
    mine.onmessage = (event: MessageEvent<string>) => {
      wait();
      stopPoll?.(); // the stream speaks, so the poll stands down; not before, or a refusal would leave a gap
      stopPoll = undefined;
      store.push(JSON.parse(event.data) as Frame);
    };
    mine.onerror = () => {
      if (mine.readyState === EventSource.CLOSED) fallBack();
    };
    wait();
  };
  listen();
  return () => {
    clearTimeout(timer);
    source.close();
    stopPoll?.();
  };
}
