import { describe, expect, it } from 'vitest';

import { boardId, fileId, linked, readFlow, sourceId, type Flow } from './flow';

const FLOW: Flow = {
  sourceGroups: [{ group: 'Prices', items: [{ name: 'Tiingo', what: 'Daily bars' }, { name: 'SEC', what: 'Filings' }] }],
  files: [
    { name: 'prices.duckdb', tables: ['bars', 'splits'], health: { fresh: 2, total: 2, state: 'ok' }, note: '' },
    { name: 'fundamentals.duckdb', tables: ['filings'], health: { fresh: 0, total: 1, state: 'stale' }, note: '' },
  ],
  boardGroups: [{ group: 'Flow', boards: [{ name: 'Swing' }, { name: '13F' }] }],
  edges: {
    srcTab: [['Prices|Tiingo', 'bars'], ['Prices|SEC', 'filings'], ['Prices|SEC', 'not_served']],
    fileBoard: [['prices.duckdb', 'Swing'], ['fundamentals.duckdb', '13F'], ['prices.duckdb', '13F']],
  },
};

const answer = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

describe('linked', () => {
  it('a source lights the files it fills', () => {
    expect([...linked(FLOW, sourceId('Prices', 'Tiingo'))].sort()).toEqual([fileId('prices.duckdb'), sourceId('Prices', 'Tiingo')].sort());
  });
  it('a file lights its sources and the boards that read it', () => {
    expect([...linked(FLOW, fileId('prices.duckdb'))].sort()).toEqual(
      [boardId('13F'), boardId('Swing'), fileId('prices.duckdb'), sourceId('Prices', 'Tiingo')].sort(),
    );
  });
  it('a board lights the files it reads', () => {
    expect([...linked(FLOW, boardId('13F'))].sort()).toEqual([boardId('13F'), fileId('fundamentals.duckdb'), fileId('prices.duckdb')].sort());
  });
});

describe('readFlow', () => {
  it('reads the flow through the door proxy', async () => {
    let asked = '';
    const get = (async (url: string) => { asked = url; return new Response(JSON.stringify({ ok: true, flow: FLOW, built_at: '2026-12-06T23:00:00+00:00', stale: false, error: null })); }) as unknown as typeof fetch;
    expect(await readFlow(get)).toEqual({ status: 'ready', flow: FLOW, builtAt: '2026-12-06T23:00:00+00:00', staleError: null });
    expect(asked).toBe('/api/v1/proxy/api/settings/flow');
  });
  it('a dashboard that is busy or away is "down", and a model that could not be built is "failed" with its reason', async () => {
    expect((await readFlow(answer(504, { detail: 'the dashboard did not answer' }))).status).toBe('down');
    expect(await readFlow(answer(503, { ok: false, error: 'IOException: locked' }))).toEqual({ status: 'failed', detail: 'IOException: locked' });
  });
  it('a model whose rebuild failed is still drawn, marked stale with the error', async () => {
    const state = await readFlow(answer(200, { ok: true, flow: FLOW, built_at: '2026-12-06T23:00:00+00:00', stale: true, error: 'OSError: locked' }));
    expect(state).toMatchObject({ status: 'ready', staleError: 'OSError: locked' });
  });
  it('a read that hangs is cut at the time limit and reads "down", never a spinner for ever', async () => {
    const hangs = ((_: string, init: RequestInit) => new Promise((_ok, no) => init.signal?.addEventListener('abort', () => no(new DOMException('aborted', 'AbortError'))))) as unknown as typeof fetch;
    expect(await readFlow(hangs, 10)).toEqual({ status: 'down', detail: 'No answer in 0 s.' });
  });
});
