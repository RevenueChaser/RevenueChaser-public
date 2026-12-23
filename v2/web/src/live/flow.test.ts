import { describe, expect, it, vi } from 'vitest';

import { expiries, fullFive, isOld, lastFive, lean, startFlow, strikes, wholeDay, type Contract, type Flow } from './flow';

const contract = (over: Partial<Contract> = {}): Contract => ({
  id: 1, exp: '20261224', strike: 100, right: 'C', bid: 1, ask: 1.2, last: 1.1, vol: 0, prem: null, seen: 0, vol5: 0, prem5: 0, above5: 0, below5: 0, ...over,
});
const flow = (over: Partial<Flow> = {}): Flow => ({ ts: 1_000, spot: 100, since: 900, open: true, contracts: [], ...over });

describe('lean', () => {
  it('names the heavier side, calls a small difference balanced, and says nothing without a side', () => {
    expect(lean(contract({ prem5: 100, above5: 6, below5: 2 }))).toBe('75% ask');
    expect(lean(contract({ prem5: 100, above5: 20, below5: 80 }))).toBe('80% bid');
    expect(lean(contract({ prem5: 100, above5: 50, below5: 49 }))).toBe('balanced');
    expect(lean(contract({ prem5: 1_000, above5: 3, below5: 2 }))).toBe('balanced');
    expect(lean(contract({ prem5: 100 }))).toBe('');
    expect(lean(contract())).toBe('');
  });
});

describe('the cells', () => {
  it('shows a dash where nothing traded', () => {
    expect(lastFive(undefined).figure).toBe('—');
    expect(lastFive(contract()).figure).toBe('—');
    expect(wholeDay(contract({ prem: 0 })).figure).toBe('—');
  });

  it('puts the volume and the lean under the premium', () => {
    expect(lastFive(contract({ vol5: 1_200, prem5: 480_000, above5: 480_000 }))).toEqual({ figure: '480K', detail: '1.2K · 100% ask' });
    expect(wholeDay(contract({ vol: 900, prem: 95_000 }))).toEqual({ figure: '95.0K', detail: '900' });
  });

  it('says partial, where IBKR sends no average price', () => {
    expect(wholeDay(contract({ vol: 900, seen: 2_000 }))).toEqual({ figure: '2.0K', detail: 'partial' });
    expect(wholeDay(contract({ vol: 900, prem: null }))).toEqual({ figure: '—', detail: '900' }); // no VWAP: a dash, never 0
  });
});

describe('the table', () => {
  it('orders expiries and strikes, and keeps a strike with one side', () => {
    const f = flow({ contracts: [contract({ strike: 105 }), contract({ strike: 95, right: 'P' }), contract({ strike: 95 }), contract({ exp: '20261223' })] });
    expect(expiries(f)).toEqual(['20261223', '20261224']);
    const rows = strikes(f, '20261224');
    expect(rows.map((r) => [r.strike, r.call !== undefined, r.put !== undefined])).toEqual([[95, true, true], [105, true, false]]);
  });
});

describe('isOld', () => {
  it('is more than 10 s behind while the option market is open', () => {
    expect(isOld(flow(), 1_010_000)).toBe(false);
    expect(isOld(flow(), 1_011_000)).toBe(true);
    expect(isOld(flow({ open: false }), 9_000_000)).toBe(false);
  });
});

describe('fullFive', () => {
  it('is false until the panel has seen five minutes', () => {
    expect(fullFive(flow())).toBe(false);
    expect(fullFive(flow({ ts: 1_200 }))).toBe(true);
    expect(fullFive(flow({ since: null }))).toBe(true);
  });
});

describe('startFlow', () => {
  it('asks every second with the time of the last answer', async () => {
    vi.useFakeTimers();
    const urls: string[] = [];
    const answers = [new Response('{}', { status: 404 }), new Response(JSON.stringify(flow())), new Response(null, { status: 204 })];
    const seen = vi.fn();
    const stop = startFlow('BRK.B', seen, ((url: string) => {
      urls.push(url);
      return Promise.resolve(answers[urls.length - 1]);
    }) as unknown as typeof fetch);
    await vi.advanceTimersByTimeAsync(2_000);
    stop();
    expect(urls).toEqual(['/api/v1/flow/BRK.B?since=0', '/api/v1/flow/BRK.B?since=0', '/api/v1/flow/BRK.B?since=1000']);
    expect(seen).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});
