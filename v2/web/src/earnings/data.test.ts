import { describe, expect, it } from 'vitest';

import { defaults } from '../screener/filters';
import { CHIPS, columnsOf, filtering, foldedOf, groupsOf, HOME, idsOf, itemsOf, keeps, ordered, placed, placeFrom, pressed, reach, step, SETS, type Item, type Level, type Page, type Place } from './data';
import file from './earnings.sample.json';

const page = file.page as unknown as Page;
const NOW = new Date('2026-12-24T12:30:00Z');
const at = (to: Partial<Place>): Place => ({ ...HOME, ...to });

describe('what is picked', () => {
  it('opens on v1 its view, and a wrong address falls back part by part', () => {
    expect(placeFrom(() => null)).toEqual({ tab: 'scan', page: 'decision', window: '8' });
    const said: Record<string, string> = { tab: 'gex', page: 'nothing', window: '4' };
    expect(placeFrom((k) => said[k])).toEqual({ tab: 'gex', page: 'decision', window: '4' });
  });
  it("holds the five chips v1's page offers, by its keys and labels", () => {
    expect(page.chips).toEqual(CHIPS.chips);
  });
});

describe('the columns', () => {
  it.each(['scan', 'earnings', 'gex'] as const)("%s: v1's columns in v1's order, the name under its ticker", (tab) => {
    const was = page.views?.find((v) => v.key === tab)?.columns ?? [];
    expect(idsOf(page, at({ tab }))).toEqual(was.filter((id) => id !== 'name'));
  });
  it('the three sets of Full hold every column of v1 once, besides the ticker and the price each one repeats', () => {
    const sets = SETS.map((s) => idsOf(page, at({ tab: 'full', page: s.key })));
    for (const set of sets) expect(set.slice(0, 2)).toEqual(['ticker', 'price']);
    const all = [...new Set(sets.flat())];
    expect(all.length).toBe(sets.flat().length - 4);
    expect([...all, 'name'].sort()).toEqual([...(page.views?.find((v) => v.key === 'full')?.columns ?? [])].sort());
  });
  it('a column taken out goes, the ticker never does, and four stay beside an open name', () => {
    const keys = (hidden: string[], beside: boolean) => columnsOf(page, HOME, hidden, beside).map((c) => c.key);
    expect(keys(['ticker', 'price'], false)).toEqual(idsOf(page, HOME).filter((id) => id !== 'price'));
    expect(keys(['price'], true)).toEqual(['ticker', 'price', 'bias', 'action']);
  });
});

describe('the rows', () => {
  const items = itemsOf(page);
  const like = (ticker: string, group: string, mcap: number | null): Item => ({ ...items[0], name: { ...items[0].name, ticker }, row: { id: ticker, group, cells: { ticker, mcap } } });
  it('sorts inside each section and leaves a missing value last either way', () => {
    const rows = [like('A', 's0', 2), like('B', 's0', null), like('C', 's0', 3), like('D', 's1', 9)];
    const by = (direction: 'asc' | 'desc') => ordered(rows, { key: 'mcap', direction }).map((i) => i.name.ticker);
    expect(by('desc')).toEqual(['C', 'A', 'B', 'D']);
    expect(by('asc')).toEqual(['A', 'C', 'B', 'D']);
    expect(ordered(rows, null).map((i) => i.name.ticker)).toEqual(['A', 'B', 'C', 'D']);
  });
  it('the third press on a header gives the page its own order back', () => {
    expect(pressed(null, { key: 'mcap', direction: 'desc' })).toEqual({ key: 'mcap', direction: 'desc' });
    expect(pressed({ key: 'mcap', direction: 'desc' }, { key: 'mcap', direction: 'asc' })).toEqual({ key: 'mcap', direction: 'asc' });
    expect(pressed({ key: 'mcap', direction: 'asc' }, { key: 'mcap', direction: 'desc' })).toBeNull();
    expect(pressed({ key: 'mcap', direction: 'asc' }, { key: 'oi', direction: 'desc' })).toEqual({ key: 'oi', direction: 'desc' });
  });
  it('the four shared filters narrow the rows; an earnings week kept for another board does not', () => {
    const F = { ...defaults(CHIPS), index: 'SP500' };
    expect(items.filter((i) => keeps(i, F, NOW)).map((i) => i.name.ticker)).toEqual(['ZQAA', 'ZQEE']);
    const week = { ...defaults(CHIPS), earn: '0' as const, earnFilter: true };
    expect(items.every((i) => keeps(i, week, NOW))).toBe(true);
    expect([filtering(defaults(CHIPS)), filtering(F), filtering(week)]).toEqual([false, true, false]);
  });
  it('a section counts its rows, and "shown/all" once something is filtered', () => {
    expect(groupsOf(page, items, false).map((g) => g.count)).toEqual(items.map(() => '1'));
    expect(groupsOf(page, items.slice(0, 1), true).map((g) => g.count)).toEqual(['1/1', '0/1', '0/1', '0/1', '0/1', '0/1']);
  });
  it('a section v1 folds is folded until it is pressed; a search unfolds the one it finds a name in (#2822)', () => {
    const closed = { ...page, sections: page.sections?.map((s, i) => (i > 3 ? { ...s, closed: true } : s)) };
    const at4 = items.filter((i) => i.row.group === 's4');
    const folded = (pressedOn: Record<string, boolean>, q = '') => [...foldedOf(closed, q === '' ? items : at4, pressedOn, q)];
    expect(folded({})).toEqual(['s4', 's5']);
    expect(folded({ s4: false, s0: true })).toEqual(['s0', 's5']);
    expect(folded({}, at4[0].name.ticker)).toEqual(['s5']);
    expect(folded({ s4: true }, at4[0].name.ticker)).toEqual(['s5']);
    expect([...foldedOf(page, items, {}, '')]).toEqual([]);
  });
  it('j and k walk what is on screen and stop at its ends', () => {
    const walk = (open: string | null, by: 1 | -1) => step(items, open, by);
    const ids = items.map((i) => i.name.ticker);
    expect([walk(null, 1), walk(ids[0], 1), walk(ids[1], -1), walk(ids[0], -1), walk(ids[5], 1)]).toEqual([ids[0], ids[1], ids[0], ids[0], ids[5]]);
    expect(step([], null, 1)).toBeNull();
  });
});

it('the move chart reaches 15% past its largest move or implied move, and never less than 1.15', () => {
  const q = (implied: number | null, actual: number | null) => ({ implied, actual }) as Parameters<typeof reach>[0][number];
  expect(reach([q(6, -12), q(null, 3)])).toBeCloseTo(13.8);
  expect(reach([q(null, null)])).toBeCloseTo(1.15);
});

it("a GEX level's words never run into the next one's, whatever the strike; one with room stands over its tick (#2852)", () => {
  const at = (...of: Array<[string, number, string?]>) => placed(of.map(([strike, tick, name = 'spot']) => ({ strike, tick, name }) as Level));
  const clear = (...of: Array<[string, number, string?]>) => {
    const got = at(...of).map((x, i) => ({ x, half: (6.5 * of[i][0].length) / 2 / 2.14 })).sort((a, b) => a.x - b.x);
    expect(got[0].x).toBeGreaterThanOrEqual(-0.001);
    expect(got[got.length - 1].x).toBeLessThanOrEqual(100);
    got.slice(1).forEach((g, i) => expect(g.x - g.half).toBeGreaterThan(got[i].x + got[i].half));
  };
  expect(at(['38.00', 0], ['41.00', 50], ['45.00', 100])).toEqual([0, 50, 100]);
  clear(['270.00', 0, 'put wall'], ['277.50', 60, 'flip 0γ'], ['281.00', 70, 'magnet'], ['282.50', 75], ['290.00', 100, 'call wall']);
  clear(['282.50', 97], ['277.50', 96, 'flip 0γ'], ['290.00', 100, 'call wall'], ['270.00', 0, 'put wall']);
  clear(['1,170.00', 0], ['1,277.50', 60], ['1,281.00', 70], ['1,282.50', 75], ['1,290.00', 100]);
  expect(at()).toEqual([]);
});
