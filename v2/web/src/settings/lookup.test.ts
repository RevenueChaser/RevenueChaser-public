import { describe, expect, it } from 'vitest';

import { cleanTicker, emptyLine, lookupSince, lookupTicker, splitFiles, type Lookup } from './lookup';

const answer = (status: number, body: unknown = {}) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

const DATA: Lookup = {
  ticker: 'AAPL', name: 'Apple Inc.', cik: '320193', security_id: 's1', figi: null, cusip: null, isin: null, sector: null, industry: null,
  files: [
    { kind: 'prices', name: 'prices.duckdb', title: 'Prices and shares', looked_at: 3, error: null,
      tables: [{ table: 'bars', rows: 2500, first: '2016-01-04', last: '2026-12-04' }, { table: 'splits', rows: null, first: null, last: null, error: 'IOException: locked' }] },
    { kind: 'options', name: 'options.duckdb', title: 'Options', looked_at: 2, error: null, tables: [] },
    { kind: 'market', name: 'market.duckdb', title: 'Market-wide series', looked_at: 0, error: 'no market.duckdb yet', tables: [] },
  ],
  errors: [],
};

describe('cleanTicker', () => {
  it('upper-cases and keeps a class share', () => {
    expect(cleanTicker(' brk.b ')).toBe('BRK.B');
  });
  it('refuses what the door would not forward as one segment', () => {
    for (const bad of ['', 'A/B', '../X', 'A B', '%2F', 'A'.repeat(13)]) expect(cleanTicker(bad)).toBeNull();
  });
});

describe('lookupTicker', () => {
  it('asks the door proxy for the name', async () => {
    let asked = '';
    const get = (async (url: string) => { asked = url; return new Response(JSON.stringify(DATA)); }) as unknown as typeof fetch;
    expect(await lookupTicker('AAPL', get)).toEqual({ status: 'ready', data: DATA });
    expect(asked).toBe('/api/v1/proxy/api/settings/lookup/AAPL');
  });
  it('tells an unknown name from a dashboard that is down and from a failed read', async () => {
    expect((await lookupTicker('ZZZZ', answer(404))).status).toBe('unknown');
    expect((await lookupTicker('AAPL', answer(504))).status).toBe('down');
    expect((await lookupTicker('AAPL', answer(500))).status).toBe('failed');
    const noDoor = (async () => { throw new TypeError('network'); }) as unknown as typeof fetch;
    expect((await lookupTicker('AAPL', noDoor)).status).toBe('down');
  });
  it('a cancelled read rejects instead of answering "down"', async () => {
    const stop = new AbortController();
    const get = ((_: string, init: RequestInit) => new Promise((_ok, no) => init.signal?.addEventListener('abort', () => no(new DOMException('aborted', 'AbortError'))))) as unknown as typeof fetch;
    const read = lookupTicker('AAPL', get, stop.signal);
    stop.abort();
    await expect(read).rejects.toThrow('aborted');
  });
});

describe('the answer as v1 draws it', () => {
  it("writes a table's rows and both ends, or the count alone, or why it could not be read", () => {
    const [bars, splits] = DATA.files[0].tables;
    expect(lookupSince(bars)).toBe('2500 rows · 4 Jan 2016 → 4 Dec 2026');
    expect(lookupSince({ table: 'security', rows: 1, first: null, last: null })).toBe('1 row · no date kept');
    expect(lookupSince({ table: 'delisted_price_bar_daily', rows: 2747, first: '1991-06-05', last: '2002-04-25', note: 'another company that used this ticker until 2002' }))
      .toBe('2747 rows · 5 Jun 1991 → 25 Apr 2002 · another company that used this ticker until 2002');
    expect(lookupSince(splits)).toBe('could not read — IOException: locked');
  });
  it('gives a file with rows its own group and puts the rest in one, each with why', () => {
    const { held, empty } = splitFiles(DATA);
    expect(held.map((file) => file.kind)).toEqual(['prices']);
    expect(empty.map(emptyLine)).toEqual(['nothing stored · 2 tables asked', 'could not read — no market.duckdb yet']);
  });
});
