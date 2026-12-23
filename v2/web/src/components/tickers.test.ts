import { afterEach, describe, expect, it } from 'vitest';

import { forgetTickerNames, loadTickerNames, matchTickers, oneTypo, pickerFoot, rankTicker } from './tickers';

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
  it('a typo like APPL offers AAPL first, before the names that start "Appl" (live: AADX came first)', () => {
    const live = [{ ticker: 'AADX', name: 'Applied Aerospace & Defense, Inc.' }, { ticker: 'AAOI', name: 'Applied Optoelectronics, Inc.' }, ...NAMES];
    expect(matchTickers(live, 'APPL').map((row) => row.ticker)).toEqual(['AAPL', 'APP', 'AADX', 'AAOI', 'AMAT', 'APLD', 'PAAPL']);
    // a typo whose name does not match waits behind every name match
    expect(matchTickers([...live, { ticker: 'AMPL', name: 'Amplitude, Inc.' }], 'APPL').map((row) => row.ticker).slice(0, 2)).toEqual(['AAPL', 'APP']);
  });
  it('nvid offers NVDA first, not OVID one typo away (live check of #1959)', () => {
    const live = [{ ticker: 'OVID', name: 'Ovid Therapeutics Inc.' }, { ticker: 'NVDA', name: 'NVIDIA Corporation' }, ...NAMES];
    expect(matchTickers(live, 'nvid').map((row) => row.ticker)).toEqual(['NVDA', 'OVID']);
    expect(matchTickers(live, 'mfst').map((row) => row.ticker)).toEqual(['MSFT']); // a typo alone is still offered
  });
  it('one typo: a letter changed, added, dropped or two swapped; never two', () => {
    expect([oneTypo('aapl', 'appl'), oneTypo('app', 'appl'), oneTypo('msft', 'mfst'), oneTypo('nvda', 'nvdaa')]).toEqual([true, true, true, true]);
    expect([oneTypo('aapl', 'aapl'), oneTypo('aple', 'appl'), oneTypo('apld', 'appl'), oneTypo('ab', 'abcd')]).toEqual([false, false, false, false]);
    expect(rankTicker({ ticker: 'AB', name: '' }, 'ac')).toBe(9); // under three letters a typo is not guessed
  });
  it('AAPL is first for AAPL, and an empty box offers nothing', () => {
    expect(matchTickers(NAMES, ' aapl ')[0].ticker).toBe('AAPL');
    expect(matchTickers(NAMES, '  ')).toEqual([]);
    expect(matchTickers(NAMES, 'a', 2)).toHaveLength(2);
  });
});

describe("the lines under a board's own picker (v1 combobox)", () => {
  it.each([
    [3, 0, []],
    [1240, 0, ['Showing 100 of 1,240 — keep typing to narrow']],
    [2, 5, ['5 more match but are hidden by your filters']],
    [0, 5, ['No matches', '5 more match but are hidden by your filters']],
    [0, 0, ['No matches — try fewer letters']],
  ])('%d found, %d hidden', (found, hidden, lines) => {
    expect(pickerFoot(found, hidden, 100)).toEqual(lines);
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
