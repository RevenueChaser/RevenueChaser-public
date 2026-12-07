import { describe, expect, it } from 'vitest';

import { boardFlow, flowGraph, noPicks, phoneSlides, readFlow, tableLabel, wrapLabel, type Flow } from './flow';

const FLOW: Flow = {
  sourceGroups: [{ group: 'Prices', items: [{ name: 'Tiingo' }, { name: 'SEC' }] }],
  files: [
    { name: 'prices.duckdb', tables: ['bars', 'splits'], health: { fresh: 2, total: 2, state: 'ok' } },
    { name: 'fundamentals.duckdb', tables: ['filings'], health: { fresh: 0, total: 1, state: 'old' } },
  ],
  boardGroups: [{ group: 'Flow', boards: [{ name: 'Swing' }, { name: '13F' }] }],
  boardFiles: [{ name: 'swing.duckdb', tables: ['picks', 'meta'], owner: 'Swing' }, { name: 'sec_13f.duckdb', tables: ['meta'], owner: '13F' }],
  edges: {
    srcTab: [['Prices|Tiingo', 'bars'], ['Prices|SEC', 'filings']],
    tabBoard: [['bars', 'Swing'], ['filings', '13F'], ['bars', '13F', 'planned']],
    boardOwn: [['Swing', 'swing.duckdb'], ['13F', 'sec_13f.duckdb']],
    boardRead: [['13F', 'swing.duckdb']],
    boardProv: [['Swing', 'Unusual Whales'], ['13F', 'SEC EDGAR']],
  },
};

const answer = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

const lit = (flow: Flow, ...ids: string[]) => {
  const picks = noPicks();
  for (const id of ids) picks[id.startsWith('tab:') ? 'file' : (id.split(':')[0] as 'src' | 'file' | 'bd' | 'bf')][id] = 1;
  return Object.keys(flowGraph(flow).lit(picks) ?? {}).sort();
};

describe('flowGraph.lit (v1 rules)', () => {
  it('nothing picked lights nothing in particular', () => {
    expect(flowGraph(FLOW).lit(noPicks())).toBeNull();
  });
  it('a source lights its table, the file, the boards that read it and their own files', () => {
    expect(lit(FLOW, 'src:Prices|SEC')).toEqual(['bd:13F', 'bf:sec_13f.duckdb', 'file:fundamentals.duckdb', 'src:Prices|SEC', 'tab:filings'].sort());
  });
  it('a board lights what it reads, its own file, and the other board file it reads', () => {
    expect(lit(FLOW, 'bd:13F')).toEqual(
      ['bd:13F', 'bf:sec_13f.duckdb', 'bf:swing.duckdb', 'file:fundamentals.duckdb', 'file:prices.duckdb', 'src:Prices|SEC', 'src:Prices|Tiingo', 'tab:bars', 'tab:filings'].sort(),
    );
  });
  it('picks in different columns must all hold', () => {
    expect(lit(FLOW, 'src:Prices|SEC', 'bd:Swing')).toEqual([]);
    expect(lit(FLOW, 'file:prices.duckdb', 'bd:Swing')).toContain('bf:swing.duckdb');
    expect(lit(FLOW, 'file:prices.duckdb', 'bd:Swing')).not.toContain('bd:13F');
  });
});

describe('boardFlow', () => {
  const B = boardFlow(FLOW, [{ name: 'swing.duckdb', owner: 'Swing', readers: ['13F'], tables: [], bytes: 1_200_000_000, written_at: null }]);
  it('store DuckDB and provider call → board DuckDB → board, the badge the size on disk', () => {
    expect(B.sourceGroups.map((g) => [g.group, g.items.map((i) => i.name)])).toEqual([
      ['Store DuckDB', ['prices.duckdb', 'fundamentals.duckdb']],
      ['Provider call', ['SEC EDGAR', 'Unusual Whales']],
    ]);
    expect(B.files.map((f) => [f.name, f.health.label])).toEqual([['swing.duckdb', '1.2 GB'], ['sec_13f.duckdb', 'no file']]);
    // swing.duckdb is made from what Swing reads and calls; 13F reads prices too (planned), so its file hangs on both stores
    expect(lit(B, 'file:swing.duckdb').filter((x) => x.startsWith('src:'))).toEqual(['src:Provider call|Unusual Whales', 'src:Store DuckDB|prices.duckdb']);
    expect(lit(B, 'file:sec_13f.duckdb').filter((x) => x.startsWith('src:'))).toEqual(['src:Provider call|SEC EDGAR', 'src:Store DuckDB|fundamentals.duckdb', 'src:Store DuckDB|prices.duckdb']);
  });
  it('the same table name in two files stays two tables, each labelled by its own name', () => {
    const metas = B.files.flatMap((f) => f.tables).filter((t) => tableLabel(t) === 'meta');
    expect(new Set(metas).size).toBe(2);
  });
});

describe('readFlow', () => {
  it('reads the flow through the door proxy', async () => {
    let asked = '';
    const get = (async (url: string) => { asked = url; return new Response(JSON.stringify({ ok: true, flow: FLOW, built_at: '2026-12-06T23:00:00+00:00', stale: false, error: null })); }) as unknown as typeof fetch;
    expect(await readFlow(get)).toEqual({ status: 'ready', flow: FLOW, cards: [], builtAt: '2026-12-06T23:00:00+00:00', staleError: null });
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

describe('phoneSlides (v1 _phone_flow)', () => {
  it('gives each file its sources and the boards that read it, with a board\'s own file', () => {
    expect(phoneSlides(FLOW)).toEqual([
      { name: 'prices.duckdb', colour: undefined, sources: ['Tiingo'], boards: [{ name: '13F', own: 'sec_13f.duckdb' }, { name: 'Swing', own: 'swing.duckdb' }] },
      { name: 'fundamentals.duckdb', colour: undefined, sources: ['SEC'], boards: [{ name: '13F', own: 'sec_13f.duckdb' }] },
    ]);
  });

  it('wraps a label to lines and cuts the last one', () => {
    expect(wrapLabel('Nasdaq Trader', 20)).toEqual(['Nasdaq Trader']);
    expect(wrapLabel('Unusual Whales Interaction (lab) board', 20)).toEqual(['Unusual Whales', 'Interaction (lab)\u2026']);
    expect(wrapLabel('', 20)).toEqual(['']);
  });
});
