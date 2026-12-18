import { describe, expect, it, vi } from 'vitest';

import { feedLine, marketOpen } from './LiveScreen';
import { QuoteStore, quotesUrl, startPolling, type Feed, type Frame } from './quotes';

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
});

describe('quotesUrl', () => {
  it('sends seq and what the screen needs', () => {
    expect(quotesUrl(7, { list: '1-buyume-motoru' })).toBe('/api/v1/quotes?since=7&list=1-buyume-motoru');
    expect(quotesUrl(0, { list: null, board: 'module_swing_potential' })).toBe('/api/v1/quotes?since=0&board=module_swing_potential');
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

describe('a 204 after a down frame (#2352 PD-rc-a-2-F3)', () => {
  it("puts the door's last feed back", async () => {
    vi.useFakeTimers();
    const { store, run } = manual();
    const frame: Frame = { seq: 3, feed: LIVE, quotes: {} };
    const answers = [
      () => Promise.resolve(new Response(JSON.stringify(frame), { status: 200 })),
      () => Promise.reject(new Error('offline')),
      () => Promise.resolve(new Response(null, { status: 204 })),
    ];
    let n = 0;
    const fetchFn = vi.fn(() => answers[n++]()) as unknown as typeof fetch;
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
    expect(store.feed).toEqual(LIVE);
  });
});

describe('feedLine', () => {
  it('names the down moment, a stale ingest, a closed market and a live feed', () => {
    expect(feedLine(LIVE, false, true, null).text).toBe('Connecting to the live feed');
    expect(feedLine({ ...LIVE, state: 'down', since: '0' }, true, true, null).tone).toBe('amber');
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
});
