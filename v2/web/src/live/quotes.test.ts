import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { feedLine, marketOpen } from './LiveScreen';
import { BARS_MS, lastIsForming, startBars, type Bars } from './bars';
import { LIMIT_MS, POLL_MS, QuoteStore, quotesUrl, SILENCE_MS, startPolling, startStream, STREAM_RETRY_MS, type Feed, type Frame } from './quotes';

const LIVE: Feed = { state: 'live', since: '1', lines_used: '3', last_error: '', not_live: {} };

function manual() {
  let pending: (() => void) | null = null;
  const store = new QuoteStore((flush) => {
    pending = flush;
  });
  return { store, run: () => pending?.() };
}

describe('QuoteStore', () => {
  it('applies frames once per animation frame and wakes only the symbols that moved', () => {
    const { store, run } = manual();
    const a = vi.fn();
    const b = vi.fn();
    store.subscribe('A', a);
    store.subscribe('B', b);
    store.push({ seq: 1, feed: LIVE, quotes: { A: { last: 10, ts: 100, seq: 1 } } });
    store.push({ seq: 2, feed: LIVE, quotes: { A: { last: 11, ts: 101, seq: 2 } } });
    expect(a).not.toHaveBeenCalled();
    run();
    expect(a).toHaveBeenCalledTimes(1);
    expect(b).not.toHaveBeenCalled();
    expect(store.quote('A')?.last).toBe(11);
    expect(store.seq).toBe(2);
  });

  it('never steps a cell back to an older quote', () => {
    const { store, run } = manual();
    store.push({ seq: 5, feed: LIVE, quotes: { A: { last: 12, ts: 105, seq: 5 } } });
    store.push({ seq: 5, feed: LIVE, quotes: { A: { last: 9, ts: 99, seq: 3 } } });
    run();
    expect(store.quote('A')?.last).toBe(12);
  });

  it('takes a lower number with a later time: Redis was emptied and counts from the start', () => {
    const { store, run } = manual();
    store.push({ seq: 500, feed: LIVE, quotes: { A: { last: 12, ts: 105, seq: 500 } } });
    store.push({ seq: 2, feed: LIVE, quotes: { A: { last: 9, ts: 200, seq: 2 } } });
    run();
    expect(store.quote('A')?.last).toBe(9);
    expect(store.seq).toBe(2); // the next question starts from the new count
  });

  it('hears that the feed went down with an emptied Redis, and drops an old live answer that says nothing', () => {
    const { store, run } = manual();
    store.push({ seq: 500, feed: LIVE, quotes: { A: { last: 12, ts: 105, seq: 500 } } });
    store.push({ seq: 499, feed: LIVE, quotes: {} });
    run();
    expect(store.seq).toBe(500);
    store.push({ seq: 0, feed: { ...LIVE, state: 'down' }, quotes: {} });
    run();
    expect(store.feed.state).toBe('down');
    expect(store.seq).toBe(0);
  });

  it('applies a long run of frames without waiting for a repaint: a hidden tab gets none', () => {
    const { store } = manual();
    for (let seq = 1; seq <= 64; seq += 1) store.push({ seq, feed: LIVE, quotes: { A: { last: seq, ts: seq, seq } } });
    expect(store.quote('A')?.last).toBe(64);
  });
});

describe('quotesUrl', () => {
  it('sends seq and what the screen needs', () => {
    expect(quotesUrl(7, { list: '1-buyume-motoru' })).toBe('/api/v1/quotes?since=7&list=1-buyume-motoru');
    expect(quotesUrl(0, { list: null, board: 'module_swing_potential' })).toBe('/api/v1/quotes?since=0&board=module_swing_potential');
    expect(quotesUrl(7, { list: 'x', sym: 'BRK.B' }, '/api/v1/quotes/stream')).toBe('/api/v1/quotes/stream?since=7&list=x&sym=BRK.B');
    expect(quotesUrl(7, { sym: 'BRK.B', flow: 'BRK.B' })).toBe('/api/v1/quotes?since=7&sym=BRK.B&flow=BRK.B');
  });
});

describe('startPolling', () => {
  it('pushes a 200 frame, ignores a 204 and turns a failure into a down feed', async () => {
    vi.useFakeTimers();
    const { store, run } = manual();
    const frame: Frame = { seq: 3, feed: LIVE, quotes: { A: { last: 1, ts: 1, seq: 3 } } };
    const answers = [
      () => Promise.resolve(new Response(JSON.stringify(frame), { status: 200 })),
      () => Promise.resolve(new Response(null, { status: 204 })),
      () => Promise.reject(new Error('offline')),
    ];
    const urls: string[] = [];
    const fetchFn = vi.fn((url: string) => {
      urls.push(url);
      return answers[urls.length - 1]();
    }) as unknown as typeof fetch;
    const stop = startPolling(store, () => ({ list: 'x' }), fetchFn);
    await vi.advanceTimersByTimeAsync(0);
    run();
    expect(store.quote('A')?.last).toBe(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(urls[1]).toBe('/api/v1/quotes?since=3&list=x');
    await vi.advanceTimersByTimeAsync(1_000);
    run();
    stop();
    vi.useRealTimers();
    expect(store.feed.state).toBe('down');
    expect(store.feed.last_error).toBe('door unreachable');
    expect(store.quote('A')?.last).toBe(1); // a failed poll keeps the last prices on screen
  });
});

describe('after a failed poll (#2352 PD-rc-a-2-F3)', () => {
  it('asks for everything, so the answer is never an empty 204', async () => {
    vi.useFakeTimers();
    const { store, run } = manual();
    const frame: Frame = { seq: 3, feed: LIVE, quotes: {} };
    const answers = [
      () => Promise.resolve(new Response(JSON.stringify(frame), { status: 200 })),
      () => Promise.reject(new Error('offline')),
      () => Promise.resolve(new Response(JSON.stringify(frame), { status: 200 })),
    ];
    const urls: string[] = [];
    const fetchFn = vi.fn((url: string) => {
      urls.push(url);
      return answers[urls.length - 1]();
    }) as unknown as typeof fetch;
    const stop = startPolling(store, () => ({ list: 'x' }), fetchFn);
    await vi.advanceTimersByTimeAsync(0);
    run();
    await vi.advanceTimersByTimeAsync(1_000);
    run();
    expect(store.feed.state).toBe('down');
    await vi.advanceTimersByTimeAsync(1_000);
    run();
    stop();
    vi.useRealTimers();
    expect(urls[2]).toBe('/api/v1/quotes?since=0&list=x');
    expect(store.feed).toEqual(LIVE);
  });

  it('asks for everything too when the feed was down before this poll began, for another ticker', async () => {
    vi.useFakeTimers();
    const { store, run } = manual();
    store.push({ seq: 3, feed: { ...LIVE, state: 'down', last_error: 'door unreachable' }, quotes: {} });
    run();
    const urls: string[] = [];
    const fetchFn = vi.fn((url: string) => {
      urls.push(url);
      return Promise.resolve(new Response(null, { status: 204 }));
    }) as unknown as typeof fetch;
    const stop = startPolling(store, () => ({ sym: 'B' }), fetchFn);
    await vi.advanceTimersByTimeAsync(0);
    stop();
    vi.useRealTimers();
    expect(urls).toEqual(['/api/v1/quotes?since=0&sym=B']);
  });

  it('comes back from its own down frame when an emptied Redis answers with nothing yet', () => {
    const { store, run } = manual();
    store.push({ seq: 500, feed: { ...LIVE, state: 'down' }, quotes: {} });
    run();
    store.push({ seq: 0, feed: LIVE, quotes: {} });
    run();
    expect(store.feed.state).toBe('live');
  });
});

/** A network that went silently: no answer, no error, only the caller's own abort ends the request. */
const silent = () =>
  vi.fn((_: string, init: RequestInit) => new Promise((_ok, fail) => init.signal!.addEventListener('abort', () => fail(new Error('aborted')))));

describe('a request without an answer', () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it('fails after five seconds, for the prices and for the bars', async () => {
    const { store, run } = manual();
    store.push({ seq: 3, feed: LIVE, quotes: {} });
    run();
    const quotes = silent();
    const bars = silent();
    const stops = [startPolling(store, () => ({ sym: 'A' }), quotes as unknown as typeof fetch), startBars('A', vi.fn(), bars as unknown as typeof fetch)];
    await vi.advanceTimersByTimeAsync(4_999);
    run();
    expect(store.feed.state).toBe('live');
    await vi.advanceTimersByTimeAsync(1);
    run();
    expect(store.feed.last_error).toBe('door unreachable');
    await vi.advanceTimersByTimeAsync(1_000);
    expect(quotes).toHaveBeenCalledTimes(2);
    expect(bars).toHaveBeenCalledTimes(2);
    stops.forEach((stop) => stop());
  });

  it('is aborted by the stop and says nothing more', async () => {
    const { store, run } = manual();
    store.push({ seq: 3, feed: LIVE, quotes: {} });
    run();
    const fetchFn = silent();
    startPolling(store, () => ({ sym: 'A' }), fetchFn as unknown as typeof fetch)();
    expect(fetchFn.mock.calls[0][1].signal!.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(LIMIT_MS + POLL_MS);
    run();
    expect(store.feed.state).toBe('live');
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });
});

describe('feedLine', () => {
  it('names the down moment, a stale ingest, a closed market and a live feed', () => {
    expect(feedLine(LIVE, false, true, null).text).toBe('Connecting to the live feed');
    expect(feedLine({ ...LIVE, state: 'down', since: '0' }, true, true, null).tone).toBe('amber');
    expect(feedLine({ ...LIVE, state: 'down', since: '1766437200', last_error: 'connect: refused' }, true, true, null).text).toBe(
      'Feed down since 22:00 · connect: refused',
    );
    expect(feedLine({ ...LIVE, state: 'stale' }, true, true, null).text).toMatch(/stale/);
    expect(feedLine(LIVE, true, false, null).text).toBe('Market closed');
    expect(feedLine(LIVE, true, true, null).text).toBe('Live · 3 lines');
  });
});

describe('marketOpen', () => {
  it('is New York 09:30-16:00 on a weekday', () => {
    expect(marketOpen(Date.parse('2026-12-04T15:00:00Z'))).toBe(true); // Fri 10:00 New York
    expect(marketOpen(Date.parse('2026-12-04T14:00:00Z'))).toBe(false); // Fri 09:00
    expect(marketOpen(Date.parse('2026-12-04T21:30:00Z'))).toBe(false); // Fri 16:30
    expect(marketOpen(Date.parse('2026-12-06T16:00:00Z'))).toBe(false); // Sunday
  });

  it('ends when the door says: 13:00 on a half day', () => {
    const closes = Date.parse('2026-12-24T18:00:00Z') / 1000;
    expect(marketOpen(Date.parse('2026-12-24T17:59:59Z'), closes)).toBe(true);
    expect(marketOpen(Date.parse('2026-12-24T18:00:00Z'), closes)).toBe(false);
    expect(marketOpen(Date.parse('2026-12-24T14:00:00Z'), closes)).toBe(false); // not open yet
    expect(marketOpen(Date.parse('2026-12-24T18:00:00Z'), null)).toBe(true); // an older door says nothing
  });
});

class FakeEvents {
  static readonly CLOSED = 2;
  static last: FakeEvents;
  readyState = 0;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn(() => {
    this.readyState = 2;
  });
  constructor(readonly url: string) {
    FakeEvents.last = this;
  }
}

describe('startStream', () => {
  const stopPoll = vi.fn();
  const poll = vi.fn(() => stopPoll) as unknown as typeof startPolling & ReturnType<typeof vi.fn>;
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('EventSource', FakeEvents);
    vi.clearAllMocks();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('applies frames and leaves a dropped connection to the browser', () => {
    const { store, run } = manual();
    const stop = startStream(store, { list: 'x', sym: 'A' }, poll);
    expect(FakeEvents.last.url).toBe('/api/v1/quotes/stream?since=0&list=x&sym=A');
    FakeEvents.last.onmessage?.({ data: JSON.stringify({ seq: 4, feed: LIVE, quotes: { A: { last: 7, ts: 1, seq: 4 } } }) });
    run();
    expect(store.quote('A')?.last).toBe(7);
    FakeEvents.last.onerror?.(); // still CONNECTING: EventSource tries again by itself
    expect(poll).not.toHaveBeenCalled();
    stop();
    vi.advanceTimersByTime(SILENCE_MS * 2);
    expect(poll).not.toHaveBeenCalled();
  });

  it('polls once when the door refuses the stream, and stops the poll with it', () => {
    const stop = startStream(manual().store, { sym: 'A' }, poll);
    FakeEvents.last.readyState = FakeEvents.CLOSED; // a 503
    FakeEvents.last.onerror?.();
    vi.advanceTimersByTime(SILENCE_MS * 2);
    expect(poll).toHaveBeenCalledTimes(1);
    stop();
    expect(stopPoll).toHaveBeenCalledTimes(1);
  });

  it('polls when no frame came for longer than the heartbeat', () => {
    const stop = startStream(manual().store, { sym: 'A' }, poll);
    vi.advanceTimersByTime(SILENCE_MS - 1);
    FakeEvents.last.onmessage?.({ data: JSON.stringify({ seq: 1, feed: LIVE, quotes: {} }) });
    vi.advanceTimersByTime(SILENCE_MS - 1);
    expect(poll).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(poll).toHaveBeenCalledTimes(1);
    expect(FakeEvents.last.close).toHaveBeenCalled();
    stop();
  });

  it('asks for the stream again after a refusal, and ends the poll at its first frame', () => {
    const stop = startStream(manual().store, { sym: 'A' }, poll);
    const refused = FakeEvents.last;
    refused.readyState = FakeEvents.CLOSED;
    refused.onerror?.();
    vi.advanceTimersByTime(STREAM_RETRY_MS);
    expect(FakeEvents.last).not.toBe(refused);
    expect(stopPoll).not.toHaveBeenCalled();
    FakeEvents.last.onmessage?.({ data: JSON.stringify({ seq: 1, feed: LIVE, quotes: {} }) });
    expect(stopPoll).toHaveBeenCalledTimes(1);
    expect(poll).toHaveBeenCalledTimes(1);
    stop();
  });

  it('does not ask for the stream again once the screen is gone', () => {
    const stop = startStream(manual().store, { sym: 'A' }, poll);
    const refused = FakeEvents.last;
    refused.readyState = FakeEvents.CLOSED;
    refused.onerror?.();
    stop();
    vi.advanceTimersByTime(STREAM_RETRY_MS * 2);
    expect(FakeEvents.last).toBe(refused);
  });
});

describe('startBars', () => {
  const BARS: Bars = { t: [600, 660], o: [1, 2], h: [3, 3], l: [1, 1], c: [2, 1], v: [10, 20], ts: 700 };

  it('asks every second until the first bars, then every five, and drops an answer that lands after the stop', async () => {
    vi.useFakeTimers();
    const urls: string[] = [];
    const answers = [new Response('{}', { status: 404 }), new Response(JSON.stringify(BARS)), new Response(null, { status: 204 }), new Response(JSON.stringify(BARS))];
    const fetchFn = vi.fn((url: string) => {
      urls.push(url);
      return Promise.resolve(answers[urls.length - 1]);
    }) as unknown as typeof fetch;
    const seen = vi.fn();
    const stop = startBars('BRK.B', seen, fetchFn);
    await vi.advanceTimersByTimeAsync(0);
    expect(seen).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(seen).toHaveBeenCalledWith(BARS);
    await vi.advanceTimersByTimeAsync(4_999);
    expect(urls).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(urls[2]).toBe('/api/v1/bars/BRK.B?since=700');
    vi.advanceTimersByTime(5_000);
    stop();
    await vi.advanceTimersByTimeAsync(0);
    expect(seen).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it('asks every five seconds once ten answers brought no bars', async () => {
    vi.useFakeTimers();
    const fetchFn = vi.fn(() => Promise.resolve(new Response('{}', { status: 404 }))) as unknown as typeof fetch;
    const stop = startBars('AAA', vi.fn(), fetchFn);
    await vi.advanceTimersByTimeAsync(9_000);
    expect(fetchFn).toHaveBeenCalledTimes(10);
    await vi.advanceTimersByTimeAsync(4_999);
    expect(fetchFn).toHaveBeenCalledTimes(10);
    await vi.advanceTimersByTimeAsync(1);
    expect(fetchFn).toHaveBeenCalledTimes(11);
    stop();
    vi.useRealTimers();
  });

  it('calls the last bar forming only while its own minute ran', () => {
    const inside = 719_000;
    expect(lastIsForming(BARS, inside)).toBe(true);
    expect(lastIsForming({ ...BARS, ts: 720 }, inside)).toBe(false);
    expect(lastIsForming({ ...BARS, t: [] }, inside)).toBe(false);
  });

  it('does not say so once that minute is over: after the close no newer write comes', () => {
    expect(lastIsForming(BARS, 720_000 + BARS_MS - 1)).toBe(true); // its last trades may still be on their way
    expect(lastIsForming(BARS, 720_000 + BARS_MS)).toBe(false);
  });
});
