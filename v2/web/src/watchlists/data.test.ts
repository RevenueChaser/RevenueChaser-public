import { describe, expect, it } from 'vitest';

import { cellText, columnsOf, listFrom, rowsOf, toneOf, type V1Column, type V1Row } from './data';

/** The Watch lists board in v2 (avo 12 Dec 2026): v1's columns and rows, written the way v1 writes them. */
const PRICE: V1Column[] = [
  ['t', 'Symbol', null, 'sym'],
  ['last', 'Last', '$', 'num'],
  ['chgp', 'Chg%', null, 'pct'],
  ['cap', 'Mkt cap', '$', 'big'],
];
const OPTIONS: V1Column[] = [
  ['t', 'Symbol', null, 'sym'],
  ['note', 'In the set because', null, 'text'],
  ['qto', 'Quotes to', null, 'date'],
];
const ROWS: V1Row[] = [
  { sym: 'NASDAQ:NVDA', t: 'NVDA', cov: 'us_equity', nm: 'NVIDIA', last: 180.5, chgp: -1.234, cap: 4.4e12 },
  { sym: 'TVC:DXY', t: 'DXY', cov: 'unsupported', nm: null, why: 'No source yet', last: null, chgp: null, cap: null },
];

describe('Watch lists data', () => {
  it('says the unit once in the header and sorts each kind as its kind', () => {
    const cols = columnsOf(PRICE);
    expect(cols.map((c) => c.label)).toEqual(['Symbol', 'Last $', 'Chg%', 'Mkt cap $']);
    expect(cols.map((c) => c.kind)).toEqual(['text', 'number', 'percent', 'currency']);
    expect(cols[0].detailKey).toBe('nm');
  });

  it('writes a figure as v1 does: a true minus, two places, K/M/B/T, the rating word, a dash for nothing', () => {
    expect(cellText('pct', -1.234)).toBe('−1.23%');
    expect(cellText('big', 4.4e12)).toBe('4.40T');
    expect(cellText('num', 1234.5)).toBe('1,234.50');
    expect(cellText('rating', 'strong_buy')).toBe('Strong buy');
    expect(cellText('num', null)).toBe('—');
    expect(toneOf('pct', -1)).toBe('neg');
    expect(toneOf('num', -1)).toBeNull();
    expect(toneOf('rating', 'buy')).toBe('pos');
  });

  it('keeps the symbol as written, gives a US listing its tile, and says why an empty row is empty', () => {
    const rows = rowsOf(ROWS, PRICE);
    expect(rows[0].cells).toMatchObject({ t: 'NASDAQ:NVDA', last: 180.5, nm: 'NVIDIA' });
    expect(rows[0].symbol).toBe('NVDA');
    expect(rows[1].symbol).toBeUndefined();
    expect(rows[1].cells.nm).toBe('No source yet');
    expect(rows[1].muted).toBe(true);
  });

  it("merges a tab's numbers by the symbol as written, or by ticker for the option view, and marks an old date", () => {
    const rows = rowsOf(ROWS, OPTIONS, { NVDA: { qto: '2026-12-10 · ibkr', qto_old: true, note: 'list, reports 2026-12-18' } });
    expect(rows[0].cells.qto).toBe('2026-12-10');
    expect(rows[0].cells['qto~detail']).toBe('ibkr');
    expect([rows[0].cells.note, rows[0].cells['note~detail']]).toEqual(['list', 'reports 2026-12-18']);
    expect(columnsOf(OPTIONS)[2].detailKey).toBe('qto~detail');
    expect(rows[0].partial).toEqual(['qto']);
    expect(rows[1].cells.qto).toBeNull();
  });

  it('reads the list from the address', () => {
    expect(listFrom('?view=watchlists&list=jobs.option')).toBe('jobs.option');
    expect(listFrom('?view=watchlists')).toBe('');
  });
});
