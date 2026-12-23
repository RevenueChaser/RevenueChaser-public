/** @vitest-environment jsdom */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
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

  describe('the options flow', () => {
    const FLOW = {
      ts: TS - 86_400, spot: 10, since: TS - 90_000, open: false,
      contracts: [{ id: 1, exp: '20261224', strike: 10, right: 'C', bid: 1, ask: 1, last: 1, vol: 5, prem: 500, seen: 0, vol5: 0, prem5: 0, above5: 0, below5: 0 }],
    };
    const asked: string[] = [];
    let visibility = 'visible';

    function flowDoor(feed: Feed, address: string) {
      asked.length = 0;
      window.history.replaceState(null, '', address);
      door(lists(['AAA', 'BBB']), feed);
      const rest = fetch as unknown as (url: string) => Promise<Response>;
      vi.stubGlobal('fetch', (url: string) => {
        asked.push(url);
        return url.includes('/flow/') ? Promise.resolve(new Response(JSON.stringify(FLOW))) : rest(url);
      });
    }
    const turn = (to: string) => {
      visibility = to;
      act(() => void document.dispatchEvent(new Event('visibilitychange')));
    };
    const holds = () => asked.filter((u) => u.includes('/quotes')).at(-1)?.includes('flow=');

    beforeEach(() => {
      visibility = 'visible';
      vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility as DocumentVisibilityState);
    });
    afterEach(() => {
      vi.restoreAllMocks();
      window.history.replaceState(null, '', '/');
    });

    it('lets the contracts go while the tab is hidden, and asks again when it is back', async () => {
      flowDoor(LIVE, '/?view=live&sym=AAA&flow=AAA');
      render(<LiveScreen />);
      await waitFor(() => expect(asked.some((u) => u.includes('/flow/'))).toBe(true));
      expect(holds()).toBe(true);
      turn('hidden');
      expect(holds()).toBe(false);
      turn('visible');
      expect(holds()).toBe(true);
    });

    it('says the feed is off, and the day of the last figures', async () => {
      flowDoor({ ...LIVE, state: 'down' }, '/?view=live&sym=AAA&flow=AAA');
      render(<LiveScreen />);
      expect(await screen.findByText('The live feed is not running. These are the last figures, from 21 Dec 16:59.')).toBeTruthy();
    });

    it('names the day of a closed market too', async () => {
      flowDoor(LIVE, '/?view=live&sym=AAA&flow=AAA');
      render(<LiveScreen />);
      expect(await screen.findByText('Options are closed. These are the last figures, from 21 Dec 16:59.')).toBeTruthy();
    });

    it.each(['flow=', 'flow=%3Cb%3E', 'sym=AAA&flow=BBB'])('stays shut for an address with %s', async (query) => {
      flowDoor(LIVE, `/?view=live&${query}`);
      render(<LiveScreen />);
      const button = await screen.findByRole('button', { name: 'Options flow' });
      expect(button.getAttribute('aria-pressed')).toBe('false');
      expect(asked.some((u) => u.includes('flow'))).toBe(false);
    });
  });

  it('reads as closed on a holiday, also in market hours', async () => {
    door(lists(['AAA']), { ...LIVE, trading_day: false });
    const { container } = render(<LiveScreen />);
    expect(await screen.findByText(/Market closed/)).toBeTruthy();
    expect(container.querySelector('.rc-live-mark')).toBeNull();
  });
});
