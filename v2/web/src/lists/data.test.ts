import { expect, it } from 'vitest';

import sample from './lists.sample.json';
import { HOME, passes, placeFrom, placeToSearch, shownRows, sortOf, type Answer, type Company } from './data';

const volatility = sample.volatility as unknown as Answer;
const company = (cells: Company['cells']): Company => ({ t: 'NWND', name: null, etf: false, cells, words: {} });

it('a test keeps its bounds, and a missing figure only where it says so', () => {
  expect(passes({ key: 'mark', min: 80 }, company({ mark: 80 }))).toBe(true);
  expect(passes({ key: 'mark', min: 80 }, company({ mark: 79 }))).toBe(false);
  expect(passes({ key: 'mark', max: 20 }, company({ mark: 0 }))).toBe(true);
  expect(passes({ key: 'mark', max: 20 }, company({ mark: null }))).toBe(false);
  expect(passes({ key: 'report', min: 31, none: true }, company({ report: null }))).toBe(true);
  expect(passes(null, company({}))).toBe(true);
});

it('an address holds only what was picked; what does not fit is left at its default', () => {
  const q = new URLSearchParams('view=board&tab=high&query=x');
  placeToSearch({ ...HOME, page: 'none', list: 'core' }, q);
  expect(q.toString()).toBe('view=board&page=none&list=core');
  expect(placeFrom((key) => q.get(key))).toEqual({ ...HOME, page: 'none', list: 'core' });
  expect(placeFrom((key) => ({ tab: '<b>', list: '../x', query: 7 })[key])).toEqual({ ...HOME, query: '7' });
});

it('a search finds the first letters of a ticker and any part of a name', () => {
  const found = (query: string) => shownRows(volatility, { ...HOME, query }, []).map((c) => c.t);
  expect(found('nw')).toEqual(['NWND']);
  expect(found('  SOFTWARE ')).toEqual(['FABK']);
  expect(found('wnd')).toEqual([]);
});

it('a sort by a column the list does not have is its own', () => {
  expect(sortOf(volatility, { key: 'gone', direction: 'asc' })).toEqual({ key: 'rank', direction: 'desc' });
  expect(sortOf(volatility, { key: 'iv', direction: 'asc' })).toEqual({ key: 'iv', direction: 'asc' });
});
