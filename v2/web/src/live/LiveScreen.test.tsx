/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import LiveScreen from './LiveScreen';
import type { Feed } from './quotes';

/** jsdom has no EventSource, so the screen polls: one stubbed `fetch` is the whole door. */
const OPEN_HOURS = new Date('2026-12-22T16:00:00Z');
const TS = OPEN_HOURS.getTime() / 1000 - 5;
const LIVE: Feed = { state: 'live', since: '1', lines_used: '1', last_error: '', not_live: {} };

function door(watchlists: Response, feed: Feed = LIVE, ts = TS) {
  vi.stubGlobal('fetch', (url: string) => {
    if (url.includes('/watchlists')) return Promise.resolve(watchlists);
    if (url.includes('/quotes')) {
      return Promise.resolve(new Response(JSON.stringify({ seq: 1, feed, quotes: { AAA: { last: 10, ts, seq: 1 } } })));
    }
    return Promise.resolve(new Response('{}', { status: 404 }));
  });
}

const lists = (tickers: string[]) =>
  new Response(JSON.stringify({ ok: true, lists: [{ id: 'one', name: 'One', group: 'One', count: tickers.length, tickers }] }));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(OPEN_HOURS);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('LiveScreen', () => {
  it('says the watch lists could not be read, instead of reading forever', async () => {
    door(new Response('', { status: 502 }));
    render(<LiveScreen />);
    expect(await screen.findByText(/The watch lists could not be read/)).toBeTruthy();
    expect(screen.queryByText(/Reading the watch lists/)).toBeNull();
  });

  it('says that no list holds a ticker', async () => {
    door(lists([]));
    render(<LiveScreen />);
    expect(await screen.findByText(/No watch list has a ticker yet/)).toBeTruthy();
  });

  it('marks a price live only while the feed is', async () => {
    door(lists(['AAA']));
    const { container, unmount } = render(<LiveScreen />);
    await waitFor(() => expect(container.querySelectorAll('.rc-live-mark')).toHaveLength(2)); // the row and the chart's head
    unmount();

    door(lists(['AAA']), { ...LIVE, state: 'down', since: '1' });
    const down = render(<LiveScreen />).container;
    await waitFor(() => expect(down.querySelectorAll('.rc-live-age')).toHaveLength(2));
    expect(down.querySelector('.rc-live-mark')).toBeNull();
  });

  it('never marks a price of an earlier day live, and names its day', async () => {
    door(lists(['AAA']), LIVE, TS - 86_400);
    const { container } = render(<LiveScreen />);
    await waitFor(() => expect(container.querySelectorAll('.rc-live-age')).toHaveLength(2));
    expect(container.querySelector('tr[data-sym="AAA"] .rc-live-age')!.textContent).toBe('21 Dec 16:59');
  });

  it('reads as closed on a holiday, also in market hours', async () => {
    door(lists(['AAA']), { ...LIVE, trading_day: false });
    const { container } = render(<LiveScreen />);
    expect(await screen.findByText(/Market closed/)).toBeTruthy();
    expect(container.querySelector('.rc-live-mark')).toBeNull();
  });
});
