/** The envelope as the screen reads it: rows for the shared filters, the focal line, the part lookup. */
import { describe, expect, it } from 'vitest';

import { pickerList, rowOf } from '../components/focal';
import { defaults, passAll, passTheme, UNTHEMED } from '../screener/filters';
import { filingLine, firstFocal, fullThemeIds, graphIn, headOf, metaOf, partKey, rowsOf, screenFor, syncText, unnamedNote, type VcData } from './data';

const data: VcData = {
  as_of: '2026-12-09',
  companies: [
    { ticker: 'AMZN', name: 'AMAZON COM INC', sector: 'Consumer Cyclical', industry: 'Retail', market_cap: 2.7e12, form: '10-K', filed: '2026-02-06', quality: 'ok', unnamed_customers: 0, index_set: 1, gics_codes: ['255030'], theme_ids: [] },
    { ticker: 'NVDA', name: 'NVIDIA CORP', sector: 'Technology', industry: 'Semis', market_cap: null, quality: 'short;3', unnamed_customers: 2, index_set: 0, theme_ids: ['c24'] },
  ],
  index_sets: [['Nasdaq Composite'], ['S&P 500', 'Russell 1000']],
  theme_run: null,
  default_focal: 'AMZN',
  graph_part_prefix: 'graph-',
  graph_shards: 256,
};

describe('Value Chain data', () => {
  it('reads index_set through index_sets and filters by sector', () => {
    const rows = rowsOf(data);
    expect(rows[0].index).toEqual(['S&P 500', 'Russell 1000']);
    expect(rows[0].gics).toEqual(['Consumer Cyclical', 'Retail', '255030']);
    const tech = { ...defaults(), gics: { key: 'Technology', label: 'Technology', level: 1 } };
    const now = new Date('2026-12-11T12:00:00Z');
    expect(rows.filter((r) => passAll(r, tech, now)).map((r) => r.ticker)).toEqual(['NVDA']);
    const sp = { ...defaults(), index: 'S&P 500' };
    expect(rows.filter((r) => passAll(r, sp, now)).map((r) => r.ticker)).toEqual(['AMZN']);
    expect(metaOf(data).indexes).toEqual(['Nasdaq Composite', 'Russell 1000', 'S&P 500']);
  });

  it('opens on the default company, else the first row (v1 options())', () => {
    const rows = rowsOf(data);
    expect(firstFocal(data, rows)).toBe('AMZN');
    expect(firstFocal({ ...data, default_focal: null }, rows)).toBe('AMZN');
    expect(firstFocal(data, rows.slice(1))).toBe('NVDA');
  });

  it('lists the names of the picker with the open one first, and says why an exact ticker is not among them (#2677, SH16)', () => {
    const rows = rowsOf({ ...data, companies: [...data.companies, { ticker: 'CLMT', name: 'CALUMET', index_set: 0, theme_ids: [] }, { ticker: 'BRK-B', name: 'BERKSHIRE', index_set: 0, theme_ids: [] }] });
    const spine = [{ ticker: 'LMT', name: 'LOCKHEED' }, { ticker: 'BRK.B', name: 'BERKSHIRE' }];
    const list = (typed: string, visible = rows) => pickerList(visible, rows, spine, typed, 'NVDA');
    expect(list('').suggestions.map((s) => s.id)).toEqual(['NVDA', 'AMZN', 'CLMT', 'BRK-B']);
    expect(list('LMT')).toEqual({
      suggestions: [{ id: 'LMT', label: 'LMT', detail: 'LOCKHEED · not on this board' }, { id: 'CLMT', label: 'CLMT', detail: 'CALUMET' }],
      foot: [],
    });
    expect(list('clmt', rows.slice(0, 2))).toEqual({ suggestions: [{ id: 'CLMT', label: 'CLMT', detail: 'CALUMET · hidden by your filters' }], foot: [] });
    expect(list('calu', rows.slice(0, 2))).toEqual({ suggestions: [], foot: ['No matches', '1 more match but are hidden by your filters'] });
    expect(list('zzz')).toEqual({ suggestions: [], foot: ['No matches — try fewer letters'] });
    // Without the full ticker list a name on the board is still taken, but no near match is picked for the user.
    const bare = (typed: string, failed = false) => pickerList(rows, rows, [], typed, 'NVDA', failed);
    expect(bare('clmt')).toEqual({ suggestions: [{ id: 'CLMT', label: 'CLMT', detail: 'CALUMET' }], foot: [] });
    expect(bare('LMT')).toEqual({ suggestions: [{ id: 'CLMT', label: 'CLMT', detail: 'CALUMET' }], foot: ['Loading the full ticker list…'], unpicked: true });
    expect(bare('LMT', true).foot).toEqual(['The full ticker list did not load: choose a row, Enter takes none']);
    expect(rowOf(rows, 'brk.b')?.ticker).toBe('BRK-B');
  });

  it("finds a company's row by its other share class (#3053)", () => {
    const rows = [{ ticker: 'BRKR', name: 'BRUKER' }, { ticker: 'BRK-A', name: 'BERKSHIRE', also: ['BRK-B'] }];
    const spine = [{ ticker: 'BRK-B', name: 'BERKSHIRE' }];
    expect(rowOf(rows, 'BRK.B')?.ticker).toBe('BRK-A');
    expect(pickerList(rows, rows, spine, 'BRK-B', 'BRKR')).toEqual({ suggestions: [{ id: 'BRK-A', label: 'BRK-A', detail: 'BERKSHIRE' }], foot: [] });
    // a class with a row of its own is that row
    expect(rowOf([...rows, { ticker: 'BRK-B', name: 'BERKSHIRE' }], 'BRK-B')?.ticker).toBe('BRK-B');
  });

  it('writes the sync day, and says when there was none (VC1)', () => {
    expect([syncText('2026-12-09T03:22:13'), syncText('2026-12-09'), syncText(null), syncText('soon')]).toEqual([
      '9 Dec 2026', '9 Dec 2026', 'no sync yet', 'soon',
    ]);
  });

  it('writes v1 focal line and the unnamed-customers note', () => {
    expect(filingLine(data.companies[0])).toEqual({ text: '10-K · filed 2026-02-06 · text: ok', warn: null });
    expect(filingLine(data.companies[1])).toEqual({ text: '', warn: 'text: short;3 — item not fully extracted' });
    expect(unnamedNote(data.companies[1])).toBe('Also 2 unnamed customers: the filing does not name them.');
    expect(unnamedNote(data.companies[0])).toBe('');
  });

  it('finds a ticker in its part, and a missing part or ticker is a company with no links', () => {
    expect(partKey(data, 'AMZN')).toBe('graph-bf');
    const part = { data: { tickers: { AMZN: { links: [{ src: 'AMZN' }], positions: { AMZN: { x: 0, y: 0 } } } } } };
    expect(graphIn(part, 'amzn').links).toHaveLength(1);
    expect(graphIn(part, 'NVDA')).toEqual({ links: [], positions: {} });
    expect(graphIn(null, 'AMZN')).toEqual({ links: [], positions: {} });
  });

  it('sends a board with a screen of its own there, every other one to the screener', () => {
    expect(screenFor('?view=board&board=module_value_chain')).toBe('valuechain');
    expect(screenFor('?view=board&board=module_vix')).toBe('vix');
    expect(screenFor('?view=board&board=module_portfolio')).toBe('portfolio');
    expect(screenFor('?view=board&board=module_backtest')).toBe('backtest');
    expect(screenFor('?view=board&board=module_on_boards')).toBe('list');
    expect(screenFor('?view=board&board=module_volatility')).toBe('list');
    expect(screenFor('?view=board&board=module_comovement')).toBe('comovement');
    expect(screenFor('?view=board&board=module_relatedness')).toBe('relatedness');
    expect(screenFor('?view=board&board=module_sec_13f')).toBe('sec13f');
    expect(screenFor('?view=board&board=module_fundamentals')).toBe('screener');
    expect(screenFor('?view=board')).toBe('screener');
  });

  it("puts the pinned theme run back on each id, so v1's catalogue keys match (#2094 H4)", () => {
    const run = 'emb-2026-11-17T15:21:26+00:00';
    const themed: VcData = {
      ...data,
      theme_run: run,
      companies: [
        { ...data.companies[0], theme_ids: ['c1', 'm3', 'f9'] },
        { ...data.companies[1], theme_ids: ['c2'] },
        { ...data.companies[1], ticker: 'NONE', theme_ids: [] },
      ],
    };
    const rows = rowsOf(themed);
    expect(rows[0].theme_ids).toEqual([`${run}:c1`, `${run}:m3`, `${run}:f9`]);
    const pick = (key: string, level = 1) =>
      rows.filter((r) => passTheme(r, { ...defaults(), theme: { key, label: key, level } })).map((r) => r.ticker);
    expect(pick(`${run}:c1`)).toEqual(['AMZN']);
    expect(pick(`${run}:m3`, 2)).toEqual(['AMZN']);
    expect(pick(`${run}:c2`)).toEqual(['NVDA']);
    expect(pick(UNTHEMED)).toEqual(['NONE']);
    expect(fullThemeIds([`${run}:c1`, 'c2'], run)).toEqual([`${run}:c1`, `${run}:c2`]);
    expect(fullThemeIds(['x:c1'], null)).toEqual(['x:c1']);
  });

  it('reads the head part body and refuses anything else (#2094 H7)', () => {
    const head = { tiles: [{ value: '1', label: 'Filings', detail: 'latest annual report', warn: false }], notes: [], help: { profile: 'p', fetch: 'f' }, filters: { themes: {} } };
    expect(headOf({ data: head })).toEqual(head);
    expect(headOf(null)).toBeNull();
    expect(headOf({ data: { tiles: [] } })).toBeNull();
    expect(headOf({ detail: 'not found' })).toBeNull();
  });
});
