import { describe, expect, it } from 'vitest';

import { cellText, columnsOf, countsLine, headings, listFrom, rowsOf, toneOf, type Payload, type V1Column, type V1Row } from './data';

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

  it('shows the bare ticker over the name, keeps the symbol as written for the presses, and gives a US listing its tile', () => {
    const rows = rowsOf(ROWS, PRICE);
    expect(rows[0].cells).toMatchObject({ t: 'NVDA', sym: 'NASDAQ:NVDA', last: 180.5, nm: 'NVIDIA', 'title.t': 'NVIDIA' });
    expect(rows[1].cells).toMatchObject({ t: 'DXY', sym: 'TVC:DXY', 'title.t': 'TVC:DXY' });
    expect(rows[0].symbol).toBe('NVDA');
    expect(rows[1].symbol).toBeUndefined();
    expect(rows[1].cells.nm).toBe('No source yet');
    expect(rows[1].muted).toBe(true);
  });

  it('says why a row has no numbers even when it has a name, and mutes only a symbol with no source', () => {
    const [named, series] = rowsOf(
      [
        { sym: 'NYSE:NOPX', t: 'NOPX', cov: 'us_equity', nm: 'Nopx Corp', why: 'No such security in the spine', last: null },
        { sym: 'TVC:US10Y', t: 'US10Y', cov: 'market_series', nm: 'US 10-year yield', last: null, unit: '%' },
      ],
      PRICE,
    );
    expect(named.cells).toMatchObject({ nm: 'No such security in the spine', 'title.nm': 'Nopx Corp' });
    expect([named.muted, series.muted]).toEqual([false, false]);
    expect(series.cells.unit).toBe('%');
  });

  it("carries v1's tooltips: the period of Revenue and EPS, a rating's score, why a date is marked old", () => {
    const tab = (columns: V1Column[], values: Record<string, unknown>) => rowsOf(ROWS, columns, { 'NASDAQ:NVDA': values })[0].cells;
    const money = tab([['rev', 'Revenue', '$', 'big'], ['eps', 'EPS', '$', 'num'], ['pe', 'P/E', null, 'num']], { rev: 1e9, eps: 3, pe: 60, fb: 'TTM to 2026-10-31' });
    expect([money['title.rev'], money['title.eps'], money['title.pe']]).toEqual(['TTM to 2026-10-31', 'TTM to 2026-10-31', undefined]);
    const rating = tab([['tech_label', 'Tech rating', null, 'rating']], { tech: -0.333, tech_label: 'sell' });
    expect(rating['title.tech_label']).toBe('−0.33');
    const dates = tab([...OPTIONS, ['since', 'Data since', null, 'date']], { since: 'pending', qto: '2026-12-10', qto_old: true });
    expect(dates.since).toBe('pending');
    expect(dates['title.qto']).toBe('Older than the last finished session');
    expect(dates['title.since']).toBeUndefined();
  });

  it('heads the sections as v1 does and counts what is drawn', () => {
    const [good, bad] = ROWS;
    const sections = [
      { id: 's1', name: 'Chips', rows: [good, bad] },
      { id: 's2', name: 'BIST', rows: [bad] },
      { id: 's3', name: 'Ideas', rows: [] },
      { id: '_', name: '', rows: [good] },
    ];
    expect(headings(sections)).toEqual([
      { key: 's1', label: 'Chips', count: '2' },
      { key: 's2', label: 'BIST', count: '1 · no numbers' },
      { key: 's3', label: 'Ideas', count: '0' },
      { key: '_', label: 'Unsorted', count: '1' },
    ]);
    // An unnamed section draws no heading of its own: empty beside named ones, or alone in a list without headings.
    expect(headings([sections[0], { id: '_', name: '', rows: [] }])[1].label).toBe('');
    expect(headings([sections[3]])[0].label).toBe('');

    const data = (list: object, of = sections) => ({ list: { job: '', served: null, ...list }, sections: of }) as unknown as Payload;
    expect(countsLine(data({}))).toBe('4 symbols · 4 sections · 2 without numbers');
    expect(countsLine(data({}, [sections[3]]))).toBe('1 symbol');
    expect(countsLine(data({ job: 'view', served: 1 }, [sections[3]]))).toBe('1 symbol · 1 with quotes on the newest session');
  });

  it("merges a tab's numbers by the symbol as written, or by ticker for the option view, and marks an old date", () => {
    const rows = rowsOf(ROWS, OPTIONS, { NVDA: { qto: '2026-12-10 · ibkr', qto_old: true, note: 'list, reports 2026-12-18' } }, true);
    expect(rows[0].cells.qto).toBe('2026-12-10');
    expect(rows[0].cells['qto~detail']).toBe('ibkr');
    expect([rows[0].cells.note, rows[0].cells['note~detail']]).toEqual(['list', 'reports 2026-12-18']);
    expect(columnsOf(OPTIONS)[2].detailKey).toBe('qto~detail');
    expect(rows[0].partial).toEqual(['qto']);
    expect(rows[1].cells.qto).toBeNull();
    // One reason longer than a part of a cell is cut at its last word, so the day is read and not lost.
    const one = rowsOf(ROWS, OPTIONS, { NVDA: { note: 'reports 2026-12-18' } }, true)[0].cells;
    expect([one.note, one['note~detail']]).toEqual(['reports', '2026-12-18']);
  });

  it("never gives a foreign share the figure of the US share with the same ticker (#2690)", () => {
    const abroad: V1Row = { sym: 'LSE:NVDA', t: 'NVDA', cov: 'unsupported', nm: null };
    const rows = rowsOf([ROWS[0], abroad], [['t', 'Symbol', null, 'sym'], ['pe', 'P/E', null, 'num']], { 'NASDAQ:NVDA': { pe: 60 }, NVDA: { pe: 60 } });
    expect(rows.map((r) => r.cells.pe)).toEqual([60, null]);
  });

  it('reads the list from the address', () => {
    expect(listFrom('?view=watchlists&list=jobs.option')).toBe('jobs.option');
    expect(listFrom('?view=watchlists')).toBe('');
  });
});
