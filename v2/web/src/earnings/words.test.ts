import { expect, it } from 'vitest';

import type { Cell, Name, Page } from './data';
import file from './earnings.sample.json';
import { leadOf, plainCell, plainPage, underLead } from './words';

const raw = (file as unknown as { page: Page }).page;
const plain = plainPage(raw);
const rowsOf = (page: Page): Name[] => (page.sections ?? []).flatMap((s) => s.rows);

it('no code name and no bare month/day is left in a cell, a tile, a heading or a tier (#3266)', () => {
  const said = rowsOf(plain).flatMap((n) => [...Object.values(n.cells).flatMap((c) => [c.t, c.sub, c.line?.at, c.line?.to]), ...n.card.tiles.map((t) => t.value)]);
  const texts = [...said, ...(plain.sections ?? []).map((s) => s.title), ...(plain.columns ?? []).map((c) => c.label)].filter((t) => t !== undefined);
  expect(texts.length).toBeGreaterThan(100);
  expect(texts.filter((t) => /[A-Z]+_[A-Z]+|\b\d\d\/\d\d\b/.test(t))).toEqual([]);
});

it('the rows keep their order and every value a column sorts by', () => {
  const kept = (page: Page) => rowsOf(page).map((n) => [n.ticker, n.sort]);
  expect(kept(plain)).toEqual(kept(raw));
});

it.each<[string, Cell, Partial<Cell>]>([
  ['datetime', { t: '12/24 AM' }, { t: '24 Dec, before open' }],
  ['datetime', { t: '12/24 PM unconfirmed' }, { t: '24 Dec, after close, unconfirmed' }],
  ['datetime', { t: '12/09 —' }, { t: '9 Dec, time unknown' }],
  ['action', { t: 'OPTIONS_BULL', tone: 'pos', badge: true, sub: 'dir +34 ≥25 · R4 55 ≥50' }, { t: 'Options, bullish', call: 'pos', sub: 'Direction +34, needs 25\nVol edge 55, needs 50' }],
  ['action', { t: 'WATCH_LOW_COVERAGE', sub: 'coverage 22 <50' }, { t: 'Watch, thin evidence', call: undefined, sub: 'Coverage 22, needs 50' }],
  ['bias', { t: 'BEARISH_LEAN' }, { t: '▼ Bearish', tone: 'neg' }],
  ['edge', { t: '1.27x', sub: 'real 8.1% / imp 6.4%' }, { sub: 'Realized 8.1%\nImplied 6.4%' }],
  ['price', { t: '$41.20', sub: 'close 12/04' }, { sub: 'close 4 Dec' }],
  ['insiderBuys', { t: '—' }, { t: 'None' }],
  ['insiderBuys', { t: 'N/A', tip: 'could not be read' }, { t: '—', tip: 'could not be read' }],
  ['insiderBuys', { t: '$2.45M', sub: '3 buyers ✱' }, { sub: '3 buyers, cluster' }],
  ['surprises', { t: '-2%', sub: '-1E from 12/16' }, { sub: 'Last report 16 Dec' }],
  ['liquidity', { t: 'N/A', badge: true }, { t: '—', tone: 'muted', badge: undefined }],
  // A word v1 brings later stays as it is, instead of disappearing.
  ['action', { t: 'NEW_CALL', sub: 'some new reason' }, { t: 'NEW_CALL', sub: 'some new reason' }],
])('%s: %o', (id, cell, want) => expect(plainCell(id, cell)).toMatchObject(want));

it('the sections of one tier stand as one; a closed one stays apart', () => {
  const section = (title: string, ticker: string, closed?: boolean) => ({ title, count: '1', rows: [{ ...rowsOf(raw)[0], ticker }], ...(closed === undefined ? {} : { closed }) });
  const page = { ...raw, sections: [section('Tier B — Watchlist — AM', 'A'), section('Tier B — Watchlist — PM', 'B'), section('Tier B — Watchlist — Other', 'C', true)] } as Page;
  expect((plainPage(page).sections ?? []).map((s) => [s.title, s.count, s.rows.map((n) => n.ticker)])).toEqual([
    ['Tier B, watchlist', '2', ['A', 'B']],
    ['Tier B, watchlist', '1', ['C']],
  ]);
});

it('the first line counts the trade calls', () => {
  const names = rowsOf(plain);
  const none = names.filter((n) => n.cells.action.call === undefined);
  const call = names.filter((n) => n.cells.action.call !== undefined);
  expect(leadOf(names)).toBe('2 of 6 companies have a trade call');
  expect(leadOf([call[0], ...none])).toBe('1 of 5 companies has a trade call');
  expect(leadOf(none)).toBe('None of the 4 companies has a trade call');
  expect(leadOf(none.slice(0, 1))).toBe('The one company here has no trade call');
  expect(leadOf(call.slice(0, 1))).toBe('1 of 1 company has a trade call');
});

it('the line under it says the leans, who was left out and on what', () => {
  expect(underLead(raw)).toBe('2 bullish, 1 bearish, 3 neutral, 2 on a watch list. 41 report, 35 were left out (22 on option volume, 13 on open interest).');
  expect(underLead({ ...raw, sub: undefined, gates: undefined })).toBe('');
});
