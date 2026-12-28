import { describe, expect, it } from 'vitest';

import {
  boardOrder, canSort, columnsOf, detailIn, detailKey, isBoard, isFixed, linesOf, money, moreText, newestSettled, olderPeriod, ordered, panelsOf, quarterLines, quarterOf, shares,
  staleText, statsOf, tableRow, type BoardData, type Detail, type Pack,
} from './data';
import sample from './sec13f.sample.json';

const data = sample.data as unknown as BoardData;
const parts = sample.parts as Record<string, unknown>;
const { head } = data;
const { cols } = data.parts.detail;
const lines = [data.first, parts['ix-000'] as Pack, parts['ix-001'] as Pack].flatMap(linesOf);
const line = (ticker: string) => lines.filter((l) => l.ticker === ticker)[0];
const full = (ticker: string) => detailIn({ data: parts[detailKey(ticker, data.parts.detail)] }, ticker) as Detail;
const by = (key: string, direction: 'asc' | 'desc') => ordered(lines, { key, direction }, head).map((l) => l.ticker);

describe('the rows', () => {
  it('come from the first pack and the parts in the server order, with what v1 filters on', () => {
    expect(lines.map((l) => l.ticker)).toEqual(sample.payload_order);
    expect(line('DUNE')).toMatchObject({ shown: 'Dune Total Market ETF', name: 'Dune Index Trust Total Market', sectorName: 'Unclassified', gics: undefined, market_cap: null });
    expect(line('IRIS')).toMatchObject({ sectorName: 'Technology', gics: ['Technology', 'Technology group'], theme_ids: ['ai', 'ai-chips'] });
    expect(lines.filter((l) => l.mark).map((l) => l.ticker)).toEqual(['CASK']);
    expect(lines.filter((l) => l.empty).map((l) => l.ticker)).toEqual(['MOTH', 'NOVA']);
  });

  it('of a run from before this screen are not read as a board', () => {
    expect(isBoard(data)).toBe(true);
    for (const old of [null, {}, { rows: [], updated: 'x' }, { head: {} }]) expect(isBoard(old)).toBe(false);
  });
});

describe('a number the build corrected (#3167)', () => {
  it('is known by its column and its row; a run from before has none', () => {
    const marked = (key: string) => lines.filter((l) => isFixed(l, key)).map((l) => l.ticker);
    expect([marked('sh_2026-09-30'), marked('value'), marked('sh_2026-03-31'), marked('pct_out')]).toEqual([['BRIO'], ['BRIO'], ['DUNE'], []]);
    expect(lines.some((l) => l.pack === (parts['ix-000'] as Pack) && isFixed(l, 'value'))).toBe(false);
  });

  it('has its lines in the opened row, and a row without one has an empty list', () => {
    expect(full('BRIO').corrected?.map((c) => [c.title, c.rows.length])).toEqual([['Corrected lines, 2026 Q3', 3]]);
    expect([full('KELP').corrected, full('CASK').corrected]).toEqual([[], []]);
  });
});

describe('the order (OF3)', () => {
  it("is v1's until a column is picked: the newest settled quarter's shares", () => {
    expect(boardOrder(head)).toEqual({ key: 'sh_2026-09-30', direction: 'desc' });
    expect(by('sh_2026-09-30', 'desc')).toEqual(sample.payload_order);
  });

  it('by a change is not the order by its shares, and a missing value is last both ways', () => {
    expect(by('ch_2026-09-30', 'desc').slice(0, 3)).toEqual(['CASK', 'FERN', 'DUNE']);
    expect(by('ch_2026-09-30', 'asc').slice(0, 3)).toEqual(['HALO.B', 'GALE', 'JUNO']);
    for (const way of ['asc', 'desc'] as const) expect(by('ch_2026-09-30', way).slice(-4)).toEqual(['KELP', 'LARK', 'MOTH', 'NOVA']);
  });

  it('never ranks a figure of an older quarter among those of the newest: it is missing there', () => {
    const newest = newestSettled(head.quarters);
    expect(head.quarters[newest].label).toBe('2026 Q3');
    expect([olderPeriod(line('KELP'), newest), olderPeriod(line('LARK'), newest), olderPeriod(line('ALDR'), newest), olderPeriod(line('MOTH'), newest)]).toEqual([3, 4, null, null]);
    expect(by('pct_out', 'desc')).toEqual(['BRIO', 'ALDR', 'HALO.B', 'CASK', 'GALE', 'IRIS', 'JUNO', 'DUNE', 'ECHO', 'FERN', 'KELP', 'LARK', 'MOTH', 'NOVA']);
    expect(tableRow(line('KELP'), head).cells).toMatchObject({ value: null, pct_out: null, netflow: null, 'sh_2026-03-31': 2100000 });
  });

  it('takes a kept sort only while the run has the column', () => {
    for (const key of ['ticker', 'sector', 'value', 'sh_2025-06-30', 'ch_2025-09-30']) expect(canSort(head, key)).toBe(true);
    for (const key of ['ch_2025-06-30', 'sh_2019-03-31', 'holders', 'x']) expect(canSort(head, key)).toBe(false);
  });
});

describe('the columns (OF2)', () => {
  it('a quarter has two sort targets, the first one shown has none before it, and the arriving one wears its mark', () => {
    const columns = columnsOf(head, false);
    expect(columns.map((c) => c.label)).toEqual(['Ticker', 'Sector', '2025 Q2', '2025 Q3', '2025 Q4', '2026 Q1', '2026 Q2', '2026 Q3', '2026 Q4*', 'Value ($)', '% Out', 'Net flow', 'Streak']);
    expect(columns[2].subSort).toBeUndefined();
    expect(columns[8].subSort).toEqual({ key: 'ch_2026-12-31', label: 'Δ%', about: '2026 Q4* Δ%' });
  });

  it('with an eighth quarter the sector moves under the name and keeps its sort', () => {
    const two = { ...head, quarters: [...head.quarters, { key: '2027-03-31', label: '2027 Q1', arriving: true }] };
    const columns = columnsOf(two, false);
    expect(columns.map((c) => c.key)).not.toContain('sector');
    expect(columns[0].subSort?.key).toBe('sector');
    expect(canSort(two, 'sector')).toBe(true);
    expect(tableRow(line('CASK'), two).cells.name).toBe('Cask Therapeutics · Healthcare');
    expect(tableRow(line('CASK'), head).cells.name).toBe('Cask Therapeutics');
  });

  it('beside an open row the sector and the snapshot give way', () => {
    expect(columnsOf(head, true).map((c) => c.key)).toEqual(['ticker', ...head.quarters.map((q) => `sh_${q.key}`)]);
  });

  it("pages in v1's words", () => {
    expect(moreText(24_800)).toBe('Show 100 more (24,800 left)');
    expect(moreText(40)).toBe('Show 40 more (40 left)');
  });
});

describe('an opened row (OF5)', () => {
  it('is found in its own bucket', () => {
    for (const ticker of sample.payload_order) expect(full(ticker)?.row[0]).toBe(ticker);
    expect(detailIn({ data: parts['rows-000'] }, 'CASK')).toBeNull();
  });

  it('has all thirteen figures, and says the quarter once', () => {
    const { period, stats } = statsOf(full('CASK'), cols, head);
    expect(period).toBe('as of 2026 Q3');
    expect(stats.map((s) => `${s.label}: ${s.text}`)).toEqual([
      'Value ($): $3.14B', '% Out: 52.4%', 'Holders: 300', 'New/Exit: +7/−4', 'Breadth: 5.00% (+0.12)', 'Top10%: 41.2%', 'HHI: 612', 'Net flow: +7.80%', 'Streak: 5',
      'Accel: -403.0pp', 'Price Δ: +31.2%', 'Short%: 6.4%', 'Insider buys 90d: $1.25M · 3 ✱',
    ]);
    const note = Object.fromEntries(stats.map((s) => [s.key, s.note]));
    expect([note.value, note.netflow]).toEqual(['', '+39,000,000 shares']);
    expect(note.short).toBe('FINRA short interest, settlement 2026-12-15; of shares outstanding');
    expect(note.insider_buys).toContain('cluster: two or more insiders within 30 days');
  });

  it("keeps v1's hovers of the quarters: the exact count, and the one filed before a split", () => {
    const quarters = quarterLines(full('CASK'), cols, head);
    expect(quarters.map((q) => q.label)).toEqual(['2026 Q4*', '2026 Q3', '2026 Q2', '2026 Q1', '2025 Q4', '2025 Q3', '2025 Q2']);
    expect(quarters[1]).toEqual({ label: '2026 Q3', shares: '262,000,000 shares', change: '+17.8%', tone: 'pos' });
    expect(quarters[6]).toEqual({ label: '2025 Q2', shares: "40,000,000 shares on today's basis; 80,000,000 as filed, split factor 2.0", change: '', tone: 'zero' });
  });
});

describe('the charts (OF6)', () => {
  it("are v1's four, one axis each; without a price there are three", () => {
    const { series } = full('CASK');
    expect(panelsOf('CASK', series, '*').map((p) => [p.title, p.body.mark])).toEqual([
      ["CASK — 13F shares (today's share basis)", 'bars'], ['Close (same basis)', 'line'], ['Market value held ($)', 'bars'], ['Holders', 'line'],
    ]);
    expect(panelsOf('CASK', { ...series, price: null }, '*')).toHaveLength(3);
  });

  it('say that a quarter is still arriving, and draw the holders dashed into it; a price is nobody’s filing', () => {
    const [bars, price, , holders] = panelsOf('ALDR', full('ALDR').series, '*');
    expect(bars.body.method).toBe("Shares held by every 13F filer, each quarter on today's share basis. * 2026 Q4 still arriving: filed so far, not a drop.");
    expect(bars.body.categories?.slice(-2)).toEqual(['26 Q3', '26 Q4*']);
    expect(bars.body.series[0].name).toBe('Shares (filed so far)'); // the legend's number is that of the last bar
    expect(panelsOf('CASK', full('CASK').series, '*')[0].body.series[0].name).toBe('Shares');
    expect(holders.body.series.map((s) => [s.name, s.partialFrom, 'c' in s ? s.c : null])).toEqual([
      ['Holders', undefined, [3400, 3400, 3400, 3400, 3400, 3400, null]],
      ['Holders (filed so far)', 6, [null, null, null, null, null, 3400, 3400]],
    ]);
    expect(price.body.series).toHaveLength(1);
    expect(price.body.method).not.toContain('arriving');
    expect(panelsOf('CASK', full('CASK').series, '*')[3].body.series).toHaveLength(1);
  });
});

describe("v1's words", () => {
  it('of dollars, shares and quarters', () => {
    expect([1.5e12, 2.34e9, 88e6, 900e3, -3e6, null].map(money)).toEqual(['$1.50T', '$2.3B', '$88M', '$900K', '$-3M', '—']);
    expect([3e6, 1200, 40, 0, null].map(shares)).toEqual(['3.0M sh', '1K sh', '40 sh', '', '']);
    expect(['2026-09-30', '2026-01-02', null].map(quarterOf)).toEqual(['2026 Q3', '2026 Q1', '']);
  });

  it('a newer build in the store is said, the same one and an unknown one are not', () => {
    expect(staleText(head, { stamp: 'newer', drawing: false })).toContain('A newer ownership build (or a new day) is in the store.');
    expect(staleText({ ...head, stamp: null }, { stamp: 'newer', drawing: false })).toContain('It is not known of which ownership build these rows are.');
    for (const live of [null, { stamp: null, drawing: false }, { stamp: head.stamp, drawing: false }]) expect(staleText(head, live)).toBeNull();
  });
});
