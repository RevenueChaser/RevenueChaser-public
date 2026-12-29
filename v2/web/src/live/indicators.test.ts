/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { startBars, type Bars } from './bars';
import { clean, forgetRegistry, keepChoice, loadRegistry, nextKey, PLAIN, query, sizeName, startChoice, withValue, type IndicatorRow, type Registry } from './indicators';

const length = { name: 'length', min: 2, max: 400, step: 1 };
const row = (id: string, more: Partial<IndicatorRow> = {}): IndicatorRow => ({ id, label: id.toUpperCase(), rule: `${id} rule`, pane: 'price', presets: [[20], [50]], params: [length], ...more });
const REGISTRY: Registry = {
  sizes: [1, 5, 15, 60],
  limits: { price: 2, own: 1 },
  indicators: [
    row('ema'), row('vwap', { presets: [[]], params: [] }),
    row('bb', { presets: [[20, 2]], params: [length, { name: 'deviations', min: 0.5, max: 4, step: 0.5 }] }),
    row('rsi', { pane: 'own', presets: [[14]] }),
  ],
};

afterEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, '', '/');
  forgetRegistry();
});

describe('the choice', () => {
  it('names a bar size as its button does', () => {
    expect(REGISTRY.sizes.map(sizeName)).toEqual(['1m', '5m', '15m', '1h']);
  });

  it('asks for nothing on the plain chart: the door then sends minutes without indicators', () => {
    expect(query(PLAIN)).toBe('');
    expect(query({ tf: 5, ind: ['ema:20', 'vwap'] })).toBe('&tf=5&ind=ema:20,vwap');
    expect(query({ tf: 1, ind: ['bb:20:2.5'] })).toBe('&ind=bb:20:2.5');
  });

  it('is written to the address beside the ticker, and to this device', () => {
    window.history.replaceState(null, '', '/?view=live&sym=NVDA&tf=15');
    keepChoice({ tf: 5, ind: ['ema:20'] });
    expect(window.location.search).toBe('?view=live&sym=NVDA&tf=5&ind=ema:20');
    expect(startChoice(new URLSearchParams('view=live'))).toEqual({ tf: 5, ind: ['ema:20'] });
    keepChoice(PLAIN);
    expect(window.location.search).toBe('?view=live&sym=NVDA');
    expect(startChoice(new URLSearchParams())).toEqual(PLAIN);
  });

  it('comes from the address before the device', () => {
    keepChoice({ tf: 5, ind: ['ema:20'] });
    expect(startChoice(new URLSearchParams('ind=vwap'))).toEqual({ tf: 1, ind: ['vwap'] });
  });

  it('drops from an address what is no key at all', () => {
    expect(startChoice(new URLSearchParams('tf=five&ind=ema:20,<b>,ema:20,,rsi:14&x=1'))).toEqual({ tf: 1, ind: ['ema:20', 'rsi:14'] });
  });

  it('keeps only what the registry knows, inside its limits', () => {
    const asked = { tf: 7, ind: ['foo:1', 'ema:20', 'ema:1', 'ema', 'bb:20:2.3', 'bb:20:2.5', 'vwap', 'rsi:14', 'rsi:9'] };
    expect(clean(asked, REGISTRY)).toEqual({ tf: 1, ind: ['ema:20', 'bb:20:2.5', 'rsi:14'] });
    expect(clean({ tf: 5, ind: ['bb:020:2.0', 'bb:20:2'] }, REGISTRY)).toEqual({ tf: 5, ind: ['bb:20:2'] });
    const fine = { tf: 5, ind: ['ema:20'] };
    expect(clean(fine, REGISTRY)).toBe(fine);
  });
});

describe('adding and changing', () => {
  const [ema, vwap] = REGISTRY.indicators;
  it('takes the next preset, then a longer one, and an indicator without a number once', () => {
    expect(nextKey(ema, [])).toBe('ema:20');
    expect(nextKey(ema, ['ema:20'])).toBe('ema:50');
    expect(nextKey(ema, ['ema:50', 'ema:20'])).toBe('ema:51');
    expect(nextKey(vwap, [])).toBe('vwap');
    expect(nextKey(vwap, ['vwap'])).toBeNull();
  });

  it('puts one number in its place', () => {
    expect(withValue('bb:20:2', 1, 2.5)).toBe('bb:20:2.5');
  });
});

describe('loadRegistry', () => {
  it('asks once, and again after a failure', async () => {
    const answers = [new Response('', { status: 502 }), new Response('{"seq":1}'), new Response(JSON.stringify(REGISTRY))];
    const fetchFn = vi.fn(() => Promise.resolve(answers.shift()!));
    await expect(loadRegistry(fetchFn as unknown as typeof fetch)).rejects.toThrow('502');
    await expect(loadRegistry(fetchFn as unknown as typeof fetch)).rejects.toThrow('not a registry');
    expect(await loadRegistry(fetchFn as unknown as typeof fetch)).toEqual(REGISTRY);
    await loadRegistry(fetchFn as unknown as typeof fetch);
    expect(fetchFn).toHaveBeenCalledTimes(3);
  });
});

describe('startBars with a choice', () => {
  it('asks from the start with it, hears a refusal, and says nothing after its stop', async () => {
    const onBars = vi.fn();
    const onRefused = vi.fn();
    const fetchFn = vi.fn((url: string) => Promise.resolve(url.includes('ema:1&') || url.endsWith('ema:1')
      ? new Response(JSON.stringify({ detail: 'ema:1: length is 2 to 400' }), { status: 400 })
      : new Response(JSON.stringify({ ts: 7 } as Bars))));
    startBars('BRK.B', onBars, fetchFn as unknown as typeof fetch, '&tf=5&ind=ema:9', onRefused)();
    expect(fetchFn.mock.calls[0][0]).toBe('/api/v1/bars/BRK.B?since=0&tf=5&ind=ema:9');
    await new Promise((done) => setTimeout(done, 0));
    expect(onBars).not.toHaveBeenCalled(); // an old choice's answer never lands on the new one

    const stop = startBars('A', onBars, fetchFn as unknown as typeof fetch, '&ind=ema:1', onRefused);
    await vi.waitFor(() => expect(onRefused).toHaveBeenCalledWith('ema:1: length is 2 to 400'));
    stop();
  });
});
