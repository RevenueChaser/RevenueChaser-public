import { describe, expect, it } from 'vitest';

import fixture from './widgets.fixture.json';
import { ALL_WIDGETS, asofOf, PRICE_WIDGET, pricePartKey, STRESS_WIDGET, TOP, topicOf, WIDGET_BOARDS, WIDGETS } from './widgets';

/** The widget slices of the Dashboard prototype (#1792), over real rows of the six live envelopes (the fixture
 * says which runs). The order a widget draws is the rule it names; a missing figure prints "—", never a zero. */
const DATA = fixture as unknown as Record<string, unknown>;

function widget(id: string) {
  const found = WIDGETS.find((item) => item.id === id);
  if (found === undefined) throw new Error(`no widget ${id}`);
  return found;
}

function ids(id: string, data: unknown = DATA[widget(id).board]) {
  return widget(id).select(data).rows.map((row) => row.id);
}

describe('the six widgets', () => {
  it('read six different boards, one widget each, so the hub makes six requests and not more', () => {
    expect(WIDGETS).toHaveLength(6);
    expect(WIDGET_BOARDS).toHaveLength(6);
  });

  it('print every name whole where the card has the width for it (VD2)', () => {
    const words = WIDGETS.map((item) => item.select(null).columns.filter((column) => column.kind === 'text'));
    expect(words.map((columns) => columns.length)).toEqual([1, 1, 1, 1, 1, 1]);
    expect(words.flat().every((column) => column.whole === true)).toBe(true);
  });

  it('give the skeleton its real columns from an empty board, without a row', () => {
    for (const item of WIDGETS) {
      const empty = item.select(null);
      expect(empty.columns.length).toBeGreaterThan(1);
      expect(empty.rows).toEqual([]);
    }
  });

  it('draw at most twelve rows (contract §7: 11-13 visible)', () => {
    const many = { rows: Array.from({ length: 40 }, (_, index) => ({ ticker: `T${index}`, rs_rating: index })) };
    expect(widget('swing-top').select(many).rows).toHaveLength(TOP);
  });
});

describe('each widget ranks by the figure it names', () => {
  it('Asymmetric Growth: most points first', () => {
    expect(ids('ag-top')[0]).toBe('ZS');
  });

  it('Asymmetric Growth: the packed payload (#1815) ranks the same as the cards it packs', () => {
    const cards = (DATA.module_asymmetric_growth as { cards: Record<string, unknown>[] }).cards;
    const keys = Object.keys(cards[0]);
    const packed = {
      schema: 2,
      keys,
      rows: cards.map((card, i) => (i === 1 ? null : keys.map((key) => card[key]))),
      odd: { '1': cards[1] },
    };
    expect(ids('ag-top', packed)).toEqual(ids('ag-top'));
  });

  it('Swing Potential: highest relative strength first, and the price carries 1D and 1W in percent', () => {
    const body = widget('swing-top').select(DATA.module_swing_potential);
    expect(body.rows.map((row) => row.id)).toEqual(['ETON', 'LIND', 'REPL']);
    const quote = body.rows[0].cells.quote as { price: number; d1: number; w1: number };
    expect(quote.price).toBe(72.16);
    // The board stores a fraction (0.069…); the cell prints percent.
    expect(quote.d1).toBeCloseTo(6.92, 2);
  });

  it('Fundamentals: highest Rule of 40 first', () => {
    expect(ids('fund-top')).toEqual(['PLTR', 'ETON', 'ARQT']);
  });

  it('Co-movement: tightest significant cluster first, and the catch-all left out', () => {
    expect(ids('comove-top')[0]).toBe('60:14');
    const groups = (DATA.module_comovement as { groups: Record<string, Record<string, unknown>> }).groups;
    const withCatchall = { groups: { ...groups, '60:14': { ...groups['60:14'], catchall: true } } };
    expect(ids('comove-top', withCatchall)).not.toContain('60:14');
    const named = { groups: { '60:14': { ...groups['60:14'], cut_word: 'Coarse' } } };
    expect(widget('comove-top').select(named).rows[0].cells.cut).toBe('Coarse'); // the level, not "60-day" (#3074)
  });

  it('SEC 13F: largest value held first, each figure read by its column name and not by position', () => {
    expect(ids('13f-value')).toEqual(['NVDA', 'AAPL', 'AMZN']);
    const row = widget('13f-value').select(DATA.module_sec_13f).rows[0];
    expect(row.cells.holders).toBe(6020);
    expect(row.cells.flow).toBeCloseTo(1.95, 2);
  });

  it('SEC 13F: prints net flow only where the board wrote a percent, never a share count as one', () => {
    const board = DATA.module_sec_13f as { cols: string[]; rows: unknown[][] };
    const at = board.cols.indexOf('netflow');
    const row = structuredClone(board.rows[0]);
    (row[3] as unknown[])[at] = ['359.78M', 359781262.0, 'pos', 'as of 2026 Q2'];
    expect(widget('13f-value').select({ ...board, rows: [row] }).rows[0].cells.flow).toBeNull();
  });

  it('Relatedness: counts companies per coarse theme, and a missing market cap adds nothing', () => {
    const body = widget('rel-themes').select(DATA.module_relatedness);
    expect(body.rows).toHaveLength(4);
    const media = body.rows.find((row) => row.id === 'Technology Media and Telecom');
    expect(media?.cells.count).toBe(1);
    expect(media?.cells.mcap).toBe(0);
  });

  it('Relatedness: reads the counted themes of its part the same as the companies of the whole board', () => {
    const part = { themes: [{ theme: 'Healthcare', count: 953, mcap: 7.9e12 }, { theme: 'Banks', count: 379, mcap: null }] };
    const body = widget('rel-themes').select(part);
    expect(body.rows.map((row) => row.id)).toEqual(['Healthcare', 'Banks']);
    expect(body.rows[1].cells.mcap).toBe(0);
  });

  it('sinks a row whose ranking figure is missing, rather than reading it as zero', () => {
    const data = { rows: [{ ticker: 'NONE', ro40: null }, { ticker: 'NEG', ro40: -5 }] };
    expect(ids('fund-top', data)).toEqual(['NEG', 'NONE']);
  });
});

/** #1762: the price history reads one part of the Swing board, `close-<ticker>`, and draws its columns as they are.
 * The values are AAPL's real split-basis closes of 2-4 Dec 2026 (6 Dec weekly copy of the prices store). */
describe('the price-history widget', () => {
  const part = { ticker: 'AAPL', t: [1796169600, 1796256000, 1796342400], c: [350.95, 346.85, 345.87] };

  it('asks the hub for one part of the Swing board, so the fifteen widgets make fifteen requests', () => {
    expect(topicOf(PRICE_WIDGET)).toBe('module_swing_potential/part/close-aapl');
    expect(new Set(ALL_WIDGETS.map(topicOf)).size).toBe(15);
  });

  it('spells the part key as the producer does', () => {
    expect(pricePartKey('BRK.B')).toBe('close-brk-b');
  });

  it('draws a time chart from the part columns, named by the ticker', () => {
    const body = PRICE_WIDGET.select(part);
    expect(body.xKind).toBe('time');
    expect(body.t).toEqual(part.t);
    expect(body.series).toEqual([{ name: 'AAPL close', c: part.c }]);
  });

  it('draws the price on an axis that doubles, where a price of 0 has no place (VD4)', () => {
    const body = PRICE_WIDGET.select({ ...part, c: [350.95, 0, 345.87] });
    expect(body.doubling).toBe(true);
    expect(body.series[0]).toMatchObject({ c: [350.95, null, 345.87] });
  });

  it('gives an empty chart, not an error, before the part is in', () => {
    const body = PRICE_WIDGET.select(null);
    expect(body.t).toEqual([]);
    expect(body.series[0]).toMatchObject({ c: [] });
  });
});

/** #64: the derivatives stress block reads the Welcome job's `macro-stress` part. The figures are the K6 benchmark
 * week's (positions of 11 Aug 2026, real CFTC rows): rates 0.628, energy 0.158, composite 0.393, Low. */
describe('the derivatives stress widget', () => {
  const leg = (key: string, label: string, z: number | null, asof: string, stale = false) => ({
    leg: key, label, what: `${label} contracts`, z, as_of: asof, stale,
  });
  const fresh = {
    as_of: '2026-08-11', composite: 0.3934, regime: 'Low', rules_version: 'v1', degraded_reasons: [],
    legs: [leg('rates', 'Rates', 0.6283, '2026-08-11'), leg('energy', 'Energy', 0.1585, '2026-08-11')],
  };

  it('asks for one part of the Welcome board', () => {
    expect(topicOf(STRESS_WIDGET)).toBe('module_welcome/part/macro-stress');
  });

  it('draws each leg with its own positions date, then the composite and its regime', () => {
    const body = STRESS_WIDGET.select(fresh);
    expect(body.rows.map((row) => row.id)).toEqual(['rates', 'energy', 'composite']);
    expect(body.rows.map((row) => row.cells.asof)).toEqual(['2026-08-11', '2026-08-11', '2026-08-11']);
    expect(body.rows[2].cells).toMatchObject({ z: 0.3934, regime: 'Low', why: null });
  });

  it('shows DEGRADED with no number and marks the stale leg, never a normal-looking composite', () => {
    const body = STRESS_WIDGET.select({
      ...fresh, as_of: '2026-07-21', composite: null, regime: 'DEGRADED',
      degraded_reasons: ['Energy: positions of 2026-07-21 are older than 10 sessions'],
      legs: [fresh.legs[0], leg('energy', 'Energy', 0.2, '2026-07-21', true)],
    });
    const [, energy, composite] = body.rows;
    expect(energy.partial).toEqual(['asof']);
    expect(composite.cells).toMatchObject({ z: null, regime: 'Degraded' });
    expect(String(composite.cells.why)).toContain('Energy');
  });

  it('gives the real columns and no row before the part is in', () => {
    const body = STRESS_WIDGET.select(null);
    expect(body.columns.map((column) => column.key)).toEqual(['leg', 'z', 'regime', 'asof']);
    expect(body.rows).toEqual([]);
  });
});

/** #64 follow-up: the stress block's footer said Welcome's run date (4 Dec) instead of the CFTC positions date (1 Dec),
 * measured on the live door on 7 Dec 2026. A part that states its own `as_of` is dated by it. */
describe('the as-of a panel footer shows', () => {
  it('is a part\'s own as_of when it states one', () => {
    expect(asofOf({ part: 'macro-stress', data_asof: '2026-12-04', data: { as_of: '2026-12-01' } })).toBe('2026-12-01');
  });

  it('is unknown when the part says it has no dated figure, never the board\'s day', () => {
    expect(asofOf({ part: 'macro-risk', data_asof: '2026-12-04', data: { as_of: null } })).toBeNull();
  });

  it('is the board\'s data_asof for a part without one, and for a whole board', () => {
    expect(asofOf({ part: 'ag-top', data_asof: '2026-12-04T00:00:00Z', data: { cards: [] } })).toBe('2026-12-04T00:00:00Z');
    expect(asofOf({ data_asof: '2026-12-04', data: { as_of: '2026-12-01' } })).toBe('2026-12-04');
    expect(asofOf({ data: null })).toBeNull();
  });
});
