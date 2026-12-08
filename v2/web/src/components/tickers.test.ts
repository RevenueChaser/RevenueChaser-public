import { afterEach, describe, expect, it } from 'vitest';

import { forgetTickerNames, loadTickerNames, matchTickers, rankTicker } from './tickers';

const NAMES = [
  { ticker: 'APLD', name: 'Applied Digital Corp.' },
  { ticker: 'AMAT', name: 'Applied Materials, Inc.' },
  { ticker: 'AAPL', name: 'Apple Inc.' },
  { ticker: 'APP', name: 'AppLovin Corporation' },
  { ticker: 'MSFT', name: 'Microsoft Corporation' },
  { ticker: 'PAAPL', name: 'Not Apple' },
];

afterEach(forgetTickerNames);

describe("v1's order", () => {
  it('ranks an exact ticker, a ticker prefix, a ticker infix, then the name', () => {
    expect(rankTicker(NAMES[2], 'aapl')).toBe(0);
    expect(rankTicker(NAMES[2], 'aa')).toBe(1);
    expect(rankTicker(NAMES[5], 'aapl')).toBe(2);
    expect(rankTicker(NAMES[2], 'apple')).toBe(3);
    expect(rankTicker(NAMES[4], 'corp')).toBe(4);
    expect(rankTicker(NAMES[4], 'soft')).toBe(5);
    expect(rankTicker(NAMES[4], 'zz')).toBe(9);
  });
  it('a typo like APPL still offers Apple first, from the name', () => {
    expect(matchTickers(NAMES, 'APPL').map((row) => row.ticker)).toEqual(['AAPL', 'AMAT', 'APLD', 'APP', 'PAAPL']);
  });
  it('AAPL is first for AAPL, and an empty box offers nothing', () => {
    expect(matchTickers(NAMES, ' aapl ')[0].ticker).toBe('AAPL');
    expect(matchTickers(NAMES, '  ')).toEqual([]);
    expect(matchTickers(NAMES, 'a', 2)).toHaveLength(2);
  });
});

describe("v1's list", () => {
  it('is read once from the door proxy, and a failed read is asked again', async () => {
    const asked: string[] = [];
    let ok = false;
    const get = (async (url: string) => {
      asked.push(url);
      return ok ? new Response(JSON.stringify({ ok: true, tickers: NAMES })) : new Response('{}', { status: 503 });
    }) as unknown as typeof fetch;
    expect(await loadTickerNames(get)).toEqual([]);
    ok = true;
    expect(await loadTickerNames(get)).toEqual(NAMES);
    expect(await loadTickerNames(get)).toEqual(NAMES);
    expect(asked).toEqual(['/api/v1/proxy/api/settings/tickers', '/api/v1/proxy/api/settings/tickers']);
  });
});
