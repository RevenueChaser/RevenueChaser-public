import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

import type { ChartBody, TableBody, TileBody } from '../board/envelope';
import fixture from './macro.fixture.json';
import { BOARDS_WIDGET, BREADTH_WIDGET, CALENDAR_WIDGET, CURVE_WIDGET, MACRO_WIDGETS, NO_CARDS, RISK_WIDGET, SERIES_WIDGET, topicOf, VIX_WIDGET } from './widgets';

/** The macro widgets of #1820 and #1834 N7, over the Welcome job's real parts as the live door served them on 11 Dec 2026
 * (`macro.fixture.json` names the run). Each widget keeps its own rows in its own order whatever the part holds, and
 * a figure the part lacks prints "—" in its place, never a zero. */
const PART = fixture as unknown as Record<string, unknown>;

// The clock of the fixture's day, so a date prints without its year whatever day the suite runs.
beforeAll(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-12-11T17:00:00Z'));
});
afterAll(() => {
  vi.useRealTimers();
});

const tiles = (body: unknown) => body as TileBody;
const table = (body: unknown) => body as TableBody;
const chart = (body: unknown) => body as ChartBody;

describe('the macro widgets read one Welcome part each', () => {
  it('names the part by the widget id', () => {
    expect(MACRO_WIDGETS.map(topicOf)).toEqual([
      'module_welcome/part/macro-breadth',
      'module_welcome/part/macro-boards',
      'module_welcome/part/macro-vix',
      'module_welcome/part/macro-risk',
      'module_welcome/part/macro-curve',
      'module_welcome/part/macro-series',
      'module_welcome/part/macro-calendar',
    ]);
  });
});

describe('market breadth', () => {
  it('draws four tiles with the counts behind each share and the move in points', () => {
    const body = tiles(BREADTH_WIDGET.select(PART['macro-breadth']));
    expect(body.tiles.map((t) => t.id)).toEqual(['above-50d', 'ad-net', 'near-high', 'coverage']);
    const [above, ad, near, coverage] = body.tiles;
    expect(above.value).toBe('27.7%');
    // 35.3 on 9 Dec, 27.7 on 10 Dec: a fall of 7.6 points, said in points, not as a percent change.
    expect(above.comparison).toBe('1,458 of 5,257 names · −7.6 pp vs prior session');
    expect(above.sparkline).toHaveLength(20);
    expect(ad.value).toBe('−3,583');
    expect(ad.comparison).toBe('798 up · 4,381 down');
    expect(near.value).toBe('6.0%');
    expect(coverage.value).toBe('5,299 of 5,325');
  });

  it('keeps the four tiles, each "—", before the part is in', () => {
    const body = tiles(BREADTH_WIDGET.select(null));
    expect(body.tiles).toHaveLength(4);
    expect(body.tiles[0].value).toBe('—');
    expect(body.tiles.map((t) => t.value)).toEqual(['—', '—', '—', '—']);
    expect(body.tiles.every((t) => t.sparkline === undefined)).toBe(true);
  });
});

describe('the VIX term structure', () => {
  it('draws the indices shortest first, then VVIX, with the 3M ratio on the VIX3M row', () => {
    const body = table(VIX_WIDGET.select(PART['macro-vix']));
    expect(body.rows.map((r) => r.id)).toEqual(['VIX9D', 'VIX', 'VIX3M', 'VIX6M', 'VIX1Y', 'VVIX']);
    expect(body.rows[1].cells).toMatchObject({ level: 20.73, detail: '30 days' });
    expect(body.rows[2].cells.detail).toBe('93 days · 1.07× VIX, contango');
    expect(body.rows[5].cells).toMatchObject({ level: 99.33, detail: 'volatility of VIX · 9 Dec' });
    expect(body.columns.every((c) => c.sortable === false)).toBe(true);
  });

  it('keeps a row with "—" for an index the part does not carry', () => {
    const part = PART['macro-vix'] as { curve: Array<{ series: string }> };
    const body = table(VIX_WIDGET.select({ ...part, curve: part.curve.filter((c) => c.series !== 'VIX6M') }));
    expect(body.rows.map((r) => r.id)).toContain('VIX6M');
    expect(body.rows[3].cells.level).toBeNull();
  });

  it('gives the real columns and no row before the part is in', () => {
    expect(table(VIX_WIDGET.select(null)).rows).toEqual([]);
  });
});

/** #1820 step 6. Invented figures in the shape `module_welcome/risk.py` writes. */
describe('the risk score', () => {
  const input = (id: string, value: number | null, what: string, stale = false) => ({
    input: id, label: id, what, value, as_of: '2026-12-10', stale,
  });
  const part = {
    as_of: '2026-12-10', composite: 40, regime: 'Mixed', degraded_reasons: [],
    regimes: [{ regime: 'Risk-off', below: 40 }, { regime: 'Mixed', below: 60 }, { regime: 'Risk-on', below: null }],
    inputs: [
      input('trend', 60, '+1.0% vs 200-day average'), input('vix', 39.4, '20.0'), input('credit', 39.6, '3.00%'),
      input('audjpy', 59.4, '+0.5% over 20 sessions'), input('copper_gold', 1.6, '−9.0% over 20 sessions'),
    ],
  };

  it('draws the score first, then the five rows it is made of, each with its reading, word and day', () => {
    const body = table(RISK_WIDGET.select(part));
    expect(body.rows.map((r) => r.id)).toEqual(['score', 'trend', 'vix', 'credit', 'audjpy', 'copper_gold']);
    expect(body.rows[0].cells).toMatchObject({ value: 40, reads: 'Mixed', asof: '2026-12-10', what: 'mean of the five' });
    // The word follows the figure as printed: 39.4 prints 39 (Risk-off), 39.6 prints 40 (Mixed).
    expect(body.rows.map((r) => r.cells.reads)).toEqual(['Mixed', 'Risk-on', 'Risk-off', 'Mixed', 'Mixed', 'Risk-off']);
    expect(body.rows[1].cells.what).toBe('+1.0% vs 200-day average');
  });

  it('withholds the number with its reason, marks the stale row and keeps a missing row in its place', () => {
    const body = table(RISK_WIDGET.select({
      ...part, composite: null, regime: 'DEGRADED', degraded_reasons: ['VIX: newest value 2026-12-01', 'AUD/JPY: no rows'],
      inputs: [part.inputs[0], input('vix', 50, '20.0', true), part.inputs[2], part.inputs[4]],
    }));
    expect(body.rows[0]).toMatchObject({ cells: { value: null, reads: 'DEGRADED', what: 'VIX: newest value 2026-12-01; AUD/JPY: no rows' }, partial: ['reads'] });
    expect(body.rows[2].partial).toEqual(['asof']);
    expect(body.rows[4]).toMatchObject({ id: 'audjpy', cells: { value: null, reads: null, what: null } });
  });

  it('gives the real columns and no row before the part is in', () => {
    const body = table(RISK_WIDGET.select(null));
    expect(body.columns.map((c) => c.label)).toEqual(['Input', '0-100', 'Reads', 'Day']);
    expect(body.rows).toEqual([]);
  });
});

describe('the macro series', () => {
  it('draws the eleven tiles in the job order, each value in its unit and the change in its own unit', () => {
    const body = tiles(SERIES_WIDGET.select(PART['macro-series']));
    expect(body.tiles.map((t) => t.id)).toEqual([
      'DGS2', 'US10Y', 'DGS30', 'T10YIE', 'BAMLH0A0HYM2', 'BAMLC0A0CM',
      'MORTGAGE30US', 'WALCL', 'RRPONTSYD', 'DCOILWTICO', 'MOVE',
    ]);
    const by = Object.fromEntries(body.tiles.map((t) => [t.id, t]));
    expect(by.DGS2.value).toBe('4.78%');
    expect(by.DGS2.comparison).toBe('−0.05 pp vs prior print · 9 Dec');
    expect(by.WALCL.value).toBe('$6.7T'); // 6,743,107 USD mn
    expect(by.RRPONTSYD.value).toBe('$2.6B'); // 2.645 USD bn
    expect(by.DCOILWTICO.value).toBe('$84.21');
    expect(by.DCOILWTICO.comparison).toBe('+$0.63 vs prior print · 8 Dec');
    expect(by.MOVE.value).toBe('86.1');
  });

  it('marks yields and credit spreads as series whose rise is bad news (#2098)', () => {
    const body = tiles(SERIES_WIDGET.select(PART['macro-series']));
    const by = Object.fromEntries(body.tiles.map((t) => [t.id, t]));
    for (const id of ['DGS2', 'US10Y', 'DGS30', 'BAMLH0A0HYM2', 'BAMLC0A0CM', 'MORTGAGE30US', 'MOVE']) expect(by[id].upIsBad).toBe(true);
    for (const id of ['WALCL', 'DCOILWTICO', 'T10YIE']) expect(by[id].upIsBad).toBe(false);
  });

  it('keeps a tile the part does not carry in its place, with "—"', () => {
    const part = PART['macro-series'] as { tiles: Array<{ series: string }> };
    const body = tiles(SERIES_WIDGET.select({ ...part, tiles: part.tiles.filter((t) => t.series !== 'T10YIE') }));
    expect(body.tiles[3]).toMatchObject({ id: 'T10YIE', value: '—' });
    expect(body.tiles).toHaveLength(11);
  });

  it('keeps the eleven tiles, each "—", before the part is in, and drops no middle tile', () => {
    const body = tiles(SERIES_WIDGET.select(null));
    expect(body.tiles.map((t) => t.value)).toEqual(Array(11).fill('—'));
    expect(body.tiles[7].id).toBe('WALCL');
  });
});

describe('the yield curve', () => {
  it('gives every maturity the same width under its own name, and dates each spread', () => {
    const body = chart(CURVE_WIDGET.select(PART['macro-curve']));
    expect(body.xKind).toBe('value');
    const points = (body.series[0] as { points: Array<[number, number | null]> }).points;
    expect(body.categories).toEqual(['1M', '1.5M', '2M', '3M', '4M', '6M', '1Y', '2Y', '3Y', '5Y', '7Y', '10Y', '20Y', '30Y']);
    expect(points.map(([x]) => x)).toEqual(body.categories?.map((_, i) => i));
    expect(points[0]).toEqual([0, 4.29]);
    expect(points.at(-1)).toEqual([13, 5.3]);
    expect(body.method).toContain('2s10s +0.14 pp (FRED T10Y2Y, 9 Dec)');
    expect(body.method).toContain('3m10y +0.57 pp (par 10Y − 3M, same session, 10 Dec)');
  });

  it('says "—" for a spread the part could not compute', () => {
    const body = chart(CURVE_WIDGET.select({ tenors: [], spreads: { '2s10s': null, '3m10y': null } }));
    expect(body.method).toContain('2s10s — pp');
  });

  it('draws nothing, and does not throw, before the part is in', () => {
    const body = chart(CURVE_WIDGET.select(null));
    expect(body.xKind).toBe('value');
    expect((body.series[0] as { points: unknown[] }).points).toEqual([]);
  });
});

describe('the economic calendar', () => {
  it('lists the releases in time order, in Amsterdam time, forecast and prior as the source wrote them', () => {
    const body = table(CALENDAR_WIDGET.select(PART['macro-calendar']));
    expect(body.rows).toHaveLength(12);
    expect(body.rows[0].cells).toMatchObject({ when: 'Fri 11 Dec', time: '20:00' });
    // A long name is written once, whole; the line under it holds only the subject.
    expect(body.rows[0].cells).toMatchObject({ event: 'Discussion - Governor Christopher J. Waller', about: 'Payments' });
    expect(body.columns.find((c) => c.key === 'event')?.whole).toBe(true);
    const ppi = body.rows.find((r) => r.cells.event === 'Core PPI MoM');
    expect(ppi?.cells).toMatchObject({ when: 'Tue 15 Dec', time: '14:30', about: 'Nov. 2026', forecast: '0.2', prev: '0.3', importance: 2 });
    expect(new Set(body.rows.map((r) => r.id)).size).toBe(12);
  });

  it('gives the real columns and no row before the part is in', () => {
    const body = table(CALENDAR_WIDGET.select(null));
    expect(body.columns.map((c) => c.key)).toEqual(['when', 'event', 'importance', 'forecast', 'prev']);
    expect(body.columns.map((c) => c.detailKey)).toEqual(['time', 'about', undefined, undefined, undefined]);
    expect(body.rows).toEqual([]);
  });
});

describe('the boards tiles (#1834 N7)', () => {
  it('prints each board\'s stored number with its own day, in a fixed order', () => {
    const body = tiles(BOARDS_WIDGET.select(PART['macro-boards']));
    expect(body.tiles.map((t) => [t.id, t.label, t.value, t.comparison])).toEqual([
      ['swing', 'Swing regime', 'RISK-OFF', 'SPY 724.36 vs 200-day 732.84 · 8 Dec'],
      ['turnaround', 'Turnaround kept', '54', 'frozen 10 Dec · model 1+20e423c8'],
      ['sector', 'Strongest sector', 'XLY 102.3', 'Consumer Cyclical · RS-Ratio vs SPY · 10 Dec'],
      ['earnings', 'Earnings Radar cards', '51', 'frozen 10 Dec · model 3+c6264de5'],
    ]);
    for (const t of body.tiles) expect(String(t.value).length).toBeLessThanOrEqual(15);
  });

  it('keeps every tile in its place with "—" when a board stored nothing', () => {
    const part = PART['macro-boards'] as { tiles: Record<string, unknown> };
    const { swing: _swing, ...rest } = part.tiles;
    const body = tiles(BOARDS_WIDGET.select({ ...part, tiles: rest }));
    expect(body.tiles.map((t) => [t.id, t.value])).toEqual([
      ['swing', '—'], ['turnaround', '54'], ['sector', 'XLY 102.3'], ['earnings', '51'],
    ]);
    expect(tiles(BOARDS_WIDGET.select(null)).tiles.map((t) => t.value)).toEqual(['—', '—', '—', '—']);
  });

  it('says why the Earnings Radar tile has no number (VD3), and nothing on the others', () => {
    const part = PART['macro-boards'] as { tiles: Record<string, unknown> };
    const { earnings: _earnings, ...rest } = part.tiles;
    const last = tiles(BOARDS_WIDGET.select({ ...part, tiles: rest })).tiles[3];
    expect([last.value, last.comparison]).toEqual(['—', NO_CARDS]);
    expect(tiles(BOARDS_WIDGET.select({ ...part, tiles: {} })).tiles.map((t) => t.comparison)).toEqual([undefined, undefined, undefined, NO_CARDS]);
  });

  it('says when the regime rests on a stale SPY bar, and keeps the header regime without SPY', () => {
    const part = PART['macro-boards'] as { tiles: { swing: Record<string, unknown> } };
    const stale = { ...part, tiles: { ...part.tiles, swing: { ...part.tiles.swing, spy_stale: true } } };
    expect(tiles(BOARDS_WIDGET.select(stale)).tiles[0].comparison).toContain('SPY bar stale');
    const none = { ...part, tiles: { ...part.tiles, swing: { ...part.tiles.swing, spy_missing: true } } };
    const missing = tiles(BOARDS_WIDGET.select(none)).tiles[0];
    expect([missing.value, missing.comparison]).toEqual(['RISK-OFF', 'SPY bar missing · 8 Dec']);
  });

  it('clamps a long value, drops an unknown model version and treats a null tile as missing', () => {
    const part = PART['macro-boards'] as { tiles: Record<string, Record<string, unknown>> };
    const odd = {
      ...part,
      tiles: {
        ...part.tiles,
        swing: null,
        turnaround: { ...part.tiles.turnaround, model_version: null },
        sector: { ...part.tiles.sector, ticker: 'VERYLONGTICKER' },
        earnings: { ...part.tiles.earnings, ticker: undefined },
      },
    };
    const out = tiles(BOARDS_WIDGET.select(odd)).tiles;
    expect([out[0].value, out[0].comparison]).toEqual(['—', undefined]);
    expect(out[1].comparison).toBe('frozen 10 Dec');
    expect(out[2].value).toBe('VERYLONG… 102.3');
    expect(String(out[2].value).length).toBe(15);
    const noRs = { ...part, tiles: { ...part.tiles, sector: { ...part.tiles.sector, rs_ratio: null } } };
    expect(tiles(BOARDS_WIDGET.select(noRs)).tiles[2].value).toBe('—');
  });
});
