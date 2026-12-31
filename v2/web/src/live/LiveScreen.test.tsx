/** @vitest-environment jsdom */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import LiveScreen, { HOLD_MS } from './LiveScreen';
import { forgetRegistry } from './indicators';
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
  window.localStorage.clear();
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

  it('puts the biggest move first, shows the stored close of a name without a quote, and gives the list its own order back', async () => {
    const row = (t: string, last: number) => ({ t, last, chg: 1, day: '2026-12-21', prev_day: '2026-12-18', split: null });
    vi.stubGlobal('fetch', (url: string) => {
      const answer = url.endsWith('/one/board')
        ? { payload: { list: { id: 'one' }, sections: [{ rows: [row('AAA', 10), row('BBB', 7), row('CCC', 25), row('DDD', 5)] }] } }
        : url.includes('/watchlists')
          ? { ok: true, lists: [{ id: 'one', name: 'One', group: 'One', count: 4, tickers: ['AAA', 'BBB', 'CCC', 'DDD'] }] }
          : { seq: 2, feed: { ...LIVE, not_live: { DDD: 'its line went to the options flow' }, trading_day: true, prior: ['2026-12-21', '2026-12-18'] }, quotes: { AAA: { last: 10.1, ts: TS, seq: 1 }, CCC: { last: 24, ts: TS, seq: 2 }, DDD: { last: 9, ts: TS, seq: 1 } } };
      return Promise.resolve(new Response(JSON.stringify(answer), { status: url.includes('/bars/') ? 404 : 200 }));
    });
    const { container } = render(<LiveScreen />);
    const order = () => [...container.querySelectorAll('tr[data-sym]')].map((r) => r.getAttribute('data-sym'));
    await waitFor(() => expect(order()).toEqual(['CCC', 'AAA', 'BBB', 'DDD']));
    expect(container.querySelector('tr[data-sym="CCC"]')!.textContent).toContain('-4.00%');
    const without = container.querySelector('tr[data-sym="BBB"]')!.textContent;
    expect(without).toContain('7.00');
    expect(without).toContain('close 21 Dec');
    act(() => screen.getByRole('button', { name: 'Day % ↓' }).click());
    expect(order()).toEqual(['AAA', 'BBB', 'CCC', 'DDD']);
  });

  describe('daily candles', () => {
    const day = (d: string) => Date.parse(d) / 1000;
    const stored = (days: string[], more: object = {}) => ({
      t: days.map(day), o: days.map(() => 9), h: days.map(() => 12), l: days.map(() => 8), c: days.map(() => 11), v: days.map(() => 5),
      ts: day(days.at(-1) ?? '1970-01-01') + 75_600, tf: 1440, end: null, newest: day('2026-12-21'),
      ind: [{ key: 'vwap', label: 'VWAP', pane: 'price', from: 0, note: 'only within a day', series: [{ name: '', kind: 'line', v: days.map(() => null) }] }],
      ...more,
    });
    function dailyDoor(answer: () => Response) {
      const asked: string[] = [];
      window.history.replaceState(null, '', '/?view=live&sym=AAA&tf=1440&ind=vwap');
      door(lists(['AAA']));
      const rest = fetch as unknown as (url: string) => Promise<Response>;
      vi.stubGlobal('fetch', (url: string) => {
        asked.push(url);
        return url.includes('/live/v2/daily') ? Promise.resolve(answer()) : rest(url);
      });
      return asked;
    }
    beforeEach(forgetRegistry);
    afterEach(() => window.history.replaceState(null, '', '/'));

    it('come from the stored prices, are dated without a clock, and say what has no daily value', async () => {
      const asked = dailyDoor(() => new Response(JSON.stringify(stored(['2026-12-18', '2026-12-21']))));
      const { container } = render(<LiveScreen />);
      await waitFor(() => expect(container.querySelector('[data-rc="candle-last"]')?.textContent).toBe('Last day 21 Dec 2026: open 9.00, high 12.00, low 8.00, close 11.00, volume 5.'));
      expect(asked.filter((u) => u.includes('/bars/'))).toEqual([]);
      expect(container.querySelector('[data-rc="legend"]')!.textContent).toContain('only within a day');
      const pane = container.querySelector('.rc-live-chart')!.textContent!;
      expect(pane).toContain('Stored daily prices · as of 21 Dec');
      expect(pane).not.toMatch(/IBKR|still running|The stored prices of AAA end/);
    });

    it('say when the ticker stands still before the store does', async () => {
      dailyDoor(() => new Response(JSON.stringify(stored(['2026-12-15', '2026-12-16']))));
      render(<LiveScreen />);
      expect(await screen.findByText('The stored prices of AAA end on 16 Dec; those of other tickers go on to 21 Dec.')).toBeTruthy();
    });

    it('go when a minute size is chosen, also when the door has no minutes to put in their place', async () => {
      dailyDoor(() => new Response(JSON.stringify(stored(['2026-12-21']))));
      const rest = fetch as unknown as (url: string) => Promise<Response>;
      const registry = { sizes: [1, 5], day: 1440, limits: { price: 4, own: 2 }, indicators: [{ id: 'vwap', label: 'VWAP', rule: 'r', pane: 'price', presets: [[]], params: [] }] };
      vi.stubGlobal('fetch', (url: string) => url.endsWith('/indicators') ? Promise.resolve(new Response(JSON.stringify(registry))) : rest(url));
      const { container } = render(<LiveScreen />);
      await waitFor(() => expect(container.querySelector('[data-rc="candle-last"]')?.textContent).toContain('Last day 21 Dec 2026'));
      act(() => screen.getByRole('button', { name: '1m' }).click());
      expect(container.querySelector('[data-rc="candle-last"]')).toBeNull();
      expect(container.querySelector('.rc-live-chart')!.textContent).toMatch(/Waiting for the first bars of AAA/);
      expect(container.querySelector('.rc-live-chart')!.textContent).not.toContain('Stored daily prices');
    });

    it('wait for nothing when the choice is refused', async () => {
      dailyDoor(() => new Response(JSON.stringify({ ok: false, error: 'macd: fast is under slow' }), { status: 400 }));
      const { container } = render(<LiveScreen />);
      expect(await screen.findByText(/The door does not take this choice/)).toBeTruthy();
      expect(container.querySelector('.rc-live-chart')!.textContent).not.toMatch(/Reading the daily prices|Waiting for/);
    });

    it('say why there are none', async () => {
      dailyDoor(() => new Response(JSON.stringify(stored([], { ts: 0, error: 'the prices store holds no daily bars of AAA' }))));
      const { unmount } = render(<LiveScreen />);
      expect(await screen.findByText('the prices store holds no daily bars of AAA')).toBeTruthy();
      expect(screen.getByText(/No daily candles for AAA/)).toBeTruthy();
      unmount();
      dailyDoor(() => new Response('', { status: 502 }));
      render(<LiveScreen />);
      expect(await screen.findByText(/could not be read. They are asked for again each minute/)).toBeTruthy();
    });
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
    const pass = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
    /** Every timer is the test's own: a minute passes at once. */
    async function openAt(at: Date) {
      vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'requestAnimationFrame', 'cancelAnimationFrame'] });
      vi.setSystemTime(at);
      flowDoor(LIVE, '/?view=live&sym=AAA&flow=AAA');
      render(<LiveScreen />);
      await pass(2_000);
      expect(holds()).toBe(true);
    }

    beforeEach(() => {
      visibility = 'visible';
      vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility as DocumentVisibilityState);
    });
    afterEach(() => {
      vi.restoreAllMocks();
      window.history.replaceState(null, '', '/');
    });

    it('keeps the contracts over a short look elsewhere', async () => {
      await openAt(OPEN_HOURS);
      turn('hidden');
      await pass(HOLD_MS - 5_000);
      turn('visible');
      await pass(HOLD_MS);
      expect(asked.filter((u) => u.includes('/quotes')).every((u) => u.includes('flow='))).toBe(true);
    });

    it('lets them go, and stops asking for figures, while the tab stays hidden', async () => {
      await openAt(OPEN_HOURS);
      turn('hidden');
      await pass(HOLD_MS + 2_000);
      expect(holds()).toBe(false);
      asked.length = 0;
      await pass(10_000);
      expect(asked.some((u) => u.includes('/quotes'))).toBe(true);
      expect(asked.some((u) => u.includes('flow'))).toBe(false);
      turn('visible');
      await pass(2_000);
      expect(holds()).toBe(true);
      expect(asked.some((u) => u.includes('/flow/'))).toBe(true);
    });

    it('keeps them while the market is closed, and lets them go when it opens in a hidden tab', async () => {
      await openAt(new Date('2026-12-23T14:28:30Z')); // 09:28:30 in New York
      turn('hidden');
      asked.length = 0;
      await pass(HOLD_MS + 15_000);
      expect(holds()).toBe(true);
      expect(asked.some((u) => u.includes('/flow/'))).toBe(false); // nothing moves in a closed market
      await pass(35_000); // 09:30:07
      expect(holds()).toBe(true);
      await pass(HOLD_MS);
      expect(holds()).toBe(false);
    });

    it('has the right time at once on return: the clock of a hidden tab runs slow', async () => {
      await openAt(OPEN_HOURS);
      const mark = () => document.querySelector('tr[data-sym="AAA"] .rc-live-mark')?.textContent;
      expect(mark()).toBe('live · 7s');
      turn('hidden');
      vi.setSystemTime(new Date(OPEN_HOURS.getTime() + 42_000)); // no tick ran meanwhile
      expect(mark()).toBe('live · 7s');
      turn('visible');
      expect(mark()).toBe('live · 47s');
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

  it('reads as closed from 13:00 New York on a half day', async () => {
    const closes = OPEN_HOURS.getTime() / 1000; // the session ends at this moment
    door(lists(['AAA']), { ...LIVE, trading_day: true, closes });
    const { container } = render(<LiveScreen />);
    expect(await screen.findByText(/Market closed/)).toBeTruthy();
    expect(container.querySelector('.rc-live-mark')).toBeNull();
  });

  it('says why a ticker is not live without a hover: in short in its row, in full at the opened ticker', async () => {
    door(lists(['AAA']), { ...LIVE, not_live: { AAA: '200 No security definition' } });
    const { container } = render(<LiveScreen />);
    await waitFor(() => expect(container.querySelector('tr[data-sym="AAA"] .rc-live-off')?.textContent).toBe('not live (IBKR refused)'));
    expect(container.querySelector('.rc-live-last .rc-live-off')?.textContent).toBe('not live: 200 No security definition');
  });

  it('reads as closed on a holiday, also in market hours', async () => {
    door(lists(['AAA']), { ...LIVE, trading_day: false });
    const { container } = render(<LiveScreen />);
    expect(await screen.findByText(/Market closed/)).toBeTruthy();
    expect(container.querySelector('.rc-live-mark')).toBeNull();
  });
});
